import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MembershipFinder
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.hibernate.AuditControl
import edu.internet2.middleware.grouper.hibernate.GrouperTransactionType
import edu.internet2.middleware.grouper.hibernate.HibernateSession
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.AdSubjectSource
import io.syscall.identity.grouper.GrouperDataSource
import io.syscall.identity.grouper.SeatLedger

def actor = gsh_builtin_subject
def input = GrouperUtil.objectMapper.readTree(gsh_input_request)
def action = input.path('action').asText()
def groupName = input.path('group').asText()
def id = input.path('id').asText()
def expectedSeat = input.path('expectedSeat')
def expectedCents = input.path('expectedCents')
def hasSeat = expectedSeat.isTextual() && !expectedSeat.asText().isBlank() &&
  expectedCents.isIntegralNumber() && expectedCents.canConvertToInt() && expectedCents.asInt() >= 0
def result = [status: 403]
def query = { sql, Object... args -> new GcDbAccess().sql(sql).bindVars(*args) }
def requests = """select id, coalesce((select group_name from ext.portal_seat_products p where p.service = r.service),
  'app:' || service || ':users') as "group", display_name as applicant,
  applicant as applicant_id, seat, cents, reason, state, decision_reason,
  previous->>'seat' as old_seat, (previous->>'cents')::bigint as old_cents,
  floor(extract(epoch from requested_at)*1000)::bigint as time"""
def describeRequest = { row, person ->
  row.remove('applicant_id')
  row.applicantLogin = person ? AdSubjectSource.login(person) : ''
  def department = person?.getAttributeValue('department')
  if (department) row.department = department
  def note = row.remove('decision_reason')
  if (note) row.decisionReason = note
}
def requestTable = ' from ext.portal_seat_requests r where '
// Resolve the current service approvers again at decision time, even if the inbox was already open.
def reviewable = 'id in (select id from ext.portal_pending_seat_approvers where approver = ?)'
def fields = """old_seat, old_cents,
  new_seat as seat, new_cents as cents, action"""
def changeFields = "select target_id as service, subject_id, login, revision, " + fields
def displayLogin = " left join ext.portal_ad_subjects using (subject_id)"
// Batch the directory lookup across requests, decisions and seat assignments.
def describePeople = { approvals, changes, history = [] ->
  def pending = history.any { it.state == 'pending' } ? query("""
    select p.id, p.approver from ext.portal_pending_seat_approvers p
    join ext.portal_seat_requests r using (id) where r.applicant = ?""", actor.id).selectList(Map) : []
  def ids = (approvals*.applicant_id + changes*.subject_id + pending*.approver + history*.reviewer.findAll()) as Set
  def people = ids ? SubjectFinder.findByIds(ids, 'ad', false, true) : [:]
  def byRequest = pending.groupBy { it.id }
  history.each { row ->
    describeRequest(row, actor)
    def reviewer = row.remove('reviewer')
    if (row.state == 'pending') {
      row.approvers = (byRequest[row.id] ?: []).collect { people[it.approver]?.name }.findAll().sort()
    } else if (reviewer) {
      row.decidedBy = people[reviewer]?.name ?: '계정 조회 불가'
    }
  }
  approvals.each { row ->
    row.applicant = people[row.applicant_id]?.name ?: row.applicant
    describeRequest(row, people[row.applicant_id])
    def blocked = row.remove('return_batch_full')
    if (row.seat == 'Return') row.returnBatchFull = blocked
  }
  changes.each { row ->
    row.subjectId = row.remove('subject_id')
    def revision = row.remove('revision')
    if (row.action == 'REMOVE') row.confirmationCode = SeatLedger.confirmationCode(row.service, row.subjectId, revision)
    def person = people[row.subjectId]
    row.login = person ? AdSubjectSource.login(person) : (row.login ?: '')
    row.name = person?.name ?: '계정 조회 불가'
  }
}

