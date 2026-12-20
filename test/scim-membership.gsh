// Run in the demo installation, with no existing grants for this employee.
// Temporary group grants for budgeted services have no budget and cannot be applied.
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MemberFinder
import io.syscall.identity.grouper.AdSubjectSource
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.util.GrouperUtil
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.time.Duration

def session = GrouperSession.startRootSession()
def login = "hana.lee"
def user = AdSubjectSource.byLogin(login)
def memberId = MemberFinder.findBySubject(session, user, false).id
assert AdSubjectSource.login(user) == login && UUID.fromString(user.id).toString() == user.id
assert user.id != memberId
def policy = GrouperUtil.objectMapper.readValue(new File("/run/configmaps/catalog/permissions.json"), Map)
def targets = [:].withDefault { [] }
policy.requests.each { name, request ->
  request.targets.each { target ->
    def service = policy.directories[target].service
    assert service == request.service : "Unexpected directory for " + name
    targets[service].add(name)
  }
}
policy.products.findAll { it.fulfillment == "groupBudget" }.each { targets[it.id].add(it.group) }
assert targets.aws && targets.figma && targets.chatgpt : "Missing SCIM groups in the deployed permissions"
def groups = targets.values().flatten().collectEntries { name ->
  def group = GroupFinder.findByName(session, name, true)
  assert !group.hasMember(user) : "Existing membership in " + name
  [(name): group]
}

def http = HttpClient.newHttpClient()
def config = GrouperLoaderConfig.retrieveConfig()
def lookup = { target, type, filter ->
  def prefix = "grouper.wsBearerToken." + target.replace('-', '_')
  def endpoint = config.propertyValueStringRequired(prefix + ".endpoint")
  def token = config.propertyValueStringRequired(prefix + ".accessTokenPassword")
  def url = endpoint + "/" + type + "?filter=" + URLEncoder.encode(filter, "UTF-8").replace("+", "%20")
  def request = HttpRequest.newBuilder(URI.create(url)).timeout(Duration.ofSeconds(10)).
    header("Authorization", "Bearer " + token).build()
  def response = http.send(request, HttpResponse.BodyHandlers.ofString())
  assert response.statusCode() == 200 : "SCIM query failed for " + target
  def result = GrouperUtil.objectMapper.readValue(response.body(), Map)
  assert result.totalResults in [0, 1] : "Non-unique SCIM result for " + target
  result.Resources?.find()
}

// Remember any account retained from a previous run. An untouched workspace must not acquire a user.
def findUser = { target -> lookup(target, "Users", 'userName eq "' + login + '"') }
def ids = targets.keySet().collectEntries { target -> [(target): findUser(target)?.id] }
def granted = [] as Set
def awaitState = {
  def deadline = System.currentTimeMillis() + 420000L
  while (System.currentTimeMillis() < deadline) {
    if (targets.every { target, names ->
      def account = findUser(target)
      def assigned = names.any { granted.contains(it) }
      if (!account) return !assigned && !ids[target]
      assert assigned || ids[target] : "An unrelated grant created a user in " + target
      if (!ids[target]) ids[target] = account.id
      assert account.active && account.userName == login && account.id == ids[target] && account.externalId == memberId :
        "Account changed or was disabled in " + target
      names.every { name ->
        def group = lookup(target, "Groups", 'displayName eq "' + name + '"')
        group && (group.members ?: []).any { it.value == account.id } == granted.contains(name)
      }
    }) return
    Thread.sleep(2000)
  }
  throw new IllegalStateException("SCIM did not converge for " + granted)
}
def change = { names, add ->
  names.each { name ->
    if (add) {
      groups[name].addMember(user, true)
      granted.add(name)
    } else {
      groups[name].deleteMember(user, true)
      granted.remove(name)
    }
  }
  awaitState()
}

def first = targets.values().collect { it.first() }
def additional = groups.keySet() - first
try {
  change(first.take(1), true)
  change(first.drop(1), true)
  assert ids.values().toSet().size() == targets.size() : "Expected distinct workspace user IDs"
  change(additional, true)
  change(first, false)
  change(additional, false)
  // Regrant after zero memberships, keeping the same target IDs.
  change(first, true)
  change(first, false)
  println "Verified first grant, independent memberships, returns and SCIM ID reuse in " + targets.keySet().sort().join(", ")
} finally {
  granted.each { name -> groups[name].deleteMember(user, false) }
}
