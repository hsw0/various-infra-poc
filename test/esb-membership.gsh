import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.loader.GrouperLoaderConfig
import edu.internet2.middleware.grouper.changeLog.ChangeLogProcessorMetadata
import edu.internet2.middleware.grouper.changeLog.esb.consumer.EsbConsumer
import edu.internet2.middleware.grouper.misc.GrouperDAOFactory

GrouperSession.startRootSession()
def config = new Properties()
new File("/tmp/esb-test.properties").withReader("UTF-8") { config.load(it) }
def overrides = GrouperLoaderConfig.retrieveConfig().propertiesOverrideMap()
config.findAll { k, v -> k.startsWith("changeLog.consumer.slack.") }.each { k, v -> overrides.put(k, v) }
overrides.put("changeLog.consumer.slack.publisher.url", System.getenv("ESB_TEST_URL"))
def dao = GrouperDAOFactory.getFactory().getChangeLogEntry()
def entries = System.getenv("ESB_TEST_SEQUENCES").split(",").collect { dao.findBySequenceNumber(it.toLong(), true) }
def metadata = new ChangeLogProcessorMetadata()
metadata.setConsumerName("slack")
def consumer = new EsbConsumer()
consumer.setConsumerName("slack")
def checkpoint = consumer.processChangeLogEntries(entries, metadata)
assert !metadata.isHadProblem(): metadata.getRecordProblemText()
assert checkpoint == entries.last().getSequenceNumber()
println "ESB replay complete"
