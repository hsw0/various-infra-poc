# Grouper 7.10.1 운영 안내

**신청이 승인됐는데도 앱이 열리지 않으면 승인 기록, 그룹 가입 여부, 대상 시스템의 권한을 차례로 확인하세요.** 신청 승인과 실제 그룹 가입은 별도 작업이므로 같은 신청을 다시 처리하기 전에 어느 단계까지 끝났는지 확인합니다.

| 문의 | 처음 볼 곳 | 다음에 확인할 내용 |
| --- | --- | --- |
| 직원이 검색되지 않거나 로그인이 안 됩니다. | [직원 프로필](grouper.md)과 [AD 식별자 작업](ad-identity.md) | 직원 그룹과 [Keycloak 로그인 역할](#신청서와-결재) |
| 승인 담당자가 보이지 않습니다. | [승인자 그룹과 재직 여부](#신청서와-결재) | [승인자 인계](workflows.md#승인자-인계하기) |
| 사내 앱의 승인·반납 결과가 실제 권한과 다릅니다. | [Reporting 예시](#사내-앱-권한을-ad에-반영하는-과정) | AD 그룹과 새 로그인 세션 |
| 서비스 계정은 있는데 접근 권한이 없습니다. | [계정 연결](#서비스-계정-조회) | [SCIM 그룹](scim.md), [좌석과 예산](licenses.md) |
| 휴직자가 아직 서비스에 남아 있습니다. | [인사 처리 로그](#휴직과-퇴사-처리-확인) | 서비스 계정의 활성 여부와 남은 그룹 |

## 작업 주기

저장소 루트에서 `./start.sh grouper`를 실행하면 [Grouper](https://grouper.poc.localhost:8443/)와 로컬 SCIM 디렉터리가 시작됩니다. 포털까지 사용하려면 `./start.sh backstage`를 실행합니다. [로컬 계정과 인증서](setup.md#로컬-계정과-tls)를 준비한 뒤 `admin@example.org`로 로그인합니다. [All daemon jobs][jobs]에서 작업명과 최근 실행 결과를 확인하세요. 기본 설정에서 Bob은 일부 신청을 승인할 수 있습니다. 예약 작업 전체를 보려면 Grouper 관리자 계정으로 로그인하세요.

| 작업 이름 또는 검색어 | 기본 주기 | 확인할 결과 |
| --- | --- | --- |
| `OTHER_JOB_adConsistencyGuidInitializer` | 매분 0초 | 신규 AD 사용자와 그룹에 Consistency GUID가 부여됩니다. |
| `OTHER_JOB_organization` | 매분 0·30초 | AD의 직원·관리자·조직 그룹이 `access:org`에 반영됩니다. |
| `OTHER_JOB_grouperWorkflowDaemon` | 15초마다 | 승인된 신청은 그룹 가입까지 완료됩니다. |
| `OTHER_JOB_directoryGroups` | 매분 10·40초 | 사내 앱의 회원 명단과 AD의 `Portal-*` 그룹 구성원이 일치합니다. |
| `provisioner_incremental_<대상>`, `provisioner_full_<대상>` | 변경분 15초마다, 전체 5분마다 | 가입·탈퇴와 프로필 변경이 대상 서비스에 반영됩니다. 서비스마다 작업을 시작하는 시각이 초 단위로 다릅니다. |
| `OTHER_JOB_membershipBudgetFull`, `OTHER_JOB_manualSeatPlans` | 한국 시각 08시·20시 | 서비스별 예산 대조 결과와 수동 좌석 서비스별 변경표를 봅니다. |

각 작업은 위 일정에 따라 시작합니다. 예를 들어 10시 00분 15초에 워크플로가 직원을 그룹에 추가하면 10시 00분 40초에 AD 반영 작업이 시작됩니다. 처음에는 SCIM 계정을 만들고 그룹에 가입하기까지 동기화가 두 차례 필요할 수 있습니다. 이름이나 부서만 바뀌었다면 전체 동기화 결과를 확인하세요.

`backstage`나 `all`을 실행하면 `portal` 네임스페이스의 [Knative PingSource](../knative/config/portal-ping.yaml)가 15초마다 알림 중계기를 호출합니다. 이 작업은 Grouper의 **All daemon jobs**에 표시되지 않습니다. [승인 요청과 결과가 전달되지 않을 때 확인할 곳](backstage-configuration.md#저장-위치와-반영-시점)을 참고하세요.

SCIM 실행 시각은 [ScimConnection](../portal/config/scim-connections.yaml)의 `spec.syncSchedule`에서 지정합니다. 전체 동기화(`full`)와 변경분 동기화(`incremental`) 모두 `interval`과 `offset`을 ISO 8601 기간으로 받습니다. 예를 들어 `PT5M`과 `PT37S`는 5분마다 37초에, `P1D`와 `PT8H7S`는 Grouper 시간대의 매일 08시 00분 07초에 실행합니다. 일정을 생략하면 부트스트랩이 전체 5분과 변경분 15초를 기준으로 실행 시각을 배정합니다.

[동기화 일정 검사](../bootstrap/permissions.py)에서 거절되면 주기와 시작 시각을 확인하세요.

- 전체 동기화는 5분, 12시간처럼 한 시간이나 하루를 같은 길이로 나눌 수 있는 간격으로 설정합니다. 한 시간 미만이면 분 단위로 한 시간을, 한 시간 이상이면 시간 단위로 하루를 나눕니다. 변경분 동기화는 15초처럼 1분을 나눌 수 있는 초 단위로 설정합니다.
- `offset`은 0 이상이고 해당 주기보다 작아야 합니다. 워크플로가 DB에 변경을 반영할 시간을 두기 위해 전체 동기화는 매분 4~11초, 19~26초, 34~41초, 49~56초 중 한 시각에 시작하도록 정합니다. 같은 연결의 두 작업이 같은 초에 시작할 수는 없습니다.

화면을 열 수 없으면 저장소 루트에서 아래 명령을 실행합니다. 첫 번째 명령으로 워커 로그를 확인하고 두 번째 명령으로 최근 작업의 상태와 시작·종료 시각을 조회합니다. `[identity]` 단계에서 멈췄다면 [식별자 작업의 범위와 한도](ad-identity.md)를 먼저 확인하세요.

```sh
./poc kubectl -n grouper logs --tail=80 deploy/grouper-worker
./poc exec toolbox poc-runtime psql -d grouper \
  -c "SELECT job_name, status, started_time, ended_time, insert_count, delete_count
      FROM grouper.grouper_loader_log
      WHERE job_name IN ('OTHER_JOB_adConsistencyGuidInitializer', 'OTHER_JOB_organization',
                         'OTHER_JOB_grouperWorkflowDaemon', 'OTHER_JOB_directoryGroups')
      ORDER BY started_time DESC LIMIT 16"
```

예약 시각은 [AD 접속 설정](../grouper/mounts/connections/ad.properties), [포털 작업](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-portal-jobs.properties), [SCIM 작업 생성기](../bootstrap/sync_access.py), [원장 작업 설정](../grouper/mounts/connections/grouper-loader.properties)에서 각각 정합니다. 실습에서 결과를 빨리 볼 수 있도록 간격을 짧게 잡았습니다.

알림 중계기가 포함된 구성에서만 [Slack 변경 로그 소비자](../grouper/mounts/connections/slack-loader.properties)를 예약합니다. `./start.sh scim`은 조직과 AD 그룹을 계속 동기화하고 RabbitMQ에 연결하지 않습니다. `knative`와 `all`에서는 [이벤트 표시용 소비자](../grouper/mounts/events/grouper-loader.properties)도 실행합니다.

## 설정이 적용되는 순서

**권한 정책을 바꿨다면 `./start.sh backstage`를 실행합니다.** 앱 소개는 [components.yaml](../portal/config/components.yaml)에 적고 신청 자격과 승인자는 [permissions.yaml](../portal/config/permissions.yaml)에 지정합니다. SCIM 연결은 [scim-connections.yaml](../portal/config/scim-connections.yaml)에 설정합니다. `AccessPolicy`와 `ScimConnection`의 `spec.targetRef`는 같은 네임스페이스의 `Component`를 가리킵니다. [새 서비스 추가](scim.md#새-서비스-추가하기) 예시를 참고하세요.

1. [Flux](../flux/README.md)가 카탈로그 파일을 적용합니다. [설정 생성기](../bootstrap/sync_access.py)가 `portal` 네임스페이스에서 리소스를 다시 읽고 정책과 직원 명단을 대조합니다. `PORTAL_CATALOG_SOURCE=cluster ./start.sh backstage`를 실행하면 Flux가 입력 카탈로그 관리를 중단하고 이미 등록된 Component, AccessPolicy와 ScimConnection을 사용합니다.
2. [시작 스크립트](../start.sh)는 AD 계정을 준비한 뒤 [식별자 작업](ad-identity.md)이 성공했는지 확인합니다. 워커가 없고 게시를 기다리는 정책 변경이나 비활성 직원도 없으면 [초기화 Job](../grouper/README.md)이 같은 작업을 한 번 실행합니다. 기존 워커가 있으면 `[identity]` 단계에서 예약 작업의 성공을 기다립니다. `./start.sh sso`로 처음 시작하면 [디렉터리 전용 설정](../grouper/mounts/connections/directory-loader.properties)으로 워커가 시작되고 포털 신청과 전송 작업은 등록되지 않습니다.
3. `[seed]` 단계에서 [조직 가져오기](../grouper/mounts/scripts/bootstrap.gsh)가 직원·관리자 그룹을 확인합니다. [신청서 등록](../grouper/mounts/scripts/seed.gsh) 단계에서는 새 설정이 현재 설정과 다를 때 `/run/configmaps/catalog/permissions.candidate.json`을 검사합니다. 검사를 통과하면 신청서와 승인자 그룹, 서비스 속성, `portal.syscall.catalog`를 한 트랜잭션에서 갱신합니다. 포털은 Grouper가 저장한 목록과 현재 승인자 그룹을 읽습니다.
4. 게시할 변경이 있으면 `[publish]` 단계에서 검사를 통과한 설정을 Gateway와 Keycloak, Backstage 카탈로그와 SCIM 디렉터리에 반영합니다. [일반 워커 설정](../grouper/mounts/connections/grouper-loader.properties)에서 `/run/configmaps/catalog/provisioning.properties`를 읽어 서비스별 동기화 작업을 실행합니다. `core`나 `sso`만 다시 시작하면 이전에 적용한 정책이 유지됩니다.

서비스 폴더 `app:services:folders:<Component 이름>`에 `service` 타입 속성을 등록하면 Grouper 기본 UI의 **My services**에 해당 서비스가 표시됩니다. 각 폴더의 `members` 그룹에 기존 앱 권한·팀 권한·좌석·자동 가입 그룹을 중첩하면 Grouper가 그룹 멤버십으로 서비스를 찾을 수 있습니다. [Grouper의 서비스 폴더 구성](https://docs.grouper.internet2.edu/wiki/spaces/Grouper/pages/28545262/Organizing%2Bservices%2Bin%2BGrouper)

Backstage의 **내 서비스**와 **업무 도구**에 표시할 이름, 설명, 아이콘과 실행 주소는 [Component](../portal/config/components.yaml)의 `spec.title`, `description`, `icon`, `url`에 정의합니다. `url`을 설정한 서비스에만 열기 링크가 표시됩니다. Grouper의 포털 API는 이 메타데이터를 현재 서비스 역할과 함께 반환합니다.

**파일을 바꿨는데 값이 그대로라면** 해당 파일의 `*.config.hierarchy`를 확인하세요. 같은 키가 여러 곳에 있으면 목록에서 더 오른쪽에 있는 설정이 우선합니다. [배포본 기본값][config], [이미지에 포함된 설정](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/), [환경별 접속값](../grouper/mounts/connections/) 다음에 `database:grouper`가 있으면 **Configuration UI**에 저장한 값이 앞의 설정값을 덮어씁니다. [Hibernate 설정](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper.hibernate.properties)은 DB 연결 전에 읽습니다. 파일별 반영 방법은 [이미지와 확장 관리](../grouper/README.md#변경할-파일-찾기)를 참고하세요.

## 신청서와 결재

[Keycloak 직원 그룹](../keycloak/mounts/realms/world/groups.yaml)이 Backstage와 Grouper의 `signin` 역할을 받습니다. Grouper 웹에서는 [인증 플러그인][auth]이 [UserInfo에서 받은 `sub`](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-ui.properties)를 AD 사용자 ID로 사용합니다. Backstage는 직원 토큰을 Grouper용 토큰으로 교환합니다. [웹 서비스](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-ws.properties)는 토큰의 [발급자·서명·대상](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-oidc.properties)과 [호출자 `backstage`](../grouper/mounts/connections/grouper.properties)를 확인하고 같은 `sub`로 직원을 찾습니다.

**승인자는 사내 아이디로 지정하고 신청·승인 이력에는 각 직원의 Consistency GUID를 기록합니다.** [포털의 두 GSH 템플릿](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-portal.properties)은 로그인한 직원의 권한으로 실행합니다. 신청을 받으면 [`ext.portal_reviewers`](../grouper/mounts/postgres/workflow-notifications.sql)에서 재직 중인 승인자를 찾고 GUID로 AD에서 해당 계정을 다시 조회합니다. 재직 중인 승인자가 한 명이면 본인 신청도 결재할 수 있습니다. 두 명 이상이면 해당 신청의 승인자 명단에서 신청자를 제외합니다. 삭제된 계정만 남았다면 새 담당자를 지정하세요.

| 신청 종류 | 확인할 그룹 | 결재할 때 확인하는 내용 |
| --- | --- | --- |
| [사내 앱·팀·AWS 권한](../grouper/mounts/scripts/portal-workflow.gsh) | `app:approvers:<신청서 ID>` | Grouper 워크플로의 `groupManager` 단계가 승인 그룹 UUID를 가리킵니다. 승인할 때 신청자의 재직 여부와 `request.eligible` 자격을 다시 확인합니다. |
| [좌석·월 예산](../grouper/mounts/scripts/portal-licenses.gsh) | `app:approvers:<서비스 ID>Seats` | `ext.portal_pending_seat_approvers`에서 결재 시점의 담당자를 확인합니다. 승인과 멤버십 변경은 같은 트랜잭션에서 처리합니다. |
| 좌석 변경표 반영 | `app:license:operators` | `licenseOperators`로 지정합니다. 다른 직원의 좌석 신청을 승인하려면 해당 서비스의 승인 그룹에도 속해야 합니다. |

**그룹은 있는데 신청서가 안 보이나요?** [신청서 조회 뷰](../grouper/mounts/postgres/workflow-notifications.sql) `ext.portal_workflow_forms`에서 그룹 이름과 신청서 ID를 함께 대조하세요. 이름이나 승인 규칙처럼 신청서마다 하나만 있어야 하는 속성에 활성 값이 두 개 있으면 그 신청서는 목록에 표시되지 않습니다. Grouper의 원본 양식과 [권한 원장](../portal/config/permissions.yaml)을 대조한 뒤 [디렉터리 검사](testing.md#디렉터리와-관리자-권한)로 기본 API와 뷰의 조회 결과가 같은지 확인합니다.

[알림 중계기](../slack-relay/image/src/portal.go)는 `relay.portal_pending_notifications`에서 [Backstage에 보낼 알림](workflows.md#알림)을 읽어 RabbitMQ에 발행합니다. 발송 직전에 `relay.portal_workflow_notifications`에서 수신자 GUID로 현재 사내 아이디를 다시 조회합니다. 결재를 기다리는 동안에는 승인자에게, 결재가 끝나면 신청자에게 알립니다.

사내 앱의 `spec.application.notifications`에 `{event: MembershipChanged, provider: Slack}`을 지정하면 가입·탈퇴 기록이 중계기 로그에 남습니다. 기본 대상은 VPN과 경영 지표 열람(Reporting)입니다. [Slack 채널에 전송](workflows.md#slack-채널로-전달하려면)하려면 별도 설정이 필요합니다.

SCIM 서비스에서 직원 계정을 자동으로 생성하려면 해당 `AccessPolicy`의 `spec.accountProvisioningGroup`으로 대상 직원을 지정합니다. 클러스터에서 직접 관리하는 기존 정책은 `PORTAL_CATALOG_SOURCE=cluster`로 시작하기 전에 이 필드로 옮기세요.

### 기존 서비스의 정책을 바꾸기 전

| 바꿀 항목 | 기존 정책으로 먼저 처리할 일 |
| --- | --- |
| [승인자 인계](workflows.md#승인자-인계하기) | 후임자가 직원 명단에서 `active` 상태이고 `access:org:Employee`에 직접 가입돼 있는지 확인합니다. 좌석 운영자에게도 같은 조건을 적용합니다. 인계 후 미결 신청의 승인자가 신청자 본인뿐이면 해당 신청은 본인의 승인함에 표시됩니다. |
| 신청 자격 | 승인자가 미결 신청을 모두 처리합니다. 신청을 승인했다면 그룹 가입과 완료 메일 처리가 끝날 때까지 기다립니다. 신청 자격이 바뀌어도 이미 부여한 권한은 자동으로 회수되지 않습니다. |
| 신청서 폐지 또는 전송 대상 변경 | 미결 신청을 모두 처리한 뒤 기존 그룹의 권한을 전부 반납합니다. AD 또는 SCIM 그룹에서도 해당 구성원이 모두 빠졌는지 확인합니다. 좌석 그룹은 [예산·좌석 원장](licenses.md#서비스별-좌석-처리-방식)까지 비웁니다. |
| 좌석 코드 삭제·이름 변경 | [교체 절차와 확인 SQL](licenses.md#사용-중인-좌석-코드를-바꿀-때)로 이전 코드가 미결 신청, 현재 멤버십과 원장에 남아 있는지 확인합니다. 화면 표시만 바꾸려면 `code`를 유지하고 `label`을 바꿉니다. |
| SCIM 연결 변경 | [서비스와 워크스페이스 연결](scim.md#등록된-서비스-변경하기)을 유지합니다. `ext.portal_paused_accounts`에 휴직자의 계정이 남아 있다면 해당 서비스의 기존 연결 ID와 주소를 유지해야 합니다. |

`[seed]` 단계에서 정책 변경이 거부되면 기존 설정을 유지한 채 진행 중인 신청부터 처리하세요. 새 승인자 목록과 휴직·퇴사를 동시에 적용했다면 **정책 변경이 거부돼도 휴직·퇴사 처리가 끝났는지 따로 확인하세요.** 기존 포털 테이블이 있으면 마지막으로 게시한 정책에 따라 시작 스크립트가 권한을 회수하고 나서 오류를 반환할 수 있습니다.

## 사내 앱 권한을 AD에 반영하는 과정

조직 그룹과 사내 앱 그룹은 동기화 방향이 다릅니다. 조직 정보는 AD에서 Grouper로 가져옵니다. Grouper에서 사내 앱 권한 신청을 승인하거나 사용자가 권한을 반납하면 그 결과를 AD에 반영합니다. [서비스 계정의 조회·수정 범위](domain.md#서비스-계정이-읽고-쓰는-정보)도 각 동기화 방향에 맞춰 설정합니다.

### 조직 그룹을 AD에서 읽을 때

[조직 작업](../grouper/mounts/scripts/organization.gsh)은 지정한 OU 바로 아래에서 `Employee`, `Grouper Admin`, `division-*`, `department-*`, `team-*`을 읽습니다. 직원과 그룹은 각각 Consistency GUID로 구분합니다. AD 그룹의 `member`와 사용자의 `memberOf` 양쪽에서 가입이 확인되면 Grouper의 `access:org` 아래에 반영합니다. `access:org:Grouper-Admin`은 `etc:sysadmingroup`에 속하므로 관리자 권한을 변경할 때는 두 그룹을 함께 확인하세요.

예를 들어 GUID는 그대로 두고 `team-Backend`의 이름만 `team-Platform`으로 바꾸면 정책 경로는 `access:org:team-Backend`로 유지됩니다. 포털에는 AD의 표시 이름이 나오고 표시 이름이 없으면 현재 CN이 나옵니다. 이름이 같은 새 그룹은 이전 그룹의 권한을 이어받지 않습니다. [직원 명단](domain.md)의 로그인 재사용 제한과 [AD 식별자 이관 절차](ad-identity.md)도 확인하세요.

- 직원 한 명이 조회되지 않으면 그 직원의 탈퇴 처리를 보류합니다. 다른 직원의 탈퇴는 그룹과 사용자 양쪽에서 확인되면 반영합니다.
- AD에서 그룹이 사라지면 기존 Grouper 그룹은 그대로 두고 `missing`에 기록합니다. 그룹의 `member`와 사용자의 `memberOf`에서 읽은 구성원 목록이 다르면 해당 그룹의 권한 회수를 보류합니다. 새 구성원의 GUID와 DN을 다시 확인할 수 없을 때도 회수를 보류합니다. `incomplete`에 나온 그룹은 조회 권한을 점검하고 구성원 목록을 대조하세요.
- 조직 작업은 동기화 전에 변경 내역을 확인합니다. 조회 가능한 기존 구성원이 모두 조직 그룹에서 빠지고 새로 가입할 사람도 없으면 작업을 중단합니다. `No visible organization members`가 보이면 `svc_grouper`가 `member`와 `memberOf`를 모두 읽을 수 있는지 먼저 확인합니다.

### 사내 앱 그룹을 AD에 쓸 때

**경영 지표 열람**을 승인했는데 앱이 열리지 않는다면 다음 순서로 확인합니다.

1. Grouper의 [`access:Reporting`][reporting]에서 **Members**를 확인하세요. 신청을 승인했는데 직원이 목록에 없다면 [예약 작업](#작업-주기)에서 `grouperWorkflowDaemon`의 실행 결과를 봅니다. 그룹 가입과 완료 메일 처리가 끝나기 전에는 같은 신청이 다시 처리될 수 있어 포털이 반납을 잠시 막습니다.
2. [`directoryGroups` 작업](../grouper/mounts/scripts/directory-groups.gsh)에서 `Failed groups`와 해당 그룹의 상세 오류를 읽습니다. 한 앱의 동기화가 실패해도 다른 앱은 계속 처리합니다.
3. `./poc exec ad samba-tool group listmembers Portal-Reporting`으로 AD의 실제 멤버를 확인합니다. AD 그룹에 직접 추가한 사람은 다음 동기화가 정상적으로 끝나면 그룹에서 빠질 수 있습니다.
4. [Keycloak의 앱별 역할](../bootstrap/tool_clients.py)에서 `/ldap/Portal-Reporting`에 `reporting` 클라이언트의 `signin` 역할이 연결됐는지 확인합니다. 기존 로그인 세션에는 이전 권한이 남을 수 있으니 새 세션에서 앱이 열리는지 다시 확인하세요.

Grouper에 `access:Reporting`을 처음 등록할 때는 AD 그룹 `Portal-Reporting`의 Consistency GUID를 그룹 UUID로 지정합니다. 이후에는 이름과 GUID가 모두 일치하는지 확인한 뒤 해당 AD 개체의 Object GUID를 지정해 멤버십을 수정합니다. 기존 그룹을 지우고 같은 이름으로 다시 만들면 자동으로 연결되지 않습니다.

| 작업 로그 | 보류하는 범위와 확인할 내용 |
| --- | --- |
| `Missing AD accounts` | 로그에 표시된 Consistency GUID에 해당하는 직원의 그룹 가입과 권한 회수만 보류합니다. 다른 직원은 계속 처리합니다. AD에서 현재 구성원의 GUID를 읽고 Grouper의 전체 가입 명단에 없는 사람의 권한만 회수합니다. |
| `Inconsistent AD membership` | 해당 앱의 멤버 추가와 권한 회수를 모두 멈춥니다. `member`와 `memberOf`가 일치하는지, 여러 사람이 같은 GUID를 쓰는지 확인합니다. |
| `AD identity changed` 또는 `Check AD identity, name and delegation` | 등록한 그룹의 GUID·이름 또는 조회 도중 바뀐 사용자 DN을 확인합니다. 같은 이름의 다른 계정이나 그룹이라면 이전 GUID를 임의로 복사하지 마세요. |

[조직 동기화 검사](../test/organization.groovy)는 삭제된 계정과 정상적으로 탈퇴한 직원이 한 명단에 있을 때의 동작을 시험합니다. 양방향 조회 실패, DN 재사용, 중복 GUID도 검사합니다.

## 휴직과 퇴사 처리 확인

[이하나의 휴직 실습](domain.md#휴직과-복직-실습)에서 `./start.sh backstage`를 실행했다면 `[employment]` 단계의 로그에서 `Employment hana.lee`를 찾습니다. [인사 처리 작업](../grouper/mounts/scripts/employment.gsh)은 AD 계정이 남아 있는지, 해당 계정이 `Employee` 그룹에서 빠졌는지 검사합니다. 처리 중에는 이미 승인된 신청이 다시 반영되지 않도록 `grouper-worker`를 잠시 멈춥니다.

| 시작 로그 | 담당자가 확인할 내용 |
| --- | --- |
| `closed` | 휴직·퇴사로 종료한 권한 신청 건수입니다. 결재를 기다리던 신청과 승인 후 그룹 가입을 처리하던 신청이 포함됩니다. |
| `cancelledSeats` | 승인 대기 중인 좌석 신청을 취소한 건수입니다. 반납 신청도 포함됩니다. |
| `removed` | 직원이 직접 가입한 앱·팀·좌석 그룹 중 탈퇴 처리를 마친 그룹 목록입니다. 정책에 없는 그룹은 관리자가 따로 확인합니다. |
| `ledger` | [원장 대조 결과](licenses.md#멤버십과-원장-대조하기)입니다. `REMOVE`는 회수할 항목이고 `REVIEW`는 담당자가 확인해야 할 항목입니다. |

**Figma 팀과 좌석은 따로 확인합니다.** 팀에서 빠져도 원장에 남은 좌석은 운영자가 **좌석 배정**에서 반납을 확정해야 합니다. ChatGPT Enterprise 등 `groupBudget` 서비스는 [공통 예산 작업의 쓰기 설정](licenses.md#예약-작업과-쓰기-전환)을 확인합니다. 서비스별로 마지막 한 자리를 회수할 때는 [추가 확인](licenses.md#연속-반납과-마지막-한-자리)이 필요합니다.

워커가 다시 시작되면 `[accounts]` 단계에서 [서비스 계정](../grouper/mounts/scripts/scim-accounts.gsh)을 처리합니다. `group removal pending`이 보이면 계정은 비활성 상태여도 그룹 권한은 아직 남아 있습니다. [SCIM 조회](scim.md#휴직과-퇴사-처리-확인)에서 비활성 계정에 남은 그룹이 없는지 확인한 뒤 복직을 적용합니다.

복직자는 `Employee`에 다시 가입돼 있어야 합니다. 서비스 계정은 휴직 처리로 중지한 경우에만 다시 활성화합니다. 멤버 ID와 서비스 사용자 ID가 모두 Grouper DB의 [`ext.portal_paused_accounts`](../grouper/mounts/postgres/employment.sql)에 기록된 값과 일치해야 합니다. 복직할 때는 해당 서비스의 `spec.accountProvisioningGroup`에 지정한 그룹만 계정에 남아 있어도 됩니다. 다른 그룹이 남아 있으면 [계정별 복구 절차](scim.md#복직하거나-적용이-중단됐을-때)에 따라 권한 회수를 확인한 뒤 같은 명단으로 다시 실행합니다.

## 서비스 계정 조회

AD 사용자의 `subjectId`는 소문자 UUID로 표기한 Consistency GUID입니다. [사용자 소스](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/subject.properties)는 `mail`, `distinguishedName`, `sAMAccountName`을 검색용 별칭으로 등록합니다. [AD 어댑터](../grouper/image/src/java/io/syscall/identity/grouper/AdSubjectSource.java)는 LDAP의 16바이트 GUID와 UUID 문자열을 서로 변환합니다. SID 또는 Object GUID가 잘못됐으면 해당 항목만 제외하고 경고를 남깁니다. Consistency GUID가 없는 사용자는 검색 대상에서 제외합니다. Consistency GUID의 형식이 잘못됐거나 값이 중복되면 조회를 중단합니다.

**서비스 계정의 ID는 각 서비스가 발급합니다. AD 식별자와 구분하세요.** [공통 SCIM 설정](../grouper/templates/scim-provisioner.properties)에 따라 서비스 응답을 Grouper의 기본 테이블에 저장합니다. [ScimAttributes](../grouper/image/src/java/io/syscall/identity/grouper/ScimAttributes.java)는 직원 한 명의 프로필을 표시할 때 [`grouper_prov_user_attr_v`][user-view]를 한 번 조회해 모든 디렉터리의 값을 읽습니다. 동료를 검색할 때마다 외부 서비스에 요청을 보내지 않습니다.

| 항목 | 어디에 쓰나요? |
| --- | --- |
| 서비스의 `id` | `target_user_id`에 저장합니다. Grouper 웹과 [Web Services](grouper.md#웹-서비스에서-같은-사람-찾기)의 `serviceAccounts`에는 서비스 이름과 이 ID가 함께 나옵니다. Backstage의 [동료 프로필](portal.md#동료의-소속과-계정-찾기)에서도 이 ID를 복사할 수 있습니다. |
| `externalId` | Grouper가 내부에서 발급한 멤버 UUID(`member_id`)입니다. 계정 연결을 확인할 때 사용합니다. |
| `userName`, `active` | Backstage의 본인 프로필에 서비스 로그인 이름과 계정 활성 상태를 표시합니다. 활성 상태를 받지 못하면 미확인으로 둡니다. |
| 추가 속성 | [ScimConnection](../portal/config/scim-connections.yaml)의 `spec.attributes`에 `{name: email, path: /emails/0/value, label: 이메일}`처럼 적습니다. `path`를 생략하면 최상위 속성을 읽습니다. Backstage에서는 본인의 **내 서비스 계정**에만 표시합니다. |

서비스를 추가해도 Grouper의 `subject2.attributes.order.nonexpanded.ad`는 그대로 둡니다. [생성기](../bootstrap/sync_access.py)가 서비스별 속성을 [`nativeAttributesEntities`][native]로 변환하고 포털은 게시한 항목 중 값이 있는 것만 표시합니다. `Inconsistent SCIM link`가 보이면 해당 디렉터리에서 ID가 비어 있거나 같은 사람에게 서로 다른 ID가 있는지 살펴보세요. 서비스가 반환한 `externalId`가 멤버 UUID와 일치하는지도 확인하세요. 포털은 이 오류가 발생한 서비스만 숨깁니다.

[직원 프로필](grouper.md)에서 **AD Consistency GUID**를 복사한 뒤 아래 명령을 실행하고 프롬프트에 붙여 넣으세요. Grouper가 기록한 마지막 동기화 결과를 조회합니다.

```sh
printf 'AD Consistency GUID > '
read -r guid
./poc exec toolbox poc-runtime psql -d grouper -v guid="$guid" <<'SQL'
SELECT provisioner_name, member_id, target_user_id, provisionable, in_target,
       max(value_integer) FILTER (WHERE attribute_name = 'active') AS active
FROM grouper.grouper_prov_user_attr_v
WHERE subject_source_id = 'ad' AND subject_id = lower(:'guid')
GROUP BY 1, 2, 3, 4, 5 ORDER BY 1;
SQL
```

`provisionable`은 이 사용자가 현재 동기화 대상인지, `in_target`은 해당 서비스에 계정이 있는지를 나타냅니다. `deleteEntities=false`이므로 마지막 그룹을 반납해도 `in_target='T'`인 계정은 프로필에 남습니다. [SCIM API](scim.md#연결과-조회)에서 Grouper 멤버 ID로 계정을 찾은 뒤 실제로 소속된 그룹을 대조합니다. 반납 완료 여부를 판단할 때는 비활성 계정에 남은 그룹도 확인하세요.

## 데이터 저장 위치와 권한

과거 신청을 대조할 때는 Grouper와 포털에 같은 로그인 이름이 보여도 `subject_id`부터 확인합니다. 다른 스키마에도 같은 이름의 뷰가 있을 수 있으므로 SQL을 실행할 때는 DB와 스키마를 함께 확인하세요.

| PostgreSQL DB | 스키마 | 먼저 확인할 데이터 |
| --- | --- | --- |
| `grouper` | `grouper` | Grouper 본체의 사용자·그룹·멤버십, 워크플로, 설정, 동기화 결과, 작업 로그 |
| `grouper` | `ext` | [신청서·승인자 조회](../grouper/mounts/postgres/workflow-notifications.sql), [좌석 신청](../grouper/mounts/postgres/seat-requests.sql), [휴직 계정 기록](../grouper/mounts/postgres/employment.sql) |
| `grouper` | `license` | [서비스별 좌석·예산 원장과 변경표](../grouper/mounts/postgres/licenses.sql) |
| `grouper` | `relay` | [발송 대상](../grouper/mounts/postgres/workflow-notifications.sql)과 중계기의 발행·전송 기록(`portal_notification_publications`, `portal_notification_receipts`, `slack_receipts`) |

### 공통 예산 작업

[좌석 처리 방식](licenses.md#서비스별-좌석-처리-방식)이 `groupBudget`인 서비스에서는 디렉터리 동기화 작업과 예산 작업이 같은 멤버십을 읽습니다. 예를 들어 `app:chatgpt:users`의 가입 정보는 WorkOS를 모사한 `chatgptDirectory`가 동기화합니다. [`membershipBudget`](../grouper/image/src/java/io/syscall/identity/grouper/MembershipBudgetProvisioner.java)은 좌석 등급과 사내 월 예산을 원장과 대조합니다. Figma는 `manual`이므로 예산 작업에서 제외합니다. `figmaDirectory`에는 `access:figma:*` 팀 가입 정보만 보냅니다.

[예약 작업](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-licenses.properties)은 `license.budget_targets`에 등록된 서비스마다 변경표를 만듭니다. 같은 직원이 여러 서비스를 쓰면 `group_id`와 `subject_id`를 함께 대조합니다. **기본 설정은 읽기 전용입니다.** [쓰기 전환](licenses.md#예약-작업과-쓰기-전환) 전에 모든 대상 서비스의 변경표를 확인하세요. 작업이 실패로 표시돼도 다른 서비스에는 변경 사항이 반영됐을 수 있으니 [서비스별 처리 내역](licenses.md#신청과-원장-기록-추적하기)까지 살펴봅니다.

### 원장 연결과 쓰기 권한

좌석 신청을 승인했는데 [변경표](licenses.md#grouper에서-변경표-조회와-재시도)를 만들 수 없다면 원장 전용 연결을 확인합니다. [GrouperDataSource](../grouper/image/src/java/io/syscall/identity/grouper/GrouperDataSource.java)는 `GROUPER_DATABASE_URL`에 지정한 Grouper DB에 `svc_license`로 접속합니다. [External Secrets](../external-secrets/config/generators.yaml)가 `LICENSE_DATABASE_PASSWORD`를 생성합니다. Flux가 [DB 초기화](../grouper/mounts/postgres/init.sql)에 쓰는 [Toolbox Secret](../toolbox/config/credentials.yaml)과 [Grouper 웹·워커의 Secret](../grouper/config/credentials.yaml)에 같은 값을 넣습니다. [연결 풀 검사](setup.md#postgresql과-연결-풀)로 두 역할의 연결이 분리됐는지 확인할 수 있습니다.

| [DB 역할](../grouper/mounts/postgres/licenses.sql) | 권한 범위 |
| --- | --- |
| `svc_grouper` | 신청과 멤버십을 처리합니다. `license`에서는 변경표와 대조 결과 등을 조회합니다. |
| `svc_license` | 변경표와 반영 결과를 기록합니다. 좌석은 `license.managed_seats` 뷰를 통해서만 추가·수정·회수합니다. 외부에서 관리하는 좌석은 검토 대상으로 남습니다. |
| `license_owner` | `license` 스키마를 소유합니다. 직접 로그인할 수 없습니다(`NOLOGIN`). |

포털은 일반 뷰와 테이블 제약 조건으로 조회·저장 규칙을 정합니다. 신청은 GSH의 조건부 SQL로, [원장 반영](licenses.md#신청과-원장-기록-추적하기)은 Java의 JDBC 트랜잭션으로 처리합니다. 포털용 PostgreSQL 함수나 트리거를 따로 설치하지 않습니다. 제품이 관리하는 객체는 그대로 사용합니다. PostgreSQL의 외래 키 검사용 내부 트리거도 유지합니다.

## 플러그인과 설정 스키마 검토

Grouper 7.10.1의 [배포 소스][sources]에서 기능별 등록 목록과 기본 설정을 확인할 수 있습니다. 아래 표의 숫자는 제품에 등록된 설정 유형 또는 예시의 수입니다. 이 저장소에서 추가한 확장과 작업 인스턴스는 제외했습니다.

| 등록 위치 | 사용 중인 기능 | 추가로 검토할 때 |
| --- | --- | --- |
| [프로비저너 29종][provisioners] | SCIM 2와 SQL 기반 예산 확장 | ChatGPT, WorkOS, Figma 전용 항목은 없습니다. 새 서비스를 추가할 때는 LDAP, Google, Azure, Okta, GitHub 등 내장 연동의 지원 범위를 먼저 확인합니다. |
| [외부 시스템 20종][systems] | DB, LDAP, SMTP, OIDC, Bearer 토큰 | Office 365는 API JAR에 클래스 이름만 등록돼 있습니다. 별도 모듈을 설치했는지 확인합니다. |
| [데몬 47종][daemons] | 워크플로, 전체 동기화, [스크립트 작업][script-job] | AD 앱 그룹이 늘면 기본 LDAP 프로비저너도 현재 작업처럼 쓰기 범위를 제한할 수 있는지 확인합니다. 조회 결과가 불완전할 때 동기화를 중단할 수 있는지도 비교합니다. |
| [사용자 소스 3종][subjects] | LDAP 어댑터 확장 | 인사 원장을 옮기면 SQL과 Data Field를 검토합니다. 사용자 ID가 바뀔 때 기존 멤버십을 연결할 방법부터 정합니다. |
| [클래스 방식 훅 예시 17개][hooks] | [LicenseValues](../grouper/image/src/java/io/syscall/identity/grouper/LicenseValues.java)가 멤버십 속성을 검증합니다. | 그룹·멤버 변경 훅과 컴파일형 GSH 템플릿도 지원합니다. 템플릿으로 코드를 관리하면 편집 권한과 변경 이력을 점검합니다. |

실서비스에 연결하기 전에는 [관리 화면에 접속할 수 있는 IP 대역](../grouper/mounts/connections/grouper-ui.properties)을 실습값 `0.0.0.0/0`에서 관리망으로 좁힙니다. [대량 회수 제한][failsafe]을 시험할 때는 부서 이동으로 여러 사람이 동시에 그룹에서 빠지는 경우를 점검합니다. 마지막 한 명이 정상적으로 권한을 반납할 때도 시험합니다. 정기 검토 때는 [Attestation][attestation]의 기본 주기인 180일과 알림 수신자를 확인합니다. 여기서 설명한 휴직·퇴사 처리는 내장 SCIM 서버에만 연결합니다. Grouper의 기본 회수 기능을 도입할 때는 `deprovisioning.affiliations`와 소속별 기준도 검토합니다.

### 배포본 기본값을 변경한 이유

- **SCIM**은 [`AWS`, `Github`, `generic`][scim]을 지원합니다. [서비스별 예외](../grouper/templates/scim-targets.properties)에서 AWS는 `selectMemberships=false`이므로 외부에서 직접 바꾼 멤버십을 놓칠 수 있습니다. Slack은 계정을 만들 때만 `externalId`를 전송합니다. 부서와 직책은 각각 `enterpriseDepartment`, `jobTitle` 별칭으로 보냅니다. 내장 `department`에는 [사용자 지정 경로 제약][pointer]이 있고 [응답 변환 코드][scim-user]는 `title`을 읽지 않습니다.
- **신청서**는 작업명, 그룹, 신청 사유를 JSON 한 건으로 받습니다. [문자열 입력 한도][gsh-input]의 기본값은 500자입니다. 포털 템플릿에서는 `input.0.maxLength`를 4,096자로 늘렸지만 신청 사유 자체는 500자로 제한합니다. 승인자를 지정할 때는 [한 단계에 한 가지 방식][approvers]만 쓸 수 있어 `approverGroupId`를 사용하고 `approverManagersOfGroupId`는 비웁니다.
- **결재 메일**을 수정할 때는 [메일 전송 코드][mail]에 적힌 철자대로 `workflowRequestWaitingForApprovaldBody`를 사용합니다.

## 버전을 바꿀 때

1. [기본 설정][config]에서 키 위의 `valueType`, `optionValues`, `showEl`, `repeatCount`를 확인합니다. 예시에 없는 키는 실제로 값을 읽는 클래스와 비교하세요.
2. 새 버전에서 위 표의 등록 코드와 [이미지·패치 원본](../grouper/README.md#이미지-레이어와-버전-변경)을 다시 확인합니다. [기존 볼륨과 분리한 환경](setup.md)에서 시작하세요. 원장과 조직 정책을 점검할 때는 그룹 이름과 UUID를 함께 대조합니다.
3. [설정 내보내기](../test/config-export.sh), [AD 속성과 조직도](../test/directory.sh), [프로필 화면](../test/ad-profile.ts), [웹 서비스](../test/ad-profile-ws.ts), [SCIM 요청](../test/scim-protocol.gsh)을 점검합니다. [통합 테스트](testing.md)에서는 승인 전, 반영 후, 마지막 권한 반납 후에 각각 계정 상태와 실제 접근 가능 여부를 비교합니다.

[jobs]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Admin.daemonJobs
[reporting]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Group.viewGroup&groupName=access%3AReporting
[native]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/scim2Provisioning/GrouperScim2ProvisioningTargetNativeSync.java#L22-L67
[user-view]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/ddl/GrouperDdl7_2_0.java#L559-L616
[sources]: https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/
[config]: https://github.com/Internet2/grouper/tree/d42091e940f433106ceb8621cce734b195e7468f/grouper/conf
[auth]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper-misc/grouper-ext-auth-logic/src/main/java/edu/internet2/middleware/grouper/authentication/plugin/Pac4jConfigFactory.java#L28-L56
[gsh-input]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/gsh/template/GshTemplateConfig.java#L1038
[approvers]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/workflow/GrouperWorkflowConfigValidator.java#L319-L343
[mail]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/workflow/GrouperWorkflowEmailService.java#L31-L71
[scim]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/conf/grouper-loader.base.properties#L4736-L4746
[pointer]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/scim2Provisioning/GrouperScim2Configuration.java#L94-L111
[failsafe]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/conf/grouper-loader.base.properties#L4124-L4187
[attestation]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/conf/grouper.base.properties#L2641-L2692
[provisioners]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/provisioning/ProvisioningConfiguration.java#L112-L151
[systems]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/externalSystem/GrouperExternalSystem.java#L154-L181
[daemons]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/daemon/GrouperDaemonConfiguration.java#L39-L85
[subjects]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/subectSource/SubjectSourceConfiguration.java#L19-L21
[scim-user]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/scim2Provisioning/GrouperScim2User.java#L217-L347
[script-job]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/conf/grouper-loader.base.properties#L2435-L2467
[hooks]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/conf/grouper.base.properties#L746-L832
