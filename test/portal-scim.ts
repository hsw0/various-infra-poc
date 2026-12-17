import { spawnSync } from 'node:child_process';
import type { Page } from 'playwright';
import type { PortalData } from './portal-types.ts';
import { until } from './portal-ui.ts';
import { directories } from './permissions.ts';

function settings(service: string) {
  const match = directories().find(item => item.service === service);
  if (!match) throw new Error(service + ' 디렉터리를 찾을 수 없습니다.');
  return match;
}

// Keep even inactive accounts visible at zero memberships. The portal's access view only
// contains active memberships and cannot distinguish an empty account from a deleted one.
function readAccount(directory: string, employeeLogin: string) {
  const { workspace, directory: name } = settings(directory);
  const result = spawnSync(process.env.CONTAINER_ENGINE || 'docker', [
    'compose', 'exec', '-T', 'postgres', 'psql', '-XqAtw', '-U', 'postgres', '-d', 'scim',
    '-v', 'ON_ERROR_STOP=1', '-v', 'workspace=' + workspace, '-v', 'employeeLogin=' + employeeLogin, '-v', 'service=' + directory,
  ], {
    encoding: 'utf8', stdio: 'pipe', timeout: 30000,
    input: `BEGIN READ ONLY;
      SELECT u.id, u.active, count(g.id)
      FROM scim.workspaces w
      LEFT JOIN scim.scim_users u ON u.workspace_id = w.id AND lower(u.user_name) = lower(:'employeeLogin')
      LEFT JOIN scim.scim_group_memberships m ON (m.workspace_id, m.member_value) = (w.id, u.id)
      LEFT JOIN scim.scim_groups g ON (g.workspace_id, g.id) = (w.id, m.group_id)
        AND (g.display_name LIKE 'access:' || :'service' || ':%' OR g.display_name = 'app:' || :'service' || ':users')
      WHERE w.id = :'workspace'::uuid
      GROUP BY w.id, u.id, u.active;
      COMMIT;`,
  });
  // Never relay child output or an assertion diff containing a SCIM identifier.
  const match = result.status === 0 && /^([0-9a-f-]{36})?\|([tf]?)\|(\d+)$/.exec(result.stdout.trim());
  if (!match) throw new Error(name + ' 실습 DB에서 계정 상태를 확인할 수 없습니다.');
  if (match[1] && match[2] !== 't') throw new Error(name + ' 계정이 비활성화되었습니다.');
  return { id: match[1] || undefined, memberships: Number(match[3]) };
}

export function trackAccount(directory: string, employeeLogin: string, fresh: boolean) {
  const { directory: name } = settings(directory);
  const initial = readAccount(directory, employeeLogin);
  if (fresh && initial.id) throw new Error(name + ' 계정이 이미 있습니다. 다시 검사하려면 --fresh를 빼세요.');
  if (initial.memberships) throw new Error(name + '에 기존 권한이 있습니다. 빈 실습 계정으로 실행하세요.');
  let id = initial.id;
  return async (page: Page, expected: number, snapshot?: PortalData) => {
    const current = readAccount(directory, employeeLogin);
    if (expected > 0 && !current.id) throw new Error(name + ' 계정이 생성되지 않았습니다.');
    if (expected > 0) id ??= current.id;
    if (current.id !== id) throw new Error(name + ' 계정이 권한 변경 중 생성, 교체 또는 삭제되었습니다.');
    if (current.memberships !== expected) throw new Error(name + ' 디렉터리의 권한 수가 예상과 다릅니다.');

    // Grouper's account report may lag behind the membership view. Never print either ID.
    function matches({ login, accounts }: PortalData) {
      if (login !== employeeLogin) throw new Error(name + ' 신청자와 로그인한 직원이 다릅니다.');
      if (!Array.isArray(accounts)) return false;
      const rows = accounts.filter(account => account.service === directory);
      if (rows.length > 1) throw new Error(name + ' 계정이 포털에 중복 표시됩니다.');
      if (!current.id) return rows.length === 0;
      if (!rows.length) return false;
      if (rows[0].id !== current.id) throw new Error(name + ' 포털 계정과 SCIM 계정의 ID가 다릅니다.');
      return true;
    }
    if (!snapshot || !matches(snapshot)) {
      await until(page, matches, name + ' 포털 계정과 SCIM 계정 일치', 30_000);
    }
  };
}
