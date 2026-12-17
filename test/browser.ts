import { createHash, X509Certificate } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright';
import runtime from './poc-runtime.ts';

declare global {
  interface Window {
    jQuery?: { active: number };
  }
}

export function launchBrowser() {
  const certificate = new X509Certificate(runtime('gateway-cert'));
  const pin = createHash('sha256')
    .update(certificate.publicKey.export({ type: 'spki', format: 'der' }))
    .digest('base64');
  return chromium.launch({
    executablePath: process.env.CHROMIUM || '/usr/bin/chromium',
    args: ['--no-sandbox', '--ignore-certificate-errors-spki-list=' + pin],
  });
}

export function readAccounts(file = 'demo-accounts'): Record<string, string> {
  return Object.fromEntries(readFileSync('.local/' + file, 'utf8').trim().split('\n')
    .map(line => line.split(' ')));
}

export function reportError(error: unknown): void {
  const message = error instanceof Error ? error.message : String(error);
  console.error(message.replace(/(https?:\/\/[^\s?]+)\?[^\s]+/g, '$1'));
  process.exitCode = 1;
}
