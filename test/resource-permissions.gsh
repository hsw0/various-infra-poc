import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MemberFinder
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.permissions.PermissionFinder
import edu.internet2.middleware.grouper.permissions.PermissionProcessor

def session = GrouperSession.startRootSession()
def user = { id -> SubjectFinder.findByIdAndSource(id, "ad", true) }
def allowed = { person, action, resource, amount = null ->
  def check = new PermissionFinder().
    addSubject(person).
    addAction(action).
    addPermissionName("access:resources:" + resource).
    assignPermissionProcessor(PermissionProcessor.FILTER_REDUNDANT_PERMISSIONS_AND_ROLES_AND_PROCESS_LIMITS)
  if (amount != null) { check.addLimitEnvVar("(int)amount", amount.toString()) }
  check.hasPermission()
}
def phase = System.getenv("ROOM_PHASE")
assert phase in ["before", "after"]
def minji = user("minji.kim")
def bob = user("bob")
def jiwon = user("jiwon.kwon")
assert allowed(minji, "book", "RoomA") == (phase == "after")
assert !allowed(minji, "manage", "RoomA")
assert allowed(bob, "manage", "RoomA")
assert allowed(bob, "book", "RoomA")
assert allowed(minji, "approve", "OperatingExpense", 499999) == (phase == "after")
assert allowed(minji, "approve", "OperatingExpense", 500000) == (phase == "after")
assert !allowed(minji, "approve", "OperatingExpense", 500001)
assert !allowed(bob, "approve", "OperatingExpense", 1)
assert MemberFinder.findBySubject(session, jiwon, true).
  getAttributeValueDelegate().
  retrieveValueString("access:resources:CostCenter") == "FIN-OPS"
def approvers = GroupFinder.findByName(session, "access:roles:ExpenseApprovers", true)
def expenseAccess = GroupFinder.findByName(session, "access:ExpenseAccess", true).toSubject()
assert approvers.getImmediateMembership(Group.getDefaultList(), expenseAccess, true, true).
  getAttributeValueDelegate().
  retrieveValueString("access:resources:DelegationReference") == "FIN-001"
println "Resource permission checks passed"
