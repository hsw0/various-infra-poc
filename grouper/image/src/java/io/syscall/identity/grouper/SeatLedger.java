package io.syscall.identity.grouper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.HexFormat;
import java.util.Objects;
import javax.sql.DataSource;

/** Coordinates manually assigned seats and the internal budgets of group-based services. */
public final class SeatLedger {
  private final DataSource source;

  public SeatLedger(DataSource source) {
    this.source = Objects.requireNonNull(source);
  }

  public long publish(String service) {
    return transaction(service, db -> publish(db, service));
  }

  /** Short reference to the exact ledger row reviewed in Grouper or Backstage. */
  public static String confirmationCode(String service, String subjectId, String revision) {
    byte[] key = String.join("\0", service, subjectId, revision).getBytes(StandardCharsets.UTF_8);
    try {
      byte[] digest = MessageDigest.getInstance("SHA-256").digest(key);
      var hex = HexFormat.of().withUpperCase();
      return hex.formatHex(digest, 0, 3) + "-" + hex.formatHex(digest, 3, 6);
    } catch (NoSuchAlgorithmException impossible) {
      throw new AssertionError(impossible);
    }
  }

  public String confirmEmpty(String service, String actor, String code) {
    return transaction(service, db -> {
      requireOperator(db, actor);
      // Hold the reviewed row through the acknowledgement, even if its owner
      // was reassigned the same seat and amount since the operator's lookup.
      try (var statement = db.prepareStatement("""
          SELECT subject_id, revision FROM license.managed_seats WHERE target_id = ? LIMIT 2 FOR UPDATE
          """)) {
        statement.setString(1, service);
        try (var rows = statement.executeQuery()) {
          if (!rows.next()) throw new IllegalStateException("Expected a final managed return for " + service);
          String expected = confirmationCode(service, rows.getString(1), rows.getString(2));
          if (rows.next()) throw new IllegalStateException("Expected a final managed return for " + service);
          if (!expected.equalsIgnoreCase(code)) throw new IllegalStateException("Final seat changed");
        }
      }
      return confirmEmpty(db, service);
    });
  }

  /** A simultaneous departure can leave more returns than a full sync may accept. */
  public long recoverReturn(String service, String actor, String code, boolean budgetWritable) {
    return transaction(service, db -> {
      requireOperator(db, actor);
      if (code == null) throw new IllegalStateException("Missing return code");
      long id = publish(db, service, code);
      int approved = update(db, """
          UPDATE license.change_plan SET approved_by = ?, approved_at = clock_timestamp()
          WHERE id = ? AND recovery AND (fulfillment = 'manual' OR ?)
          """, actor, id, budgetWritable);
      // A one-person recovery never leaves a pending plan that a job could apply later.
      if (approved != 1 || applyItems(db, service, id, null) != 1) {
        throw new IllegalStateException("Return could not be verified");
      }
      return id;
    });
  }

  public long publishManual(String service) {
    return transaction(service, db -> {
      requireManual(db, service);
      return publish(db, service);
    });
  }

  public long previewManual(String service, String actor, String subjectId, String seat, Integer cents, String code) {
    return transaction(service, db -> {
      requireOperator(db, actor);
      requireManual(db, service);
      if (subjectId != null || seat != null || cents != null || code != null) {
        String revision = scalar(db, String.class, """
            SELECT revision FROM license.managed_seats WHERE target_id = ?
              AND (subject_id, seat, cents) = (?, ?, ?) FOR UPDATE
            """, service, subjectId, seat, cents);
        if (revision == null || !confirmationCode(service, subjectId, revision).equalsIgnoreCase(code)) {
          throw new IllegalStateException("Final seat changed for " + service);
        }
        confirmEmpty(db, service);
      } else if (scalar(db, Boolean.class, """
          SELECT EXISTS (SELECT FROM license.seat_scope JOIN license.ledger_state USING (target_id)
            WHERE target_id = ? AND NOT populated AND has_managed)
          """, service)) {
        // Even a still-valid confirmation from another preview needs a fresh review.
        throw new IllegalStateException("Confirm the final seat for " + service);
      }
      return publish(db, service);
    });
  }

  public long approveManual(String service, long id, String actor) {
    return transaction(service, db -> approve(db, service, id, actor, null));
  }

  public int applyManual(String service, long id) {
    return transaction(service, db -> apply(db, service, id, null));
  }

