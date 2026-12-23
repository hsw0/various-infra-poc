import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MemberFinder
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowApprovalStates
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfig
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowSettings
import edu.internet2.middleware.grouper.attr.finder.AttributeDefFinder
import edu.internet2.middleware.grouper.attr.finder.AttributeDefNameFinder
import edu.internet2.middleware.grouper.cfg.GrouperConfig
import edu.internet2.middleware.grouper.hibernate.AuditControl
import edu.internet2.middleware.grouper.hibernate.GrouperTransactionType
import edu.internet2.middleware.grouper.hibernate.HibernateSession
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils
import edu.internet2.middleware.grouper.privs.AccessPrivilege
import edu.internet2.middleware.grouper.service.ServiceRole
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import edu.internet2.middleware.subject.SubjectNotFoundException
import io.syscall.identity.grouper.AdIdentifiers
import io.syscall.identity.grouper.AdSubjectSource
import io.syscall.identity.grouper.ScimAttributes
import io.syscall.identity.grouper.ScimDirectory
import javax.naming.ldap.LdapName
import org.ldaptive.FilterTemplate
import org.ldaptive.ad.GlobalIdentifier

def actor = gsh_builtin_subject
def input = GrouperUtil.objectMapper.readTree(gsh_input_request)
def action = input.path('action').asText()
def published = GrouperConfig.retrieveConfig().propertyValueStringRequired('portal.syscall.catalog')
def catalog = GrouperUtil.objectMapper.readValue(published, Map)
def policy = catalog.requests
def forms = policy.collectEntries { name, request -> [(name): request.form] }
def query = { String sql, Object... args -> new GcDbAccess().sql(sql).bindVars(*args) }
// Block duplicate submissions across forms on the same group. A grant missing its
// completion log (e.g. SMTP is down) can be replayed and must also block a return.
def blocksAction = { name -> query("""select exists(select from ext.portal_workflow_applications
  where group_name = ? and applicant = ? and
    (applying or (? = 'request' and coalesce(state, '') not in ('complete','exception','rejected'))))""",
  name, actor.id, action).select(Boolean) }
