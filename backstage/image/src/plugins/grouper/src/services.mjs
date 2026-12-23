export const seatProduct = (data, group) => data.products.find(product => product.seats && product.group === group);
export const permissionsFor = (data, product) => data.permissions.filter(item => item.service === product.id);
export const permissionTitle = product => product.name + (product.fulfillment === 'manual' ? ' 팀 권한 선택' : ' 권한 선택');
export const titleFor = (data, group) => data.titles[group] || seatProduct(data, group)?.name || '업무 권한';

export function matchesProduct(product, permissions, query) {
  const terms = [product.name, product.description, product.placeholder, ...product.keywords, ...(product.approvers || [])];
  for (const [code, seat] of Object.entries(product.seats || {})) terms.push(code, seat.label, seat.description);
  for (const item of permissions) terms.push(item.title, item.description, ...item.approvers);
  return terms.some(term => term?.toLowerCase().includes(query));
}

export function applicantName(item) {
  return [item.applicant, item.applicantLogin, item.department].filter(Boolean).join(' · ');
}

export function cents(value) {
  if (!/^(?:0|[1-9]\d{0,7})(?:\.\d{1,2})?$/.test(value)) return null;
  const [dollars, remainder = ''] = value.split('.');
  const amount = Number(dollars) * 100 + Number(remainder.padEnd(2, '0'));
  return amount > 2147483647 ? null : amount;
}

export function budget(amount) {
  return amount == null ? '미입력' : new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', minimumFractionDigits: amount % 100 ? 2 : 0,
  }).format(amount / 100);
}

export function seatLabel(seat, amount) {
  return seat && seat !== 'Return' ? seat + ' · 월 ' + budget(amount) : '좌석 없음';
}

export function seatControls(product, assigned) {
  const choices = Object.keys(product.seats);
  return choices.length === 1
    ? { fallback: choices[0] + ' 좌석', label: assigned ? '예산 변경' : '좌석 신청' }
    : { fallback: choices.join(' · '), label: assigned ? '좌석 변경' : '좌석 선택' };
}

export function seatBudget(product, seat, value) {
  const fixed = seat === 'Return' || (product?.fulfillment === 'manual' && seat === 'View');
  return { fixed, amount: fixed ? 0 : cents(value) };
}

export function seatDetails(product, record) {
  const manual = product?.fulfillment === 'manual';
  if (!record || (!manual && !record.seat)) return {};
  const seat = manual ? record.old_seat : record.seat;
  const amount = manual ? record.old_cents : record.cents;
  const changed = seat !== record.seat || amount !== record.cents;
  return {
    seat, current: seatLabel(seat, amount),
    planned: changed && record.action !== 'REVIEW' ? seatLabel(record.seat, record.cents) : undefined,
  };
}

export function expectedSeat(record) {
  return { expectedSeat: record?.seat ?? null, expectedCents: record?.cents ?? null };
}

export function lastReturn(licenses) {
  if (!licenses.finalReturn) return undefined;
  const row = licenses.changes.find(item => item.action === 'REMOVE');
  if (!row?.confirmationCode) return undefined;
  return {
    expectedSubjectId: row.subjectId, expectedSeat: row.old_seat, expectedCents: row.old_cents,
    confirmationCode: row.confirmationCode,
  };
}

export function pending(item) {
  return !['complete', 'approved', 'rejected', 'cancelled', 'exception'].includes(item.state);
}

function personalRequests(data) {
  return [...data.licenses.history, ...data.history.filter(item => item.action === 'initiate')];
}

export function employeeGroups(data) {
  const groups = new Set(data.products.filter(product => product.seats).map(product => product.group));
  for (const group of [...data.memberships, ...(data.retainedGroups ?? data.provisioned ?? []), ...(data.appAccess ?? [])]) {
    if (data.titles[group]) groups.add(group);
  }
  return [...groups];
}

export function refreshStats(data) {
  const mine = personalRequests(data);
  const count = mine.filter(pending).length;
  const syncing = count || mine.some(row => row.applying) ||
    employeeGroups(data).some(group => access(data, group).waiting);
  return { count, interval: syncing ? 20_000 : 120_000 };
}

