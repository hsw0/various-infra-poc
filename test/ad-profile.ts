import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { isDeepStrictEqual } from 'node:util';
import { launchBrowser, readAccounts, reportError } from './browser.ts';
import runtime from './poc-runtime.ts';

const home = 'https://grouper.poc.localhost:8443/';
const profile = home + 'grouper/grouperUi/app/UiV2Main.index?operation=UiV2Subject.viewSubject&sourceId=ad';
const engine = process.env.CONTAINER_ENGINE || 'docker';

export type AdIdentity = { sid: string; guid: string; consistencyGuid: string; displayName: string };

// Decode the directory bytes independently of Grouper and Keycloak, including migrated accounts.
export function adIdentifiers(login: string): AdIdentity {
  const output = execFileSync(engine, ['compose', 'exec', '-T', 'ad', 'python3', '-', login], {
    encoding: 'utf8',
    input: `
import json, ldb, sys, uuid
from samba.auth import system_session
from samba.dcerpc.security import dom_sid
from samba.ndr import ndr_unpack
from samba.param import LoadParm
from samba.samdb import SamDB
config = LoadParm()
config.load_default()
db = SamDB(session_info=system_session(), lp=config)
(entry,) = db.search(base=db.domain_dn(), expression="(sAMAccountName=" + ldb.binary_encode(sys.argv[1]) + ")",
                     attrs=["objectSid", "objectGUID", "mS-DS-ConsistencyGuid", "displayName"])
print(json.dumps(dict(displayName=entry["displayName"][0].decode("utf-8"),
                      sid=str(ndr_unpack(dom_sid, entry["objectSid"][0])),
                      guid=str(uuid.UUID(bytes_le=entry["objectGUID"][0])),
                      consistencyGuid=str(uuid.UUID(bytes_le=entry["mS-DS-ConsistencyGuid"][0])))))
`,
  });
  return JSON.parse(output);
}

function subject(mail: string) {
  const login = mail.split('@')[0];
  return { login, mail, ...adIdentifiers(login) };
}

// Resolve labels from the deployed catalog, but read IDs directly from the SCIM server.
// Accounts can survive the return of the last group membership.
function directoryAccounts(logins: string[]) {
  const catalog = JSON.parse(runtime('permissions').toString()) as {
    directories: Record<string, { service: string; name: string; directory: string }>;
  };
  const workspaces = JSON.parse(execFileSync(engine, [
    'compose', 'exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'scim', '-XqAtw',
    '-v', 'ON_ERROR_STOP=1', '-v', 'logins=' + logins.join(','),
  ], {
    encoding: 'utf8',
    input: `select json_agg(json_build_object('name', w.name, 'ids', (
      select coalesce(json_object_agg(u.user_name, u.id), '{}')
      from scim.scim_users u
      where u.workspace_id = w.id and u.user_name = any(string_to_array(:'logins', ','))
    ))) from scim.workspaces w;`,
  })) as { name: string; ids: Record<string, string> }[];
  const directories = Object.values(catalog.directories);
  assert(directories.length > 0, 'Missing SCIM directories in the deployed catalog');
  return directories.map(({ service, name, directory }) => {
    const matches = workspaces.filter(workspace => workspace.name === directory);
    assert.equal(matches.length, 1, 'Expected one SCIM workspace for ' + service);
    const { ids } = matches[0];
    assert.equal(new Set(Object.values(ids)).size, Object.keys(ids).length, 'Duplicate user ID in ' + service);
    return { service, name, ids };
  });
}

export function profileReferences() {
  const users = ['admin', 'alice', 'bob', 'hana.lee'];
  const contractor = subject('seojin.yun@xwf.example.org');
  const directories = directoryAccounts([...users, contractor.login]);
  const people = [...users.map(user => subject(user + '@example.org')), contractor].map(person => {
    const accounts = directories.flatMap(({ service, name, ids }) => {
      const id = ids[person.login];
      return id ? [{ service, id, label: name + ' · ' + id }] : [];
    });
    if (person === contractor) assert.equal(accounts.length, 0, 'The contractor has no service accounts');
    return { ...person, accounts };
  });
  return { users, people };
}

async function main() {
  const accounts = readAccounts();
  accounts['admin@example.org'] = readAccounts('samba-admin').admin;
  const { users, people } = profileReferences();
  const browser = await launchBrowser();
  try {
    for (const user of users) {
      const page = await browser.newPage();
      page.setDefaultTimeout(90000);
      const email = user + '@example.org';
      await page.goto(home);
      await page.locator('[name=username]').fill(email);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('[type=password]').fill(accounts[email]);
      await page.locator('[type=submit]:visible').first().click();
      await page.locator('#leftMenuMyGroupsLink').waitFor();
      for (const person of people) {
        const lookup = person.login === user
          ? new URLSearchParams({ subjectId: person.consistencyGuid })
          : new URLSearchParams({ subjectIdentifier: person.login });
        await page.goto(profile + '&' + lookup);
        await page.waitForFunction((mail) => document.body.innerText.includes(mail) && window.jQuery?.active === 0,
          person.mail);
        const label = page.getByText(/^서비스 계정:?$/);
        const services = (await label.locator('xpath=../..').locator('.span10').innerText()).trim();
        const who = user + ' viewing ' + person.login;
        const entries = services === '—' ? [] : services.split(/\r?\n/).map(line => line.trim());
        const expected = person.accounts.map(account => account.label);
        assert(isDeepStrictEqual(entries.sort(), expected.sort()), 'Service account mismatch for ' + who);
        for (const [name, id] of [
          ['사내 아이디', person.login], ['이메일', person.mail],
          ['AD SID', person.sid], ['AD Object GUID', person.guid], ['AD Consistency GUID', person.consistencyGuid],
        ]) {
          const value = page.locator('.span2 > strong', { hasText: name }).locator('xpath=../..').locator('.span10');
          assert((await value.innerText()).trim() === id, name + ' mismatch for ' + who);
        }
      }
      await page.close();
    }
    console.log('Verified profiles by login and Consistency GUID for employees, colleagues and contractors');
  } finally {
    await browser.close();
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) main().catch(reportError);