  public int approveAndApply(String service, long id, String digest, String actor) {
    return transaction(service, db -> {
      if (digest == null) throw new IllegalStateException("Plan " + id + " is not awaiting approval");
      approve(db, service, id, actor, digest);
      return apply(db, service, id, null);
    });
  }

  /** Only apply the subject/action pairs accepted by Grouper's full-sync safeguards. */
  public int applyBudget(String service, long id, String requestsJson) {
    Objects.requireNonNull(requestsJson, "Missing budget actions");
    return transaction(service, db -> apply(db, service, id, requestsJson));
  }

  private static void requireOperator(Connection db, String actor) throws SQLException {
    if (!scalar(db, Boolean.class, "SELECT EXISTS (SELECT FROM license.operators WHERE subject_id = ?)", actor)) {
      throw new IllegalStateException("Not a license operator");
    }
  }

  private static void requireManual(Connection db, String service) throws SQLException {
    if (!scalar(db, Boolean.class, """
        SELECT EXISTS (SELECT FROM license.seat_scope WHERE target_id = ? AND fulfillment = 'manual')
        """, service)) throw new IllegalStateException(service + " is not a manual seat target");
  }

  private static String confirmEmpty(Connection db, String service) throws SQLException {
    String deadline = scalar(db, String.class, """
        UPDATE license.target t SET allow_empty_until = clock_timestamp() + interval '10 minutes',
          allow_empty_seat = l.final_seat
        FROM license.ledger_state l JOIN license.seat_scope s USING (target_id)
        WHERE t.target_id = ? AND t.target_id = l.target_id AND l.final_seat IS NOT NULL AND NOT s.populated
        RETURNING t.allow_empty_until::text
        """, service);
    if (deadline == null) throw new IllegalStateException("Expected a final managed return for " + service);
    checkScope(db, service);
    return deadline;
  }

  private static void checkScope(Connection db, String service) throws SQLException {
    Boolean populated = scalar(db, Boolean.class, """
        SELECT populated FROM license.seat_scope WHERE target_id = ? AND valid
        """, service);
    if (populated == null) throw new IllegalStateException("Incomplete or unexpected license scope for " + service);
    if (populated) {
      update(db, """
          UPDATE license.target SET allow_empty_until = NULL, allow_empty_seat = NULL
          WHERE target_id = ? AND allow_empty_until IS NOT NULL
          """, service);
    } else if (scalar(db, Boolean.class, """
        SELECT has_managed AND NOT confirmed FROM license.ledger_state WHERE target_id = ?
        """, service)) {
      throw new IllegalStateException("Confirm empty license group for " + service);
    }
  }

  private static long publish(Connection db, String service) throws SQLException {
    return publish(db, service, null);
  }

  private static long publish(Connection db, String service, String recoveryCode) throws SQLException {
    if (recoveryCode == null) checkScope(db, service);
    Long previous = scalar(db, Long.class, "SELECT max(id) FROM license.change_plan WHERE target_id = ?", service);
    Long id = scalar(db, Long.class, """
        INSERT INTO license.change_plan (target_id, fulfillment, recovery)
        SELECT target_id, fulfillment, ? FROM license.seat_scope WHERE target_id = ? AND valid RETURNING id
        """, recoveryCode != null, service);
    if (id == null) throw new IllegalStateException("Incomplete or unexpected license scope for " + service);
    // Preserve a ticket only for the same unresolved change, including its source and ledger revisions.
    int captured = update(db, """
        INSERT INTO license.change_plan_item (plan_id, snapshot, ticket, status)
        SELECT p.id, c, CASE WHEN c.action IS NOT NULL THEN coalesce(i.ticket, gen_random_uuid()) END,
          CASE WHEN c.action IS NULL THEN 'UNCHANGED' WHEN c.action = 'REVIEW' THEN 'REVIEW' ELSE 'PENDING' END
        FROM license.change_plan p JOIN license.comparison c ON c.target_id = p.target_id
        LEFT JOIN license.change_plan prior ON prior.id = ? AND prior.fulfillment = p.fulfillment
        LEFT JOIN license.change_plan_item i ON i.plan_id = prior.id
          AND i.subject_id = c.subject_id AND i.status IN ('PENDING','FAILED','REVIEW') AND i.snapshot = c
        WHERE p.id = ? AND (NOT p.recovery OR EXISTS (
          SELECT FROM license.excess_returns r JOIN license.managed_seats m USING (target_id, subject_id, revision)
          WHERE r.target_id = p.target_id AND r.fulfillment = p.fulfillment AND r.code = upper(?)
            AND r.subject_id = c.subject_id AND r.revision = c.revision
          FOR UPDATE OF m))
        """, previous, id, recoveryCode);
    if (recoveryCode != null && captured != 1) throw new IllegalStateException("Excess return changed");
    String excess = scalar(db, String.class, """
        SELECT removals || ' of ' || managed FROM license.removal_limits WHERE plan_id = ? AND removals > allowance
        """, id);
    if (excess != null) throw new IllegalStateException("Excessive license removals for " + service + " (" + excess + ")");
    update(db, """
        UPDATE license.change_plan p SET digest = v.digest FROM license.plan_integrity v
        WHERE p.id = ? AND p.id = v.id
        """, id);
    if (previous != null) {
      update(db, "UPDATE license.change_plan SET expires_at = least(expires_at, clock_timestamp()) WHERE id = ?", previous);
      update(db, """
          UPDATE license.change_plan_item SET status = 'EXPIRED' WHERE plan_id = ? AND status IN ('PENDING','FAILED')
          """, previous);
    }
    return id;
  }

