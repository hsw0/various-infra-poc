// Run from the repository root with "node test/ad-profile-ws.ts" on the backstage stack.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { profileReferences } from './ad-profile.ts';
import { launchBrowser, readAccounts } from './browser.ts';

const engine = process.env.CONTAINER_ENGINE || './scripts/k8s/engine.py';
const client = readFileSync(new URL('./profile-ws-client.ts', import.meta.url), 'utf8');
const callback = 'https://backstage.poc.localhost:8443/api/auth/oidc/handler/frame';
const authorize = 'https://sso.poc.localhost:8443/realms/world/protocol/openid-connect/auth';
const random = () => randomBytes(32).toString('base64url');
let step = 'reading local reference data';

async function main() {
  const accounts = readAccounts();
  accounts['admin@example.org'] = readAccounts('samba-admin').admin;
  const { users, people } = profileReferences();

  step = 'starting Chromium';
  const browser = await launchBrowser();
  try {
    for (const user of users) {
      step = user + ' sign-in';
      const page = await browser.newPage();
      page.setDefaultTimeout(90000);
      const verifier = random();
      const state = random();
      const params = new URLSearchParams({
        response_type: 'code', scope: 'openid email', client_id: 'backstage', redirect_uri: callback,
        state, nonce: random(), code_challenge_method: 'S256',
        code_challenge: createHash('sha256').update(verifier).digest('base64url'),
      });
      await page.route(callback + '?**', route => route.fulfill({ body: 'Done' }));
      await page.goto(authorize + '?' + params);
      const email = user + '@example.org';
      await page.locator('[name=username]').fill(email);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('[type=password]').fill(accounts[email]);
      await page.locator('[type=submit]:visible').first().click();
      await page.waitForURL(callback + '?**');
      const result = new URL(page.url()).searchParams;
      const code = result.get('code');
      assert(code && result.get('state') === state);
      await page.close();

      // Only the fixed test program is passed on the command line. The client secret and tokens stay in Backstage.
      step = user + ' WS check';
      const check = spawnSync(engine, [
        'exec', '-T', 'backstage', 'node', '--input-type=module-typescript', '--eval', client,
      ], {
        input: JSON.stringify({ code, verifier, callback, user, people }),
        stdio: ['pipe', 'inherit', 'pipe'], timeout: 110000,
      });
      assert(check.status === 0);
    }
    console.log('Verified Grouper WS profiles by login and GUID, exchanged token subjects and service accounts');
  } finally {
    await browser.close();
  }
}

main().catch(() => {
  console.error('Grouper WS test failed during ' + step);
  process.exitCode = 1;
});
