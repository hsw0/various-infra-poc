import { createBackendModule } from '@backstage/backend-plugin-api';
import { oidcAuthenticator as oidc, oidcSignInResolvers, type OidcAuthResult } from '@backstage/plugin-auth-backend-module-oidc-provider';
import { authProvidersExtensionPoint, createOAuthProviderFactory, type OAuthAuthenticator } from '@backstage/plugin-auth-node';

// The upstream authenticator keeps its discovery promise for the lifetime of
// the provider. Share in-flight discovery, but retry failures on the next use.
function initialize(options: Parameters<typeof oidc.initialize>[0]) {
  let current: ReturnType<typeof oidc.initialize> | undefined;
  return () => {
    if (!current) {
      current = oidc.initialize(options);
      current.promise.catch(() => { current = undefined; });
    }
    return current;
  };
}

const authenticator: OAuthAuthenticator<ReturnType<typeof initialize>, OidcAuthResult> = {
  ...oidc,
  initialize,
  start: (input, get) => oidc.start(input, get()),
  authenticate: (input, get) => oidc.authenticate(input, get()),
  refresh: (input, get) => oidc.refresh(input, get()),
  logout: (input, get) => oidc.logout!(input, get()),
};

export default createBackendModule({
  pluginId: 'auth',
  moduleId: 'oidc-provider',
  register(reg) {
    reg.registerInit({
      deps: { providers: authProvidersExtensionPoint },
      async init({ providers }) {
        providers.registerProvider({
          providerId: 'oidc',
          factory: createOAuthProviderFactory({
            signInResolverFactories: oidcSignInResolvers,
            authenticator,
          }),
        });
      },
    });
  },
});
