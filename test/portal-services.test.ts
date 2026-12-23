import assert from 'node:assert/strict';
import test from 'node:test';
import type { PortalData, PortalPermission, PortalProduct } from './portal-types.ts';
import { recentHistory } from '../backstage/image/src/plugins/grouper-backend/src/history.ts';
import {
  access, applicantName, budget, cents, employeeGroups, expectedSeat, history, lastReturn, matchesProduct, pending,
  permissionTitle, permissionsFor, refreshStats, requestState, seatBudget, seatControls, seatDetails, seatLabel,
  seatProduct, serviceAccess, stillAvailable, titleFor,
} from '../backstage/image/src/plugins/grouper/src/services.mjs';

// Each scenario needs only the fields read by the service under test.
type Row<T, K extends keyof T> = Pick<T, K> & Partial<T>;
type SeatRequest = Row<PortalData['licenses']['history'][number], 'group' | 'state'>;
type Workflow = Row<PortalData['history'][number], 'group' | 'action' | 'state'>;
interface Scenario extends Pick<PortalData, 'memberships' | 'available' | 'appAccess' | 'provisioned' | 'retainedGroups'> {
  seats: Row<PortalData['licenses']['seats'][number], 'service'>[];
  requests: SeatRequest[];
  history: Workflow[];
  permissions: Row<PortalPermission, 'service' | 'group'>[];
  products: Pick<PortalProduct, 'id' | 'name' | 'group' | 'seats' | 'fulfillment' | 'canRequest'>[];
  accounts: Pick<NonNullable<PortalData['accounts']>[number], 'service' | 'active'>[];
}

const dev = 'access:aws:Development';
const prod = 'access:aws:Operations';
const brand = 'access:figma:Brand';
const vpn = 'access:VPN';
const chatgpt = 'app:chatgpt:users';
const figma = 'app:figma:users';
const tier = (label: string, budget: number) => ({ label, budget, description: '' });
const ai = { id: 'chatgpt', group: chatgpt, name: 'ChatGPT Enterprise', fulfillment: 'groupBudget',
  seats: { Enterprise: tier('Enterprise', 30) } } as const;
const design = { id: 'figma', group: figma, name: 'Figma', fulfillment: 'manual',
  seats: { View: tier('보기', 0), Dev: tier('개발', 15) } } as const;
const paid = { service: 'figma', seat: 'Dev', cents: 1500 } as const;
const assigned = { ...paid, old_seat: 'Dev', old_cents: 1500 };

function portal({
  seats = [], requests = [], memberships = [], available = [dev, prod, vpn], history = [],
  appAccess = [], provisioned = [], retainedGroups, products = [ai, design], accounts,
  permissions = [{ service: 'aws', group: dev }, { service: 'aws', group: prod }, { service: 'figma', group: brand }],
}: Partial<Scenario> = {}) {
  return {
    memberships, available, history, appAccess, provisioned, retainedGroups, products, accounts, permissions,
    titles: { [dev]: '개발 환경 관리', [vpn]: '사내망 원격 접속' },
    licenses: { seats, history: requests },
  };
}

test('USD input preserves cents through the signed integer limit', () => {
  for (const [value, expected] of [
    ['0', 0], ['0.01', 1], ['0.29', 29], ['15.1', 1510], ['21474836.47', 2147483647],
  ] as const) assert.equal(cents(value), expected, value);
  for (const value of ['', ' ', '01', '-1', '+2', '2.', '.1', '1.001', '1e2', '1,000', '21474836.48']) {
    assert.equal(cents(value), null, value);
  }
  assert.equal(budget(null), '미입력');
  assert.equal(budget(2147483647), '$21,474,836.47');
  assert.equal(seatLabel('View', 0), 'View · 월 $0');
  assert.equal(seatLabel('Dev', 1510), 'Dev · 월 $15.10');
  assert.equal(seatLabel('Return', 0), '좌석 없음');
});

