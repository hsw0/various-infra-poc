import React, { useEffect, useRef, useState } from 'react';
import { RouterLink, configApiRef, useApi } from '@backstage/frontend-plugin-api';
import { Button, Callout, Classes, H1, Icon, NonIdealState, Spinner, Tag } from '@blueprintjs/core';
import { useTheme } from '@material-ui/core/styles';
import { usePortal, usePortalRefresh } from './client';
import { ToolCatalog } from './catalog';
import { RequestDialog } from './requests';
import { Approvals, Assignments, PersonalHistory } from './activity';
import { stillAvailable } from './services.mjs';
import './groups.css';

const pages = {
  tools: ['업무 도구', '필요한 서비스와 업무 권한을 신청하세요.', ToolCatalog],
  requests: ['내 신청', '신청한 내용과 승인 결과를 확인하세요.', PersonalHistory],
  approvals: ['승인함', '업무에 필요한 권한과 예산인지 확인한 후 결정하세요.', Approvals],
  assignments: ['좌석 배정', '승인된 Figma 좌석을 한 번에 배정하거나 반납합니다.', Assignments],
};
const messages = {
  request: '신청을 접수했습니다. 내 신청에서 진행 상황을 확인하세요.',
  approve: '신청을 승인했습니다.', reject: '신청을 반려했습니다.',
  cancel: '신청을 취소했습니다.', return: '권한을 반납했습니다. 반영까지 잠시 걸릴 수 있습니다.',
};
const links = { tools: '/grouper', history: '/my-requests', assignments: '/seat-assignments' };

export function Groups({ page }) {
  const { data, refreshing, updated, refresh, api, error, historyLimit, loadMore } = usePortal(page === 'requests');
  const company = useApi(configApiRef).getOptionalString('organization.name');
  const mode = useTheme().palette.type === 'dark' ? Classes.DARK : '';
  const [dialog, setDialog] = useState();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState();
  const [failure, setFailure] = useState('');
  const opener = useRef();
  const header = useRef();
  const [heading, intro, Content] = pages[page];
  const denied = data && ((page === 'assignments' && !data.licenses.operator) ||
    (page === 'approvals' && !data.canReview));
  const stats = usePortalRefresh(data, refresh, !!dialog || busy);
  const disabled = busy || !!error;
  useEffect(() => {
    if (busy || refreshing || error || !['approve', 'reject', 'cancel'].includes(dialog?.type)) return;
    if (!stillAvailable(data, dialog)) {
      setDialog(undefined);
      setFailure('');
      setNotice({ intent: 'primary', text: '신청 정보나 처리 상태가 바뀌어 창을 닫았습니다. 최신 목록을 확인해 주세요.' });
    }
  }, [busy, refreshing, error, data, dialog]);
  useEffect(() => {
    if (dialog || busy || !opener.current) return;
    const button = opener.current;
    opener.current = undefined;
    (button.isConnected && !button.disabled ? button : header.current)?.focus({ preventScroll: true });
  }, [dialog, busy]);

  function open(next) {
    setFailure('');
    setNotice(undefined);
    if (links[next.type]) {
      window.location.assign(links[next.type]);
      return;
    }
    if (!dialog) opener.current = document.activeElement;
    setDialog(next);
  }
  function close() {
    if (busy) return;
    setDialog(undefined);
    setFailure('');
  }
  async function submit(action, body, expected) {
    if (disabled) return;
    setBusy(true);
    setFailure('');
    setNotice(undefined);
    try {
      const result = await api('/' + action, body);
      setDialog(undefined);
      if (action === 'apply') {
        const missing = expected - result.applied;
        setNotice({ intent: missing ? 'warning' : 'success', text: result.applied + '건의 배정을 확인했습니다.' +
          (missing ? ' 남은 ' + missing + '건은 변경 내역을 다시 확인해 주세요.' : '') });
      } else if (action === 'preview') {
        if (!result.changes.length) setNotice({ intent: 'primary', text: '새로 반영할 변경이 없습니다.' });
      } else {
        setNotice({ intent: 'success', text: messages[action] });
      }
      await refresh(true);
      return result;
    } catch (e) {
      setFailure(e instanceof TypeError ? '연결이 끊겼습니다. 새로 고침 후 처리 결과를 확인하세요.' : e.message);
      await refresh(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className={'tool-portal ' + mode} lang="ko">
      <div className={'tool-wrap' + (page === 'tools' ? '' : ' tool-narrow')}>
        <header className="tool-header" ref={header} tabIndex={-1}>
          <div>
            <div className="tool-eyebrow">{company} <Icon icon="chevron-right" size={13} /> 직원 포털</div>
            <H1>{heading}</H1>
            <p>{page === 'tools' && data ? data.employee + '님, ' : ''}{intro}</p>
          </div>
          <div className="tool-actions">
            <Button icon="refresh" title={updated ? '마지막 확인 ' + updated.toLocaleTimeString('ko-KR') : '새로 고침'}
              aria-label="새로 고침" variant="minimal" onClick={() => refresh()} disabled={busy || refreshing} />
            <RouterLink href={page === 'tools' ? '/my-requests' : '/grouper'} className="tool-link">
              <Icon icon={page === 'tools' ? 'history' : 'applications'} />
              {page === 'tools' ? '내 신청' : '업무 도구'}
              {page === 'tools' && stats?.count > 0 && <Tag minimal round intent="primary">{stats.count}</Tag>}
            </RouterLink>
          </div>
        </header>
        <div aria-live="polite">
          {notice && <Callout intent={notice.intent} role="status">{notice.text}</Callout>}
          {error && !dialog && <Callout intent="warning" role="alert">{error}</Callout>}
          {failure && !dialog && <Callout intent="danger" role="alert">{failure}</Callout>}
        </div>
        {!data && !error && <div className="tool-loading" role="status"><Spinner size={28} />신청 정보를 불러오고 있습니다.</div>}
        {denied && <NonIdealState icon="lock" title="담당자 전용 메뉴입니다" description="본인의 신청과 권한은 내 신청에서 확인하세요." />}
        {data && !denied && <Content key={page} {...{ data, open, disabled, busy, submit, refreshing, historyLimit, loadMore }} />}
        <footer className="tool-footer">
          <Icon icon="info-sign" size={14} />
          <span>실습 환경입니다. 신청과 승인은 이곳에 저장되며 실제 서비스의 권한이나 요금은 바뀌지 않습니다.</span>
        </footer>
        {dialog && <RequestDialog key={dialog.type + dialog.group}
          {...{ dialog, open, submit, busy, close, mode, data, failure, error, refreshing }}
          retry={() => { setFailure(''); void refresh(); }} />}
      </div>
    </main>
  );
}
