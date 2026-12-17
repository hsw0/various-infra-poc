import assert from 'node:assert/strict';
import { launchBrowser, reportError } from './browser.ts';

const origin = 'https://mail.poc.localhost:8443';

async function main() {
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage();
    const res = await page.goto(origin + '/');
    assert.equal(res?.status(), 200);
    await page.getByText('Inbox', { exact: true }).first().waitFor({ state: 'attached' });
    assert.equal(new URL(page.url()).pathname, '/');
    const response = await page.evaluate(async () => {
      const r = await fetch('/api/v1/messages');
      const data: unknown = await r.json();
      if (!data || typeof data !== 'object' || !('total' in data) || typeof data.total !== 'number') {
        throw new Error('Expected a Mailpit message count');
      }
      return { status: r.status, total: data.total };
    });
    assert.equal(response.status, 200);
    console.log('Mailpit inbox and messages API:', response);
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
