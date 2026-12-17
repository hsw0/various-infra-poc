import assert from 'node:assert/strict';
import type { Page, Browser, Locator } from 'playwright';
import { launchBrowser, reportError } from './browser.ts';
import { login, origin } from './backstage-login.ts';
import { trackAccount } from './portal-scim.ts';
import { licenseOperators, products, requests } from './permissions.ts';
import type { Approval, PortalData, PortalProduct, Seat, SeatChange, SeatSelection } from './portal-types.ts';
import {
  article, button, checkReviewer, decide, dialog, narrowLayout, open, product, refresh, request, submit, until,
} from './portal-ui.ts';

interface Person { page: Page; id: string; name: string; department?: string }
type Tool = ReturnType<typeof seatTool>;
type AccountCheck = ReturnType<typeof trackAccount>;
type Decision = 'approve' | 'reject' | 'cancel';

const flags = process.argv.slice(2);
const fresh = flags.includes('--fresh');
const args = flags.filter(arg => arg !== '--fresh');
const [applicant = 'minji.kim', target = 'all'] = args;
const colleague = applicant === 'hana.lee' ? 'minji.kim' : 'hana.lee';
const usage = 'node test/portal-seats.ts [minji.kim] [chatgpt|figma|figma-groups|aws|all|서비스ID] [--fresh]';
if (args.includes('--help') || args.includes('-h')) {
  console.log(usage);
  console.log('선택한 서비스에 현재 가입되어 있지 않고 대기 중인 신청도 없는 직원 계정으로 실행하세요.');
  console.log('서비스별 담당자가 승인하고 좌석 운영자가 배정합니다. figma는 두 번째 직원 ' + colleague + '와 빈 좌석 원장이 필요합니다.');
  console.log('figma-groups와 aws는 권한별 담당자가 승인합니다. figma-groups는 기존 좌석을 유지합니다.');
  console.log('추가 서비스는 카탈로그의 서비스 ID로 좌석과 권한을 함께 검사합니다.');
  console.log('--fresh는 선택한 디렉터리에 신청자의 계정이 없는지 먼저 확인합니다. 재실행할 때는 빼세요.');
  process.exit(0);
}
if (args.length > 2 || !/^[a-z][a-z0-9.-]*$/.test(applicant) ||
    !['figma-groups', 'all'].includes(target) && !products().some(item => item.id === target)) {
  console.error(usage);
  process.exit(2);
}

const permissionTarget = (service: string) => service === 'figma' ? 'figma-groups' : service;
const run = Date.now();
const selected = (service: string) => target === 'all' || target === service;
const tools = (page: Page) => open(page, '/grouper', '업무 도구');
const seatFor = (data: PortalData, service: string) => data.licenses.seats.find(row => row.service === service);
const visible = (scope: Page | Locator, text: string) => scope.getByText(text, { exact: true }).waitFor();
const propagation = 360000;
let running: string | undefined;

function configuredProduct(service: PortalProduct['id']) {
  const item = products().find(row => row.id === service);
  assert.ok(item, service + ' 서비스 설정을 확인하세요.');
  return item;
}

function seatTool(service: string) {
  const { group, name, seats, approvers, fulfillment } = configuredProduct(service);
  assert.ok(group && seats && approvers?.length, service + ' 좌석 설정을 확인하세요.');
  const approver = approvers.find(id => id !== applicant && (service !== 'figma' || id !== colleague));
  assert.ok(approver, name + '의 담당자와 다른 직원으로 신청하세요.');
  return { service, group, name, seats, approver, fulfillment };
}

function defaultSeat(tool: Tool, seat: Seat['seat']): Seat {
  const tier = tool.seats[seat];
  assert.ok(tier, tool.name + ' ' + seat + ' 좌석 설정을 확인하세요.');
  return { seat, cents: Math.round(tier.budget * 100) };
}

function permissionButton(service: string) {
  const tool = configuredProduct(service);
  return tool.name + (tool.fulfillment === 'manual' ? ' 팀 권한 선택' : ' 권한 선택');
}

