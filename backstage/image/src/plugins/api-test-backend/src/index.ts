import { coreServices, createBackendPlugin } from '@backstage/backend-plugin-api';
import { lookup } from 'node:dns/promises';
import { readFile } from 'node:fs/promises';
import { isIP } from 'node:net';
import { pipeline } from 'node:stream/promises';
import { fetch, Headers } from 'undici';
import { parseAllDocuments } from 'yaml';

export default createBackendPlugin({
  pluginId: 'api-test',
  register(env) {
    env.registerInit({
      deps: { router: coreServices.httpRouter, auth: coreServices.httpAuth, config: coreServices.rootConfig },
      async init({ router, auth, config }) {
        const catalog = await readFile(config.getString('apiTest.catalog'), 'utf8');
        const trustedProxy = config.getString('apiTest.trustedProxy');
        const targets = parseAllDocuments(catalog).flatMap(doc => {
          const { name, annotations } = doc.toJS().metadata;
          if (!annotations?.['portal.example.org/test-upstream']) return [];
          const server = new URL(annotations['portal.example.org/test-server']);
          const upstream = new URL(annotations['portal.example.org/test-upstream']);
          return [{ name, prefix: server.pathname, origin: upstream.origin, server }];
        });
        router.use(async (req, res, next) => {
          try {
            await auth.credentials(req, { allow: ['user'] });
            const path = req.url.split('?')[0];
            const target = targets.find(({ name, prefix }) =>
              path === '/' + name + prefix || path.startsWith('/' + name + prefix + '/'));
            if (!target || /(?:^|\/)\.{1,2}(?:\/|$)|\\|%(?:25|2e|2f|5c)/i.test(path)) {
              res.sendStatus(404);
              return;
            }
            if (!['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'QUERY'].includes(req.method)) {
              res.sendStatus(405);
              return;
            }
            const headers = new Headers();
            const peer = req.socket.remoteAddress?.replace(/^::ffff:/i, '') ?? '';
            if (!isIP(peer)) throw new Error('클라이언트 IP를 확인할 수 없습니다.');
            let hops = [peer];
            const client = req.get('x-forwarded-for');
            if (client && isIP(client) && (await lookup(trustedProxy, { all: true })).some(ip => ip.address === peer)) {
              hops = [client, peer];
            }
            headers.set('x-forwarded-for', hops.join(', '));
            headers.set('x-forwarded-host', target.server.host);
            headers.set('x-forwarded-proto', target.server.protocol.slice(0, -1));
            headers.set('x-forwarded-port', target.server.port || (target.server.protocol === 'https:' ? '443' : '80'));
            headers.set('forwarded', hops.map((ip, index) => {
              const address = isIP(ip) === 6 ? '"[' + ip + ']"' : ip;
              return 'for=' + address + (index === 0 && hops.length === 2 ? ';proto=https' : ';proto=http');
            }).join(', '));
            for (const name of ['accept', 'content-type', 'if-match', 'if-none-match']) {
              const value = req.get(name);
              if (value) headers.set(name, value);
            }
            const bearer = req.get('x-api-authorization');
            if (bearer) headers.set('authorization', bearer);
            const controller = new AbortController();
            res.on('close', () => controller.abort());
            const upstream = await fetch(target.origin + req.url.slice(target.name.length + 1), {
              method: req.method, headers, redirect: 'manual', signal: controller.signal,
              ...(['GET', 'HEAD'].includes(req.method) ? {} : { body: req, duplex: 'half' as const }),
            });
            res.status(upstream.status);
            res.set('Cache-Control', 'no-store');
            res.set('Content-Security-Policy', "default-src 'none'; sandbox");
            res.set('X-Content-Type-Options', 'nosniff');
            for (const name of ['content-type', 'etag', 'www-authenticate']) {
              const value = upstream.headers.get(name);
              if (value) res.set(name, value);
            }
            if (upstream.body) await pipeline(upstream.body, res);
            else res.end();
          } catch (error) {
            next(error);
          }
        });
      },
    });
  },
});