export function history(data) {
  const open = [], complete = [], latest = new Map();
  for (const item of personalRequests(data).sort((a, b) => b.time - a.time)) {
    if (!latest.has(item.group)) latest.set(item.group, item);
    (pending(item) ? open : complete).push(item);
  }
  return { open, complete, latest };
}

export function access(data, group) {
  const product = seatProduct(data, group);
  const manual = product?.fulfillment === 'manual';
  const record = product && data.licenses.seats.find(row => row.service === product.id);
  const request = (product ? data.licenses.history : data.history).find(row =>
    row.group === group && (product || row.action === 'initiate') && (pending(row) || row.applying));
  const desired = product ? !!record?.seat : data.memberships.includes(group);
  const directory = product?.fulfillment === 'groupBudget' ? product.id :
    data.permissions.find(item => item.group === group)?.service;
  // An inactive SCIM account can still belong to the group until the removal is synced.
  const { retainedGroups = data.provisioned } = data;
  const downstream = directory ? retainedGroups : data.appAccess;
  const observed = manual ? !!record?.old_seat : downstream?.includes(group);
  const active = desired && !!(directory ? data.provisioned?.includes(group) : observed);
  const eligible = product ? product.canRequest !== false : data.available.includes(group);
  const canReturn = desired && !request && record?.action !== 'REVIEW' && (!product || eligible);
  const result = (label, intent, waiting = false, unassigned = false) =>
    ({ label, intent, waiting, unassigned, canRequest: unassigned && eligible, canReturn, desired, observed, record, product, active });
  if (request?.applying) return result('반영 중', 'primary', true);
  if (request) return result(request.seat === 'Return' ? '반납 승인 대기' : '승인 대기', 'warning', true);
  if (record?.action === 'REVIEW') return result('담당자 확인 필요', 'danger');
  if (observed == null || (directory && data.provisioned == null)) return result('반영 상태 확인 불가', 'warning');
  if (!desired && observed) return result('반납 처리 중', 'primary', true);
  if (manual && desired && (record.seat !== record.old_seat || record.cents !== record.old_cents)) {
    return result(record.old_seat ? '변경 대기' : '배정 대기', 'primary', true);
  }
  if (desired && !active && directory && (observed || data.accounts?.some(a => a.service === directory && a.active === false))) {
    return result('서비스 계정 비활성', 'warning');
  }
  if (desired && !active) return result('반영 중', 'primary', true);
  if (active) return result('사용 중', 'success');
  return result(eligible ? '신청 가능' : '신청 불가', 'none', false, true);
}

export function serviceAccess(data, id) {
  const application = data.applications.find(app => app.client === id);
  if (application) return access(data, application.group).active;
  const product = data.products.find(item => item.id === id);
  if (product) return Boolean((product.seats && access(data, product.group).active) ||
    permissionsFor(data, product).some(permission => access(data, permission.group).active));
  return Boolean(data.automaticServices?.some(service => service.id === id) &&
    data.accounts?.some(account => account.service === id && account.active === true));
}

// The response can be lost after a successful write. Check the refreshed list before offering a retry.
export function stillAvailable(data, { type, group, item, record }) {
  if (type === 'permissions') return true;
  if (type === 'cancel') return data.licenses.history.some(row => row.id === item.id && row.group === group && pending(row));
  if (type === 'approve' || type === 'reject') {
    const inbox = seatProduct(data, group) ? data.licenses.approvals : data.approvals;
    return inbox.some(row => row.id === item.id && row.group === group &&
      row.applicant === item.applicant && row.applicantLogin === item.applicantLogin &&
      row.department === item.department && (type === 'reject' || !row.returnBatchFull));
  }
  const state = access(data, group);
  if (record?.seat !== state.record?.seat || record?.cents !== state.record?.cents) return false;
  if (type === 'return') return state.canReturn;
  return state.canRequest || (!!state.product && state.canReturn && !state.waiting);
}

export function requestState(item) {
  if (item.state === 'approved' || item.state === 'complete') return ['승인', 'success'];
  if (item.state === 'rejected') return ['반려', 'danger'];
  if (item.state === 'cancelled') return ['취소', 'none'];
  if (item.state === 'exception') return ['처리 오류', 'danger'];
  return ['승인 대기', 'warning'];
}