  private static long approve(Connection db, String service, long id, String actor, String digest) throws SQLException {
    requireOperator(db, actor);
    int updated = update(db, """
        UPDATE license.change_plan p SET approved_by = ?, approved_at = clock_timestamp()
        FROM license.plan_integrity v
        WHERE p.id = ? AND p.target_id = ? AND p.approved_by IS NULL AND p.expires_at > clock_timestamp()
          AND NOT p.recovery AND p.fulfillment = 'manual' AND EXISTS (SELECT FROM license.seat_scope s
            WHERE s.target_id = p.target_id AND s.fulfillment = p.fulfillment)
          AND v.id = p.id AND p.digest = v.digest AND p.digest = coalesce(?::text, v.digest)
          AND EXISTS (SELECT FROM license.change_plan_item i WHERE i.plan_id = p.id AND i.status = 'PENDING')
        """, actor, id, service, digest);
    if (updated != 1) throw new IllegalStateException("Plan " + id + " is not awaiting approval");
    return id;
  }

  private static int apply(Connection db, String service, long id, String requests) throws SQLException {
    checkScope(db, service);
    // Match both the published and the current policy. A change of fulfillment
    // must never turn an unapproved manual plan into an automatic budget change.
    Boolean ready = scalar(db, Boolean.class, """
        SELECT true FROM license.change_plan p JOIN license.plan_integrity v USING (id)
        JOIN license.seat_scope s ON s.target_id = p.target_id AND s.fulfillment = p.fulfillment
        WHERE p.id = ? AND p.target_id = ? AND p.expires_at > clock_timestamp() AND p.digest = v.digest
          AND NOT p.recovery AND p.fulfillment = ? AND (p.fulfillment = 'groupBudget' OR p.approved_at IS NOT NULL)
        FOR UPDATE OF p
        """, id, service, requests == null ? "manual" : "groupBudget");
    if (ready == null) throw new IllegalStateException("Plan " + id + " is expired, changed or unapproved");
    return applyItems(db, service, id, requests);
  }

  private static int applyItems(Connection db, String service, long id, String requests) throws SQLException {
    int verified = 0;
    // Apply replacements before returns. A failed or stale replacement must not free the last seat.
    try (var statement = db.prepareStatement("""
        SELECT subject_id, (snapshot).action, (snapshot).group_id, (snapshot).new_seat,
          (snapshot).new_cents, (snapshot).revision
        FROM license.change_plan_item
        WHERE plan_id = ? AND status IN ('PENDING','FAILED')
          AND (?::jsonb IS NULL OR ?::jsonb ->> subject_id = (snapshot).action)
        ORDER BY (snapshot).action = 'REMOVE', subject_id
        """)) {
      bind(statement, id, requests, requests);
      try (var rows = statement.executeQuery()) {
        while (rows.next()) {
          if (applyRow(db, service, id, rows)) verified++;
        }
      }
    }
    // A failed attempt may reuse the acknowledgement only while its original row remains.
    update(db, """
        UPDATE license.target t SET allow_empty_until = NULL, allow_empty_seat = NULL
        FROM license.ledger_state l WHERE t.target_id = ? AND t.target_id = l.target_id
          AND t.allow_empty_until IS NOT NULL AND t.allow_empty_seat IS DISTINCT FROM l.final_seat
        """, service);
    return verified;
  }

