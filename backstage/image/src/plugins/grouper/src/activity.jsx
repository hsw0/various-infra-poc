import React, { useEffect, useMemo, useState } from 'react';
import { Button, Callout, Card, Checkbox, H2, NonIdealState, Tag } from '@blueprintjs/core';
import { SeatSummary, State } from './catalog';
import { SeatChange } from './requests';
import { access, applicantName, budget, history, lastReturn, pending, requestState,
  seatProduct, titleFor } from './services.mjs';

const formatTime = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
});
const changes = { ADD: '배정', UPDATE: '변경', REMOVE: '반납', REVIEW: '확인 필요' };

function Request({ item, data, open, disabled, review, latest }) {
  const { group } = item;
  const product = seatProduct(data, group);
  const [label, intent] = requestState(item);
  const decision = type => open({ type, group, item });
  const state = latest && access(data, group);
  const showCurrent = latest && (['approved', 'complete'].includes(item.state) ||
    (item.old_seat && state.desired && ['rejected', 'cancelled'].includes(item.state)));
  const waitForBatch = review && item.seat === 'Return' && item.returnBatchFull;
  return (
    <Card className="tool-entry" role="article" aria-label={titleFor(data, group)}>
      <div className="tool-split">
        <div>
          <strong>{titleFor(data, group)}</strong>
          {item.seat === 'Return' && ' 반납'}
          {review && <div>{applicantName(item)}</div>}
          {item.time && <small>{formatTime.format(item.time)}</small>}
        </div>
        {!review && <Tag round minimal intent={intent}>{label}</Tag>}
      </div>
      {!review && pending(item) && <div className="tool-reviewer">
        <span>승인 담당자</span>
        <bdi>{item.approvers?.join(', ') || '현재 승인할 수 있는 사람이 없습니다. 운영팀에 문의하세요.'}</bdi>
      </div>}
      {!review && item.decidedBy && <div className="tool-reviewer">
        <span>{item.state === 'rejected' ? '반려자' : '승인자'}</span>
        <bdi>{item.decidedBy}</bdi>
      </div>}
      {item.seat && <SeatChange item={item} />}
      <p className="tool-reason">{item.reason}</p>
      {item.decisionReason && <Callout intent="warning" title="반려 사유">{item.decisionReason}</Callout>}
      {waitForBatch && <Callout intent="warning">
        {product?.fulfillment === 'groupBudget'
          ? '먼저 승인한 ' + product.name + ' 반납이 월 예산에 반영되면 이 신청을 승인할 수 있습니다.'
          : data.licenses.operator
          ? '좌석 배정에서 먼저 승인한 ' + product.name + ' 반납을 반영한 뒤 다시 승인해 주세요.'
          : '먼저 승인한 ' + product.name + ' 반납을 좌석 배정 담당자가 반영하면 이 신청을 승인할 수 있습니다.'}
      </Callout>}
      {review && <div className="tool-actions">
        <Button disabled={disabled} onClick={() => decision('reject')}>반려</Button>
        <Button disabled={disabled || waitForBatch} intent="primary" onClick={() => decision('approve')}>승인</Button>
      </div>}
      {!review && pending(item) && product && <div className="tool-actions">
        <Button disabled={disabled} variant="minimal" onClick={() => decision('cancel')}>신청 취소</Button>
      </div>}
      {showCurrent && <div className="tool-current">
        <SeatSummary product={product} record={state.record} inHistory />
        {item.seat === 'Return' && state.unassigned
          ? <Tag minimal>반납 완료</Tag> : <State state={state} />}
        {product?.fulfillment === 'manual' && state.waiting && <small>{item.seat === 'Return'
          ? '담당자가 반납을 반영하면 처리가 끝납니다.' : '담당자가 변경 내역을 확인하고 배정합니다.'}</small>}
        {product?.fulfillment === 'groupBudget' && state.waiting && <small>회사 워크스페이스에 반영하고 있습니다.</small>}
      </div>}
    </Card>
  );
}

export function PersonalHistory({ data, open, disabled, busy, refreshing, historyLimit, loadMore }) {
  const { open: waiting, complete, latest } = useMemo(() => history(data), [data]);
  const more = data.historyHasMore ?? complete.length > historyLimit;
  const visible = data.historyHasMore === undefined ? complete.slice(0, historyLimit) : complete;
  if (!waiting.length && !complete.length) return <NonIdealState icon="history" title="아직 신청한 내역이 없습니다"
    action={<Button intent="primary" onClick={() => open({ type: 'tools' })}>업무 도구 살펴보기</Button>} />;
  return [
    ['검토 중', waiting, false],
    ['처리 내역', visible, more],
  ].map(([title, rows, hasMore]) => rows.length > 0 && <section className="tool-section" key={title}>
    <H2>{title} <span>{rows.length}{hasMore && '+'}</span></H2>
    {rows.map(item => <Request key={item.id} latest={latest.get(item.group) === item}
      {...{ item, data, open, disabled }} />)}
    {hasMore && <Button disabled={busy || refreshing} onClick={loadMore}>더 보기</Button>}
  </section>);
}

