const assert = require('node:assert/strict');
const { readAccounts } = require('./browser.cjs');

const origin = 'https://backstage.poc.localhost:8443';
const accounts = readAccounts();

async function login(browser, name) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const authorization = page.waitForRequest(req =>
    new URL(req.url()).pathname === '/realms/world/protocol/openid-connect/auth');
  await page.goto(origin);
  const auth = new URL((await authorization).url());
  assert.equal(auth.searchParams.get('code_challenge_method'), 'S256');
  assert.ok(auth.searchParams.get('nonce') && auth.searchParams.get('state'));
  const email = name + '@example.org';
  await page.locator('input[name=username]').fill(email);
  await page.locator('[type=submit]:visible').first().click();
  await page.locator('input[type=password]').fill(accounts[email]);
  await page.locator('[type=submit]:visible').first().click();
  await page.getByRole('link', { name: 'Grouper', exact: true }).first().click();
  await page.getByRole('heading', { name: '내 소속 그룹' }).waitFor();
  return page;
}

module.exports = { origin, login };
