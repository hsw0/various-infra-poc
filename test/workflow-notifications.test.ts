import assert from 'node:assert/strict';
import test from 'node:test';
// The Backstage workspace checks the plugin against its own SDK. Load the same TypeScript
// at runtime so these tests can run with only the browser test workspace installed.
const plugin = new URL('../backstage/image/src/plugins/grouper-backend/src/notifications.ts', import.meta.url);
const { scheduleNotifications } = await import(plugin.href);

type Receipt = { id: string; action: 'request' | 'approve' | 'disapprove'; recipient: string };
type Event = Receipt & { recipient_login: string; group_name: string; workflow_name: string | null };
type Payload = { title: string; link: string };
type Notification = { recipients: { entityRef: string }; payload: Payload };
type Task = { fn: (signal: AbortSignal) => Promise<void> };

function eventKey({ id, action, recipient }: Receipt) {
  return [id, action, recipient].join(' ');
}

function requestFor(login: string): Event {
  return { id: 'approval-1', action: 'request', recipient: 'key-' + login, recipient_login: login,
    group_name: 'access:VPN', workflow_name: '출장용 원격 접속' };
}

async function fixture(events: Event[], afterRead?: () => void) {
  const receipts = new Set<string>();
  const attempts: string[] = [];
  const sent: Payload[] = [];
  const warnings: Receipt[] = [];
  const failures = { send: new Set<string>(), receipt: new Set<string>() };
  let task: Task | undefined;
  const db = (table: string) => {
    assert.equal(table, 'groups.notification_receipts');
    return {
      insert: (event: Receipt) => ({
        onConflict: () => ({
          async ignore() {
            if (failures.receipt.has(event.recipient)) throw new Error('could not save receipt');
            receipts.add(eventKey(event));
          },
        }),
      }),
    };
  };
  db.raw = async (sql: string, bindings: (string | number)[] = []) => {
    if (sql.startsWith('CREATE TABLE')) return;
    if (sql.includes('to_regclass')) return { rows: [{ view: 'portal_workflow_notifications' }] };
    if (sql.startsWith('SELECT recipient_login, workflow_name FROM ext.portal_workflow_notifications')) {
      return { rows: events.filter(event => eventKey(event) === bindings.join(' ')) };
    }
    assert.match(sql, /ORDER BY e\.id, e\.action, e\.recipient LIMIT \?/);
    const cursor = bindings.slice(0, -1);
    if (cursor.length) assert.match(sql, /\(e\.id, e\.action, e\.recipient\) > \(\?, \?, \?\)/);
    const limit = bindings.at(-1);
    assert.ok(typeof limit === 'number');
    const rows = events.filter(event => {
      const key = eventKey(event);
      return !receipts.has(key) && key > cursor.join(' ');
    }).slice(0, limit).map(({ id, action, recipient }) => ({ id, action, recipient }));
    afterRead?.();
    return { rows };
  };
  await scheduleNotifications(
    { getClient: async () => db },
    { scheduleTask: async (registered: Task) => { task = registered; } },
    { send: async ({ recipients, payload }: Notification) => {
      const recipient = recipients.entityRef.replace('user:default/', '');
      attempts.push(recipient);
      if (failures.send.has(recipient)) throw new Error('could not send');
      sent.push(payload);
    } },
    { warn: (_message: string, details: Receipt) => warnings.push(details) },
  );
  const run = () => {
    assert.ok(task, 'Expected the notification job to be scheduled');
    return task.fn(new AbortController().signal);
  };
  return { run, attempts, sent, receipts, warnings, failures };
}