function configuredPermissions(service: string) {
  if (!selected(permissionTarget(service))) return [];
  return Object.entries(requests())
    .filter(([, rule]) => rule.service === service)
    .map(([group, rule]) => {
      const approver = rule.approvers.find(id => id !== applicant);
      assert.ok(approver, group + '의 담당자와 다른 직원으로 신청하세요.');
      return { group, service, title: rule.title, description: rule.description, approver,
        operatorReviews: rule.approvers.includes(licenseOperators()[0]) };
    });
}
type Rule = ReturnType<typeof configuredPermissions>[number];

async function employee(browser: Browser, id: string, seats: Tool[], permissions: Rule[] = []): Promise<Person> {
  const page = await login(browser, id);
  const data = await refresh(page);
  assert.equal(data.login, id);
  for (const service of new Set([...seats, ...permissions].map(item => item.service))) {
    const expected = configuredProduct(service);
    const actual = data.products.find(item => item.id === service);
    assert.ok(actual, service + ' 서비스가 포털에 없습니다.');
    if (expected.approvers) {
      assert.equal(actual.canRequest, expected.approvers.some(reviewer => reviewer !== id),
        expected.name + ' 본인 외 승인자가 있어야 신청할 수 있습니다.');
    }
    for (const key of ['group', 'name', 'keywords', 'description', 'placeholder', 'seats', 'fulfillment'] as const) {
      assert.deepEqual(actual[key], expected[key], expected.name + ' ' + key);
    }
  }
  for (const tool of seats) {
    assert.ok(!seatFor(data, tool.service), id + '의 기존 ' + tool.name + ' 좌석을 확인하세요.');
    assert.ok(!data.licenses.history.some(row => row.group === tool.group && row.state === 'pending'),
      id + '의 ' + tool.name + ' 신청이 이미 대기 중입니다.');
    await visible(product(page, tool.name), '신청 가능');
    if (tool.fulfillment === 'groupBudget') assert.equal(data.provisioned?.includes(tool.group), false, id + ' ' + tool.name);
  }
  for (const { group, service, title, description } of permissions) {
    const item = data.permissions.find(row => row.group === group);
    assert.ok(item && item.service === service && item.title === title && item.description === description, group);
    assert.equal(data.titles[group], configuredProduct(service).name + ' · ' + title);
    assert.ok(data.available.includes(group) && !data.memberships.includes(group) &&
      data.provisioned?.includes(group) === false, id + '의 ' + group + ' 신청 및 보유 상태를 확인하세요.');
  }
  return { page, id, name: data.employee, department: data.profile.department };
}

