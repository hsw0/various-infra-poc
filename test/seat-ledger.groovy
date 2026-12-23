// Run with GroovyMain against the disposable copy made by postgres-init.sh.
import io.syscall.identity.grouper.SeatLedger
import org.postgresql.ds.PGSimpleDataSource
import java.sql.SQLException
import java.util.concurrent.Callable
import java.util.concurrent.CyclicBarrier
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

def url = System.getenv('TEST_JDBC_URL')
assert url ==~ /jdbc:postgresql:\/\/127\.0\.0\.1:\d+\/ledger/
def source = { String user, String passwordKey ->
  def ds = new PGSimpleDataSource()
  ds.setURL(url)
  ds.user = user
  ds.password = System.getenv(passwordKey)
  ds
}
def ledger = new SeatLedger(source('svc_license', 'LICENSE_DATABASE_PASSWORD'))
def denied = { String expected, Closure action ->
  try {
    action()
    assert false : "Expected rejection containing '$expected'"
  } catch (IllegalStateException failure) {
    assert failure.cause == null && failure.message.contains(expected) : failure
  }
}
def approved = { -> ledger.approveManual('figma', ledger.publish('figma'), 'bob') }
def race = { String rejection, Closure operation ->
  def start = new CyclicBarrier(2)
  def pool = Executors.newFixedThreadPool(2)
  try {
    def attempts = ['bob', 'jisoo.han'].collect { actor ->
      pool.submit({
        start.await(15, TimeUnit.SECONDS)
        try {
          return operation(actor)
        } catch (IllegalStateException failure) {
          assert failure.cause == null && failure.message.contains(rejection) : failure
          return -1
        }
      } as Callable)
    }
    attempts.collect { it.get(30, TimeUnit.SECONDS) }.sort()
  } finally {
    pool.shutdownNow()
  }
}

