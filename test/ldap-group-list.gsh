import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.privs.PrivilegeHelper

def session = GrouperSession.startRootSession()
def team = GroupFinder.findByName(session, "access:org:" + System.getenv("TEST_TEAM"), false)
def admins = GroupFinder.findByName(session, "access:org:Grouper-Admin", true)
def wheel = GroupFinder.findByName(session, "etc:sysadmingroup", true)
def admin = SubjectFinder.findByIdAndSource("admin", "ad", true)
def restored = System.getenv("TEST_PHASE") == "restored"
assert wheel.hasImmediateMember(admins.toSubject())
assert admins.hasImmediateMember(admin) == restored
assert PrivilegeHelper.isWheelOrRoot(admin) == restored
if (restored) {
  assert team == null
} else {
  assert team.hasImmediateMember(SubjectFinder.findByIdAndSource("alice", "ad", true))
}
println "Verified directory loader phase " + System.getenv("TEST_PHASE")
