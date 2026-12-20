import assert from 'node:assert/strict';
import test from 'node:test';
import { employeeProfile } from '../backstage/image/src/plugins/grouper-backend/src/profile.ts';

const login = 'minji.kim';
const profile = {
  displayName: '김민지', mail: 'minji.kim@example.org', title: 'Analytics Engineer', department: 'Data',
  businessCategory: '데이터 분석', objectSid: 'S-1-5-21-123-456-789-1001',
  objectGUID: '26184571-ac50-4989-9649-cc306230b81c', 'mS-DS-ConsistencyGuid': 'dd646eeb-6bc3-4712-8acf-c17dfcafca52',
};
const directory = { division: ['Technology'], department: ['Data'], team: ['Analytics'] };
const account = { service: 'slack', name: 'Slack', directory: 'Slack', id: 'U00123' };
const employee = profile.displayName;
const result = { status: 200, login, employee, profile, directory, accounts: [account] };

test('one employee lookup returns only the directory fields and service IDs', async () => {
  let calls = 0;
  const response = await employeeProfile(login, async input => {
    calls++;
    assert.deepEqual(input, { action: 'profile', login });
    return {
      ...result,
      history: [{ reason: 'personal' }], approvals: [{}], licenses: {}, memberships: ['access:VPN'],
      profile: { ...profile, employeeID: '123', givenName: '민지', sn: '김', distinguishedName: 'CN=person' },
      directory: { ...directory, groups: ['access:VPN'] },
      accounts: [{ ...account, active: true, userName: login, externalId: 'member', attributes: [] }],
    };
  });
  assert.equal(calls, 1);
  assert.deepEqual(response, { status: 200, body: { login, employee, profile, directory, accounts: [account] } });
});

test('profile lookup accepts only one catalog login', async () => {
  for (const value of [undefined, null, 'a', 'alice@domain', 'CN=alice', '*', 'a..b', 'foo.', ' employee',
    'a'.repeat(21), ['alice', 'bob'], { login: 'alice' }]) {
    const response = await employeeProfile(value, async () => assert.fail('Invalid login reached Grouper'));
    assert.equal(response.status, 400);
  }
});

test('profile lookup distinguishes no accounts from a SCIM outage', async () => {
  for (const accounts of [[], null]) {
    const response = await employeeProfile(login, async () => ({ ...result, accounts }));
    assert.deepEqual(response, { status: 200, body: { login, employee, profile, directory, accounts } });
  }
});

test('profile errors never expose another employee or the upstream response', async () => {
  for (const status of [400, 403, 404]) {
    const response = await employeeProfile(login, async () => ({ ...result, status }));
    assert.equal(response.status, status);
    assert.deepEqual(Object.keys(response.body), ['error']);
  }
  await assert.rejects(employeeProfile(login, async () => ({ ...result, login: 'alice' })));
  await assert.rejects(employeeProfile(login, async () => ({ ...result, status: 500 })));
});
