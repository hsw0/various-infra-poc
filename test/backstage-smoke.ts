import assert from 'node:assert/strict';
import type { Page } from 'playwright';
import { adIdentifiers, profileReferences } from './ad-profile.ts';
import { origin, login } from './backstage-login.ts';
import { launchBrowser, reportError } from './browser.ts';
import { automaticServices, licenseOperators, products, requests, slack } from './permissions.ts';
import type { PortalData } from './portal-types.ts';
import { product, refresh, until } from './portal-ui.ts';

interface CatalogComponent {
  kind: string;
  metadata: {
    name: string;
    title: string;
    annotations: Record<string, string>;
    links: { url: string }[];
  };
  spec: { owner: string; type: string; lifecycle: string; providesApis?: string[] };
}

async function verifyCatalog(page: Page, data: PortalData) {
  assert.equal(await page.getByRole('link', { name: '검색', exact: true }).count(), 0);
  assert.equal(await page.getByRole('button', { name: '검색', exact: true }).count(), 0);
  assert.ok(Array.isArray(data.products) && Array.isArray(data.applications) && data.applications.length);
  const expected = [
    ...data.products.map(({ id, name }) => ({ name: id, title: name, type: 'saas' })),
    ...data.applications.map(({ client, group }) => ({ name: client, title: data.titles[group], type: 'website' })),
    ...automaticServices().map(({ id, name }) => ({ name: id, title: name, type: 'saas' })),
    { name: 'grouper', title: 'Grouper', type: 'service' },
  ];
  const names = expected.map(({ name }) => name);
  assert.equal(new Set(names).size, names.length, 'Each tool needs its own catalog component');
  for (const id of ['aws', 'chatgpt', 'figma']) {
    assert.ok(data.products.some(item => item.id === id), 'Missing portal product ' + id);
  }
  const components = await page.evaluate(async names => {
    const session = await fetch('/api/auth/oidc/refresh?env=production', {
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    }).then(r => r.json());
    const headers = { Authorization: 'Bearer ' + session.backstageIdentity.token };
    const search = await fetch('/api/search/query?term=Grouper', {
      headers: { ...headers, Accept: 'application/json' },
    });
    if (search.status !== 404) throw new Error(`Global Search API returned ${search.status}, expected 404`);
    // The catalog processor may still be importing a new Component on first boot.
    const deadline = Date.now() + 180_000;
    return Promise.all(names.map(async name => {
      const path = '/api/catalog/entities/by-name/component/default/' + encodeURIComponent(name);
      for (;;) {
        const response = await fetch(path, { headers, cache: 'no-store' });
        if (response.ok) return await response.json() as CatalogComponent;
        if (response.status !== 404 || Date.now() >= deadline) throw new Error(path + ' ' + response.status);
        await new Promise(resolve => setTimeout(resolve, 3000));
      }
    }));
  }, names);

  // Keep the private configuration in the test process, out of the browser and failure messages.
  const internal = new Set([
    ...licenseOperators(), ...products().flatMap(item => item.approvers ?? []),
    ...Object.values(requests()).flatMap(rule => [rule.form, ...rule.approvers]),
  ]);
  let awsLink: string | undefined;
  for (const [index, { name, title, type }] of expected.entries()) {
    const { kind, metadata, spec } = components[index];
    const label = 'Catalog Component ' + name;
    assert.ok(kind === 'Component' && metadata.name === name && metadata.title === title, label + ' identity');
    assert.ok(spec.owner === 'employees' && spec.type === type && spec.lifecycle === 'experimental', label + ' spec');
    if (name === 'grouper') {
      assert.ok(spec.providesApis?.length === 1 && spec.providesApis[0] === 'grouper-portal', label + ' API');
    }
    assert.ok(metadata.annotations['portal.syscall.io/component'] === 'portal/' + name, label + ' source');
    assert.ok(metadata.annotations['github.com/project-slug'] === 'hsw0/various-infra-poc', label + ' project');
    const link = metadata.links.find(item => item.url === origin + '/grouper?system=' + name);
    assert.ok(link, label + ' portal link');
    if (name === 'aws') awsLink = link.url;
    const payload = JSON.stringify(components[index]);
    assert.ok(!/(?:"access"|access:|app:|approvers?|licenseOperators|accountProvisioningGroup|automaticGroup|secret|password|token|credential)/i.test(payload),
      label + ' must expose only public metadata');
    assert.ok(!payload.split(/[^\w.-]+/).some(value => internal.has(value)), label + ' contains internal identifiers');
  }
  assert.ok(awsLink);
  return awsLink;
}

