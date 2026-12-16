import com.sun.net.httpserver.HttpServer
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2ApiCommands as Scim
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2Group
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2User
import edu.internet2.middleware.grouper.app.scim2Provisioning.ScimSettings
import edu.internet2.middleware.grouper.util.GrouperUtil

def server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0)
def requests = Collections.synchronizedList([])
server.createContext("/") { exchange ->
  try {
    def (_, target, resource) = exchange.requestURI.path.split("/", -1).toList()
    def query = [:]
    exchange.requestURI.rawQuery?.split("&")?.each { parameter ->
      def (key, value) = parameter.split("=", 2).toList()
      query[key] = URLDecoder.decode(value ?: "", "UTF-8")
    }
    def request = [target: target, resource: resource, method: exchange.requestMethod, query: query,
      accept: exchange.requestHeaders.getFirst("Accept"), type: exchange.requestHeaders.getFirst("Content-Type"),
      body: exchange.requestBody.getText("UTF-8")]
    requests.add(request)
    def status = 200
    def body
    if (request.method == "PATCH") {
      status = 204
    } else if (request.method == "POST") {
      status = 201
      body = GrouperUtil.objectMapper.readValue(request.body, Map) + [id: resource == "Groups" ? "aws-group" : "workos-user"]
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
  ["aws", "workos", "repeat"].each { target ->
    String prefix = "grouper.wsBearerToken.${target}."
    config.put(prefix + "endpoint", "http://127.0.0.1:${server.address.port}/${target}".toString())
    config.put(prefix + "accessTokenPassword", "local-fixture-token")
    config.put(prefix + "pageSize", "101")
    config.put(prefix + "scimAwsIdentityCenter", (target != "workos").toString())
  }

  def settings = new ScimSettings()
  def expectedIds = (1..100).collect { "resource-${it}".toString() } + ["last"]
  assert Scim.retrieveScimUsers(settings, "aws", null)*.id == expectedIds
  assert Scim.retrieveScimGroups(settings, "aws", null)*.id == expectedIds
  assert Scim.retrieveScimGroup("aws", "displayName", "Test", null, settings).id == "group-filtered"
  assert requests.findAll { it.target == "aws" && it.method == "GET" }*.query ==
    [[cursor: "", count: "100"], [cursor: "page+2/=", count: "100"], [cursor: "page-3", count: "100"]] * 2 +
    [[filter: 'displayName eq "Test"']]

  try {
    Scim.retrieveScimUsers(settings, "repeat", null)
    assert false : "Repeated cursor should fail the inventory read"
  } catch (RuntimeException expected) {
    assert expected.message.contains("repeated cursor")
  }

  def group = new GrouperScim2Group(displayName: "Test", externalId: "g1")
  Scim.createScimGroup("aws", group, ["displayName", "externalId"] as Set, settings)
  def created = GrouperUtil.objectMapper.readValue(requests.last().body, Map)
  assert created.displayName == "Test" && !created.containsKey("active")

  settings.scimMembershipBatchSize = 101
  def memberIds = (1..101).collect { "user-${it}".toString() } as Set
  assert Scim.createScimMemberships("aws", "group", memberIds, settings).isEmpty()
  assert Scim.deleteScimMemberships("aws", "group", memberIds, settings).isEmpty()
  def membershipChanges = requests.findAll { it.target == "aws" && it.method == "PATCH" }.collect {
    def (operation) = GrouperUtil.objectMapper.readValue(it.body, Map).Operations
    assert operation.path == "members"
    operation
  }
  assert membershipChanges*.op == ["add", "add", "remove", "remove"]
  assert membershipChanges.collect { it.value.size() } == [100, 1, 100, 1]
  assert membershipChanges.findAll { it.op == "remove" }.collectMany { it.value*.value }.toSet() == memberIds
  try {
    Scim.replaceScimMemberships("aws", "group", memberIds, settings)
    assert false : "AWS group membership replacement must fail before sending PATCH"
  } catch (IllegalArgumentException expected) {
    assert expected.message.contains("does not support replacing")
  }
  assert requests.count { it.target == "aws" && it.method == "PATCH" } == 4

  def workos = new ScimSettings(acceptHeader: "application/scim+json", scimContentType: "application/scim+json")
  def user = new GrouperScim2User(userName: "hana.lee", displayName: "이하나", givenName: "하나", familyName: "이")
  Scim.createScimUser("workos", user, ["userName", "displayName", "givenName", "familyName"] as Set, workos)
  assert Scim.retrieveScimUsers(workos, "workos", null).isEmpty()
  assert Scim.deleteScimMemberships("workos", "group", ["workos-user"] as Set, workos).isEmpty()
  def workosRequests = requests.findAll { it.target == "workos" }
  assert workosRequests*.method == ["POST", "GET", "PATCH"]
  assert workosRequests.every { it.accept == "application/scim+json" && it.type == "application/scim+json" }
  assert workosRequests[1].query == [startIndex: "1", count: "101"]
  def profile = GrouperUtil.objectMapper.readValue(workosRequests[0].body, Map)
  assert profile.displayName == "이하나"
  assert profile.name == [givenName: "하나", familyName: "이"]
  assert GrouperUtil.objectMapper.readValue(workosRequests[2].body, Map).Operations ==
    [[op: "remove", path: 'members[value eq "workos-user"]']]
} finally {
  server.stop(0)
}
println "Verified IAM Identity Center and WorkOS SCIM protocol compatibility"