def eligible = { group, form, reviewers ->
  !group.hasMember(actor) && !reviewers.isEmpty() && form.canSubjectInitiateWorkflow(actor)
}
def pendingDecision = { group, form ->
  // Resolve only a pending request for the current group and form. A supplied ID
  // alone must never select an arbitrary Grouper attribute assignment.
  def id = query("""select id from ext.portal_pending_workflow_approvers
    where id = ? and group_name = ? and config = ? and approver = ?""",
    input.path('id').asText(), group.name, form.attributeAssignmentMarkerId, actor.id).select(String)
  if (!id) return null
  def instance = GrouperWorkflowInstanceService.getWorkflowInstance(id)
  def submitted = instance.grouperWorkflowInstanceLogEntries?.logEntries?.find { it.action == 'initiate' }
  if (instance.ownerGrouperObject?.id != group.id ||
      instance.workflowInstanceConfigMarkerAssignmentId != form.attributeAssignmentMarkerId ||
      submitted?.subjectSourceId != 'ad' || !submitted.subjectId ||
      instance.workflowInstanceState != 'groupManager' ||
      !GrouperWorkflowInstanceService.canInstanceBeApproved(instance, actor)) return null
  instance
}
def note = { instance -> instance.grouperWorkflowInstanceParamValue0?.paramValue ?: '' }
def log = org.apache.commons.logging.LogFactory.getLog('portalWorkflow')
def servicesFor = { root, displays ->
  if (!catalog.services) return null
  def definition = AttributeDefFinder.findByName('app:services:serviceDef', true)
  def roles = ServiceRole.values().collectEntries { role ->
    def tags = new AttributeDefNameFinder().assignAttributeDefId(definition.id).
      assignSubject(actor).assignServiceRole(role).findAttributeNames()
    [(role.name()): tags*.extension as Set]
  }
  // The original entitlement groups may be outside the tagged folders. Preserve
  // their existing delegated administration without granting any new privileges.
  def groups = catalog.services.values().collectMany { it.groups }.unique().collectEntries { name ->
    [(name): GroupFinder.findByName(root, name, true)]
  }
  def admin = root.accessResolver.getPrivileges(groups.values(), actor, AccessPrivilege.UPDATE_PRIVILEGES)
  catalog.services.collectMany { id, service ->
    def member = roles.user.contains(id)
    def manages = roles.admin.contains(id) || service.groups.any { admin[groups[it]] }
    def display = displays[id]
    display && (member || manages) ? [display + [id: id, member: member, admin: manages]] : []
  }
}
def directoryAccess = {
  // A reused DN is not evidence of access. Match the AD keys on both sides.
  def dn = actor.getAttributeValue('distinguishedName')
  if (!dn) return null
  def ldap = LdapSessionUtils.ldapSession()
  def id = FilterTemplate.encodeValue(GlobalIdentifier.toBytes(actor.id))
  def user = ldap.list(String, 'ad', dn, LdapSearchScope.OBJECT_SCOPE,
    '(&(objectClass=user)(mS-DS-ConsistencyGuid=' + id + '))', 'dn')
  if (user.size() != 1 || new LdapName(user.first()) != new LdapName(dn)) return null
  def base = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired('deployment.ldap.groupBase')
  def rows = ldap.list('ad', base, LdapSearchScope.ONELEVEL_SCOPE,
    '(&(objectClass=group)(cn=Portal-*)(mS-DS-ConsistencyGuid=*)(member=' + FilterTemplate.encodeValue(dn) + '))',
    ['mS-DS-ConsistencyGuid'] as String[], null)
  def groups = rows.collectEntries { row ->
    [(new LdapName(row.dn)): AdIdentifiers.guid(row.getAttribute('mS-DS-ConsistencyGuid'))]
  }
  policy.findAll { name, request ->
    request.directoryId && groups[new LdapName('CN=' + request.directoryGroup + ',' + base)] == request.directoryId
  }.keySet().toList()
}
def accountsFor = { person, boolean personal ->
  def profiles = ScimAttributes.profiles(person)
  catalog.directories.collectMany { provisioner, config ->
    def values = profiles[provisioner]
    if (!values) return []
    def account = [service: config.service, name: config.name, directory: config.directory, id: values.id]
    if (!personal) return [account]
    account.attributes = []
    if (values.userName) account.userName = values.userName
    if (values.active in ['0', '1']) account.active = values.active == '1'
    config.attributes.each { field ->
      def value = values[field.name]
      if (value != null) account.attributes << [label: field.label, value: value]
    }
    [account]
  }
}
def organizationFor = { groups ->
  groups.findAll { it.name ==~ /access:org:(division|department|team)-[^:]+/ }
}
def profileFor = { person, organization, boolean personal ->
  def directory = [division: [], department: [], team: []]
  organization.each { group ->
    // The path is the stable policy key. Display names follow AD even after a team rename.
    def level = group.extension.split('-', 2)[0]
    directory[level] << group.displayExtension.replaceFirst('^' + level + '-', '')
  }
  directory.values().each { it.sort() }
  def profile = [:]
  def fields = ['mail', 'displayName', 'title', 'department', 'businessCategory',
    'objectSid', 'objectGUID', 'mS-DS-ConsistencyGuid']
  if (personal) fields.addAll(['givenName', 'sn'])
  fields.each { key ->
    def value = person.getAttributeValue(key)
    if (value) profile[key] = value
  }
  def accounts = null
  try {
    accounts = accountsFor(person, personal)
  } catch (Exception unavailable) {
    log.warn('SCIM profiles unavailable (' + unavailable.class.simpleName + ')')
  }
  [login: AdSubjectSource.login(person), employee: person.name, directory: directory, profile: profile, accounts: accounts]
}
def result = [status: 403]
if (actor.sourceId == 'ad') {
  GrouperSession.internal_callbackRootGrouperSession { root ->
    def member = MemberFinder.findBySubject(root, actor, false)
    def groups = member?.groups ?: []
    def own = groups*.name
    if (!own.contains('access:org:Employee')) return null
    if (action == 'profile') {
      // A catalog User name is a login, never a mail address, DN or arbitrary subject lookup.
      def login = input.path('login').asText()
      if (!input.path('login').isTextual() || !(login ==~ /[a-z][a-z0-9.-]{1,18}[a-z0-9]/) || login.contains('..')) {
        result = [status: 400]
        return null
      }
      def person
      try {
        person = AdSubjectSource.byLogin(login)
      } catch (SubjectNotFoundException missing) {
        result = [status: 404]
        return null
      }
      def targetGroups = MemberFinder.findBySubject(root, person, false)?.groups ?: []
      if (!targetGroups.any { it.name == 'access:org:Employee' }) {
        result = [status: 404]
        return null
      }
      // Never expose membership paths, access or workflow data through the directory.
      result = [status: 200] + profileFor(person, organizationFor(targetGroups), false)
      return null
    }
    // A deleted AD account can still have a Grouper member and a placeholder Subject.
    // Resolve the current reviewers once, even when one person reviews several services.
    def assignments = action in ['list', 'request'] ?
      query('select group_id, group_name, subject_id, sole from ext.portal_reviewers where not managers').selectList(Map) : []
    def reviewerIds = assignments*.subject_id as Set
    def peopleById = reviewerIds ? SubjectFinder.findByIds(reviewerIds, 'ad', false, true) : [:]
    def reviewersFor = { form ->
      def id = form.workflowApprovalStates.getStateByName('groupManager')?.approverGroupId
      assignments.findAll { it.group_id == id }
    }
    // Resolve names only after checking the whole group. A failed AD lookup
    // must not turn a joint reviewer into a sole reviewer.
    def approverNames = { reviewers ->
      reviewers.findAll { it.sole || it.subject_id != actor.id }.collect { peopleById[it.subject_id]?.name }.findAll().sort()
    }
    // Approvers need no administrator privileges on the application group.
    def managed = forms.findAll { name, formId -> own.contains('app:approvers:' + formId) }.keySet()
    if (action == 'list') {
      def organization = organizationFor(groups)
      def displayFields = ['name', 'description', 'icon', 'url']
      def automatic = catalog.automaticServices ?: (catalog.slack ? [catalog.slack +
        [id: 'slack', accountProvisioningGroup: catalog.slack.automaticGroup]] : [])
      def displays = automatic.collectEntries { service -> [(service.id): service.subMap(displayFields)] }
      catalog.products.each { product -> displays[product.id] = product.subMap(displayFields) }
      policy.values().findAll { it.client }.each { request ->
        displays[request.client] = [name: request.title, description: request.description, icon: request.icon,
          url: request.url]
      }
      def myServices = null
      try {
        myServices = servicesFor(root, displays)
      } catch (Exception unavailable) {
        log.warn('Grouper services unavailable (' + unavailable.class.simpleName + ')')
      }
      def history = []
      def available = []
      def approvals = []
      def permissions = []
      def applications = []
      def canReview = !managed.isEmpty()
      def products = catalog.products.collect { product ->
        if (!product.seats) return product
        def name = 'app:approvers:' + product.id + 'Seats'
        if (own.contains(name)) canReview = true
        def approvers = approverNames(assignments.findAll { it.group_name == name })
        product + [approvers: approvers, canRequest: !approvers.isEmpty()]
      }
      def titles = [:]
      def serviceByGroup = policy.findAll { name, request -> request.service }.
        collectEntries { name, request -> [(name): request.service] }
      products.findAll { it.fulfillment == 'groupBudget' }.each { serviceByGroup[it.group] = it.id }
      def provisioned = null
      def retainedGroups = null
      try {
        // SCIM userName can lag behind an AD rename. Only the stable member ID identifies
        // this employee, including inactive accounts still waiting for group removal.
        def observed = [:]
        serviceByGroup.values().toSet().each { service ->
          def directory = new ScimDirectory(service)
          def account = directory.account(member.id, null)
          if (account) {
            directory.groups(account.id()).each { name ->
              if (serviceByGroup[name] == service) observed[name] = account.active()
            }
          }
        }
        provisioned = observed.findAll { name, active -> active }.keySet().sort()
        retainedGroups = observed.keySet().sort()
      } catch (Exception unavailable) {
        // No observation is different from a successful lookup with zero assignments.
        log.warn('SCIM directory read unavailable')
      }
      def appAccess = null
      def automaticServices = automatic.findAll { own.contains(it.accountProvisioningGroup) }.collect { service ->
        displays[service.id] + [id: service.id, keywords: service.keywords]
      }
      // Older Backstage images still read the single-service field during rollout.
      def slack = automaticServices.find { it.id == 'slack' }?.findAll { key, value -> key != 'id' } ?: [excluded: true]
      try {
        appAccess = directoryAccess()
      } catch (Exception unavailable) {
        log.warn('Directory membership read unavailable')
      }
      if (GrouperWorkflowSettings.workflowEnabled()) {
        // The inbox and notifications use the same live form settings. Load the full native form on writes.
        def configured = [:]
        query("select * from ext.portal_workflow_forms where form_id = (?::jsonb ->> group_name)",
          GrouperUtil.objectMapper.writeValueAsString(forms)).selectList(Map).each { row ->
          def name = row.group_name
          if (configured.containsKey(name) || !row.approvals || !row.enabled) {
            throw new IllegalStateException('Invalid workflow settings for ' + name)
          }
          def group = GroupFinder.findByName(root, name, true)
          def form = new GrouperWorkflowConfig(ownerGroup: group, attributeAssignmentMarkerId: row.config,
            workflowConfigId: row.form_id, workflowConfigName: row.workflow_name,
            workflowConfigDescription: row.description, workflowConfigEnabled: row.enabled,
            workflowApprovalStates: GrouperWorkflowApprovalStates.buildApprovalStatesFromJsonString(row.approvals))
          configured[name] = [group: group, form: form]
        }
        def limit = input.path('historyLimit').asInt()
        def managedJson = GrouperUtil.objectMapper.writeValueAsString(managed)
        // A handover changes pending reviewers only. Read the last matching AD decision,
        // even if Grouper has since appended grant or delivery events to the log.
        def eventColumns = """a.id, a.group_name, a.config, a.state, a.applicant, a.reason, a.decision_reason, a.applying,
          (select entry->>'subjectId' from jsonb_array_elements(a.log->'logEntries') with ordinality as decisions(entry, n)
            where entry->>'subjectSourceId' = 'ad'
              and (a.state, entry->>'action') in (('complete', 'approve'), ('rejected', 'disapprove'))
            order by n desc limit 1) as decision_actor"""
        def events
        if (limit > 0) {
          // Keep the inbox and unfinished requests outside the limit. Only the current forms
          // contribute to personal history, even if a group also has retired forms.
          def markers = configured.collectEntries { name, entry -> [(name): entry.form.attributeAssignmentMarkerId] }
          events = query("""with mine as (
            select *, state in ('complete','rejected','exception') and not applying as finished
            from ext.portal_workflow_applications
            where applicant = ? or (state = 'groupManager'
              and group_name in (select jsonb_array_elements_text(?::jsonb))))
            select $eventColumns, 'initiate' as action, a.submitted_at as event_time, a.applicant as event_actor
            from (
              select * from mine where finished is not true
              union all
              (select * from mine where finished and config = (?::jsonb ->> group_name)
                order by submitted_at desc nulls last, id desc limit ?)
            ) a""",
            actor.id, managedJson, GrouperUtil.objectMapper.writeValueAsString(markers), limit).selectList(Map)
        } else {
          // The original API also returns decisions the caller made on other people's requests.
          events = query("""select $eventColumns, e->>'action' as action, (e->>'millisSince1970')::bigint as event_time,
            e->>'subjectId' as event_actor
          from ext.portal_workflow_applications a, jsonb_array_elements(a.log->'logEntries') e
          where e->>'subjectSourceId' = 'ad' and e->>'action' in ('initiate','approve','disapprove')
            and (e->>'subjectId' = ? or (a.state = 'groupManager' and e->>'action' = 'initiate'
              and a.group_name in (select jsonb_array_elements_text(?::jsonb))))""",
            actor.id, managedJson).selectList(Map)
        }
        def byGroup = events.groupBy { it.group_name }
        def people = peopleById + [(actor.id): actor]
        def others = ((events*.applicant + events*.decision_actor).findAll() as Set) - reviewerIds - actor.id
        if (others) people.putAll(SubjectFinder.findByIds(others, 'ad', false, true))
        def views = root.accessResolver.getPrivileges(configured.values()*.group, actor, AccessPrivilege.VIEW_PRIVILEGES)
        configured.each { name, entry ->
          def group = entry.group
          def form = entry.form
          titles[name] = form.workflowConfigName
          def request = policy[name]
          def canView = !views[group].isEmpty()
          // An applicant can lose VIEW during a transfer while the request is still open.
          def reviewers = reviewersFor(form)
          def approvers = approverNames(reviewers)
          // After a return the member's READ may disappear before SCIM removes the group.
          // Keep its service identity for status only. Applying still requires canView below.
          if (canView || managed.contains(name) || (request.service && retainedGroups?.contains(name))) {
            def info = [group: name, description: form.workflowConfigDescription, approvers: approvers]
            if (request.service) {
              permissions << info + [service: request.service, title: request.title]
            } else {
              def display = displays[request.client]
              applications << info + request.subMap(['client', 'name', 'keywords', 'placeholder']) +
                display.subMap(['description', 'icon', 'url']) + [title: display.name]
            }
          }
          def rows = byGroup[name] ?: []
          def pending = rows.any { row ->
            row.applicant == actor.id && (row.applying || !(row.state in ['complete', 'exception', 'rejected']))
          }
          if (canView && !pending && eligible(group, form, approvers)) available << name
          rows.findAll { it.config == form.attributeAssignmentMarkerId }.each { row ->
            def person = people[row.applicant]
            def item = [id: row.id, group: name, applicantLogin: person ? AdSubjectSource.login(person) : '',
              applicant: person?.name ?: '계정 조회 불가', reason: row.reason ?: '', time: row.event_time]
            def department = person?.getAttributeValue('department')
            if (department) item.department = department
            if (row.event_actor == actor.id) {
              if (row.state in ['initiate', 'groupManager']) {
                item.approvers = approvers
              } else if (row.decision_actor) {
                item.decidedBy = people[row.decision_actor]?.name ?: '계정 조회 불가'
              }
              if (row.state == 'rejected' && row.decision_reason) item.decisionReason = row.decision_reason
              history << item + [action: row.action, state: row.state, applying: row.applying]
            }
            if (row.state == 'groupManager' && row.action == 'initiate' && managed.contains(name) &&
                reviewers.any { it.subject_id == actor.id && (it.sole || row.applicant != actor.id) }) {
              approvals << item
            }
          }
        }
      }
      result = profileFor(actor, organization, true) + [status: 200, subjectId: actor.id,
        managed: managed.sort(), appAccess: appAccess, automaticServices: automaticServices, slack: slack, myServices: myServices,
        memberships: (own.findAll { forms.containsKey(it) } + organization*.name).sort(),
        canReview: canReview, provisioned: provisioned, retainedGroups: retainedGroups, titles: titles, permissions: permissions,
        products: products, applications: applications,
        history: history.sort { a, b -> b.time <=> a.time }, available: available.sort(), approvals: approvals]
    } else {
      def name = input.path('group').asText()
      if (!forms.containsKey(name) || !GrouperWorkflowSettings.workflowEnabled()) return null
      synchronized (('portalWorkflow:' + name).intern()) {
        def group = GroupFinder.findByName(root, name, false)
        if (!group) return null
        def form = GrouperWorkflowConfigService.getWorkflowConfig(group, forms[name])
        if (action == 'request' && form && group.canHavePrivilege(actor, 'view', false) &&
            eligible(group, form, approverNames(reviewersFor(form))) && !blocksAction(name)) {
          def notes = input.path('reason').asText('').strip()
          if (!notes || notes.length() > 500) {
            result = [status: 400]
          } else {
            GrouperWorkflowInstanceService.saveInitiateStateInstance(form, actor, [(form.configParams.params[0]): notes], group)
            result = [status: 200, ok: true]
          }
        } else if (action == 'return' && group.hasImmediateMember(actor)) {
          if (blocksAction(name)) {
            result = [status: 409, workflowPending: true]
          } else {
            group.deleteMember(actor)
            result = [status: 200, ok: true]
          }
        } else if (action in ['approve', 'reject'] && form && managed.contains(name)) {
          def instance = pendingDecision(group, form)
          if (instance) {
            // The applicant can change departments while a request is pending.
            def applicant = instance.initiatorSubject
            if (action == 'approve' && (!applicant ||
                !GroupFinder.findByName(root, 'access:org:Employee', true).hasMember(applicant) ||
                !form?.canSubjectInitiateWorkflow(applicant))) {
              result = [status: 409, eligibilityChanged: true]
              return null
            }
            def comment = input.path('decisionReason').asText('').strip()
            if (action == 'reject' && comment.length() > 500) {
              result = [status: 400]
              return null
            }
            HibernateSession.callbackHibernateSession(GrouperTransactionType.READ_WRITE_OR_USE_EXISTING,
              AuditControl.WILL_NOT_AUDIT) { transaction ->
              def params = instance.grouperWorkflowConfig.configParams
              def values = [(params.params[0]): note(instance)]
              if (action == 'reject' && comment) {
                values[params.getConfigParamByNameAndType('notesForApprovers', 'textarea')] = comment
              }
              if (action == 'approve') GrouperWorkflowInstanceService.approveWorkflow(instance, actor, values)
              else GrouperWorkflowInstanceService.disapproveWorkflow(instance, actor, values)
              return null
            }
            result = [status: 200, ok: true]
          }
        }
      }
    }
    return null
  }
}
gsh_builtin_gshTemplateOutput.setWsOutput(result)