async function verifyToolSearch(page: Page, data: PortalData) {
  const search = page.getByRole('searchbox', { name: '업무 도구 검색' });
  const aws = data.products.find(item => item.id === 'aws');
  assert.ok(aws && Array.isArray(aws.keywords) && aws.keywords.includes('IAM Identity Center'));
  await search.fill('iam identity center');
  await product(page, aws.name).waitFor();
  assert.equal(await page.locator('main.tool-portal').getByRole('region').count(), 1);
  const configuredSlack = slack();
  await search.fill(configuredSlack.keywords[0] ?? configuredSlack.name);
  const automaticSlack = data.automaticServices.find(item => item.id === configuredSlack.id);
  if (!automaticSlack) {
    await product(page, configuredSlack.name).waitFor({ state: 'detached' });
  } else {
    await product(page, automaticSlack.name).getByText(automaticSlack.description, { exact: true }).waitFor();
  }
  const app = data.applications.find(item => item.client === 'reporting');
  assert.ok(app && Array.isArray(app.keywords) && app.keywords.includes('대시보드'));
  await search.fill('대시보드');
  const card = product(page, data.titles[app.group]);
  await card.waitFor();
  await page.getByRole('heading', { name: /^검색 결과 [1-9]\d*개$/ }).waitFor();
  if (data.available.includes(app.group)) {
    await card.getByRole('button', { name: /신청$/ }).click();
    assert.equal(await page.getByRole('dialog').getByLabel('신청 사유').getAttribute('placeholder'), app.placeholder);
    await page.keyboard.press('Escape');
    await page.getByRole('dialog').waitFor({ state: 'hidden' });
  }
  await search.clear();
}

