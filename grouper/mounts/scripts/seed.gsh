import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.StemFinder
import edu.internet2.middleware.grouper.StemSave
import edu.internet2.middleware.grouper.GroupSave
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningAttributeValue
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowApprovalStates
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfig
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigParams
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowConfigService
import edu.internet2.middleware.grouper.app.workflow.GrouperWorkflowInstanceService
import edu.internet2.middleware.grouper.attr.AttributeDefNameSave
import edu.internet2.middleware.grouper.attr.AttributeDefSave
import edu.internet2.middleware.grouper.attr.AttributeDefType
import edu.internet2.middleware.grouper.attr.AttributeDefValueType
import edu.internet2.middleware.grouper.cfg.dbConfig.GrouperDbConfig
import edu.internet2.middleware.grouper.cfg.GrouperConfig
import edu.internet2.middleware.grouper.hibernate.GrouperTransaction
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils
import edu.internet2.middleware.grouper.privs.AccessPrivilege
import edu.internet2.middleware.grouper.privs.AttributeDefPrivilege
import edu.internet2.middleware.grouper.privs.NamingPrivilege
import edu.internet2.middleware.grouper.util.GrouperUtil
import edu.internet2.middleware.grouperClient.jdbc.GcDbAccess
import io.syscall.identity.grouper.AdIdentifiers
import io.syscall.identity.grouper.AdSubjectSource
import io.syscall.identity.grouper.ScimDirectory

def session = GrouperSession.startRootSession()
def saveGroup = { name -> new GroupSave(session).assignName(name).assignCreateParentStemsIfNotExist(true).save() }
def provision = { group, targets ->
  targets.each { configId ->
    def assignment = new GrouperProvisioningAttributeValue(targetName: configId, directAssignment: true,
      doProvision: configId)
    GrouperProvisioningService.saveOrUpdateProvisioningAttributes(assignment, group)
  }
}
def candidate = new File("/run/configmaps/catalog/permissions.candidate.json")
def pending = candidate.isFile()
def catalogFile = pending ? candidate : new File("/run/configmaps/catalog/permissions.json")
def catalog = GrouperUtil.objectMapper.readValue(catalogFile, Map)
def policy = catalog.requests
def catalogKey = "portal.syscall.catalog"
def saved = GrouperConfig.retrieveConfig().propertyValueString(catalogKey)
def previous = saved ? GrouperUtil.objectMapper.readValue(saved, Map) : [:]
// A first deployment can stop between publishing the catalog and creating its SQL objects.
def hasRelation = { name ->
  new GcDbAccess().sql("select to_regclass(?) is not null").bindVars(name).select(Boolean)
}
def byService = { directories -> directories.collectEntries { id, directory -> [(directory.service): id] } }
def connectors = byService(catalog.directories)
def oldConnectors = byService(previous.directories ?: [:])
def paused = hasRelation("ext.portal_paused_accounts") ?
  new GcDbAccess().sql("select distinct service from ext.portal_paused_accounts").selectList(String) : []
paused.each { service ->
  if (!connectors[service] || connectors[service] != oldConnectors[service]) {
    throw new IllegalStateException("Keep the SCIM connector for paused accounts on " + service)
  }
}
// Users keep their SCIM account after the last group is returned. Do not lose
// the channel that deactivates them on leave or departure.
oldConnectors.each { service, connector ->
  if (connectors[service] != connector && new ScimDirectory(service).hasActiveAccounts()) {
    throw new IllegalStateException("Deactivate the remaining SCIM accounts before retiring " + service)
  }
}
// The mock server validates its workspace inventory during its own database setup.
def staged = new Properties()
if (pending) {
  new File("/run/configmaps/catalog/provisioning.candidate.properties").withReader("UTF-8") { staged.load(it) }
}
catalog.directories.each { target, directory ->
  def service = directory.service
  def workspace = directory.workspace
  def endpoint = "grouper.wsBearerToken." + service.replace("-", "_") + ".endpoint"
  def url = pending ? staged.getProperty(endpoint) :
    GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired(endpoint)
  def address = url ? new URI(url) : null
  if (address?.scheme != "https" || !address.host || address.userInfo || address.query || address.fragment ||
      (address.host == "scim.poc.localhost" && url != "https://scim.poc.localhost:8443/ws/" + workspace + "/scim/v2")) {
    throw new IllegalArgumentException("Check the SCIM endpoint for " + service)
  }
  def previousTarget = oldConnectors[service]
  if (pending && previousTarget && url != GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired(endpoint)) {
    if (paused.contains(service)) {
      throw new IllegalStateException("Keep the SCIM workspace for paused accounts on " + service)
    }
    if (previousTarget == target) {
      throw new IllegalStateException("Use a new SCIM provisioner ID for the new endpoint on " + service)
    }
  }
}
def products = catalog.products.collectEntries { product -> [(product.id): product] }
def seatProducts = catalog.products.findAll { it.seats }
def seatTargets = { product, services ->
  if (product.fulfillment == "manual") return []
  def scim = services[product.id]
  if (product.fulfillment != "groupBudget" || !scim || scim == "membershipBudget") {
    throw new IllegalArgumentException("Check seat fulfillment and the SCIM connector for " + product.id)
  }
  [scim, "membershipBudget"]
}
def targetsByService = seatProducts.collectEntries { [(it.id): seatTargets(it, connectors)] }

