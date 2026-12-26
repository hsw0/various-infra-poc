import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.attr.finder.AttributeDefFinder
import edu.internet2.middleware.grouper.attr.finder.AttributeDefNameFinder
import edu.internet2.middleware.grouper.cfg.GrouperConfig
import edu.internet2.middleware.grouper.ldap.LdapAttribute
import edu.internet2.middleware.grouper.ldap.LdapEntry
import edu.internet2.middleware.grouper.privs.AccessPrivilege
import edu.internet2.middleware.grouper.privs.PrivilegeHelper
import edu.internet2.middleware.grouper.service.ServiceRole
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import edu.internet2.middleware.subject.SourceUnavailableException
import edu.internet2.middleware.subject.SubjectNotFoundException
import io.syscall.identity.grouper.AdSubjectSource
import org.ldaptive.ad.SecurityIdentifier

def session = GrouperSession.startRootSession()
def rows = GrouperUtil.objectMapper.readValue(new File("/tmp/staff.json"), List)
// Compare the full roster, including contractors, with Samba's independent binary decoding.
def identities = System.getenv("AD_IDENTIFIERS").readLines()
assert identities.any { it.contains("@xwf.example.org ") }
def loginToId = identities.collectEntries { line ->
  def fields = line.split(" ")
  [(fields[0]): fields[4]]
}
assert loginToId.values().toSet().size() == identities.size()
def people = AdSubjectSource.byLogins(loginToId.keySet() + ["ALICE"])
assert people.keySet() == loginToId.keySet()
def byId = SubjectFinder.findByIds(loginToId.values(), "ad", false, true)
assert byId.keySet() == loginToId.values().toSet()
identities.each { line ->
  def (login, mail, expectedSid, expectedGuid, expectedConsistencyGuid) = line.split(" ")
  def person = people[login]
  assert person.id == expectedConsistencyGuid
  assert AdSubjectSource.login(byId[expectedConsistencyGuid]) == login
  assert SubjectFinder.findByIdentifierAndSource(mail, "ad", true, true).id == person.id
  assert person.getAttributeValue("mail") == mail
  assert person.getAttributeValue("objectSid") == expectedSid
  assert person.getAttributeValue("objectGUID") == expectedGuid
  assert person.getAttributeValue("mS-DS-ConsistencyGuid") == expectedConsistencyGuid
}
def catalog = GrouperUtil.objectMapper.readValue(new File("/run/configmaps/catalog/permissions.json"), Map)
def workflows = catalog.requests
def checkAssignments = { group, names ->
  assert group.members.collect { it.subjectId }.toSet() == names.collect { loginToId[it] }.toSet()
  assert group.members.every { it.subjectSourceId == "ad" && loginToId[it.subjectIdentifier2] == it.subjectId }
}
def operators = GroupFinder.findByName(session, "app:license:operators", true)
def activeAdmin = rows.any { it.login == "admin" && it.status == "active" }
checkAssignments(operators, catalog.licenseOperators + (activeAdmin ? ["admin"] : []))
catalog.products.findAll { it.seats }.each { product ->
  def reviewers = GroupFinder.findByName(session, "app:approvers:" + product.id + "Seats", true)
  checkAssignments(reviewers, product.approvers)
}
def forms = new GcDbAccess().sql("select * from ext.portal_workflow_forms").selectList(Map)
def requests = workflows.collect { name, request ->
  def target = GroupFinder.findByName(session, name, true)
  def form = GrouperWorkflowConfigService.getWorkflowConfig(target, request.form)
  def matching = forms.findAll { it.group_name == name && it.form_id == request.form }
  assert matching.size() == 1
  def row = matching.first()
  assert row.config == form.attributeAssignmentMarkerId && row.enabled == form.workflowConfigEnabled
  assert row.workflow_name == form.workflowConfigName && row.description == form.workflowConfigDescription
  assert row.approvals == form.workflowConfigApprovalsString
  def approval = form.workflowApprovalStates.getStateByName("groupManager")
  def reviewers = GroupFinder.findByName(session, "app:approvers:" + request.form, true)
  assert !approval.approverManagersOfGroupId && approval.approverGroupId == reviewers.id
  checkAssignments(reviewers, request.approvers)
  def eligible = request.eligible ? GroupFinder.findByName(session, request.eligible, true) : null
  [target, form, eligible]
}
def employees = GroupFinder.findByName(session, "access:org:Employee", true)
def targets = requests.collect { it[0] }
rows.each { row ->
  def login = row.login
  def active = row.status == "active"
  def person = people[login]
  assert person.getName() == row.display
  assert person.getAttributeValue("givenName") == row.given
  assert person.getAttributeValue("sn") == row.family
  assert person.getAttributeValue("mail") == login + "@example.org"
  assert person.getAttributeValue("department") == row.department
  assert person.getAttributeValue("title") == row.title
  def views = session.accessResolver.getPrivileges(targets, person, AccessPrivilege.VIEW_PRIVILEGES)
  targets.each { target ->
    assert !views[target].isEmpty() == target.canHavePrivilege(person, "view", false)
  }
  assert employees.hasMember(person) == active
  ["division", "department", "team"].each { level ->
    def name = "access:org:" + level + "-" + row[level]
    assert GroupFinder.findByName(session, name, true).hasMember(person) == active
  }
  if (login == "admin") return
  assert !PrivilegeHelper.isWheelOrRoot(person)
  if (!active) return
  requests.each { target, request, eligible ->
    def allowed = !eligible || eligible.hasMember(person)
    assert !views[target].isEmpty() == (allowed || target.hasMember(person))
    assert request.canSubjectInitiateWorkflow(person) == allowed
  }
}
def admin = SubjectFinder.findByIdentifierAndSource("admin@example.org", "ad", true)
def admins = GroupFinder.findByName(session, "access:org:Grouper-Admin", true)
def wheel = GroupFinder.findByName(session, "etc:sysadmingroup", true)
assert admins.hasImmediateMember(admin) == activeAdmin
assert GroupFinder.findByName(session, "app:services:administrators", true).hasImmediateMember(admin) == activeAdmin
if (activeAdmin) assert targets.every { it.hasImmediateMember(admin) }
assert wheel.hasImmediateMember(admins.toSubject())
assert !wheel.hasImmediateMember(admin)
assert PrivilegeHelper.isWheelOrRoot(admin) == activeAdmin
def alice = AdSubjectSource.byLogin("Alice")
def services = GrouperUtil.objectMapper.readValue(
  GrouperConfig.retrieveConfig().propertyValueStringRequired("portal.syscall.catalog"), Map).services
