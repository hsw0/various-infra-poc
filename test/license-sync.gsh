// Run only on a dedicated installation. The override is local to this GSH process.
import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.loader.GrouperLoader
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.hooks.logic.HookVeto
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.AdSubjectSource
import io.syscall.identity.grouper.GrouperDataSource
import io.syscall.identity.grouper.SeatLedger

def session = GrouperSession.startRootSession()
def config = GrouperLoaderConfig.retrieveConfig()
def chatgpt = GroupFinder.findByName(session, "app:chatgpt:users", true)
def figma = GroupFinder.findByName(session, "app:figma:users", true)
// Keep minji.kim untouched for the browser test's first SCIM grant, even if a job runs now.
def people = AdSubjectSource.byLogins(["bob", "hana.lee", "noah.baek"])
people.each { login, person ->
  assert AdSubjectSource.login(person) == login
  assert UUID.fromString(person.id).toString() == person.id
  assert person.getAttributeValue("mS-DS-ConsistencyGuid") == person.id
}
def operator = people.bob
def guest = people["hana.lee"]
def recovered = people["noah.baek"]
def query = { sql, Object... args -> new GcDbAccess().sql(sql).bindVars(*args).selectList(Map) }
def extra = query("select group_id from license.budget_targets where target_id = 'test-forecast'").find()
def forecast = extra ? GroupFinder.findByUuid(session, extra.group_id, true) : null
def confirmLast = { String service ->
  def rows = query("select subject_id, revision from license.comparison where target_id = ? and action = 'REMOVE'", service)
  assert rows.size() == 1
  def code = SeatLedger.confirmationCode(service, rows[0].subject_id, rows[0].revision)
  GrouperDataSource.ledger().confirmEmpty(service, operator.id, code)
}
def latest = "(select max(id) from license.change_plan where target_id = 'chatgpt')"
def chatgptChanges = {
  query("select subject_id, action, status from license.worklist where managed is not false and plan_id = " + latest)
}
def actual = { Group group = chatgpt ->
  query("""select subject_id, seat, cents from license.budget_seats join license.comparison using (group_id, subject_id)
    where group_id = ? and managed order by subject_id""", group.id)
}
def external = {
  query("""select target_id, subject_id, old_seat, old_cents, revision from license.comparison
    where target_id in ('chatgpt','test-forecast') and not managed order by target_id, subject_id""")
}
def emptySeats = {
  query("""select subject_id from license.comparison where target_id = 'figma'
    or (target_id in ('chatgpt','test-forecast') and managed is not false)""").empty
}
def full = {
  GrouperLoader.runOnceByJobNameLocallyAndAssertSuccess("OTHER_JOB_membershipBudgetFull")
  chatgptChanges()
}
def figmaPlan = {
  def latestId = "select coalesce(max(id), 0) from license.change_plan where target_id = 'figma'"
  def before = new GcDbAccess().sql(latestId).select(Long)
  GrouperLoader.runOnceByJobNameLocallyAndAssertSuccess("OTHER_JOB_manualSeatPlans")
  def after = new GcDbAccess().sql(latestId).select(Long)
  assert after > before : "The Figma job did not publish a new plan"
  after
}
def expectVeto = { Closure update ->
  try {
    update()
    assert false: "Invalid license value saved"
  } catch (RuntimeException ex) {
    Throwable cause = ex
    while (cause && !(cause instanceof HookVeto)) cause = cause.cause
    assert cause
  }
}
def verify = {
  def readOnly = "provisioner.membershipBudget.readOnly"
  def seat = "app:license:seatType"
  def cents = "app:license:monthlyLimitCents"
  assert config.propertyValueBoolean(readOnly, false)
  assert GroupFinder.findByName(session, "app:license:operators", true).hasMember(operator)
  assert query("select login from ext.portal_ad_subjects where subject_id = ?", operator.id) == [[login: "bob"]]
  assert [chatgpt, figma, forecast].every { !it || it.getMemberships(false).empty } : "Run on empty license groups only"
  assert emptySeats() : "Existing seats must be preserved"
  def unchanged = external()
  assert !unchanged.any { it.subject_id in [guest.id, recovered.id] } : "Test users already have external budgets"
  assert query("""select 1 from ext.portal_seat_requests where state = 'pending'
    and service in ('chatgpt','figma','test-forecast') limit 1""").empty :
    "Run on an empty seat request queue only"
  assert query("""select 1 from license.worklist where expires_at > clock_timestamp() and managed is not false
    and target_id in ('chatgpt','figma','test-forecast')
    and status in ('PENDING', 'FAILED', 'REVIEW') limit 1""").empty : "Existing plans must be preserved"

  def proposal
  figma.addMember(guest, true)
  try {
    def values = figma.getImmediateMembership(Group.getDefaultList(), guest, true, true).getAttributeValueDelegate()
    expectVeto { values.assignValue(seat, "Enterprise") }
    values.assignValue(seat, "View")
    values.assignValueInteger(cents, 0L)
    expectVeto { values.assignValueInteger(cents, 1L) }
    values.assignValue(seat, "Dev")
    values.assignValueInteger(cents, 1500L)
    expectVeto { values.assignValue(seat, "View") }
    values.assignValueInteger(cents, 0L)
    values.assignValue(seat, "View")
    assert query("select subject_id, new_seat, new_cents::text as cents from license.comparison where target_id = 'figma'") ==
      [[subject_id: guest.id, new_seat: "View", cents: "0"]]
    proposal = figmaPlan()
    assert query("""select subject_id, login, action, status, new_seat, new_cents::text as cents
      from license.worklist join ext.portal_ad_subjects using (subject_id)
      where plan_id = ? and approved_at is null""", proposal) ==
      [[subject_id: guest.id, login: "hana.lee", action: "ADD", status: "PENDING", new_seat: "View", cents: "0"]]
    try {
      GrouperDataSource.ledger().applyBudget("figma", proposal, GrouperUtil.jsonConvertToNoWrap([(guest.id): "ADD"]))
      assert false : "The budget job applied a manual Figma proposal"
    } catch (IllegalStateException failure) {
      assert !failure.cause && failure.message.contains("unapproved") : failure
    }
    assert query("select subject_id from license.comparison where target_id = 'figma' and revision is not null").empty :
      "Publishing a Figma plan must not assign seats"
  } finally {
    figma.deleteMember(guest, false)
    // Supersede the unapproved proposal through the real job, preserving the audit history.
    assert query("select subject_id from license.comparison where target_id = 'figma'").empty
    def cleared = figmaPlan()
    assert query("select subject_id from license.worklist where plan_id = ?", cleared).empty
    if (proposal) {
      assert query("select subject_id, status from license.worklist where plan_id = ?", proposal) ==
        [[subject_id: guest.id, status: "EXPIRED"]]
    }
  }

  chatgpt.addMember(guest, true)
  try {
    def values = chatgpt.getImmediateMembership(Group.getDefaultList(), guest, true, true).getAttributeValueDelegate()
    expectVeto { values.assignValue(seat, "Full") }
    expectVeto { values.assignValueInteger(cents, -1L) }
    expectVeto { values.assignValueInteger(cents, 2147483648L) }
    values.assignValue(seat, "Enterprise")
    assert full() == [[subject_id: guest.id, action: "REVIEW", status: "REVIEW"]]
    values.assignValueInteger(cents, 6000L)
    assert full() == [[subject_id: guest.id, action: "ADD", status: "PENDING"]]
    assert actual().empty
    config.propertiesOverrideMap().put(readOnly, "false")
    if (forecast) {
      forecast.addMember(guest, true)
      def second = forecast.getImmediateMembership(Group.getDefaultList(), guest, true, true).getAttributeValueDelegate()
      second.assignValue(seat, "View")
      second.assignValueInteger(cents, 500L)
    }
    assert full() == [[subject_id: guest.id, action: "ADD", status: "VERIFIED"]]
    assert actual() == [[subject_id: guest.id, seat: "Enterprise", cents: "6000"]]
    values.assignValueInteger(cents, 7500L)
    def updated = [[subject_id: guest.id, action: "UPDATE", status: "VERIFIED"]]
    if (forecast) {
      // The same subject has separate budgets. One unconfirmed final return must not stop the other update.
      def second = [[subject_id: guest.id, seat: "View", cents: "500"]]
      assert actual(forecast) == second
      forecast.deleteMember(guest, true)
      try {
        full()
        assert false : "An unconfirmed final return must be reported"
      } catch (RuntimeException blocked) {
        assert chatgptChanges() == updated : blocked
      }
      assert actual(forecast) == second
      confirmLast("test-forecast")
      assert full().empty
      assert actual(forecast).empty
    } else {
      assert full() == updated
    }
    assert actual() == [[subject_id: guest.id, seat: "Enterprise", cents: "7500"]]
    assert full().empty

    // Simulate a worker stopping after the ledger commits but before Grouper records the insert.
    chatgpt.addMember(recovered, true)
    try {
      def restored = chatgpt.getImmediateMembership(Group.getDefaultList(), recovered, true, true).getAttributeValueDelegate()
      restored.assignValue(seat, "Enterprise")
      restored.assignValueInteger(cents, 4500L)
      def ledger = GrouperDataSource.ledger()
      def plan = ledger.publish("chatgpt")
      assert ledger.applyBudget("chatgpt", plan, GrouperUtil.jsonConvertToNoWrap([(recovered.id): "ADD"])) == 1
      assert full().empty
      assert actual().find { it.subject_id == recovered.id }?.cents == "4500"
    } finally {
      chatgpt.deleteMember(recovered, false)
    }
    assert full() == [[subject_id: recovered.id, action: "REMOVE", status: "VERIFIED"]]
    assert actual() == [[subject_id: guest.id, seat: "Enterprise", cents: "7500"]]
  } finally {
    if (forecast) {
      forecast.deleteMember(guest, false)
      if (actual(forecast)) confirmLast("test-forecast")
    }
    chatgpt.deleteMember(guest, false)
    if (actual()) {
      assert actual()*.subject_id == [guest.id] && chatgpt.getMemberships(false).empty
      confirmLast("chatgpt")
      assert full() == [[subject_id: guest.id, action: "REMOVE", status: "VERIFIED"]]
    }
    config.propertiesOverrideMap().remove(readOnly)
  }
  assert emptySeats()
  assert external() == unchanged
  println "Verified Figma manual approval, ChatGPT read-only mode, budget updates, recovery and removal"
  if (forecast) println "Verified independent ChatGPT and test-forecast budgets for the same AD subject"
}
verify()