test('ChatGPT access follows WorkOS independently of the internal budget ledger', () => {
  const seat = { service: 'chatgpt', seat: 'Enterprise', cents: 3000, action: 'ADD' } as const;
  const waiting = portal({ seats: [seat], appAccess: [chatgpt] });
  assert.equal(access(waiting, chatgpt).label, '반영 중');
  const active = portal({ seats: [seat], provisioned: [chatgpt] });
  assert.equal(access(active, chatgpt).active, true);
  assert.equal(access(active, chatgpt).label, '사용 중');
  assert.equal(access(portal({ provisioned: [chatgpt] }), chatgpt).label, '반납 처리 중');
  assert.equal(access(portal({ provisioned: null }), chatgpt).label, '반영 상태 확인 불가');
  assert.equal(access(portal(), chatgpt).label, '신청 가능');
});

test('service links follow actual access across applications, seats and automatic accounts', () => {
  const applications = [{ client: 'vpn', group: vpn }];
  const products = [ai, design, { id: 'aws', name: 'AWS' }];
  const automaticServices = [{ id: 'team-wiki' }, { id: 'staff-chat' }];
  const seat = { service: 'chatgpt', seat: 'Enterprise' } as const;
  const waiting = {
    ...portal({ products, memberships: [vpn], seats: [seat],
      accounts: [{ service: 'team-wiki', active: false }, { service: 'aws', active: true }] }),
    applications, automaticServices,
  };
  const active = {
    ...portal({ products, memberships: [vpn, prod], seats: [seat], appAccess: [vpn],
      provisioned: [chatgpt, prod], accounts: [{ service: 'team-wiki', active: true }, { service: 'unassigned', active: true }] }),
    applications, automaticServices,
  };
  for (const id of ['vpn', 'chatgpt', 'aws', 'team-wiki']) {
    assert.equal(serviceAccess(waiting, id), false, id);
    assert.equal(serviceAccess(active, id), true, id);
  }
  assert.equal(serviceAccess(active, 'staff-chat'), false);
  assert.equal(serviceAccess(active, 'unassigned'), false);
  assert.equal(serviceAccess({ ...active, accounts: null }, 'team-wiki'), false);
});

const forecast = { id: 'test-forecast', group: 'app:test-forecast:users', name: '매출 예측', fulfillment: 'groupBudget',
  seats: { View: tier('실적 보기', 5), Planner2: tier('매출 예측', 35) } } as const;

test('catalog seat options determine the controls and only the manual View seat has a fixed zero budget', () => {
  assert.deepEqual(seatControls(ai, false), { label: '좌석 신청', fallback: 'Enterprise 좌석' });
  assert.equal(seatControls(ai, true).label, '예산 변경');
  assert.deepEqual(seatControls(forecast, false), { label: '좌석 선택', fallback: 'View · Planner2' });
  assert.equal(seatControls(forecast, true).label, '좌석 변경');
  assert.deepEqual(seatBudget(forecast, 'View', '8.25'), { amount: 825, fixed: false });
  assert.deepEqual(seatBudget(design, 'View', '8.25'), { amount: 0, fixed: true });
  assert.deepEqual(seatBudget(forecast, 'Return', '30'), { amount: 0, fixed: true });
});