  private static String outcome(Connection db, long id, String subject) throws SQLException {
    return scalar(db, String.class,
        "SELECT outcome FROM license.item_state WHERE plan_id = ? AND subject_id = ?", id, subject);
  }

  private static boolean applyRow(Connection db, String service, long id, ResultSet row) throws SQLException {
    String subject = row.getString("subject_id");
    String status;
    String error = null;
    var savepoint = db.setSavepoint();
    try {
      status = outcome(db, id, subject);
      if ("PENDING".equals(status)) {
        switch (row.getString("action")) {
          case "ADD" -> update(db, """
              INSERT INTO license.managed_seats (target_id, group_id, subject_id, seat, cents, managed)
              VALUES (?, ?, ?, ?, ?, true)
              """, service, row.getString("group_id"), subject, row.getString("new_seat"), row.getInt("new_cents"));
          case "UPDATE" -> update(db, """
              UPDATE license.managed_seats SET seat = ?, cents = ?
              WHERE target_id = ? AND subject_id = ? AND revision = ?
              """, row.getString("new_seat"), row.getInt("new_cents"), service, subject, row.getString("revision"));
          case "REMOVE" -> update(db, """
              DELETE FROM license.managed_seats m USING license.ledger_state l
              WHERE m.target_id = ? AND m.subject_id = ? AND m.revision = ? AND l.target_id = m.target_id
                AND (l.final_seat IS NULL OR l.confirmed)
              """, service, subject, row.getString("revision"));
          default -> throw new SQLException("Unexpected license action", "P0001");
        }
        status = outcome(db, id, subject);
        if (!"VERIFIED".equals(status)) throw new SQLException("License read-back mismatch", "P0001");
      }
    } catch (SQLException failure) {
      // Cancel the whole job on query cancellation. A row failure only records its SQLSTATE.
      error = failure.getSQLState();
      if ("57014".equals(error)) throw failure;
      db.rollback(savepoint);
      status = "FAILED";
    }
    db.releaseSavepoint(savepoint);
    update(db, """
        UPDATE license.change_plan_item SET status = ?, attempts = attempts + 1,
          checked_at = clock_timestamp(), error = ? WHERE plan_id = ? AND subject_id = ?
        """, status, error, id, subject);
    return "VERIFIED".equals(status);
  }

  @FunctionalInterface
  private interface Work<T> {
    T run(Connection db) throws SQLException;
  }

  private <T> T transaction(String service, Work<T> work) {
    try (var db = source.getConnection()) {
      db.setTransactionIsolation(Connection.TRANSACTION_READ_COMMITTED);
      db.setAutoCommit(false);
      try {
        // Return approvals take the same service lock on Grouper's own membership transaction.
        // Use separate statements after waiting so they see the preceding transaction's commit.
        try (var lock = db.prepareStatement("SELECT pg_advisory_xact_lock(197732161, hashtext(?))")) {
          lock.setString(1, service);
          lock.execute();
        }
        T result = work.run(db);
        db.commit();
        return result;
      } catch (SQLException | RuntimeException | Error failure) {
        try {
          db.rollback();
        } catch (SQLException rollback) {
          failure.addSuppressed(rollback);
        }
        throw failure;
      }
    } catch (SQLException failure) {
      throw new IllegalStateException("License transaction failed", failure);
    }
  }

  private static void bind(PreparedStatement statement, Object... args) throws SQLException {
    for (int i = 0; i < args.length; i++) statement.setObject(i + 1, args[i]);
  }

  private static int update(Connection db, String sql, Object... args) throws SQLException {
    try (var statement = db.prepareStatement(sql)) {
      bind(statement, args);
      return statement.executeUpdate();
    }
  }

  private static <T> T scalar(Connection db, Class<T> type, String sql, Object... args) throws SQLException {
    try (var statement = db.prepareStatement(sql)) {
      bind(statement, args);
      try (var rows = statement.executeQuery()) {
        if (!rows.next()) return null;
        T value = rows.getObject(1, type);
        if (rows.next()) throw new SQLException("Expected one license result", "21000");
        return value;
      }
    }
  }
}
