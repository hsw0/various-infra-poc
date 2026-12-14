import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GroupSave
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.Stem
import edu.internet2.middleware.grouper.app.loader.GrouperLoader
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderType
import edu.internet2.middleware.grouper.app.loader.ldap.LoaderLdapUtils
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningAttributeValue
import edu.internet2.middleware.grouper.app.provisioning.GrouperProvisioningService

def session = GrouperSession.startRootSession()
def groupBase = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired("deployment.ldap.groupBase")
def loader = new GroupSave(session).assignName("access:directoryLoader").assignCreateParentStemsIfNotExist(true).save()
def values = loader.getAttributeDelegate().assignAttribute(LoaderLdapUtils.grouperLoaderLdapAttributeDefName()).
  getAttributeAssign().getAttributeValueDelegate()
values.assignValue(LoaderLdapUtils.grouperLoaderLdapTypeName(), "LDAP_GROUP_LIST")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapServerIdName(), "ad")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapSourceIdName(), "ad")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapSearchDnName(), groupBase)
values.assignValue(LoaderLdapUtils.grouperLoaderLdapSearchScopeName(), "ONELEVEL_SCOPE")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapFilterName(),
  "(&(objectClass=group)(!(cn=*:*))(|(cn=Grouper Admin)(cn=division-*)(cn=department-*)(cn=team-*)))")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapExtraAttributesName(), "cn")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapGroupNameExpressionName(),
  'org:${groupAttributes["cn"] == "Grouper Admin" ? "Grouper-Admin" : groupAttributes["cn"]}')
values.assignValue(LoaderLdapUtils.grouperLoaderLdapGroupDisplayNameExpressionName(), 'org:${groupAttributes["cn"]}')
values.assignValue(LoaderLdapUtils.grouperLoaderLdapSubjectAttributeName(), "member")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapSubjectIdTypeName(), "subjectIdentifier")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapDeletePreviouslyManagedGroupsName(), "T")
values.assignValue(LoaderLdapUtils.grouperLoaderLdapQuartzCronName(), "0/30 * * * * ?")
def result = GrouperLoader.runJobOnceForGroup(session, loader)
assert result.startsWith("loader ran SUCCESS,") : result

def wheel = new GroupSave(session).assignName("etc:sysadmingroup").assignCreateParentStemsIfNotExist(true).save()
def admins = GroupFinder.findByName(session, "access:org:Grouper-Admin", true)
wheel.addMember(admins.toSubject(), false)

["awsIamIdC", "workOs"].each { target ->
  def orgTarget = new GrouperProvisioningAttributeValue(targetName: target, directAssignment: true,
    doProvision: target, stemScopeString: Stem.Scope.SUB.name())
  orgTarget.metadataNameValues.put("md_grouper_allowProvisionableRegexOverride",
    'groupExtension matches ^(division|department|team)-.+$')
  GrouperProvisioningService.saveOrUpdateProvisioningAttributes(orgTarget, admins.getParentStem())
}
GrouperProvisioningService.deleteAttributeAssign(admins.getParentStem(), "sandbox")

GrouperLoaderType.scheduleLdapLoads()
