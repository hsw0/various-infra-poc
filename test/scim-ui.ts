import assert from 'node:assert/strict';
import type { Response } from 'playwright';
import { launchBrowser, readAccounts, reportError } from './browser.ts';
import { directories, products, requests, slack } from './permissions.ts';

const home = 'https://scim.poc.localhost:8443';
const adminPassword = readAccounts()['admin@example.org'];
const accounts = readAccounts();

async function main() {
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
      const deniedByKeycloak = (response: Response) => response.status() === 403 &&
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
      const status = (path: string) => page.evaluate(async (url) => (await fetch(url)).status, path);
      const available: unknown = await page.evaluate(async () => (await fetch('/api/workspaces')).json());
      assert(Array.isArray(available), 'Expected a list of SCIM workspaces');
      for (const { workspace: id } of directories()) {
        assert(available.some((ws: unknown) => ws && typeof ws === 'object' && 'id' in ws && ws.id === id),
          'Missing SCIM workspace ' + id);
        assert.equal(await status('/api/workspaces/' + id + '/logs'), 200);
        assert.equal(await status('/ws/' + id + '/scim/v2/Groups'), 401);
      }
      const list = page.locator('#groupList');
      const policy = Object.entries(requests());
      const namesFor = (service: string) =>
        policy.filter(([, request]) => request.service === service).map(([name]) => name);
      const directoryOnly = policy.filter(([, request]) => request.targets.length === 0).map(([name]) => name);
      async function groups(id: string, expected: string[]) {
        assert.ok(expected.length, 'Missing SCIM access groups in the deployed permissions');
        await page.goto(home + '/workspaces/' + id);
        if (!(await list.isVisible())) await page.locator('[data-card-id=groupsCard]').click();
        for (const name of expected) await list.getByText(name, { exact: true }).first().waitFor();
        for (const name of directoryOnly) assert.equal(await list.getByText(name, { exact: true }).count(), 0);
      }
      for (const { service, workspace } of directories()) {
        if (service === 'slack') continue;
        const expected = namesFor(service);
        const product = products().find(p => p.id === service);
        if (product?.fulfillment === 'groupBudget') expected.push(product.group);
        await groups(workspace, expected);
        if (product?.fulfillment === 'manual') {
          assert.equal(await list.getByText(product.group, { exact: true }).count(), 0);
        }
      }
      const employeeDirectory = directories().find(d => d.service === 'slack');
      assert.ok(employeeDirectory);
      await groups(employeeDirectory.workspace, [slack().accountProvisioningGroup]);
      const search = page.locator('#userSearch');
      if (!(await search.isVisible())) await page.locator('[data-card-id=usersCard]').click();
      await search.fill('minji.kim');
      const user = page.locator('#userList li').filter({ hasText: 'minji.kim' });
      await user.getByRole('button', { name: 'Details' }).click();
      const details: unknown = JSON.parse(await page.locator('#detailsContent').innerText());
      assert(details && typeof details === 'object' && 'displayName' in details);
      assert.equal(details.displayName, '김민지');
      await page.close();
    }
    console.log('SCIM UI admin login, PKCE and denial for non-members with and without Grouper SSO verified');
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
