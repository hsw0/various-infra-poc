// Run via bash test/workflow-retry.sh on an idle demo installation.
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.gsh.template.GshTemplateExec
import edu.internet2.middleware.grouper.app.gsh.template.GshTemplateInput
import edu.internet2.middleware.grouper.app.loader.OtherJobBase.OtherJobInput
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowDaemonJob
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceLogEntry
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceService as Workflows
import edu.internet2.middleware.grouper.cfg.GrouperConfig
import edu.internet2.middleware.grouper.util.GrouperUtil
import io.syscall.identity.grouper.AdSubjectSource

assert System.getenv('WORKFLOW_RETRY_SOURCE') : 'Use test/workflow-retry.sh to stop the scheduler first'
def session = GrouperSession.startRootSession()
def config = GrouperConfig.retrieveConfig()
def json = GrouperUtil.objectMapper
def catalog = json.readValue(config.propertyValueStringRequired('portal.syscall.catalog'), Map)
def name = 'access:DataResearch'
def policy = catalog.requests[name]
assert policy?.client == 'data-research' && !policy.targets
assert !json.readValue(new File('/run/secrets/notifications/groups.json'), List).contains(name)
def group = GroupFinder.findByName(session, name, true)
def guest = AdSubjectSource.byLogin('hana.lee')
def reviewer = AdSubjectSource.byLogin('jisoo.han')
assert [guest, reviewer].every {
  it.getAttributeValue('mail') == AdSubjectSource.login(it) + '@example.org' &&
    it.id == it.getAttributeValue('mS-DS-ConsistencyGuid') && UUID.fromString(it.id).toString() == it.id
}
assert !group.hasMember(guest) && !Workflows.subjectAlreadySubmittedWorkflow(guest, group) :
  'Demo applicant must have no DataResearch membership or pending application'
def form = GrouperWorkflowConfigService.getWorkflowConfig(group, policy.form)
def states = form.workflowApprovalStates
def reviewers = Workflows.getApprovers(states.getStateByName('groupManager'))
assert reviewers.size() == 1 && reviewers[0].sourceId == 'ad' && reviewers[0].id == reviewer.id
assert states.getStateByName('complete').actions*.actionArg0 == [group.id]
assert config.propertyValueStringRequired('mail.smtp.server') == 'mailpit.mailpit.svc.cluster.local'
assert config.propertyValueInt('mail.smtp.port') == 1025 && config.propertyValueBoolean('mail.smtp.enabled', true)

