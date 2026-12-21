// Invoked by ad-profile-ws.ts inside Backstage. Never log token responses or subject attributes.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const endpoint = 'https://sso.poc.localhost:8443/realms/world/protocol/openid-connect/token';
const services = 'http://grouper-web.grouper.svc.cluster.local:8080/grouper/servicesRest/v7_10_001/';
let step = 'authorization code redemption';

async function token(fields: Record<string, string>) {
  const secret = readFileSync('/run/secrets/backstage-oidc', 'utf8').trim();
  const response = await fetch(endpoint, {
    method: 'POST', redirect: 'error', signal: AbortSignal.timeout(10000),
    headers: { authorization: 'Basic ' + Buffer.from('backstage:' + secret).toString('base64') },
    body: new URLSearchParams(fields),
  });
  assert(response.ok);
  const { access_token } = await response.json() as { access_token: string };
  assert(typeof access_token === 'string' && access_token);
  return access_token;
}

async function check() {
  const { code, verifier, callback, user, people } = JSON.parse(readFileSync(0, 'utf8')) as {
    code: string; verifier: string; callback: string; user: string;
    people: {
      login: string; mail: string; sid: string; guid: string; consistencyGuid: string;
      accounts: { service: string; id: string; label: string }[];
    }[];
  };
  const signedIn = await token({
    grant_type: 'authorization_code', code, code_verifier: verifier, redirect_uri: callback,
  });
  step = 'Grouper token exchange';
  const bearer = await token({
    grant_type: 'urn:ietf:params:oauth:grant-type:token-exchange',
    subject_token_type: 'urn:ietf:params:oauth:token-type:access_token',
    subject_token: signedIn, audience: 'grouper', scope: 'openid email grouper-ws',
  });
  async function ws<T>(path: string, payload: object): Promise<T> {
    const response = await fetch(services + path + '?grouperOidcConfigId=world', {
      method: 'POST', redirect: 'error', signal: AbortSignal.timeout(30000),
      headers: { authorization: 'Bearer ' + bearer, 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    });
    assert(response.ok && response.headers.get('X-Grouper-success') === 'T');
    return await response.json() as T;
  }

  step = 'Backstage and Grouper token subjects';
  const self = people.find(person => person.login === user);
  assert(self?.consistencyGuid);
  for (const jwt of [signedIn, bearer]) {
    const claims = JSON.parse(Buffer.from(jwt.split('.')[1], 'base64url').toString('utf8'));
    assert(claims.sub === self.consistencyGuid);
  }

  // Match the first portal request after a restart, before any other WS call
  // can initialize Grouper's wheel membership cache.
  step = 'parallel permission and seat reads';
  async function list<T>(configId: string) {
    const response = await ws<{ WsGshTemplateExecResult: { wsOutput: T } }>(
      'gshTemplateExec', { WsRestGshTemplateExecRequest: {
        configId, inputs: [{ name: 'gsh_input_request', value: JSON.stringify({ action: 'list', historyLimit: 20 }) }],
      } });
    return response.WsGshTemplateExecResult.wsOutput;
  }
  const [output, licenses] = await Promise.all([
    list<{
      status: number; subjectId: string; login: string; profile: Record<string, string>;
      accounts: { service: string; id: string }[] | null;
    }>('portalWorkflow'),
    list<{ status: number; seats: unknown[] }>('portalLicenses'),
  ]);
  assert(licenses.status === 200 && Array.isArray(licenses.seats));
  assert(output.status === 200 && output.subjectId === self.consistencyGuid && output.login === user);
  assert(!('employeeID' in output.profile));
  assert(output.profile.objectSid === self.sid && output.profile.objectGUID === self.guid);
  assert(output.profile['mS-DS-ConsistencyGuid'] === self.consistencyGuid);

  for (const key of ['subjectIdentifier', 'subjectId']) {
    step = 'GetSubjects by ' + key;
    const subjects = await ws<{ WsGetSubjectsResults: {
      resultMetadata: { success: string }; subjectAttributeNames: string[];
      wsSubjects: { sourceId: string; id: string; attributeValues: string[] }[];
    } }>('subjects', { WsRestGetSubjectsRequest: {
      wsSubjectLookups: people.map(person => ({
        subjectSourceId: 'ad', [key]: key === 'subjectId' ? person.consistencyGuid : person.login,
      })),
      subjectAttributeNames: ['sAMAccountName', 'mail', 'objectSid', 'objectGUID', 'mS-DS-ConsistencyGuid', 'serviceAccounts'],
    } });
    const { resultMetadata, subjectAttributeNames: names, wsSubjects } = subjects.WsGetSubjectsResults;
    assert(resultMetadata.success === 'T' && wsSubjects.length === people.length);
    for (const person of people) {
      step = 'GetSubjects by ' + key + ' for ' + person.login;
      const subject = wsSubjects.find(row => row.sourceId === 'ad' && row.id === person.consistencyGuid);
      assert(subject);
      const values = Object.fromEntries(names.map((name, i) => [name, subject.attributeValues[i]] as const));
      assert(values.sAMAccountName === person.login && values.mail === person.mail);
      assert(values.objectSid === person.sid && values.objectGUID === person.guid);
      assert(values['mS-DS-ConsistencyGuid'] === person.consistencyGuid);
      // Grouper 7.9+ joins WS values with ", " and escapes literal commas and U+ sequences.
      const entries = values.serviceAccounts ? values.serviceAccounts.split(', ')
        .map(value => value.replaceAll('U+002C', ',').replaceAll('U+0055', 'U')) : [];
      assert.deepEqual(entries.sort(), person.accounts.map(account => account.label).sort());
    }
  }

  step = 'portalWorkflow service account comparison with SCIM';
  assert(output.accounts);
  assert.equal(output.accounts.length, self.accounts.length);
  for (const { service, id } of self.accounts) {
    assert(output.accounts.some(account => account.service === service && account.id === id));
  }
}

check().catch(() => {
  console.log('Failed during ' + step);
  process.exitCode = 1;
});
