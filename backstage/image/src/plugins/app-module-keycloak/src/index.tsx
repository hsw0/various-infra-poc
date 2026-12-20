import { OAuth2 } from '@backstage/core-app-api';
import { UserIdentity } from '@backstage/core-components';
import {
  ApiBlueprint, configApiRef, createApiRef, createFrontendModule, discoveryApiRef, oauthRequestApiRef,
  useAnalytics, useApi,
} from '@backstage/frontend-plugin-api';
import { SignInPageBlueprint, type SignInPageProps } from '@backstage/plugin-app-react';
import { Button, Callout, Card, H1, Icon, Spinner } from '@blueprintjs/core';
import { useEffect, useState } from 'react';
import './signIn.css';

export const ssoAuthApiRef = createApiRef<OAuth2>({ id: 'auth.sso' });
const ssoAuth = ApiBlueprint.make({
  name: 'sso-auth',
  params: define => define({
    api: ssoAuthApiRef,
    deps: { configApi: configApiRef, discoveryApi: discoveryApiRef, oauthRequestApi: oauthRequestApiRef },
    factory: deps => OAuth2.create({
      ...deps,
      environment: deps.configApi.getString('auth.environment'),
      provider: { id: 'oidc', title: '직원 계정', icon: () => <Icon icon="user" /> },
    }),
  }),
});

// Another client can keep Keycloak SSO alive. Remember the explicit logout for this
// browser session, even if a full localStorage would reject a new entry.
const signedOut = '__Host-portal.signedOut=1';
const logoutCookie = signedOut + '; Path=/; Secure; SameSite=Lax';
const logoutChannel = new BroadcastChannel('portal.signedOut');
logoutChannel.onmessage = () => window.location.reload();

function retrySignIn() {
  document.cookie = logoutCookie + '; Max-Age=0';
  const destination = new URL(window.location.href);
  destination.searchParams.delete('error');
  window.location.replace(destination.href);
}

function EmployeeSignIn({ onSignInSuccess }: SignInPageProps) {
  const authApi = useApi(ssoAuthApiRef);
  const config = useApi(configApiRef);
  const analytics = useAnalytics();
  const [status, setStatus] = useState<'checking' | 'redirecting' | 'signedOut' | 'failed'>('checking');

  useEffect(() => {
    let active = true;
    async function signIn() {
      if (document.cookie.split('; ').includes(signedOut)) {
        setStatus('signedOut');
        return;
      }
      const redirectFailed = new URLSearchParams(window.location.search).has('error');
      let session = await authApi.getBackstageIdentity({ optional: true });
      if (!active) return;
      // Backstage uses the configured redirect flow for this interactive request.
      if (!session && !redirectFailed) {
        setStatus('redirecting');
        session = await authApi.getBackstageIdentity({ instantPopup: true });
      }
      if (!active) return;
      if (!session) {
        setStatus('failed');
        return;
      }
      const profile = await authApi.getProfile();
      if (!active) return;
      const identity = UserIdentity.create({ identity: session.identity, authApi, profile });
      onSignInSuccess({
        getProfileInfo: () => identity.getProfileInfo(),
        getBackstageIdentity: () => identity.getBackstageIdentity(),
        getCredentials: () => identity.getCredentials(),
        async signOut() {
          await identity.signOut();
          document.cookie = logoutCookie;
          logoutChannel.postMessage(null);
        },
      });
      analytics.captureEvent('signIn', 'success');
    }
    signIn().catch(() => {
      if (active) setStatus('failed');
    });
    return () => { active = false; };
  }, [analytics, authApi, onSignInSuccess]);

  return (
    <main className="employee-sign-in" lang="ko" aria-labelledby="employee-sign-in-title">
      <Card className="employee-sign-in__card" elevation={1}>
        <div className="employee-sign-in__company">
          <Icon icon="applications" size={18} aria-hidden="true" />
          {config.getOptionalString('organization.name') ?? '테스트주식회사'}
        </div>
        <H1 id="employee-sign-in-title">{config.getString('app.title')}</H1>
        {status === 'failed' || status === 'signedOut' ? (
          <>
            {status === 'signedOut' ? (
              <div role="status">직원 포털에서 로그아웃했습니다.</div>
            ) : (
              <Callout intent="warning" role="alert" title="로그인하지 못했습니다">
                잠시 후 직원 계정으로 다시 시도해 주세요.
              </Callout>
            )}
            <Button fill size="large" icon="log-in" intent="primary" onClick={retrySignIn}>
              다시 로그인
            </Button>
          </>
        ) : (
          <div className="employee-sign-in__status" role="status">
            <Spinner size={18} intent="primary" aria-hidden="true" />
            {status === 'checking' ? '직원 계정을 확인하고 있습니다.' : '회사 로그인 화면으로 이동합니다.'}
          </div>
        )}
      </Card>
    </main>
  );
}

const signIn = SignInPageBlueprint.make({ params: { loader: async () => EmployeeSignIn } });
export default createFrontendModule({ pluginId: 'app', extensions: [ssoAuth, signIn] });
