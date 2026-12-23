import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.GrouperDataSource
import io.syscall.identity.grouper.SeatLedger

def actor = gsh_builtin_subject
def out = gsh_builtin_gshTemplateOutput
def action = gsh_input_action
def id = gsh_input_id?.trim()
if (actor.sourceId != "ad" || !GroupFinder.findByName(GrouperSession.staticGrouperSession(),
    "app:license:operators", true).hasMember(actor)) {
  out.addOutputLine("error", "라이선스 담당자만 처리할 수 있습니다.")
  return
}
def products = new GcDbAccess().sql("select service, title, fulfillment from ext.portal_seat_products").
  selectList(Map).collectEntries { [(it.service): it] }
def recover = action?.startsWith("recover:")
def publish = action?.startsWith("publish:")
def target = recover || publish || action?.startsWith("confirm:") ? action.split(":", 2)[1] : null
def valid = target ? (publish ? products[target]?.fulfillment == "manual" :
  products[target]?.fulfillment in ["manual", "groupBudget"]) : action in ["list", "approve", "apply"]
if (!valid) {
  out.addValidationLine("gsh_input_action", "작업을 선택하세요.")
  return
}
if (recover && !(id ==~ /[Rr]-[A-Fa-f0-9]{12}/)) {
  out.addValidationLine("gsh_input_id", "조회에서 한도 초과 대상자를 대조하고 R-로 시작하는 개별 반납 코드를 입력하세요.")
  return
}
if (target && !recover && !publish && !(id ==~ /[A-Fa-f0-9]{6}-[A-Fa-f0-9]{6}/)) {
  out.addValidationLine("gsh_input_id", "조회에서 마지막 사용자를 확인하고 해당 서비스의 반납 확인 코드를 입력하세요.")
  return
}
if (publish && id) {
  out.addValidationLine("gsh_input_id", "새 변경표를 만들려면 번호를 비우세요.")
  return
}
if (!target && (id || action in ["approve", "apply"]) && !(id ==~ /[1-9][0-9]{0,17}/)) {
  out.addValidationLine("gsh_input_id", "변경표 번호를 입력하세요.")
  return
}
def batch = !target && id ? id.toLong() : null
def readOnly = GrouperLoaderConfig.retrieveConfig().propertyValueBoolean("provisioner.membershipBudget.readOnly", true)
def show = { text -> out.addOutputLine(GrouperUtil.xmlEscape(text.toString())) }
// Historical records and confirmation codes keep the subject ID through a login rename.
def displayLogin = " left join ext.portal_ad_subjects using (subject_id)"
def employee = { row -> row.login ?: ("계정 조회 불가 (" + row.subject_id + ")") }
def title = { service, fulfillment ->
  (products[service]?.title ?: service) + (fulfillment == "groupBudget" ? " 월 예산" : " 좌석")
}
def changes = [ADD: "추가", UPDATE: "변경", REMOVE: "회수", REVIEW: "확인 필요"]
def states = [PENDING: "반영 대기", VERIFIED: "반영 확인", REVIEW: "자동 처리 보류", FAILED: "실패",
  EXPIRED: "만료", STALE: "원본 변경으로 보류"]
