import React, { useCallback, useEffect, useState } from 'react';
import { useApi } from '@backstage/frontend-plugin-api';
import { keycloakApi } from '@portal/plugin-app-module-keycloak';
import { Content } from '@backstage/core-components';
import { Button, Card, Classes, FormGroup, H2, H3, HTMLSelect, TextArea } from '@blueprintjs/core';
import { useTheme } from '@material-ui/core/styles';
import './groups.css';

export function Groups() {
  const auth = useApi(keycloakApi);
  const theme = useTheme();
  const [data, setData] = useState(null);
  const [group, setGroup] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState('');
  const actionsDisabled = busy || refreshing || Boolean(refreshError);
  const api = useCallback(async (path = '', body) => {
    const token = await auth.getAccessToken();
    const response = await fetch('/api/groups' + path, {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
    });
    if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Grouper 연결을 확인하세요.');
    const value = await response.json();
    if (!response.ok) throw new Error(value.error);
    return value;
  }, [auth]);
  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      setData(await api());
      setRefreshError('');
    } catch {
      setRefreshError('그룹 목록을 불러오지 못했습니다. 새로 고침을 눌러 주세요.');
    } finally {
      setRefreshing(false);
    }
  }, [api]);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  async function submit(path, body) {
    if (actionsDisabled) return;
    setBusy(true);
    try {
      await api(path, body);
      setMessage({ '/request': '가입 신청을 접수했습니다.', '/approve': '가입 신청을 승인했습니다.',
        '/reject': '가입 신청을 반려했습니다.' }[path]);
      if (path === '/request') { setReason(''); setGroup(''); }
      await refresh();
    } catch (e) { setMessage(e.message); }
    finally { setBusy(false); }
  }
  return (
    <Content>
      <div className={theme.palette.type === 'dark' ? Classes.DARK : undefined}>
        <div className="grouper-status" role="status">
          {message && <div>{message}</div>}
          {refreshError && <div>{refreshError}</div>}
          {!message && !refreshError && !data && '그룹 정보를 불러오는 중…'}
        </div>
        <div className="grouper-dashboard">
          <Card className="grouper-panel grouper-queue">
            <div className="grouper-panel-header">
              <H2>승인 대기{data && ` (${data.approvals.length})`}</H2>
              <Button icon="refresh" disabled={busy || refreshing} onClick={refresh}>
                새로 고침
              </Button>
            </div>
            {data && (data.approvals.length ? data.approvals.map(item => (
              <article key={item.id} className="grouper-approval">
                <H3>{item.group}</H3>
                <p>신청자 · {item.applicant}</p>
                <p>신청 사유 · {item.reason}</p>
                <div className="grouper-approval-actions">
                  <Button intent="primary" disabled={actionsDisabled}
                    onClick={() => submit('/approve', { id: item.id, group: item.group })}>
                    승인
                  </Button>
                  <Button intent="danger" variant="outlined" disabled={actionsDisabled}
                    onClick={() => submit('/reject', { id: item.id, group: item.group })}>
                    반려
                  </Button>
                </div>
              </article>
            )) : <p>내가 승인할 신청이 없습니다. 담당 그룹에 새 신청이 들어오면 여기에 표시됩니다.</p>)}
          </Card>
          {data && <>
            <Card className="grouper-panel">
              <H2>가입 신청</H2>
              {data.available.length ? (
                <form className="grouper-form" onSubmit={e => {
                  e.preventDefault();
                  submit('/request', { group, reason });
                }}>
                  <FormGroup label="그룹" labelFor="group">
                    <HTMLSelect id="group" fill value={group} onChange={e => setGroup(e.currentTarget.value)}>
                      <option value="">신청할 그룹 선택</option>
                      {data.available.map(name => <option key={name}>{name}</option>)}
                    </HTMLSelect>
                  </FormGroup>
                  <FormGroup label="신청 사유" labelFor="group-reason">
                    <TextArea id="group-reason" fill rows={3} maxLength={500}
                      value={reason} onChange={e => setReason(e.currentTarget.value)} />
                  </FormGroup>
                  <Button type="submit" intent="primary" disabled={actionsDisabled || !reason.trim() || !group}>
                    가입 신청
                  </Button>
                </form>
              ) : <p>신청할 수 있는 그룹이 없습니다.</p>}
            </Card>
            <Card className="grouper-panel">
              <H2>내 소속 그룹</H2>
              {data.memberships.some(name => !data.directory.includes(name)) ? <ul className="grouper-list">
                {data.memberships.filter(name => !data.directory.includes(name)).map(name => <li key={name}>{name}</li>)}</ul>
                : <p>표시할 그룹이 없습니다.</p>}
            </Card>
            {[['내 조직도 그룹', data.directory], ['내가 관리하는 그룹', data.managed]].map(([title, groups]) => (
              <Card key={title} className="grouper-panel">
                <H2>{title}</H2>
                {groups.length ? <ul className="grouper-list">{groups.map(name => <li key={name}>{name}</li>)}</ul>
                  : <p>표시할 그룹이 없습니다.</p>}
              </Card>
            ))}
            <Card className="grouper-panel">
              <H2>내 신청·결재 이력</H2>
              {data.history.length ? <ul className="grouper-list">{data.history.map(item =>
                <li key={item.id + item.action + item.time}>
                  <strong>{{ initiate: '신청', approve: '승인', disapprove: '반려' }[item.action]}</strong>
                  {' · '}{item.group} · {item.applicant} · {new Date(item.time).toLocaleString('ko-KR')}
                  {' · '}{{ initiate: '접수', groupManager: '승인 대기', complete: '승인 완료', rejected: '반려' }[item.state] || item.state}
                </li>)}</ul> : <p>신청하거나 결재한 이력이 없습니다.</p>}
            </Card>
          </>}
        </div>
      </div>
    </Content>
  );
}