function manualAssignments(data) {
  const products = data.products.filter(product => product.fulfillment === 'manual');
  const scopes = data.licenses.assignments ?? (products.length === 1 ? [{
    service: products[0].id, changes: data.licenses.changes, finalReturn: data.licenses.finalReturn,
  }] : []);
  return scopes.filter(scope => scope.changes.length).flatMap(scope => {
    const product = products.find(item => item.id === scope.service);
    return product ? [{ scope, product }] : [];
  });
}

export function Approvals({ data, open, disabled }) {
  const items = useMemo(() => [...data.licenses.approvals, ...data.approvals].sort((a, b) => a.time - b.time), [data]);
  const assignments = manualAssignments(data);
  const rows = assignments.flatMap(({ scope }) => scope.changes);
  const review = rows.filter(row => row.action === 'REVIEW').length;
  const ready = rows.length - review;
  return <>
    {data.licenses.operator && rows.length > 0 &&
      <Callout intent="primary" icon="id-number">
        <div className="tool-split">
          <span>{assignments.length === 1 ? assignments[0].product.name + ' 좌석' : '수동 좌석 배정'} · {[
            ready > 0 && '배정 대기 ' + ready + '건',
            review > 0 && '확인 필요 ' + review + '건',
          ].filter(Boolean).join(' · ')}</span>
          <Button onClick={() => open({ type: 'assignments' })} endIcon="arrow-right">좌석 배정</Button>
        </div>
      </Callout>}
    {items.length === 0 ?
      <NonIdealState icon="tick-circle" title="검토할 신청이 없습니다" description="새로 들어온 신청은 이곳에 표시됩니다." /> :
      <section className="tool-section">
        <H2>검토할 신청 <span>{items.length}</span></H2>
        {items.map(item => <Request review key={item.id} {...{ item, data, open, disabled }} />)}
      </section>}
  </>;
}

export function Assignments({ data, busy, disabled, submit }) {
  const assignments = manualAssignments(data);
  if (!assignments.length) return <NonIdealState icon="tick-circle" title="배정할 좌석이 없습니다"
    description="수동 배정 서비스의 좌석 신청을 승인하면 이곳에서 배정 전후의 차이를 확인할 수 있습니다." />;
  return assignments.map(({ scope, product }) =>
    <Assignment key={scope.service} {...{ scope, product, busy, disabled, submit }} />);
}

function Assignment({ scope, product, busy, disabled, submit }) {
  const [checked, setChecked] = useState();
  const [plan, setPlan] = useState();
  const rows = plan?.changes ?? scope.changes;
  const actionable = rows.filter(entry => entry.action !== 'REVIEW');
  const delta = actionable.reduce((total, entry) => total + (entry.cents || 0) - (entry.old_cents || 0), 0);
  const last = !plan && scope.finalReturn;
  const expected = lastReturn(scope);
  const confirmation = JSON.stringify(expected);
  const confirmed = !!expected && checked === confirmation;
  useEffect(() => { if (!confirmed) setChecked(undefined); }, [confirmed]);
  const preview = async () => {
    const result = await submit('preview', { group: product.group, confirmEmpty: confirmed, ...(confirmed && expected) });
    if (result?.changes?.length) setPlan(result);
    setChecked(undefined);
  };
  const apply = async () => {
    await submit('apply', { group: product.group, id: plan.id, digest: plan.digest }, actionable.length);
    setPlan(undefined);
  };
  return <section className="tool-section" aria-label={product.name + ' 좌석 배정'}>
    <div className="tool-split">
      <H2>{product.name} · {plan ? '배정 전 최종 확인' : '승인된 변경 내역'}</H2>
      <span>월 예산 변동 <strong>{delta > 0 && '+'}{budget(delta)}</strong></span>
    </div>
    <Card className="tool-list">
      {rows.map(row => <div key={row.subjectId} className="tool-row">
        <div className="tool-grow"><strong>{row.name}</strong><small>{row.login}</small></div>
        <SeatChange item={row} />
        <Tag minimal intent={row.action === 'REVIEW' || row.action === 'REMOVE' ? 'warning' : 'primary'}>
          {changes[row.action]}
        </Tag>
      </div>)}
    </Card>
    {actionable.length < rows.length && <Callout intent="warning">
      ‘확인 필요’ 항목은 배정에서 제외합니다. 관리 대상과 좌석 정보를 먼저 확인해 주세요.
    </Callout>}
    {last && <Checkbox checked={confirmed} disabled={disabled}
      onChange={e => setChecked(e.target.checked ? confirmation : undefined)}>
      마지막 좌석 반납 후 {product.name} 서비스를 사용하는 직원이 없음을 확인했습니다. 10분 안에 배정을 마쳐 주세요.
    </Checkbox>}
    {plan && <Callout intent="primary">
      아래 버튼을 누르면 위 목록의 {actionable.length}건만 반영합니다. 확인 중 좌석이 바뀐 직원은 다시 검토합니다.
    </Callout>}
    <div className="tool-actions">
      {plan && <Button disabled={busy} onClick={() => setPlan(undefined)}>돌아가기</Button>}
      <Button loading={busy} disabled={disabled || !actionable.length || (last && !confirmed)}
        intent="primary" onClick={plan ? apply : preview}>
        {plan ? actionable.length + '건 배정 확정' : '배정 내역 검토'}
      </Button>
    </div>
  </section>;
}
