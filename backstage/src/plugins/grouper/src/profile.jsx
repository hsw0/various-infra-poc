import React, { useEffect, useState } from 'react';
import { Button, Callout, Card, Classes, H2, Icon, Spinner } from '@blueprintjs/core';
import { useTheme } from '@material-ui/core/styles';
import { AccountState, Brand, SeatSummary, State } from './catalog';
import { usePortal, usePortalClient, usePortalRefresh } from './client';
import { access, employeeGroups, titleFor } from './services.mjs';
import './groups.css';

function CopyableId({ label, id }) {
  const [feedback, setFeedback] = useState('');
  useEffect(() => {
    if (!feedback) return undefined;
    const timer = setTimeout(() => setFeedback(''), 4000);
    return () => clearTimeout(timer);
  }, [feedback]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(id);
      setFeedback('복사했습니다.');
    } catch {
      setFeedback('ID를 직접 선택해 복사해 주세요.');
    }
  }
  return <>
    <div className="tool-account-id">
      <span>{label}</span>
      <div>
        <code dir="ltr">{id}</code>
        <Button size="small" variant="minimal" intent="primary" icon="duplicate"
          aria-label={label + ' 복사'} onClick={copy}>복사</Button>
      </div>
    </div>
    <span className="tool-copy-status" role="status">{feedback}</span>
  </>;
}

function ProfileFields({ entries, omit, email, className = 'tool-account-fields' }) {
  // A directory may use the same value for the login and one or more profile fields.
  const fields = new Map();
  for (const { label, value } of entries) {
    if (!value?.trim() || value === omit) continue;
    if (!fields.has(value)) fields.set(value, new Set());
    fields.get(value).add(label);
  }
  if (!fields.size) return null;
  return <dl className={className}>
    {Array.from(fields, ([value, labels]) => <div key={value}>
      <dt>{Array.from(labels).join(' · ')}</dt>
      <dd><bdi>{value === email ? <a href={'mailto:' + email}>{value}</a> : value}</bdi></dd>
    </div>)}
  </dl>;
}

function EmployeeProfile({ data, personal, groups }) {
  const { profile, directory } = data;
  const consistencyGuid = profile?.['mS-DS-ConsistencyGuid'];
  const division = directory.division.join(', ');
  const department = [...new Set([profile?.department, ...directory.department].filter(Boolean))].join(', ');
  const team = directory.team.join(', ');
  return <Card className="tool-list tool-profile" role="region" aria-label={personal ? '내 인사 정보' : '직원 인사 정보'}>
    <div className="tool-row">
      <div className="tool-icon" aria-hidden="true"><Icon icon="person" /></div>
      <div className="tool-grow">
        <strong>{profile?.displayName || data.employee}</strong>
        <ProfileFields email={profile?.mail} entries={[
          { label: '사내 아이디', value: data.login },
          { label: '이메일', value: profile?.mail },
        ]} />
      </div>
    </div>
    <ProfileFields className="tool-profile-fields" entries={[
      { label: '본부', value: division },
      { label: '부서', value: department },
      { label: '소속 팀', value: team },
      { label: '직무', value: profile?.businessCategory },
      { label: '직책', value: profile?.title },
    ]} />
    {!division && !department && !team && <div className="tool-row">인사 시스템에 등록된 소속 정보가 없습니다.</div>}
    {groups && <div className="tool-row tool-profile-groups">{groups}</div>}
    {(profile?.objectSid || profile?.objectGUID || consistencyGuid) && <details className="tool-profile-identifiers">
      <summary>AD 계정 식별자</summary>
      {profile.objectSid && <CopyableId label="SID" id={profile.objectSid} />}
      {profile.objectGUID && <CopyableId label="Object GUID" id={profile.objectGUID} />}
      {consistencyGuid && <CopyableId label="Consistency GUID" id={consistencyGuid} />}
      {consistencyGuid && profile.objectGUID && <p>
        Object GUID는 현재 AD 계정의 ID입니다. 연동 서비스에서는 Consistency GUID로 같은 직원을 식별합니다. 두 값은 같을 수 있습니다.
      </p>}
    </details>}
  </Card>;
}

