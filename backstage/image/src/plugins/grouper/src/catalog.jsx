import React, { useState } from 'react';
import { AnchorButton, Button, ButtonGroup, Card, H2, H3, Icon, InputGroup, NonIdealState, Tag } from '@blueprintjs/core';
import { RouterLink } from '@backstage/frontend-plugin-api';
import { access, matchesProduct, permissionsFor, permissionTitle, seatControls, seatDetails, serviceAccess, titleFor } from './services.mjs';

const logos = {
  chatgpt: <svg viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="2.5">
    {[0, 60, 120, 180, 240, 300].map(angle => (
      <path key={angle} transform={'rotate(' + angle + ' 24 24)'}
        d="M17.6 27.7V11.5 A10.8 10.8 0 0 1 37.5 14.7 M17.6 20.3L30.5 12.85" strokeLinejoin="round" />
    ))}
  </svg>,
  figma: <svg viewBox="0 0 32 48">
    <path fill="#f24e1e" d="M8 0a8 8 0 0 0 0 16h8V0Z" />
    <path fill="#ff7262" d="M16 0v16h8a8 8 0 0 0 0-16Z" />
    <path fill="#a259ff" d="M8 16a8 8 0 0 0 0 16h8V16Z" />
    <circle fill="#1abcfe" cx="24" cy="24" r="8" />
    <path fill="#0acf83" d="M8 32a8 8 0 1 0 8 8v-8Z" />
  </svg>,
  aws: <svg viewBox="0 0 54 40">
    <text x="3" y="24" fontFamily="Arial,sans-serif" fontSize="30" fontWeight="500" letterSpacing="-1" fill="#232f3e">aws</text>
    <path d="M4 28Q24 42 47 29M41 28L49 27L47 34" fill="none" stroke="#ff9900" strokeWidth="2.6" strokeLinecap="round" />
  </svg>,
  slack: <Icon icon="chat" size={20} />,
};

export function Brand({ id, icon }) {
  const key = icon || (Object.hasOwn(logos, id) ? id : 'application');
  if (!Object.hasOwn(logos, key)) {
    return <span className="tool-icon" aria-hidden="true"><Icon icon={key} size={20} /></span>;
  }
  return <span className={'tool-brand tool-brand-' + key} aria-hidden="true">{logos[key]}</span>;
}

function ServiceLink({ data, id, name, url }) {
  if (!url || !serviceAccess(data, id)) return null;
  return <AnchorButton role="link" href={url} aria-label={name + ' 열기'}
    target="_blank" rel="noopener noreferrer" endIcon="share">열기</AnchorButton>;
}

export function State({ state }) {
  return <Tag className="tool-tag" intent={state.intent} minimal round>{state.label}</Tag>;
}

export function SeatSummary({ product, record, fallback, inHistory }) {
  const { seat, current, planned } = seatDetails(product, record);
  if (planned) return <span><span>현재 {current}</span><small>예정 {planned}</small></span>;
  if (inHistory) return <span>현재 상태{seat && ' · ' + seat}</span>;
  return current || fallback ? <span>{current || fallback}</span> : null;
}

export function AccountState({ active, inCatalog = false }) {
  if (active === true) return <Tag round minimal intent="success">{inCatalog ? '사용 중' : '활성'}</Tag>;
  if (active === false) return <Tag round minimal>비활성</Tag>;
  return <Tag round minimal intent="warning">활성 여부 미확인</Tag>;
}

export function MyServices({ data }) {
  if (data.myServices == null) {
    return <NonIdealState icon="warning-sign" title="내 서비스를 확인할 수 없습니다"
      description="잠시 후 새로 고침해 주세요." />;
  }
  if (!data.myServices.length) {
    return <NonIdealState icon="applications" title="관련 서비스가 없습니다"
      action={<RouterLink href="/grouper" className="tool-link">업무 도구 보기</RouterLink>} />;
  }
  const services = [...data.myServices].sort((a, b) => a.name.localeCompare(b.name, 'ko'));
  return <Card className="tool-list">
    {services.map(service => (
      <div key={service.id} className="tool-row" role="region" aria-label={service.name}>
        <Brand id={service.id} icon={service.icon} />
        <div className="tool-grow">
          <strong>{service.name}</strong>
          <p>{service.description}</p>
        </div>
        <div className="tool-actions">
          {service.member && <Tag minimal round>그룹 멤버</Tag>}
          {service.admin && <Tag minimal round intent="primary">그룹 관리자</Tag>}
          <ServiceLink data={data} id={service.id} name={service.name} url={service.url} />
          <RouterLink href={'/grouper?system=' + encodeURIComponent(service.id)} className="tool-profile-link">
            업무 도구에서 보기 <Icon icon="chevron-right" size={14} />
          </RouterLink>
        </div>
      </div>
    ))}
  </Card>;
}

