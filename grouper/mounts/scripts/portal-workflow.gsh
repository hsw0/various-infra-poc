import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MemberFinder
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowSettings
import edu.internet2.middleware.grouper.hibernate.AuditControl
import edu.internet2.middleware.grouper.hibernate.GrouperTransactionType
import edu.internet2.middleware.grouper.hibernate.HibernateSession
import edu.internet2.middleware.grouper.util.GrouperUtil

def actor = gsh_builtin_subject
def input = GrouperUtil.objectMapper.readTree(gsh_input_request)
def action = input.path('action').asText()
def forms = ['access:VPN': 'vpnAccess', 'access:Reporting': 'reportingAccess', 'access:RoomAAccess': 'roomABooking',
  'access:ExpenseAccess': 'expenseApproval', 'access:DataResearch': 'dataResearchAccess']
def eligible = { group, form ->
  form && group.canHavePrivilege(actor, 'view', false) && !group.hasMember(actor) &&
    form.canSubjectInitiateWorkflow(actor) && !GrouperWorkflowInstanceService.subjectAlreadySubmittedWorkflow(actor, group)
}
def reviewable = { instance ->
  def applicant = instance.initiatorSubject
  applicant && !(applicant.sourceId == actor.sourceId && applicant.id == actor.id) &&
    instance.workflowInstanceState == 'groupManager' && GrouperWorkflowInstanceService.canInstanceBeApproved(instance, actor)
}
def note = { instance -> instance.grouperWorkflowInstanceParamValue0?.paramValue ?: '' }
def result = [status: 403]
if (actor.sourceId == 'ad') {
  GrouperSession.internal_callbackRootGrouperSession { root ->
    if (action == 'list') {
      // Directory groups are private. Expose only this actor's own organizational assignments.
      def member = MemberFinder.findBySubject(root, actor, false)
      def directory = member?.groups?.collect { it.name }?.findAll { it ==~ /access:org:(division|department|team)-[^:]+/ } ?: []
      def managed = member ? (member.hasAdmin() + member.hasUpdate()).collect { it.name }.findAll {
        it.startsWith('access:')
      }.unique().sort() : []
      def history = []
      def available = []
      def approvals = []
      if (GrouperWorkflowSettings.workflowEnabled()) {
        forms.each { name, formId ->
          def group = GroupFinder.findByName(root, name, false)
          if (!group) return
          if (eligible(group, GrouperWorkflowConfigService.getWorkflowConfig(group, formId))) available << name
          GrouperWorkflowInstanceService.getWorkflowInstances(group, formId).each { instance ->
            if (reviewable(instance)) {
              approvals << [id: instance.attributeAssignId, group: name, applicant: instance.initiatorSubject.name, reason: note(instance)]
            }
            instance.grouperWorkflowInstanceLogEntries?.logEntries?.each { entry ->
              if (entry.subjectSourceId == actor.sourceId && entry.subjectId == actor.id &&
                  entry.action in ['initiate', 'approve', 'disapprove']) {
                history << [id: instance.attributeAssignId, group: name, applicant: instance.initiatorSubject?.name,
                  action: entry.action, time: entry.millisSince1970, state: instance.workflowInstanceState]
              }
            }
          }
        }
      }
      result = [status: 200, subjectId: actor.id, directory: directory.sort(), managed: managed,
        history: history.sort { a, b -> b.time <=> a.time }, available: available.sort(), approvals: approvals]
    } else {
      def name = input.path('group').asText()
      if (!forms.containsKey(name) || !GrouperWorkflowSettings.workflowEnabled()) return null
      synchronized (('portalWorkflow:' + name).intern()) {
        def group = GroupFinder.findByName(root, name, false)
        if (!group) return null
        def form = GrouperWorkflowConfigService.getWorkflowConfig(group, forms[name])
        if (action == 'request' && eligible(group, form)) {
          def notes = input.path('reason').asText('').strip()
          if (!notes || notes.length() > 500) {
            result = [status: 400]
          } else {
            GrouperWorkflowInstanceService.saveInitiateStateInstance(form, actor, [(form.configParams.params[0]): notes], group)
            result = [status: 200, ok: true]
          }
        } else if (action in ['approve', 'reject']) {
          def instance = GrouperWorkflowInstanceService.getWorkflowInstances(group, forms[name]).find {
            it.attributeAssignId == input.path('id').asText() && reviewable(it)
          }
          if (instance) {
            HibernateSession.callbackHibernateSession(GrouperTransactionType.READ_WRITE_OR_USE_EXISTING,
              AuditControl.WILL_NOT_AUDIT) { transaction ->
              def parameter = instance.grouperWorkflowConfig.configParams.params[0]
              def values = [(parameter): note(instance)]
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
