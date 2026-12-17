import assert from 'node:assert/strict';
import type { Browser } from 'playwright';
import { readAccounts } from './browser.ts';

export const origin = 'https://backstage.poc.localhost:8443';

export async function login(browser: Browser, name: string) {
  const email = name + '@example.org';
  const password = name === 'admin' ? readAccounts('samba-admin').admin : readAccounts()[email];
  assert.ok(password, 'Missing Backstage test account for ' + name);
  const context = await browser.newContext();
  // Include the gateway's 75-second allowance for the first group and seat query.
  context.setDefaultTimeout(90_000);
  const page = await context.newPage();
  const authorization = page.waitForRequest(req =>
    new URL(req.url()).pathname === '/realms/world/protocol/openid-connect/auth');
  await page.goto(origin);
  const auth = new URL((await authorization).url());
  assert.equal(auth.searchParams.get('code_challenge_method'), 'S256');
  assert.ok(auth.searchParams.get('nonce') && auth.searchParams.get('state'));
  await page.locator('input[name=username]').fill(email);
  await page.locator('[type=submit]:visible').first().click();
  await page.locator('input[type=password]').fill(password);
  await page.locator('[type=submit]:visible').first().click();
  await page.getByRole('heading', { name: '업무 도구', exact: true }).waitFor();
  return page;
}
