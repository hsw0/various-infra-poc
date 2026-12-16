const assert = require('node:assert/strict');
const { launchBrowser, readAccounts } = require('./browser.cjs');

const [name, password] = Object.entries(readAccounts('samba-admin'))[0];

(async () => {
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
    await page.locator('[name=username]').fill(name + '@example.org');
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
})().catch((e) => {
  console.error(e.message.split('Call log:')[0]);
  process.exitCode = 1;
});
