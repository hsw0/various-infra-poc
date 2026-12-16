import com.zaxxer.hikari.HikariDataSource
import edu.internet2.middleware.grouper.app.loader.db.GrouperLoaderDb
import edu.internet2.middleware.grouper.internal.dao.hib3.Hib3DAO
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
println "Verified shared Grouper HikariCP pool"