test('an additional budget service tracks its own group, seat changes and permissions independently', () => {
  const { group, id: service } = forecast;
  const role = 'access:test-forecast:Export';
  const record = { service, seat: 'Planner2', cents: 3500, old_seat: 'View', old_cents: 500 };
  const data = { ...portal({ products: [forecast, ai], seats: [record], memberships: [role], provisioned: [role],
    permissions: [{ group: role, service }] }), titles: { [role]: '실적 내보내기' } };
  assert.equal(titleFor(data, group), forecast.name);
  assert.deepEqual(employeeGroups(data), [group, chatgpt, role]);
  assert.equal(seatProduct(data, role), undefined);
  assert.equal(access(data, role).active, true);
  assert.equal(access(data, group).label, '반영 중');
  assert.equal(access(data, chatgpt).label, '신청 가능');
  data.provisioned = [group, role];
  assert.equal(access(data, group).active, true);
  assert.equal(seatDetails(forecast, record).current, 'Planner2 · 월 $35');
  assert.equal(seatDetails(forecast, record).planned, undefined);
  const item = { id: '1', group, seat: 'Return', state: 'pending' } as const;
  data.licenses.history.push(item);
  assert.equal(access(data, group).label, '반납 승인 대기');
  assert.equal(access(data, role).canReturn, true);
  const dialog = { type: 'cancel', item, group, record };
  assert.ok(stillAvailable(data, dialog));
  assert.ok(!stillAvailable(data, { ...dialog, group: chatgpt }));
  data.licenses.history.length = 0;
  data.licenses.seats.length = 0;
  assert.equal(access(data, group).label, '반납 처리 중');
  data.provisioned = [role];
  assert.equal(access(data, group).canRequest, true);
  assert.equal(access(data, role).active, true);
});

test('Figma approval, assignment, update, return and manual review are distinct', () => {
  for (const [record, label, waiting] of [
    [paid, '배정 대기', true],
    [assigned, '사용 중', false],
    [{ ...assigned, cents: 1525 }, '변경 대기', true],
    [{ ...assigned, seat: 'View', cents: 0 }, '변경 대기', true],
    [{ service: 'figma', old_seat: 'Dev', old_cents: 1500 }, '반납 처리 중', true],
    [{ ...assigned, action: 'REVIEW' }, '담당자 확인 필요', false],
  ] as const) {
    const state = access(portal({ seats: [record], provisioned: null }), figma);
    assert.equal(state.label, label);
    assert.equal(state.waiting, waiting, label);
  }
});

test('Figma shows the assigned seat until the operator applies the approved change', () => {
  const view = { ...assigned, seat: 'View', cents: 0 } as const;
  assert.equal(seatDetails(design, paid).current, '좌석 없음');
  assert.equal(seatDetails(design, paid).planned, 'Dev · 월 $15');
  assert.equal(seatDetails(design, assigned).planned, undefined);
  assert.equal(seatDetails(design, view).current, 'Dev · 월 $15');
  assert.equal(seatDetails(design, view).planned, 'View · 월 $0');
  assert.equal(seatDetails(design, { ...assigned, seat: null, cents: null }).planned, '좌석 없음');
  assert.equal(seatDetails(design, { ...view, action: 'REVIEW' }).planned, undefined);
  assert.deepEqual(expectedSeat(view), { expectedSeat: 'View', expectedCents: 0 });
  assert.deepEqual(expectedSeat(undefined), { expectedSeat: null, expectedCents: null });
  const dialog = { type: 'return', group: figma, record: assigned, item: undefined };
  assert.ok(stillAvailable(portal({ seats: [assigned] }), dialog));
  assert.ok(!stillAvailable(portal({ seats: [view] }), dialog));
  assert.ok(!stillAvailable(portal({ seats: [{ ...assigned, cents: 1600 }] }), dialog));
});

test('the last return follows the AD subject through renames and rejects a reused login', () => {
  const subjectId = '7ddaaf58-ec0c-4cce-9551-afafb4c401c0';
  const confirmationCode = '12AC90-460BED';
  const row = { subjectId, login: 'hana.kim', action: 'REMOVE', old_seat: 'Dev', old_cents: 1500, confirmationCode };
  const reviewed = lastReturn({ finalReturn: true, changes: [row] });
  assert.deepEqual(reviewed, { expectedSubjectId: subjectId, expectedSeat: 'Dev', expectedCents: 1500, confirmationCode });
  assert.deepEqual(lastReturn({ finalReturn: true, changes: [{ ...row, login: 'hana.park' }] }), reviewed);
  for (const change of [{ subjectId: '6100f95b-1cd3-44e0-983f-a148cbb9d419' }, { old_seat: 'Full' }, { old_cents: 1800 },
    { confirmationCode: '62E1AF-4D8260' }]) {
    assert.notDeepEqual(lastReturn({ finalReturn: true, changes: [{ ...row, ...change }] }), reviewed);
  }
  assert.equal(lastReturn({ finalReturn: false, changes: [row] }), undefined);
  assert.equal(lastReturn({ finalReturn: true, changes: [{ ...row, confirmationCode: undefined }] }), undefined);
  assert.equal(lastReturn({ finalReturn: true, changes: [] }), undefined);
});

