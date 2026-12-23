import assert from 'node:assert/strict';
import { launchBrowser, readAccounts, reportError } from './browser.ts';

async function main() {
  const email = 'admin@example.org';
  const password = readAccounts()[email];
  assert(password, 'Missing Samba administrator account');
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage();
    const origin = 'https://sso-admin.poc.localhost:8443',
      realms = '/admin/realms/';
    let authenticated = false,
      worldLogin = false;
    page.on('response', (r) => {
      const u = new URL(r.url());
      if (u.pathname.startsWith(realms) && r.status() === 200) authenticated = true;
      if (u.host === 'sso.poc.localhost:8443') worldLogin = true;
    });
    await page.goto(origin + '/admin/world/console/');
    await page.locator('[name=username]').fill(email);
    await page.locator('[type=submit]:visible').first().click();
    assert.equal(new URL(page.url()).host, 'sso.poc.localhost:8443');
    await page.locator('[type=password]').fill(password);
    await page.locator('[type=submit]:visible').first().click();
    await page.waitForURL('**/admin/world/console/**');
    await page.goto(origin + '/admin/world/console/#/world/realm-settings');
    await page.getByText('Realm settings', { exact: true }).last().waitFor();
    assert(authenticated);
    assert(worldLogin);
    console.log('Samba admin opened world realm settings');
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
