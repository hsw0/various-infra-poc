type ReadProfile = (input: { action: 'profile'; login: string }) => Promise<Record<string, unknown>>;

function select(value: unknown, fields: string[]) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid profile fields');
  return Object.fromEntries(Object.entries(value).filter(([key]) => fields.includes(key)));
}

export async function employeeProfile(login: unknown, read: ReadProfile) {
  // Match the Backstage User names published by bootstrap/roster.py.
  const invalid = { status: 400, body: { error: '사내 아이디를 확인해 주세요.' } };
  if (typeof login !== 'string' || !/^[a-z][a-z0-9.-]{1,18}[a-z0-9]$/.test(login) || login.includes('..')) {
    return invalid;
  }
  const result = await read({ action: 'profile', login });
  if (result.status === 400) return invalid;
  if (result.status === 403) return { status: 403, body: { error: '직원 계정으로 로그인해 주세요.' } };
  if (result.status === 404) return { status: 404, body: { error: '직원 프로필을 찾을 수 없습니다.' } };
  const { employee, profile, directory, accounts } = result;
  if (result.status !== 200 || result.login !== login || typeof employee !== 'string' ||
      (accounts != null && !Array.isArray(accounts))) {
    throw new Error('Invalid Grouper profile response');
  }
  // Keep this public projection separate from the employee's own portal response.
  return { status: 200, body: {
    login, employee,
    profile: select(profile, ['mail', 'displayName', 'title', 'department', 'businessCategory',
      'objectSid', 'objectGUID', 'mS-DS-ConsistencyGuid']),
    directory: select(directory, ['division', 'department', 'team']),
    accounts: accounts?.map(account => select(account, ['service', 'name', 'directory', 'id'])) ?? null,
  } };
}
