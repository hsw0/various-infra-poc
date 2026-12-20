import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.changeLog.ChangeLogProcessorMetadata
import edu.internet2.middleware.grouper.changeLog.esb.consumer.EsbConsumer
import edu.internet2.middleware.grouper.changeLog.esb.consumer.EsbEvent
import edu.internet2.middleware.grouper.misc.GrouperDAOFactory
import edu.internet2.middleware.grouper.util.GrouperUtil
import io.syscall.identity.grouper.AdSubjectSource

GrouperSession.startRootSession()
def config = GrouperLoaderConfig.retrieveConfig()
def filter = config.propertyValueStringRequired("changeLog.consumer.slack.elfilter")
def alerts = GrouperUtil.objectMapper.readValue(new File("/run/secrets/notifications/groups.json"), List)
def rules = GrouperUtil.objectMapper.readValue(new File("/run/configmaps/catalog/permissions.json"), Map).requests
assert alerts.every { rules[it]?.directoryGroup }
def attributes = config.propertyValueStringRequired("changeLog.consumer.slack.publisher.addSubjectAttributes")
assert attributes.split(",")*.trim().sort() == ["displayName", "sAMAccountName"]
def event = new EsbEvent(fieldName: "members", membershipType: "flattened", sourceId: "ad",
    subjectId: AdSubjectSource.byLogin("minji.kim").id)
// Verify the same GUID lookup and attribute accessors used by EsbConsumer, without publishing.
def employee = event.retrieveSubject()
assert employee.getAttributeValueOrCommaSeparated("sAMAccountName") == "minji.kim"
assert employee.getAttributeValueOrCommaSeparated("displayName") == "김민지"
(rules.keySet() + ["access:org:Employee", "app:chatgpt:users"]).each { name ->
  event.groupName = name
  ["MEMBERSHIP_ADD", "MEMBERSHIP_DELETE"].each { action ->
    event.eventType = action
    assert EsbConsumer.matchesFilter(event, filter) == alerts.contains(name) : name
  }
}
println "Verified Grouper notification filter against relay policy"

// Replaying existing changes is optional. The default test never sends events.
def url = System.getenv("ESB_TEST_URL")
def sequences = System.getenv("ESB_TEST_SEQUENCES")
if (!url && !sequences) return
assert url && sequences
config.propertiesOverrideMap().put("changeLog.consumer.slack.publisher.url", url)
def dao = GrouperDAOFactory.getFactory().getChangeLogEntry()
def entries = sequences.split(",").collect { dao.findBySequenceNumber(it.toLong(), true) }
def metadata = new ChangeLogProcessorMetadata()
metadata.setConsumerName("slack")
def consumer = new EsbConsumer()
consumer.setConsumerName("slack")
def checkpoint = consumer.processChangeLogEntries(entries, metadata)
assert !metadata.isHadProblem(): metadata.getRecordProblemText()
assert checkpoint == entries.last().getSequenceNumber()
println "ESB replay complete"
