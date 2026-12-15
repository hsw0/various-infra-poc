import edu.internet2.middleware.grouper.permissions.PermissionFinder
import edu.internet2.middleware.grouper.permissions.PermissionProcessor
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess

def actor = gsh_builtin_subject
def out = gsh_builtin_gshTemplateOutput
def allowed = { amount ->
  new PermissionFinder().addSubject(actor).addAction("approve").
    addPermissionName("access:resources:OperatingExpense").addLimitEnvVar("(int)amount", amount.toString()).
    assignPermissionProcessor(PermissionProcessor.FILTER_REDUNDANT_PERMISSIONS_AND_ROLES_AND_PROCESS_LIMITS).
    hasPermission()
}
if (actor.sourceId != "ad") {
  out.addOutputLine("error", "직원 계정으로 로그인하세요.")
} else if (gsh_input_action == "조회") {
  def show = { row ->
    out.addOutputLine(GrouperUtil.xmlEscape("#" + row.id + " · " + row.applicant + " · " + row.amount +
      "원 · " + row.purpose + " · " + row.reason + " · " + row.status +
      (row.reviewer ? " · " + row.reviewer : "")))
  }
  if (allowed(1)) {
    def pending = new GcDbAccess().sql("select * from portal_expense where applicant <> ? and status = '대기' order by id").
      bindVars(actor.id).selectList(Map).findAll { allowed(it.amount) }
    out.addOutputLine("내가 결재할 신청 " + pending.size() + "건")
    pending.each(show)
  }
} else if (!(gsh_input_action in ["승인", "반려"]) || !(gsh_input_id ==~ /[1-9][0-9]{0,17}/)) {
  out.addValidationLine("gsh_input_id", "처리할 신청 번호를 입력하세요.")
} else {
  def id = gsh_input_id.toLong()
  def amount = new GcDbAccess().sql("select amount from portal_expense where id = ? and applicant <> ? and status = '대기'").
    bindVars(id, actor.id).select(Integer)
  def updated = amount != null && allowed(amount) && new GcDbAccess().sql(
    "update portal_expense set status = ?, reviewer = ?, decided_at = now() " +
    "where id = ? and status = '대기' and applicant <> ? and amount = ?").
    bindVars(gsh_input_action, actor.id, id, actor.id, amount).executeSql() == 1
  out.addOutputLine(updated ? "success" : "error", updated ? "#" + id + " " + gsh_input_action : "처리할 수 없는 신청입니다.")
}
