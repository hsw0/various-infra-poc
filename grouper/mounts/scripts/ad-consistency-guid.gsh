import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.app.loader.OtherJobScript
import edu.internet2.middleware.grouper.ldap.LdapAttribute
import edu.internet2.middleware.grouper.ldap.LdapModificationItem
import edu.internet2.middleware.grouper.ldap.LdapModificationType
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import edu.internet2.middleware.grouper.ldap.LdapSessionUtils
import edu.internet2.middleware.subject.config.SubjectConfig

// An AD GUID is 16 opaque bytes here. UUID byte ordering only matters for display.
byte[] guidBytes(entry, String name) {
  def attr = entry.getAttribute(name)
  if (!attr || attr.stringValues || attr.binaryValues.size() != 1) return null
  byte[] bytes = attr.binaryValues.first()
  bytes?.length == 16 ? bytes : null
}

def initializeGuids(ldap, Map bases, Map enabled, boolean dryRun, int maxChanges) {
  if (maxChanges < 1) throw new IllegalArgumentException("maxChanges must be positive")
  String attribute = "mS-DS-ConsistencyGuid"
  def filters = [
    users: "(objectCategory=person)(objectClass=user)(!(objectClass=computer))",
    groups: "(objectClass=group)(!(adminCount=1))(!(isCriticalSystemObject=TRUE))"
  ]
  def counts = bases.collectEntries { kind, base ->
    [(kind): [assigned: 0, missing: 0, initialized: 0, concurrent: 0, wouldInitialize: 0,
              deferred: 0, invalid: 0, duplicate: 0, conflict: 0, ldapErrors: 0]]
  }
  def problems = []
  def report = { kind, category, dn ->
    counts[kind][category]++
    if (problems.size() < 10) problems << "$category $dn"
  }

  // ONELEVEL excludes nested OUs. Grouper pages each search on a pinned connection.
  def search = { kind, predicate, field ->
    try {
      ldap.list("ad", bases[kind], LdapSearchScope.ONELEVEL_SCOPE,
        "(&" + filters[kind] + predicate + ")", [field] as String[], null)
    } catch (RuntimeException failure) {
      // Do not copy LDAP exceptions containing connection details into daemon history.
      report(kind, "ldapErrors", bases[kind] + " (" + failure.class.simpleName + ")")
      []
    }
  }
  // Check both OUs before the first ADD, even when only one type may be initialized.
  def owners = [:]
  bases.each { kind, base ->
    search(kind, "($attribute=*)", attribute).each { entry ->
      counts[kind].assigned++
      def value = guidBytes(entry, attribute)
      if (value == null) return report(kind, "invalid", entry.dn)
      def previous = owners.putIfAbsent(value.encodeHex().toString(), entry.dn)
      if (previous) report(kind, "duplicate", previous + " and " + entry.dn)
    }
  }
  boolean complete = !counts.values().any { it.ldapErrors }
  int attempted = 0
  bases.each { kind, base ->
    if (!complete || !enabled[kind]) return
    def tally = counts[kind]
    search(kind, "(!($attribute=*))", "objectGUID").each { entry ->
      tally.missing++
      byte[] original = guidBytes(entry, "objectGUID")
      if (original == null) return report(kind, "invalid", entry.dn)
      String key = original.encodeHex().toString()
      if (owners[key]) return report(kind, "conflict", owners[key] + " and " + entry.dn)
      if (attempted >= maxChanges) return tally.deferred++
      attempted++
      if (dryRun) return tally.wouldInitialize++

      // Bind by the original objectGUID. A replacement at the same DN must not inherit it.
      String target = "<GUID=" + key + ">"
      boolean added = false
      try {
        def item = new LdapModificationItem(LdapModificationType.ADD_ATTRIBUTE, new LdapAttribute(attribute, original))
        ldap.internal_modifyHelper("ad", target, [item])
        added = true
      } catch (RuntimeException ignored) {
        // Another writer may have won. Never retry the write or replace the winner.
      }
      try {
        def rows = ldap.list("ad", target, LdapSearchScope.OBJECT_SCOPE, "(objectClass=*)",
          ["objectGUID", attribute] as String[], null)
        if (rows.size() != 1 || !rows[0].getAttribute(attribute)?.values) {
          return report(kind, "ldapErrors", entry.dn)
        }
        def current = guidBytes(rows[0], attribute)
        def source = guidBytes(rows[0], "objectGUID")
        if (current == null || source == null) return report(kind, "invalid", entry.dn)
        def previous = owners.putIfAbsent(current.encodeHex().toString(), rows[0].dn)
        if (previous) report(kind, "duplicate", previous + " and " + rows[0].dn)
        if (!Arrays.equals(original, source) || !Arrays.equals(original, current)) {
          return report(kind, "conflict", entry.dn)
        }
        if (added) tally.initialized++
        else tally.concurrent++
      } catch (RuntimeException failure) {
        report(kind, "ldapErrors", entry.dn + " (" + failure.class.simpleName + ")")
      }
    }
  }
  [counts: counts, problems: problems]
}

def config = GrouperLoaderConfig.retrieveConfig()
def prefix = "deployment.ldap.consistencyGuid."
def bases = [
  users: SubjectConfig.retrieveConfig().propertyValueStringRequired("subjectApi.source.ldap.search.searchSubject.param.base.value"),
  groups: config.propertyValueStringRequired("deployment.ldap.groupBase")
]
def enabled = [users: config.propertyValueBoolean(prefix + "includeUsers", true),
               groups: config.propertyValueBoolean(prefix + "includeGroups", true)]
boolean dryRun = config.propertyValueBoolean(prefix + "dryRun", true)
int maxChanges = config.propertyValueInt(prefix + "maxChanges", 1000)
def result = initializeGuids(LdapSessionUtils.ldapSession(), bases, enabled, dryRun, maxChanges)
def stats = result.counts.values()
def log = OtherJobScript.retrieveHib3GrouperLoaderLogNotNull()
log.totalCount = stats.sum { it.assigned + it.missing }
log.updateCount = stats.sum { it.initialized }
int remaining = stats.sum { it.missing - it.initialized - it.concurrent }
def summary = "adConsistencyGuidInitializer dryRun=$dryRun maxChanges=$maxChanges remaining=$remaining " +
  "users=${result.counts.users} groups=${result.counts.groups}"
// The lightweight GSH runner sends println to stdout, outside the daemon's job history.
log.jobMessage = summary
if (result.problems) throw new IllegalStateException(summary + " " + result.problems.join(", "))
if (remaining && !dryRun) log.status = "WARNING"
println summary
