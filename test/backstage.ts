import assert from 'node:assert/strict';
import type { Page } from 'playwright';
import { origin, login } from './backstage-login.ts';
import { launchBrowser, reportError } from './browser.ts';
import {
  article, button, checkReviewer, decide, dialog, isPortalList, narrowLayout, open, product, refresh, request, submit, until,
} from './portal-ui.ts';
import { application } from './permissions.ts';

async function failNextRefresh(page: Page) {
  await page.route(isPortalList, route => route.fulfill({
    status: 502, json: { error: 'Test: group list is temporarily unavailable' },
  }), { times: 1 });
  return page.getByText('최신 상태를 불러오지 못했습니다. 새로 고침 후 다시 확인해 주세요.', { exact: true });
}

async function waitNotification(page: Page, id: string, action: string, title: string) {
  const inbox = await page.context().newPage();
  try {
    await inbox.goto(origin + '/notifications');
    const deadline = Date.now() + 90_000;
    const scope = `workflow:${id}:${action}`;
    do {
      const delivered = await inbox.evaluate(async scope => {
        const sessionResponse = await fetch('/api/auth/oidc/refresh?env=production', {
          headers: { 'X-Requested-With': 'XMLHttpRequest' },
        });
        if (!sessionResponse.ok) return false;
        const session = await sessionResponse.json();
        const response = await fetch('/api/notifications?limit=100', {
          headers: { Authorization: 'Bearer ' + session.backstageIdentity.token },
        });
        if (!response.ok) return false;
        const result: { notifications?: { payload: { scope: string } }[] } = await response.json();
        return result.notifications?.some(n => n.payload.scope === scope) ?? false;
      }, scope);
      if (delivered) {
        await inbox.reload();
        await inbox.getByText(title, { exact: true }).first().waitFor();
        return;
      }
      await inbox.waitForTimeout(2_000);
    } while (Date.now() < deadline);
    throw new Error(`Timed out waiting for the notification ${scope}`);
  } finally {
    await inbox.close();
  }
}

