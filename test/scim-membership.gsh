import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.util.GrouperUtil
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse

def session = GrouperSession.startRootSession()
def group = GroupFinder.findByName(session, "access:VPN", true)
def user = SubjectFinder.findByIdAndSource("hana.lee", "ad", true)
assert !group.hasMember(user) : "Select a fresh demo installation for the VPN membership test"
def targets = ["awsIamIdC", "workOs"]
def http = HttpClient.newHttpClient()
def lookup = { target, type, filter ->
  def endpoint = GrouperLoaderConfig.retrieveConfig().
    propertyValueStringRequired("grouper.wsBearerToken.${target}.endpoint")
  def token = target == "workOs" ? new File(System.getenv("SCIM_WORKOS_TOKEN_FILE")).text.trim() : System.getenv("SCIM_TOKEN")
  def url = endpoint + "/" + type + "?filter=" + URLEncoder.encode(filter, "UTF-8").replace("+", "%20")
  def request = HttpRequest.newBuilder(URI.create(url)).
    header("Authorization", "Bearer " + token).build()
  def response = http.send(request, HttpResponse.BodyHandlers.ofString())
  assert response.statusCode() == 200
  GrouperUtil.objectMapper.readValue(response.body(), Map).Resources
}
def awaitMembership = { expected ->
  for (int attempt = 0; attempt < 210; attempt++) {
    if (targets.every { target ->
      def users = lookup(target, "Users", 'userName eq "hana.lee"')
      def groups = lookup(target, "Groups", 'displayName eq "access:VPN"')
      users.size() == 1 && groups.size() == 1 &&
        (groups[0].members ?: []).any { it.value == users[0].id } == expected
    }) { return }
    Thread.sleep(2000)
  }
  throw new IllegalStateException("SCIM VPN membership did not become " + expected)
}
try {
  group.addMember(user, true)
  awaitMembership(true)
  group.deleteMember(user, true)
  awaitMembership(false)
  println "SCIM membership addition and removal verified in both workspaces"
} finally {
  group.deleteMember(user, false)
}