function AutomaticAccount({ data, service }) {
  const { id, name, description, icon, url } = service;
  const account = data.accounts?.find(item => item.service === id);
  return <div className="tool-row" role="region" aria-label={name}>
    <Brand id={id} icon={icon} />
    <div className="tool-grow">
      <strong>{name}</strong>
      <p>{description}</p>
    </div>
    {account ? <AccountState active={account.active} inCatalog /> :
      data.accounts == null ? <Tag round minimal intent="warning">조회 실패</Tag> : <Tag round minimal>계정 없음</Tag>}
    <ServiceLink data={data} id={id} name={name} url={url} />
    <RouterLink href="/settings" className="tool-profile-link">
      내 프로필 <Icon icon="chevron-right" size={14} />
    </RouterLink>
  </div>;
}

function SeatControls({ data, product, open, disabled }) {
  const { group, name } = product;
  const state = access(data, group);
  const record = state.record;
  const { fallback, label } = seatControls(product, state.desired);
  return (
    <>
      <div className="tool-status-line">
        <SeatSummary {...{ product, record, fallback }} /><State state={state} />
      </div>
      <div className="tool-button-row">
        {state.waiting ?
          <Button fill endIcon="arrow-right" onClick={() => open({ type: 'history' })}>진행 상황 보기</Button> :
          <Button fill intent={state.desired ? 'none' : 'primary'} disabled={disabled || !(state.canRequest || state.canReturn)}
            aria-label={name + (state.desired ? ' 변경' : ' 신청')}
            onClick={() => open({ type: 'request', product, group, record })}>
            {label}
          </Button>}
        {state.desired && (!state.waiting || state.canReturn) &&
          <Button disabled={disabled || !state.canReturn} aria-label={name + ' 반납'}
            onClick={() => open({ type: 'return', product, group, record })}>반납</Button>}
      </div>
      {product.canRequest === false && <small className="tool-hint">
        지금은 내 신청을 승인할 담당자가 없습니다. 좌석 신청·변경·반납이 필요하면 운영팀에 문의하세요.
      </small>}
    </>
  );
}

function ProductCard({ data, product, open, disabled }) {
  const permissions = permissionsFor(data, product).map(item => ({ ...item, state: access(data, item.group) }));
  const current = permissions.filter(({ state }) => state.desired || state.waiting);
  const available = permissions.find(({ state }) => state.canRequest) || permissions[0];
  const choose = () => open({ type: 'permissions', product });
  return (
    <Card className="tool-product" role="region" aria-label={product.name}>
      <Brand id={product.id} icon={product.icon} />
      <div className="tool-split tool-product-heading">
        <H3>{product.name}</H3>
        <ServiceLink data={data} id={product.id} name={product.name} url={product.url} />
        {product.seats && permissions.length > 0 &&
          <Button variant="minimal" intent="primary" icon="people" endIcon="chevron-right"
            aria-label={permissionTitle(product)} disabled={disabled} onClick={choose}>
            {product.fulfillment === 'manual' ? '팀 권한' : '권한'}
          </Button>}
      </div>
      <p>{product.description}</p>
      {current.map(({ group, title, state }) => (
        <div className="tool-status-line" key={group} role="group" aria-label={title}>
          <span>{title}</span><State state={state} />
        </div>
      ))}
      {product.seats ? <SeatControls {...{ data, product, open, disabled }} /> : <>
        {!current.length && <div className="tool-status-line">
          <span>권한 {permissions.length}개</span>{available && <State state={available.state} />}
        </div>}
        <Button fill intent={current.length ? 'none' : 'primary'} disabled={disabled || !available}
          aria-label={permissionTitle(product)} onClick={choose}>
          {current.length ? '권한 관리' : '권한 선택'}
        </Button>
      </>}
    </Card>
  );
}

