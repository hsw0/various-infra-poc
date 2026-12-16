import { coreServices, createBackendPlugin } from '@backstage/backend-plugin-api';
import { notificationService } from '@backstage/plugin-notifications-node';
import express from 'express';
import { scheduleNotifications } from './notifications.ts';

type WorkflowResponse = { WsGshTemplateExecResult: { wsOutput: {
  status: number; subjectId: string; directory: string[]; available: string[];
  managed: string[]; history: { id: string; group: string; applicant: string; action: string; time: number; state: string }[];
  approvals: { id: string; group: string; applicant: string; reason: string }[];
} } };
type MembershipResponse = { WsGetGroupsResults: { results: { wsGroups?: { name: string }[] }[] } };

export default createBackendPlugin({
  pluginId: 'groups',
  register(env) {
    env.registerInit({
      deps: { http: coreServices.httpRouter, config: coreServices.rootConfig, logger: coreServices.logger,
        database: coreServices.database, scheduler: coreServices.scheduler, notifications: notificationService },
      async init({ http, config, logger, database, scheduler, notifications }) {
        const endpoint = config.getString('grouper.wsUrl');
        const tokenEndpoint = config.getString('grouper.tokenEndpoint');
        const oidc = config.getConfig('auth.providers.oidc.production');
        const clientId = oidc.getString('clientId');
        const clientAuth = Buffer.from(clientId + ':' + oidc.getString('clientSecret')).toString('base64');
        // The public contract accepts a world access token. Keycloak authenticates it during exchange.
        http.addAuthPolicy({ path: '/', allow: 'unauthenticated' });
        const router = express.Router();
        router.use(express.json({ limit: '8kb' }));
        router.use(async (req, res) => {
          try {
            const action = req.method === 'GET' && req.path === '/' ? 'list' :
              req.method === 'POST' && ['/request', '/approve', '/reject'].includes(req.path) ? req.path.slice(1) : undefined;
            if (!action) { res.sendStatus(404); return; }
            res.set('Cache-Control', 'no-store');
            const bearer = /^Bearer (\S+)$/i.exec(req.get('authorization') ?? '')?.[1];
            if (!bearer) { res.status(401).json({ error: '로그인이 필요합니다.' }); return; }
            const exchange = await fetch(tokenEndpoint, {
              method: 'POST', redirect: 'error', signal: AbortSignal.timeout(10000),
              headers: { authorization: 'Basic ' + clientAuth },
              body: new URLSearchParams({
                grant_type: 'urn:ietf:params:oauth:grant-type:token-exchange',
                subject_token_type: 'urn:ietf:params:oauth:token-type:access_token',
                subject_token: bearer, audience: 'grouper', scope: 'openid email grouper-ws',
              }),
            });
            if (!exchange.ok) {
              res.status(exchange.status >= 500 ? 502 : 401).json({ error: '사용자 토큰을 교환할 수 없습니다.' });
              return;
            }
            // Only accept tokens issued to this portal, even if another client's token also lists it as an audience.
            const claims = JSON.parse(Buffer.from(bearer.split('.')[1], 'base64url').toString());
            if (claims.azp !== clientId || claims.email_verified !== true) {
              res.status(403).json({ error: 'Backstage 사용자 토큰이 필요합니다.' });
              return;
            }
            const { access_token: token } = await exchange.json() as { access_token: string };
            async function ws<T>(path: string, payload: object): Promise<T> {
              const response = await fetch(endpoint + '/' + path + '?grouperOidcConfigId=world', {
                method: 'POST', redirect: 'error', signal: AbortSignal.timeout(30000),
                headers: { authorization: 'Bearer ' + token, 'content-type': 'application/json' },
                body: JSON.stringify(payload),
              });
              if (!response.ok || response.headers.get('X-Grouper-success') !== 'T') {
                logger.warn('Grouper WS request failed', { path, status: response.status });
                throw new Error('Grouper WS request failed');
              }
              return await response.json() as T;
            }
            const input = { group: req.body?.group, id: req.body?.id, reason: req.body?.reason, action };
            const workflow = await ws<WorkflowResponse>('gshTemplateExec', { WsRestGshTemplateExecRequest: {
              configId: 'portalWorkflow', inputs: [{ name: 'gsh_input_request', value: JSON.stringify(input) }],
            } });
            const result = workflow.WsGshTemplateExecResult.wsOutput;
            if (result.status !== 200) {
              res.status(result.status === 400 ? 400 : 403).json({ error: result.status === 400 ?
                '사유는 1~500자로 입력하세요.' : '이 신청을 처리할 권한이 없거나 이미 처리됐습니다.' });
              return;
            }
            if (action !== 'list') { res.json({ ok: true }); return; }
            const groups = await ws<MembershipResponse>('subjects', { WsRestGetGroupsRequest: {
              subjectLookups: [{ subjectSourceId: 'ad', subjectId: result.subjectId }],
            } });
            const memberships = (groups.WsGetGroupsResults.results[0].wsGroups ?? [])
              .map((group: { name: string }) => group.name).filter((name: string) => name.startsWith('access:'));
            res.json({ memberships: [...new Set([...memberships, ...result.directory])].sort(),
              directory: result.directory, managed: result.managed, history: result.history,
              available: result.available, approvals: result.approvals });
          } catch {
            res.status(502).json({ error: 'Keycloak 또는 Grouper WS 요청을 완료하지 못했습니다.' });
          }
        });
        http.use(router);
        await scheduleNotifications(database, scheduler, notifications, logger);
      },
    });
  },
});