// Resolve every reference before changing any reviewer group. Only these lists,
// never application memberships, are replaced on a catalog update.
def assignments = ["app:license:operators": catalog.licenseOperators]
def groupBase = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired("deployment.ldap.groupBase")
def applicationGroup = { cn, boolean requireEmpty ->
  def filter = "(&(objectClass=group)(mS-DS-ConsistencyGuid=*)" + (requireEmpty ? "(!(member=*))" : "") + ")"
  def entries = LdapSessionUtils.ldapSession().list("ad", "CN=" + cn + "," + groupBase,
    LdapSearchScope.OBJECT_SCOPE, filter, ["mS-DS-ConsistencyGuid"] as String[], null)
  if (entries.size() != 1) throw new IllegalStateException("Check AD identity and members of " + cn)
  AdIdentifiers.guid(entries.first().getAttribute("mS-DS-ConsistencyGuid"))
}
seatProducts.each { product ->
  assignments["app:approvers:" + product.id + "Seats"] = product.approvers
}
policy.each { name, request ->
  assignments["app:approvers:" + request.form] = request.approvers
  if (request.eligible) GroupFinder.findByName(session, request.eligible, true)
  if (request.directoryGroup) {
    // The human-readable name is only used to discover the first binding.
    request.directoryId = applicationGroup(request.directoryGroup, false)
    def existing = GroupFinder.findByName(session, name, false)
    if (existing && existing.id != request.directoryId) {
      throw new IllegalStateException("AD identity changed for " + name + ". Check the original group.")
    }
  }
}
def people = assignments.values().flatten().toSet()
def subjects = AdSubjectSource.byLogins(people + ["admin"])
// bootstrap.gsh has just reloaded the AD group that grants sign-in to both staff applications.
def employees = GroupFinder.findByName(session, "access:org:Employee", true)
def unavailable = people.findAll { !employees.hasImmediateMember(subjects[it]) }
if (unavailable) throw new IllegalArgumentException("Reviewers must belong to Employee: " + unavailable)
def admin = subjects["admin"]
if (admin && !employees.hasImmediateMember(admin)) admin = null
def automaticEntries = { snapshot ->
  snapshot.automaticServices ?: (snapshot.slack ? [snapshot.slack +
    [id: 'slack', accountProvisioningGroup: snapshot.slack.automaticGroup]] : [])
}
def automaticServices = automaticEntries(catalog)
def automaticGroups = automaticServices.collectEntries { service ->
  [(service.id): GroupFinder.findByName(session, service.accountProvisioningGroup, true)]
}
def services = automaticGroups.collectEntries { id, group -> [(id): [groups: [group.name]]] }
products.each { id, product ->
  services[id] = [groups: product.seats ? [product.group] : []]
}
policy.each { name, request ->
  if (request.service) {
    services[request.service].groups << name
  } else {
    services[request.client] = [groups: [name]]
  }
}
def administrators = "app:services:administrators"
services.values().each { it.groups << administrators }