// Match both inboxes by request ID before using any decision button.
async function review(reviewer: Page, person: Person, group: string, reason: string, decision: Decision,
  seat?: SeatSelection, excluded?: Page) {
  const { page, name } = person;
  const decisionReason = decision === 'reject' ? '현재 Dev 좌석으로 검토를 진행해 주세요.' : undefined;
  await open(page, '/my-requests', '내 신청');
  const row = article(page, reason);
  await visible(row, '승인 대기');
  const mine = (data: PortalData) => (seat ? data.licenses.history : data.history).find(item => item.reason === reason);
  const own = mine(await refresh(page));
  assert.ok(own?.id && own.group === group);
  const pending = (data: PortalData): Approval | undefined =>
    (seat ? data.licenses.approvals : data.approvals).find(item => item.id === own.id);
  await open(reviewer, '/approvals', '승인함');
  const inbox = await until(reviewer, data => !!pending(data), reason + ' 승인함', propagation);
  const item = pending(inbox);
  assert.ok(item);
  await checkReviewer(row, own, inbox.employee, 'pending');
  assert.equal(item.applicant, name);
  await article(reviewer, reason).getByText(person.id).waitFor();
  for (const entry of [own, item]) {
    assert.equal(entry.applicantLogin, person.id);
    if (person.department) assert.equal(entry.department, person.department);
    assert.equal(entry.decisionReason, undefined);
  }
  assert.equal(item.reason, reason);
  assert.equal(item.group, group);
  if (excluded) {
    // Check after the designated approver sees the request, before the decision removes it.
    assert.ok(!pending(await refresh(excluded)), group + ' 신청이 담당자가 아닌 좌석 운영자의 승인함에 표시됐습니다.');
    await article(excluded, reason).waitFor({ state: 'hidden' });
  }
  if (seat) {
    assert.ok('seat' in item && 'seat' in own);
    assert.equal(item.returnBatchFull, seat.seat === 'Return' ? false : undefined,
      group + ' 반납 승인 가능 상태를 확인하세요.');
    assert.equal(own.returnBatchFull, undefined);
    for (const key of ['seat', 'cents', 'old_seat', 'old_cents'] as const) {
      assert.equal(item[key] ?? null, seat[key], key);
      assert.equal(own[key] ?? null, seat[key], key);
    }
  }
  if (decision === 'cancel') {
    await button(row, '신청 취소').click();
    await submit(page, '신청 취소', 'cancel');
    await until(reviewer, data => !pending(data), reason + ' 승인함에서 제거', propagation);
  } else {
    await decide(reviewer, reason, decision, decisionReason);
  }
  await article(reviewer, reason).waitFor({ state: 'hidden' });
  const expected = { approve: seat ? 'approved' : 'complete', reject: 'rejected', cancel: 'cancelled' };
  const result = await until(page, data => mine(data)?.state === expected[decision], reason + ' 처리 결과', propagation);
  const processed = mine(result);
  assert.equal(processed?.decisionReason, decisionReason);
  if (decisionReason) await row.getByText(decisionReason).waitFor();
  await visible(row, { approve: '승인', reject: '반려', cancel: '취소' }[decision]);
  await checkReviewer(row, processed, inbox.employee, decision);
}

async function verifySeat({ page, id }: Person, tool: Tool, expected: Seat | null, reason?: string) {
  const matches = (seat?: string | null, cents?: number | null) => (seat ?? null) === (expected?.seat ?? null) &&
    (cents ?? null) === (expected?.cents ?? null);
  await until(page, data => {
    const row = seatFor(data, tool.service);
    if (!matches(row?.seat, row?.cents)) return false;
    return tool.fulfillment === 'groupBudget' ? data.provisioned?.includes(tool.group) === !!expected :
      !row?.action && matches(row?.old_seat, row?.old_cents);
  }, id + ' ' + tool.name + ' 반영', propagation);
  if (reason) await visible(article(page, reason), expected ? '사용 중' : '반납 완료');
  await tools(page);
  const card = product(page, tool.name);
  await visible(card, expected ? '사용 중' : '신청 가능');
  if (expected) {
    const amount = (expected.cents / 100).toLocaleString('en-US', {
      style: 'currency', currency: 'USD', minimumFractionDigits: expected.cents % 100 ? 2 : 0,
    });
    await visible(card, expected.seat + ' · 월 ' + amount);
  }
}

async function requestReturn(page: Page, tool: Tool, reason: string) {
  await button(product(page, tool.name), tool.name + ' 반납').click();
  await dialog(page).getByLabel('신청 사유').fill(reason);
  await submit(page, '반납 신청', 'request');
}

