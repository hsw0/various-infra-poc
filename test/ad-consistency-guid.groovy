import edu.internet2.middleware.grouper.ldap.LdapAttribute
import edu.internet2.middleware.grouper.ldap.LdapEntry
import edu.internet2.middleware.grouper.ldap.LdapModificationType
import edu.internet2.middleware.grouper.ldap.LdapSearchScope

// Run with the image's Groovy and Grouper libraries. No AD or database is touched.
def script = args ? args[0] : "/run/grouper/scripts/ad-consistency-guid.gsh"
def job = new GroovyShell(getClass().classLoader).parse(new File(script))
def bases = [users: "OU=Users,DC=example", groups: "OU=Groups,DC=example"]
def enabled = [users: true, groups: true]
def attribute = "mS-DS-ConsistencyGuid"
def directory = [:]
def writes = []
def reads = []
def add = { kind, name, guid, current = null ->
  def entry = new LdapEntry("CN=" + name + "," + bases[kind])
  entry.addAttribute(new LdapAttribute("objectGUID", guid))
  entry.addAttribute(current == null ? new LdapAttribute(attribute) : new LdapAttribute(attribute, current))
  directory[entry.dn] = entry
  entry
}
def existing = { row -> row.getAttribute(attribute).binaryValues.first() }
def onWrite = { row, value -> row.addAttribute(new LdapAttribute(attribute, value)) }
def byGuid = { target ->
  assert target ==~ /<GUID=[0-9a-f]{32}>/
  directory.values().find { row ->
    target == "<GUID=" + row.getAttribute("objectGUID").binaryValues.first().encodeHex() + ">"
  }
}
def ldap = new Expando()
ldap.list = { server, dn, scope, filter, fields, limit ->
  assert server == "ad" && limit == null
  if (scope == LdapSearchScope.OBJECT_SCOPE) {
    def row = byGuid(dn)
    reads << row.dn
    assert fields.toList() == ["objectGUID", attribute]
    return [row]
  }
  assert scope == LdapSearchScope.ONELEVEL_SCOPE
  if (dn == bases.users) {
    assert filter.contains("(objectCategory=person)(objectClass=user)(!(objectClass=computer))")
  } else {
    assert dn == bases.groups
    assert filter.contains("(objectClass=group)(!(adminCount=1))(!(isCriticalSystemObject=TRUE))")
  }
  boolean missing = filter.contains("(!(" + attribute + "=*))")
  assert fields.toList() == [missing ? "objectGUID" : attribute]
  directory.values().findAll { row ->
    row.dn.endsWith("," + dn) && row.getAttribute(attribute).values.empty == missing
  }
}
ldap.internal_modifyHelper = { server, dn, changes ->
  assert server == "ad" && changes.size() == 1
  def item = changes[0]
  assert item.ldapModificationType == LdapModificationType.ADD_ATTRIBUTE
  assert item.attribute.name == attribute && !item.attribute.stringValues
  assert item.attribute.binaryValues.size() == 1
  def value = item.attribute.binaryValues.first()
  assert value.length == 16
  def row = byGuid(dn)
  assert Arrays.equals(value, row.getAttribute("objectGUID").binaryValues.first())
  writes << row.dn
  onWrite(row, value)
}

def guid = { int n -> String.format("33221100554477668899aabbccddee%02x", n).decodeHex() }
def employee = add("users", "Alice", guid(1))
def team = add("groups", "Team", guid(2))
def migrated = add("users", "Migrated", guid(3), guid(4))
def retained = add("groups", "Retained", guid(5), guid(6))
def trial = job.initializeGuids(ldap, bases, enabled, true, 2)
assert trial.counts.users.wouldInitialize == 1 && trial.counts.groups.wouldInitialize == 1
assert !writes && !reads
def limited = job.initializeGuids(ldap, bases, enabled, false, 1)
assert limited.counts.users.initialized == 1 && limited.counts.groups.deferred == 1
assert Arrays.equals(existing(employee), guid(1))
assert writes == [employee.dn] && reads == writes
def retry = job.initializeGuids(ldap, bases, enabled, false, 1)
assert retry.counts.groups.initialized == 1 && Arrays.equals(existing(team), guid(2))
def again = job.initializeGuids(ldap, bases, enabled, false, 2)
assert !again.problems && again.counts.values().every { it.assigned == 2 && it.missing == 0 }
assert Arrays.equals(existing(migrated), guid(4)) && Arrays.equals(existing(retained), guid(6))
assert writes == [employee.dn, team.dn] && reads == writes

// A group's existing GUID also blocks a user candidate in users-only mode.
add("users", "Collision", guid(6))
add("groups", "Duplicate", guid(7), guid(4))
add("groups", "Disabled", guid(8))
add("users", "Malformed", new byte[15])
add("groups", "NotBinary", guid(9), "wrong")
def invalid = job.initializeGuids(ldap, bases, [users: true, groups: false], false, 10)
assert invalid.counts.users.conflict == 1 && invalid.counts.users.invalid == 1
assert invalid.counts.groups.duplicate == 1 && invalid.counts.groups.invalid == 1
assert invalid.problems.size() == 4 && writes.size() == 2

directory.clear()
writes.clear()
reads.clear()
def same = add("users", "Race", guid(10))
def changed = add("users", "Restored", guid(11))
def denied = add("users", "Denied", guid(12))
def last = add("users", "Last", guid(13))
onWrite = { row, value ->
  if (row != denied) row.addAttribute(new LdapAttribute(attribute, row == changed ? guid(14) : value))
  if (row != last) throw new IllegalStateException("sensitive LDAP diagnostics")
}
def race = job.initializeGuids(ldap, bases, enabled, false, 10)
assert race.counts.users.concurrent == 1 && race.counts.users.conflict == 1
assert race.counts.users.ldapErrors == 1 && race.counts.users.initialized == 1
assert Arrays.equals(existing(same), guid(10)) && Arrays.equals(existing(changed), guid(14))
assert writes.size() == 4 && reads == writes && !race.problems.toString().contains("sensitive")

// An incomplete inventory can hide a duplicate. No writes until both OUs were read.
ldap.list = { Object... ignored -> throw new IllegalStateException("sensitive LDAP diagnostics") }
def unavailable = job.initializeGuids(ldap, bases, enabled, false, 10)
assert unavailable.counts.values().every { it.ldapErrors == 1 }
assert writes.size() == 4 && !unavailable.problems.toString().contains("sensitive")
println "Verified AD GUID initialization, limits, idempotence, duplicates, races and LDAP errors"
