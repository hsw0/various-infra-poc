package io.syscall.identity.grouper;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import javax.sql.DataSource;
import org.hibernate.cfg.Environment;
import org.hibernate.engine.jdbc.connections.internal.DatasourceConnectionProviderImpl;

/** The loader and Hibernate share a pool for each database in this JVM. */
public final class GrouperDataSource extends DatasourceConnectionProviderImpl {
  private record Database(String url, String user, String password) {}
  private static final Map<Database, HikariDataSource> pools = new ConcurrentHashMap<>();

  public static DataSource pool(String url, String user, String password) {
    return pools.computeIfAbsent(new Database(url, user, password), db -> {
      HikariConfig config = new HikariConfig();
      config.setJdbcUrl(db.url());
      config.setUsername(db.user());
      config.setPassword(db.password());
      config.setMaximumPoolSize(Integer.parseInt(System.getenv().getOrDefault("GROUPER_DATABASE_CONNECTION_POOL_SIZE", "32")));
      config.setMinimumIdle(0);
      config.setIdleTimeout(55_000);
      config.setAutoCommit(false);
      HikariDataSource source = new HikariDataSource(config);
      Runtime.getRuntime().addShutdownHook(new Thread(source::close));
      return source;
    });
  }

  @Override
  public void configure(Map settings) {
    setDataSource(pool((String) settings.get(Environment.URL), (String) settings.get(Environment.USER),
        (String) settings.get(Environment.PASS)));
    // Credentials belong to the pool. Hikari rejects getConnection(user, password).
    super.configure(Map.of());
  }

  @Override
  public boolean supportsAggressiveRelease() {
    return false;
  }
}
