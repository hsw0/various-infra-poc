const { createHash, X509Certificate } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { chromium } = require('playwright');
const runtime = require('./poc-runtime.cjs');

function launchBrowser() {
  const certificate = new X509Certificate(runtime('gateway-cert'));
  const pin = createHash('sha256')
    .update(certificate.publicKey.export({ type: 'spki', format: 'der' }))
    .digest('base64');
  return chromium.launch({
    executablePath: process.env.CHROMIUM || '/usr/bin/chromium',
    args: ['--no-sandbox', '--ignore-certificate-errors-spki-list=' + pin],
  });
}

function readAccounts(file = 'demo-accounts') {
  return Object.fromEntries(readFileSync('.local/' + file, 'utf8').trim().split('\n')
    .map(line => line.split(' ')));
}

module.exports = { launchBrowser, readAccounts };