async function changeSeat(reviewer: Page, person: Person, tool: Tool, before: Seat | null, after: Seat | null,
  note: string, decision: Decision = 'approve') {
  const { page } = person;
  const reason = tool.name + ' · ' + note + ' ' + run;
  const previous = { old_seat: before?.seat ?? null, old_cents: before?.cents ?? null };
  const operation = !after ? '반납' : before ? '변경' : '신청';
  console.log(tool.name, operation, reason);
  if (!after) {
    await requestReturn(page, tool, reason);
  } else {
    await button(product(page, tool.name), tool.name + ' ' + operation).click();
    const form = dialog(page);
    const amount = form.getByLabel('월 예산 (USD)');
    if (Object.keys(tool.seats).length > 1) {
      const tier = tool.seats[after.seat];
      assert.ok(tier);
      await form.getByText(tier.label, { exact: true }).click();
      assert.equal(await amount.isEditable(), tool.fulfillment !== 'manual' || after.seat !== 'View');
      assert.equal(await amount.inputValue(), String(after.cents / 100));
      if (!before) await narrowLayout(page);
    } else {
      assert.equal(await amount.inputValue(), String((before ?? after).cents / 100));
      await form.getByLabel('신청 사유').fill(reason);
      if (before) assert.ok(await button(form, '신청하기').isDisabled(), '예산을 그대로 신청할 수 없습니다.');
      await amount.fill('21474836.48');
      assert.ok(await button(form, '신청하기').isDisabled(), '월 예산 상한을 초과했습니다.');
      await amount.fill(String(after.cents / 100));
    }
    await request(page, reason);
    if (!before) await page.setViewportSize({ width: 1280, height: 800 });
  }
  await review(reviewer, person, tool.group, reason, decision, {
    ...previous, ...(after || { seat: 'Return', cents: 0 }),
  });
  if (decision !== 'approve') {
    if (before) await visible(article(page, reason), '현재 상태 · ' + before.seat);
    await verifySeat(person, tool, before);
  }
  else if (tool.fulfillment === 'groupBudget') await verifySeat(person, tool, after, reason);
  else await visible(article(page, reason), !after ? '반납 처리 중' : before ? '변경 대기' : '배정 대기');
  return { person, reason, before, after, tool };
}

async function assign(operator: Page, batch: Awaited<ReturnType<typeof changeSeat>>[], last = false) {
  // Preview and apply operate on the entire Figma queue. Reject any unexpected row or amount.
  function check(rows: SeatChange[]) {
    assert.equal(rows.length, batch.length, '다른 직원의 변경 내역이 포함되어 있으면 배정할 수 없습니다.');
    for (const { person, before, after } of batch) {
      const row = rows.find(item => item.login === person.id);
      assert.ok(row, person.id);
      assert.equal(row.action, !after ? 'REMOVE' : before ? 'UPDATE' : 'ADD');
      if (row.action === 'REMOVE') assert.match(row.confirmationCode ?? '', /^[A-F0-9]{6}-[A-F0-9]{6}$/);
      else assert.equal(row.confirmationCode, undefined);
      assert.equal(row.old_seat ?? null, before?.seat ?? null);
      assert.equal(row.old_cents ?? null, before?.cents ?? null);
      assert.equal(row.seat ?? null, after?.seat ?? null);
      assert.equal(row.cents ?? null, after?.cents ?? null);
    }
  }
  await open(operator, '/seat-assignments', '좌석 배정');
  const { licenses } = await refresh(operator);
  check(licenses.changes);
  assert.equal(licenses.finalReturn, last, '전용 실습 환경에서 마지막 좌석을 확인하세요.');
  const preview = '배정 내역 검토';
  if (last) {
    assert.ok(await button(operator, preview).isDisabled());
    await operator.getByText(/마지막 좌석 반납 후/).click();
  }
  const plan = await submit(operator, preview, 'preview', operator);
  assert.ok(plan.id && plan.digest && plan.changes, 'Figma 변경표와 검증값이 필요합니다.');
  check(plan.changes);
  await visible(operator, 'Figma · 배정 전 최종 확인');
  for (const { person } of batch) await visible(operator, person.id);
  const result = await submit(operator, batch.length + '건 배정 확정', 'apply', operator);
  assert.equal(result.applied, batch.length);
  await visible(operator, '배정할 좌석이 없습니다');
  for (const { person, after, reason, tool } of batch) await verifySeat(person, tool, after, reason);
}

async function budgetAccess(tool: Tool, reviewer: Page, person: Person, checkAccount: AccountCheck,
  checkPermissions: () => Promise<void>) {
  const [first, second] = Object.keys(tool.seats);
  const initial = defaultSeat(tool, first);
  const revised = second ? defaultSeat(tool, second) :
    { ...initial, cents: initial.cents + (initial.cents + 1175 <= 2147483647 ? 1175 : -1175) };
  await checkAccount(person.page, 0);
  await changeSeat(reviewer, person, tool, null, initial, '분기 영업 실적을 검토합니다.');
  await checkAccount(person.page, 1);
  await changeSeat(reviewer, person, tool, initial, revised, '다음 분기 영업 계획 작성도 맡았습니다.');
  await checkAccount(person.page, 1);
  await checkPermissions();
  await changeSeat(reviewer, person, tool, revised, null, '영업 계획을 제출했습니다.');
  await checkAccount(person.page, 0);
  await changeSeat(reviewer, person, tool, null, initial, '확정 실적을 반영해 보고서를 수정합니다.');
  await checkAccount(person.page, 1);
  await changeSeat(reviewer, person, tool, initial, null, '최종 보고서를 공유했습니다.');
  await checkAccount(person.page, 0);
}

