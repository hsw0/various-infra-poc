import { coreServices, createBackendPlugin } from '@backstage/backend-plugin-api';
import { notificationService } from '@backstage/plugin-notifications-node';
import express from 'express';
import { recentHistory } from './history.ts';
import { scheduleNotifications } from './notifications.ts';
import { employeeProfile } from './profile.ts';

type Result = { status: number; [key: string]: unknown };
type TemplateResponse = { WsGshTemplateExecResult: { wsOutput: Result } };
const operations = ['/request', '/approve', '/reject', '/cancel', '/return', '/preview', '/apply'];

export default createBackendPlugin({
  pluginId: 'groups',
  register(env) {
    env.registerInit({
      deps: { http: coreServices.httpRouter, config: coreServices.rootConfig, logger: coreServices.logger,
        database: coreServices.database, scheduler: coreServices.scheduler, notifications: notificationService },
      async init({ http, config, logger, database, scheduler, notifications }) {
        const endpoint = config.getString('grouper.wsUrl');
        const tokenEndpoint = config.getString('grouper.tokenEndpoint');
        const oidc = config.getConfig('auth.providers.oidc').getConfig(config.getString('auth.environment'));
        const clientId = oidc.getString('clientId');
        const clientAuth = Buffer.from(clientId + ':' + oidc.getString('clientSecret')).toString('base64');
        // The public contract accepts a world access token. Keycloak authenticates it during exchange.
        http.addAuthPolicy({ path: '/', allow: 'unauthenticated' });
        const router = express.Router();
        router.use(express.json({ limit: '8kb' }));
        router.use(async (req, res) => {
          const action = req.method === 'GET' && req.path === '/' ? 'list' :
            req.method === 'GET' && req.path === '/profile' ? 'profile' :
            req.method === 'POST' && operations.includes(req.path) ? req.path.slice(1) : undefined;
          if (!action) { res.sendStatus(404); return; }
          try {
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
                // The first list request compiles both GSH templates after a Grouper restart.
                method: 'POST', redirect: 'error', signal: AbortSignal.timeout(action === 'list' ? 60_000 : 30_000),
                headers: { authorization: 'Bearer ' + token, 'content-type': 'application/json' },
                body: JSON.stringify(payload),
              });
              if (!response.ok || response.headers.get('X-Grouper-success') !== 'T') {
                logger.warn('Grouper WS request failed', { path, status: response.status });
                throw new Error('Grouper WS request failed');
              }
              return await response.json() as T;
            }
            async function run(configId: 'portalWorkflow' | 'portalLicenses', value: string) {
              const response = await ws<TemplateResponse>('gshTemplateExec', { WsRestGshTemplateExecRequest: {
                configId, inputs: [{ name: 'gsh_input_request', value }],
              } });
              return response.WsGshTemplateExecResult.wsOutput;
            }
            if (action === 'profile') {
              const { status, body } = await employeeProfile(req.query.login,
                input => run('portalWorkflow', JSON.stringify(input)));
              res.status(status).json(body);
              return;
            }
            const { group, id, reason, seat, cents, digest, confirmEmpty, confirmationCode, expectedSubjectId,
              expectedSeat, expectedCents, decisionReason } = req.body ?? {};
            // Route by namespace only. Grouper checks the exact group against its published catalog.
            const isLicense = typeof group === 'string' && /^app:[^:]+:users$/.test(group);
            if (action === 'request' && (typeof reason !== 'string' || !reason.trim() || reason.trim().length > 500)) {
              res.status(400).json({ error: '신청 사유를 1~500자로 입력해 주세요.' });
              return;
            }
            if (action === 'reject' && decisionReason !== undefined &&
                (typeof decisionReason !== 'string' || !decisionReason.trim() || decisionReason.trim().length > 500)) {
              res.status(400).json({ error: '반려 사유를 1~500자로 입력하거나 비워 두세요.' });
              return;
            }
            const limit = action === 'list' ? req.query.historyLimit : undefined;
            if (limit !== undefined && (typeof limit !== 'string' || !/^[1-9]\d*$/.test(limit) || Number(limit) > 2147483646)) {
              res.status(400).json({ error: 'historyLimit에는 양의 정수를 입력해 주세요.' });
              return;
            }
            const input = action === 'list' ? { action, historyLimit: limit ? Number(limit) + 1 : undefined } : {
              action, group, id, reason, seat, cents, digest, confirmEmpty, confirmationCode,
              expectedSubjectId, expectedSeat, expectedCents,
              decisionReason: action === 'reject' ? decisionReason?.trim() : undefined,
            };
            const value = JSON.stringify(input);
            if (value.length > 4096 || (action !== 'list' && typeof group !== 'string')) {
              res.status(400).json({ error: '신청 내용을 확인해 주세요.' });
              return;
            }
            if (action === 'list') {
              const [workflow, licenses] = await Promise.all([run('portalWorkflow', value), run('portalLicenses', value)]);
              if (workflow.status !== 200 || licenses.status !== 200) {
                res.status(403).json({ error: '직원 계정으로 로그인해 주세요.' });
                return;
              }
              const { status: _workflowStatus, ...access } = workflow;
              const { status: _seatStatus, ...seats } = licenses;
              if (limit && Array.isArray(access.history) && Array.isArray(seats.history)) {
                const page = recentHistory(access.history, seats.history, Number(limit));
                access.history = page.history;
                seats.history = page.seatHistory;
                access.historyHasMore = page.historyHasMore;
              }
              res.json({ ...access, licenses: seats });
              return;
            }
            const { status, ...data } = await run(isLicense ? 'portalLicenses' : 'portalWorkflow', value);
            if (status === 200) res.json({ ok: true, ...data });
            else if (status === 400) res.status(400).json({ error: '좌석 종류와 월 예산을 확인해 주세요.' });
            else if (status === 409 && data.workflowPending) res.status(409).json({
              error: '승인 결과를 기록하고 있습니다. 잠시 후 업무 도구에서 다시 확인해 주세요.',
            });
            else if (status === 409 && data.eligibilityChanged) res.status(409).json({
              error: '신청자가 현재 신청 조건을 충족하지 않습니다. 소속을 확인한 뒤 반려해 주세요.',
            });
            else if (status === 409 && data.returnBatchFull) res.status(409).json({
              error: '먼저 승인한 반납이 반영되면 이 신청을 승인할 수 있습니다. 승인함에서 반영 상태를 확인해 주세요.',
            });
            else if (status === 409 && isLicense && action === 'request') res.status(409).json({
              error: '현재 좌석과 월 예산, 신청 자격 또는 대기 중인 신청을 확인하고 다시 신청해 주세요.',
            });
            else if (status === 409 && isLicense && action === 'approve') res.status(409).json({
              error: '신청자의 좌석이나 월 예산, 재직 상태가 바뀌었습니다. 새로 고침 후 다시 확인해 주세요.',
            });
            else if (status === 409) res.status(409).json({
              error: '상태가 바뀌었거나 추가 확인이 필요합니다. 새로 고침 후 다시 확인해 주세요.',
            });
            else res.status(403).json({ error: '처리할 권한이 없거나 이미 처리한 신청입니다.' });
          } catch (error) {
            logger.warn('Grouper portal request failed', {
              action, reason: error instanceof Error ? error.name : 'unknown',
            });
            if (action === 'profile') {
              res.status(502).json({ error: '직원 프로필을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.' });
              return;
            }
            const page = ['approve', 'reject'].includes(action) ? '승인함' :
              ['preview', 'apply'].includes(action) ? '좌석 배정' : action === 'return' ? '업무 도구' : '내 신청';
            res.status(502).json({ error: action === 'list'
              ? '권한과 좌석 정보를 불러오지 못했습니다. 잠시 후 새로 고침해 주세요.'
              : `잠시 후 ${page}에서 처리 결과를 확인해 주세요.` });
          }
        });
        http.use(router);
        await scheduleNotifications(database, scheduler, notifications, logger);
      },
    });
  },
});
