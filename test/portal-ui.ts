import assert from 'node:assert/strict';
import type { Locator, Page } from 'playwright';
import { origin } from './backstage-login.ts';
import type { OperationResult, PortalData, RequestSummary } from './portal-types.ts';

const button = (scope: Page | Locator, name: string) => scope.getByRole('button', { name, exact: true });
const article = (page: Page, reason: string) => page.getByRole('article').filter({ hasText: reason });
const dialog = (page: Page) => page.getByRole('dialog');
const product = (page: Page, name: string) => page.getByRole('region', { name, exact: true });
export const isPortalList = (url: URL) => url.origin === origin && url.pathname === '/api/groups';

async function open(page: Page, path: string, title: string) {
  await page.goto(origin + path);
  await page.getByRole('heading', { name: title, exact: true }).waitFor();
}

async function refresh(page: Page): Promise<PortalData> {
  const [response] = await Promise.all([
    page.waitForResponse(r => isPortalList(new URL(r.url())) && r.request().method() === 'GET'),
    button(page, '새로 고침').click(),
  ]);
  assert.equal(response.status(), 200, 'Read employee access');
  return response.json();
}

async function until(page: Page, predicate: (snapshot: PortalData) => boolean,
  description: string, timeout = 180000) {
  const deadline = Date.now() + timeout;
  do {
    const snapshot = await refresh(page);
    if (predicate(snapshot)) return snapshot;
    await page.waitForTimeout(3000);
  } while (Date.now() < deadline);
  throw new Error('Timed out waiting for ' + description);
}

async function submit(page: Page, name: string, action: string, scope: Page | Locator = dialog(page)) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + '/api/groups/' + action),
    button(scope, name).click(),
  ]);
  const data: OperationResult = await response.json();
  assert.equal(response.status(), 200, action + ' ' + (data.error || ''));
  assert.ok(data.ok);
  await dialog(page).waitFor({ state: 'hidden' });
  return data;
}

async function request(page: Page, reason: string) {
  await dialog(page).getByLabel('신청 사유').fill(reason);
  await submit(page, '신청하기', 'request');
  await page.getByText('신청을 접수했습니다. 내 신청에서 진행 상황을 확인하세요.', { exact: true }).waitFor();
}

async function checkReviewer(row: Locator, item: RequestSummary | undefined, name: string,
  stage: 'pending' | 'approve' | 'reject' | 'cancel') {
  assert.ok(item, '내 신청에서 해당 신청을 찾을 수 없습니다.');
  const line = row.locator('.tool-reviewer');
  if (stage === 'pending') assert.ok(item.approvers?.includes(name), '승인 담당자 목록에서 ' + name + ' 계정을 찾을 수 없습니다.');
  else assert.equal(item.approvers, undefined);
  assert.equal(item.decidedBy, stage === 'approve' || stage === 'reject' ? name : undefined);
  if (stage === 'cancel') {
    assert.equal(await line.count(), 0, '취소한 신청에는 승인자가 없어야 합니다.');
    return;
  }
  const label = { pending: '승인 담당자', approve: '승인자', reject: '반려자' }[stage];
  await line.getByText(label, { exact: true }).waitFor();
  await line.getByText(item.approvers?.join(', ') ?? name, { exact: true }).waitFor();
}

async function decide(page: Page, reason: string, decision = 'approve', decisionReason?: string) {
  const row = article(page, reason);
  const label = decision === 'approve' ? '승인' : '반려';
  await button(row, label).click();
  await dialog(page).getByText(reason, { exact: true }).waitFor();
  if (decisionReason) {
    assert.equal(decision, 'reject');
    await dialog(page).getByLabel(/반려 사유/).fill(decisionReason);
  }
  await submit(page, label + '하기', decision);
  await page.getByText('신청을 ' + label + '했습니다.', { exact: true }).waitFor();
}

async function narrowLayout(page: Page) {
  await page.setViewportSize({ width: 390, height: 760 });
  await page.evaluate(() => document.fonts.ready);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
    'Mobile page must not scroll horizontally');
  const box = await dialog(page).boundingBox();
  assert.ok(box && box.x >= 0 && box.x + box.width <= 391 && box.y >= 0 && box.y + box.height <= 761,
    'The whole dialog including its actions must fit the mobile viewport');
}

export { article, button, checkReviewer, decide, dialog, narrowLayout, open, product, refresh, request, submit, until };