export function ToolCatalog({ data, open, disabled }) {
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(() => new URLSearchParams(window.location.search).get('system'));
  const matches = id => !selected || selected === 'grouper' || selected === id;
  function clearSelection() {
    setSelected(null);
    window.history.replaceState(window.history.state, '', window.location.pathname);
  }
  const query = search.trim().toLowerCase();
  const filter = (...terms) => terms.some(term => term?.toLowerCase().includes(query));
  const tools = data.products.filter(item => matches(item.id) &&
    (!query || matchesProduct(item, permissionsFor(data, item), query)));
  const automatic = (data.automaticServices ?? []).filter(item => matches(item.id) &&
    filter(item.name, item.description, ...item.keywords));
  const other = data.applications.filter(item => matches(item.client) &&
    filter(item.title ?? titleFor(data, item.group), item.name, item.description, item.placeholder, ...item.keywords, ...item.approvers));
  const single = selected && selected !== 'grouper';
  const count = tools.length + other.length + automatic.length;
  return <>
    <div className="tool-section-heading">
      <H2 aria-live="polite">{query ? '검색 결과 ' + count + '개' : single ? '선택한 업무 도구' : '서비스와 계정'}</H2>
      {single &&
        <Button variant="minimal" icon="applications" onClick={clearSelection}>전체 도구 보기</Button>}
      <InputGroup type="search" leftIcon="search" aria-label="업무 도구 검색" placeholder="이름이나 업무로 검색"
        value={search} onChange={e => setSearch(e.target.value)} />
    </div>
    {tools.length > 0 && <div className="tool-grid">
      {tools.map(product => <ProductCard key={product.id} {...{ product, data, open, disabled }} />)}
    </div>}
    {automatic.length > 0 && <Card className="tool-list tool-automatic">
      {automatic.map(service => <AutomaticAccount key={service.id} data={data} service={service} />)}
    </Card>}
    {!!other.length && <>
      {(tools.length > 0 || automatic.length > 0) && <div className="tool-section-heading"><H2>사내 업무 권한</H2></div>}
      <Card className="tool-list">
        {other.map(item => {
          const state = access(data, item.group);
          const title = item.title ?? titleFor(data, item.group);
          return (
            <div key={item.group} className="tool-row" role="region" aria-label={title}>
              <Brand id={item.client} icon={item.icon} />
              <div className="tool-grow">
                <strong>{title}</strong><span className="tool-alias">{item.name}</span>
                <p>{item.description}</p>
              </div>
              <div className="tool-actions">
                {state.canRequest ?
                <Button aria-label={title + ' 신청'} disabled={disabled}
                  onClick={() => open({ type: 'request', group: item.group, product: item })}>신청</Button> :
                <State state={state} />}
                {state.canReturn &&
                  <Button variant="minimal" aria-label={title + ' 반납'} disabled={disabled}
                    onClick={() => open({ type: 'return', group: item.group })}>반납</Button>}
                <ServiceLink data={data} id={item.client} name={title} url={item.url} />
              </div>
            </div>
          );
        })}
      </Card>
    </>}
    {!count && <NonIdealState icon="search" title="검색 결과가 없습니다"
      description="도구 이름이나 하려는 일을 짧게 입력해 보세요."
      action={<Button onClick={() => { setSearch(''); clearSelection(); }}>검색 초기화</Button>} />}
  </>;
}

export function Permissions({ data, open, product, disabled }) {
  const permissions = permissionsFor(data, product);
  const [search, setSearch] = useState('');
  const matches = permissions.filter(item =>
    [item.title, item.description, ...item.approvers].join(' ').toLowerCase().includes(search.trim().toLowerCase()));
  return <div className="tool-choice-list">
    <span className="tool-hint">{product.fulfillment === 'manual' ?
      '팀에 참여하거나 팀을 떠나도 사용 중인 좌석은 그대로 유지됩니다.' :
      product.seats ? '권한을 신청하거나 반납해도 사용 중인 좌석과 월 예산은 유지됩니다.' :
      permissions.length === 1 ? '업무에 필요한 권한인지 확인한 뒤 신청하세요.' :
      '필요한 권한을 하나씩 신청하세요. 여러 권한을 함께 쓸 수 있습니다.'}</span>
    {permissions.length > 5 && <InputGroup type="search" leftIcon="search" aria-label="권한 검색"
      placeholder="권한이나 담당자 검색" value={search} onChange={event => setSearch(event.target.value)} />}
    {!matches.length && <NonIdealState title="일치하는 권한이 없습니다" />}
    {matches.map(({ title, description, group, approvers }) => {
      const state = access(data, group);
      return <Card key={group} role="region" aria-label={title}>
        <div className="tool-split"><strong>{title}</strong><State state={state} /></div>
        <p>{description}</p>
        <div className="tool-split">
          <small>{approvers.length ? '승인 담당자　' + approvers.join(', ') : '내 신청을 승인할 담당자가 없습니다.'}</small>
          <ButtonGroup>
            {state.canRequest &&
              <Button intent="primary" disabled={disabled || !approvers.length} aria-label={title + ' 신청'}
                onClick={() => open({ type: 'request', group, product })}>신청</Button>}
            {state.canReturn && <Button disabled={disabled} aria-label={title + ' 반납'}
              onClick={() => open({ type: 'return', group, product })}>반납</Button>}
            {state.waiting && <Button onClick={() => open({ type: 'history' })}>진행 상황 보기</Button>}
          </ButtonGroup>
        </div>
      </Card>;
    })}
  </div>;
}
