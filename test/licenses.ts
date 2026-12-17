import assert from 'node:assert/strict';
import type { Browser, Page } from 'playwright';
import { launchBrowser, readAccounts, reportError } from './browser.ts';
import { licenseOperators, products } from './permissions.ts';

const home = 'https://grouper.poc.localhost:8443/';
const app = home + 'grouper/grouperUi/app/UiV2Main.index';
const desk = app + 'GshSimplifiedUi?operation=UiV2Template.newTemplateSimplifiedUi&templateType=licenseDesk';
const accounts = readAccounts();
const actionField = '[name=config_gsh_input_action]';
const idField = '[name=config_gsh_input_id]';

async function login(browser: Browser, user: string) {
  const email = user + '@example.org';
  assert.ok(accounts[email], 'Missing demo account for ' + user);
  const page = await browser.newPage();
  page.setDefaultTimeout(90000);
  await page.goto(home);
  await page.locator('[name=username]').fill(email);
  await page.locator('[type=submit]:visible').first().click();
  await page.locator('[type=password]').fill(accounts[email]);
  await page.locator('[type=submit]:visible').first().click();
  await page.locator('#leftMenuMyGroupsLink').waitFor();
  return page;
}

async function checkGroup(page: Page, service: string) {
  const name = 'app:' + service + ':users';
  await page.goto(app + '?operation=UiV2Group.viewGroup&groupName=' + encodeURIComponent(name));
  await page.getByRole('tab', { name: 'Members', exact: true }).click();
  await page.locator('#groupFilterFormId').waitFor();
  assert.equal(await page.locator('#groupIdPath').textContent(), name);
  // New installations have no seats. Opening the add form checks update rights without enrolling anyone.
  await page.locator('#show-add-block').click();
  await page.locator('#add-members-form').waitFor();
}

async function run(page: Page, label: string, id: string, expected: RegExp) {
  await page.goto(desk);
  // Initial rendering and changing the dropdown both POST to the same template endpoint.
  const action = page.locator(actionField);
  await action.waitFor();
  await page.waitForFunction(() => window.jQuery?.active === 0);
  await Promise.all([
    page.waitForResponse(response => response.request().method() === 'POST' &&
      response.url().includes('UiV2Template.newTemplateSimplifiedUi')),
    action.selectOption({ label }),
  ]);
  await page.waitForFunction(() => window.jQuery?.active === 0);
  if (label === '조회') await page.getByText('변경표 번호 또는 반납 확인 코드').first().waitFor();
  await page.locator(idField).fill(id);
  await page.locator('#filterSubmitId').click();
  await page.getByText(expected).first().waitFor();
}

async function main() {
  const operators = licenseOperators();
  const targets = products().filter(product => product.seats);
  const employeeLogin = ['alice', 'minji.kim', 'hana.lee'].find(user => !operators.includes(user));
  assert.ok(operators.length && employeeLogin, 'Configure a license operator and a separate demo employee');
  const browser = await launchBrowser();
  try {
    const employee = await login(browser, employeeLogin);
    await employee.goto(desk);
    await employee.getByText(/not a member of .*app:license:operators/i).first().waitFor();
    assert.equal(await employee.locator(actionField + ', ' + idField).count(), 0);
    await employee.close();

    for (const user of operators) {
      const page = await login(browser, user);
      await run(page, '조회', '', /조회할 변경표가 없습니다|SHA-256 [0-9a-f]{64}/);
      const report = await page.locator('body').innerText();
      for (const row of report.split('\n')) {
        // The operator sees the login, even though the decision and the ledger use AD subject IDs.
        const displayed = row.match(/· (?:마지막 사용자|한도 초과 대상자|승인) (\S+)/)?.[1] ??
          row.match(/^(\S+) · (?:추가|변경|회수|확인 필요) · /)?.[1];
        if (displayed) assert.doesNotMatch(displayed, /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i);
        if (row.includes('· 마지막 사용자 ')) assert.match(row, /반납 확인 코드 [A-F0-9]{6}-[A-F0-9]{6}/);
        if (row.includes('· 한도 초과 대상자 ')) assert.match(row, /개별 반납 코드 R-[A-F0-9]{12}|월 예산 원장 읽기 전용/);
      }
      const plans = [...report.matchAll(/#(\d+) · (.+?) · \d+건 \(회수 /g)]
        .map(([, id, title]) => ({ id, title }));
      if (report.includes('SHA-256')) {
        assert.ok(plans.some(({ title }) => targets.some(product =>
          title === product.name + (product.fulfillment === 'groupBudget' ? ' 월 예산' : ' 좌석'))));
      }
      if (user === operators[0]) {
        for (const { id } of targets) await checkGroup(page, id);
        // Exercise the safeguards without expiring or approving a real Figma plan.
        await run(page, 'Figma 변경표 생성', '1', /새 변경표를 만들려면 번호를 비우세요/);
        await run(page, '승인', 'figma', /변경표 번호를 입력하세요/);
        await run(page, '반영 및 재시도', 'chatgpt', /변경표 번호를 입력하세요/);
        await run(page, 'Figma 마지막 좌석 반납 확인', 'figma', /해당 서비스의 반납 확인 코드를 입력하세요/);
        await run(page, '초과 반납 1건 확정 · figma', '012345-ABCDEF', /R-로 시작하는 개별 반납 코드를 입력하세요/);
        for (const { id, name } of targets.filter(product => product.fulfillment === 'groupBudget')) {
          await run(page, '마지막 예산 해제 확인 · ' + id, 'not-a-code', /해당 서비스의 반납 확인 코드를 입력하세요/);
          await run(page, '초과 반납 1건 확정 · ' + id, '', /R-로 시작하는 개별 반납 코드를 입력하세요/);
          const budget = plans.find(({ title }) => title === name + ' 월 예산');
          if (budget) await run(page, '승인', budget.id, /Figma 변경표 번호를 입력하세요/);
        }
      }
      await page.close();
    }
    console.log('Verified Grouper desk operators, display logins, service budgets, Figma plans and return safeguards');
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
