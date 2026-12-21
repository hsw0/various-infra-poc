import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.time.Duration

def post(client, url, type, body, bearer = null) {
  def request = HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(5))
    .header("Content-Type", type).POST(HttpRequest.BodyPublishers.ofString(body))
  if (bearer) request.header("Authorization", "Bearer " + bearer)
  def response = client.send(request.build(), HttpResponse.BodyHandlers.ofString())
  if (response.statusCode() != 200) throw new IllegalStateException("HTTP " + response.statusCode())
  GrouperUtil.objectMapper.readTree(response.body())
}

def assertion = new File("/run/secrets/keycloak/token")
if (!assertion.isFile()) return // No Backstage in this deployment.

// Quartz serializes this job. Defer failed deliveries so one batch cannot block the next one.
def pending = new GcDbAccess().sql("""select id, action, recipient from ext.portal_pending_notifications
  order by retry_after nulls first, id, action, recipient limit 50""").selectList(Map)
if (!pending) return
def titles = [request: "승인 요청", approve: "신청 승인", disapprove: "신청 반려"]
def deadline = System.nanoTime() + Duration.ofMinutes(1).toNanos()
def client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build()
def failed = 0
try {
  def form = [grant_type: "client_credentials", client_id: "grouper-notifications",
    client_assertion_type: "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
    client_assertion: assertion.getText("UTF-8").trim()].collect { k, v -> k + "=" + URLEncoder.encode(v, "UTF-8") }.join("&")
  def grant = post(client, System.getenv("OIDC_ISSUER") + "/protocol/openid-connect/token",
    "application/x-www-form-urlencoded", form)
  def token = grant.path("access_token").textValue()
  if (!token) throw new IllegalStateException("Keycloak did not issue a service token")
  for (def event : pending) {
    if (System.nanoTime() >= deadline) break
    def key = [event.id, event.action, event.recipient]
    // A decision, handover or rename can invalidate the original delivery address.
    def current = new GcDbAccess().sql("""select recipient_login, workflow_name from ext.portal_pending_notifications
      where id = ? and action = ? and recipient = ?""").bindVars(*key).selectList(Map)
    if (current.size() != 1) continue
    def target = current.first()
    def message = [recipients: [type: "entity", entityRef: "user:default/" + target.recipient_login],
      payload: [title: titles[event.action] + " · " + (target.workflow_name?.trim() ?: "업무 도구"),
        link: event.action == "request" ? "/approvals" : "/my-requests", topic: "업무 도구",
        scope: "workflow:" + event.id + ":" + event.action, severity: "normal"]]
    boolean sent = false
    try {
      // In-cluster, the Backstage route is on 443. The 8443 listener serves OIDC.
      def result = post(client, "https://backstage.poc.localhost/api/notifications", "application/json",
        GrouperUtil.objectMapper.writeValueAsString(message), token)
      // A user who opted out of web notifications receives an empty array.
      sent = result.isArray()
    } catch (Exception unavailable) {
      // Do not log HTTP bodies, credentials or user data.
    }
    if (!sent) failed++
    new GcDbAccess().sql("""insert into ext.portal_notification_receipts (id, action, recipient, sent_at, retry_after)
      values (?, ?, ?, case when ? then now() end, case when ? then null else now() + interval '1 minute' end)
      on conflict (id, action, recipient) do update set sent_at = excluded.sent_at, retry_after = excluded.retry_after
      where portal_notification_receipts.sent_at is null""").bindVars(*key, sent, sent).executeSql()
  }
} finally {
  client.close()
}
if (failed) throw new IllegalStateException("Backstage deliveries deferred: " + failed)
