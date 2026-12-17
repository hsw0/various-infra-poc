import edu.internet2.middleware.grouper.GroupFinder
import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.SubjectFinder
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils
import edu.internet2.middleware.grouper.privs.PrivilegeHelper
import org.ldaptive.ad.GlobalIdentifier

def session = GrouperSession.startRootSession()
def cn = System.getenv("TEST_TEAM")
assert cn ==~ /team-Test-[a-f0-9]{12}/
def team = GroupFinder.findByName(session, "access:org:" + cn, true)
def admins = GroupFinder.findByName(session, "access:org:Grouper-Admin", true)
def wheel = GroupFinder.findByName(session, "etc:sysadmingroup", true)
def admin = SubjectFinder.findByIdentifierAndSource("admin@example.org", "ad", true)
def restored = System.getenv("TEST_PHASE") == "restored"
assert wheel.hasImmediateMember(admins.toSubject())
assert admins.hasImmediateMember(admin) == restored
assert PrivilegeHelper.isWheelOrRoot(admin) == restored
assert team.name == "access:org:" + cn
assert team.hasImmediateMember(SubjectFinder.findByIdentifierAndSource("alice@example.org", "ad", true))
def attribute = "mS-DS-ConsistencyGuid"
def base = GrouperLoaderConfig.retrieveConfig().propertyValueStringRequired("deployment.ldap.groupBase")
def entries = LdapSessionUtils.ldapSession().list("ad", base, LdapSearchScope.ONELEVEL_SCOPE,
  "(&(objectClass=group)(cn=" + cn + "))", [attribute] as String[], null)
if (restored) {
  // Dropping the AD group must not grant a new object with the same CN its place.
  assert entries.empty
  team.delete()
} else {
  assert entries.size() == 1
  def bytes = entries.first().getAttribute(attribute).binaryValues.first()
  assert team.id == GlobalIdentifier.toString(bytes, false).toLowerCase(Locale.ROOT)
}
println "Verified directory loader phase " + System.getenv("TEST_PHASE")