test('only pending seat requests block changes and cancellation keeps the assigned seat', () => {
  const request: SeatRequest = { group: figma, state: 'pending', seat: 'Return' };
  const state = (row: SeatRequest) => access(portal({ seats: [assigned], requests: [row] }), figma);
  assert.equal(state(request).label, '반납 승인 대기');
  assert.equal(state({ ...request, seat: 'Full' }).label, '승인 대기');
  for (const result of ['cancelled', 'rejected'] as const) {
    const current = state({ ...request, state: result });
    assert.equal(current.label, '사용 중');
    assert.equal(current.canReturn, true);
    assert.equal(current.active, true);
  }
});

test('IAM Identity Center tracks each permission separately and VPN reads AD', () => {
  const data = portal({ memberships: [prod, vpn], available: [dev], provisioned: [dev, prod], appAccess: [vpn] });
  assert.equal(access(data, dev).label, '반납 처리 중');
  assert.equal(access(data, prod).label, '사용 중');
  assert.equal(access(data, vpn).label, '사용 중');
  data.provisioned = [prod];
  data.appAccess = null;
  assert.equal(access(data, dev).label, '신청 가능');
  assert.equal(access(data, vpn).label, '반영 상태 확인 불가');
  assert.equal(access(portal({ available: [] }), vpn).label, '신청 불가');
});

test('unavailable grants and seats do not disable other permissions', () => {
  const data = portal({ products: [{ ...design, canRequest: false }], available: [prod] });
  assert.equal(access(data, figma).label, '신청 불가');
  assert.equal(access(data, dev).label, '신청 불가');
  assert.equal(access(data, prod).label, '신청 가능');
  assert.equal(access({ ...data, memberships: [dev], provisioned: [dev] }, dev).active, true);
});

test('an additional directory has independent permissions and uses the configured service name', () => {
  const group = 'access:test-forecast:Export';
  const grant = { service: forecast.id, group } as const;
  const data = portal({ permissions: [grant], memberships: [group], provisioned: [group] });
  assert.equal(permissionTitle(forecast), '매출 예측 권한 선택');
  assert.deepEqual(permissionsFor(data, forecast), [grant]);
  assert.equal(access(data, group).active, true);
  assert.equal(access(data, dev).active, false);
});

test('inactive accounts do not block returns or change a Figma seat', () => {
  const data = portal({
    seats: [assigned, { service: 'chatgpt', seat: 'Enterprise', cents: 3000 }],
    memberships: [brand, dev],
    accounts: ['figma', 'aws', 'chatgpt'].map(service => ({ service, active: false })),
  });
  for (const group of [dev, brand, chatgpt]) {
    const state = access(data, group);
    assert.equal(state.label, '서비스 계정 비활성');
    assert.equal(state.desired, true);
    assert.equal(state.waiting, false);
    assert.equal(state.active, false);
    assert.ok(state.canReturn);
  }
  assert.equal(access(data, figma).label, '사용 중');
});

