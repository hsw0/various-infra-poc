import React, { useRef, useState } from 'react';
import {
  Button, Callout, Card, Dialog, DialogBody, DialogFooter, FormGroup, InputGroup, Radio, TextArea,
} from '@blueprintjs/core';
import { Permissions, SeatSummary } from './catalog';
import { applicantName, budget, expectedSeat, permissionTitle, seatBudget, seatLabel, seatProduct,
  stillAvailable, titleFor } from './services.mjs';

const actions = {
  request: '신청하기', return: '반납 신청', approve: '승인하기', reject: '반려하기',
  cancel: '신청 취소',
};

export function SeatChange({ item }) {
  return <div className="tool-change">
    <span>{seatLabel(item.old_seat, item.old_cents)}</span>
    <span aria-label="변경 후">→</span>
    <strong>{seatLabel(item.seat, item.cents)}</strong>
  </div>;
}

function RequestForm({ data, dialog, submit, busy, disabled, close }) {
  const { product, group, record } = dialog;
  const returning = dialog.type === 'return';
  const license = seatProduct(data, group);
  const tiers = license?.seats ?? {};
  const roles = Object.keys(tiers);
  const approvers = license ? license.approvers :
    [...data.permissions, ...data.applications].find(item => item.group === group)?.approvers;
  const [seat, setSeat] = useState(returning ? 'Return' : record?.seat || roles[0]);
  const [value, setValue] = useState(String(record?.cents != null ? record.cents / 100 : tiers[seat]?.budget || 0));
  const [reason, setReason] = useState('');
  const { fixed, amount } = seatBudget(license, seat, value);
  const unchanged = license && seat === record?.seat && amount === record.cents;
  const required = !returning || !!license;
  const invalid = disabled || (required && !reason.trim()) || amount == null || unchanged;
  const confirm = returning && !license ? '권한 반납' : actions[dialog.type];
  function send(e) {
    e.preventDefault();
    if (invalid) return;
    const body = { group, reason: reason.trim(), ...(license && { seat, cents: amount, ...expectedSeat(record) }) };
    submit(returning && !license ? 'return' : 'request', body);
  }
  return <form onSubmit={send}>
    <DialogBody>
      <div className="tool-requester"><span>신청자</span><strong>{data.employee}</strong></div>
      {required && approvers?.length > 0 &&
        <div className="tool-requester"><span>승인 담당자</span><strong>{approvers.join(', ')}</strong></div>}
      {record?.seat && <div className="tool-requester"><span>좌석과 예산</span>
        <strong><SeatSummary product={license} record={record} /></strong></div>}
      {returning ?
        <Callout intent="warning" icon="info-sign">
          {license ? '승인 후 좌석을 반납합니다. 다시 사용하려면 새로 신청해야 합니다.'
            : product?.id === 'aws' ? '선택한 권한만 반납합니다. IAM Identity Center 사용자 정보와 나머지 권한은 유지됩니다.'
            : product?.fulfillment === 'manual' ? '이 팀의 권한만 반납합니다. ' + product.name + ' 좌석과 다른 팀 권한은 유지됩니다.'
            : product?.seats ? '선택한 권한만 반납합니다. 좌석과 월 예산, 다른 권한은 유지됩니다.'
            : product?.id ? '선택한 권한만 반납합니다. 다른 권한은 그대로 유지됩니다.'
            : '이 도구의 접근 권한을 반납합니다. 다시 사용하려면 새로 신청해야 합니다.'}
        </Callout> :
        <>
          {roles.length > 1 && <fieldset className="tool-tiers">
            <legend>어떤 작업을 하시나요?</legend>
            {roles.map(key => (
              <Radio key={key} name="tier" value={key} checked={seat === key} className={seat === key ? 'selected' : ''}
                onChange={() => {
                  setSeat(key);
                  setValue(String(key === record?.seat ? record.cents / 100 : tiers[key].budget));
                }}>
                <strong>{tiers[key].label}</strong>
                <small>{tiers[key].description}</small>
              </Radio>
            ))}
          </fieldset>}
          {license && <FormGroup label="월 예산 (USD)" labelFor="monthly-budget"
            helperText={amount == null ? '0부터 21,474,836.47까지 소수점 두 자리로 입력하세요.' :
              unchanged ? '변경할 좌석이나 예산을 선택해 주세요.' :
              fixed ? '보기 전용 좌석의 월 예산은 0달러로 고정됩니다.' :
              '이 좌석을 한 달 동안 사용할 예산입니다. 실제 청구액과 다를 수 있습니다.'}
            intent={amount == null ? 'danger' : 'none'}>
            <InputGroup id="monthly-budget" inputMode="decimal" leftIcon="dollar" value={value}
              readOnly={fixed} maxLength={11} onChange={e => setValue(e.target.value)} />
          </FormGroup>}
        </>}
      {required && <FormGroup label="신청 사유" labelFor="tool-reason" helperText={reason.length + ' / 500'}>
        <TextArea id="tool-reason" fill rows={3} required maxLength={500} value={reason}
          placeholder={returning ? '예) 프로젝트를 마쳐 더 이상 사용하지 않습니다.' :
            product?.placeholder || '어떤 업무에 필요한지 알려 주세요.'}
          onChange={e => setReason(e.target.value)} />
      </FormGroup>}
      {!returning && <div className="tool-hint">
        {license?.fulfillment === 'manual' ? '승인 후 담당자가 좌석을 배정합니다.' :
          license ? '승인 후 회사 워크스페이스의 그룹에 반영됩니다.' :
          '담당자가 검토한 뒤 알림으로 결과를 안내합니다.'}
      </div>}
    </DialogBody>
    <DialogFooter actions={<>
      <Button disabled={busy} onClick={close}>닫기</Button>
      <Button type="submit" intent={returning ? 'danger' : 'primary'} loading={busy} disabled={invalid}>{confirm}</Button>
    </>} />
  </form>;
}

