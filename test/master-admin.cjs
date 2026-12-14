const assert = require('node:assert/strict');
const { launchBrowser, readAccounts } = require('./browser.cjs');

const [name, password] = Object.entries(readAccounts('keycloak-admin'))[0];

(async () => {
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage();
    const origin = 'https://sso-admin.poc.localhost:8443',
      realms = '/admin/realms/';
    let authenticated = false,
      wrongHost = false;
    const cookieChecks = [];
    page.on('response', (response) => {
      const url = new URL(response.url());
      if (url.pathname.includes('/3p-cookies/'))
        cookieChecks.push([url.origin, url.pathname, response.status()]);
    });
    page.on('response', (r) => {
      const u = new URL(r.url());
      if (u.pathname.startsWith(realms) && r.status() === 200) authenticated = true;
      if (u.host === 'sso.poc.localhost:8443') wrongHost = true;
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
    assert(
      cookieChecks.some(
        ([host, path, status]) =>
          host === origin &&
          path.endsWith('/realms/master/protocol/openid-connect/3p-cookies/step1.html') &&
          status === 200,
      ),
    );
    console.log('Master cookie check and realm settings loaded on the admin vhost');
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message.split('Call log:')[0]);
  process.exitCode = 1;
});