async function verifyProfile(page: Page, data: PortalData, name: string) {
  await page.goto(origin + '/settings');
  const slackId = slack().id;
  const hasAutomaticSlack = data.automaticServices.some(service => service.id === slackId);
  // On a fresh deployment the first full sync can create the group before its users.
  if (hasAutomaticSlack && !data.accounts?.some(account => account.service === slackId)) {
    data = await until(page, snapshot => !!snapshot.accounts?.some(account => account.service === slackId),
      'initial Slack account provisioning', 360_000);
  }
  const { profile, accounts } = data;
  const ad = adIdentifiers(name);
  assert.ok(profile?.displayName && profile.mail && data.login === name);
  assert.ok(data.subjectId === ad.consistencyGuid && profile['mS-DS-ConsistencyGuid'] === data.subjectId);
  assert.ok(profile.objectSid === ad.sid && profile.objectGUID === ad.guid);
  assert.ok(!('distinguishedName' in profile) && !('employeeID' in profile));
  assert.ok(accounts && accounts.length === new Set(accounts.map(item => item.service)).size);
  assert.ok(accounts.every(item => item.id && !('externalId' in item)));
  if (hasAutomaticSlack) {
    const account = accounts.find(item => item.service === slackId);
    assert.ok(account?.active && account.userName === data.login, 'Expected an active employee Slack account');
    assert.ok(account.attributes.some(field => field.value === profile.mail), 'Slack should return the employee email');
  }
  const employee = product(page, '내 인사 정보');
  await employee.getByText(name, { exact: true }).waitFor();
  await employee.getByText(profile.mail, { exact: true }).waitFor();
  for (const value of [profile.displayName, profile.title, profile.department, profile.businessCategory]) {
    if (value) assert.ok((await employee.innerText()).includes(value));
  }
  await employee.getByText('AD 계정 식별자').click();
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'], { origin });
  await page.bringToFront();
  for (const [label, value] of [
    ['SID', ad.sid], ['Object GUID', ad.guid], ['Consistency GUID', ad.consistencyGuid],
  ]) {
    // A freshly initialized account usually has the same value in both GUID rows.
    const row = employee.locator('.tool-account-id').filter({ has: page.getByText(label, { exact: true }) });
    await row.getByText(value, { exact: true }).waitFor();
    await page.evaluate(() => navigator.clipboard.writeText(''));
    await row.getByRole('button', { name: label + ' 복사', exact: true }).click();
    await page.waitForFunction(async expected => (await navigator.clipboard.readText()) === expected, value);
  }
  await page.getByRole('heading', { name: '내 서비스 계정' }).waitFor();
  for (const account of accounts) {
    const row = product(page, account.name);
    await row.getByText(account.id, { exact: true }).waitFor();
    await row.getByRole('button', { name: account.directory + ' 사용자 ID 복사' }).waitFor();
    for (const field of account.attributes) assert.ok((await row.innerText()).includes(field.value));
  }
  for (const width of [320, 375, 390]) {
    await page.setViewportSize({ width, height: 760 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
      'AD and SCIM IDs should wrap at ' + width + 'px');
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

async function verifyAccount(page: Page, name: string) {
  const email = name + '@example.org';
  const account = page.getByRole('button', { name: /^내 계정:/ });
  const settings = page.getByRole('link', { name: '개인 설정', exact: true });
  const [accountBox, settingsBox] = await Promise.all([account.boundingBox(), settings.boundingBox()]);
  assert.ok(accountBox && settingsBox && accountBox.x < 80 && accountBox.y >= settingsBox.y + settingsBox.height - 1);
  await account.click();
  const menu = page.getByRole('menu', { name: '내 계정' });
  await menu.getByText(email, { exact: true }).waitFor();
  await menu.getByRole('menuitem', { name: '로그아웃' }).waitFor();
  await page.keyboard.press('Escape');
  await menu.waitFor({ state: 'hidden' });
  await page.goto(origin + '/settings');
  await product(page, '내 인사 정보').getByText(email, { exact: true }).waitFor();
  await page.getByRole('heading', { name: '내 프로필', exact: true }).waitFor();
  assert.equal(await page.locator('a[href="/my-teams"]').count(), 0);
  for (const title of ['로그인 연동', '실험 기능']) await page.getByText(title, { exact: true }).first().waitFor();
  await page.getByTestId('user-settings-menu').click();
  const signOut = page.getByTestId('sign-out');
  await signOut.waitFor();
  await page.keyboard.press('Escape');
  await signOut.waitFor({ state: 'hidden' });
  await page.goto(origin + '/grouper');
  await page.getByRole('heading', { name: '업무 도구', exact: true }).waitFor();
  // Only a sole reviewer can decide their own request.
  const data = await refresh(page);
  const reviewerCount = (ids: string[]) => ids.filter(id => ids.length === 1 || id !== name).length;
  const policies = requests();
  for (const app of data.applications) {
    await product(page, data.titles[app.group]).waitFor();
  }
  for (const item of [...data.applications, ...data.permissions]) {
    const ids = policies[item.group].approvers;
    assert.equal(item.approvers.length, reviewerCount(ids), item.group);
    assert.equal(item.approvers.includes(data.employee), ids.length === 1 && ids[0] === name, item.group);
  }
  for (const item of products()) {
    if (!item.approvers) continue;
    const seat = data.products.find(row => row.id === item.id);
    const count = reviewerCount(item.approvers);
    assert.equal(seat?.approvers?.length, count, item.id);
    assert.equal(seat?.canRequest, count > 0, item.id);
  }
}

async function verifyColleague(page: Page, name: string) {
  const target = name === 'bob' ? 'hana.lee' : 'bob';
  const person = profileReferences().people.find(user => user.login === target);
  assert.ok(person);
  const pending = page.waitForResponse(r => r.url() === origin + '/api/groups/profile?login=' + target);
  await page.goto(origin + '/catalog/default/user/' + target);
  const response = await pending;
  assert.equal(response.status(), 200);
  assert.equal(response.headers()['cache-control'], 'no-store');
  const body = await response.json();
  assert.deepEqual(Object.keys(body).sort(), ['accounts', 'directory', 'employee', 'login', 'profile']);
  assert.deepEqual(Object.keys(body.directory).sort(), ['department', 'division', 'team']);
  const fields = ['displayName', 'mail', 'title', 'department', 'businessCategory', 'objectSid', 'objectGUID', 'mS-DS-ConsistencyGuid'];
  assert.ok(Object.keys(body.profile).every(key => fields.includes(key)));
  assert.equal(body.login, target);
  assert.equal(body.profile.objectSid, person.sid);
  assert.equal(body.profile.objectGUID, person.guid);
  assert.equal(body.profile['mS-DS-ConsistencyGuid'], person.consistencyGuid);
  const employee = product(page, '직원 인사 정보');
  await employee.getByRole('link', { name: person.mail }).waitFor();
  await employee.getByText(person.displayName, { exact: true }).waitFor();
  await employee.locator('a[href*="/catalog/default/group/employees"]').waitFor();
  await employee.getByText('AD 계정 식별자').click();
  await employee.getByText(person.sid, { exact: true }).waitFor();
  assert.ok(Array.isArray(body.accounts));
  assert.equal(body.accounts.length, person.accounts.length);
  for (const account of body.accounts) {
    assert.deepEqual(Object.keys(account).sort(), ['directory', 'id', 'name', 'service']);
    assert.ok(person.accounts.some(item => item.service === account.service && item.id === account.id));
    await product(page, account.name).getByText(account.id, { exact: true }).waitFor();
  }
  assert.equal(await page.getByRole('heading', { name: '내 업무 권한' }).count(), 0);
  await page.setViewportSize({ width: 360, height: 760 });
  assert.ok(await employee.evaluate(node => node.scrollWidth <= node.clientWidth + 1));
  await page.setViewportSize({ width: 1280, height: 800 });
}

async function verifyAuthExtensions(page: Page) {
  await page.goto(origin + '/visualizer/tree');
  for (const name of ['oauth-request', 'fetch', 'scm-integrations']) {
    await page.getByText('api:app/' + name, { exact: true }).waitFor();
  }
  assert.deepEqual(await page.getByText(/^api:app\/.*-auth$/).allTextContents(), ['api:app/sso-auth']);
}

// Grouper's session keeps SSO available. Signing out must not automatically start OIDC again.
async function verifySignOut(page: Page) {
  const other = await page.context().newPage();
  await other.goto(origin + '/my-teams');
  await product(other, '내 인사 정보').waitFor();
  assert.match(new URL(other.url()).pathname, /^\/settings(?:\/general)?\/?$/);
  await page.bringToFront();
  const starts: string[] = [];
  page.on('request', request => {
    if (new URL(request.url()).pathname === '/api/auth/oidc/start') starts.push('start');
  });
  const loggedOut = (tab: Page) => tab.getByText('직원 포털에서 로그아웃했습니다.', { exact: true }).waitFor();
  await page.getByRole('button', { name: /^내 계정:/ }).click();
  // A full origin store must not interrupt Backstage's sign-out sequence after the API succeeds.
  await page.evaluate(() => {
    const save = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (this === localStorage && this.getItem(key) === null) throw new DOMException('Storage full', 'QuotaExceededError');
      return save.call(this, key, value);
    };
  });
  await page.getByRole('menuitem', { name: '로그아웃' }).click();
  await Promise.all([loggedOut(page), loggedOut(other)]);
  await other.close();
  await page.reload();
  await loggedOut(page);
  const fresh = await page.context().newPage();
  await fresh.goto(origin + '/grouper');
  await loggedOut(fresh);
  await fresh.close();
  assert.equal(starts.length, 0);
  const status = await page.evaluate(async () => (await fetch('/api/auth/oidc/refresh?optional&env=production', {
    headers: { 'X-Requested-With': 'XMLHttpRequest' },
  })).status);
  assert.equal(status, 401);
  await page.getByRole('button', { name: '다시 로그인' }).click();
  await page.getByRole('button', { name: /^내 계정:/ }).waitFor();
  assert.equal(starts.length, 1);
  await page.goto(origin + '/settings');
  await page.getByTestId('user-settings-menu').click();
  await page.getByTestId('sign-out').click();
  await loggedOut(page);
  assert.equal(starts.length, 1);
}

async function verifyKeycloakAccess(page: Page, user: string) {
  await page.goto(origin + '/catalog/default/api/keycloak-admin/definition');
  const scalar = page.frameLocator('iframe');
  await scalar.getByRole('heading', { name: 'Keycloak Admin REST API', exact: true }).first().waitFor();
  // Use Scalar's normal sign-in and return only the status to the test.
  const status = await scalar.locator('body').evaluate(async () => {
    const frame: Window & { sendTestRequest?(request: Request): Promise<Response> } = window;
    if (!frame.sendTestRequest) throw new Error('Missing Backstage Scalar request handler');
    const request = new Request('https://sso-admin.poc.localhost:8443/admin/realms/world/users/count');
    return (await frame.sendTestRequest(request)).status;
  });
  assert.equal(status, user === 'admin' ? 200 : 403, 'Keycloak Admin API access for ' + user);
}

async function main() {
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
    await verifyKeycloakAccess(apis, name);
    for (const [id, title] of [
      ['scim', 'SCIM 2.0 — API Commons profile'], ['scim-chatgpt', 'SCIM 2.0 — API Commons profile'],
      ['scim-slack', 'SCIM 2.0 — API Commons profile'], ['scim-figma', 'SCIM 2.0 — API Commons profile'],
      ['grouper-ws', 'Grouper Web Services'], ['grouper-portal', '업무 도구 신청·승인 API'],
    ]) {
      await apis.goto(origin + '/catalog/default/api/' + id + '/definition');
      await apis.frameLocator('iframe').getByRole('heading', { name: title, exact: true }).first().waitFor();
    }
    const scalar = apis.frameLocator('iframe');
    // Scalar renders operations lazily after navigating to them.
    await scalar.getByText('내 프로필, 권한, 좌석과 승인함 조회', { exact: true }).first().click();
    await scalar.getByRole('button', { name: /Test Request.*get \/api\/groups/i }).first().click();
    const groupsResponse = apis.waitForResponse(r =>
      r.url().split('?')[0] === origin + '/api/api-test/grouper-portal/api/groups');
    await scalar.getByRole('button', { name: /^Send\b/i }).first().click();
    const proxied = await groupsResponse;
    assert.equal(proxied.status(), 200);
    const data: PortalData = await proxied.json();
    assert.ok(Array.isArray(data.memberships));
    await apis.close();
    await user.getByRole('button', { name: '내 계정: ' + data.employee, exact: true }).waitFor();
    const awsLink = await verifyCatalog(user, data);
    await verifyToolSearch(user, data);
    const nextTab = await user.context().newPage();
    await nextTab.goto(awsLink);
    await nextTab.getByRole('heading', { name: '업무 도구', exact: true }).waitFor();
    const aws = data.products.find(item => item.id === 'aws');
    assert.ok(aws);
    await product(nextTab, aws.name).waitFor();
    assert.equal(await nextTab.locator('main.tool-portal').getByRole('region').count(), 1,
      'The AWS catalog link must show only the AWS card');
    await nextTab.close();
    await verifyProfile(user, data, name);
    await verifyColleague(user, name);
    await verifyAuthExtensions(user);
    await verifySignOut(user);
    if (name !== 'bob') {
      const reviewer = await login(browser, 'bob');
      await verifyAccount(reviewer, 'bob');
    }
    const other = name === 'admin' ? 'alice' : 'admin';
    await verifyKeycloakAccess(await login(browser, other), other);
    console.log('Verified Backstage login and logout with SSO, settings, Catalog, Search, API docs and staff profiles');
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