async function figmaSeats(figma: Tool, reviewer: Page, operator: Page, person: Person, partner: Person,
  checkTeams?: () => Promise<void>) {
  const dev = defaultSeat(figma, 'Dev');
  const full = defaultSeat(figma, 'Full');
  const view = defaultSeat(figma, 'View');
  assert.equal(view.cents, 0, 'View 좌석의 예산은 0입니다.');
  const change = (user: Person, before: Seat | null, after: Seat | null, note: string, decision?: Decision) =>
    changeSeat(reviewer, user, figma, before, after, note, decision);
  await assign(operator, [
    await change(person, null, dev, '결제 화면의 간격과 색상을 확인합니다.'),
    await change(partner, null, full, '결제 화면의 컴포넌트를 편집합니다.'),
  ]);
  // In the full run, exercise team permissions while the applicant has a paid Dev seat.
  await checkTeams?.();
  running = 'figma';
  await change(person, dev, full, '결제 화면 편집을 지원합니다.', 'reject');
  await change(person, dev, null, '담당자를 변경할 예정입니다.', 'cancel');
  // Keep the return form open while a different tab requests and receives a new seat.
  const stale = await person.page.context().newPage();
  await tools(stale);
  await button(product(stale, figma.name), figma.name + ' 반납').click();
  const reasonBeforeApproval = '변경 전 Dev 좌석 반납 ' + run;
  await dialog(stale).getByLabel('신청 사유').fill(reasonBeforeApproval);
  const approved = await change(person, dev, view, '구현이 끝나 검토만 필요합니다.');
  const [conflict] = await Promise.all([
    stale.waitForResponse(r => r.url() === origin + '/api/groups/request'),
    button(dialog(stale), '반납 신청').click(),
  ]);
  assert.equal(conflict.status(), 409);
  await dialog(stale).getByRole('alert').filter({ hasText: '상태가 바뀌었습니다' }).waitFor();
  assert.ok(await button(dialog(stale), '반납 신청').isDisabled());
  await stale.close();
  const current = await refresh(person.page);
  const pending = seatFor(current, figma.service);
  assert.equal(pending?.old_seat, dev.seat);
  assert.equal(pending?.seat, view.seat);
  assert.ok(!current.licenses.history.some(row => row.reason === reasonBeforeApproval));
  await assign(operator, [approved]);
  // The second return must stay pending while the first occupies the removal allowance.
  const first = await change(partner, full, null, '컴포넌트 작업을 마쳤습니다.');
  const reason = '최종 검토를 마쳤습니다. ' + run;
  await requestReturn(person.page, figma, reason);
  await open(reviewer, '/approvals', '승인함');
  await until(reviewer, data => data.licenses.approvals.some(row => row.reason === reason && row.returnBatchFull),
    'Figma 반납 순서 안내');
  const row = article(reviewer, reason);
  await row.getByText(/먼저 승인한 Figma 반납/).waitFor();
  assert.ok(await button(row, '승인').isDisabled());
  assert.ok(await button(row, '반려').isEnabled());
  await assign(operator, [first]);
  await review(reviewer, person, figma.group, reason, 'approve', {
    seat: 'Return', cents: 0, old_seat: view.seat, old_cents: view.cents,
  });
  await assign(operator, [{ person, before: view, after: null, reason, tool: figma }], true);
}