test('inactive SCIM membership is not usable and removal is not complete until it disappears', () => {
  const retainedGroups = [chatgpt, dev];
  assert.equal(seatDetails(ai, { seat: null, old_seat: 'Enterprise' }).current, undefined);
  const disabled = portal({ retainedGroups, memberships: [dev], seats: [{ service: 'chatgpt', seat: 'Enterprise' }] });
  for (const group of retainedGroups) {
    assert.equal(access(disabled, group).active, false);
    assert.equal(access(disabled, group).label, '서비스 계정 비활성');
    const removing = access(portal({ retainedGroups }), group);
    assert.equal(removing.observed, true);
    assert.equal(removing.label, '반납 처리 중');
    assert.equal(removing.unassigned, false);
    assert.equal(removing.canRequest, false);
    assert.equal(access(portal({ retainedGroups: null }), group).label, '반영 상태 확인 불가');
    assert.equal(access(portal({ retainedGroups: [] }), group).canRequest, true);
    assert.equal(access(portal({ retainedGroups: [], available: [] }), group).unassigned, true);
  }
});

test('search finds the displayed seat options, examples and permission reviewers', () => {
  const product = {
    name: 'Figma', keywords: ['피그마'], placeholder: '주간 회의록을 정리합니다.',
    seats: { View: { label: 'View · 보기' }, Dev: { description: 'Dev Mode에서 사양을 확인합니다.' } },
  };
  const permissions = [{ title: '브랜드 디자인', approvers: ['김민지'] }];
  for (const term of ['보기', 'dev mode', '피그마', '주간 회의록', '브랜드', '김민지']) {
    assert.ok(matchesProduct(product, permissions, term), term);
  }
  assert.ok(!matchesProduct(product, permissions, '개발 환경 관리'));
});

test('permissions from the catalog are independent of seats and other services', () => {
  const extra = { service: 'aws', group: 'access:aws:Analytics', title: '분석 환경 조회' } as const;
  const data = portal({ seats: [assigned], available: [brand, extra.group] });
  data.permissions.push(extra);
  assert.equal(permissionsFor(data, { id: 'aws' }).at(-1), extra);
  assert.deepEqual(permissionsFor(data, { id: 'figma' }), [{ service: 'figma', group: brand }]);
  assert.equal(access(data, extra.group).label, '신청 가능');
  data.memberships = [extra.group, brand];
  data.provisioned = [extra.group];
  assert.equal(access(data, extra.group).active, true);
  assert.equal(access(data, brand).label, '반영 중');
  data.provisioned.push(brand);
  assert.equal(access(data, brand).active, true);
  data.memberships = [extra.group];
  assert.equal(access(data, brand).label, '반납 처리 중');
  assert.equal(access(data, figma).active, true);
  assert.equal(access(data, extra.group).active, true);
});

test('workflow approval waits for Grouper membership before IAM Identity Center propagation', () => {
  const request: Workflow = { group: dev, action: 'initiate', state: 'complete', applying: true };
  const data = portal({ history: [request], available: [prod] });
  assert.equal(pending(request), false);
  assert.equal(access(data, dev).label, '반영 중');
  assert.equal(access(data, dev).waiting, true);
  assert.equal(access(data, prod).label, '신청 가능');
  data.memberships = [dev];
  assert.equal(access(data, dev).canReturn, false);
  request.applying = false;
  assert.equal(access(data, dev).label, '반영 중');
  assert.equal(access(data, dev).canReturn, true);
  data.provisioned = [dev];
  assert.equal(access(data, dev).label, '사용 중');
  assert.equal(access(portal({ memberships: [vpn] }), vpn).canReturn, true);
});

test('a refreshed inbox only enables the same outstanding decision', () => {
  const item = { id: '1', group: figma, applicant: '김민지', applicantLogin: 'minji.kim', department: 'Data' };
  const other = { ...item, id: '2', applicantLogin: 'minji2.kim' };
  assert.equal(applicantName(item), '김민지 · minji.kim · Data');
  assert.notEqual(applicantName(other), applicantName(item));
  const dialog = { type: 'approve', group: figma, item, record: undefined };
  const data = { products: [design], licenses: { approvals: [other] } };
  assert.ok(!stillAvailable(data, dialog));
  data.licenses.approvals.push(item);
  assert.ok(stillAvailable(data, dialog));
  const full = { products: [design], licenses: { approvals: [{ ...item, returnBatchFull: true }] } };
  assert.ok(!stillAvailable(full, dialog));
  assert.ok(stillAvailable(full, { ...dialog, type: 'reject' }));
});

