import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceLogEntry
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceService as Workflows
import edu.internet2.middleware.grouper.hibernate.AuditControl
import edu.internet2.middleware.grouper.hibernate.GrouperTransactionType
import edu.internet2.middleware.grouper.hibernate.HibernateSession
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.AdSubjectSource

def root = GrouperSession.startRootSession()
def catalog = GrouperUtil.objectMapper.readValue(new File('/run/configmaps/catalog/permissions.json'), Map)
def status = GrouperUtil.objectMapper.readValue(new File('/run/secrets/employment.json'), Map)
def query = { sql, Object... args -> new GcDbAccess().sql(sql).bindVars(*args) }
def people = AdSubjectSource.byLogins(status.leave + status.departed)
def employees = GroupFinder.findByName(root, 'access:org:Employee', true)
people.each { login, subject ->
  if (employees.hasImmediateMember(subject)) {
    throw new IllegalStateException("Check the AD account and Employee membership for " + login)
  }
}

// A workflow in 'complete' can still be replayed by the mail job. Stop it
// before removing its grant. Grouper skips 'exception' on subsequent passes.
def groups = (catalog.requests.keySet() + catalog.products.findAll { it.seats }*.group).collect {
  GroupFinder.findByName(root, it, true)
}
people.each { login, subject ->
  def applications = query("""select id, group_name from ext.portal_workflow_applications
    where applicant = ? and (state in ('initiate','groupManager') or applying)""", subject.id).
    selectList(Map).findAll { catalog.requests.containsKey(it.group_name) }
  def removed = []
  def cancelled = 0
  HibernateSession.callbackHibernateSession(GrouperTransactionType.READ_WRITE_OR_USE_EXISTING,
    AuditControl.WILL_NOT_AUDIT) { tx ->
    applications.each { row ->
      def application = Workflows.getWorkflowInstance(row.id)
      application.workflowInstanceState = 'exception'
      application.workflowInstanceError = '재직 상태 변경으로 신청을 종료했습니다.'
      application.workflowInstanceLastUpdatedMillisSince1970 = System.currentTimeMillis()
      application.grouperWorkflowInstanceLogEntries.logEntries.add(
        GrouperWorkflowInstanceLogEntry.createLogEntry(null, new Date(), 'exception', 'workflowStateChange'))
      Workflows.saveOrUpdateWorkflowInstance(application, application.ownerGrouperObject)
    }
    cancelled = tx.hibernateSession.bySql().executeSql("""update ext.portal_seat_requests
      set state = 'cancelled', decided_at = clock_timestamp()
      where applicant = ? and state = 'pending'""", [subject.id])
    groups.each { group ->
      if (group.hasImmediateMember(subject)) {
        group.deleteMember(subject, false)
        removed << group.name
      }
    }
    return null
  }
  def ledger = query("""select target_id, action from license.comparison
    where subject_id = ? and old_seat is not null""", subject.id).selectList(Map)
  println "Employment ${login}: closed=${applications.size()}, cancelledSeats=${cancelled}, removed=${removed}, ledger=${ledger}"
}
