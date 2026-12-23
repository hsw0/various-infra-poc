import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.provisioning.ProvisioningObjectChangeAction
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2ApiCommands as Scim
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2User
import edu.internet2.middleware.grouper.app.scim2Provisioning.ScimSettings
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.AdSubjectSource
import io.syscall.identity.grouper.ScimDirectory

GrouperSession.startRootSession()
def catalog = GrouperUtil.objectMapper.readValue(new File('/run/configmaps/catalog/permissions.json'), Map)
def automaticGroups = (catalog.automaticServices ?: (catalog.slack ?
  [[id: 'slack', accountProvisioningGroup: catalog.slack.automaticGroup]] : [])).
  collectEntries { service -> [(service.id): service.accountProvisioningGroup] }
def status = GrouperUtil.objectMapper.readValue(new File('/run/secrets/employment.json'), Map)
def inactive = AdSubjectSource.byLogins(status.leave + status.departed).collectEntries { login, subject ->
  [(subject.id): login]
}
def query = { sql, Object... args -> new GcDbAccess().sql(sql).bindVars(*args) }
def paused = query('select * from ext.portal_paused_accounts').selectList(Map).groupBy { it.subject_id }
def subjects = inactive.keySet() + paused.keySet()
def members = query("""select m.subject_id, m.id as member_id, e.login from grouper.grouper_members m
  left join ext.portal_employees e on e.subject_id = m.subject_id
  where m.subject_source = 'ad' and m.subject_id in (select jsonb_array_elements_text(?::jsonb))""",
  GrouperUtil.objectMapper.writeValueAsString(subjects)).selectList(Map).collectEntries { [(it.subject_id): it] }
def people = subjects.collect { id ->
  [subject_id: id, login: inactive[id] ?: members[id]?.login, member_id: members[id]?.member_id]
}

def failures = []
people.each { person ->
  def login = person.login
  def member = person.member_id
  def resume = !inactive.containsKey(person.subject_id)
  def history = paused[person.subject_id] ?: []
  if (!login) {
    failures << history.first().login + ": confirm Employee membership before resuming"
    return
  }
  // On return, only touch the services this workflow suspended.
  def services = resume ? history*.service : (catalog.directories.values()*.service + history*.service).toSet()
  services.each { service ->
    def previous = history.find { it.service == service }
    def label = login + " / " + service
    try {
      def directory = new ScimDirectory(service)
      def account = directory.account(member, login)
      if (!previous && !account) {
        println label + " absent"
        return
      }
      if (!account || !member || (previous && (previous.member_id != member || previous.user_id != account.id()))) {
        throw new IllegalStateException("Check the linked account IDs")
      }
      if (!previous && !account.active()) {
        println label + " already inactive"
        return
      }
      def configId = service.replace('-', '_')
      if (resume) {
        def groups = directory.groups(account.id())
        // The worker can restore organizational membership as soon as AD marks the employee active.
        if (automaticGroups.containsKey(service)) groups.remove(automaticGroups[service])
        if (groups) throw new IllegalStateException("Wait for group removals before resuming")
      }
      if (!previous && status.leave.contains(login)) {
        // Store intent first so an interrupted PATCH can be retried with the same IDs.
        query("""insert into ext.portal_paused_accounts(subject_id, login, service, member_id, user_id)
          values (?, ?, ?, ?, ?)""", person.subject_id, login, service, member, account.id()).executeSql()
      }
      if (account.active() != resume) {
        def settings = new ScimSettings(acceptHeader: 'application/scim+json',
          scimContentType: service == 'aws' ? 'application/json' : 'application/scim+json')
        def user = new GrouperScim2User(id: account.id(), active: resume)
        Scim.patchScimUser(configId, user, [active: ProvisioningObjectChangeAction.update], settings)
        def actual = directory.account(member, login)
        if (!actual || actual.id() != account.id() || actual.active() != resume || actual.login() != account.login()) {
          throw new IllegalStateException("SCIM status not confirmed")
        }
      }
      if (previous && !status.leave.contains(login)) {
        query('delete from ext.portal_paused_accounts where subject_id = ? and service = ?', person.subject_id, service).executeSql()
      }
      // A membership API outage must not prevent deactivation.
      def pending = !resume && directory.groups(account.id())
      println label + (resume ? " resumed" : " inactive") + (pending ? ", group removal pending" : "")
    } catch (Exception failure) {
      failures << label + ": " + failure.message
    }
  }
}
if (failures) throw new IllegalStateException("Reconcile accounts and rerun startup: " + failures)