function ServiceAccounts({ accounts, personal }) {
  return <section className="tool-section">
    <div>
      <H2>{personal ? '내 서비스 계정' : '서비스 계정'}</H2>
      {personal && !!accounts?.length && <p>마지막 동기화 기준입니다. 업무 권한을 모두 반납해도 서비스 계정은 남아 있을 수 있습니다.</p>}
    </div>
    {accounts == null ?
      <Callout intent="warning">서비스 계정을 불러오지 못했습니다. 새로 고침으로 다시 확인해 주세요.</Callout> :
      <Card className="tool-list">
        {!accounts.length && <div className="tool-row">등록된 서비스 계정이 없습니다.</div>}
        {accounts.map(account => <div className="tool-row tool-account"
          key={account.service + ':' + account.id} role="region" aria-label={account.name}>
          <Brand id={account.service} />
          <div className="tool-split">
            <strong>{account.name}</strong>
            {personal && <AccountState active={account.active} />}
          </div>
          <div className="tool-account-details">
            {personal && <ProfileFields omit={account.id} entries={[
              { label: '로그인', value: account.userName }, ...(account.attributes ?? []),
            ]} />}
            <CopyableId label={account.directory + ' 사용자 ID'} id={account.id} />
          </div>
        </div>)}
      </Card>}
  </section>;
}

function MyPermissions({ data }) {
  const incomplete = data.appAccess == null || data.provisioned == null || data.retainedGroups === null;
  const assigned = employeeGroups(data)
    .map(group => ({ group, state: access(data, group) })).filter(({ state }) => state.desired || state.observed);
  return <section className="tool-section">
    <H2>내 업무 권한</H2>
    <Card className="tool-list">
      {incomplete && <Callout intent="warning" role="alert">
        일부 권한의 반영 상태를 확인할 수 없습니다. 새로 고침 후 반납 결과를 다시 확인해 주세요.
      </Callout>}
      {assigned.map(({ group, state }) =>
        <div key={group} className="tool-row">
          <strong className="tool-grow">{titleFor(data, group)}</strong>
          {state.record && <SeatSummary product={state.product} record={state.record} />}
          <State state={state} />
        </div>)}
      {!incomplete && !assigned.length &&
        <div className="tool-row">아직 부여된 업무 권한이 없습니다.</div>}
    </Card>
  </section>;
}

function Profile({ data, personal, groups, menu, refreshing, refresh, error, fallback }) {
  const mode = useTheme().palette.type === 'dark' ? Classes.DARK : '';
  return <div lang="ko" className={'tool-portal tool-profile-view ' + mode}>
    <div className="tool-split">
      <H2>{personal ? '내 프로필' : '직원 프로필'}</H2>
      <div className="tool-actions">
        <Button icon="refresh" aria-label="새로 고침" title="새로 고침" variant="minimal"
          disabled={refreshing} onClick={() => refresh()} />
        {menu}
      </div>
    </div>
    {error && <Callout intent="warning" role="alert">{error}</Callout>}
    {!data && error && fallback}
    {!data && !error && <div className="tool-loading" role="status"><Spinner size={22} />프로필을 불러오고 있습니다.</div>}
    {data && <>
      <EmployeeProfile data={data} personal={personal} groups={groups} />
      <div className="tool-profile-services">
        <ServiceAccounts accounts={data.accounts} personal={personal} />
        {personal && <MyPermissions data={data} />}
      </div>
    </>}
  </div>;
}

export function MyProfile({ menu }) {
  const { data, refreshing, refresh, error } = usePortal();
  usePortalRefresh(data, refresh);
  return <Profile personal {...{ data, refreshing, refresh, error, menu }} />;
}

export function ColleagueProfile({ login, groups, fallback }) {
  const { api } = usePortalClient();
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState({ refreshing: true });
  useEffect(() => {
    let active = true;
    setState(previous => ({ ...previous, refreshing: true }));
    api('/profile?login=' + encodeURIComponent(login)).then(
      data => { if (active) setState({ data }); },
      error => { if (active) setState({ error: error?.message || '직원 프로필을 불러오지 못했습니다.' }); },
    );
    return () => { active = false; };
  }, [api, login, attempt]);
  return <Profile {...state} groups={groups} fallback={fallback} refresh={() => setAttempt(value => value + 1)} />;
}
