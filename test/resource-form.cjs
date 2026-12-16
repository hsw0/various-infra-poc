const { launchBrowser, readAccounts } = require('./browser.cjs');

const url =
  'https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.indexGshSimplifiedUi' +
  '?operation=UiV2Template.newTemplateSimplifiedUi&templateType=myResourceAccess';
const accounts = readAccounts();

(async () => {
  const browser = await launchBrowser();
  try {
    for (const [login, cases] of [
      [
        'minji.kim',
        [
          [0, null],
          [500000, 'allowed'],
          [500001, 'denied'],
        ],
      ],
      ['hana.lee', [[1, 'denied']]],
    ]) {
      const page = await browser.newPage();
      await page.goto(url);
      const email = login + '@example.org';
      await page.locator('[name=username]').fill(email);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('[type=password]').fill(accounts[email]);
      await page.locator('[type=submit]:visible').first().click();
      for (const [amount, expected] of cases) {
        await page.goto(url);
        await page.locator('[name=config_gsh_input_amount]').fill(String(amount));
        await page.locator('#filterSubmitId').click();
        const message = expected
          ? 'Expense approval: ' + expected
          : 'Enter a whole-won amount between 1 and 2147483647.';
        await page.waitForFunction((result) => document.body.innerText.includes(result), message);
        console.log(login, amount, expected || 'invalid amount');
      }
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
