import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.StemSave
import edu.internet2.middleware.grouper.GroupSave
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.MemberFinder
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningAttributeValue
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowApprovalStates
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfig
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigParams
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.attr.AttributeDefNameSave
import edu.internet2.middleware.grouper.attr.AttributeDefSave
import edu.internet2.middleware.grouper.attr.AttributeDefType
import edu.internet2.middleware.grouper.attr.AttributeDefValueType
import edu.internet2.middleware.grouper.cfg.dbConfig.GrouperDbConfig
import edu.internet2.middleware.grouper.group.TypeOfGroup
import edu.internet2.middleware.grouper.permissions.limits.PermissionLimitUtils
import edu.internet2.middleware.grouper.privs.AccessPrivilege
import edu.internet2.middleware.grouper.privs.NamingPrivilege
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess

def session = GrouperSession.startRootSession()
def saveGroup = { name -> new GroupSave(session).assignName(name).assignCreateParentStemsIfNotExist(true).save() }
def bob = SubjectFinder.findByIdentifierAndSource("bob@example.org", "ad", true)
def workflow = { label, id, eligible = null ->
  def target = saveGroup("access:" + label)
  target.grantPriv(target.toSubject(), AccessPrivilege.READ, false)
  target.grantPriv(eligible?.toSubject() ?: SubjectFinder.findAllSubject(), AccessPrivilege.VIEW, false)
  target.grantPriv(bob, AccessPrivilege.ADMIN, false)
  def config = new GrouperWorkflowConfig()
  config.setOwnerGroup(target)
  config.setWorkflowConfigId(id)
  config.setWorkflowConfigName(label + " access")
  config.setWorkflowConfigDescription("Request " + label + " membership")
  config.setWorkflowConfigEnabled("true")
  config.setWorkflowConfigType("grouper")
  config.setWorkflowConfigSendEmail(true)
  config.setWorkflowConfigForm(
    'Reason for access<br /><textarea name="notes" id="notesId"></textarea>' +
    '<br />Approver notes<br /><textarea name="notesForApprovers" id="notesForApproversId"></textarea>')
  def defaults = GrouperWorkflowApprovalStates.getDefaultApprovalStatesString(target.getId())
  def states = GrouperWorkflowApprovalStates.buildApprovalStatesFromJsonString(defaults)
  if (eligible) { states.getStateByName("initiate").setAllowedGroupId(eligible.id) }
  config.setWorkflowApprovalStates(states)
  config.setWorkflowConfigApprovalsString(GrouperUtil.objectMapper.writeValueAsString(states))
  def params = GrouperWorkflowConfigParams.getDefaultConfigParamsString()
  config.setConfigParams(GrouperWorkflowConfigParams.buildParamsFromJsonString(params))
  config.setWorkflowConfigParamsString(params)
  GrouperWorkflowConfigService.saveOrUpdateGrouperWorkflowConfig(config, target)
  if (eligible) { return target }
  ["awsIamIdC", "workOs"].each { configId ->
    def provisioning = new GrouperProvisioningAttributeValue(targetName: configId, directAssignment: true,
      doProvision: configId)
    GrouperProvisioningService.saveOrUpdateProvisioningAttributes(provisioning, target)
  }
  GrouperProvisioningService.deleteAttributeAssign(target, "sandbox")
  target
}
workflow("VPN", "vpnAccess")
workflow("Reporting", "reportingAccess")
println "VPN and Reporting workflows ready"

def role = { name -> new GroupSave(session).
  assignName("access:roles:" + name).
  assignCreateParentStemsIfNotExist(true).
  assignTypeOfGroup(TypeOfGroup.role).save() }
def permission = { name, resource, actions ->
  def definition = new AttributeDefSave(session).
    assignName("access:resources:" + name).
    assignCreateParentStemsIfNotExist(true).
    assignAttributeDefType(AttributeDefType.perm).
    assignToGroup(true).save()
  definition.getAttributeDefActionDelegate().configureActionList(actions)
  new AttributeDefNameSave(session, definition).assignName("access:resources:" + resource).save()
}
def room = permission("RoomActions", "RoomA", "book,manage")
def bookers = role("RoomABookers")
def managers = role("RoomAManagers")
bookers.getPermissionRoleDelegate().assignRolePermission("book", room)
managers.getPermissionRoleDelegate().assignRolePermission("manage", room)
managers.getPermissionRoleDelegate().assignRolePermission("book", room)
managers.addMember(bob, false)
bookers.addMember(workflow("RoomAAccess", "roomABooking").toSubject(), false)

def expenses = permission("ExpenseActions", "OperatingExpense", "approve")
def approvers = role("ExpenseApprovers")
def grant = approvers.getPermissionRoleDelegate().assignRolePermission("approve", expenses).getAttributeAssign()
grant.getAttributeValueDelegate().assignValueInteger(PermissionLimitUtils.limitAmountLessThanOrEqualName(), 500000L)
def jiwon = SubjectFinder.findByIdentifierAndSource("jiwon.kwon@example.org", "ad", true)
def expenseAccess = workflow("ExpenseAccess", "expenseApproval").toSubject()
approvers.addMember(expenseAccess, false)

