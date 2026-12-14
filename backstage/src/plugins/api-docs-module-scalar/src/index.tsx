import { apiDocsConfigRef, defaultDefinitionWidgets } from '@backstage/plugin-api-docs';
import apiDocsPlugin from '@backstage/plugin-api-docs/alpha';
import { createFrontendModule, identityApiRef } from '@backstage/frontend-plugin-api';
import { keycloakApi } from '@portal/plugin-app-module-keycloak';

export default createFrontendModule({
  pluginId: 'api-docs',
  extensions: [apiDocsPlugin.getExtension('api:api-docs/config').override({
    params: define => define({
      api: apiDocsConfigRef,
      deps: { identity: identityApiRef, world: keycloakApi },
      factory: ({ identity, world }) => {
        const widgets = defaultDefinitionWidgets();
        return {
          getApiDefinitionWidget(entity) {
            if (entity.spec.type !== 'openapi') return widgets.find(widget => widget.type === entity.spec.type);
            const name = entity.metadata.name;
            const annotations = entity.metadata.annotations;
            const server = annotations?.['portal.example.org/test-server'];
            const endpoint = server ? new URL(server) : undefined;
            const scopes = annotations?.['portal.example.org/token-scopes']?.split(/\s+/);
            async function sendTestRequest(request: Request) {
              const url = new URL(request.url);
              if (!endpoint || url.origin !== endpoint.origin ||
                !(url.pathname === endpoint.pathname || url.pathname.startsWith(endpoint.pathname + '/'))) {
                throw new Error('이 API 명세의 서버로만 요청을 보낼 수 있습니다.');
              }
              const { token } = await identity.getCredentials();
              if (!token) throw new Error('Backstage에 다시 로그인하세요.');
              const headers = new Headers(request.headers);
              let upstream = headers.get('authorization')?.trim();
              if (!upstream || /^Bearer$/i.test(upstream)) {
                upstream = scopes ? 'Bearer ' + await world.getAccessToken(scopes) : undefined;
              }
              headers.delete('x-api-authorization');
              if (upstream) headers.set('x-api-authorization', upstream);
              headers.set('authorization', 'Bearer ' + token);
              return fetch('/api/api-test/' + name + url.pathname + url.search, {
                method: request.method, headers, credentials: 'omit', redirect: 'error',
                body: request.body ? await request.arrayBuffer() : undefined, signal: request.signal,
              });
            }
            return {
              type: 'openapi', title: 'Scalar', rawLanguage: 'yaml',
              component: definition => (
                <iframe key={definition} title={entity.metadata.title || entity.metadata.name}
                  src="/scalar/reference.html" style={{ width: '100%', height: '75vh', border: 0 }}
                  onLoad={event => {
                    const frame = event.currentTarget.contentWindow;
                    if (!frame) return;
                    Object.assign(frame, { sendTestRequest });
                    frame.postMessage({ definition, referenceOnly: !endpoint }, window.location.origin);
                  }} />
              ),
            };
          },
        };
      },
    }),
  })],
});
