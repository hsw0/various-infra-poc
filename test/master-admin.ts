import assert from 'node:assert/strict';
import { launchBrowser, readAccounts, reportError } from './browser.ts';

async function main() {
  const admin = Object.entries(readAccounts('keycloak-admin'))[0];
  assert(admin, 'Missing Keycloak administrator account');
  const [name, password] = admin;
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage();
    const origin = 'https://sso-admin.poc.localhost:8443',
      realms = '/admin/realms/';
    let authenticated = false;
    let wrongHost = false;
    let cookieCheckPassed = false;
    page.on('response', (response) => {
      const url = new URL(response.url());
      if (url.host === 'sso.poc.localhost:8443') wrongHost = true;
      if (response.status() !== 200) return;
      if (url.pathname.startsWith(realms)) authenticated = true;
      if (url.origin === origin && url.pathname.endsWith('/realms/master/protocol/openid-connect/3p-cookies/step1.html')) {
        cookieCheckPassed = true;
      }
    });
    await page.goto(origin + '/');
    await page.locator('[name=username]').fill(name);
    assert.equal(new URL(page.url()).origin, origin);
    await page.locator('[type=password]').fill(password);
    await page.locator('[type=submit]:visible').first().click();
    await page.waitForURL('**/admin/master/console/**');
    await page.goto(origin + '/admin/master/console/#/world/realm-settings');
    await page.getByText('Realm settings', { exact: true }).last().waitFor();
    assert(authenticated);
    assert(!wrongHost);
    assert(cookieCheckPassed, 'The master realm cookie check must complete on the admin host');
    console.log('Master cookie check and realm settings loaded on the admin vhost');
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
