# Samba AD 도메인 설계와 직원 계정 운영

직원과 외주 인력의 프로필, 재직 여부와 소속은 AD에서 확인합니다. 이 실습에서는 [직원 명단](../ad/mounts/staff.psv)과 [외주 명단](../ad/mounts/contractors.psv)을 고친 뒤 저장소 루트에서 `./start.sh backstage`를 실행해 AD와 포털에 반영합니다. VPN 같은 앱의 권한은 [직원 포털](portal.md)에서 신청합니다.

| 하려는 일 | 먼저 확인할 곳 |
| --- | --- |
| 입사, 전보, 휴직, 복직, 퇴사 처리 | [명단 변경](#입사부터-퇴사까지-명단-관리) |
| 같은 이름의 계정이 같은 사람인지 확인 | [SID와 두 GUID](#동료의-sid와-guid) · [초기화 배치](ad-identity.md) |
| LDAP에서 프로필이나 그룹이 누락될 때 | [계정별 읽기 범위](#서비스-계정이-읽고-쓰는-정보) · [AD 권한 위임과 감사](ad-delegation.md) |
| 컴퓨터를 도메인에 연결 | [Windows와 EL10 가입·복구](domain-join.md) |

## 직원 한 명이 포털에 나타나기까지

김민지(`minji.kim`)는 Technology 본부 Data 부서의 Analytics 팀에서 일합니다. 신규 직원이 포털에 보이지 않으면 [시작 스크립트](../start.sh)가 처리하는 순서대로 점검하세요.

1. **명단을 바탕으로 AD 계정을 만듭니다.** [명단 검사](../bootstrap/roster.py)를 통과하면 재직 중인 직원의 이름과 메일로 Backstage 카탈로그를 만듭니다. [디렉터리 초기화](../bootstrap/directory.py)는 계정에 사번 `E0004`와 메일 `minji.kim@example.org`를 기록하고 김민지를 `Employee`, `division-Technology`, `department-Data`, `team-Analytics`에 추가합니다.
2. **Grouper가 영구 식별자를 부여합니다.** [식별자 초기화 작업](../grouper/mounts/connections/ad.properties)이 매분 사용자와 그룹을 확인합니다. `mS-DS-ConsistencyGuid`가 비어 있을 때만 `objectGUID`를 복사합니다. 새 환경에서 `./start.sh ad`만 실행하면 이 작업은 시작되지 않습니다. `sso`가 포함된 묶음으로 시작하면 스크립트가 AD를 준비한 뒤 [식별자 작업이 끝날 때까지](ad-identity.md#새-직원이-검색되지-않을-때) 기다립니다.
3. **Keycloak이 로그인 역할을 연결합니다.** Keycloak은 식별자가 있는 사용자와 그룹을 가져옵니다. 김민지는 `/ldap/Employee`를 통해 [Backstage와 Grouper에 로그인할 역할](../keycloak/mounts/realms/world/groups.yaml)을 받습니다. [그룹별 역할과 로그인 식별자](../keycloak/immutable-id.md)를 확인합니다.
4. **소속에 따라 신청 자격이 정해집니다.** [Grouper 조직 동기화](../grouper/mounts/scripts/organization.gsh)는 처음 시작할 때 한 번, 그 뒤로는 30초마다 AD의 조직 그룹, `Employee`, `Grouper Admin`을 `access:org`에 반영합니다. 김민지는 `access:org:department-Data` 소속이므로 데이터 연구 자료 열람을 신청할 수 있습니다.

김민지가 [VPN을 신청](workflows.md)하고 Bob이 승인하면 Grouper가 AD 그룹에 김민지를 추가합니다. [앱 권한 작업](../grouper/mounts/scripts/directory-groups.gsh)이 30초마다 Grouper의 `access:VPN`과 AD의 `Portal-VPN`을 대조합니다. AD 그룹에서 김민지를 찾을 수 있으면 [새 로그인](oidc.md#업무-도구별-로그인-확인)으로 권한을 확인합니다. [ChatGPT와 Figma 좌석](licenses.md)은 별도로 배정합니다.

## 입사부터 퇴사까지 명단 관리

두 명단은 `|`로 열을 구분합니다. **휴직·퇴사자의 행도 보존하세요.** 예를 들어 이하나의 사번은 `E0006`, 직속 상사는 한지수(`jisoo.han`)입니다.

```text
login|given|family|display|division|department|team|title|grade|job_family|manager|employee_id|status
hana.lee|하나|이|이하나|Technology|Data|Pipelines|Data Engineer|선임|개발자|jisoo.han|E0006|active
```

| 인사 변동 | 명단에서 할 일 | 적용 결과 |
| --- | --- | --- |
| 입사 | 새 사번과 로그인 ID로 행을 추가하고 `active`로 지정합니다. | 새 계정을 만들 때만 암호를 설정합니다. 재직 중인 직원은 `Employee`와 소속 그룹에 들어갑니다. |
| 전보 | 본부·부서·팀·직속 상사를 갱신합니다. | 명단에 따라 가입했던 이전 소속 그룹에서 직원을 뺍니다. 기존 앱 권한은 별도로 검토합니다. |
| 휴직 | `leave`로 바꿉니다. | AD 로그인을 차단하고 직원 그룹과 자동으로 가입한 소속 그룹에서 직원을 뺍니다. 계정과 이력은 남습니다. |
| 복직 | 현재 소속을 확인하고 `active`로 바꿉니다. | 휴직 처리로 중지한 계정만 자동으로 활성화합니다. 일반 앱 권한과 좌석은 다시 신청합니다. |
| 퇴사 | `departed`로 바꿉니다. | 접근 권한을 회수합니다. 명단에서 복직 처리나 계정 재사용을 할 수 없습니다. |

### 시작 전에 확인할 사항

- **사번과 로그인 ID**는 직원 명단과 외주 명단을 통틀어 각각 고유해야 합니다. 사번은 영문 대문자, 숫자, 하이픈을 조합해 16자 이내로 정합니다. 첫 글자에는 하이픈을 쓸 수 없습니다.
- **로그인 ID**는 이메일 주소와 Backstage 사용자 이름에도 쓰입니다. `minji.kim`처럼 3~20자로 정합니다. 영문 소문자로 시작하고 소문자나 숫자로 끝나야 합니다. 중간에는 점과 하이픈도 쓸 수 있지만 점은 연속으로 쓸 수 없습니다. 승인자와 좌석 운영자의 ID도 같은 규칙을 따릅니다.
- **기존 행**의 사번, 로그인 ID, 직원·외주 구분은 그대로 둡니다. `Missing roster row`가 나오면 빠진 행을 복원하고 상태를 명시합니다. AD 계정이 사라졌거나 `objectGUID`·사번이 바뀌었다면 원래 계정과 [`toolbox-state` PVC](../toolbox/config/storage.yaml)의 `kube/roster.json`, `directory-accounts.json`을 대조하세요. 이름만 같은 새 계정을 만들면 다른 AD 개체가 됩니다.
- **직속 상사 정보를 바꾸고 결재 업무를 인계합니다.** 예를 들어 Sofia Chen(`sofia.chen`)이 휴직하면 [외주 명단](../ad/mounts/contractors.psv)에서 류현(`hyeon.ryu`)의 `manager`를 박재(`jae.park`)로 바꿉니다. [권한 원장](../portal/config/permissions.yaml)에서도 Sofia가 맡았던 AWS **운영 환경 조회**의 승인자를 변경합니다. 상사·승인자·좌석 운영자는 재직 중인 직원 중에서 지정하고 [미결 건 인계](workflows.md#승인자-인계하기)도 확인하세요.

### 휴직과 복직 실습

**전용 실습 환경에서 진행하세요.** 이하나의 기존 권한이 회수되고 처리 중인 신청이 취소됩니다. 우선 명단을 바꾸지 않은 상태에서 아래 두 명령을 실행해 이하나의 Object GUID, Consistency GUID와 소속을 기록합니다.

```sh
./start.sh backstage
./poc exec ad samba-tool user show hana.lee \
  --attributes=employeeID,objectGUID,mS-DS-ConsistencyGuid,userAccountControl,memberOf
```

이제 [직원 명단](../ad/mounts/staff.psv)에서 `hana.lee` 행의 마지막 열만 `leave`로 바꿉니다. 위 두 명령을 다시 실행하고 휴직 전과 비교하세요.

1. 사번은 `E0006`으로 유지되고 `userAccountControl`에 계정 비활성화 비트(`2`)가 설정돼야 합니다. 기본 설정에서는 `userAccountControl` 값이 `512`에서 `514`로 바뀝니다. `memberOf`에서 `Employee`와 이전 소속이 빠집니다. Backstage 직원 명단과 `.local/demo-accounts`에서도 이하나의 계정이 사라집니다.
2. [Grouper](grouper-configuration.md#휴직과-퇴사-처리-확인)에서 미결 신청이 종료되고 권한이 회수됐는지 확인합니다. [연동 서비스](scim.md#휴직과-퇴사-처리-확인)에서는 이하나의 계정이 비활성화됐는지, 해당 계정이 모든 권한 그룹에서 빠졌는지 확인합니다. Figma 좌석과 ChatGPT 예산은 [원장](licenses.md)에서도 확인합니다. 기존 로그인 세션은 [Keycloak과 각 앱](../keycloak/immutable-id.md)에서 별도로 회수합니다.
3. `memberOf`에서 `Portal-VPN` 같은 앱 그룹이 빠지면 같은 행의 마지막 열을 `active`로 되돌리고 위 두 명령을 다시 실행합니다. 두 GUID가 이전과 같은지, AD 계정과 자동 가입 대상 서비스의 계정이 다시 활성화됐는지 확인합니다.

| 복직이 멈춘 이유 | 조치 |
| --- | --- |
| `AD group … still grants access` | 적용 중인 정책과 변경안에 있는 앱 그룹을 모두 확인합니다. `leave` 상태로 `./start.sh backstage`를 다시 실행해 권한 회수를 마친 뒤 복직을 처리합니다. |
| `AD account disabled outside the roster` | `directory-accounts.json`에서 해당 개체의 `resume_on_return` 기록을 확인합니다. 휴직 전에 이미 계정을 중지했거나 중지 결과가 기록되지 않았다면 계정은 자동으로 활성화되지 않습니다. 담당자가 사유와 승인 여부를 확인해 기존 AD 계정을 활성화한 뒤 다시 적용합니다. |

### 직원이 팀을 옮기면

명단을 갱신하고 `./start.sh backstage`를 실행합니다. 다음 명령으로 조회한 메일과 소속을 Backstage의 [김민지 프로필](https://backstage.poc.localhost:8443/catalog/default/user/minji.kim)과 대조합니다.

```sh
./poc exec ad samba-tool user show minji.kim --attributes=mail,department,manager,memberOf
```

부서·직급·직무·직책은 각각 `department`, `personalTitle`, `businessCategory`, `title`에 기록합니다. `manager`에는 상사의 AD 경로(DN)가 들어갑니다. 자동으로 추가한 구성원과 그룹의 `objectGUID`는 `toolbox-state` PVC의 `directory-memberships.json`에 남습니다. 수동으로 추가한 구성원과 빈 팀은 유지합니다.

김민지가 Data 부서를 떠나면 데이터 연구 자료 열람을 새로 신청할 수 없습니다. 이미 받은 권한은 여전히 필요한지 확인하고 [불필요한 권한을 반납](portal.md#신청을-바꾸거나-반납하기)합니다.

## 계정 종류와 조회 범위

[도메인 초기화](../ad/mounts/ad.sh) 스크립트는 `DC=directory,DC=poc,DC=test` 아래에 `OU=World`를 만들고 그 안에 다음 세 OU를 구성합니다. 직원과 외주 인력의 사용자 로그인 이름(UPN)은 메일 주소와 같습니다.

| 위치 | 기본 구성 | 관리 기준 |
| --- | --- | --- |
| `OU=Users` | 직원 23명, 외주 인력 5명 | 직원은 `@example.org`, 외주 인력은 `@xwf.example.org`입니다. 외주 계정은 `Employee` 그룹에 추가하지 않습니다. |
| `OU=Groups` | 본부 3개, 부서 7개, 팀 11개 | 직원 명단의 `division`, `department`, `team`으로 관리합니다. |
| `OU=Groups` | `Employee`, `KC Realm Admin`, `Grouper Admin` | 직원 로그인과 관리자 역할을 구분합니다. [승인자](../portal/config/permissions.yaml)는 권한별로 정합니다. |
| `OU=Groups` | `RabbitMQ Administrators`, `OpenBao Administrators` | [Keycloak](../bootstrap/tool_clients.py)에서 각 앱의 `signin`과 `administrator` 역할을 받습니다. |
| `OU=Groups` | `Portal-VPN`, `Portal-Reporting`, `Portal-DataResearch`, `Portal-Vaultwarden`, `Portal-RabbitMQ`, `Portal-OpenBao` | Grouper에서 승인한 내역이 기준입니다. AD에서 직접 바꾸면 다음 동기화 때 되돌아갈 수 있습니다. |
| `OU=Services` | `svc_keycloak`, `svc_grouper` | 두 서비스가 각자 LDAPS에 연결합니다. UPN은 `@directory.poc.test`로 끝납니다. |

[디렉터리 초기화](../bootstrap/directory.py) 때 실습용 `POC\admin`이 재직 중이면 `Domain Admins`, `Enterprise Admins`, `KC Realm Admin`, `Grouper Admin`과 위 표의 RabbitMQ·OpenBao 관리자 그룹에 추가합니다. 휴직하거나 퇴사하면 이 여섯 그룹에서 뺍니다. Grouper는 `access:org:Grouper-Admin`을 `etc:sysadmingroup`에 연결합니다. 평소 신청과 승인에는 [직원 계정](setup.md#로컬-계정과-tls)을 사용하세요.

### 동료의 SID와 GUID

본인의 식별자는 Backstage [개인 설정 → 일반 → 내 프로필](https://backstage.poc.localhost:8443/settings)에서 확인합니다. 동료의 식별자가 필요하면 [서비스 목록에서 해당 직원을 찾아](portal.md#동료의-소속과-계정-찾기) **AD 계정 식별자**를 펼치세요. 두 화면 모두 SID와 두 GUID를 복사할 수 있습니다. 외주 인력처럼 직원 카탈로그에 없는 사람은 [Grouper](grouper.md)에서 찾으세요. 식별자를 알아도 접근 권한이 생기지는 않습니다.

| 표시 | 용도 |
| --- | --- |
| SID(`objectSid`) | Windows의 사용자·그룹 권한을 대조합니다. |
| Object GUID(`objectGUID`) | 특정 AD 개체가 교체됐는지 확인합니다. 새 포리스트에서 개체를 다시 만들면 달라질 수 있습니다. |
| Consistency GUID(`mS-DS-ConsistencyGuid`) | AD를 옮기거나 이름을 바꿔도 연동 계정과 기존 권한을 찾는 기준입니다. 처음 할당된 값은 보존합니다. |

[직원 검색](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/subject.properties)에는 `minji.kim`처럼 로그인 ID나 메일을 사용합니다. Grouper의 실제 `subjectId`는 Consistency GUID입니다. [브라우저 검사](../test/ad-profile.ts)와 [Web Services 검사](../test/ad-profile-ws.ts)는 SID와 두 GUID를 AD 원본과 대조합니다.

## 서비스 계정이 읽고 쓰는 정보

| 대상 | `svc_keycloak` | `svc_grouper` |
| --- | --- | --- |
| 로그인명, 이름, 메일, 회사, 부서, 직함 | 읽기 | 읽기 |
| 계정 사용 여부(`userAccountControl`) | 사용자 OU에서 읽기 | 추가 위임 없음 |
| 사용자와 그룹의 `objectGUID` | 읽기 | 읽기 |
| 사용자와 그룹의 `mS-DS-ConsistencyGuid` | 읽기 | 읽기·쓰기. 예약 작업은 빈 속성에만 값을 추가합니다. |
| 그룹 구성원(`member`) | 읽기 | 읽기. 원장에 등록한 앱 그룹에만 쓰기를 위임합니다. |
| 직접 가입한 그룹(`memberOf`)과 직무(`businessCategory`) | 추가 위임 없음 | 사용자 OU에서 읽기 |

[Keycloak 그룹 매퍼](../keycloak/mounts/realms/world/federation.yaml)는 `LOAD_GROUPS_BY_MEMBER_ATTRIBUTE`로 그룹의 [member](https://learn.microsoft.com/en-us/windows/win32/adschema/a-member)를 읽습니다. Grouper는 그룹의 구성원 목록을 사용자 쪽 [memberOf](https://learn.microsoft.com/en-us/windows/win32/adschema/a-memberof)와 대조합니다. 두 결과가 다르면 해당 앱 그룹의 변경을 보류합니다.

기본 실습에서는 `./start.sh grouper` 이후 `./test/directory.sh`로 [두 서비스의 실제 권한](../test/machine-account.py)을 비교합니다. **AD의 속성 쓰기 권한은 기존 값의 변경과 삭제도 허용합니다.** [위임 범위와 감사 절차](ad-delegation.md)를 함께 확인하세요.

[계정 상태 매퍼](../keycloak/mounts/realms/world/federation.yaml)는 AD의 `userAccountControl`에서 비활성화 비트(`2`)를 읽습니다. 이 속성을 읽지 못하면 Keycloak에 비활성 사용자가 활성 상태로 표시될 수 있습니다. 휴직 처리 후에는 [상태와 로그인 확인](ad-identity.md#같은-조건에서-재현하기) 절차도 따르세요. 이미 발급한 토큰과 세션은 별도로 처리합니다.

### 암호 정책

[도메인 시작 설정](../ad/mounts/ad.sh)은 암호의 최소 길이를 8자로 정하고 문자 종류를 섞도록 강제하지 않습니다. [ESO](../external-secrets/config/generators.yaml)가 발급하는 초기 암호는 12자입니다. Samba는 도메인 정책을 적용하기 전에 최초 `Administrator` 암호를 별도로 검사하므로 생성기가 영문자, 숫자와 기호를 무작위 위치에 넣습니다. 서비스를 다시 시작해도 기존 사용자 암호는 바꾸지 않습니다.

### 기본 그룹과 조회 권한

- [Pre-Windows 2000 Compatible Access](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/understand-security-groups#prewindows-2000-compatible-access)에서 `Authenticated Users`를 뺍니다. 이 그룹을 통해 받던 [Group Membership](https://learn.microsoft.com/en-us/windows/win32/adschema/r-membership) 속성 읽기 권한이 사라지면 그룹의 `member`는 보여도 사용자 조회 결과에서 `memberOf`가 빠질 수 있습니다. [위임 스크립트](../ad/mounts/service-access.sh)가 Grouper에 필요한 속성의 읽기 권한만 추가합니다.
- [Windows Authorization Access Group](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/understand-security-groups#windows-authorization-access)의 구성원은 중첩 관계까지 포함한 글로벌·유니버설 보안 그룹의 SID 목록(`tokenGroupsGlobalAndUniversal`)을 읽을 수 있습니다. 두 서비스는 직접 가입한 그룹과 구성원의 DN을 사용하므로 이 그룹에 추가하지 않습니다.
- [도메인 초기화](../ad/mounts/ad.sh) 스크립트는 `dSHeuristics`의 세 번째 문자를 `1`로 두어 List Object 모드를 켭니다. 서비스 OU에서는 `Authenticated Users`의 List Children·List Object 권한을 뺍니다. 도메인 관리자는 두 서비스 계정을 조회할 수 있지만 일반 직원의 검색 결과에는 두 계정이 표시되지 않습니다.

## 컴퓨터 계정 생성과 위임

기본 컴퓨터 계정 생성 한도(`ms-DS-MachineAccountQuota`)는 `0`입니다. 일반 직원은 기본 위치에 새 컴퓨터 계정을 만들 수 없습니다. 별도 OU에 명시적으로 위임한 권한은 유지됩니다. [가입과 복구](domain-join.md) 전에 [새 계정 생성과 기존 계정 재사용에 필요한 권한](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/active-directory-domain-join-permissions)을 확인합니다.

`dSHeuristics`의 28·29번째 문자는 `1`입니다. 컴퓨터 계정을 만들 때 속성별 쓰기 권한을 검사하고 개체 소유자의 암묵적인 권한 변경을 제한합니다. [EL10 가입 검사](../test/el10-join-ou.py)에서는 임시 OU에 컴퓨터 계정 생성, 암호 재설정, 필요한 속성 쓰기 권한을 위임합니다. DNS 호스트 이름과 서비스 주체 이름은 AD가 유효성을 확인한 값만 쓸 수 있습니다. 자세한 기준은 [Microsoft 지침](https://support.microsoft.com/help/5008383)과 [Samba의 정책 판정](https://github.com/samba-team/samba/blob/samba-4.23.14/source4/dsdb/samdb/ldb_modules/util.c#L1443-L1544)에서 확인합니다.

[DC 정책](../ad/mounts/dc-policy.conf)은 Kerberos에 AES128·AES256을 허용하고 SMB 3.1.1 이상과 서명을 요구합니다. [KDC 검사](testing.md#kdc-암호화-유형)로 확인합니다. 새 볼륨의 [Unix ID 범위](../ad/mounts/idmap_init.ldif)는 10000–59999로, rootless Docker의 일반적인 65536개 매핑 범위 안에 있습니다.

### Samba gMSA

새 Samba 4.23.14 포리스트에서 그룹 관리 서비스 계정(gMSA)을 시험하려면 `./poc exec ad samba-tool domain kds root-key list`로 키를 사용할 수 있는 시각을 확인합니다. [별도 시험](../test/gmsa.py)에서 암호 조회는 지정한 호스트나 보안 그룹에만 위임합니다. 기본 Keycloak과 Grouper는 전용 LDAP 서비스 계정을 사용합니다.
