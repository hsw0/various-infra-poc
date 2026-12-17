import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.provisioning.ProvisioningObjectChangeAction
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2ApiCommands as Scim
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2User
import edu.internet2.middleware.grouper.app.scim2Provisioning.ScimSettings
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.AdSubjectSource

GrouperSession.startRootSession()
def read = { name -> GrouperUtil.objectMapper.readValue(new File('/run/secrets/' + name + '.json'), Map) }
def catalog = read('permissions')
def status = read('employment')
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

// This read-only projection is for the bundled SCIM server. Use the existing
// connector for changes. A login match can reveal a conflict, never authorize a PATCH.
def accounts = new GcDbAccess().connectionName('portalScim').sql("""select p.subject_id,
    a.login, a.service, a.workspace, a.user_id, a.member_id, a.active, array_to_json(a.group_names)::text as groups
  from jsonb_to_recordset(?::jsonb) p(subject_id varchar(126), login varchar(126), member_id varchar(126))
  join ext.portal_accounts a on a.member_id = p.member_id or lower(a.login) = p.login""").
  bindVars(GrouperUtil.objectMapper.writeValueAsString(people)).selectList(Map).groupBy { [it.subject_id, it.service] }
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
    def matches = accounts[[person.subject_id, service]] ?: []
    def account = matches.find()
    def label = login + " / " + service
    if (!previous && !account) {
      println label + " absent"
      return
    }
    try {
      if (matches.size() != 1 || !member || member != account.member_id ||
          (previous && (previous.member_id != member || previous.user_id != account.user_id))) {
        throw new IllegalStateException("Check the linked account IDs")
      }
      if (!previous && !account.active) {
        println label + " already inactive"
        return
      }
      def configId = service.replace('-', '_')
      def endpoint = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired(
        'grouper.wsBearerToken.' + configId + '.endpoint')
      if (endpoint != 'https://scim.poc.localhost:8443/ws/' + account.workspace + '/scim/v2') {
        throw new IllegalStateException("Only the bundled directory supports this reconciliation")
      }
      def groups = GrouperUtil.objectMapper.readValue(account.groups, List)
      // The worker can restore automatic Slack membership as soon as AD marks the employee active.
      if (resume && service == 'slack') groups.remove(catalog.slack.automaticGroup)
      if (resume && groups) throw new IllegalStateException("Wait for group removals before resuming")
      if (!previous && status.leave.contains(login)) {
        // Store intent first so an interrupted PATCH can be retried with the same IDs.
        query("""insert into ext.portal_paused_accounts(subject_id, login, service, member_id, user_id)
          values (?, ?, ?, ?, ?)""", person.subject_id, login, service, member, account.user_id).executeSql()
      }
      if (account.active != resume) {
        def settings = new ScimSettings(acceptHeader: 'application/scim+json',
          scimContentType: service == 'aws' ? 'application/json' : 'application/scim+json')
        def user = new GrouperScim2User(id: account.user_id, active: resume)
        Scim.patchScimUser(configId, user, [active: ProvisioningObjectChangeAction.update], settings)
        def actual = Scim.retrieveScimUser(configId, 'id', account.user_id, null, settings)
        if (actual?.id != account.user_id || actual.active != resume ||
            actual.externalId != member || actual.userName != account.login) {
          throw new IllegalStateException("SCIM status not confirmed")
        }
      }
      if (previous && !status.leave.contains(login)) {
        query('delete from ext.portal_paused_accounts where subject_id = ? and service = ?', person.subject_id, service).executeSql()
      }
      println label + (resume ? " resumed" : " inactive") + (groups ? ", group removal pending" : "")
    } catch (Exception failure) {
      failures << label + ": " + failure.message
    }
  }
}
if (failures) throw new IllegalStateException("Reconcile accounts and rerun startup: " + failures)
