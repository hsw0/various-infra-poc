const assert = require('node:assert/strict');
const { origin, login } = require('./backstage-login.cjs');
const { launchBrowser } = require('./browser.cjs');

const applicant = process.argv[2] || 'alice';
const group = process.argv[3] || 'access:VPN';
const decision = process.argv[4] || 'approve';
assert.ok(['approve', 'reject'].includes(decision));

async function failNextRefresh(page) {
  await page.route(origin + '/api/groups', route => route.fulfill({
    status: 502, json: { error: 'Test: group list is temporarily unavailable' },
  }), { times: 1 });
  return page.getByText('그룹 목록을 불러오지 못했습니다. 새로 고침을 눌러 주세요.', { exact: true });
}

async function waitNotification(page, id, action, title) {
  const inbox = await page.context().newPage();
  await inbox.goto(origin + '/notifications');
  await inbox.waitForFunction(async ({ id, action }) => {
    const session = await fetch('/api/auth/oidc/refresh?env=production', {
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    }).then(r => r.json());
    const response = await fetch('/api/notifications?limit=100', {
      headers: { Authorization: 'Bearer ' + session.backstageIdentity.token },
    });
    const result = await response.json();
    return result.notifications?.some(n => n.payload.scope === 'workflow:' + id + ':' + action);
  }, { id, action }, { timeout: 90000, polling: 2000 });
  await inbox.reload();
  await inbox.getByText(title + ' · ' + group, { exact: true }).first().waitFor();
  await inbox.close();
}

(async () => {
  const browser = await launchBrowser();
  try {
    const user = await login(browser, applicant);
    const reason = 'Backstage 그룹 가입 검증 ' + Date.now();
    await user.getByRole('heading', { name: /^승인 대기 \(\d+\)$/ }).waitFor();
    await user.setViewportSize({ width: 600, height: 800 });
    const selectBox = await user.getByLabel('그룹', { exact: true }).boundingBox();
    const reasonBox = await user.getByLabel('신청 사유').boundingBox();
    assert.ok(selectBox && reasonBox && reasonBox.y >= selectBox.y + selectBox.height);
    assert.ok(reasonBox.x >= 0 && reasonBox.x + reasonBox.width <= 601);
    await user.setViewportSize({ width: 1280, height: 800 });
    await user.getByLabel('그룹', { exact: true }).selectOption(group);
    await user.getByLabel('신청 사유').fill(reason);
    const requestError = await failNextRefresh(user);
    const submit = user.getByRole('button', { name: '가입 신청', exact: true });
    await submit.click();
    await requestError.waitFor();
    const accepted = user.getByText('가입 신청을 접수했습니다.', { exact: true });
    await accepted.waitFor();
    assert.ok(await submit.isDisabled());
    await user.getByRole('button', { name: '새로 고침' }).click();
    await requestError.waitFor({ state: 'hidden' });
    await accepted.waitFor();
    const bob = await login(browser, 'bob');
    const row = bob.locator('.grouper-approval').filter({ hasText: reason });
    const deadline = Date.now() + 360000;
    while (!(await row.isVisible()) && Date.now() < deadline) {
      await bob.getByRole('button', { name: '새로 고침' }).click();
      await new Promise(resolve => setTimeout(resolve, 3000));
    }
    const pending = bob.waitForResponse(r => r.url() === origin + '/api/groups');
    await bob.getByRole('button', { name: '새로 고침' }).click();
    const dashboard = await (await pending).json();
    assert.ok(dashboard.managed.includes(group));
    const item = dashboard.approvals.find(i => i.reason === reason && i.group === group);
    assert.ok(item);
    await waitNotification(bob, item.id, 'request', '가입 승인 요청');
    const own = user.waitForRequest(r => r.url() === origin + '/api/groups');
    await user.getByRole('button', { name: '새로 고침' }).click();
    const authorization = await (await own).headerValue('authorization');
    const denied = await user.evaluate(async ({ authorization, group, id }) => {
      const response = await fetch('/api/groups/approve', {
        method: 'POST', headers: { Authorization: authorization, 'Content-Type': 'application/json' },
        body: JSON.stringify({ group, id }),
      });
      return response.status;
    }, { authorization, group, id: item.id });
    assert.equal(denied, 403);
    const label = decision === 'approve' ? '승인' : '반려';
    const refreshError = await failNextRefresh(bob);
    await row.getByRole('button', { name: label, exact: true }).click();
    const success = bob.getByText('가입 신청을 ' + label + '했습니다.', { exact: true });
    await refreshError.waitFor();
    await success.waitFor();
    assert.ok(await row.getByRole('button', { name: '승인', exact: true }).isDisabled());
    assert.ok(await row.getByRole('button', { name: '반려', exact: true }).isDisabled());
    await bob.getByRole('button', { name: '새로 고침' }).click();
    await refreshError.waitFor({ state: 'hidden' });
    await row.waitFor({ state: 'hidden' });
    await success.waitFor();
    await waitNotification(user, item.id, decision === 'approve' ? 'approve' : 'disapprove', '가입 신청 ' + label);
    await user.getByRole('button', { name: '새로 고침' }).click();
    const history = user.locator('.grouper-panel').filter({ has: user.getByRole('heading', { name: '내 신청·결재 이력' }) });
    await history.getByRole('listitem').filter({ hasText: group }).filter({ hasText: label }).first().waitFor();
    const members = user.locator('.grouper-panel').filter({ has: user.getByRole('heading', { name: '내 소속 그룹' }) });
    const joined = members.getByRole('listitem').filter({ hasText: group });
    if (decision === 'reject') {
      assert.equal(await joined.count(), 0);
      console.log('Verified rejection, personal history and recipient notifications');
      return;
    }
    const until = Date.now() + 360000;
    while (!(await joined.isVisible()) && Date.now() < until) {
      await user.getByRole('button', { name: '새로 고침' }).click();
      await new Promise(resolve => setTimeout(resolve, 3000));
    }
    assert.ok(await joined.isVisible());
    console.log('Verified Backstage OIDC login, group request, approval and membership');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
