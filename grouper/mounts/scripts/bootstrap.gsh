import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GroupSave
import edu.internet2.middleware.grouper.GrouperSession

def session = GrouperSession.startRootSession()
def ready = evaluate(new File("/run/grouper/scripts/organization.gsh"))
if (!ready.containsAll(["access:org:Employee", "access:org:Grouper-Admin"])) {
  throw new IllegalStateException("Wait for the AD identities and memberships of Employee and Grouper Admin")
}

def wheel = new GroupSave(session).assignName("etc:sysadmingroup").assignCreateParentStemsIfNotExist(true).save()
def admins = GroupFinder.findByName(session, "access:org:Grouper-Admin", true)
wheel.addMember(admins.toSubject(), false)
