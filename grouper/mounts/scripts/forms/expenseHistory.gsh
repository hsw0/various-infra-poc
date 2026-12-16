import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess

if (gsh_builtin_subject.sourceId == "ad") {
  def rows = new GcDbAccess().sql("select * from portal_expense where applicant = ? order by id desc").
    bindVars(gsh_builtin_subject.id).selectList(Map)
  gsh_builtin_gshTemplateOutput.addOutputLine("내 신청 " + rows.size() + "건")
  rows.each { row ->
    gsh_builtin_gshTemplateOutput.addOutputLine(GrouperUtil.xmlEscape("#" + row.id + " · " + row.amount +
      "원 · " + row.purpose + " · " + row.reason + " · " + row.status + (row.reviewer ? " · " + row.reviewer : "")))
  }
}