test('notification titles follow the form, including new access groups and past requests', async () => {
  const events: Event[] = [
    requestFor('bob'),
    { ...requestFor('minji.kim'), id: 'approval-1b', action: 'approve' },
    { ...requestFor('minji.kim'), id: 'approval-2', action: 'disapprove', workflow_name: '재택근무용 원격 접속' },
    { ...requestFor('jisoo.han'), id: 'approval-3', group_name: 'access:Finance', workflow_name: '월별 비용 보고서' },
    { ...requestFor('bob'), id: 'approval-4', group_name: 'access:Archived', workflow_name: null },
    { ...requestFor('bob'), id: 'seat-1', group_name: 'app:figma:users', workflow_name: '디자인 도구' },
    { ...requestFor('bob'), id: 'seat-2', group_name: 'app:chatgpt:users', workflow_name: '회사 AI 도우미' },
    { ...requestFor('minji.kim'), id: 'seat-3', action: 'approve',
      group_name: 'app:sales-forecast:users', workflow_name: '영업 전망' },
  ];
  const { run, sent, receipts } = await fixture(events);
  await run();
  assert.deepEqual(sent.map(({ title, link }) => [title, link]), [
    ['승인 요청 · 출장용 원격 접속', '/approvals'],
    ['신청 승인 · 출장용 원격 접속', '/my-requests'],
    ['신청 반려 · 재택근무용 원격 접속', '/my-requests'],
    ['승인 요청 · 월별 비용 보고서', '/approvals'],
    ['승인 요청 · 업무 도구', '/approvals'],
    ['승인 요청 · 디자인 도구', '/approvals'],
    ['승인 요청 · 회사 AI 도우미', '/approvals'],
    ['신청 승인 · 영업 전망', '/my-requests'],
  ]);
  assert.equal(receipts.size, events.length);
  events[0].workflow_name = '변경한 신청서 이름';
  await run();
  assert.equal(sent.length, events.length);
});

test('a quick decision and a cancellation suppress queued requests, including the first in the batch', async () => {
  const events = [requestFor('bob'), { ...requestFor('ella.shin'), id: 'seat-1', group_name: 'app:figma:users' }];
  const result: Event = { ...requestFor('minji.kim'), action: 'approve' };
  const { run, attempts, receipts, sent, failures } = await fixture(events, () => {
    events.splice(0, events.length, result);
  });
  await run();
  assert.deepEqual(attempts, []);
  failures.send.add(result.recipient_login);
  await run();
  failures.send.clear();
  await run();
  await run();
  assert.deepEqual(attempts, ['minji.kim', 'minji.kim']);
  assert.deepEqual(sent.map(message => message.title), ['신청 승인 · 출장용 원격 접속']);
  assert.deepEqual([...receipts], [eventKey(result)]);
});

test('a failed request is retried only for the current reviewer', async () => {
  const events = [requestFor('bob')];
  const { run, attempts, receipts, failures } = await fixture(events);
  failures.send.add('bob');
  await run();
  failures.send.clear();
  events[0] = requestFor('maya.patel');
  await run();
  await run();
  assert.deepEqual(attempts, ['bob', 'maya.patel']);
  assert.deepEqual([...receipts], [eventKey(events[0])]);
});

test('send and receipt failures let other notifications through and retry on the next pass', async () => {
  const events = ['alice', 'bob', 'carol'].map(requestFor);
  const { run, attempts, receipts, warnings, failures } = await fixture(events);
  failures.send.add('alice');
  failures.receipt.add(events[1].recipient);

  await run();
  assert.deepEqual(attempts, ['alice', 'bob', 'carol']);
  assert.deepEqual([...receipts], [eventKey(events[2])]);
  assert.deepEqual(warnings.map(warning => warning.recipient), [events[0].recipient, events[1].recipient]);

  failures.send.clear();
  failures.receipt.clear();
  await run();
  assert.deepEqual(attempts.slice(3), ['alice', 'bob']);
  assert.equal(receipts.size, 3);
});

test('a rename changes the delivery address while the receipt follows the subject', async () => {
  const recipient = '75ab2ddf-f293-499c-bdba-876f70538ed5';
  const events: Event[] = [{ ...requestFor('former.login'), recipient, action: 'approve' }];
  const { run, attempts, receipts } = await fixture(events, () => {
    events[0].recipient_login = 'current.login';
  });
  await run();
  assert.deepEqual(attempts, ['current.login']);
  assert.deepEqual([...receipts], ['approval-1 approve ' + recipient]);
  events[0].recipient_login = 'another.login';
  await run();
  assert.deepEqual(attempts, ['current.login']);
});

test('a changed subject, missing login or ambiguous lookup cannot receive a queued decision', async () => {
  for (const change of ['reused', 'missing', 'duplicate']) {
    const events: Event[] = [{ ...requestFor('former.login'), action: 'disapprove' }];
    const { run, attempts, receipts } = await fixture(events, () => {
      if (change === 'reused') events[0].recipient = 'new-subject';
      if (change === 'missing') events[0].recipient_login = '';
      if (change === 'duplicate') events.push({ ...events[0], recipient_login: 'another.login' });
    });
    await run();
    assert.deepEqual(attempts, [], change);
    assert.equal(receipts.size, 0, change);
  }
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