async function main() {
  const args = process.argv.slice(2);
  const usage = 'node test/backstage.ts [USER] [GROUP|CLIENT] [approve|reject|return]';
  if (args.includes('--help') || args.includes('-h')) return console.log(usage);
  const [applicant = 'alice', input, decision = 'approve'] = args;
  assert.ok(args.length <= 3 && ['approve', 'reject', 'return'].includes(decision), usage);
  const tool = application(input);
  const { group, client } = tool;
  const browser = await launchBrowser();
  try {
    const user = await login(browser, applicant);
    const before = await refresh(user);
    assert.equal(before.login, applicant);
    assert.ok(before.myServices, 'Grouper service roles must be available');
    const app = before.applications.find(item => item.group === group);
    assert.ok(app && app.client === client && app.name === tool.name && app.icon === tool.icon &&
      app.description === tool.description, tool.title + ' 포털 설정을 확인하세요.');
    const url = tool.url ?? null;
    assert.equal(app.title, tool.title);
    assert.equal(app.url ?? null, url);
    assert.equal(before.titles[group], tool.title);
    const card = product(user, tool.title);
    await card.waitFor();
    if (decision === 'return') {
      assert.ok(before.memberships.includes(group), tool.title + ' 권한이 없습니다.');
      await button(card, tool.title + ' 반납').click();
      await submit(user, '권한 반납', 'return');
      const returned = await until(user, access => !access.memberships.includes(group) &&
        access.appAccess?.includes(group) === false, 'directory membership removal');
      assert.ok(returned.myServices);
      assert.equal(returned.myServices.some(service => service.id === client && service.member), false);
      await button(card, tool.title + ' 신청').waitFor();
      console.log('Verified return and removal from AD for', tool.title);
      return;
    }

    assert.ok(before.available.includes(group) && !before.memberships.includes(group),
      tool.title + ' 신청 자격과 대기 중인 신청을 확인하세요.');
    assert.equal(before.myServices.some(service => service.id === client && service.member), false);
    const reviewers = tool.approvers.filter(person => tool.approvers.length === 1 || person !== applicant);
    const approver = reviewers[0];
    assert.ok(approver, '승인 담당자가 필요합니다.');
    assert.equal(app.approvers.length, reviewers.length);
    const reason = app.placeholder.replace(/^예\)\s*/, '') + ' ' + Date.now();
    await button(card, tool.title + ' 신청').click();
    const reviewerLine = dialog(user).locator('.tool-requester').filter({ hasText: '승인 담당자' });
    await reviewerLine.getByText(app.approvers.join(', '), { exact: true }).waitFor();
    await narrowLayout(user);
    assert.ok(await button(dialog(user), '신청하기').isDisabled());
    const requestError = await failNextRefresh(user);
    await request(user, reason);
    await requestError.waitFor();
    assert.ok(await button(card, tool.title + ' 신청').isDisabled());
    await user.setViewportSize({ width: 1280, height: 800 });
    const personal = await until(user, data => data.history.some(item =>
      item.reason === reason && item.state === 'groupManager'), 'request ready for review');
    await requestError.waitFor({ state: 'hidden' });
    const own = personal.history.find(item => item.reason === reason);
    assert.ok(own);
    assert.equal(personal.approvals.some(item => item.id === own.id), approver === applicant);
    assert.deepEqual(own.approvers, app.approvers, '신청 창과 내 신청에 표시된 승인 담당자가 다릅니다.');
    assert.equal(personal.available.includes(group), false);
    assert.ok(personal.myServices);
    assert.equal(personal.myServices.some(service => service.id === client && service.member), false);

    const reviewer = await login(browser, approver);
    await open(reviewer, '/approvals', '승인함');
    const dashboard = await until(reviewer, data => data.approvals.some(item => item.id === own.id),
      'pending review');
    assert.equal(dashboard.login, approver);
    assert.ok(dashboard.managed.includes(group));
    assert.ok(app.approvers.includes(dashboard.employee), tool.title + ' 담당자 표시를 확인하세요.');
    const item = dashboard.approvals.find(entry => entry.id === own.id);
    assert.ok(item);
    assert.equal(item.reason, reason);
    assert.equal(item.group, group);
    await open(user, '/my-requests', '내 신청');
    await checkReviewer(article(user, reason), own, dashboard.employee, 'pending');
    await waitNotification(reviewer, item.id, 'request', '승인 요청 · ' + tool.title);

    const row = article(reviewer, reason);
    const refreshError = await failNextRefresh(reviewer);
    const decisionReason = decision === 'reject' ? '필요한 접근 범위와 기간을 적어 다시 신청해 주세요.' : undefined;
    await decide(reviewer, reason, decision, decisionReason);
    await refreshError.waitFor();
    assert.ok(await button(row, '승인').isDisabled());
    assert.ok(await button(row, '반려').isDisabled());
    await refresh(reviewer);
    await refreshError.waitFor({ state: 'hidden' });
    await row.waitFor({ state: 'hidden' });
    const approved = decision === 'approve';
    const label = approved ? '승인' : '반려';
    await waitNotification(user, item.id, approved ? 'approve' : 'disapprove', '신청 ' + label + ' · ' + tool.title);
    await open(user, '/my-requests', '내 신청');
    const result = article(user, reason);
    await result.getByText(label, { exact: true }).waitFor();
    if (decisionReason) await result.getByText(decisionReason).waitFor();
    const after = await until(user, data => data.memberships.includes(group) === approved &&
      data.appAccess?.includes(group) === approved, 'approved state in AD');
    assert.ok(after.myServices);
    assert.equal(after.myServices.some(service => service.id === client && service.member), approved);
    const processed = after.history.find(entry => entry.id === item.id);
    assert.equal(processed?.decisionReason, decisionReason);
    await checkReviewer(result, processed, dashboard.employee, approved ? 'approve' : 'reject');
    if (approved) {
      const entry = after.myServices.find(service => service.id === client);
      assert.ok(entry);
      assert.deepEqual([entry.name, entry.description, entry.icon, entry.url],
        [app.title, app.description, app.icon, app.url]);
      await open(user, '/my-services', '내 서비스');
      const service = product(user, tool.title);
      await service.getByText('그룹 멤버', { exact: true }).waitFor();
      await service.getByText(app.description, { exact: true }).waitFor();
      const serviceIcon = await service.locator('.tool-icon').innerHTML();
      const serviceLink = service.getByRole('link', { name: tool.title + ' 열기' });
      if (url) assert.equal(await serviceLink.getAttribute('href'), url);
      else assert.equal(await serviceLink.count(), 0);
      await service.getByRole('link', { name: '업무 도구에서 보기' }).click();
      await card.getByText(app.description, { exact: true }).waitFor();
      assert.equal(await card.locator('.tool-icon').innerHTML(), serviceIcon);
      const toolLink = card.getByRole('link', { name: tool.title + ' 열기' });
      if (url) assert.equal(await toolLink.getAttribute('href'), url);
      else assert.equal(await toolLink.count(), 0);
    } else {
      await open(user, '/grouper', '업무 도구');
      assert.equal(await card.getByRole('link', { name: /열기$/ }).count(), 0);
    }
    console.log('Verified Backstage mobile request, refresh recovery, notifications, history and AD', decision, group);
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
