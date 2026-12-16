const assert = require('node:assert/strict');
const { launchBrowser, readAccounts } = require('./browser.cjs');

const home = 'https://grouper.poc.localhost:8443/';
const accounts = readAccounts();

(async () => {
  const browser = await launchBrowser();
  try {
    const login = async (email) => {
      const page = await browser.newPage();
      await page.goto(home);
      await page.locator('[name=username]').fill(email);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('[type=password]').fill(accounts[email]);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('#leftMenuMyGroupsLink').waitFor();
      return page;
    };
    const open = async (page, template) => {
      await page.goto(home + 'grouper/grouperUi/app/UiV2Main.indexGshSimplifiedUi' +
        '?operation=UiV2Template.newTemplateSimplifiedUi&templateType=' + template);
    };
    const alice = await login('alice@example.org');
    const reviewer = await login('jiwon.kwon@example.org');
    await alice.locator('#leftMenuMyGroupsLink').click();
    await alice.getByRole('tab', { name: 'My memberships' }).click();
    await alice.locator('#myGroupsResultsId').getByRole('link', { name: 'VPN', exact: true }).click();
    await alice.getByText('alice Demo', { exact: true }).first().waitFor();
    const submit = async (page, amount) => {
      await open(page, 'expenseSubmit');
      for (const [key, value] of Object.entries({ amount, purpose: '회식비', reason: '팀 저녁 식사' })) {
        await page.locator('[name=config_gsh_input_' + key + ']').fill(String(value));
      }
      await page.locator('#filterSubmitId').click();
      const message = await page.getByText(/운영비 신청 #\d+ 접수/).last().innerText();
      return message.match(/#(\d+)/)[1];
    };
    const decide = async (page, id, action, expected) => {
      await open(page, 'expenseDesk');
      await Promise.all([
        page.waitForResponse((r) => r.request().method() === 'POST' &&
          r.url().includes('UiV2Template.newTemplateSimplifiedUi')),
        page.locator('[name=config_gsh_input_action]').selectOption({ label: action }),
      ]);
      await page.waitForFunction(() => window.jQuery.active === 0);
      await page.locator('[name=config_gsh_input_id]').fill(id);
      await page.locator('#filterSubmitId').click();
      await page.getByText(expected, { exact: false }).last().waitFor();
    };
    const id = await submit(alice, 500000);
    const second = await submit(alice, 120000);
    const above = await submit(alice, 500001);
    const own = await submit(reviewer, 1);
    const denied = '처리할 수 없는 신청입니다.';
    await decide(reviewer, above, '승인', denied);
    await decide(reviewer, own, '승인', denied);
    await decide(reviewer, id, '승인', '#' + id + ' 승인');
    await decide(reviewer, id, '반려', denied);
    await decide(reviewer, second, '반려', '#' + second + ' 반려');
    await open(alice, 'expenseHistory');
    await alice.locator('#filterSubmitId').click();
    await alice.getByText('#' + id + ' · 500000원 · 회식비 · 팀 저녁 식사 · 승인', { exact: false }).last().waitFor();
    assert(await alice.getByText('#' + second + ' · 120000원 · 회식비 · 팀 저녁 식사 · 반려', { exact: false }).count());
    console.log('Expense submission, approval, rejection and limit verified');
  } finally {
    await browser.close();
  }
})().catch((err) => { console.error(err.message); process.exitCode = 1; });