// Disabling a form stops new requests, but the workflow daemon still finishes existing ones.
// Keep the old return path until both Grouper and the downstream directory have caught up.
def inFlight = { instance ->
  if (instance.workflowInstanceState != "complete") return !(instance.workflowInstanceState in ["rejected", "exception"])
  instance.workflowInstanceLastEmailedState != "complete" ||
    !instance.grouperWorkflowInstanceLogEntries?.logEntries?.any { it.action == "addedSubjectToGroup" }
}
def requireReturned = { target, scim ->
  if (!target.members.isEmpty()) throw new IllegalStateException("Return all memberships before retiring " + target.name)
  (scim ?: []).findAll { it != "membershipBudget" }.each { id ->
    def service = previous.directories[id]?.service
    if (!service || new ScimDirectory(service).hasMembers(target.id, target.name)) {
      throw new IllegalStateException("Wait for SCIM membership removal before retiring " + target.name)
    }
  }
}
def changes = [:]
previous.requests?.each { name, former ->
  def next = policy[name]
  def moved = !next || ["form", "client", "directoryGroup", "targets"].any { former[it] != next[it] }
  def sameForm = !moved && former.eligible == next.eligible
  if (sameForm) return
  def target = GroupFinder.findByName(session, name, true)
  def instances = GrouperWorkflowInstanceService.getWorkflowInstances(target, former.form)
  if (instances.any(inFlight)) {
    throw new IllegalStateException("Resolve pending requests and wait for workflow completion before changing " + name)
  }
  if (moved) {
    requireReturned(target, former.targets)
    if (former.directoryGroup && applicationGroup(former.directoryGroup, true) != target.id) {
      throw new IllegalStateException("Confirm the original AD group is empty before retiring " + name)
    }
  }
  changes[name] = [target: target, former: former, moved: moved]
}
def seatRequests = previous.products && hasRelation("ext.portal_seat_requests")
def ledger = previous.products && hasRelation("license.comparison")
def seatChanges = []
previous.products?.findAll { it.seats }?.each { former ->
  def next = products[former.id]
  def oldTargets = seatTargets(former, oldConnectors)
  def retired = !next?.seats || next.group != former.group
  if (retired || oldTargets != targetsByService[former.id]) {
    def group = GroupFinder.findByName(session, former.group, true)
    requireReturned(group, oldTargets)
    if (seatRequests && new GcDbAccess().sql("""select exists(
        select from ext.portal_seat_requests where service = ? and state = 'pending'
      )""").bindVars(former.id).select(Boolean)) {
      throw new IllegalStateException("Resolve pending seat requests before changing " + former.id)
    }
    if (ledger && new GcDbAccess().sql("select exists(select from license.comparison where target_id = ?)").
          bindVars(former.id).select(Boolean)) {
      throw new IllegalStateException("Clear outstanding seats and budgets before changing " + former.id)
    }
    seatChanges << [group: group, service: former.id, retired: retired,
      obsolete: retired ? oldTargets : oldTargets - targetsByService[former.id]]
    return
  }
  // Renaming a code removes the old one. Labels and default budgets can change independently.
  (former.seats.keySet() - next.seats.keySet()).each { code ->
    if (seatRequests && new GcDbAccess().sql("""select exists(
        select from ext.portal_seat_requests where service = ? and state = 'pending'
          and ? in (seat, previous->>'seat')
      )""").bindVars(former.id, code).select(Boolean)) {
      throw new IllegalStateException("Resolve pending seat requests before removing " + former.id + "/" + code)
    }
    if (ledger && new GcDbAccess().sql("""select exists(
        select from license.comparison where target_id = ? and ? in (old_seat, new_seat)
      )""").bindVars(former.id, code).select(Boolean)) {
      throw new IllegalStateException("Return or change assigned seats before removing " + former.id + "/" + code)
    }
  }
}

