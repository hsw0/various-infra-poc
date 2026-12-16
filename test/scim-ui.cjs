const assert = require('node:assert/strict');
const { launchBrowser, readAccounts } = require('./browser.cjs');

const home = 'https://scim.poc.localhost:8443';
const workspace = 'c3c2b806-418b-4e41-8643-02427334327c';
const workosWorkspace = '164c630f-4f2a-45e3-914f-e2b77be139a5';
const [adminPassword] = Object.values(readAccounts('samba-admin'));
const accounts = readAccounts();

(async () => {
  const browser = await launchBrowser();
  try {
    for (const email of ['admin@example.org', 'alice@example.org']) {
      const owner = email === 'admin@example.org';
      const page = await browser.newPage();
      await page.goto(home);
      const auth = new URL(page.url());
      assert.equal(auth.origin, 'https://sso.poc.localhost:8443');
      assert.equal(auth.searchParams.get('code_challenge_method'), 'S256');
      assert.equal(auth.searchParams.get('client_id'), 'scim-ui');
      assert.equal(auth.searchParams.get('redirect_uri'), home + '/login/oauth2/code/auth0');
      await page.locator('[name=username]').fill(email);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('[type=password]').fill(owner ? adminPassword : accounts[email]);
      const deniedByKeycloak = (response) => response.status() === 403 &&
        response.request().isNavigationRequest() && new URL(response.url()).origin === auth.origin;
      if (!owner) {
        await Promise.all([
          page.waitForResponse(deniedByKeycloak),
          page.locator('[type=submit]:visible').first().click(),
        ]);
        await page.goto('https://grouper.poc.localhost:8443/');
        if (new URL(page.url()).origin === auth.origin) {
          await page.locator('[name=username]').fill(email);
          await page.locator('[type=submit]:visible').first().click();
          await page.locator('[type=password]').fill(accounts[email]);
          await page.locator('[type=submit]:visible').first().click();
        }
        await page.locator('#leftMenuMyGroupsLink').waitFor();
        await Promise.all([page.waitForResponse(deniedByKeycloak), page.goto(home)]);
        await page.close();
        continue;
      }
      await page.locator('[type=submit]:visible').first().click();
      await page.waitForURL(home + '/**');
      const status = (path) => page.evaluate(async (url) => (await fetch(url)).status, path);
      const available = await page.evaluate(async () => (await fetch('/api/workspaces')).json());
      assert(available.some((ws) => ws.id === workspace));
      assert(available.some((ws) => ws.id === workosWorkspace));
      await page.goto(home + '/workspaces/' + workspace);
      const list = page.locator('#groupList');
      if (!(await list.isVisible())) await page.locator('[data-card-id=groupsCard]').click();
      await list.getByText('access:VPN', { exact: true }).first().waitFor();
      const search = page.locator('#userSearch');
      if (!(await search.isVisible())) await page.locator('[data-card-id=usersCard]').click();
      await search.fill('minji.kim');
      const user = page.locator('#userList li').filter({ hasText: 'minji.kim' });
      await user.getByRole('button', { name: 'Details' }).click();
      assert.equal(JSON.parse(await page.locator('#detailsContent').innerText()).displayName, '김민지');
      assert.equal(await status('/api/workspaces/' + workspace + '/logs'), 200);
      assert.equal(await status('/ws/' + workspace + '/scim/v2/Groups'), 401);
      assert.equal(await status('/api/workspaces/' + workosWorkspace + '/logs'), 200);
      assert.equal(await status('/ws/' + workosWorkspace + '/scim/v2/Groups'), 401);
      await page.close();
    }
    console.log('SCIM UI admin login, PKCE and denial for non-members with and without Grouper SSO verified');
  } finally {
    await browser.close();
  }
})().catch((err) => { console.error(err.message); process.exitCode = 1; });
