import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.privs.PrivilegeHelper

def session = GrouperSession.startRootSession()
def rows = new File("/tmp/staff.psv").readLines("UTF-8").drop(1)
def workflows = [VPN: "vpnAccess", Reporting: "reportingAccess",
  RoomAAccess: "roomABooking", ExpenseAccess: "expenseApproval"]
def requests = workflows.collect { name, id ->
  def target = GroupFinder.findByName(session, "access:" + name, true)
  [target, GrouperWorkflowConfigService.getWorkflowConfig(target, id)]
}
rows.each { line ->
  def (login, given, family, display, division, department, team, title) = line.split(/\|/)
  def person = SubjectFinder.findByIdentifierAndSource(login + "@example.org", "ad", true)
  assert person.getName() == display
  assert person.getAttributeValue("givenName") == given
  assert person.getAttributeValue("sn") == family
  assert person.getAttributeValue("mail") == login + "@example.org"
  assert person.getAttributeValue("department") == department
  assert person.getAttributeValue("title") == title
  ["division-" + division, "department-" + department, "team-" + team].each { name ->
    assert GroupFinder.findByName(session, "access:org:" + name, true).hasMember(person)
  }
  assert !PrivilegeHelper.isWheelOrRoot(person)
  requests.each { target, request ->
    assert target.canHavePrivilege(person, "view", false)
    assert request.canSubjectInitiateWorkflow(person)
  }
}
def admin = SubjectFinder.findByIdentifierAndSource("admin@example.org", "ad", true)
def admins = GroupFinder.findByName(session, "access:org:Grouper-Admin", true)
def wheel = GroupFinder.findByName(session, "etc:sysadmingroup", true)
assert admins.hasImmediateMember(admin)
assert wheel.hasImmediateMember(admins.toSubject())
assert !wheel.hasImmediateMember(admin)
assert PrivilegeHelper.isWheelOrRoot(admin)
def bookers = GroupFinder.findByName(session, "access:roles:RoomABookers", true)
def roomAccess = GroupFinder.findByName(session, "access:RoomAAccess", true)
assert bookers.hasImmediateMember(roomAccess.toSubject())
println "Verified Grouper directory profiles, organization memberships and wheel privileges"