def retire = { name, change ->
  def target = change.target
  def former = change.former
  if (change.moved) {
    def retired = GrouperWorkflowConfigService.getWorkflowConfig(target, former.form)
    if (retired) {
      retired.setWorkflowConfigEnabled("false")
      GrouperWorkflowConfigService.saveOrUpdateGrouperWorkflowConfig(retired, target)
    }
    def oldReviewers = "app:approvers:" + former.form
    if (!assignments.containsKey(oldReviewers)) GroupFinder.findByName(session, oldReviewers, false)?.replaceMembers([])
    def obsoleteTargets = former.targets - (policy[name]?.targets ?: [])
    obsoleteTargets.each { GrouperProvisioningService.deleteAttributeAssign(target, it) }
  }
  def oldViewer = former.eligible ? GroupFinder.findByName(session, former.eligible, false)?.toSubject() :
    SubjectFinder.findAllSubject()
  if (oldViewer) target.revokePriv(oldViewer, AccessPrivilege.VIEW, false)
}
def reviewerGroups = [:]
def configure = { name, request ->
  def target = request.directoryId ? new GroupSave(session).assignUuid(request.directoryId).
    assignGroupNameToEdit(name).assignName(name).assignCreateParentStemsIfNotExist(true).save() : saveGroup(name)
  def approvers = reviewerGroups["app:approvers:" + request.form]
  def service = products[request.service]
  def eligible = request.eligible ? GroupFinder.findByName(session, request.eligible, true) : null
  // A member can still see and return an existing grant after eligibility narrows.
  target.grantPriv(target.toSubject(), AccessPrivilege.READ, false)
  target.grantPriv(eligible?.toSubject() ?: SubjectFinder.findAllSubject(), AccessPrivilege.VIEW, false)
  def config = new GrouperWorkflowConfig()
  config.setOwnerGroup(target)
  config.setWorkflowConfigId(request.form)
  config.setWorkflowConfigName(service ? service.name + " · " + request.title : request.title)
  config.setWorkflowConfigDescription(request.description ?: request.title + " 권한을 신청합니다.")
  config.setWorkflowConfigEnabled("true")
  config.setWorkflowConfigType("grouper")
  config.setWorkflowConfigSendEmail(true)
  config.setWorkflowConfigForm(
    '신청 사유<br /><textarea name="notes" id="notesId" maxlength="500"></textarea>' +
    '<br />승인자 의견<br /><textarea name="notesForApprovers" id="notesForApproversId"></textarea>')
  def defaults = GrouperWorkflowApprovalStates.getDefaultApprovalStatesString(target.getId())
  def states = GrouperWorkflowApprovalStates.buildApprovalStatesFromJsonString(defaults)
  if (eligible) { states.getStateByName("initiate").setAllowedGroupId(eligible.id) }
  def approval = states.getStateByName("groupManager")
  approval.setApproverManagersOfGroupId(null)
  approval.setApproverGroupId(approvers.id)
  config.setWorkflowApprovalStates(states)
  config.setWorkflowConfigApprovalsString(GrouperUtil.objectMapper.writeValueAsString(states))
  def params = GrouperWorkflowConfigParams.buildParamsFromJsonString(GrouperWorkflowConfigParams.getDefaultConfigParamsString())
  params.getConfigParamByNameAndType("notes", "textarea").setRequired(true)
  config.setConfigParams(params)
  config.setWorkflowConfigParamsString(GrouperUtil.objectMapper.writeValueAsString(params))
  GrouperWorkflowConfigService.saveOrUpdateGrouperWorkflowConfig(config, target)
  provision(target, request.targets)
}
def operators = saveGroup("app:license:operators")
def licenseAttribute = { name, type ->
  def definition = new AttributeDefSave(session).assignName("app:license:" + name + "Def").
    assignAttributeDefType(AttributeDefType.attr).assignValueType(type).
    assignToImmMembership(true).assignMultiAssignable(false).assignMultiValued(false).
    assignPrivAllRead(false).assignPrivAllUpdate(false).assignPrivAllView(false).save()
  [AttributeDefPrivilege.ATTR_READ, AttributeDefPrivilege.ATTR_UPDATE].each { privilege ->
    definition.getPrivilegeDelegate().grantPriv(operators.toSubject(), privilege, false)
  }
  new AttributeDefNameSave(session, definition).assignName("app:license:" + name).save()
}
licenseAttribute("seatType", AttributeDefValueType.string)
licenseAttribute("monthlyLimitCents", AttributeDefValueType.integer)
// The membership attributes menu also checks the group's attribute privileges.
def licensePrivileges = [AccessPrivilege.READ, AccessPrivilege.UPDATE,
  AccessPrivilege.GROUP_ATTR_READ, AccessPrivilege.GROUP_ATTR_UPDATE]
