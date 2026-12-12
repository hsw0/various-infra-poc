import http from 'k6/http';
import { Counter, Trend } from 'k6/metrics';

const host = 'httpbun.poc.localhost';
const url = `https://${host}:8443/robots.txt`;
const robots = 'User-agent: *\nDisallow: /deny\nDisallow: /mix/\nDisallow: /run/';
const success = new Counter('robots_ok');
const latency = new Trend('robots_ok_ms', true);
const overflow = new Counter('robots_503');
const limited = new Counter('robots_429');
const other = new Counter('robots_other');
const rate = Number(__ENV.RATE || 0);
const vus = Number(__ENV.CLIENTS || (rate ? 64 : 8));
const duration = __ENV.WINDOW || '10s';

export const options = {
  hosts: { [host]: '127.0.0.1' },
  insecureSkipTLSVerify: true,
  maxRedirects: 0,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    robots: rate
      ? { executor: 'constant-arrival-rate', rate, timeUnit: '1s', preAllocatedVUs: vus, duration }
      : { executor: 'constant-vus', vus, duration },
  },
  thresholds: { robots_other: ['count==0'], robots_ok: ['count>0'] },
};

function valid(r) {
  return r.status === 200 && r.proto === 'HTTP/2.0' && r.body === robots;
}

export function setup() {
  const r = http.get(url);
  if (!valid(r)) throw new Error(`Expected HTTPbun robots.txt over HTTP/2, got ${r.status} ${r.proto}`);
}

export default function () {
  const r = http.get(url, { timeout: '3s' });
  if (valid(r)) {
    success.add(1);
    latency.add(r.timings.duration);
  } else if (r.status === 503) {
    overflow.add(1);
  } else if (r.status === 429) {
    limited.add(1);
  } else {
    other.add(1);
  }
}
