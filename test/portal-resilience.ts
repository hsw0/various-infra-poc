import assert from 'node:assert/strict';
import type { Page } from 'playwright';
import { login, origin } from './backstage-login.ts';
import { launchBrowser, reportError } from './browser.ts';
import type { PortalData, SeatChange } from './portal-types.ts';
import { article, button, dialog, isPortalList, open, product, refresh, submit } from './portal-ui.ts';

const figma = 'app:figma:users';
const chatgpt = 'app:chatgpt:users';
const aws = 'access:aws:Development';
const vpn = 'access:VPN';
const change = {
  id: '101', applicant: '김민지', applicantLogin: 'minji.kim', department: 'Data', time: Date.now(),
  group: figma, seat: 'View', cents: 0, old_seat: 'Dev', old_cents: 1500, reason: '시안 검토만 남았습니다.',
} as const;
const removal: SeatChange = {
  subjectId: '7cfdcc04-7848-420f-8420-ea1a08ad3dcc',
  confirmationCode: '12AC90-460BED',
  name: change.applicant, login: change.applicantLogin, action: 'REMOVE',
  old_seat: 'Dev', old_cents: 1500, seat: null, cents: null,
};
const data: PortalData = {
  subjectId: 'd6ad621d-b996-49bf-8d6f-7394cd90133e', login: 'bob', employee: 'Bob',
  profile: {}, directory: { division: [], department: [], team: ['데이터 플랫폼'] }, managed: [vpn], memberships: [], available: [],
  myServices: [],
  automaticServices: [],
  canReview: true, titles: { [aws]: 'AWS · 개발 환경 관리', [chatgpt]: 'ChatGPT Enterprise', [vpn]: '원격 접속' },
  products: [
    { id: 'chatgpt', group: chatgpt, fulfillment: 'groupBudget', name: 'ChatGPT Enterprise', keywords: [],
      description: '', placeholder: '', approvers: ['한지수'],
      seats: { Enterprise: { label: 'Enterprise', description: '', budget: 30 } } },
    { id: 'figma', group: figma, fulfillment: 'manual', name: 'Figma', keywords: [], description: '', placeholder: '', approvers: ['이하나'],
      seats: {
        Dev: { label: 'Dev · 개발', description: 'Dev Mode에서 디자인 사양을 확인합니다.', budget: 15 },
        View: { label: 'View · 보기', description: '댓글을 남깁니다.', budget: 0 },
      } },
    { id: 'aws', name: 'AWS', keywords: [], description: '', placeholder: '' },
  ],
  permissions: [{ group: aws, service: 'aws', title: '개발 환경 관리', description: '', approvers: ['이하나'] }],
  applications: [{ group: vpn, client: 'vpn', name: 'VPN', icon: 'lock', keywords: [],
    description: '사외에서 접속합니다.', placeholder: '', approvers: ['Bob'] }],
  history: [], approvals: [], appAccess: [], provisioned: [], retainedGroups: [],
  accounts: [], slack: { excluded: true },
  licenses: { operator: true, seats: [], history: [], approvals: [], changes: [], finalReturn: false },
};

// Install the mock before the first interaction. A portal write must never reach Grouper.
const writes: { action: string; body: unknown }[] = [];
let historyLimit = 0;
async function mockGroups(page: Page) {
  let failRead = false;
  await page.route(url => url.origin === origin && url.pathname.startsWith('/api/groups'), route => {
    const request = route.request();
    const url = new URL(request.url());
    const action = url.pathname.slice('/api/groups/'.length);
    if (request.method() === 'GET' && action === 'profile') {
      return route.fulfill({ status: 502, json: { error: '직원 정보를 불러오지 못했습니다.' } });
    }
    if (request.method() === 'GET' && !action) {
      historyLimit = Number(url.searchParams.get('historyLimit'));
      if (!failRead) return route.fulfill({ json: data });
      failRead = false;
      return route.fulfill({ status: 502, json: { error: '조회 실패' } });
    }
    if (request.method() !== 'POST') return route.abort();
    writes.push({ action, body: request.postDataJSON() });
    if (action === 'preview') return route.fulfill({ json: {
      ok: true, id: '9', digest: 'a'.repeat(64), changes: data.licenses.changes,
    } });
    if (action === 'approve') failRead = true;
    return route.fulfill({ status: 502, json: { error: '처리 결과를 확인할 수 없습니다.' } });
  });
}