def licenseGroup = { product ->
  def group = saveGroup(product.group)
  licensePrivileges.each { group.grantPriv(operators.toSubject(), it, false) }
  provision(group, targetsByService[product.id])
}
// The native group menu examples are optional. Required policy references were checked above.
def everyone = SubjectFinder.findAllSubject()
def bob = SubjectFinder.findByIdentifierAndSource("bob", "ad", false)
def data = GroupFinder.findByName(session, "access:org:department-Data", false)
def community = saveGroup("access:examples:Community")
def lab = saveGroup("access:examples:DataLab")
def equipment = saveGroup("access:examples:Equipment")
def incidents = saveGroup("access:examples:IncidentReview")
if (bob) {
  def active = employees.hasImmediateMember(bob)
  [community, lab, equipment, incidents].each { group ->
    if (active) group.grantPriv(bob, AccessPrivilege.ADMIN, false)
    else group.revokePriv(bob, AccessPrivilege.ADMIN, false)
  }
}
[community, equipment].each { it.grantPriv(everyone, AccessPrivilege.VIEW, false) }
community.grantPriv(everyone, AccessPrivilege.OPTIN, false)
community.grantPriv(everyone, AccessPrivilege.OPTOUT, false)
if (data) {
  lab.grantPriv(data.toSubject(), AccessPrivilege.VIEW, false)
  lab.grantPriv(data.toSubject(), AccessPrivilege.OPTIN, false)
  def custom = new StemSave(session).assignName("access:custom").assignCreateParentStemsIfNotExist(true).save()
  custom.grantPriv(data.toSubject(), NamingPrivilege.CREATE, false)
}
def registerForm = { id, title, inputs, allowedGroup = null ->
  def config = [templateType: "gsh", templateName: title, templateDescription: title,
    allowUiFromNoOwner: "true", securityRunType: "everyone", runAsType: "GrouperSystem",
    gshTemplateSourceType: "file", gshTemplateFileName: "/run/grouper/scripts/forms/" + id + ".gsh", numberOfInputs: inputs.size()]
  inputs.eachWithIndex { input, i ->
    input.each { key, value -> config["input." + i + "." + key] = value }
  }
  if (allowedGroup) {
    config.securityRunType = "specifiedGroup"
    config.groupUuidCanRun = allowedGroup.id
  }
  config.each { key, value ->
    new GrouperDbConfig().configFileName("grouper.properties").
      propertyName("grouperGshTemplate." + id + "." + key).value(value.toString()).store()
  }
}
// Keep form keys independent of the translated labels shown to operators.
def actions = [[key: "list", label: "조회"]]
def manual = seatProducts.findAll { it.fulfillment == "manual" }
manual.each {
  actions << [key: "publish:" + it.id, label: it.name + " 변경표 생성"]
}
if (manual) {
  actions.addAll([[key: "approve", label: "승인"], [key: "apply", label: "반영 및 재시도"]])
  manual.each { actions << [key: "confirm:" + it.id, label: it.name + " 마지막 좌석 반납 확인"] }
}
seatProducts.findAll { it.fulfillment == "groupBudget" }.each {
  actions << [key: "confirm:" + it.id, label: "마지막 예산 해제 확인 · " + it.id]
}
seatProducts.each {
  actions << [key: "recover:" + it.id, label: "초과 반납 1건 확정 · " + it.id]
}
def deskInputs = [
  [name: "gsh_input_action", label: "작업", description: "변경표를 검토하고 한도 초과 또는 마지막 반납을 처리합니다.",
    type: "string", formElementType: "dropdown", required: true, dropdownValueFormat: "json",
    dropdownJsonValue: GrouperUtil.objectMapper.writeValueAsString(actions)],
  [name: "gsh_input_id", label: "변경표 번호 또는 반납 확인 코드", description: "이 칸을 비워 조회한 뒤 직원과 금액을 대조하세요. 초과 반납은 개별 반납 코드를 입력하면 즉시 한 건을 회수합니다.",
    type: "string", formElementType: "text", required: false, validationType: "none"]]