def details = { seat, cents ->
  (seat ?: "좌석 미입력") + " · " + (cents == null ? "월 한도 미입력" :
    "월 한도 " + BigDecimal.valueOf(cents as long, 2).toPlainString() + " USD")
}
try {
  if (recover) {
    if (readOnly && products[target].fulfillment == "groupBudget") {
      out.addOutputLine("error", "월 예산 원장이 읽기 전용입니다. 쓰기 설정을 확인한 뒤 다시 조회하세요.")
      return
    }
    batch = GrouperDataSource.ledger().recoverReturn(target, actor.id, id, !readOnly)
    show("한도 초과 건 중 한 명의 반납을 반영했습니다. 번호를 비우고 다시 조회해 남은 반납을 확인하세요.")
  } else if (publish) {
    batch = GrouperDataSource.ledger().publishManual(target)
  } else if (target) {
    def deadline = GrouperDataSource.ledger().confirmEmpty(target, actor.id, id)
    show(title(target, products[target].fulfillment) +
      " 반납을 확인했습니다. 처리 기한은 " + deadline + "입니다 (10분).")
    show(products[target].fulfillment == "manual" ? "기한 안에 새 변경표를 만들고 승인한 뒤 반영하세요." :
      "기한 안에 월 예산 동기화를 실행하세요. 서비스 접근 권한은 별도로 동기화됩니다.")
    return
  }
  if (action in ["approve", "apply"]) {
    def service = new GcDbAccess().sql("select target_id from license.change_plan where id = ? and fulfillment = 'manual' and not recovery").
      bindVars(batch).select(String)
    if (products[service]?.fulfillment != "manual") {
      out.addValidationLine("gsh_input_id", "수동 배정 변경표 번호를 입력하세요. 월 예산은 동기화 작업이 처리합니다.")
      return
    }
    if (action == "approve") GrouperDataSource.ledger().approveManual(service, batch, actor.id)
    else {
      def count = GrouperDataSource.ledger().applyManual(service, batch)
      show("이번에 반영을 확인한 " + products[service].title + " 좌석은 " + count + "건입니다.")
    }
  }
  if (!batch) {
    def excess = new GcDbAccess().sql("select * from license.excess_returns" + displayLogin +
      " order by target_id, login, subject_id").selectList(Map)
    if (excess) show("일괄 반납 한도를 넘었습니다. 인사 기록과 대조한 뒤 한 명씩 확정하세요.")
    excess.each { row ->
      def step = row.fulfillment == "groupBudget" && readOnly ? "월 예산 원장 읽기 전용" :
        "초과 반납 1건 확정 · " + row.target_id + " · 개별 반납 코드 " + row.code
      show(title(row.target_id, row.fulfillment) + " · 한도 초과 대상자 " + employee(row) +
        " · " + details(row.old_seat, row.old_cents) + " · " + step)
    }
    new GcDbAccess().sql("""select target_id, subject_id, login, old_seat, old_cents, revision from (
        select c.*, count(membership_id) over service as members,
          count(*) filter (where managed) over service as assigned
        from license.comparison c window service as (partition by target_id)
      ) current_seats""" + displayLogin + " where members = 0 and assigned = 1 and action = 'REMOVE' order by target_id").
      selectList(Map).each { row ->
        def product = products[row.target_id]
        if (!product) return
        def code = SeatLedger.confirmationCode(row.target_id, row.subject_id, row.revision)
        show(title(row.target_id, product.fulfillment) + " · 마지막 사용자 " + employee(row) +
          " · " + details(row.old_seat, row.old_cents) + " · 반납 확인 코드 " + code)
      }
  }
  def selected = batch ? "select * from license.change_plan where id = ?" :
    "select distinct on (target_id) * from license.change_plan order by target_id, id desc"
  def query = new GcDbAccess().sql("select p.*, a.login as approver_login from (" + selected +
    ") p left join ext.portal_ad_subjects a on a.subject_id = p.approved_by order by target_id")
  def plans = (batch ? query.bindVars(batch) : query).selectList(Map)
  if (!plans) show("조회할 변경표가 없습니다.")
  plans.each { plan ->
    def rows = new GcDbAccess().sql("select * from license.worklist" + displayLogin + " where plan_id = ? order by login, subject_id").
      bindVars(plan.id).selectList(Map)
    def removed = rows.count { it.action == "REMOVE" }
    show("#" + plan.id + " · " + title(plan.target_id, plan.fulfillment) + " · " + rows.size() + "건 (회수 " + removed + "건)")
    if (plan.recovery) show("일괄 반납 한도를 넘어 한 명만 따로 확정한 변경표입니다.")
    if (plan.fulfillment == "groupBudget") show("예산 원장만 표시합니다. 서비스 접근 권한은 별도로 동기화됩니다.")
    show("수집 " + plan.captured_at + " · 만료 " + plan.expires_at +
      (plan.approved_by ? " · 승인 " + (plan.approver_login ?: plan.approved_by) + " " + plan.approved_at : ""))
    rows.each { row ->
      def before = row.revision ? details(row.old_seat, row.old_cents) : "없음"
      def after = row.membership_id ? details(row.new_seat, row.new_cents) : "없음"
      show(employee(row) + " · " + changes[row.action] + " · " + before + " → " + after + " · " + states[row.status] +
        (row.revision && row.managed == false ? " · 외부 관리" : "") + (row.error ? " · " + row.error : ""))
    }
    show("SHA-256 " + plan.digest)
  }
} catch (RuntimeException ex) {
  out.addOutputLine("error", recover ?
    "개별 반납을 확인하지 못했습니다. 다시 조회해 한도 초과 여부와 대상자, 코드를 대조하세요." : target && !publish ?
    "반납을 확인하지 못했습니다. 다시 조회해 마지막 사용자와 반납 확인 코드를 대조하세요." :
    "처리하지 못했습니다. 조회에서 마지막 사용자 반납 여부, 변경표 번호, 승인 상태와 만료 시각을 확인하세요.")
}