async function searchAndFocus(page: Page) {
  await open(page, '/grouper', '업무 도구');
  const search = page.getByRole('searchbox', { name: '업무 도구 검색' });
  // A manager may be allowed to see an application without being eligible to request it.
  await search.fill('VPN');
  const managed = product(page, '원격 접속');
  await managed.getByText('신청 불가', { exact: true }).waitFor();
  assert.equal(await button(managed, '원격 접속 신청').count(), 0);
  const trigger = button(page, 'Figma 신청');
  for (const term of ['Dev Mode', '보기']) {
    await search.fill('검색 결과 없음');
    await trigger.waitFor({ state: 'hidden' });
    await search.fill(term);
    await trigger.waitFor();
    assert.equal(await product(page, 'AWS').count(), 0);
  }
  for (const width of [1366, 390, 375, 320]) {
    await page.setViewportSize({ width, height: 720 });
    await trigger.focus();
    await page.keyboard.press('Enter');
    await dialog(page).and(page.locator(':focus-within')).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), width + 'px');
    await page.keyboard.press('Escape');
    await dialog(page).waitFor({ state: 'hidden' });
    await trigger.and(page.locator(':focus')).waitFor();
  }
}

async function seatsAndHistory(page: Page) {
  const { licenses } = data;
  licenses.seats = [{ ...removal, service: 'figma', action: 'UPDATE', seat: 'View', cents: 0 }];
  licenses.history = Array.from({ length: 20 }, (_, i) => ({
    ...change, id: String(i), reason: '이전 신청 ' + i, time: i + 1, state: 'rejected',
  }));
  const decisionReason = '기존 좌석으로 작업해 주세요.';
  licenses.history[0].decisionReason = decisionReason;
  licenses.history[0].decidedBy = '한지수';
  licenses.history.push({ ...change, state: 'approved', decidedBy: '이하나' });
  const oldest = licenses.history.shift()!;
  data.historyHasMore = true;
  data.history = [{ ...change, group: aws, action: 'initiate', state: 'groupManager', applying: false,
    reason: '개발 서버', approvers: ['신서연', '한지수'] }];
  for (const [path, title, scope] of [
    ['/grouper', '업무 도구', product(page, 'Figma')],
    ['/my-requests', '내 신청', article(page, change.reason)],
  ] as const) {
    await open(page, path, title);
    await scope.getByText('현재 Dev · 월 $15', { exact: true }).waitFor();
    await scope.getByText('예정 View · 월 $0', { exact: true }).waitFor();
    await scope.getByText('변경 대기', { exact: true }).waitFor();
  }
  await article(page, '개발 서버').getByText('승인 대기').waitFor();
  const reviewers = article(page, '개발 서버').locator('.tool-reviewer');
  await reviewers.getByText('신서연, 한지수').waitFor();
  data.history[0].approvers = [];
  await refresh(page);
  await reviewers.getByText(/현재 승인할 수 있는 사람이 없습니다/).waitFor();
  await article(page, change.reason).locator('.tool-reviewer').getByText('이하나').waitFor();
  assert.equal(historyLimit, 20);
  assert.equal(await page.getByRole('article').count(), 21);
  assert.equal(await article(page, '이전 신청 0').count(), 0);
  licenses.history.unshift(oldest);
  data.historyHasMore = false;
  await button(page, '더 보기').click();
  await article(page, '이전 신청 0').getByText(decisionReason).waitFor();
  await article(page, '이전 신청 0').locator('.tool-reviewer').getByText('한지수').waitFor();
  assert.equal(historyLimit, 40);
  assert.equal(await page.getByRole('article').count(), 22);
  assert.equal(await button(page, '더 보기').count(), 0);
  await refresh(page);
  assert.equal(historyLimit, 40);
  // Client-side navigation keeps the shared store. Other pages should only request the first page.
  await page.locator('a[href="/grouper"]').first().click();
  await page.getByRole('heading', { name: '업무 도구', exact: true }).waitFor();
  licenses.history.shift();
  data.historyHasMore = true;
  await refresh(page);
  assert.equal(historyLimit, 20);
  await page.locator('a[href="/my-requests"]').first().click();
  await button(page, '더 보기').waitFor();
  licenses.history.unshift(oldest);
  data.historyHasMore = false;
  await button(page, '더 보기').click();
  await article(page, '이전 신청 0').getByText(decisionReason).waitFor();
  assert.equal(historyLimit, 40);
  // A change of employee within the same browser session resets the expanded history.
  const previous = data.subjectId;
  data.subjectId = '462229f1-2df3-4771-b201-38152eb5749a';
  data.history = [];
  licenses.history = [];
  await refresh(page);
  await page.getByText('아직 신청한 내역이 없습니다', { exact: true }).waitFor();
  assert.equal(historyLimit, 20);
  data.subjectId = previous;
  delete data.historyHasMore;
  licenses.seats = [{ ...removal, service: 'figma' }];
  licenses.history = [{ ...change, state: 'approved', seat: 'Return' }];
  await open(page, '/settings', '내 프로필');
  await page.getByRole('region', { name: '내 인사 정보' }).getByText('데이터 플랫폼', { exact: true }).waitFor();
  await page.getByText('반납 처리 중', { exact: true }).waitFor();
  await page.getByText('현재 Dev · 월 $15', { exact: true }).waitFor();
}

