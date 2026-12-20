# AD 사용자와 그룹에 변하지 않는 ID 부여하기

개명이나 부서 이동으로 직원의 로그인 이름과 이메일, 부서가 한꺼번에 바뀔 수 있습니다. 이때도 누가 신청했고 어느 계정에 권한을 부여했는지는 기록에 그대로 남아야 합니다. 이 환경에서는 **사람과 그룹을 `mS-DS-ConsistencyGuid`로 식별**합니다. 화면에는 현재 이름과 사내 아이디를 표시합니다.

## 새 직원이 검색되지 않을 때

1. [인사 명단과 AD](domain.md)에서 직원 계정이 사용자 OU 바로 아래에 있는지 확인합니다. 그룹은 그룹 OU 바로 아래에 있어야 합니다. AD에 직접 만든 객체에도 같은 규칙을 적용합니다.
2. Grouper의 **All daemon jobs**에서 `OTHER_JOB_adConsistencyGuidInitializer`의 최근 실행 시각과 결과를 확인합니다. 기본 주기는 1분입니다. 새 객체의 식별자는 이 배치만 채웁니다.
3. 다음 실행이 끝나면 [Grouper에서 사내 아이디로 검색](grouper.md)합니다. 사내 계정의 프로필에서 **AD SID**, **Object GUID**, **Consistency GUID**를 구분해 확인합니다. Backstage에서는 [개인 설정 → 일반 → 내 프로필](https://backstage.poc.localhost:8443/settings)에서 **AD 계정 식별자**를 펼칩니다.
4. Consistency GUID가 있는데도 로그인할 수 없으면 [Keycloak 연결](../keycloak/immutable-id.md), 계정 활성 상태, 직원 그룹, 앱별 로그인 역할을 순서대로 확인합니다. GUID가 있어도 권한을 신청하거나 앱에 로그인할 자격은 별도로 필요합니다.

`./start.sh ad`까지만 실행하면 식별자를 채우는 워커는 시작하지 않습니다. **`./start.sh sso`를 실행하거나 `sso`를 포함한 묶음을 시작하면** [시작 스크립트](../start.sh)가 Grouper 워커를 띄웁니다. 이때 AD 준비가 끝난 후에 시작한 정기 작업이 한 번 성공해야 다음 단계로 넘어갑니다. 워커는 처음에 [디렉터리 전용 설정](../grouper/mounts/connections/directory-loader.properties)을 쓰고 포털 정책과 테이블까지 준비되면 [전체 작업](../grouper/mounts/connections/grouper-loader.properties)을 맡습니다. 입사 처리나 다른 GSH에서 GUID 쓰기를 직접 호출하지 않습니다.

## 각 시스템이 기억하는 값

| 값 | 의미와 확인할 곳 |
| --- | --- |
| `objectSid` | AD의 보안 주체를 식별하는 SID입니다. Windows 권한을 대조할 때 봅니다. |
| `objectGUID` | AD 객체가 생성될 때 정해집니다. 다른 포리스트에 새 객체를 만들면 값이 달라질 수 있습니다. |
| `mS-DS-ConsistencyGuid` | 조직이 유지할 식별자입니다. 이전 값이 있으면 `objectGUID`와 달라도 보존합니다. 다른 포리스트로 옮길 때는 첫 동기화 전에 기존 값을 새 개체에 복사합니다. |
| Grouper | AD 사용자의 `subjectId`와 AD 연동 그룹의 UUID에 Consistency GUID를 씁니다. 로그인 이름, 메일, DN으로도 사용자를 찾을 수 있습니다. Grouper 내부 멤버 ID는 별도로 유지됩니다. |
| Keycloak | AD 연결의 `LDAP_ID`, 프로필의 `mS-DS-ConsistencyGuid`, 대상 OIDC 클라이언트의 `sub`가 같은 GUID입니다. Keycloak Admin API에서는 자체 사용자 ID를 씁니다. 그룹은 `/ldap` 아래에 GUID로 연결합니다. |
| [SCIM](scim.md) | 실습 환경에서 `externalId`는 Grouper 멤버 ID입니다. 서비스가 발급한 사용자 `id`와 로그인 이름 `userName`도 각각 보관합니다. |

AD에는 **원본 16바이트**를 기록합니다. 예를 들어 `00 84 0e 55 9b e2 d4 41 a7 16 44 66 55 44 00 00`은 화면에 `550e8400-e29b-41d4-a716-446655440000`으로 표시됩니다. Windows GUID의 앞 세 필드만 바이트 순서가 바뀝니다. UUID 문자열이나 Base64를 AD 속성에 직접 쓰지 마세요.

## 배치 설정과 적용 범위

[ad.properties](../grouper/mounts/connections/ad.properties)에 정의한 LDAP External System `ad`를 사용합니다. 계정과 암호는 컨테이너를 실행할 때 주입합니다. LDAPS 인증서, 쓰기 가능한 도메인 컨트롤러(DC), [속성별 위임 범위](ad-delegation.md)를 먼저 확인합니다. DC가 여러 대라면 쓰기와 검증에 같은 DC를 지정합니다. 한 번의 검색 결과를 여러 페이지로 나눠 읽을 때는 같은 연결을 사용합니다. 다만 개별 검색과 쓰기 요청이 항상 같은 DC에 도달한다고 보장할 수는 없습니다.

| 설정 | 기본 동작 |
| --- | --- |
| [사용자 검색 기준](../grouper/mounts/connections/subject.properties) | `OU=Users,OU=World` 바로 아래의 사람 계정만 봅니다. 컴퓨터와 관리 서비스 계정은 제외합니다. |
| `deployment.ldap.groupBase` | `OU=Groups,OU=World` 바로 아래 그룹을 봅니다. `adminCount=1`과 `isCriticalSystemObject=TRUE`는 배치 대상에서 제외합니다. |
| `ldap.ad.binaryAttributes` | `objectSid,objectGUID,mS-DS-ConsistencyGuid`를 바이너리로 읽습니다. |
| `ldap.ad.pagedResultsSize` | 검색 결과를 1,000건씩 읽습니다. 중복을 검사할 때는 관리 범위 전체의 GUID와 DN을 메모리에 유지합니다. |
| `deployment.ldap.consistencyGuid.includeUsers`, `includeGroups` | 둘 다 `true`입니다. 한쪽 초기화를 꺼도 두 OU의 기존 값은 함께 대조합니다. |
| `deployment.ldap.consistencyGuid.maxChanges` | 한 번에 사용자와 그룹을 합쳐 최대 1,000건까지 초기화를 시도합니다. 사용자부터 처리하고 한도에 걸린 나머지는 다음에 처리합니다. |
| `deployment.ldap.consistencyGuid.dryRun` | 실습 환경의 설정값은 `false`입니다. `true`로 바꾸면 LDAP에서 값을 읽고 쓰기 예정 건수만 집계합니다. 이 설정이 없을 때도 모의 실행만 합니다. |
| `otherJob.adConsistencyGuidInitializer.quartzCron` | `0 * * * * ?`로 설정하면 매분 실행합니다. 실제 환경에서는 신입 직원의 계정이 언제부터 검색돼야 하는지 먼저 정합니다. 전체 조회에 걸리는 시간과 DC 부하를 고려해 실행 주기를 조정하세요. |

**처음 연결하는 도메인에서는 모의 실행부터** 합니다. 설정 파일의 `dryRun`을 `true`로 바꿔 워커에 반영한 뒤 다음 주기의 `wouldInitialize`와 오류를 확인합니다. 모의 실행 중에는 신규 사용자와 그룹이 계속 검색 대상에서 제외됩니다. 대상을 확인한 뒤 `false`로 되돌리고 워커를 다시 시작합니다. 워커가 계속 이전 설정을 읽는다면 `./poc kubectl -n grouper scale deployment/grouper-worker --replicas=0`로 중지한 뒤 사용 중인 시작 명령을 다시 실행합니다. 워커가 멈춘 동안에는 다른 정기 작업도 멈춥니다.

## 무엇을 확인하고 무엇을 기록하나요?

[초기화 스크립트](../grouper/mounts/scripts/ad-consistency-guid.gsh)는 Grouper 7.10.1의 `OtherJobScript`에서 실행하는 GSH입니다. 별도 Java 확장은 필요하지 않습니다. 관리 UI로 옮길 때는 **Script daemon**을 선택하고 스크립트 유형을 **GSH**로, ID를 `adConsistencyGuidInitializer`로 설정합니다. 이 저장소에서는 워커가 마운트한 파일을 실행하므로 같은 작업을 UI에 중복 등록하지 않습니다.

1. `LdapSessionUtils.ldapSession().list`로 두 OU에서 이미 식별자 값이 있는 객체를 먼저 조회합니다. 각 객체에는 16바이트 값이 하나만 있어야 합니다. 사용자와 그룹에 같은 값이 있으면 두 DN을 보고합니다. 한쪽이라도 검색에 실패하면 이번 주기에는 쓰기를 보류합니다.
2. `(!(mS-DS-ConsistencyGuid=*))` 조건으로 값이 비어 있는 객체만 다시 찾습니다. `objectGUID`가 잘못됐거나 다른 객체가 이미 쓰는 값이면 해당 객체를 건너뜁니다.
3. 조회한 `objectGUID`로 쓰기 대상을 `<GUID=원본16진수>` 형식으로 지정합니다. 검색한 뒤 값을 쓰기 전에 누군가 같은 DN으로 객체를 다시 만들어도 새 객체에 이전 값을 쓰지 않습니다. `LdapSession.internal_modifyHelper`에 `LdapModificationType.ADD_ATTRIBUTE`와 바이너리 `LdapAttribute`를 전달합니다. 기존 값은 교체하거나 삭제하지 않습니다.
4. 쓰기가 실패해도 같은 대상의 두 속성을 다시 읽습니다. 다른 작업이 먼저 같은 값을 넣었다면 정상적인 경합으로 집계합니다. 값이 다르면 그대로 두고 충돌로 보고합니다. 개별 객체에서 오류가 나도 나머지 객체는 계속 처리합니다.

배치는 기존 값을 건너뛰지만 AD는 쓰기 권한이 있는 계정의 후속 변경도 허용합니다. 수정 권한과 감사 정책을 [별도로 구성](ad-delegation.md)합니다. Entra Connect 등 다른 시스템이 이미 이 속성을 관리한다면 어느 쪽에서 값을 부여할지 먼저 정합니다.

## 실행 결과와 조치

아래 쿼리로 Grouper가 기록한 처리 건수와 최근 실행 메시지를 확인합니다. 오류 메시지에는 해당 객체의 DN이 포함될 수 있으므로 외부에 공유하기 전에 내용을 확인합니다.

```sh
./poc exec postgres psql -X -U postgres -d grouper -c "
  SELECT started_time, ended_time, status, total_count, update_count, left(job_message, 1600)
  FROM grouper.grouper_loader_log
  WHERE job_name = 'OTHER_JOB_adConsistencyGuidInitializer'
  ORDER BY started_time DESC LIMIT 5"
```

| 사용자·그룹별 집계 | 조치 |
| --- | --- |
| `assigned`, `missing`, `initialized` | 기존 값이 있던 건수, 값이 비어 있던 건수, 이번 실행에서 직접 채운 건수입니다. 다음 실행에서 신규 객체가 없다면 `update_count`는 0입니다. |
| `concurrent` | 다른 쓰기와 겹쳤지만 다시 읽은 값이 일치합니다. 여러 작업이 같은 대상에 값을 쓰는지 확인합니다. |
| `wouldInitialize`, `deferred`, `remaining` | 모의 실행 건수, 한도 초과 건수, 전체 미처리 건수입니다. 한도 때문에 남은 객체가 있으면 다음 주기를 확인합니다. |
| `invalid`, `duplicate`, `conflict` | 길이·개수 오류, 기존 값 중복, 새 값 충돌을 뜻합니다. 이관 기록과 원본 객체를 대조합니다. 변경 이력을 보존하고 중복된 값은 자동으로 재할당하지 않습니다. |
| `ldapErrors` | LDAPS 인증서와 DNS, 쓰기 가능한 DC, 위임 범위, 복제 지연을 확인합니다. 대상 객체가 도중에 삭제돼도 발생할 수 있습니다. |

문제가 있으면 배치는 집계 결과와 최대 10건의 진단 내역을 남기고 해당 실행을 실패로 표시합니다. `[identity]`에서 기동이 멈췄다면 이 작업의 최근 결과부터 확인합니다. 시작 스크립트는 워커가 준비된 뒤 작업이 끝나기를 최대 180초 동안 기다립니다. 입사자가 많아 처리에 여러 주기가 걸리면 작업이 끝난 뒤 같은 시작 명령을 다시 실행합니다. LDAP 검색 조건을 바꿔도 이미 발급한 세션이나 토큰은 폐기되지 않습니다.

## 같은 조건에서 재현하기

- [모의 디렉터리 검사](../test/ad-consistency-guid.groovy)는 기존 값 보존, 잘못된 값과 중복, 쓰기 경합, 한도, 모의 실행, 읽기 오류를 검사합니다.
- 새 실습 환경에서 다른 입사·동기화 실험을 잠시 멈춘 뒤 `python3 test/immutable-directory.py --demo`를 실행합니다. [검사 코드](../test/immutable-directory.py)는 비활성 사용자와 그룹을 만들고 배치가 두 번 실행될 때까지 기다립니다. 실행 전후의 식별자 바이트와 [이름 변경 직후의 Keycloak 조회 결과](../keycloak/immutable-id.md#사용자와-그룹의-이름을-바꿀-때)를 확인합니다. 로그인 이름과 예시 토큰의 `preferred_username`은 바뀌고 사용자·그룹 ID와 `sub`는 유지돼야 합니다. 검사가 끝나면 임시 객체를 지웁니다.
- 실제 로그인에서 반환되는 토큰과 SAML 설정은 [Keycloak 검증 절차](../keycloak/immutable-id.md)와 [통합 검사](testing.md)를 참고합니다. Windows Server와 외부 서비스에는 별도 사전 검증이 필요합니다.

설계 근거는 Microsoft의 [AD 스키마 정의](https://learn.microsoft.com/en-us/windows/win32/adschema/a-ms-ds-consistencyguid), [Entra Connect의 원본 앵커](https://learn.microsoft.com/en-us/entra/identity/hybrid/connect/plan-connect-design-concepts), [그룹 이관 요구 사항](https://learn.microsoft.com/en-us/entra/identity/hybrid/connect/how-to-connect-migrate-groups)과 [Grouper 7.10.1 소스](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper/7.10.1/grouper-7.10.1-sources.jar)에서 확인할 수 있습니다.
