import assert from 'node:assert/strict';
import { createHash, randomBytes, createPublicKey, verify } from 'node:crypto';
import https, { type RequestOptions } from 'node:https';
import { adIdentifiers, type AdIdentity } from './ad-profile.ts';
import { launchBrowser, readAccounts, reportError } from './browser.ts';
import runtime from './poc-runtime.ts';

const ca = runtime('gateway-ca');
const issuer = 'https://sso.poc.localhost:8443/realms/world';
const endpoint = issuer + '/protocol/openid-connect/';
const callback = 'https://grouper.poc.localhost:8443/grouper/callback';
const secret = runtime('grouper-oidc').toString();
const accounts = readAccounts();

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function jsonObject(data: string) {
  const value: unknown = JSON.parse(data);
  assert(isObject(value), 'Expected a JSON object');
  return value;
}

async function request(url: string, options: RequestOptions = {}, body?: string) {
  const expected = url === endpoint + 'logout' ? 204 : 200;
  const response = await new Promise<string>((resolve, reject) => {
    const req = https.request(
      url,
      { ca, family: 4, signal: AbortSignal.timeout(15000),
        lookup: (_host, _opts, cb) => cb(null, '127.0.0.1', 4), ...options },
      (res) => {
        let data = '';
        res.setEncoding('utf8');
        res.on('data', (chunk: string) => (data += chunk));
        res.on('error', reject);
        res.on('end', () => {
          if (res.statusCode !== expected) reject(Error(new URL(url).pathname + ' HTTP ' + res.statusCode));
          else resolve(data);
        });
      },
    );
    req.on('error', reject);
    req.end(body);
  });
  return expected === 204 ? {} : jsonObject(response);
}

function post(path: 'token' | 'token/introspect' | 'logout', fields: Record<string, string>) {
  return request(endpoint + path, {
    method: 'POST',
    auth: 'grouper:' + secret,
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  }, new URLSearchParams(fields).toString());
}

function signedClaims(jwt: string, keys: Record<string, unknown>[], subject: string) {
  const segments = jwt.split('.');
  assert.equal(segments.length, 3, 'Expected a signed JWT');
  const [h, p, s] = segments;
  const header = jsonObject(Buffer.from(h, 'base64url').toString('utf8'));
  assert.equal(header.alg, 'RS256');
  assert(typeof header.kid === 'string' && header.kid, 'JWT is missing its key ID');
  const key = keys.find(k => k.kid === header.kid);
  assert(key, 'No matching JWT signing key');
  assert(verify(
    'RSA-SHA256',
    Buffer.from(h + '.' + p),
    createPublicKey({ key, format: 'jwk' }),
    Buffer.from(s, 'base64url'),
  ), 'Invalid JWT signature');
  const claims = jsonObject(Buffer.from(p, 'base64url').toString('utf8'));
  assert.equal(claims.iss, issuer);
  assert(typeof claims.exp === 'number' && claims.exp > Date.now() / 1000, 'Invalid JWT expiration');
  assert.equal(claims.sub, subject, 'Signed subject differs from AD mS-DS-ConsistencyGuid');
  return claims;
}

async function verifyTokens(tokens: Record<string, unknown>, keys: Record<string, unknown>[],
                            person: AdIdentity, email: string, nonce?: string) {
  const { consistencyGuid: subject, displayName } = person;
  assert(typeof tokens.id_token === 'string', 'Missing ID token');
  assert(typeof tokens.access_token === 'string', 'Missing access token');
  assert(typeof tokens.refresh_token === 'string', 'Missing refresh token');
  const id = signedClaims(tokens.id_token, keys, subject);
  assert.equal(id.aud, 'grouper');
  if (nonce) assert.equal(id.nonce, nonce);
  assert.equal(id.email, email);
  assert.equal(id.email_verified, true, 'ID token must contain a verified email');
  const access = signedClaims(tokens.access_token, keys, subject);
  assert.equal(access.azp, 'grouper');
  const audience = Array.isArray(access.aud) ? access.aud : [access.aud];
  assert(audience.includes('grouper'), 'Grouper cannot introspect a token for another audience');
  const info = await request(endpoint + 'userinfo', {
    headers: { Authorization: 'Bearer ' + tokens.access_token },
  });
  assert.equal(info.email_verified, true, 'UserInfo must contain a verified email');
  assert.equal(info.email, email);
  assert.equal(info.sub, subject, 'UserInfo subject differs from AD');
  const introspection = await post('token/introspect', { token: tokens.access_token });
  assert.equal(introspection.active, true, 'The Grouper access token must be active during the session');
  assert.equal(introspection.sub, subject, 'Introspection subject differs from AD');
  const responses = { 'ID token': id, 'Access token': access, UserInfo: info, introspection };
  for (const [source, claims] of Object.entries(responses)) {
    assert.equal(claims.name, displayName, source + ' name differs from AD displayName');
    assert(!Object.hasOwn(claims, 'ad_display_name'), source + ' contains a redundant display name claim');
  }
  return { access: tokens.access_token, refresh: tokens.refresh_token };
}