export function RequestDialog({ data, dialog, open, submit, busy, failure, error, refreshing, retry, mode, close }) {
  const { type, group, item } = dialog;
  const license = seatProduct(data, group);
  const heading = useRef();
  const [reason, setReason] = useState('');
  const stale = !error && !stillAvailable(data, dialog);
  const disabled = busy || refreshing || !!error || stale;
  const decision = ['approve', 'reject', 'cancel'].includes(type);
  const title = type === 'permissions' ? permissionTitle(dialog.product) :
    titleFor(data, group) +
    (type === 'return' ? ' 반납' : decision ? ' 신청 확인' : dialog.record?.seat ? ' 변경' : ' 신청');
  return (
    <Dialog isOpen title={<span ref={heading} tabIndex={-1}>{title}</span>} className={'tool-dialog ' + mode}
      onOpened={() => {
        if (!heading.current?.closest('[role="dialog"]')?.contains(document.activeElement)) heading.current?.focus();
      }} shouldReturnFocusOnClose={false} onClose={close}
      canEscapeKeyClose={!busy} canOutsideClickClose={!busy} isCloseButtonShown={!busy}>
      {error ? <Callout intent="warning" role="alert">
        <div className="tool-split">처리 결과를 확인할 수 없습니다. 최신 상태를 먼저 확인해 주세요.
          <Button loading={refreshing} disabled={busy} onClick={retry}>다시 조회</Button>
        </div>
      </Callout> : stale ? <Callout intent="warning" role="alert">
        상태가 바뀌었습니다. 창을 닫고 최신 내역을 확인해 주세요.
      </Callout> : failure && <Callout intent="danger" role="alert">{failure}</Callout>}
      {type === 'permissions' && <DialogBody><Permissions {...{ data, open, disabled, product: dialog.product }} /></DialogBody>}
      {(type === 'request' || type === 'return') && <RequestForm {...{ data, dialog, submit, busy, disabled, close }} />}
      {decision && <>
        <DialogBody>
          <p><strong>{applicantName(item)}</strong> · {titleFor(data, group)}</p>
          {license && <SeatChange item={item} />}
          <Card className="tool-reason">{item.reason}</Card>
          {type === 'approve' && license?.fulfillment === 'manual' && <Callout intent="primary">
            {data.licenses.operator
              ? '승인 후 좌석 배정 메뉴에서 변경 내역을 확인하고 배정을 확정해 주세요.'
              : '승인 후 좌석 배정 담당자가 변경 내역을 일괄 반영합니다.'}
          </Callout>}
          {type === 'approve' && license?.fulfillment === 'groupBudget' && item.seat !== 'Return' &&
            <p>월 예산 {budget(item.cents)}으로 승인합니다.</p>}
          {type === 'reject' && <FormGroup label="반려 사유" labelFor="decision-reason"
            helperText={'선택 사항입니다. 신청자에게 전달됩니다. ' + reason.length + ' / 500'}>
            <TextArea id="decision-reason" fill maxLength={500} rows={3} value={reason}
              placeholder="예) 접근이 필요한 프로젝트와 사용 기간을 적어 다시 신청해 주세요."
              onChange={event => setReason(event.target.value)} />
          </FormGroup>}
          {type === 'cancel' && <p>신청을 취소해도 현재 좌석과 예산은 유지됩니다.</p>}
        </DialogBody>
        <DialogFooter actions={<>
          <Button disabled={busy} onClick={close}>닫기</Button>
          <Button loading={busy} disabled={disabled} intent={type === 'approve' ? 'primary' : 'danger'}
            onClick={() => submit(type, { group, id: item.id,
              ...(type === 'reject' && reason.trim() && { decisionReason: reason.trim() }) })}>{actions[type]}</Button>
        </>} />
      </>}
    </Dialog>
  );
}
