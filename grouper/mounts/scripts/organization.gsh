import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.GroupSave
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MembershipFinder
import edu.internet2.middleware.grouper.Stem
import edu.internet2.middleware.grouper.StemFinder
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.loader.OtherJobScript
import edu.internet2.middleware.grouper.ldap.LdapLoaderSearchResultCodes
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils
import edu.internet2.middleware.grouper.membership.MembershipType
import edu.internet2.middleware.subject.config.SubjectConfig
import io.syscall.identity.grouper.AdIdentifiers
import javax.naming.ldap.LdapName

// Read both directions of the membership before changing Grouper. A missing GUID,
// a ranged member attribute or an incomplete search must never empty a group.
def organizationPlan(ldap, peopleBase, groupBase, existing, memberships, Closure findSubjects) {
  String attribute = "mS-DS-ConsistencyGuid"
  def seen = [] as Set
  def guid = { entry ->
    def id = AdIdentifiers.guid(entry.getAttribute(attribute))
    if (!seen.add(id)) throw new IllegalStateException("Duplicate AD consistency GUID " + id)
    id
  }
  def users = [:]
  def backlinks = [:].withDefault { [] as Set }
  ldap.list("ad", peopleBase, LdapSearchScope.ONELEVEL_SCOPE,
    "(&(objectCategory=person)(objectClass=user)(!(objectClass=computer))($attribute=*))",
    [attribute, "memberOf"] as String[], null).each { entry ->
    def dn = new LdapName(entry.dn)
    if (users.put(dn, guid(entry))) throw new IllegalStateException("Duplicate AD user " + dn)
    entry.getAttribute("memberOf").stringValues.each { backlinks[new LdapName(it)] << dn }
  }
  def userDns = users.collectEntries { dn, id -> [(id): dn] }
  def byId = existing.collectEntries { [(it.id): it] }
  def byName = existing.collectEntries { [(it.name.toLowerCase(Locale.ROOT)): it.id] }
  def groups = ldap.list("ad", groupBase, LdapSearchScope.ONELEVEL_SCOPE,
    "(&(objectClass=group)($attribute=*)(!(cn=*:*))" +
      "(|(cn=Grouper Admin)(cn=Employee)(cn=division-*)(cn=department-*)(cn=team-*)))",
    [attribute, "cn", "displayName", "member"] as String[], null)
  def plans = groups.collect { entry ->
    def id = guid(entry)
    def cn = entry.getAttribute("cn").stringValues.first()
    def name = "access:org:" + (cn == "Grouper Admin" ? "Grouper-Admin" : cn)
    def owner = byName.putIfAbsent(name.toLowerCase(Locale.ROOT), id)
    if (owner && owner != id) throw new IllegalStateException("AD group name reused with a different GUID: " + name)
    def target = byId[id]
    def display = entry.getAttribute("displayName").stringValues.find()?.strip() ?: cn
    def current = memberships[id] ?: []
    def members = entry.getAttribute("member").stringValues.collect { new LdapName(it) } as Set
    def linked = backlinks[new LdapName(entry.dn)]
    def desired = members.intersect(linked).collect { users[it] } as Set
    // A missing account only defers its own removal. A broken link affects the whole group.
    def visible = current.findAll { userDns.containsKey(it.subjectId) }
    def consistent = members == linked
    // The original path stays stable for policy references across a CN change.
    [id: id, target: target, name: target?.name ?: name, display: display.replace(":", "："),
      add: desired - current*.subjectId, remove: consistent ? visible.findAll { !desired.contains(it.subjectId) } : [],
      complete: consistent && visible.size() == current.size()]
  }
  // Resolve new members once across all groups, bypassing the subject cache.
  def ids = plans.collectMany { it.add } as Set
  def subjects = ids ? findSubjects(ids) : [:]
  plans.each { plan ->
    plan.add = plan.add.collect { id ->
      def person = subjects[id]
      def dn = person?.getAttributeValue("distinguishedName")
      if (dn && person.id == id && person.sourceId == "ad" && new LdapName(dn) == userDns[id]) return person
      plan.complete = false
      plan.remove = []
      null
    }.findAll()
  }
  // Both ACLs could be missing at once. An organization-wide clear requires review.
  def prior = memberships.values().sum(0) { group -> group.count { userDns.containsKey(it.subjectId) } }
  if (prior && !plans.any { it.add } && plans.sum(0) { it.remove.size() } == prior) {
    throw new IllegalStateException("No visible organization members. Check member and memberOf access in AD")
  }
  plans
}

def session = GrouperSession.staticGrouperSession()
def peopleBase = SubjectConfig.retrieveConfig().propertyValueStringRequired("subjectApi.source.ldap.search.searchSubject.param.base.value")
def groupBase = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired("deployment.ldap.groupBase")
def existing = StemFinder.findByName(session, "access:org", false)?.getChildGroups(Stem.Scope.ONE) ?: []
def memberships = [:].withDefault { [] }
if (existing) {
  new MembershipFinder().assignGroupIds(existing*.id).assignField(Group.getDefaultList()).
    assignMembershipType(MembershipType.IMMEDIATE).assignEnabled(true).addSourceId("ad").
    findMembershipsMembers().each { row -> memberships[row[1].id] << row[2] }
}
def plans = LdapLoaderSearchResultCodes.callForLoader {
  organizationPlan(LdapSessionUtils.ldapSession(), peopleBase, groupBase, existing, memberships) { ids ->
    SubjectFinder.findByIds(ids, "ad", false, true)
  }
}
def log = OtherJobScript.retrieveHib3GrouperLoaderLogNotNull()
log.totalCount = plans.size()
log.insertCount = log.deleteCount = 0
plans.each { plan ->
  def group = plan.target
  if (!group) {
    group = new GroupSave(session).assignUuid(plan.id).assignGroupNameToEdit(plan.name).assignName(plan.name).
      assignDisplayExtension(plan.display).assignCreateParentStemsIfNotExist(true).save()
  } else if (group.displayExtension != plan.display) {
    group.setDisplayExtension(plan.display)
    group.store()
  }
  plan.add.each { if (group.addMember(it, false)) log.insertCount++ }
  plan.remove.each { if (group.deleteMember(it, false)) log.deleteCount++ }
}
def ready = plans.findAll { it.complete }*.name as Set
def missing = existing*.name - plans*.name
def incomplete = plans*.name - ready
if (!plans || missing || incomplete) log.status = "WARNING"
log.jobMessage = "Organization groups ready=${ready.size()} added=${log.insertCount} removed=${log.deleteCount} " +
  "incomplete=${incomplete.take(10)} missing=${missing.take(10)}"
println log.jobMessage
return ready
