import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import type { Locator, Page, Request } from 'playwright';
import { login } from './backstage-login.ts';
import { launchBrowser, reportError } from './browser.ts';
import { button, dialog, product, submit, until } from './portal-ui.ts';
import { applications } from './permissions.ts';

const sso = 'https://sso.poc.localhost:8443';
const authorize = '/realms/world/protocol/openid-connect/auth';

// Start a fresh browser for each phase so a previous grant cannot mask a return.
// node test/tool-access.ts minji.kim before
// node test/tool-access.ts minji.kim after CLIENTS --logout
// node test/tool-access.ts minji.kim returned
async function checkTool(page: Page, client: string, user: string, allowed: boolean) {
  const origin = `https://${client}.poc.localhost:8443`;
  const callback = origin + '/.proxy/oauth2/callback';
  const response = await page.goto(origin + '/');
  assert.ok(response, client + ' did not respond');

  const requests: URLSearchParams[] = [];
  for (let req: Request | null = response.request(); req; req = req.redirectedFrom()) {
    const url = new URL(req.url());
    if (url.origin === sso && url.pathname === authorize) requests.push(url.searchParams);
  }
  assert.equal(requests.length, 1, client + ' must authorize once through Keycloak SSO');
  const [params] = requests;
  assert(params);
  assert.equal(params.get('client_id'), client);
  assert.equal(params.get('redirect_uri'), callback);
  assert.equal(params.get('response_type'), 'code');
  assert.equal(params.get('code_challenge_method'), 'S256');
  assert.ok(params.has('code_challenge') && params.has('state'), client + ' authorization parameters');

  const url = new URL(response.url());
  const endpoint = url.origin + url.pathname;
  const status = response.status();
  const result = `${client} HTTP ${status} at ${endpoint}`;
  if (!allowed) {
    // Keycloak can deny during login or when Envoy exchanges the code.
    const deniedByKeycloak = url.origin === sso && url.pathname.startsWith('/realms/world/') && status === 403;
    const deniedAtCallback = endpoint === callback && [401, 403].includes(status);
    assert.ok(deniedByKeycloak || deniedAtCallback, 'Expected access denial for ' + result);
    assert.equal(await page.locator('#principal, #client').count(), 0, result);
    return;
  }

  assert.equal(status, 200, result);
  assert.equal(endpoint, origin + '/', result);
  assert.deepEqual(await page.locator('dd#principal:visible').allInnerTexts(), [user], result);
  assert.deepEqual(await page.locator('dd#client:visible').allInnerTexts(), [client], result);
  const logout = page.getByRole('link', { name: '로그아웃', exact: true });
  assert.ok(await logout.isVisible(), result);
  const href = await logout.getAttribute('href');
  assert(href, client + ' logout link is missing');
  assert.equal(new URL(href, origin).href, origin + '/.proxy/oauth2/logout');
  return logout;
}

