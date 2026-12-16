import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.StemSave
import edu.internet2.middleware.grouper.GroupSave
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningAttributeValue
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowApprovalStates
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfig
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigParams
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.cfg.dbConfig.GrouperDbConfig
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
new GcDbAccess().sql("""select distinct config_file_name, config_key from grouper_config
  where (config_file_name = 'grouper.properties' and config_key like 'grouperGshTemplate.myMemberships.%')
     or (config_file_name = 'grouper.text.en.us.properties'
         and config_key in ('myGroupsDescription', 'myGroupsMembershipsDescription', 'institutionName',
           'indexGrouperDescription', 'myGroupsJoinDescription'))""").selectList(Map).each { row ->
  new GrouperDbConfig().configFileName(row.config_file_name).propertyName(row.config_key).delete()
}