def metadata = new AttributeDefSave(session).
  assignName("access:resources:PolicyMetadata").
  assignAttributeDefType(AttributeDefType.attr).
  assignValueType(AttributeDefValueType.string).
  assignToMember(true).
  assignToImmMembership(true).save()
def costCenter = new AttributeDefNameSave(session, metadata).assignName("access:resources:CostCenter").save()
def mandate = new AttributeDefNameSave(session, metadata).assignName("access:resources:DelegationReference").save()
MemberFinder.findBySubject(session, jiwon, true).
  getAttributeValueDelegate().
  assignValue(costCenter.getName(), "FIN-OPS")
approvers.getImmediateMembership(Group.getDefaultList(), expenseAccess, true, true).
  getAttributeValueDelegate().
  assignValue(mandate.getName(), "FIN-001")
println "Room and expense permissions ready"
def everyone = SubjectFinder.findAllSubject()
def data = GroupFinder.findByName(session, "access:org:department-Data", true)
workflow("DataResearch", "dataResearchAccess", data)
def community = saveGroup("access:examples:Community")
def lab = saveGroup("access:examples:DataLab")
def equipment = saveGroup("access:examples:Equipment")
def incidents = saveGroup("access:examples:IncidentReview")
[community, lab, equipment, incidents].each { it.grantPriv(bob, AccessPrivilege.ADMIN, false) }
[community, equipment].each { it.grantPriv(everyone, AccessPrivilege.VIEW, false) }
community.grantPriv(everyone, AccessPrivilege.OPTIN, false)
community.grantPriv(everyone, AccessPrivilege.OPTOUT, false)
lab.grantPriv(data.toSubject(), AccessPrivilege.VIEW, false)
lab.grantPriv(data.toSubject(), AccessPrivilege.OPTIN, false)
def custom = new StemSave(session).assignName("access:custom").assignCreateParentStemsIfNotExist(true).save()
custom.grantPriv(data.toSubject(), NamingPrivilege.CREATE, false)
new GcDbAccess().sql("""create table if not exists portal_expense (
  id bigint generated always as identity primary key, applicant text not null,
  amount integer not null check (amount > 0), purpose varchar(100) not null, reason varchar(500) not null,
  submitted_at timestamptz not null default now(), status text not null default '대기',
  reviewer text, decided_at timestamptz,
  check ((status = '대기' and reviewer is null and decided_at is null) or
    (status in ('승인','반려') and reviewer is not null and reviewer <> applicant and decided_at is not null))
)""").executeSql()
def registerForm = { id, title, inputs ->
  def config = [templateType: "gsh", templateName: title, templateDescription: title,
    allowUiFromNoOwner: "true", securityRunType: "everyone", runAsType: "GrouperSystem",
    gshTemplateSourceType: "file", gshTemplateFileName: "/run/grouper/scripts/forms/" + id + ".gsh", numberOfInputs: inputs.size()]
  inputs.eachWithIndex { input, i ->
    input.each { key, value -> config["input." + i + "." + key] = value }
  }
  if (id == "expenseDesk") {
    config.securityRunType = "specifiedGroup"
    config.groupUuidCanRun = approvers.id
  }
  config.each { key, value ->
    new GrouperDbConfig().configFileName("grouper.properties").
      propertyName("grouperGshTemplate." + id + "." + key).value(value.toString()).store()
  }
}
def field = { name, label, required ->
  [name: "gsh_input_" + name, label: label, description: label, type: "string", formElementType: "text",
    required: required, validationType: "none"]
}
registerForm("expenseSubmit", "운영비 신청", [
  field("amount", "금액 (원)", true), field("purpose", "용도", true), field("reason", "사유", true)])
registerForm("expenseHistory", "내 운영비 신청 내역", [])
registerForm("expenseDesk", "운영비 결재", [
  [name: "gsh_input_action", label: "작업", description: "조회 또는 결재", type: "string", formElementType: "dropdown",
    required: true, dropdownCsvValue: "조회,승인,반려"],
  field("id", "신청 번호 (승인·반려 시)", false)])
new GcDbAccess().sql("""select distinct config_file_name, config_key from grouper_config
  where (config_file_name = 'grouper.properties' and config_key like 'grouperGshTemplate.myMemberships.%')
     or (config_file_name = 'grouper.text.en.us.properties'
         and config_key in ('myGroupsDescription', 'myGroupsMembershipsDescription', 'institutionName',
           'indexGrouperDescription', 'myGroupsJoinDescription'))""").selectList(Map).each { row ->
  new GrouperDbConfig().configFileName(row.config_file_name).propertyName(row.config_key).delete()
}
