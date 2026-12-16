import { OAuth2 } from '@backstage/core-app-api';
import { SignInPage } from '@backstage/core-components';
import {
  ApiBlueprint, configApiRef, createApiRef, createFrontendModule, discoveryApiRef, oauthRequestApiRef,
} from '@backstage/frontend-plugin-api';
import { SignInPageBlueprint } from '@backstage/plugin-app-react';
import { Icon } from '@blueprintjs/core';

export const keycloakApi = createApiRef<OAuth2>({ id: 'auth.world' });
const keycloak = ApiBlueprint.make({
  name: 'world',
  params: define => define({
    api: keycloakApi,
    deps: { configApi: configApiRef, discoveryApi: discoveryApiRef, oauthRequestApi: oauthRequestApiRef },
    factory: deps => OAuth2.create({
      ...deps, environment: 'production', provider: { id: 'oidc', title: 'Keycloak', icon: () => <Icon icon="user" /> },
    }),
  }),
});

const signIn = SignInPageBlueprint.make({
  params: { loader: async () => props => <SignInPage {...props} auto provider={{
    id: 'oidc', title: 'Keycloak', message: '직원 계정으로 로그인', apiRef: keycloakApi,
  }} /> },
});
export default createFrontendModule({ pluginId: 'app', extensions: [keycloak, signIn] });
