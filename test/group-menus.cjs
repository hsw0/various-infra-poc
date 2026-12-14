const assert = require('node:assert/strict');
const { launchBrowser, readAccounts } = require('./browser.cjs');

const accounts = readAccounts();

(async () => {
  const browser = await launchBrowser();
  try {
    for (const login of ['alice', 'minji.kim', 'bob']) {
      const data = login === 'minji.kim';
      const manager = login === 'bob';
      const page = await browser.newPage();
      await page.goto('https://grouper.poc.localhost:8443/');
      const email = login + '@example.org';
      await page.locator('[name=username]').fill(email);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('[type=password]').fill(accounts[email]);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('#leftMenuMyGroupsLink').click();
      if (manager) {
        await page.getByRole('tab', { name: 'Groups I manage' }).click();
        await page.locator('#myGroupsResultsId').getByText('VPN', { exact: true }).first().waitFor();
        await page.close();
        continue;
      }
      await page.getByRole('tab', { name: 'Groups I can join' }).click();
      const immediate = page.locator('#myGroupsResultsId');
      await immediate.getByText('Community', { exact: true }).first().waitFor();
      assert.equal(await immediate.getByText('DataLab', { exact: true }).count() > 0, data);
      for (const group of ['Equipment', 'IncidentReview']) {
        assert.equal(await page.getByRole('link', { name: group, exact: true }).count(), 0);
      }
      await page.close();
    }
    console.log('Verified native group discovery for Alice, Data staff and Bob');
  } finally {
    await browser.close();
  }
})().catch((err) => { console.error(err.message); process.exitCode = 1; });