test('a refreshed seat or permission decision needs a new review if the applicant details changed', () => {
  for (const group of [figma, dev]) {
    const item = { id: '1', group, applicant: '김민지', applicantLogin: 'minji.kim', department: 'Data' };
    for (const type of ['approve', 'reject']) {
      const dialog = { type, group, item, record: undefined };
      for (const change of [{ applicant: '김민서' }, { applicantLogin: 'minseo.kim' },
        { department: 'Design' }, { department: undefined }]) {
        const approvals = [{ ...item, ...change }];
        const data = group === figma ? { products: [design], licenses: { approvals } } : { products: [], approvals };
        assert.ok(!stillAvailable(data, dialog));
      }
    }
  }
});

test('personal history merges requests in time order and omits decisions made for others', () => {
  const seat: SeatRequest = { group: chatgpt, state: 'approved', time: 2 };
  const old: Workflow = { group: dev, action: 'initiate', state: 'complete', time: 1 };
  const current: Workflow = { group: prod, action: 'initiate', state: 'groupManager', time: 3 };
  const data = portal({ requests: [seat], history: [old, { ...old, action: 'approve' }, current] });
  const { complete, open, latest } = history(data);
  assert.deepEqual(complete, [seat, old]);
  assert.deepEqual(open, [current]);
  assert.equal(latest.get(dev), old);
  assert.deepEqual(refreshStats(data), { count: 1, interval: 20_000 });
  assert.equal(refreshStats(portal()).interval, 120_000);
  assert.equal(refreshStats(portal({ seats: [paid] })).interval, 20_000);
  assert.equal(access(data, prod).label, '승인 대기');
  assert.equal(access(data, dev).label, '신청 가능');
  for (const [state, label] of Object.entries({
    complete: '승인', approved: '승인', rejected: '반려', cancelled: '취소', exception: '처리 오류',
  })) {
    assert.equal(pending({ state }), false, state);
    assert.equal(requestState({ state })[0], label);
  }
});

test('one history limit covers both services without hiding pending or applying requests', () => {
  const workflows = Array.from({ length: 21 }, (_, i) => ({ id: 'w' + i, time: 50 - 2 * i, state: 'complete' }));
  const seats = Array.from({ length: 21 }, (_, i) => ({ id: 's' + i, time: 49 - 2 * i, state: 'rejected' }));
  const pending = { id: 'pending', time: 1, state: 'pending' };
  const open = [{ id: 'review', time: 2, state: 'groupManager' },
    { id: 'applying', time: 3, state: 'complete', applying: true }];
  const first = recentHistory([...workflows, ...open], [...seats, pending], 20);
  assert.deepEqual(first.history, [...workflows.slice(0, 10), ...open]);
  assert.deepEqual(first.seatHistory, [...seats.slice(0, 10), pending]);
  assert.equal(first.historyHasMore, true);
  assert.equal(recentHistory(first.history, first.seatHistory, 20).historyHasMore, false);
  assert.deepEqual(recentHistory([{ ...workflows[0], time: 49 }], seats, 1).seatHistory, []);
});

test('older pages keep the newest item per group even with pending and repeated applications', () => {
  const requests: SeatRequest[] = Array.from({ length: 100 }, (_, time) => ({
    id: String(time), group: figma, state: 'approved', time,
  }));
  const pendingSeat: SeatRequest = { id: 'new', group: figma, state: 'pending', time: 101 };
  const result = history(portal({ requests: [...requests, pendingSeat] }));
  assert.deepEqual(result.open, [pendingSeat]);
  assert.equal(result.latest.get(figma), pendingSeat);
  assert.equal(result.complete.length, 100);
  assert.equal(result.complete[0].time, 99);
  assert.equal(result.complete[20].time, 79);
});
