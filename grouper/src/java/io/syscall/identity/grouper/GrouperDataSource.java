package io.syscall.identity.grouper;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import javax.sql.DataSource;
import org.hibernate.cfg.Environment;
import org.hibernate.engine.jdbc.connections.internal.DatasourceConnectionProviderImpl;

/** Share connections within one JVM, keeping each database login in a separate pool. */
public final class GrouperDataSource extends DatasourceConnectionProviderImpl {
  private static final String LICENSE_USER = "svc_license";
  private record Database(String url, String user, String password) {}
  private static final Map<Database, HikariDataSource> pools = new ConcurrentHashMap<>();

  public static SeatLedger ledger() {
    String url = System.getenv("GROUPER_DATABASE_URL");
    String password = System.getenv("LICENSE_DATABASE_PASSWORD");
    if (url == null || url.isBlank() || password == null || password.isBlank()) {
      throw new IllegalStateException("Seat ledger requires GROUPER_DATABASE_URL and LICENSE_DATABASE_PASSWORD");
    }
    return new SeatLedger(pool(url, LICENSE_USER, password));
  }

  public static DataSource pool(String url, String user, String password) {
    return pools.computeIfAbsent(new Database(url, user, password), db -> {
      HikariConfig config = new HikariConfig();
      config.setJdbcUrl(db.url());
      config.setUsername(db.user());
      config.setPassword(db.password());
      config.setMaximumPoolSize(LICENSE_USER.equals(db.user()) ? 2
          : Integer.parseInt(System.getenv().getOrDefault("GROUPER_DATABASE_CONNECTION_POOL_SIZE", "32")));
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