async function syncAndReturn(page: Page) {
  data.licenses.seats = [];
  data.licenses.history = [];
  data.memberships = [aws];
  for (const [applying, failed] of [[true, false], [false, false], [false, true]]) {
    data.provisioned = data.retainedGroups = failed ? null : [];
    data.history = [{ ...change, group: aws, action: 'initiate', state: 'complete', applying }];
    await open(page, '/grouper', '업무 도구');
    await button(page, 'AWS 권한 선택').click();
    await dialog(page).getByText(failed ? '반영 상태 확인 불가' : '반영 중', { exact: true }).waitFor();
    const giveBack = button(dialog(page), '개발 환경 관리 반납');
    if (applying) assert.equal(await giveBack.count(), 0);
    else assert.ok(await giveBack.isEnabled());
  }
  data.history = [];
  data.memberships = [];
  data.licenses.history = [{ ...change, group: chatgpt, old_seat: 'Enterprise', seat: 'Return', state: 'approved' }];
  data.retainedGroups = [chatgpt];
  const row = article(page, change.reason);
  for (const active of [false, true]) {
    data.accounts = [{ service: 'chatgpt', name: 'ChatGPT Enterprise', id: '1', directory: 'WorkOS', active, attributes: [] }];
    data.provisioned = active ? [chatgpt] : [];
    await open(page, '/my-requests', '내 신청');
    await row.getByText('반납 처리 중').waitFor();
  }
  data.provisioned = data.retainedGroups = [];
  await refresh(page);
  await row.getByText('반납 완료').waitFor();

  const unknown = page.getByRole('alert').filter({ hasText: '일부 권한의 반영 상태를 확인할 수 없습니다' });
  const empty = page.getByText('아직 부여된 업무 권한이 없습니다.', { exact: true });
  for (const outage of ['scim', 'ad']) {
    data.provisioned = data.retainedGroups = outage === 'scim' ? null : [];
    data.appAccess = outage === 'ad' ? null : [];
    await open(page, '/settings', '내 프로필');
    await unknown.waitFor();
    assert.equal(await empty.count(), 0);
  }
  data.memberships = data.provisioned = data.retainedGroups = [aws];
  await refresh(page);
  await page.getByText('AWS · 개발 환경 관리', { exact: true }).waitFor();
  assert.ok(await unknown.isVisible());
  data.memberships = data.provisioned = data.retainedGroups = data.appAccess = [];
  // A decision made in another tab should be visible when the employee returns to Settings.
  await Promise.all([
    page.waitForResponse(response => isPortalList(new URL(response.url()))),
    page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))),
  ]);
  await empty.waitFor();
  assert.equal(await unknown.count(), 0);
}

async function verifyCatalogFallback(page: Page) {
  await page.goto(origin + '/catalog/default/user/alice');
  await page.getByRole('alert').filter({ hasText: '직원 정보를 불러오지 못했습니다.' }).waitFor();
  await page.locator('a[href="mailto:alice@example.org"]').first().waitFor();
  await page.locator('a[href*="/catalog/default/group/employees"]').first().waitFor();
  assert.equal(await page.getByRole('heading', { name: '내 업무 권한' }).count(), 0);
}

