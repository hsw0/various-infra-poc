const assert = require('node:assert/strict');
const { origin, login } = require('./backstage-login.cjs');
const { launchBrowser } = require('./browser.cjs');

async function verifyAccount(page, name) {
  const email = name + '@example.org';
  const account = page.getByRole('button', { name: /^내 계정:/ });
  const settings = page.getByRole('link', { name: 'Settings', exact: true });
  const [accountBox, settingsBox] = await Promise.all([account.boundingBox(), settings.boundingBox()]);
  assert.ok(accountBox && settingsBox && accountBox.x < 80 && accountBox.y >= settingsBox.y + settingsBox.height - 1);
  await account.click();
  const menu = page.getByRole('menu', { name: '내 계정' });
  await menu.getByText(email, { exact: true }).waitFor();
  await menu.getByRole('menuitem', { name: '로그아웃' }).waitFor();
  await page.keyboard.press('Escape');
  await menu.waitFor({ state: 'hidden' });
  await page.goto(origin + '/settings');
  await page.getByText(email, { exact: true }).waitFor();
  await page.getByTestId('user-settings-menu').click();
  const signOut = page.getByTestId('sign-out');
  await signOut.waitFor();
  await page.keyboard.press('Escape');
  await signOut.waitFor({ state: 'hidden' });
  await page.goto(origin + '/grouper');
  await page.getByRole('heading', { name: '내 소속 그룹' }).waitFor();
}

(async () => {
  const browser = await launchBrowser();
  try {
    const name = process.argv[2] || 'alice';
    const user = await login(browser, name);
    await verifyAccount(user, name);
    const grouperUi = await user.context().newPage();
    await grouperUi.goto('https://grouper.poc.localhost:8443/grouper/');
    await grouperUi.waitForFunction(() => document.body?.innerText.includes('Logged in as'));
    await grouperUi.close();
    const invalidStatus = await user.evaluate(async () => (await fetch('/api/groups', {
      headers: { Authorization: 'Bearer invalid' },
    })).status);
    assert.equal(invalidStatus, 401);
    const apis = await user.context().newPage();
    await apis.setViewportSize({ width: 1920, height: 1080 });
    await apis.goto(origin + '/api-docs');
    await apis.getByRole('link', { name: 'SCIM 2.0', exact: true }).waitFor();
    for (const label of ['Docs', 'Create', 'Register Existing Component']) {
      assert.equal(await apis.getByRole('link', { name: label, exact: true }).count(), 0);
    }
    for (const [id, title] of [
      ['scim', 'SCIM 2.0 — API Commons profile'], ['scim-workos', 'SCIM 2.0 — API Commons profile'],
      ['keycloak-admin', 'Keycloak Admin REST API'],
      ['grouper-ws', 'Grouper Web Services'], ['grouper-portal', 'Grouper 가입·결재 API'],
    ]) {
      await apis.goto(origin + '/catalog/default/api/' + id + '/definition');
      await apis.frameLocator('iframe').getByRole('heading', { name: title, exact: true }).first().waitFor();
    }
    const scalar = apis.frameLocator('iframe');
    await scalar.getByRole('button', { name: /Test Request.*get \/api\/groups/i }).first().click();
    const groupsResponse = apis.waitForResponse(r =>
      r.url() === origin + '/api/api-test/grouper-portal/api/groups');
    await scalar.getByRole('button', { name: /^Send\b/i }).first().click();
    const proxied = await groupsResponse;
    assert.equal(proxied.status(), 200);
    assert.ok(Array.isArray((await proxied.json()).memberships));
    await apis.close();
    await user.evaluate(async () => {
      const session = await fetch('/api/auth/oidc/refresh?env=production', {
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
      }).then(r => r.json());
      const headers = {
        Authorization: 'Bearer ' + session.backstageIdentity.token,
        'Content-Type': 'application/json',
      };
      for (const path of ['/api/catalog/entities/by-name/component/default/grouper',
        '/api/search/query?term=Grouper']) {
        const response = await fetch(path, { headers });
        if (!response.ok) throw new Error(path + ' ' + response.status);
      }
    });
    const nextTab = await user.context().newPage();
    await nextTab.goto(origin + '/grouper');
    await nextTab.getByRole('heading', { name: '내 소속 그룹' }).waitFor();
    await nextTab.close();
    if (name !== 'bob') {
      const reviewer = await login(browser, 'bob');
      await verifyAccount(reviewer, 'bob');
    }
    console.log('Verified Backstage login, account settings, Catalog, Search and API docs');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
