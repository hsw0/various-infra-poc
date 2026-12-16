const assert = require('node:assert/strict');
const { createHash, randomBytes, createPublicKey, verify } = require('node:crypto');
const https = require('node:https');
const { launchBrowser, readAccounts } = require('./browser.cjs');
const runtime = require('./poc-runtime.cjs');

const ca = runtime('gateway-ca');
const issuer = 'https://sso.poc.localhost:8443/realms/world';
const endpoint = issuer + '/protocol/openid-connect/';
const callback = 'https://grouper.poc.localhost:8443/grouper/callback';
const secret = runtime('grouper-oidc').toString();
const accounts = readAccounts();
function request(url, options = {}, body) {
  return new Promise((resolve, reject) => {
    const req = https.request(
      url,
      { ca, family: 4, lookup: (_host, _opts, cb) => cb(null, '127.0.0.1', 4), ...options },
      (res) => {
        let data = '';
        res.on('data', (b) => (data += b));
        res.on('end', () => {
          if (res.statusCode !== 200) reject(Error('HTTP ' + res.statusCode));
          else resolve(JSON.parse(data));
        });
      },
    );
    req.on('error', reject);
    req.end(body);
  });
}
(async () => {
  const browser = await launchBrowser();
  try {
    for (const [person, demo] of [['alice', false], ['bob', false], ['alice', true], ['bob', true], ['alice', true]]) {
      const email = person + '@example.org',
        context = await browser.newContext(),
        page = await context.newPage();
      const random = () => randomBytes(32).toString('base64url'),
        verifier = random(),
        nonce = random(),
        state = random();
      const params = new URLSearchParams({
        response_type: 'code',
        scope: 'openid email',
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
      if (!page.url().startsWith(callback))
        console.log('Login page:', (await page.locator('body').innerText()).slice(0, 380));
      await page.waitForURL(callback + '?**', { timeout: 10000 });
      const result = new URL(page.url());
      assert.equal(result.searchParams.get('state'), state);
      const tokens = await request(
        endpoint + 'token',
        {
          method: 'POST',
          auth: 'grouper:' + secret,
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        },
        new URLSearchParams({
          grant_type: 'authorization_code',
          code: result.searchParams.get('code'),
          code_verifier: verifier,
          redirect_uri: callback,
        }).toString(),
      );
      const [h, p, s] = tokens.id_token.split('.'),
        header = JSON.parse(Buffer.from(h, 'base64url')),
        claims = JSON.parse(Buffer.from(p, 'base64url'));
      const { keys } = await request(endpoint + 'certs');
      assert.equal(header.alg, 'RS256');
      assert(
        verify(
          'RSA-SHA256',
          Buffer.from(h + '.' + p),
          createPublicKey({ key: keys.find((k) => k.kid === header.kid), format: 'jwk' }),
          Buffer.from(s, 'base64url'),
        ),
      );
      assert.equal(claims.iss, issuer);
      assert.equal(claims.aud, 'grouper');
      assert.equal(claims.nonce, nonce);
      assert.equal(claims.email, email);
      assert.equal(claims.email_verified, true);
      const info = await request(endpoint + 'userinfo', {
        headers: { Authorization: 'Bearer ' + tokens.access_token },
      });
      assert.equal(info.email_verified, true);
      assert.equal(info.email, email);
      console.log(person, demo ? 'demo' : 'password', 'signed ID token and UserInfo email_verified=true');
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
})().catch((e) => {
  console.error(e.message.split('Call log:')[0]);
  process.exitCode = 1;
});