async function main() {
  const { keys } = await request(endpoint + 'certs');
  assert(Array.isArray(keys) && keys.every(isObject), 'Expected a JSON Web Key Set');
  const identities = {
    alice: adIdentifiers('alice'), bob: adIdentifiers('bob'), 'minji.kim': adIdentifiers('minji.kim'),
  };
  assert.notEqual(identities.alice.consistencyGuid, identities.bob.consistencyGuid);
  const browser = await launchBrowser();
  try {
    const logins = [
      ['alice', false], ['bob', false], ['minji.kim', false], ['alice', true], ['bob', true], ['alice', true],
    ] as const;
    for (const [person, demo] of logins) {
      const email = person + '@example.org',
        context = await browser.newContext(),
        page = await context.newPage();
      const random = () => randomBytes(32).toString('base64url'),
        verifier = random(),
        nonce = random(),
        state = random();
      const params = new URLSearchParams({
        response_type: 'code',
        scope: 'openid email grouper-ws',
        client_id: 'grouper',
        redirect_uri: callback,
        state,
        nonce,
        code_challenge_method: 'S256',
        code_challenge: createHash('sha256').update(verifier).digest('base64url'),
      });
      await page.route(callback + '?**', (r) => r.fulfill({ body: 'Done' }));
      await page.goto(endpoint + 'auth?' + params);
      if (demo) {
        const [authorization] = await Promise.all([
          page.waitForRequest((r) => r.url().startsWith('https://sso.poc.localhost:8443/mockidp/authorize?')),
          page.getByRole('link', { name: '데모 계정으로 로그인' }).click(),
        ]);
        assert.equal(new URL(authorization.url()).searchParams.get('code_challenge_method'), 'S256');
        await page.getByRole('button', { name: new RegExp(email, 'i') }).click();
      } else {
        await page.locator('[name=username]').fill(email);
        assert.equal(await page.locator('[type=password]:visible').count(), 0);
        await page.locator('[type=submit]:visible').first().click();
        await page.locator('[type=password]').fill(accounts[email]);
        await page.locator('[type=submit]:visible').first().click();
      }
      await page.waitForURL(callback + '?**', { timeout: 10000 });
      const result = new URL(page.url());
      assert.equal(result.searchParams.get('state'), state);
      const code = result.searchParams.get('code');
      assert(code, 'Missing authorization code');
      const original = await post('token', {
        grant_type: 'authorization_code', code, code_verifier: verifier, redirect_uri: callback,
      });
      const { refresh } = await verifyTokens(original, keys, identities[person], email, nonce);
      const renewed = await post('token', { grant_type: 'refresh_token', refresh_token: refresh });
      const session = await verifyTokens(renewed, keys, identities[person], email);
      await post('logout', { refresh_token: session.refresh });
      assert.equal((await post('token/introspect', { token: session.access })).active, false,
        'The Grouper access token must be inactive after logout');
      console.log(person, demo ? 'demo' : 'password',
        'verified AD subject and name in ID/access tokens, UserInfo and introspection before and after refresh,',
        'then logout');
      await context.close();
    }
    for (const person of ['Alice', 'Bob']) {
      const page = await browser.newPage();
      await page.goto('https://grouper.poc.localhost:8443/');
      await page.getByRole('link', { name: '데모 계정으로 로그인' }).click();
      await page.getByRole('button', { name: new RegExp(person) }).click();
      await page.locator('#leftMenuMyGroupsLink').waitFor();
      assert.equal(await page.locator('header a:has(img.brand)').getAttribute('title'), '테스트주식회사');
      await page.close();
    }
    const contractor = 'seojin.yun@xwf.example.org';
    const account = issuer + '/account/';
    for (const demo of [false, true]) {
      const page = await browser.newPage();
      await page.goto(account);
      const username = page.locator('[name=username]');
      const signIn = page.getByText('Sign in', { exact: true });
      await username.or(signIn).first().waitFor();
      if (!(await username.isVisible())) await signIn.click();
      if (demo) {
        await page.getByRole('link', { name: '데모 계정으로 로그인' }).click();
        await page.getByRole('button', { name: new RegExp(contractor) }).click();
      } else {
        await username.fill(contractor);
        await page.locator('[type=submit]:visible').first().click();
        await page.locator('[type=password]').fill(accounts[contractor]);
        await page.locator('[type=submit]:visible').first().click();
      }
      await page.waitForURL(account + '**');
      if (demo) {
        await page.getByRole('link', { name: 'Applications', exact: true }).click();
        for (const [name, url] of [
          ['Grouper', 'https://grouper.poc.localhost:8443/grouper/'],
          ['SCIM 관리 UI', 'https://scim.poc.localhost:8443/'],
        ]) {
          const [popup] = await Promise.all([
            page.waitForEvent('popup'),
            page.context().waitForEvent('request', (r) => r.isNavigationRequest() && r.url() === url),
            page.getByText(name, { exact: true }).click(),
          ]);
          await popup.close();
        }
      }
      const [denied] = await Promise.all([
        page.waitForResponse((res) => res.status() === 403 && res.request().isNavigationRequest()),
        page.goto('https://grouper.poc.localhost:8443/'),
      ]);
      assert.equal(new URL(denied.url()).origin, new URL(issuer).origin);
      console.log('Contractor', demo ? 'demo' : 'password', 'world login succeeded and Grouper access was denied');
      await page.close();
    }
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