if (actor.sourceId == 'ad') {
  GrouperSession.internal_callbackRootGrouperSession { root ->
    def operator = action in ['list', 'preview', 'apply'] &&
      GroupFinder.findByName(root, 'app:license:operators', true).hasMember(actor)
    if (action == 'list') {
      def seats = query("select target_id as service, " + fields +
        " from license.comparison where source_id = 'ad' and subject_id = ?", actor.id).selectList(Map)
      seats.each { it.login = AdSubjectSource.login(actor) }
      def limit = input.path('historyLimit').asInt()
      def mine = requests + ', reviewer' + requestTable + 'applicant = ?'
      // Never hide an older request that the employee can still cancel.
      def history = (limit > 0 ? query(mine + " and state = 'pending' union all (" + mine +
        " and state <> 'pending' order by requested_at desc, id desc limit ?) order by time desc, id desc",
        actor.id, actor.id, limit) : query(mine + ' order by requested_at desc', actor.id)).selectList(Map)
      def approvals = query(requests + """, (select c.return_batch_full
        from ext.portal_pending_seat_checks c where c.id = r.id) as return_batch_full""" +
        requestTable + reviewable + ' order by requested_at', actor.id).selectList(Map)
      def manual = operator ? query("select service from ext.portal_seat_products where fulfillment = 'manual' order by service")
        .selectList(String) : []
      def changes = manual ? query(changeFields + " from license.comparison" + displayLogin +
        " where target_id in (select service from ext.portal_seat_products where fulfillment = 'manual')" +
        " and action is not null order by target_id, login, subject_id").selectList(Map) : []
      describePeople(approvals, changes, history)
      def finalReturns = manual ? query("""select target_id from license.comparison group by target_id
        having count(*) filter (where managed) = 1 and count(membership_id) = 0""").selectList(String) as Set : [] as Set
      def changesByService = changes.groupBy { it.service }
      def assignments = manual.collect { service ->
        [service: service, changes: changesByService[service] ?: [], finalReturn: finalReturns.contains(service)]
      }
      // Older Backstage versions can display a single manual service during a rollout.
      def legacy = assignments.size() == 1 ? assignments.first() : [changes: [], finalReturn: false]
      result = [status: 200, operator: operator, seats: seats, history: history,
        approvals: approvals, assignments: assignments, changes: legacy.changes, finalReturn: legacy.finalReturn]
      return null
    }

    def product = query('select service, fulfillment from ext.portal_seat_products where group_name = ?',
      groupName).selectList(Map).find()
    if (!product) return null
    def service = product.service
    // The operator reviews the server's snapshot for this manual service.
    if (action in ['preview', 'apply']) {
      if (!operator || product.fulfillment != 'manual') return null
      try {
        if (action == 'preview') {
          def last = input.path('confirmEmpty')
          def subjectId = input.path('expectedSubjectId').asText('').toLowerCase(Locale.ROOT)
          def code = input.path('confirmationCode').asText('')
          def confirm = last.asBoolean(false)
          if ((!last.isMissingNode() && !last.isBoolean()) ||
              (confirm && (!hasSeat || !(code ==~ /[A-Fa-f0-9]{6}-[A-Fa-f0-9]{6}/) ||
                !(subjectId ==~ /[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}/)))) {
            result = [status: 400]
            return null
          }
          def batch = GrouperDataSource.ledger().previewManual(service, actor.id,
            confirm ? subjectId : null, confirm ? expectedSeat.asText() : null, confirm ? expectedCents.asInt() : null,
            confirm ? code : null)
          def changes = query(changeFields + " from license.worklist" + displayLogin +
            " where plan_id = ? order by login, subject_id", batch).selectList(Map)
          describePeople([], changes)
          def digest = query("select digest from license.change_plan where id = ?", batch).select(String)
          result = [status: 200, id: batch.toString(), digest: digest, changes: changes]
        } else if (id ==~ /[1-9][0-9]{0,17}/) {
          def batch = id.toLong()
          def count = GrouperDataSource.ledger().approveAndApply(service, batch, input.path('digest').asText(), actor.id)
          result = [status: 200, applied: count]
        }
      } catch (IllegalStateException blocked) {
        if (blocked.cause instanceof java.sql.SQLException) throw blocked
        org.apache.commons.logging.LogFactory.getLog('portalLicenses').warn('Manual plan could not be processed for ' + service, blocked)
        result = [status: 409]
      }
      return null
    }
    if (action == 'request') {
      def reviewers = query('select subject_id from ext.portal_reviewers where group_name = ? and (sole or subject_id <> ?)',
        'app:approvers:' + service + 'Seats', actor.id).selectList(String) as Set
      if (!reviewers || !SubjectFinder.findByIds(reviewers, 'ad', false, true)) return null
      def reason = input.path('reason').asText('').strip()
      def seat = input.path('seat').asText()
      def amount = input.path('cents')
      if (!(hasSeat || (expectedSeat.isNull() && expectedCents.isNull())) ||
          !reason || reason.length() > 500 || !amount.isIntegralNumber() || !amount.canConvertToInt() ||
          !(seat == 'Return' ? amount.asInt() == 0 :
            query('select exists(select from license.seat_options where target_id = ? and seat = ? and ? between 0 and max_cents)',
              service, seat, amount.asInt()).select(Boolean))) {
        result = [status: 400]
        return null
      }
      // Compare what the employee saw and store the actual membership ID in the same statement.
      def expected = hasSeat ? [seat: expectedSeat.asText(), cents: expectedCents.asInt()] : [:]
      def added = query("""insert into ext.portal_seat_requests
          (service, applicant, display_name, seat, cents, reason, previous)
        select service, applicant, ?, seat, ?, ?, previous from ext.portal_seat_choices
        where service = ? and applicant = ? and seat = ? and ? between 0 and max_cents
          and previous - 'membership' = ?::jsonb
          and (previous->>'seat', (previous->>'cents')::bigint) is distinct from (seat, ?)
        on conflict do nothing""", actor.name, amount.asInt(), reason, service, actor.id, seat, amount.asInt(),
        GrouperUtil.objectMapper.writeValueAsString(expected), amount.asInt()).executeSql()
      result = [status: added == 1 ? 200 : 409]
    } else if (action == 'cancel') {
      def cancelled = query("""update ext.portal_seat_requests set state = 'cancelled', decided_at = clock_timestamp()
        where id = ? and service = ? and applicant = ? and state = 'pending'""", id, service, actor.id).executeSql()
      result = cancelled == 1 ? [status: 200] : [status: 409]
    } else if (action in ['approve', 'reject']) {
      def decision = input.path('decisionReason')
      def note = action == 'reject' ? decision.asText('').strip() : ''
      if (action == 'reject' && !decision.isMissingNode() && (!decision.isTextual() || !note || note.length() > 500)) {
        result = [status: 400]
        return null
      }
      def request = query("""select applicant, seat, cents, previous->>'membership' as membership
        from ext.portal_seat_requests
        where id = ? and service = ? and """ + reviewable,
        id, service, actor.id).selectList(Map).find()
      if (!request) return null
      // Use Grouper's JDBC transaction for the decision and the membership. An exception rolls both back.
      HibernateSession.callbackHibernateSession(GrouperTransactionType.READ_WRITE_OR_USE_EXISTING,
        AuditControl.WILL_NOT_AUDIT) { tx ->
        def state = action == 'approve' ? 'approved' : 'rejected'
        // BySqlStatic joins this Hibernate transaction. Use separate statements so a
        // wait for the ledger or membership finishes before the decision takes a snapshot.
        def sql = HibernateSession.bySqlStatic()
        if (state == 'approved') {
          sql.select(String, 'select pg_advisory_xact_lock(197732161, hashtext(?))', [service])
          if (request.membership && !sql.listSelect(String,
              'select id from grouper.grouper_memberships where id = ? for update', [request.membership])) {
            result = [status: 409]
            return null
          }
        }
        def changed = tx.hibernateSession.bySql().executeSql("""update ext.portal_seat_requests
          set state = ?, reviewer = ?, decision_reason = nullif(?, ''), decided_at = clock_timestamp()
          where id = ? and service = ? and state = 'pending'
            and (? = 'rejected' or id in (select id from ext.portal_pending_seat_checks where approvable))
            and """ + reviewable, [state, actor.id, note, id, service, state, actor.id])
        if (changed != 1) {
          result = [status: 409, returnBatchFull: state == 'approved' && request.seat == 'Return' &&
            sql.select(Integer, 'select count(*) from ext.portal_pending_seat_checks where id = ? and return_batch_full', [id]) > 0]
          return null
        }
        if (state == 'approved') {
          def group = GroupFinder.findByName(root, groupName, true)
          if (request.seat == 'Return') {
            // Returning an approved seat still works after the AD subject leaves.
            group.deleteMember(MembershipFinder.findByUuid(root, request.membership, true, true).member)
          } else {
            def person = SubjectFinder.findByIdAndSource(request.applicant, 'ad', true)
            group.addMember(person, false)
            def membership = group.getImmediateMembership(Group.getDefaultList(), person, true, true)
            def values = membership.getAttributeValueDelegate()
            def freeView = product.fulfillment == 'manual' && request.seat == 'View'
            if (freeView) values.assignValueInteger('app:license:monthlyLimitCents', 0L)
            values.assignValue('app:license:seatType', request.seat)
            if (!freeView) values.assignValueInteger('app:license:monthlyLimitCents', request.cents as Long)
          }
        }
        result = [status: 200]
        return null
      }
    }
    return null
  }
}
gsh_builtin_gshTemplateOutput.setWsOutput(result)