new GcDbAccess().sql("""select distinct config_file_name, config_key from grouper_config
  where (config_file_name = 'grouper.properties' and config_key like 'grouperGshTemplate.myMemberships.%')
     or (config_file_name = 'grouper.text.en.us.properties'
         and config_key in ('myGroupsDescription', 'myGroupsMembershipsDescription', 'institutionName',
           'indexGrouperDescription', 'myGroupsJoinDescription'))""").selectList(Map).each { row ->
  new GrouperDbConfig().configFileName(row.config_file_name).propertyName(row.config_key).delete()
}

// The portal reads Grouper's last successfully seeded catalog, never the deployment file.
// The live approvers come from group membership. Do not copy login IDs into the catalog.
def published = [automaticServices: automaticServices, directories: catalog.directories,
  products: catalog.products.collect { it.findAll { key, value -> key != 'approvers' } },
  requests: policy.collectEntries { name, request -> [(name): request.findAll { key, value -> key != 'approvers' }] },
  services: services]
// The catalog, service assignments, reviewer handovers and matching workflows commit together.
GrouperTransaction.callbackGrouperTransaction { tx ->
  automaticEntries(previous).each { service ->
    def connector = oldConnectors[service.id]
    if (connector && (automaticGroups[service.id]?.name != service.accountProvisioningGroup || connector != connectors[service.id])) {
      def oldGroup = GroupFinder.findByName(session, service.accountProvisioningGroup, false)
      if (oldGroup) GrouperProvisioningService.deleteAttributeAssign(oldGroup, connector)
    }
  }
  automaticGroups.each { id, group -> provision(group, [connectors[id]]) }
  changes.each(retire)
  seatChanges.each { change ->
    change.obsolete.each { GrouperProvisioningService.deleteAttributeAssign(change.group, it) }
    if (change.retired) {
      licensePrivileges.each { change.group.revokePriv(operators.toSubject(), it, false) }
      def oldReviewers = "app:approvers:" + change.service + "Seats"
      if (!assignments.containsKey(oldReviewers)) GroupFinder.findByName(session, oldReviewers, false)?.replaceMembers([])
    }
  }
  assignments.each { name, logins ->
    def group = name == operators.name ? operators : saveGroup(name)
    def members = logins.collect { subjects[it] }
    if (name == operators.name && admin) members = (members + admin).unique()
    group.replaceMembers(members)
    reviewerGroups[name] = group
  }
  policy.each(configure)
  if (admin) {
    policy.keySet().each { name -> GroupFinder.findByName(session, name, true).addMember(admin, false) }
  }
  saveGroup(administrators).replaceMembers(admin ? [admin] : [])
  seatProducts.each(licenseGroup)
  // Existing entitlement paths are also used by AD, SCIM and workflow history.
  // Include them in service folders through nested membership.
  def serviceDef = new AttributeDefSave(session).assignName("app:services:serviceDef").
    assignCreateParentStemsIfNotExist(true).assignAttributeDefType(AttributeDefType.service).
    assignValueType(AttributeDefValueType.marker).assignToStem(true).save()
  ((previous.services ?: [:]).keySet() - services.keySet()).each { id ->
    def stem = StemFinder.findByName(session, "app:services:folders:" + id, false)
    stem?.attributeDelegate?.removeAttributeByName("app:services:tags:" + id)
    GroupFinder.findByName(session, "app:services:folders:" + id + ":members", false)?.replaceMembers([])
  }
  services.each { id, service ->
    def path = "app:services:folders:" + id
    def members = saveGroup(path + ":members")
    members.replaceMembers(service.groups.collect { GroupFinder.findByName(session, it, true).toSubject() })
    members.grantPriv(members.toSubject(), AccessPrivilege.READ, false)
    def tag = new AttributeDefNameSave(session, serviceDef).assignName("app:services:tags:" + id).
      assignCreateParentStemsIfNotExist(true).save()
    StemFinder.findByName(session, path, true).attributeDelegate.assignAttribute(tag)
  }
  registerForm("licenseDesk", "서비스 라이선스 변경표", deskInputs, operators)
  new GrouperDbConfig().configFileName("grouper.properties").propertyName(catalogKey).
    value(GrouperUtil.objectMapper.writeValueAsString(published)).store()
  return null
}
println "Published portal catalog with " + policy.size() + " workflows"
