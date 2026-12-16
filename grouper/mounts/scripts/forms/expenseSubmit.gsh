import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess

def out = gsh_builtin_gshTemplateOutput
def purpose = gsh_input_purpose?.trim()
def reason = gsh_input_reason?.trim()
if (gsh_builtin_subject.sourceId != "ad") {
  out.addOutputLine("error", "직원 계정으로 로그인하세요.")
} else if (!(gsh_input_amount ==~ /[1-9][0-9]{0,9}/) || gsh_input_amount.toLong() > Integer.MAX_VALUE) {
  out.addValidationLine("gsh_input_amount", "1원부터 2,147,483,647원까지 정수로 입력하세요.")
} else if (!purpose || purpose.size() > 100) {
  out.addValidationLine("gsh_input_purpose", "용도를 1~100자로 입력하세요.")
} else if (!reason || reason.size() > 500) {
  out.addValidationLine("gsh_input_reason", "사유를 1~500자로 입력하세요.")
} else {
  def id = new GcDbAccess().sql(
    "insert into portal_expense (applicant, amount, purpose, reason) values (?, ?, ?, ?) returning id").
    bindVars(gsh_builtin_subject.id, gsh_input_amount.toInteger(), purpose, reason).select(Long)
  out.addOutputLine("운영비 신청 #" + id + " 접수")
}