// Only the fixture connection can simulate Grouper edits and external seat changes.
source('svc_toolbox', 'TOOLBOX_DB_PASSWORD').connection.withCloseable { admin ->
  def exec = { String sql -> admin.createStatement().withCloseable { it.execute(sql) } }
  def one = { String sql ->
    admin.createStatement().withCloseable { statement ->
      def rows = statement.executeQuery(sql)
      assert rows.next() : sql
      def value = rows.getObject(1)
      assert !rows.next() : sql
      value
    }
  }
  assert one('SELECT current_database()') == 'ledger'
  exec('SET search_path = license, pg_catalog')
  def returnCode = { String service ->
    admin.prepareStatement('SELECT subject_id, revision FROM comparison WHERE target_id = ? AND managed').withCloseable { stmt ->
      stmt.setString(1, service)
      def rows = stmt.executeQuery()
      assert rows.next()
      def code = SeatLedger.confirmationCode(service, rows.getString(1), rows.getString(2))
      assert !rows.next()
      assert code ==~ /[A-F0-9]{6}-[A-F0-9]{6}/
      code
    }
  }
  def excessCode = { String service, String employee ->
    def code = one("SELECT code FROM excess_returns WHERE target_id = '$service' AND subject_id = '$employee'")
    assert code ==~ /R-[A-F0-9]{12}/
    code
  }
  exec('''
    INSERT INTO grouper.grouper_memberships_lw_v VALUES ('app:license:operators','members','ad','jisoo.han');
    INSERT INTO grouper.grouper_memberships VALUES
      ('f1','1','f'), ('f2','2','f'), ('f4','4','f'), ('f6','6','f'), ('f7','7','f'), ('c1','1','c'), ('v1','1','v');
    INSERT INTO grouper.grouper_aval_asn_mship_v VALUES
      ('f1','app:license:seatType','View',NULL), ('f1','app:license:monthlyLimitCents',NULL,0),
      ('f2','app:license:seatType','Dev',NULL), ('f2','app:license:monthlyLimitCents',NULL,1000),
      ('f4','app:license:seatType','Full',NULL),
      ('f6','app:license:seatType','Collab',NULL), ('f6','app:license:monthlyLimitCents',NULL,500),
      ('f7','app:license:seatType','Full',NULL), ('f7','app:license:seatType','Full',NULL),
      ('f7','app:license:monthlyLimitCents',NULL,1),
      ('c1','app:license:seatType','Enterprise',NULL), ('c1','app:license:monthlyLimitCents',NULL,6000),
      ('v1','app:license:seatType','Host',NULL), ('v1','app:license:monthlyLimitCents',NULL,2000);
    INSERT INTO observed_seats VALUES
      ('figma','f','ad','2','Collab',1000,true), ('figma','f','ad','3','Full',1000,true),
      ('figma','f','ad','4','Dev',500,true), ('figma','f','ad','5','Full',100,false),
      ('figma','f','ad','6','Collab',500,true);
  ''')
  try {
    new SeatLedger(source('svc_grouper', 'GROUPER_DATABASE_PASSWORD')).publish('figma')
    assert false : 'The Grouper connection published a ledger plan'
  } catch (IllegalStateException failure) {
    assert failure.cause instanceof SQLException && failure.cause.getSQLState() == '42501' : failure
  }
  assert one('SELECT count(*) FROM change_plan') == 0

  def first = ledger.previewManual('figma', 'bob', null, null, null, null)
  assert one("SELECT string_agg(subject_id || action, ',' ORDER BY subject_id) FROM worklist WHERE plan_id = $first") ==
    '1ADD,2UPDATE,3REMOVE,4REVIEW,5REVIEW,7REVIEW'
  def batch = ledger.publish('figma')
  assert one("""SELECT count(*) FROM worklist x JOIN worklist y USING (ticket)
                WHERE x.plan_id = $first AND y.plan_id = $batch""") == 6
  denied('not awaiting approval') { ledger.approveManual('figma', first, 'bob') }
  denied('Not a license operator') { ledger.approveManual('figma', batch, 'alice') }
  denied('unapproved') { ledger.applyManual('figma', batch) }
  denied('unapproved') { ledger.applyBudget('figma', batch, '{"1":"ADD"}') }
  denied('not awaiting approval') { ledger.approveAndApply('figma', batch, '0' * 64, 'bob') }

  // Switching a service to automatic fulfillment cannot convert an existing manual plan.
  def figmaMode = { String mode ->
    exec("""UPDATE grouper.grouper_config
            SET config_value_clob = jsonb_set(config_value_clob::jsonb, '{products,0,fulfillment}', '"$mode"')::text
            WHERE config_key = 'portal.syscall.catalog'""")
  }
  figmaMode('groupBudget')
  assert one("SELECT group_id FROM budget_targets WHERE target_id = 'figma'") == 'f'
  assert one("SELECT max_cents FROM seat_options WHERE target_id = 'figma' AND seat = 'View'") == 2147483647
  assert one("SELECT count(*) FROM budget_input WHERE plan_id = $batch") == 0
  denied('not a manual seat target') { ledger.previewManual('figma', 'bob', null, null, null, null) }
  denied('not awaiting approval') { ledger.approveManual('figma', batch, 'bob') }
  denied('unapproved') { ledger.applyBudget('figma', batch, '{"1":"ADD"}') }
  figmaMode('manual')

  // If application fails, approval must roll back with it.
  def digest = one("SELECT digest FROM change_plan WHERE id = $batch")
  exec("UPDATE grouper.grouper_groups SET enabled = 'F' WHERE id = 'f'")
  denied('Incomplete') { ledger.approveAndApply('figma', batch, digest, 'bob') }
  assert one("SELECT approved_by IS NULL FROM change_plan WHERE id = $batch")
  exec("UPDATE grouper.grouper_groups SET enabled = 'T' WHERE id = 'f'")

  // Two operators confirm the same preview. Only one can write the three changes.
  def approvals = race('not awaiting approval') { actor -> ledger.approveAndApply('figma', batch, digest, actor) }
  assert approvals == [-1, 3]
  assert ledger.applyManual('figma', batch) == 0
  assert one("SELECT count(*) FROM worklist WHERE plan_id = $batch AND status = 'VERIFIED' AND attempts = 1") == 3
  assert one("SELECT count(*) FROM observed_seats WHERE subject_id IN ('4','5')") == 2
  assert one("SELECT cents FROM observed_seats WHERE subject_id = '1'") == 0
  batch = ledger.publish('figma')
  assert one("SELECT count(*) FROM worklist WHERE plan_id = $batch AND action <> 'REVIEW'") == 0

  // One login, two independent budgets. Plan, service, subject and action must all match.
  def autoId = ledger.publish('chatgpt')
  def videoId = ledger.publish('video')
  assert one("""SELECT group_id = 'c' AND subject_id = '1' AND seat = 'Enterprise' AND cents = '6000'
                FROM budget_input WHERE plan_id = $autoId""")
  assert one("""SELECT group_id = 'v' AND subject_id = '1' AND seat = 'Host' AND cents = '2000'
                FROM budget_input WHERE plan_id = $videoId""")
  denied('not awaiting approval') { ledger.approveManual('figma', autoId, 'bob') }
  denied('unapproved') { ledger.applyBudget('video', autoId, '{"1":"ADD"}') }
  denied('unapproved') { ledger.applyBudget('chatgpt', videoId, '{"1":"ADD"}') }
  assert ledger.applyBudget('chatgpt', autoId, '{"2":"ADD"}') == 0
  assert ledger.applyBudget('chatgpt', autoId, '{"1":"REMOVE"}') == 0
  assert ledger.applyBudget('chatgpt', autoId, '{"1":"ADD"}') == 1
  assert one("SELECT count(*) FROM budget_seats WHERE group_id = 'v'") == 0
  assert ledger.applyBudget('video', videoId, '{"1":"ADD"}') == 1
  assert one("SELECT seat = 'Host' AND cents = '2000' FROM budget_seats WHERE group_id = 'v' AND subject_id = '1'")
  assert one("SELECT seat = 'Enterprise' AND cents = '6000' FROM budget_seats WHERE group_id = 'c' AND subject_id = '1'")
  exec("UPDATE observed_seats SET cents = 5000 WHERE target_id = 'chatgpt'")
  autoId = ledger.publish('chatgpt')
  assert one("SELECT action FROM worklist WHERE plan_id = $autoId") == 'UPDATE'
  assert ledger.applyBudget('chatgpt', autoId, '{"1":"UPDATE"}') == 1
  assert one("SELECT cents FROM observed_seats WHERE target_id = 'chatgpt'") == 6000

  // A withdrawn grant and a changed budget are stale. An external removal is already done.
  exec('''
    INSERT INTO grouper.grouper_memberships VALUES ('f8','8','f');
    INSERT INTO grouper.grouper_aval_asn_mship_v VALUES
      ('f8','app:license:seatType','Full',NULL), ('f8','app:license:monthlyLimitCents',NULL,500);
    INSERT INTO observed_seats VALUES ('figma','f','ad','9','Full',200,true);
    UPDATE observed_seats SET cents = 600 WHERE subject_id = '2';
  ''')
  batch = approved()
  denied('unapproved') { ledger.applyBudget('figma', batch, '{"8":"ADD"}') }
  exec('''
    DELETE FROM grouper.grouper_memberships WHERE id = 'f8';
    UPDATE observed_seats SET cents = 700 WHERE subject_id = '2';
    DELETE FROM observed_seats WHERE subject_id = '9';
  ''')
  assert ledger.applyManual('figma', batch) == 1
  assert one("SELECT count(*) FROM worklist WHERE plan_id = $batch AND status = 'STALE'") == 2
  assert one("SELECT count(*) FROM observed_seats WHERE subject_id = '8'") == 0
  assert one("SELECT cents FROM observed_seats WHERE subject_id = '2'") == 700

  // Fail one update. Retrying the plan must leave the successful row alone.
  exec("UPDATE observed_seats SET cents = 600 WHERE subject_id = '6'")
  batch = approved()
  exec("ALTER TABLE observed_seats ADD CONSTRAINT unavailable CHECK (subject_id <> '6') NOT VALID")
  assert ledger.applyManual('figma', batch) == 1
  assert one("SELECT status = 'FAILED' AND error = '23514' FROM worklist WHERE plan_id = $batch AND subject_id = '6'")
  exec('ALTER TABLE observed_seats DROP CONSTRAINT unavailable')
  assert ledger.applyManual('figma', batch) == 1
  assert one("SELECT attempts FROM worklist WHERE plan_id = $batch AND subject_id = '2'") == 1
  assert one("SELECT attempts FROM worklist WHERE plan_id = $batch AND subject_id = '6'") == 2
  exec("UPDATE observed_seats SET cents = 400 WHERE subject_id = '6'")
  batch = approved()
  exec("UPDATE change_plan_item SET snapshot.new_cents = 900 WHERE plan_id = $batch AND subject_id = '6'")
  denied('changed') { ledger.applyManual('figma', batch) }
  batch = approved()
  exec("UPDATE change_plan SET expires_at = clock_timestamp() WHERE id = $batch")
  denied('expired') { ledger.applyManual('figma', batch) }
  assert one("SELECT cents FROM observed_seats WHERE subject_id = '6'") == 400

  // Four managed seats permit two returns, without consuming another service's allowance.
  exec("DELETE FROM grouper.grouper_memberships WHERE id = 'f1'")
  assert !one("SELECT rc.full FROM return_capacity rc WHERE target_id = 'figma'")
  exec("DELETE FROM grouper.grouper_memberships WHERE id = 'f2'")
  assert one("SELECT rc.full FROM return_capacity rc WHERE target_id = 'figma'")
  assert !one("SELECT rc.full FROM return_capacity rc WHERE target_id = 'chatgpt'")
  assert one("SELECT managed IS NOT TRUE FROM comparison WHERE target_id = 'figma' AND subject_id = '7'")
  exec("DELETE FROM grouper.grouper_memberships WHERE id = 'f6'")
  denied('Excessive license removals') { ledger.publish('figma') }
  // An operator can clear a known departure without recreating the employee's membership.
  assert one("SELECT string_agg(subject_id, ',' ORDER BY subject_id) FROM excess_returns") == '1,2,6'
  def code = excessCode('figma', '6')
  denied('Not a license operator') { ledger.recoverReturn('figma', 'alice', code, false) }
  denied('Missing return code') { ledger.recoverReturn('figma', 'bob', null, false) }
  denied('Excess return changed') { ledger.recoverReturn('video', 'bob', code, true) }
  figmaMode('groupBudget')
  denied('Excess return changed') { ledger.recoverReturn('figma', 'bob', code, true) }
  figmaMode('manual')
  exec("INSERT INTO grouper.grouper_memberships VALUES ('f6','6','f')")
  assert one('SELECT count(*) FROM excess_returns') == 0
  denied('Excess return changed') { ledger.recoverReturn('figma', 'bob', code, false) }
  exec("DELETE FROM grouper.grouper_memberships WHERE id = 'f6'")
  exec("UPDATE observed_seats SET cents = cents WHERE subject_id = '6'")
  denied('Excess return changed') { ledger.recoverReturn('figma', 'bob', code, false) }
  code = excessCode('figma', '6')
  assert one('SELECT max(id) FROM change_plan') == batch
  batch = ledger.recoverReturn('figma', 'bob', code.toLowerCase(), false)
  assert one("""SELECT recovery AND subject_id = '6' AND action = 'REMOVE' AND status = 'VERIFIED'
                AND approved_by = 'bob' AND attempts = 1 FROM worklist WHERE plan_id = $batch""")
  assert one("SELECT count(*) FROM change_plan_item WHERE plan_id = $batch") == 1
  assert one("SELECT digest = (SELECT digest FROM plan_integrity WHERE id = $batch) FROM change_plan WHERE id = $batch")
  denied('Excess return changed') { ledger.recoverReturn('figma', 'bob', code, false) }
  denied('unapproved') { ledger.applyManual('figma', batch) }
  assert one("SELECT count(*) FROM observed_seats WHERE target_id = 'figma' AND managed") == 3
  def code1 = excessCode('figma', '1')
  batch = ledger.recoverReturn('figma', 'jisoo.han', excessCode('figma', '2'), false)
  // There is still a removal, but it now fits in a normal approved plan.
  assert one('SELECT count(*) FROM excess_returns') == 0
  denied('Excess return changed') { ledger.recoverReturn('figma', 'bob', code1, false) }
  exec("UPDATE grouper.grouper_groups SET name = 'renamed' WHERE id = 'f'")
  denied('Incomplete') { ledger.publish('figma') }
  exec("UPDATE grouper.grouper_members SET subject_source = 'g:gsa' WHERE id = '1'")
  denied('Incomplete') { ledger.publish('chatgpt') }
  exec("UPDATE grouper.grouper_members SET subject_source = 'ad' WHERE id = '1'")

  // Both the last seat's identity and its ten-minute confirmation must be current.
  denied('Expected a final') { ledger.confirmEmpty('chatgpt', 'bob', returnCode('chatgpt')) }
  exec("DELETE FROM grouper.grouper_memberships WHERE id = 'c1'")
  denied('Confirm empty') { ledger.publish('chatgpt') }
  assert one('SELECT max(id) FROM change_plan') == batch
  def budgetCode = returnCode('chatgpt')
  denied('Not a license operator') { ledger.confirmEmpty('chatgpt', 'alice', budgetCode) }
  denied('Final seat changed') { ledger.confirmEmpty('chatgpt', 'bob', null) }
  denied('Final seat changed') { ledger.confirmEmpty('chatgpt', 'bob', 'chatgpt') }
  assert one('SELECT count(*) FROM target WHERE allow_empty_until IS NOT NULL') == 0
  exec("UPDATE target SET allow_empty_until = clock_timestamp() + interval '10 minutes' WHERE target_id = 'chatgpt'")
  denied('Confirm empty') { ledger.publish('chatgpt') }
  def deadline = ledger.confirmEmpty('chatgpt', 'bob', budgetCode)
  assert one("""SELECT allow_empty_until BETWEEN clock_timestamp() + interval '9 minutes'
                AND clock_timestamp() + interval '10 minutes' FROM target WHERE target_id = 'chatgpt'""")
  assert one("SELECT allow_empty_until::text FROM target WHERE target_id = 'chatgpt'") == deadline
  assert one("SELECT allow_empty_until FROM target WHERE target_id = 'figma'") == null
  autoId = ledger.publish('chatgpt')
  exec("UPDATE target SET allow_empty_until = clock_timestamp() WHERE target_id = 'chatgpt'")
  denied('Confirm empty') { ledger.applyBudget('chatgpt', autoId, '{"1":"REMOVE"}') }
  ledger.confirmEmpty('chatgpt', 'bob', budgetCode)
  assert ledger.applyBudget('chatgpt', autoId, '{"1":"REMOVE"}') == 1
  assert one("SELECT count(*) FROM observed_seats WHERE target_id = 'chatgpt'") == 0
  assert one("SELECT seat = 'Host' AND cents = '2000' FROM budget_seats WHERE group_id = 'v' AND subject_id = '1'")
  assert one("SELECT allow_empty_until FROM target WHERE target_id = 'chatgpt'") == null

  // A preview confirms only the employee, seat and amount shown. Approval is still separate.
  exec("UPDATE grouper.grouper_groups SET name = 'app:figma:users' WHERE id = 'f'")
  exec("DELETE FROM grouper.grouper_memberships WHERE owner_group_id = 'f'")
  denied('Expected a final') { ledger.confirmEmpty('figma', 'bob', budgetCode) }
  exec("DELETE FROM observed_seats WHERE target_id = 'figma' AND managed AND subject_id <> '1'")
  def firstCode = returnCode('figma')
  denied('Final seat changed for figma') { ledger.previewManual('figma', 'bob', '2', 'View', 0, firstCode) }
  denied('Final seat changed for figma') { ledger.previewManual('figma', 'bob', '1', 'Dev', 0, firstCode) }
  denied('Final seat changed for figma') { ledger.previewManual('figma', 'bob', '1', 'View', 1, firstCode) }
  denied('Final seat changed for figma') { ledger.previewManual('figma', 'bob', '1', 'View', 0, null) }
  assert one("SELECT allow_empty_until FROM target WHERE target_id = 'figma'") == null
  batch = ledger.previewManual('figma', 'bob', '1', 'View', 0, firstCode)
  denied('Confirm the final seat for figma') { ledger.previewManual('figma', 'bob', null, null, null, null) }
  assert one("SELECT max(id) FROM change_plan WHERE target_id = 'figma'") == batch
  denied('unapproved') { ledger.applyManual('figma', batch) }

  // Employee 1 must keep their seat until the replacement is actually assigned.
  exec("INSERT INTO grouper.grouper_memberships VALUES ('f2','2','f')")
  def budget = { Integer cents ->
    exec("""UPDATE grouper.grouper_aval_asn_mship_v SET value_integer = $cents
            WHERE membership_id = 'f2' AND attribute_def_name_name = 'app:license:monthlyLimitCents'""")
  }
  budget(null)
  batch = approved()
  assert ledger.applyManual('figma', batch) == 0
  assert one("SELECT status FROM worklist WHERE plan_id = $batch AND subject_id = '2'") == 'REVIEW'
  budget(1000)
  batch = approved()
  budget(1200)
  assert ledger.applyManual('figma', batch) == 0
  assert one("SELECT status FROM worklist WHERE plan_id = $batch AND subject_id = '2'") == 'STALE'
  assert one("SELECT status FROM worklist WHERE plan_id = $batch AND subject_id = '1'") == 'FAILED'
  assert one("SELECT final_seat->>'subject_id' FROM ledger_state WHERE target_id = 'figma'") == '1'
  batch = approved()
  assert ledger.applyManual('figma', batch) == 2
  exec("DELETE FROM grouper.grouper_memberships WHERE id = 'f2'")
  denied('Confirm empty') { ledger.publish('figma') }
  // The desk still shows employee 1. Employee 2 is now the last person instead.
  denied('Final seat changed') { ledger.confirmEmpty('figma', 'bob', firstCode) }
  def secondCode = returnCode('figma')
  // Even an identical amount and seat for employee 2 need a fresh reference after a rewrite.
  exec("UPDATE observed_seats SET cents = cents WHERE target_id = 'figma' AND subject_id = '2'")
  denied('Final seat changed') { ledger.confirmEmpty('figma', 'bob', secondCode) }
  assert one("SELECT allow_empty_until FROM target WHERE target_id = 'figma'") == null

  // A budget correction invalidates the approval even for the same employee.
  ledger.confirmEmpty('figma', 'bob', returnCode('figma'))
  batch = approved()
  exec("UPDATE observed_seats SET cents = cents + 1 WHERE target_id = 'figma' AND subject_id = '2'")
  denied('Confirm empty') { ledger.applyManual('figma', batch) }
  denied('Confirm empty') { ledger.publish('figma') }

  // Block the last deletion once. An unchanged row can reuse the same confirmation.
  deadline = ledger.confirmEmpty('figma', 'bob', returnCode('figma'))
  batch = approved()
  exec('''
    CREATE TABLE held_seat (target_id varchar(126), group_id varchar(126), source_id varchar(126), subject_id varchar(126),
      FOREIGN KEY (target_id, group_id, source_id, subject_id) REFERENCES observed_seats);
    INSERT INTO held_seat VALUES ('figma','f','ad','2');
  ''')
  assert ledger.applyManual('figma', batch) == 0
  assert one("SELECT status = 'FAILED' AND error = '23503' FROM worklist WHERE plan_id = $batch AND subject_id = '2'")
  assert one("SELECT allow_empty_until::text FROM target WHERE target_id = 'figma'") == deadline
  exec('DROP TABLE held_seat')
  assert ledger.applyManual('figma', batch) == 1
  assert one("SELECT status = 'VERIFIED' AND attempts = 2 FROM worklist WHERE plan_id = $batch AND subject_id = '2'")
  assert one("SELECT count(*) FROM observed_seats WHERE target_id = 'figma' AND NOT managed") == 1
  assert !one("SELECT rc.full FROM return_capacity rc WHERE target_id = 'figma'")
  // Both employees left before the next group-budget sync. An incomplete recovery
  // rolls back and must never grant permission to automatically remove the final seat.
  exec('''
    DELETE FROM grouper.grouper_memberships WHERE id = 'v1';
    INSERT INTO observed_seats VALUES ('video','v','ad','2','Host',2000,true);
    CREATE TABLE held_budget (target_id varchar(126), group_id varchar(126), source_id varchar(126), subject_id varchar(126),
      FOREIGN KEY (target_id, group_id, source_id, subject_id) REFERENCES observed_seats);
    INSERT INTO held_budget VALUES ('video','v','ad','2');
  ''')
  denied('Confirm empty') { ledger.publish('video') }
  code = excessCode('video', '2')
  code1 = excessCode('video', '1')
  denied('could not be verified') { ledger.recoverReturn('video', 'bob', code, true) }
  exec('DROP TABLE held_budget')
  denied('could not be verified') { ledger.recoverReturn('video', 'bob', code, false) }
  exec("UPDATE grouper.grouper_groups SET enabled = 'F' WHERE id = 'v'")
  denied('Incomplete') { ledger.recoverReturn('video', 'bob', code, true) }
  exec("UPDATE grouper.grouper_groups SET enabled = 'T' WHERE id = 'v'")
  assert one("SELECT max(id) FROM change_plan WHERE target_id = 'video'") == videoId
  // Different operators and distinct valid codes must still preserve the final seat.
  def recoveries = race('Excess return changed') { actor ->
    ledger.recoverReturn('video', actor, actor == 'bob' ? code : code1, true)
  }
  assert recoveries[0] == -1 && recoveries[1] > 0
  batch = recoveries[1]
  def remaining = one("SELECT subject_id FROM observed_seats WHERE target_id = 'video'")
  assert remaining in ['1','2']
  def winner = remaining == '1' ? 'bob' : 'jisoo.han'
  assert one("SELECT status = 'VERIFIED' AND recovery AND approved_by = '$winner' FROM worklist WHERE plan_id = $batch")
  assert one("SELECT count(*) FROM budget_input WHERE plan_id = $batch") == 0
  denied('Excess return changed') { ledger.recoverReturn('video', 'bob', remaining == '1' ? code1 : code, true) }
  denied('Confirm empty') { ledger.publish('video') }
  ledger.confirmEmpty('video', 'bob', returnCode('video'))
  def removal = '{"' + remaining + '":"REMOVE"}'
  denied('unapproved') { ledger.applyBudget('video', batch, removal) }
  assert ledger.applyBudget('video', ledger.publish('video'), removal) == 1

  // Neither a renamed employee nor a replacement using the old login changes seat ownership.
  def employeeId = '7ddaaf58-ec0c-4cce-9551-afafb4c401c0'
  def replacementId = '6100f95b-1cd3-44e0-983f-a148cbb9d419'
  def operatorId = '97323661-f34b-41d6-9d9c-e393320a88f3'
  exec("""
    INSERT INTO grouper.grouper_members (id, subject_id, subject_identifier2) VALUES
      ('original', '$employeeId', 'hana.kim'), ('operator', '$operatorId', 'seat.operator');
    INSERT INTO grouper.grouper_memberships_lw_v VALUES ('app:license:operators','members','ad','$operatorId');
    INSERT INTO observed_seats VALUES ('figma','f','ad','$employeeId','Dev',1500,true);
  """)
  def priorCode = returnCode('figma')
  exec("""
    UPDATE grouper.grouper_members SET subject_identifier2 = 'hana.park' WHERE id = 'original';
    INSERT INTO grouper.grouper_members (id, subject_id, subject_identifier2) VALUES ('new', '$replacementId', 'hana.kim');
  """)
  assert returnCode('figma') == priorCode
  denied('Not a license operator') { ledger.previewManual('figma', 'seat.operator', employeeId, 'Dev', 1500, priorCode) }
  denied('Final seat changed for figma') { ledger.previewManual('figma', operatorId, 'hana.kim', 'Dev', 1500, priorCode) }
  denied('Final seat changed for figma') { ledger.previewManual('figma', operatorId, replacementId, 'Dev', 1500, priorCode) }
  batch = ledger.previewManual('figma', operatorId, employeeId, 'Dev', 1500, priorCode)
  assert ledger.approveManual('figma', batch, operatorId) == batch
  assert ledger.applyManual('figma', batch) == 1
  assert one("""SELECT subject_id = '$employeeId' AND approved_by = '$operatorId' FROM worklist
                WHERE plan_id = $batch AND status = 'VERIFIED'""")
  // The same employee received an identical seat after the operator checked the old one.
  exec("INSERT INTO observed_seats VALUES ('figma','f','ad','$employeeId','Dev',1500,true)")
  denied('Final seat changed for figma') { ledger.previewManual('figma', operatorId, employeeId, 'Dev', 1500, priorCode) }
  assert one("SELECT max(id) FROM change_plan WHERE target_id = 'figma'") == batch
  assert one("SELECT allow_empty_until FROM target WHERE target_id = 'figma'") == null
  batch = ledger.previewManual('figma', operatorId, employeeId, 'Dev', 1500, returnCode('figma'))
  assert ledger.applyManual('figma', ledger.approveManual('figma', batch, operatorId)) == 1
  assert one('SELECT count(*) FROM target WHERE allow_empty_until IS NOT NULL OR allow_empty_seat IS NOT NULL') == 0

  // A second manual service has its own plan and ledger rows.
  exec('''
    UPDATE grouper.grouper_config SET config_value_clob =
      (config_value_clob::jsonb || jsonb_build_object('products', config_value_clob::jsonb->'products' ||
        '[{"id":"studio","group":"app:studio:users","name":"Studio","fulfillment":"manual","seats":{"Editor":{}}}]'::jsonb))::text
      WHERE config_key = 'portal.syscall.catalog';
    INSERT INTO grouper.grouper_groups VALUES ('studio-group','app:studio:users');
    INSERT INTO target (target_id, group_id) VALUES ('studio','studio-group');
    INSERT INTO grouper.grouper_memberships VALUES ('studio-seat','2','studio-group');
    INSERT INTO grouper.grouper_aval_asn_mship_v VALUES
      ('studio-seat','app:license:seatType','Editor',NULL), ('studio-seat','app:license:monthlyLimitCents',NULL,1200);
  ''')
  batch = ledger.previewManual('studio', 'bob', null, null, null, null)
  digest = one("SELECT digest FROM change_plan WHERE id = $batch")
  denied('not awaiting approval') { ledger.approveAndApply('figma', batch, digest, 'bob') }
  denied('not awaiting approval') { ledger.approveManual('figma', batch, 'bob') }
  denied('unapproved') { ledger.applyManual('studio', batch) }
  assert ledger.approveAndApply('studio', batch, digest, 'bob') == 1
  assert one("SELECT seat FROM observed_seats WHERE target_id = 'studio' AND subject_id = '2'") == 'Editor'
}
println 'Verified budget and seat changes, concurrency, drift, retries, excess and final returns, and renamed accounts'
