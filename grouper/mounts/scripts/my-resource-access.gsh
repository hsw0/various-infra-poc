import edu.internet2.middleware.grouper.permissions.PermissionFinder
import edu.internet2.middleware.grouper.permissions.PermissionProcessor

if (!(gsh_input_amount ==~ /[1-9][0-9]{0,9}/) || gsh_input_amount.toLong() > Integer.MAX_VALUE) {
  gsh_builtin_gshTemplateOutput.addValidationLine(
    "gsh_input_amount", "Enter a whole-won amount between 1 and 2147483647.")
} else {
  def decision = { resource, action, amount = null ->
    def finder = new PermissionFinder().
      addSubject(gsh_builtin_subject).
      addPermissionName("access:resources:" + resource).
      addAction(action).
      assignPermissionProcessor(PermissionProcessor.FILTER_REDUNDANT_PERMISSIONS_AND_ROLES_AND_PROCESS_LIMITS)
    if (amount != null) { finder.addLimitEnvVar("(int)amount", amount) }
    finder.hasPermission() ? "allowed" : "denied"
  }
  gsh_builtin_gshTemplateOutput.addOutputLine("Room A booking: " + decision("RoomA", "book"))
  gsh_builtin_gshTemplateOutput.addOutputLine("Room A management: " + decision("RoomA", "manage"))
  gsh_builtin_gshTemplateOutput.addOutputLine(
    "Expense approval: " + decision("OperatingExpense", "approve", gsh_input_amount))
}