async function groupPermissions(browser: Browser, operator: Page, person: Person, rules: Rule[],
  checkAccount: AccountCheck, reviewers: Map<string, Page>) {
  const { service } = rules[0];
  running = permissionTarget(service);
  const { page } = person;
  const control = permissionButton(service);
  const { name, fulfillment } = configuredProduct(service);
  const summary = product(page, name);
  const initial = await refresh(page);
  const seatGroups = fulfillment === 'groupBudget' ? 1 : 0;
  const active = new Set<string>();
  await checkAccount(page, seatGroups, initial);
  async function choices() {
    await button(summary, control).click();
    for (const { title, group } of rules) {
      await visible(product(page, title), active.has(group) ? '사용 중' : '신청 가능');
    }
  }
  async function checkCard(pending?: string) {
    for (const { title, group } of rules) {
      const row = summary.getByRole('group', { name: title, exact: true });
      if (group === pending) await visible(row, '승인 대기');
      else if (active.has(group)) await visible(row, '사용 중');
      else await row.getByText('사용 중', { exact: true }).waitFor({ state: 'hidden' });
    }
  }

  async function change({ group, title, approver, operatorReviews }: Rule, action: 'request' | 'return' | 'renew') {
    await choices();
    const card = product(page, title);
    console.log(name, title, { request: '신청', return: '반납', renew: '재신청' }[action], run);
    if (action === 'return') {
      await button(card, title + ' 반납').click();
      await submit(page, '권한 반납', 'return');
      active.delete(group);
    } else {
      const reviewer = reviewers.get(approver) ?? await login(browser, approver);
      try {
        const owner = await refresh(reviewer);
        assert.equal(owner.login, approver);
        assert.ok(owner.managed.includes(group), title + ' 담당자의 결재 권한을 확인하세요.');
        const permission = initial.permissions.find(item => item.group === group);
        assert.ok(permission && permission.approvers.includes(owner.employee), title + ' 담당자 표시를 확인하세요.');
        if (permission.approvers.length === 1) {
          assert.ok(!owner.available.includes(group), title + ' 단독 승인자에게 신청이 열려 있습니다.');
        }
        await card.getByText(owner.employee).first().waitFor();
        const reason = title + (action === 'renew' ? ' 권한이 출시 후 점검에 다시 필요합니다. ' :
          service === 'figma' ? ' 자료를 결제 화면 검토에 사용합니다. ' : ' 권한으로 결제 서비스 출시를 준비합니다. ') + run;
        await button(card, title + ' 신청').click();
        await request(page, reason);
        await checkCard(group);
        await review(reviewer, person, group, reason, 'approve', undefined, operatorReviews ? undefined : operator);
      } finally {
        if (!reviewers.has(approver)) await reviewer.context().close();
      }
      active.add(group);
      await tools(page);
    }
    // Assert the whole set after every change, including permissions retained during a return.
    const updated = await until(page, data => rules.every(item =>
      data.memberships.includes(item.group) === active.has(item.group) &&
      data.available.includes(item.group) === !active.has(item.group) &&
      data.provisioned?.includes(item.group) === active.has(item.group)),
      name + ' SCIM ' + group, propagation);
    assert.equal(seatFor(updated, service)?.seat, seatFor(initial, service)?.seat, '권한 변경 후에도 좌석은 유지됩니다.');
    assert.equal(seatFor(updated, service)?.cents, seatFor(initial, service)?.cents, '권한 변경 후에도 예산은 유지됩니다.');
    await checkAccount(page, active.size + seatGroups, updated);
    await checkCard();
  }
  await open(operator, '/approvals', '승인함');
  for (const rule of rules) await change(rule, 'request');
  for (const rule of rules) await change(rule, 'return');
  // Budget services already exercise a zero-membership interval in budgetAccess.
  if (!seatGroups) {
    await change(rules[0], 'renew');
    await change(rules[0], 'return');
  }
  await choices();
  await page.keyboard.press('Escape');
  await dialog(page).waitFor({ state: 'hidden' });
}

