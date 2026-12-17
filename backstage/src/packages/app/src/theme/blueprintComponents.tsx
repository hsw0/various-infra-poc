import { Children, Fragment, useLayoutEffect, useRef, type KeyboardEvent } from 'react';
import {
  BreadcrumbEntry, coreApis, createFrontendModule, ErrorDisplay, NotFoundErrorPage,
  PageLayout, Progress, RouterLink, useApi, useAppLocation, useBreadcrumbEntries,
  type ErrorDisplayProps, type NotFoundErrorPageProps, type PageLayoutProps,
} from '@backstage/frontend-plugin-api';
import { SwappableComponentBlueprint } from '@backstage/plugin-app-react';
import { Button, Callout, Classes, Icon, Navbar, NonIdealState, ProgressBar } from '@blueprintjs/core';
import { useTheme } from '@material-ui/core/styles';
import './blueprintComponents.css';

function useBlueprintMode() {
  return useTheme().palette.type === 'dark' ? Classes.DARK : '';
}

// These tabs are routes. Keep real links for new tabs and use the arrow keys to move focus.
function focusTab(event: KeyboardEvent<HTMLElement>) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const links = Array.from(event.currentTarget.querySelectorAll('a'));
  const current = links.findIndex(link => link === event.target);
  if (current < 0) return;
  event.preventDefault();
  const step = event.key === 'ArrowLeft' ? -1 : 1;
  const next = (current + step + links.length) % links.length;
  links[event.key === 'Home' ? 0 : event.key === 'End' ? links.length - 1 : next]?.focus();
}

function PortalPage({ title, icon, noHeader, titleLink, headerActions, tabs, children }: PageLayoutProps) {
  const mode = useBlueprintMode();
  const { pathname } = useAppLocation();
  const routes = useApi(coreApis.routeResolution);
  const { items } = useBreadcrumbEntries();
  const header = useRef<HTMLElement>(null);

  // Backstage FullPage sizes the content below the header, including wrapped actions on mobile.
  useLayoutEffect(() => {
    const bar = header.current;
    if (!bar) return undefined;
    const measure = () => bar.parentElement?.style.setProperty('--bui-header-height', bar.offsetHeight + 'px');
    measure();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(bar);
    return () => observer.disconnect();
  }, [noHeader]);

  if (noHeader) return <>{children}</>;
  const href = titleLink || routes.resolvePath({ pathname }).matches
    .find(match => match.node.spec.id.startsWith('page:'))?.basePath || '/';
  const actions = Children.toArray(headerActions);
  const activeTab = tabs?.find(tab => pathname === tab.href || pathname.startsWith(tab.href + '/'));

  return (
    <BreadcrumbEntry entry={title ? { label: title, href } : undefined}>
      <div className="portal-plugin-page">
        <header ref={header} className={mode}>
          <Navbar className="portal-plugin-bar">
            <div className="portal-plugin-heading">
              <nav className="portal-plugin-path" aria-label="현재 위치">
                {icon && <span className="portal-plugin-icon" aria-hidden="true">{icon}</span>}
                {title && <h1><RouterLink href={href}>{title}</RouterLink></h1>}
                {items.slice(title ? 1 : 0).map((item, index, trail) => (
                  <Fragment key={item.depth}>
                    <Icon icon="chevron-right" aria-hidden="true" />
                    {index === trail.length - 1
                      ? <span aria-current="page">{item.label}</span>
                      : <RouterLink href={item.href}>{item.label}</RouterLink>}
                  </Fragment>
                ))}
              </nav>
              {actions.length > 0 && <div className="portal-plugin-actions">{actions}</div>}
            </div>
            {!!tabs?.length && (
              <nav className="portal-plugin-tabs" aria-label={(title ?? '') + ' 하위 메뉴'} onKeyDown={focusTab}>
                {tabs.map(tab => (
                  <RouterLink key={tab.id} href={tab.href} className={Classes.BUTTON + ' ' + Classes.MINIMAL}
                    aria-current={tab === activeTab ? 'page' : undefined}>
                    {tab.icon && <span aria-hidden="true">{tab.icon}</span>}
                    {tab.label}
                  </RouterLink>
                ))}
              </nav>
            )}
          </Navbar>
        </header>
        {children}
      </div>
    </BreadcrumbEntry>
  );
}

function PortalProgress() {
  return (
    <div className={useBlueprintMode()}>
      <ProgressBar className="portal-plugin-progress" intent="primary" role="progressbar" aria-label="불러오는 중" />
    </div>
  );
}

function PortalNotFound({ children }: NotFoundErrorPageProps) {
  return (
    <div className={'portal-plugin-state ' + useBlueprintMode()}>
      <NonIdealState icon="search" title="페이지를 찾을 수 없습니다"
        description="주소를 확인하거나 첫 화면에서 필요한 메뉴를 선택하세요."
        action={<RouterLink href="/" className={Classes.BUTTON + ' ' + Classes.INTENT_PRIMARY}>
          <Icon icon="home" aria-hidden="true" /> 첫 화면으로
        </RouterLink>}>
        {children}
      </NonIdealState>
    </div>
  );
}

function PortalError({ plugin, error, resetError }: ErrorDisplayProps) {
  return (
    <div className={'portal-plugin-state ' + useBlueprintMode()}>
      <Callout intent="danger" role="alert" title={(plugin?.title || '요청한') + ' 화면을 열 수 없습니다'}>
        <p>잠시 후 다시 시도해 주세요. 문제가 계속되면 오류 내용을 담당자에게 알려 주세요.</p>
        {error.message && <details><summary>오류 내용</summary>{error.message}</details>}
        <Button icon="refresh" onClick={resetError}>다시 시도</Button>
      </Callout>
    </div>
  );
}

export const blueprintComponentsModule = createFrontendModule({
  pluginId: 'app',
  extensions: [
    SwappableComponentBlueprint.make({
      name: 'core-page-layout',
      params: define => define({ component: PageLayout, loader: () => PortalPage }),
    }),
    SwappableComponentBlueprint.make({
      name: 'core-progress',
      params: define => define({ component: Progress, loader: () => PortalProgress }),
    }),
    SwappableComponentBlueprint.make({
      name: 'core-not-found-error-page',
      params: define => define({ component: NotFoundErrorPage, loader: () => PortalNotFound }),
    }),
    SwappableComponentBlueprint.make({
      name: 'core-error-display',
      params: define => define({ component: ErrorDisplay, loader: () => PortalError }),
    }),
  ],
});
