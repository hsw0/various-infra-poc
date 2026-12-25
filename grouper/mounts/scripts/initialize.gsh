import edu.internet2.middleware.grouper.GrouperSession
import edu.internet2.middleware.grouper.app.loader.GrouperLoader

// No daemon is running yet. Use its registered job so failures and counts reach the loader log.
GrouperSession.startRootSession()
GrouperLoader.runOnceByJobNameLocallyAndAssertSuccess("OTHER_JOB_adConsistencyGuidInitializer")
evaluate(new File("/run/grouper/scripts/bootstrap.gsh"))
evaluate(new File("/run/grouper/scripts/seed.gsh"))