// Exercise the registered portal template, including its actor, policy and SQL checks.
def portal = { actor, action, Map values = [:] ->
  def input = new GshTemplateInput().assignName('gsh_input_request')
    .assignValueString(json.writeValueAsString([action: action, group: name] + values))
  def output = new GshTemplateExec().assignConfigId('portalWorkflow').assignCurrentUser(actor)
    .addGshTemplateInput(input).execute()
  if (output.exception) throw output.exception
  assert output.valid && output.success : 'Failed to execute portalWorkflow'
  output.gshTemplateOutput.wsOutput
}
def reason = 'Workflow SMTP retry test ' + UUID.randomUUID()
def requestId
def ownRequest = {
  if (requestId) return Workflows.getWorkflowInstance(requestId)
  Workflows.getWorkflowInstances(group, policy.form).find {
    it.grouperWorkflowInstanceParamValue0?.paramValue == reason &&
      it.initiatorSubject?.sourceId == 'ad' && it.initiatorSubject.id == guest.id
  }
}
def grants = { instance ->
  instance.grouperWorkflowInstanceLogEntries.logEntries.count { it.action == 'addedSubjectToGroup' }
}
// The stock daemon scans all groups. Do not advance any other runnable workflow.
def checkQueue = {
  Workflows.findGroupsWithWorkflowInstance().each { target ->
    assert Workflows.getWorkflowInstances(target).every {
      it.attributeAssignId == requestId || it.workflowInstanceState == 'exception' ||
        it.workflowInstanceLastEmailedState == it.workflowInstanceState
    } : 'Wait for other workflow deliveries to finish before running this test'
  }
}
def runDaemon = {
  checkQueue()
  new GrouperWorkflowDaemonJob().run(new OtherJobInput())
}
def history = { portal(guest, 'list').history.find { it.id == requestId && it.action == 'initiate' } }
def overrides = config.propertiesOverrideMap()
assert !overrides.containsKey('mail.smtp.server') && !overrides.containsKey('mail.smtp.port')
checkQueue()
def attemptedGrant = false
def verified = false
try {
  assert portal(guest, 'request', [reason: reason]).ok
  requestId = ownRequest().attributeAssignId
  assert portal(guest, 'request', [reason: reason]).status == 403 : 'Duplicate pending submission'
  runDaemon()
  // The group owner and form must match before loading a single workflow by its instance ID.
  assert portal(reviewer, 'approve', [id: form.attributeAssignmentMarkerId]).status == 403
  def vpnReviewer = AdSubjectSource.byLogin('bob')
  assert portal(vpnReviewer, 'approve', [group: 'access:VPN', id: requestId]).status == 403
  assert ownRequest().workflowInstanceState == 'groupManager'
  def inbox = portal(reviewer, 'list')
  assert inbox.subjectId == reviewer.id && inbox.login == 'jisoo.han'
  assert inbox.approvals.find { it.id == requestId }?.applicantLogin == 'hana.lee'
  assert history().applicantLogin == 'hana.lee'
  assert portal(reviewer, 'approve', [id: requestId]).ok
  assert portal(reviewer, 'reject', [id: requestId]).status == 403 : 'A stale decision changed an approval'
  assert ownRequest().workflowInstanceState == 'complete' && !group.hasMember(guest)
  assert portal(guest, 'request', [reason: reason]).status == 403 : 'Duplicate submission during grant'

  // The daemon commits the grant before sending mail. Fail only that SMTP connection.
  try {
    overrides.put('mail.smtp.server', '127.0.0.1')
    overrides.put('mail.smtp.port', '1')
    attemptedGrant = true
    runDaemon()
    assert false : 'Expected a refused SMTP connection'
  } catch (RuntimeException failure) {
    Throwable cause = failure
    while (cause && !(cause instanceof java.net.ConnectException) &&
        cause.class.simpleName != 'MailConnectException') cause = cause.cause
    if (!cause) throw failure
  } finally {
    overrides.remove('mail.smtp.server')
    overrides.remove('mail.smtp.port')
  }
  assert group.hasImmediateMember(guest) && grants(ownRequest()) == 0
  assert history().applying == true
  def blocked = portal(guest, 'return')
  assert blocked.status == 409 && blocked.workflowPending == true
  assert group.hasImmediateMember(guest)

  runDaemon()
  assert history().applying == false && grants(ownRequest()) == 1
  assert portal(guest, 'return').ok && !group.hasMember(guest)
  2.times {
    runDaemon()
    assert !group.hasMember(guest) && grants(ownRequest()) == 1
  }
  verified = true
} finally {
  // Keep the audit trail. On failure, prevent this test's unfinished grant from
  // replaying when the wrapper restarts the worker.
  if (!verified) {
    def instance = ownRequest()
    if (instance) {
      if (instance.workflowInstanceState != 'complete' || instance.workflowInstanceLastEmailedState != 'complete') {
        instance.workflowInstanceState = 'exception'
        instance.workflowInstanceError = 'Aborted workflow SMTP retry test'
        instance.workflowInstanceLastUpdatedMillisSince1970 = System.currentTimeMillis()
        instance.grouperWorkflowInstanceLogEntries.logEntries.add(
          GrouperWorkflowInstanceLogEntry.createLogEntry(null, new Date(), 'exception', 'workflowStateChange'))
        Workflows.saveOrUpdateWorkflowInstance(instance, instance.ownerGrouperObject)
      }
      if (attemptedGrant && group.hasImmediateMember(guest)) group.deleteMember(guest)
    }
  }
}
println 'Verified SMTP failure, blocked return, retry and no re-grant'
