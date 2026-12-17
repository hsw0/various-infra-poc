import edu.internet2.middleware.grouper.ldap.LdapAttribute
import edu.internet2.middleware.grouper.ldap.LdapEntry
import edu.internet2.middleware.grouper.ldap.LdapSearchScope
import javax.naming.ldap.LdapName

// Run in a standalone GroovyMain JVM. No AD or PostgreSQL connection is needed.
def script = new File(args ? args[0] : "/run/grouper/scripts/organization.gsh")
def job = new GroovyShell(getClass().classLoader).parse(script)
def people = "OU=Users,DC=example"
def groups = "OU=Groups,DC=example"
def entry = { base, cn, number ->
  def row = new LdapEntry("CN=" + cn + "," + base)
  row.addAttribute(new LdapAttribute("cn", cn))
  row.addAttribute(new LdapAttribute("mS-DS-ConsistencyGuid", String.format("33221100554477668899aabbccddee%02x", number).decodeHex()))
  ["member", "memberOf", "displayName"].each { row.addAttribute(new LdapAttribute(it)) }
  row
}
def employee = entry(groups, "Employee", 1)
def admin = entry(groups, "Grouper Admin", 2)
def person = entry(people, "Alice", 3)
def aliceId = "00112233-4455-6677-8899-aabbccddee03"
def alice = new Expando(id: aliceId, sourceId: "ad", getAttributeValue: { name ->
  assert name == "distinguishedName"
  person.dn
})
def rows = [(people): [person], (groups): [employee, admin]]
def ldap = new Expando()
def searches = 0
ldap.list = { server, base, scope, filter, fields, limit ->
  assert server == "ad" && scope == LdapSearchScope.ONELEVEL_SCOPE && limit == null
  assert filter.contains("(mS-DS-ConsistencyGuid=*)") && fields.contains("mS-DS-ConsistencyGuid")
  searches++
  rows[base]
}
def existing = []
def memberships = [:]
def lookups = 0
def resolved = [(aliceId): alice]
def plan = {
  job.organizationPlan(ldap, people, groups, existing, memberships) { ids ->
    lookups++
    assert ids == [aliceId] as Set
    resolved
  }
}
[employee, admin].each { group ->
  person.getAttribute("memberOf").addStringValues([group.dn])
  group.getAttribute("member").addStringValues([person.dn])
}
def first = plan()
assert searches == 2 && lookups == 1 && first.every { it.add == [alice] && it.complete }
assert first*.name == ["access:org:Employee", "access:org:Grouper-Admin"]
assert first[0].id == "00112233-4455-6677-8899-aabbccddee01"
assert first[1].display == "Grouper Admin"
resolved = [:]
assert plan().every { !it.complete && !it.add && !it.remove }
resolved = [(aliceId): new Expando(id: aliceId, sourceId: "ad", getAttributeValue: { "CN=Stale," + people })]
assert plan().every { !it.complete && !it.add && !it.remove }
resolved = [(aliceId): alice]
existing = first.collect { [id: it.id, name: it.name] }
existing.each { memberships[it.id] = [[subjectId: aliceId]] }
employee.getAttribute("displayName").addStringValues(["All employees"])
def unchanged = plan()
assert unchanged[0].display == "All employees" && unchanged[0].target == existing[0]
assert unchanged.every { it.complete && !it.add && !it.remove } && lookups == 3

// A missing colleague must not keep Alice in Employee after both links disappear.
def missingId = "00112233-4455-6677-8899-aabbccddee04"
memberships[existing[0].id] << [subjectId: missingId]
employee.getAttribute("member").stringValues.clear()
def mixed = plan()[0]
assert !mixed.complete && !mixed.remove // Her backlink is still present.
person.getAttribute("memberOf").stringValues.remove(employee.dn)
mixed = plan()[0]
assert !mixed.complete && mixed.remove*.subjectId == [aliceId]

// A missing group or a missing user must leave existing memberships untouched.
rows[groups] = [employee]
rows[people] = []
def pending = plan()
assert pending.size() == 1 && !pending[0].complete && !pending[0].remove
rows[people] = [person]
def renamed = entry(groups, "team-Renamed", 2)
rows[groups] = [renamed]
assert plan()[0].name == existing[1].name && plan()[0].display == "team-Renamed"
rows[groups] = [entry(groups, "Grouper Admin", 2)]
assert !plan()[0].complete && !plan()[0].remove
person.getAttribute("memberOf").stringValues.clear()
assert plan()[0].complete && plan()[0].remove == memberships[existing[1].id]
rows[groups] << entry(groups, "Employee", 1)
try {
  plan()
  assert false : "Accepted an organization-wide clear"
} catch (IllegalStateException expected) {
  assert expected.message.contains("memberOf")
}
for (invalid in [entry(groups, "Employee", 4), entry(groups, "team-Duplicate", 3)]) {
  rows[groups] = [invalid]
  try {
    plan()
    assert false : "Accepted a reused name or GUID"
  } catch (IllegalStateException expected) {
    assert expected.message.contains("GUID")
  }
}
// The ID is single-valued binary. Text, truncated values or a second value cannot be identity keys.
for (values in [[], ["00112233-4455-6677-8899-aabbccddee07"], [new byte[15]], [new byte[16], new byte[16]]]) {
  def group = entry(groups, "team-Invalid", 7)
  def attr = group.getAttribute("mS-DS-ConsistencyGuid")
  attr.binaryValues.clear()
  values.each { attr.addValue(it) }
  rows[groups] = [group]
  try {
    plan()
    assert false : "Accepted a malformed AD group identity"
  } catch (IllegalArgumentException expected) {
    assert expected.message.contains("AD")
  }
}
// Reverse direction: an unresolvable grant still belongs to the original GUID.
def publisher = new GroovyShell(getClass().classLoader).parse(new File(script.parentFile, "directory-groups.gsh"))
def colleague = entry(people, "Colleague", 4)
def current = [person, colleague].collect { new LdapName(it.dn) } as Set
def changes = { links, granted = [:] ->
  publisher.directoryChanges("Portal-Example", new LdapName(people), granted.keySet() + missingId, granted, current, links)
}
def delta = changes([person, colleague])
assert delta.missing == [missingId] as Set && !delta.add
assert delta.remove == [new LdapName(person.dn)] as Set
assert !changes([person, colleague], resolved).remove
for (invalid in [[person], [person, entry(people, "Colleague", 3)],
                 [entry(people, "Alice", 4), entry(people, "Colleague", 3)]]) {
  try {
    changes(invalid, resolved)
    assert false : "Accepted a missing backlink, duplicate GUID or reused DN"
  } catch (IllegalStateException expected) {
    assert expected.message.contains("Portal-Example")
  }
}
println "Verified organization GUIDs, stable names, batch resolution and per-account removals"