async function main() {
  const [operatorId] = licenseOperators();
  assert.ok(operatorId && operatorId !== applicant && (!selected('figma') || operatorId !== colleague),
    '좌석 운영자와 다른 직원으로 신청하세요.');
  const services = products().filter(item => selected(item.id) || selected(permissionTarget(item.id)));
  const seats = services.filter(item => item.seats && selected(item.id)).map(item => seatTool(item.id));
  const figma = seats.find(tool => tool.service === 'figma');
  const permissions = services.flatMap(item => configuredPermissions(item.id));
  assert.ok(seats.length || permissions.length, '검사할 좌석이나 권한이 없습니다.');
  const accounts = new Map(services.filter(item => item.fulfillment !== 'manual' || fresh ||
    permissions.some(rule => rule.service === item.id)).map(item => [item.id, trackAccount(item.id, applicant, fresh)]));
  const browser = await launchBrowser();
  try {
    const operator = await login(browser, operatorId);
    const dashboard = await refresh(operator);
    assert.equal(dashboard.login, operatorId);
    assert.ok(dashboard.licenses.operator);
    for (const { group, title, operatorReviews } of permissions) {
      assert.equal(dashboard.managed.includes(group), operatorReviews, title + ' 결재 담당자가 설정과 다릅니다.');
    }
    if (figma) assert.equal(dashboard.licenses.changes.length, 0, 'Figma 배정 대기 건이 있습니다.');
    const person = await employee(browser, applicant, seats, permissions);
    const partner = figma && await employee(browser, colleague, [figma]);
    const reviewers = new Map([[operatorId, operator]]);
    const catalog = (await refresh(person.page)).products;
    for (const tool of seats) {
      const reviewer = reviewers.get(tool.approver) ?? await login(browser, tool.approver);
      const owner = await refresh(reviewer);
      assert.equal(owner.login, tool.approver);
      const item = catalog.find(row => row.id === tool.service);
      assert.ok(item?.approvers?.includes(owner.employee), tool.name + ' 좌석 담당자 표시를 확인하세요.');
      reviewers.set(tool.approver, reviewer);
    }
    const checkPermissions = async (service: string) => {
      const rules = permissions.filter(item => item.service === service);
      if (rules.length) await groupPermissions(browser, operator, person, rules, accounts.get(service)!, reviewers);
    };
    for (const tool of seats) {
      running = tool.service;
      const reviewer = reviewers.get(tool.approver)!;
      const checkGroups = () => checkPermissions(tool.service);
      if (tool.fulfillment === 'groupBudget') {
        await budgetAccess(tool, reviewer, person, accounts.get(tool.service)!, checkGroups);
      } else if (partner) await figmaSeats(tool, reviewer, operator, person, partner, checkGroups);
    }
    for (const { id } of services) {
      if (!seats.some(tool => tool.service === id)) await checkPermissions(id);
    }
    if (figma && fresh) await accounts.get('figma')!(person.page, 0);
    console.log('Verified portal request through return', target);
  } finally {
    await browser.close();
  }
}

main().catch((error: unknown) => {
  reportError(error);
  if (running) {
    const testSeats = running === 'figma' || (running === 'figma-groups' && target === 'all');
    const users = testSeats ? applicant + ', ' + colleague : applicant;
    console.error('내 신청에서 ' + users + '의 이번 실행(' + run + ') 내역만 확인하세요.');
    const service = running === 'figma-groups' ? 'figma' : running;
    if (Object.values(requests()).some(rule => rule.service === service) && selected(permissionTarget(service))) {
      console.error('권한 선택 화면에 표시된 담당자의 승인함에서 대기 건을 반려하세요.');
      console.error('승인된 권한은 직원의 ' + permissionButton(service) + '에서 하나씩 반납하세요.');
    }
    if (testSeats || products().some(tool => tool.id === running && tool.fulfillment === 'groupBudget')) {
      console.error('대기 신청은 취소하고 사용 중인 좌석은 반납 신청 후 서비스 담당자의 승인함에서 승인하세요.');
      if (testSeats) console.error('운영자의 좌석 배정에서 미반영 건을 먼저 확정하고 반납은 한 명씩 승인·배정하세요. 마지막 좌석은 확인란을 선택하세요.');
    }
    console.error('반납 반영 후 다시 실행하세요. node test/portal-seats.ts ' + applicant + ' ' + running);
  }
});
