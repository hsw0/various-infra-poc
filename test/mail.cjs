const assert = require('node:assert/strict');
const { launchBrowser } = require('./browser.cjs');

const origin = 'https://mail.poc.localhost:8443';

(async () => {
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage();
    const res = await page.goto(origin + '/');
    assert.equal(res.status(), 200);
    await page.getByText('Inbox', { exact: true }).first().waitFor({ state: 'attached' });
    assert.equal(new URL(page.url()).pathname, '/');
    const response = await page.evaluate(async () => {
      const r = await fetch('/api/v1/messages');
      return { status: r.status, total: (await r.json()).total };
    });
    assert.equal(response.status, 200);
    console.log('Mailpit inbox and messages API:', response);
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
