import com.zaxxer.hikari.HikariDataSource
import edu.internet2.middleware.grouper.app.loader.db.GrouperLoaderDb
import edu.internet2.middleware.grouper.internal.dao.hib3.Hib3DAO
import io.syscall.identity.grouper.GrouperDataSource
import io.syscall.identity.grouper.SeatLedger
import org.hibernate.engine.jdbc.connections.spi.ConnectionProvider

def provider = Hib3DAO.getSessionFactory().serviceRegistry.getService(ConnectionProvider)
def pool = provider.unwrap(HikariDataSource)
assert pool.maximumPoolSize == System.getenv("GROUPER_DATABASE_CONNECTION_POOL_SIZE").toInteger()
def active = pool.hikariPoolMXBean.activeConnections
new GrouperLoaderDb("grouper").connection().withCloseable { connection ->
  assert pool.hikariPoolMXBean.activeConnections == active + 1
  assert connection.isValid(2)
}
assert pool.hikariPoolMXBean.activeConnections == active

assert GrouperDataSource.ledger() instanceof SeatLedger
def ledgerPool = GrouperDataSource.pool(System.getenv("GROUPER_DATABASE_URL"), "svc_license",
  System.getenv("LICENSE_DATABASE_PASSWORD"))
assert !ledgerPool.is(pool)
assert ledgerPool.jdbcUrl == pool.jdbcUrl
assert ledgerPool.maximumPoolSize == 2 && ledgerPool.minimumIdle == 0
ledgerPool.connection.withCloseable { connection ->
  assert connection.metaData.userName == "svc_license"
  assert !connection.autoCommit
}
assert ledgerPool.hikariPoolMXBean.activeConnections == 0
println "Verified shared Grouper HikariCP pool"
