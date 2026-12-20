import com.sun.net.httpserver.HttpServer
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.provisioning.ProvisioningObjectChangeAction
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2ApiCommands as Scim
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2Group
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2ProvisioningTargetNativeSync
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2User
import edu.internet2.middleware.grouper.app.scim2Provisioning.ScimSettings
import edu.internet2.middleware.grouper.util.GrouperUtil
import io.syscall.identity.grouper.ScimDirectory

def server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0)
def requests = Collections.synchronizedList([])
def slackId = "U123ABC456"
def slackProfile
server.createContext("/") { exchange ->
  try {
    def (_, target, resource) = exchange.requestURI.path.split("/", -1).toList()
    def query = [:]
    exchange.requestURI.rawQuery?.split("&")?.each { parameter ->
      def (key, value) = parameter.split("=", 2).toList()
      query[key] = URLDecoder.decode(value ?: "", "UTF-8")
    }
    def request = [target: target, resource: resource, path: exchange.requestURI.path,
      method: exchange.requestMethod, query: query,
      accept: exchange.requestHeaders.getFirst("Accept"), type: exchange.requestHeaders.getFirst("Content-Type"),
      body: exchange.requestBody.getText("UTF-8")]
    requests.add(request)
    def status = 200
    def body
    if (target == "slack" && request.method == "POST" && resource == "Users") {
      status = 201
      slackProfile = GrouperUtil.objectMapper.readValue(request.body, Map) + [id: slackId]
      body = slackProfile
    } else if (target == "slack" && request.method == "GET" && request.path == "/slack/Users/" + slackId) {
      // Slack's documented user response can contain an empty externalId.
      body = slackProfile + [externalId: ""]
    } else if (request.method == "PATCH") {
      status = 204
    } else if (request.method == "POST") {
      status = 201
      body = GrouperUtil.objectMapper.readValue(request.body, Map) + [id: resource == "Groups" ? "aws-group" : "workos-user"]
    } else if (target == "directory") {
      def account = [id: "u1", userName: "renamed", externalId: "member", active: false]
      switch (query.filter) {
        case 'externalId eq "member"':
          body = [totalResults: 1, Resources: [account]]
          break
        case 'userName eq "taken"':
          body = [totalResults: 1, Resources: [account + [id: "u2"]]]
          break
        case 'externalId eq "missing-status"':
          body = [totalResults: 1, Resources: [[id: "u3", externalId: "missing-status", userName: "old"]]]
          break
        case 'externalId eq "error"':
          status = 404
          break
        case 'members.value eq "u1"':
          def i = query.startIndex.toInteger()
          body = [totalResults: 2, startIndex: i, Resources: [[id: "g" + i, displayName: "access:" + i]]]
          break
        case 'groups.value eq "g1"':
          body = [totalResults: 1, Resources: [account]]
          break
        case null:
          body = [totalResults: 1, Resources: [[id: "g1", externalId: "group", displayName: "access:1"]]]
          break
        default:
          body = [totalResults: 0, Resources: []]
      }
    } else if (target == "workos") {
      body = [totalResults: 0, Resources: []]
    } else if (query.containsKey("filter")) {
      body = [totalResults: 1, Resources: [[id: "group-filtered", displayName: "Test"]]]
    } else if (target == "repeat") {
      body = [itemsPerPage: 0, Resources: [], nextCursor: "same"]
    } else {
      switch (query.cursor) {
        case "":
          body = [itemsPerPage: 100, Resources: (1..100).collect { [id: "resource-${it}".toString()] }, nextCursor: "page+2/="]
          break
        case "page+2/=":
          body = [itemsPerPage: 0, Resources: [], nextCursor: "page-3"]
          break
        case "page-3":
          body = [itemsPerPage: 1, Resources: [[id: "last"]]]
          break
        default:
          status = 400
      }
    }
    def bytes = body == null ? null : GrouperUtil.objectMapper.writeValueAsBytes(body)
    exchange.responseHeaders.set("Content-Type", "application/scim+json")
    exchange.sendResponseHeaders(status, bytes == null ? -1 : bytes.length)
    if (bytes != null) exchange.responseBody.write(bytes)
  } finally {
    exchange.close()
  }
}
server.start()
try {
  def config = GrouperLoaderConfig.retrieveConfig().propertiesOverrideMap()
  ["aws", "workos", "repeat", "slack", "directory"].each { target ->
    String prefix = "grouper.wsBearerToken.fixture_${target}."
    config.put(prefix + "endpoint", "http://127.0.0.1:${server.address.port}/${target}".toString())
    config.put(prefix + "accessTokenPassword", "local-fixture-token")
    config.put(prefix + "pageSize", "101")
    config.put(prefix + "scimAwsIdentityCenter", (target in ["aws", "repeat"]).toString())
  }

  def directory = new ScimDirectory("fixture-directory")
  def account = directory.account("member", "new-login")
  assert !account.active() && account.login() == "renamed"
  assert directory.groups(account.id()) == ["access:1", "access:2"] as Set
  assert directory.hasMembers("group", "access:1")
  assert directory.account("absent", null) == null
  [["member", "taken", "different accounts"], ["missing-status", null, "account status"],
   ["error", null, "404"]].each { id, login, reason ->
    try {
      directory.account(id, login)
      assert false : "Unsafe SCIM account lookup: " + reason
    } catch (IllegalStateException expected) {
      assert expected.message.contains(reason)
    }
  }

  def settings = new ScimSettings()
  def expectedIds = (1..100).collect { "resource-${it}".toString() } + ["last"]
  assert Scim.retrieveScimUsers(settings, "fixture_aws", null)*.id == expectedIds
  assert Scim.retrieveScimGroups(settings, "fixture_aws", null)*.id == expectedIds
  assert Scim.retrieveScimGroup("fixture_aws", "displayName", "Test", null, settings).id == "group-filtered"
  assert requests.findAll { it.target == "aws" && it.method == "GET" }*.query ==
    [[cursor: "", count: "100"], [cursor: "page+2/=", count: "100"], [cursor: "page-3", count: "100"]] * 2 +
    [[filter: 'displayName eq "Test"']]

  try {
    Scim.retrieveScimUsers(settings, "fixture_repeat", null)
    assert false : "Repeated cursor should fail the inventory read"
  } catch (RuntimeException expected) {
    assert expected.message.contains("repeated cursor")
  }

  def group = new GrouperScim2Group(displayName: "Test", externalId: "g1")
  Scim.createScimGroup("fixture_aws", group, ["displayName", "externalId"] as Set, settings)
  def created = GrouperUtil.objectMapper.readValue(requests.last().body, Map)
  assert created.displayName == "Test" && !created.containsKey("active")

  settings.scimMembershipBatchSize = 100
  def memberIds = (1..101).collect { "user-${it}".toString() } as Set
  assert Scim.createScimMemberships("fixture_aws", "group", memberIds, settings).isEmpty()
  assert Scim.deleteScimMemberships("fixture_aws", "group", memberIds, settings).isEmpty()
  def membershipChanges = requests.findAll { it.target == "aws" && it.method == "PATCH" }.collect {
    def (operation) = GrouperUtil.objectMapper.readValue(it.body, Map).Operations
    assert operation.path == "members"
    operation
  }
  assert membershipChanges*.op == ["add", "add", "remove", "remove"]
  assert membershipChanges.collect { it.value.size() } == [100, 1, 100, 1]
  assert membershipChanges.findAll { it.op == "remove" }.collectMany { it.value*.value }.toSet() == memberIds

  def workos = new ScimSettings(acceptHeader: "application/scim+json", scimContentType: "application/scim+json")
  def user = new GrouperScim2User(userName: "hana.lee", displayName: "이하나", givenName: "하나", familyName: "이")
  Scim.createScimUser("fixture_workos", user, ["userName", "displayName", "givenName", "familyName"] as Set, workos)
  assert Scim.retrieveScimUsers(workos, "fixture_workos", null).isEmpty()
  assert Scim.deleteScimMemberships("fixture_workos", "group", ["workos-user"] as Set, workos).isEmpty()
  def workosRequests = requests.findAll { it.target == "workos" }
  assert workosRequests*.method == ["POST", "GET", "PATCH"]
  assert workosRequests.every { it.accept == "application/scim+json" }
  assert workosRequests.findAll { it.method != "GET" }.every { it.type == "application/scim+json" }
  assert workosRequests[1].query == [startIndex: "1", count: "101"]
  def profile = GrouperUtil.objectMapper.readValue(workosRequests[0].body, Map)
  assert profile.displayName == "이하나"
  assert profile.name == [givenName: "하나", familyName: "이"]
  assert GrouperUtil.objectMapper.readValue(workosRequests[2].body, Map).Operations ==
    [[op: "remove", path: 'members[value eq "workos-user"]']]

  def slack = new ScimSettings(acceptHeader: "application/scim+json", scimContentType: "application/scim+json")
  def employee = new GrouperScim2User(userName: "employee", externalId: "grouper-member")
  def added = Scim.createScimUser("fixture_slack", employee, ["userName", "externalId"] as Set, slack)
  assert added.id == slackId && added.externalId == employee.externalId
  def fetched = Scim.retrieveScimUser("fixture_slack", "id", added.id, null, slack)
  assert fetched.id == added.id && !fetched.externalId
  def nativeSync = new GrouperScim2ProvisioningTargetNativeSync()
  def profileNode = GrouperUtil.objectMapper.valueToTree(slackProfile + [externalId: ""])
  assert nativeSync.buildNativeUserFromJson(profileNode).targetId == slackId
  fetched.customAttributeNameToJsonPointer = [jobTitle: "/title"]
  fetched.customAttributes = [jobTitle: "Design Lead"]
  Scim.patchScimUser("fixture_slack", fetched, [jobTitle: ProvisioningObjectChangeAction.update], slack)
  def slackRequests = requests.findAll { it.target == "slack" }
  assert slackRequests*.method == ["POST", "GET", "PATCH"]
  assert slackRequests*.path == ["/slack/Users", "/slack/Users/" + slackId, "/slack/Users/" + slackId]
  assert GrouperUtil.objectMapper.readValue(slackRequests.last().body, Map).Operations ==
    [[op: "replace", value: [title: "Design Lead"]]]
} finally {
  server.stop(0)
}
println "Verified IAM Identity Center and WorkOS SCIM requests and Slack-style user IDs"