def serviceDef = AttributeDefFinder.findByName("app:services:serviceDef", true)
def aliceServices = new AttributeDefNameFinder().assignAttributeDefId(serviceDef.id)
  .assignSubject(alice).assignServiceRole(ServiceRole.user).findAttributeNames()*.extension
services.each { id, service ->
  assert aliceServices.contains(id) == service.groups.any { GroupFinder.findByName(session, it, true).hasMember(alice) }
}
def source = alice.getSource()
assert alice.id == loginToId.alice
assert !source.getSubject("alice", false)
assert !source.getSubjectByIdentifier(alice.id, false)
assert source.getSubject(alice.id.toUpperCase(), true).id == alice.id
assert source.getSubjectsByIds(["alice", alice.id.toUpperCase()]).keySet() == [alice.id.toUpperCase()].toSet()
assert source.getSubjectByIdentifier("alice", true).id == alice.id
assert source.getSubjectByIdentifier(alice.getAttributeValue("distinguishedName"), true).id == alice.id
assert source.search(alice.name).any { it.id == alice.id }
assert source.searchPage("alice").results.any { it.id == alice.id }
assert !AdSubjectSource.byLogins([])
try {
  AdSubjectSource.byLogins(["alice", "missing-test-login"])
  assert false : "A missing reviewer must stop the whole batch"
} catch (SubjectNotFoundException expected) { }
def entry = new LdapEntry("CN=Test")
entry.addAttribute(new LdapAttribute("sAMAccountName", "test"))
entry.addAttribute(new LdapAttribute("displayName", "Test"))
entry.addAttribute(new LdapAttribute("mail", "test@example.org"))
assert source.createSubject(entry) == null
def guidBytes = "33221100554477668899aabbccddeeff".decodeHex()
def guid = "00112233-4455-6677-8899-aabbccddeeff"
entry.addAttribute(new LdapAttribute("objectGUID", guidBytes))
entry.addAttribute(new LdapAttribute("objectSid", [1, 5, 0] as byte[]))
assert source.createSubject(entry) == null
// A migrated account keeps its original identifier even after its objectGUID changes.
def consistencyBytes = "00840e559be2d441a716446655440000".decodeHex()
def consistency = "550e8400-e29b-41d4-a716-446655440000"
entry.addAttribute(new LdapAttribute("mS-DS-ConsistencyGuid", consistencyBytes))
def invalidSid = source.createSubject(entry)
assert invalidSid.id == consistency && !invalidSid.getAttributeValue("objectSid")
def sid = "S-1-5-21-111-222-333-1105"
entry.addAttribute(new LdapAttribute("objectSid", SecurityIdentifier.toBytes(sid)))
def valid = source.createSubject(entry)
assert valid.id == consistency && AdSubjectSource.login(valid) == "test"
assert valid.getAttributeValue("objectSid") == sid
assert valid.getAttributeValue("objectGUID") == guid
assert valid.getAttributeValue("mS-DS-ConsistencyGuid") == consistency
assert entry.getAttribute("objectSid").getBinaryValues().size() == 1
def originalGuid = entry.getAttribute("objectGUID").getBinaryValues().first()
assert originalGuid.encodeHex().toString() == "33221100554477668899aabbccddeeff"
assert entry.getAttribute("mS-DS-ConsistencyGuid").getBinaryValues().first().encodeHex().toString() == "00840e559be2d441a716446655440000"
entry.addAttribute(new LdapAttribute("sAMAccountName", guid))
try {
  source.createSubject(entry)
  assert false : "A login cannot occupy the subject ID namespace"
} catch (IllegalArgumentException expected) { }
entry.addAttribute(new LdapAttribute("sAMAccountName", "New.Login"))
def renamed = source.createSubject(entry)
assert renamed.id == consistency && AdSubjectSource.login(renamed) == "new.login"
["objectGUID", "mS-DS-ConsistencyGuid"].each { name ->
  def original = entry.getAttribute(name)
  def multiple = new LdapAttribute(name, guidBytes)
  multiple.addBinaryValue(consistencyBytes)
  def badGuids = [multiple, new LdapAttribute(name, "unexpected text"),
    new LdapAttribute(name, new byte[15]), new LdapAttribute(name, new byte[17])]
  badGuids.each { bad ->
    entry.addAttribute(bad)
    if (name == "mS-DS-ConsistencyGuid") {
      try {
        source.createSubject(entry)
        assert false : "A broken identifier cannot resolve to a Grouper subject"
      } catch (SourceUnavailableException expected) { }
    } else {
      def person = source.createSubject(entry)
      assert person.id == consistency && !person.getAttributeValue(name)
      assert person.getAttributeValue("objectSid") == sid
    }
  }
  entry.addAttribute(original)
}
GrouperSession.stopQuietly(session)
GrouperSession.start(alice)
def bob = SubjectFinder.findByIdAndSource(loginToId.bob, "ad", true)
def ids = ["objectSid", "objectGUID", "mS-DS-ConsistencyGuid"].collect { bob.getAttributeValue(it) }
assert identities.contains("bob bob@example.org " + ids.join(" "))
println "Verified Grouper directory profiles, organization memberships and wheel privileges"
