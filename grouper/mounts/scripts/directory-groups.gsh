import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.loader.OtherJobScript
import edu.internet2.middleware.grouper.cfg.GrouperConfig
import edu.internet2.middleware.grouper.ldap.LdapAttribute
import edu.internet2.middleware.grouper.ldap.LdapLoaderSearchResultCodes
import edu.internet2.middleware.grouper.ldap.LdapModificationItem
import edu.internet2.middleware.grouper.ldap.LdapModificationType
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.subject.config.SubjectConfig
import io.syscall.identity.grouper.AdIdentifiers
import javax.naming.ldap.LdapName
import org.ldaptive.FilterTemplate
import org.ldaptive.ad.GlobalIdentifier

def directoryChanges(name, people, ids, subjects, current, users) {
  if (!ids.containsAll(subjects.keySet())) throw new IllegalStateException("Unexpected AD identities for " + name)
  def desired = subjects.collectEntries { id, subject ->
    def dn = new LdapName(subject.getAttributeValue("distinguishedName"))
    if (!dn.startsWith(people) || dn == people) throw new IllegalStateException("Invalid user DN for " + name)
    [(dn): id]
  }
  if (desired.size() != subjects.size()) throw new IllegalStateException("Ambiguous AD identities for " + name)
  def linked = users.collectEntries { user ->
    [(new LdapName(user.dn)): AdIdentifiers.guid(user.getAttribute("mS-DS-ConsistencyGuid"))]
  }
  if (linked.keySet() != current || linked.values().toSet().size() != users.size()) {
    throw new IllegalStateException("Inconsistent AD membership for " + name)
  }
  // A rename or a reused DN between the two reads must not redirect a grant.
  if (linked.any { dn, id -> (desired.containsKey(dn) || subjects.containsKey(id)) && desired[dn] != id }) {
    throw new IllegalStateException("AD identity changed during lookup for " + name)
  }
  // Compare with every granted GUID, including those missing from the subject lookup.
  [add: desired.keySet() - current, remove: current.findAll { !ids.contains(linked[it]) },
    missing: ids - subjects.keySet()]
}

def published = GrouperConfig.retrieveConfig().propertyValueStringRequired("portal.syscall.catalog")
def requests = GrouperUtil.objectMapper.readValue(published, Map).requests
def routes = requests.findAll { name, request -> request.containsKey("directoryGroup") }.
  collectEntries { name, request -> [(name): request.directoryGroup] }
// A form edit cannot redirect the grant to a different application's AD group.
routes.each { name, cn ->
  if (!(name ==~ /access:[A-Za-z][A-Za-z0-9]{0,47}/) || cn != "Portal-" + name.substring(7)) {
    throw new IllegalStateException("Unexpected directory group mapping for " + name)
  }
}

def session = GrouperSession.staticGrouperSession()
def sources = [SubjectFinder.getSource("ad")] as Set
def ldap = LdapSessionUtils.ldapSession()
def groupBase = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired("deployment.ldap.groupBase")
def people = new LdapName(SubjectConfig.retrieveConfig().propertyValueStringRequired(
  "subjectApi.source.ldap.search.searchSubject.param.base.value"))

def log = OtherJobScript.retrieveHib3GrouperLoaderLogNotNull()
log.insertCount = log.deleteCount = 0
def syncGroup = { name, cn ->
  def plan = LdapLoaderSearchResultCodes.callForLoader {
    def source = GroupFinder.findByName(session, name, true)
    def members = source.getMembers(Group.getDefaultList(), sources, null)
    if (source.name != name || members == null) throw new IllegalStateException("Cannot read " + name)
    def ids = members.collect { it.subjectId } as Set
    def subjects = ids ? SubjectFinder.findByIds(ids, "ad", false, true) : [:]

    // A new object with the old CN must not inherit application memberships.
    def target = "CN=" + cn + "," + groupBase
    if (requests[name].directoryId != source.id) throw new IllegalStateException("Check the binding of " + name)
    def key = FilterTemplate.encodeValue(GlobalIdentifier.toBytes(source.id))
    def rows = ldap.list("ad", groupBase, LdapSearchScope.ONELEVEL_SCOPE,
      "(&(objectClass=group)(mS-DS-ConsistencyGuid=" + key + "))", ["member", "objectGUID"] as String[], null)
    if (rows.size() != 1 || new LdapName(rows[0].dn) != new LdapName(target)) {
      throw new IllegalStateException("Check AD identity, name and delegation for " + cn)
    }
    byte[] objectId = rows[0].getAttribute("objectGUID").binaryValues.first()
    if (objectId.length != 16) throw new IllegalStateException("Invalid objectGUID for " + cn)
    def current = rows[0].getAttribute("member").stringValues.collect { new LdapName(it) } as Set
    // Check the backlink as well. AD can return member in ranges or omit it for an empty group.
    def filter = "(&(objectCategory=person)(objectClass=user)(mS-DS-ConsistencyGuid=*)(memberOf=" +
      FilterTemplate.encodeValue(target) + "))"
    def users = ldap.list("ad", people.toString(), LdapSearchScope.ONELEVEL_SCOPE, filter,
      ["mS-DS-ConsistencyGuid"] as String[], null)
    directoryChanges(name, people, ids, subjects, current, users) + [target: "<GUID=" + objectId.encodeHex() + ">"]
  }
  def changes = []
  def change = { type, dns ->
    if (!dns) return
    def attribute = new LdapAttribute("member")
    attribute.addStringValues(dns.collect { it.toString() })
    changes << new LdapModificationItem(type, attribute)
  }
  change(LdapModificationType.REMOVE_ATTRIBUTE, plan.remove)
  change(LdapModificationType.ADD_ATTRIBUTE, plan.add)
  if (changes) {
    // One atomic LDAP Modify per changed group, using explicit values only.
    ldap.internal_modifyHelper("ad", plan.target, changes)
    log.insertCount += plan.add.size()
    log.deleteCount += plan.remove.size()
  }
  if (plan.missing) {
    throw new IllegalStateException("Unresolved grants deferred for " + name + ". Missing AD accounts: " + plan.missing)
  }
}

def failures = [:]
routes.each { name, cn ->
  try {
    syncGroup(name, cn)
  } catch (Exception problem) {
    failures[name] = problem
  }
}
def summary = "Directory groups checked: ${routes.size()}, added: ${log.insertCount}, removed: ${log.deleteCount}"
log.jobMessage = summary
if (failures) {
  def error = new IllegalStateException(summary + ". Failed groups: " + failures.keySet().join(", "))
  failures.values().each { error.addSuppressed(it) }
  throw error
}
println summary