async function decisions(page: Page) {
  const second = { ...change, id: '102', applicantLogin: 'minji2.kim', department: 'Design', state: 'pending' } as const;
  data.licenses.approvals = [{ ...change, state: 'pending' }, second];
  await open(page, '/approvals', '승인함');
  const twins = article(page, change.reason);
  await twins.getByText(/김민지.*minji\.kim.*Data/).waitFor();
  const row = twins.filter({ hasText: second.applicantLogin });
  const selected = /김민지.*minji2\.kim.*Design/;
  await row.getByText(selected).waitFor();
  await button(row, '승인').click();
  const modal = dialog(page);
  await modal.getByText(selected).waitFor();
  const approve = button(modal, '승인하기');
  const retry = button(modal, '다시 조회');
  for (const outcome of ['pending', 'transferred', 'committed']) {
    await approve.click();
    await retry.waitFor();
    assert.ok(await approve.isDisabled());
    if (outcome === 'transferred') data.licenses.approvals[1] = { ...second, department: 'Finance' };
    if (outcome === 'committed') data.licenses.approvals.pop();
    await retry.click();
    await retry.waitFor({ state: 'hidden' });
    if (outcome === 'pending') assert.ok(await approve.isEnabled());
    if (outcome === 'transferred') {
      await modal.waitFor({ state: 'hidden' });
      await page.getByRole('status').filter({ hasText: '창을 닫았습니다' }).waitFor();
      await button(row, '승인').click();
      await modal.getByText(/김민지.*minji2\.kim.*Finance/).waitFor();
    }
  }
  await modal.waitFor({ state: 'hidden' });
  await page.getByRole('status').filter({ hasText: '창을 닫았습니다' }).waitFor();
  assert.equal(await row.count(), 0);
  assert.equal(await twins.count(), 1);
  const attempt = { action: 'approve', body: { group: figma, id: second.id } };
  assert.deepEqual(writes, [attempt, attempt, attempt]);
}

async function lastSeat(page: Page) {
  const before = writes.length;
  data.licenses.changes = [removal];
  data.licenses.finalReturn = true;
  await open(page, '/seat-assignments', '좌석 배정');
  const confirm = page.getByText(/마지막 좌석 반납 후/);
  const checkbox = page.getByRole('checkbox', { name: /마지막 좌석/ });
  await confirm.click();
  assert.ok(await checkbox.isChecked());
  // An identical seat was reassigned while the tab was open.
  data.licenses.changes = [{ ...removal, confirmationCode: '62E1AF-4D8260' }];
  await refresh(page);
  await page.getByRole('checkbox', { name: /마지막 좌석/, checked: false }).waitFor({ state: 'attached' });
  assert.ok(await button(page, '배정 내역 검토').isDisabled());
  await confirm.click();
  const next = '268a3da6-d337-4a78-8ef8-2c156c68590b';
  const confirmationCode = '534ADD-21C420';
  data.licenses.changes = [{ ...removal, subjectId: next, login: 'hana.lee', name: '이하나', confirmationCode }];
  await refresh(page);
  await page.getByText('hana.lee', { exact: true }).waitFor();
  assert.ok(!await checkbox.isChecked());
  assert.ok(await button(page, '배정 내역 검토').isDisabled());
  await confirm.click();
  await submit(page, '배정 내역 검토', 'preview', page);
  await button(page, '1건 배정 확정').waitFor();
  assert.deepEqual(writes.slice(before), [{ action: 'preview', body: {
    group: figma, confirmEmpty: true, expectedSubjectId: next, expectedSeat: 'Dev', expectedCents: 1500, confirmationCode,
  } }]);
}

async function main() {
  const browser = await launchBrowser();
  try {
    const page = await login(browser, process.argv[2] || 'bob');
    await mockGroups(page);
    await searchAndFocus(page);
    await seatsAndHistory(page);
    await syncAndReturn(page);
    await verifyCatalogFallback(page);
    await decisions(page);
    await lastSeat(page);
    console.log('Verified portal focus, seat states, history, delayed sync, approval recovery and final return with mocked groups');
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
