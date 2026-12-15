const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');
const { launchBrowser, readAccounts } = require('./browser.cjs');

const base = 'https://grouper.poc.localhost:8443';
const accounts = readAccounts();

(async () => {
  const person = process.argv[2];
  const target = process.argv[3];
  assert(['VPN', 'Reporting', 'RoomAAccess', 'ExpenseAccess', 'DataResearch'].includes(target));
  const defaultApplicant = target === 'VPN' ? 'alice' : 'minji.kim';
  const applicant = process.argv[4] || (person === 'bob' ? defaultApplicant : person);
  assert(Object.hasOwn(accounts, applicant + '@example.org'));
  assert(person === applicant || person === 'bob');
  const email = person + '@example.org';
  const browser = await launchBrowser();
  try {
    const page = await browser.newPage();
    let challenge = false;
    page.on('request', (request) => {
      const url = new URL(request.url());
      if (
        url.host === 'sso.poc.localhost:8443' &&
        url.pathname === '/realms/world/protocol/openid-connect/auth'
      ) {
        challenge ||=
          url.searchParams.get('code_challenge_method') === 'S256' &&
          !!url.searchParams.get('nonce') &&
          !!url.searchParams.get('state') &&
          url.searchParams.get('code_challenge')?.length === 43;
      }
    });
    await page.goto(base + '/');
    await page.locator('input[name=username]').fill(email);
    await page.locator('[type=submit]:visible').first().click();
    await page.locator('input[type=password]').fill(accounts[email]);
    await page.locator('[type=submit]:visible').first().click();
    await page.waitForFunction(() => document.body?.innerText.includes('Logged in as'));
    assert(challenge);
    const cookies = await page.context().cookies();
    const session = cookies.find((c) => c.name === 'JSESSIONID');
    assert(session?.httpOnly && session.secure && session.sameSite === 'Lax');
    console.log('OIDC login with nonce, state and S256:', person);
    if (person === applicant) {
      assert(new URL(page.url()).pathname.startsWith('/grouper/'));
      const groupView = '/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Group.viewGroup';
      await page.goto(base + groupView + '&groupName=access:' + target);
      await page.getByText('Group actions', { exact: true }).click();
      await page.getByText('Join group', { exact: true }).click();
      await page
        .locator('textarea:visible')
        .first()
        .fill(target + ' for integration test');
      await page.getByRole('button', { name: 'Submit' }).click();
      await page.getByText(/Your request to join this group has been sent/).waitFor();
      console.log('Request submitted');
    } else {
      await page.goto(
        base + '/grouper/grouperUi/app/UiV2Main.index?operation=UiV2GrouperWorkflow.formsWaitingForApproval',
      );
      const staff = readFileSync('ad/mounts/staff.psv', 'utf8').split('\n').map((line) => line.split('|'));
      const applicantName = staff.find(([login]) => login === applicant)?.[3] || applicant + ' Demo';
      const form = page
        .getByRole('row')
        .filter({ hasText: target })
        .filter({ hasText: applicantName })
        .locator('a[href*="UiV2GrouperWorkflow.viewInstance"]')
        .first();
      for (let i = 0; i < 36; i++) {
        try {
          await form.waitFor({ state: 'attached', timeout: 10000 });
          break;
        } catch {
          await page.reload();
        }
      }
      const row = form.locator('xpath=ancestor::tr');
      await row.locator('[aria-haspopup=true]').click();
      await form.click();
      await page.getByRole('button', { name: 'Approve', exact: true }).click();
      await page.getByText('Workflow was approved successfully').waitFor();
      console.log('Request approved');
      const sql =
        "select count(*) from grouper.grouper_memberships_v where list_name='members' and group_name='access:" +
        target +
        "' and subject_id='" +
        applicant +
        "'";
      await page.waitForFunction(() => document.readyState === 'complete');
      for (let i = 0; i < 30; i++) {
        const count = execFileSync(
          process.env.CONTAINER_ENGINE || 'docker',
          ['compose', 'exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'grouper', '-Atc', sql],
          { encoding: 'utf8' },
        ).trim();
        if (count === '1') return;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      throw Error('Approved membership missing for ' + applicant + ' in ' + target);
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
