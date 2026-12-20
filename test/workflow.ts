import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { launchBrowser, readAccounts, reportError } from './browser.ts';
import { application, applications } from './permissions.ts';
import { adIdentifiers } from './ad-profile.ts';

const base = 'https://grouper.poc.localhost:8443';

async function main() {
  const args = process.argv.slice(2);
  const usage = 'node test/workflow.ts USER TOOL [APPLICANT]';
  if (args.includes('--help') || args.includes('-h')) return console.log(usage);
  const [person, target, requestedApplicant] = args;
  assert(person && target && args.length <= 3, usage);
  const tool = application(target);
  const defaultApplicant = tool.group === applications().find(item => !item.eligible)?.group ? 'alice' : 'minji.kim';
  const reviewer = tool.approvers.includes(person);
  const applicant = requestedApplicant || (reviewer ? defaultApplicant : person);
  const accounts = readAccounts();
  assert(Object.hasOwn(accounts, applicant + '@example.org'));
  assert(person === applicant || reviewer);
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
      await page.goto(base + groupView + '&groupName=' + encodeURIComponent(tool.group));
      await page.getByText('Group actions', { exact: true }).click();
      await page.getByText('Join group', { exact: true }).click();
      await page
        .locator('textarea:visible')
        .first()
        .fill(tool.title + ' 업무를 수행하기 위해 신청합니다.');
      await page.getByRole('button', { name: 'Submit' }).click();
      await page.getByText(/Your request to join this group has been sent/).waitFor();
      console.log('Request submitted');
    } else {
      await page.goto(
        base + '/grouper/grouperUi/app/UiV2Main.index?operation=UiV2GrouperWorkflow.formsWaitingForApproval',
      );
      const { consistencyGuid } = adIdentifiers(applicant);
      const query = (sql: string) => execFileSync(
        process.env.CONTAINER_ENGINE || './scripts/k8s/engine.py',
        ['exec', '-T', 'postgres', 'psql', '-XqAtw', '-U', 'postgres', '-d', 'grouper',
          '-v', 'ON_ERROR_STOP=1', '-v', 'group=' + tool.group, '-v', 'applicant=' + consistencyGuid],
        { input: sql, encoding: 'utf8' },
      ).trim();
      // A cached row for the same employee and title may be an earlier, completed request.
      const id = query(`SELECT id FROM ext.portal_workflow_applications
        WHERE group_name = :'group' AND applicant = :'applicant' AND state IN ('initiate', 'groupManager');`);
      assert.match(id, /^[a-f0-9]{32}$/i, 'Expected exactly one pending request for ' + applicant + ' in ' + target);
      const instance = `a[href*="UiV2GrouperWorkflow.viewInstance"][href*="attributeAssignId=${id}"]`;
      const subject = page.locator(`a[href*="&subjectId=${consistencyGuid}&"][href*="sourceId=ad"]`);
      const row = page
        .getByRole('row')
        .filter({ has: page.getByRole('cell', { name: tool.title, exact: true }) })
        .filter({ has: subject })
        .filter({ has: page.locator(instance) });
      // Grouper caches a reviewer's pending forms for up to five minutes.
      for (let i = 0; i < 36; i++) {
        try {
          await row.waitFor({ timeout: 10_000 });
          break;
        } catch (error) {
          if (!(error instanceof Error && error.name === 'TimeoutError') || i === 35) throw error;
          await page.reload();
        }
      }
      await row.locator('[aria-haspopup=true]').click();
      await row.locator(instance).click();
      await page.getByRole('button', { name: 'Approve', exact: true }).click();
      await page.getByText('Workflow was approved successfully').waitFor();
      console.log('Request approved');
      const sql = `SELECT count(*) FROM grouper.grouper_memberships_v
        WHERE list_name = 'members' AND group_name = :'group' AND subject_id = :'applicant';`;
      await page.waitForFunction(() => document.readyState === 'complete');
      for (let i = 0; i < 30; i++) {
        if (query(sql) === '1') return;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      throw Error('Approved membership missing for ' + applicant + ' in ' + target);
    }
  } finally {
    await browser.close();
  }
}

main().catch(reportError);
