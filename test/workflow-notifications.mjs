import assert from 'node:assert/strict';
import test from 'node:test';
import { scheduleNotifications } from '../backstage/src/plugins/grouper-backend/src/notifications.ts';

function eventKey({ id, action, recipient }) {
  return [id, action, recipient].join(' ');
}

function requestFor(recipient) {
  return { id: 'approval-1', action: 'request', recipient, group_name: 'access:VPN' };
}

async function fixture(events) {
  const receipts = new Set();
  const attempts = [];
  const warnings = [];
  const failures = { send: new Set(), receipt: new Set() };
  let run;
  const db = table => {
    assert.equal(table, 'groups.notification_receipts');
    return {
      insert: event => ({
        onConflict: () => ({
          async ignore() {
            if (failures.receipt.has(event.recipient)) throw new Error('could not save receipt');
            receipts.add(eventKey(event));
          },
        }),
      }),
    };
  };
  db.raw = async (sql, bindings = []) => {
    if (sql.startsWith('CREATE TABLE')) return;
    if (sql.includes('to_regclass')) return { rows: [{ view: 'portal_workflow_notifications' }] };
    assert.match(sql, /ORDER BY e\.id, e\.action, e\.recipient LIMIT \?/);
    const cursor = bindings.slice(0, -1);
    if (cursor.length) assert.match(sql, /\(e\.id, e\.action, e\.recipient\) > \(\?, \?, \?\)/);
    const rows = events.filter(event => {
      const key = eventKey(event);
      return !receipts.has(key) && key > cursor.join(' ');
    }).slice(0, bindings.at(-1));
    return { rows };
  };
  await scheduleNotifications(
    { getClient: async () => db },
    { scheduleTask: async ({ fn }) => { run = () => fn(new AbortController().signal); } },
    { send: async ({ recipients }) => {
      const recipient = recipients.entityRef.replace('user:default/', '');
      attempts.push(recipient);
      if (failures.send.has(recipient)) throw new Error('could not send');
    } },
    { warn: (message, details) => warnings.push(details) },
  );
  return { run, attempts, receipts, warnings, failures };
}

test('send and receipt failures let other notifications through and retry on the next pass', async () => {
  const events = ['alice', 'bob', 'carol'].map(requestFor);
  const { run, attempts, receipts, warnings, failures } = await fixture(events);
  failures.send.add('alice');
  failures.receipt.add('bob');

  await run();
  assert.deepEqual(attempts, ['alice', 'bob', 'carol']);
  assert.deepEqual([...receipts], [eventKey(events[2])]);
  assert.deepEqual(warnings.map(warning => warning.recipient), ['alice', 'bob']);

  failures.send.clear();
  failures.receipt.clear();
  await run();
  assert.deepEqual(attempts.slice(3), ['alice', 'bob']);
  assert.equal(receipts.size, 3);
});

test('a full batch of failures cannot block the next recipient of the same request', async () => {
  const recipients = Array.from({ length: 51 }, (_, index) => 'user-' + String(index).padStart(2, '0'));
  const events = recipients.map(requestFor);
  const { run, attempts, receipts, failures } = await fixture(events);
  recipients.slice(0, 50).forEach(recipient => failures.send.add(recipient));

  await run();
  assert.deepEqual(attempts, recipients.slice(0, 50));
  assert.equal(receipts.size, 0);

  await run();
  assert.deepEqual(attempts, recipients);
  assert.deepEqual([...receipts], [eventKey(events[50])]);

  failures.send.clear();
  await run();
  assert.deepEqual(attempts.slice(51), recipients.slice(0, 50));
  assert.equal(receipts.size, 51);
});