// This mode actually returns the listed permissions. A new approval is required to restore them.
// node test/tool-access.ts minji.kim --return-active CLIENTS
async function returnActive(portal: Page, user: string, selected: string[], tools: Map<string, string>) {
  const grants = selected.map(client => {
    const group = tools.get(client);
    assert(group, 'Unknown client ' + client);
    return { client, group };
  });
  // A native Grouper approval can precede the AD update. Never wait for a new grant.
  const before = await until(portal, data => {
    assert.equal(data.login, user, 'Only the signed-in employee can return access');
    for (const { client, group } of grants) {
      assert(data.memberships.includes(group), client + ' must already be granted in Grouper');
    }
    return grants.every(({ group }) => data.appAccess?.includes(group));
  }, 'AD to apply the selected Grouper grants');
  const sessions: { client: string; group: string; title: string; page: Page; returnButton: Locator }[] = [];

  // Verify every selection before the first write, including a second visit without a new OIDC flow.
  for (const { client, group } of grants) {
    const app = before.applications.find(item => item.group === group && item.client === client);
    assert(app, client + ' is missing from the employee portal');
    const configured = applications().find(item => item.client === client);
    assert(configured, client + ' is missing from the deployed catalog');
    const title = before.titles[group];
    assert(title, client + ' is missing its portal title');
    const card = product(portal, title);
    const link = card.getByRole('link', { name: /열기$/ });
    assert.equal(app.url ?? null, configured.url ?? null);
    if (configured.url) assert.equal(await link.getAttribute('href'), configured.url);
    else assert.equal(await link.count(), 0);
    const returnButton = button(card, title + ' 반납');
    await returnButton.waitFor();
    const page = await portal.context().newPage();
    await checkTool(page, client, user, true);
    const active = await page.reload();
    assert(active && active.status() === 200 && !active.request().redirectedFrom(),
      client + ' should reuse its current session');
    sessions.push({ client, group, title, page, returnButton });
  }

  // All tokens were issued before this point. Keep the same tabs, context and SSO session.
  const expiresBy = Date.now() + 62_000; // 60s client lifetime plus a clock margin.
  for (const { client, title, returnButton } of sessions) {
    await returnButton.click();
    await dialog(portal).getByText(title + ' 반납', { exact: true }).waitFor();
    await submit(portal, '권한 반납', 'return');
    console.log(user, 'returned', client);
  }
  const after = await until(portal, data => sessions.every(({ group }) =>
    !data.memberships.includes(group) && data.appAccess?.includes(group) === false),
    'Grouper and AD to remove ' + selected.join(', '));
  assert.equal(after.login, user);
  for (const [client, group] of tools) {
    if (selected.includes(client)) continue;
    assert.equal(after.memberships.includes(group), before.memberships.includes(group), client + ' in Grouper');
    assert.equal(after.appAccess?.includes(group), before.appAccess?.includes(group), client + ' in AD');
  }

  await delay(Math.max(0, expiresBy - Date.now()));
  for (const { client, page } of sessions) {
    await checkTool(page, client, user, false);
    console.log(user, client, 'denied after session expiry without logout');
  }
}

async function main() {
  const args = process.argv.slice(2);
  const usage = 'node test/tool-access.ts USER {before|after [CLIENTS] [--logout]|returned|--return-active CLIENTS}\n' +
    'CLIENTS is a comma-separated list of configured tool clients. --return-active returns those grants.';
  if (args.includes('--help') || args.includes('-h')) return console.log(usage);
  const apps = applications();
  const tools = new Map(apps.map(item => [item.client, item.group]));
  assert.ok(tools.size && tools.size === apps.length, 'Expected unique tool clients');
  const logout = args.at(-1) === '--logout';
  if (logout) args.pop();
  const [user = 'minji.kim', phase = 'before', list] = args;
  const returning = phase === '--return-active';
  const selected = list?.split(',') ?? (phase === 'after' ? [...tools.keys()] : []);
  const validMode = (returning && args.length === 3 && !logout) ||
    (phase === 'after' && args.length <= 3) ||
    (['before', 'returned'].includes(phase) && args.length <= 2 && !logout);
  assert.ok(
    user && !user.startsWith('-') && validMode &&
      selected.every(client => tools.has(client)) && new Set(selected).size === selected.length,
    usage,
  );

  const browser = await launchBrowser();
  try {
    const portal = await login(browser, user);
    if (returning) {
      await returnActive(portal, user, selected, tools);
      return;
    }
    const current = await until(portal, data => apps.every(({ group, client }) =>
      data.memberships.includes(group) === selected.includes(client) &&
      data.appAccess?.includes(group) === selected.includes(client)), 'Grouper and AD tool access');
    assert.equal(current.login, user);
    for (const client of selected) {
      assert.ok(current.applications.some(app => app.group === tools.get(client) && app.client === client),
        client + ' is missing from the employee portal');
    }
    const page = await portal.context().newPage();
    for (const client of tools.keys()) {
      const granted = selected.includes(client);
      const link = await checkTool(page, client, user, granted);
      if (logout && granted) {
        assert(link, client + ' must show a logout link');
        const destination = `https://${client}.poc.localhost:8443/signed-out`;
        const [signedOut] = await Promise.all([page.waitForResponse(destination), link.click()]);
        assert.equal(signedOut.status(), 200, client + ' logout');
        await page.waitForURL(destination);
        assert.equal(await page.locator('#principal, #client').count(), 0);
        // Reopening the tool must require a new authorization, without a second password prompt.
        await checkTool(page, client, user, true);
      }
      console.log(user, phase, client, granted ? 'allowed' : 'denied');
    }
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
