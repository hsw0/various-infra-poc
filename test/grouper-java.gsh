import edu.internet2.middleware.grouper.Group
import edu.internet2.middleware.grouper.app.loader.db.GrouperLoaderDb
import edu.internet2.middleware.grouper.app.scim2Provisioning.GrouperScim2ApiCommands
import edu.internet2.middleware.grouper.privs.PrivilegeHelper
import io.syscall.identity.grouper.AdIdentifiers
import io.syscall.identity.grouper.AdSubjectSource
import io.syscall.identity.grouper.MembershipBudgetProvisioner
import io.syscall.identity.grouper.GrouperDataSource
import io.syscall.identity.grouper.LicenseValues
import io.syscall.identity.grouper.ScimAttributes
import io.syscall.identity.grouper.ScimDirectory

// Read Class metadata directly without initializing adapters via Groovy's dynamic property lookup.
def classOrigin = { Class type ->
  def domain = Class.getMethod("getProtectionDomain").invoke(type)
  new File(domain.getCodeSource().getLocation().toURI()).canonicalFile
}

def home = new File(System.getenv("GROUPER_HOME")).canonicalFile
def lib = new File(home, "lib")
def extension = new File(lib, "syscall-grouper-extensions.jar")
assert extension.isFile()
[AdIdentifiers, AdSubjectSource, MembershipBudgetProvisioner, MembershipBudgetProvisioner.Config, GrouperDataSource, LicenseValues, ScimAttributes, ScimDirectory, io.syscall.identity.grouper.SeatLedger].each { type ->
  assert classOrigin(type) == extension
}
[GrouperLoaderDb, GrouperScim2ApiCommands, PrivilegeHelper].each { type ->
  assert classOrigin(type) == new File(home, "classes")
}
assert java.lang.reflect.Modifier.isSynchronized(PrivilegeHelper.getDeclaredMethod("wheelMemberCache").modifiers)
assert classOrigin(Group).parentFile == lib
assert classOrigin(Group) != extension
println "Verified Grouper extension JAR and class overrides"
