# 서비스 계정 생성과 권한 반납 확인하기

**마지막 권한을 반납해도 서비스 계정은 남습니다.** 예를 들어 김민지가 AWS 개발 권한을 반납한 뒤 비용 분석 권한을 받으면 기존 사용자 ID를 다시 씁니다. 직원이 휴직하거나 퇴사하면 권한을 회수하고 계정을 비활성화합니다.

- 직원은 [개인 설정 → 일반 → 내 프로필](https://backstage.poc.localhost:8443/settings)을 열고 **내 서비스 계정**에서 최근 동기화한 사용자 ID와 프로필을 봅니다. 지금 쓸 수 있는 권한은 **내 업무 권한**이나 [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 확인합니다.
- 운영자는 [SCIM 관리 화면](https://scim.poc.localhost:8443/)에서 서비스별 **Users**와 **Groups**를 대조합니다. 계정이 활성 상태여도 필요한 그룹에 속하지 않으면 해당 권한을 쓸 수 없습니다.

SCIM은 사내 사용자와 그룹 정보를 서비스에 동기화하는 표준입니다. 기본 구성에서는 Slack, ChatGPT Enterprise, Figma, AWS의 계정과 그룹을 각각 별도의 **로컬 디렉터리**에 동기화합니다. 아래 실습에서는 실제 공급사에 계정을 만들거나 좌석을 구매하지 않습니다.

[권한 부여와 반납](#직접-확인하기) · [새 서비스 추가](#새-서비스-추가하기) · [휴직과 복직](#휴직과-퇴사-처리-확인) · [계정 ID 대조](#이름이-바뀌어도-같은-사람인지-확인하기) · [실제 공급사 연동](#실제-서비스로-전환할-때) · [프로필 속성](#어떤-프로필을-주고받나요) · [동기화 문제 해결](#동기화가-늦거나-결과가-다를-때)

## 직접 확인하기

[설치와 로그인](setup.md)에 따라 `./start.sh backstage`를 실행합니다. 직원과 승인자는 서로 다른 브라우저 프로필을 씁니다. 별도 프로필에서 SCIM 관리 화면을 열고 `admin@example.org`로 로그인합니다. 암호는 `.local/demo-accounts`에서 이 계정 옆에 적힌 값을 사용합니다. 일반 직원이 관리 화면에 접근하면 403 응답을 받습니다.

### Slack 직원 프로필 자동 동기화

<img src="images/slack-account.png" width="560" alt="김민지의 내 서비스 계정에 자동으로 등록된 Slack 프로필과 사용자 ID 복사 버튼">

실습용 로컬 SCIM 서버는 사용자 ID로 UUID를 반환합니다. 실제 Slack에서는 `U123ABC456` 같은 값을 볼 수 있습니다. 아래 단계에서 포털의 **Slack 사용자 ID**와 관리 화면의 `id`를 비교하세요. 이 ID는 이메일이나 사내 아이디와 용도가 다릅니다.

1. 김민지(`minji.kim@example.org`)로 포털에 로그인하고 **업무 도구 → Slack → 내 프로필**을 누릅니다. 신청한 권한이 없어도 **내 서비스 계정**에 Slack이 보입니다.
2. 관리자가 [Slack](https://scim.poc.localhost:8443/workspaces/bd1c0add-d379-4390-97ce-7efb2ba359d2)의 **Users**에서 `minji.kim`을 검색하고 **Details**를 엽니다. `displayName`은 김민지, `title`은 `Analytics Engineer`, 기업용 확장의 `department`는 `Data`입니다. `id`를 포털에서 복사한 사용자 ID와 대조합니다.
3. **Groups**에서 `access:org:Employee`의 구성원을 확인합니다. 기본 명단으로 처음 설치하면 직원 23명이 동기화됩니다. 외주 인력과 시스템용 계정은 동기화 대상에서 제외합니다.
4. 직책이나 부서를 바꿨다면 [다음 전체 동기화](#동기화가-늦거나-결과가-다를-때)가 끝난 뒤 같은 사용자 ID에 새 프로필이 표시되는지 확인합니다. [직책 변경 검사](../test/slack-profile.py)는 실습 계정의 AD 직책을 바꿔 동기화 결과를 확인한 뒤 직책을 원래 값으로 되돌립니다.

Slack에 동기화할 직원은 [AD 직원 그룹](domain.md)과 [자동 등록 정책](../portal/config/permissions.yaml)에 따라 정합니다. 사내 앱 가입을 Slack 채널에 알리려면 [앱의 알림 설정](workflows.md#slack-채널로-전달하려면)을 지정합니다.

### AWS 권한을 두 개 받았다가 반납하기

AWS를 사용한 적이 없는 직원 계정으로 시작합니다. [권한별 승인자와 신청 방법](workflows.md#aws-개발운영비용-권한-나누기)을 참고해 아래 순서로 진행하세요. 기존 사용자 ID를 다시 쓰는지 확인하려면 **비용 분석은 두 권한을 모두 반납한 뒤** 신청합니다. 각 단계에서 동기화가 끝나면 다음 단계로 넘어가세요.

| 직원이 한 일 | [IAM Identity Center](https://scim.poc.localhost:8443/workspaces/c3c2b806-418b-4e41-8643-02427334327c)에서 확인할 결과 |
| --- | --- |
| 첫 신청이 승인되기 전 | **Users**에서 신청자의 아이디를 검색해도 나오지 않습니다. 기본 관리자 `admin`은 이미 등록돼 있습니다. |
| **운영 환경 조회** 승인 | 사용자 계정이 생성됩니다. `id`를 복사한 뒤 `access:aws:Operations`의 `members[].value`에서 같은 값을 찾습니다. |
| **개발 환경 관리** 추가 승인 | `access:aws:Development`의 `members[].value`에도 같은 ID가 있습니다. |
| **운영 환경 조회**만 반납 | 개발 환경 관리 권한은 유지됩니다. |
| 남은 **개발 환경 관리**도 반납 | 사용자가 두 그룹에서 모두 빠집니다. 사용자 ID와 `active: true`는 유지됩니다. |
| **비용 분석** 승인 | 같은 ID가 `access:aws:Billing`에 들어갑니다. |
| **비용 분석** 반납 | 해당 사용자는 세 그룹 어디에도 속하지 않습니다. **Users**에는 처음 복사한 ID가 그대로 남습니다. |

포털에서는 권한별로 그룹과 승인자를 지정합니다. 실제 AWS 계정에서 허용할 작업은 AWS 관리자가 정합니다. 이 예에서는 그룹 하나를 권한 세트 하나에 연결한다고 가정합니다.

### ChatGPT Enterprise와 Figma의 차이

| 신청 | 디렉터리에서 확인할 정보 | 별도로 확인할 정보 |
| --- | --- | --- |
| ChatGPT Enterprise 좌석 | [ChatGPT Enterprise](https://scim.poc.localhost:8443/workspaces/164c630f-4f2a-45e3-914f-e2b77be139a5)의 `app:chatgpt:users` 가입 | [월 예산과 자동 반영 설정](licenses.md#chatgpt-enterprise-접근과-월-예산-확인하기) |
| Figma 제품 디자인 또는 브랜드 디자인 | [Figma](https://scim.poc.localhost:8443/workspaces/ef2c2c4f-1668-47ac-85a5-b5643fc951bc)의 `access:figma:ProductDesign` 또는 `access:figma:Brand` 가입 | 두 팀의 승인자가 다릅니다. 한 팀의 권한만 따로 반납할 수 있습니다. |
| Figma View, Collab, Dev, Full | 좌석만 승인된 상태에서는 SCIM 계정이 생기지 않습니다. 팀 권한을 처음 받을 때 계정이 생깁니다. | `app:figma:users`의 멤버십별 속성과 [좌석 배정 변경표](licenses.md#figma-두-자리를-한-번에-배정하기) |

[좌석 처리 방식](licenses.md#서비스별-좌석-처리-방식)이 `groupBudget`인 서비스는 좌석 등급과 관계없이 `app:<서비스 ID>:users` 그룹 하나를 통해 가입과 탈퇴를 동기화합니다. 등급과 월 예산은 Grouper 멤버십에 저장하고 [별도 작업](licenses.md#예약-작업과-쓰기-전환)에서 두 값을 사내 원장과 대조합니다. SCIM으로는 등급이나 예산을 전송하지 않습니다.

VPN, 경영 지표 열람, 데이터 연구 자료 열람, Vaultwarden, RabbitMQ, OpenBao는 [사내 앱별 AD 그룹](oidc.md#업무-도구별-로그인-확인)으로 관리합니다. 앱별 AD 그룹과 전체 조직도는 SCIM으로 보내지 않습니다.

### 반납 뒤에도 계정이 활성으로 보일 때

김민지는 AWS 권한 세 개, Figma 팀 권한과 좌석, ChatGPT Enterprise 좌석을 모두 반납했습니다. 아래 [내 프로필](https://backstage.poc.localhost:8443/settings) 화면에는 반납 후에도 각 서비스의 사용자 ID와 활성 상태가 표시됩니다. 김민지는 재직 중이므로 Slack을 계속 사용합니다.

<img src="images/backstage-retained.png" width="562" alt="김민지의 내 서비스 계정에 ChatGPT Enterprise, Figma, AWS, Slack의 사용자 ID와 활성 상태가 남아 있습니다.">

**활성**은 각 서비스가 마지막으로 알려 준 계정 상태입니다. 예를 들어 AWS 행에서 **IAM Identity Center 사용자 ID**를 복사해 두면 다음에 권한을 받았을 때 ID를 대조해 같은 계정인지 확인할 수 있습니다. 현재 권한은 **내 업무 권한**에서 확인하세요. **반납 처리 중**이면 동기화가 끝난 뒤 권한 상태를 다시 확인합니다.

IT 담당자는 [Backstage의 김민지 프로필](https://backstage.poc.localhost:8443/catalog/default/user/minji.kim)이나 [Grouper의 서비스 계정](grouper.md#서비스-계정이-보이는-시점)에서 같은 ID를 대조할 수 있습니다.

## 새 서비스 추가하기

가상의 **매출 예측** 도구를 추가해 봅니다. 영업팀은 이 도구로 월별 예상 매출을 작성하고 실적과 비교합니다. [정책 테스트](../test/test_permissions.py)와 [API 예시](../backstage/image/src/examples/api/grouper.yaml)에도 같은 서비스를 사용합니다.

업무에 맞는 좌석을 고릅니다. 회사는 이 도구를 쓰는 직원 한 명당 아래 표의 금액을 월 예산으로 배정합니다.

| 좌석 | 할 수 있는 일 | 1인당 기본 월 예산 |
| --- | --- | ---: |
| 실적 보기 | 확정된 월별 매출 조회 | 5달러 |
| 매출 예측 | 다음 달 예상 매출 작성 | 35달러 |

어느 좌석이든 실적 파일을 내려받으려면 **실적 내보내기** 권한을 따로 신청합니다.

이전 버전으로 실습했다면 [새 볼륨](setup.md#기존-실습-데이터를-보존하고-새-프로젝트로-시작하기)에서 시작합니다. 현재 버전으로 실습 중이라면 쓰던 볼륨에 서비스를 추가합니다. 아래 예시에서는 YAML 파일로 정책을 관리합니다. [Kubernetes API로 정책을 직접 관리할 때](poc-infra.md#리소스-변경)에는 같은 리소스를 `portal` 네임스페이스에 적용합니다. 이 경우 시작할 때마다 `PORTAL_CATALOG_SOURCE=cluster`를 지정합니다.

### 1. 서비스와 디렉터리 등록

[portal/config/components.yaml](../portal/config/components.yaml) 끝에 다음 문서를 추가합니다. 첫 줄의 `---`는 앞 문서와 새 문서를 구분합니다. 서비스마다 독립된 연결과 워크스페이스를 사용합니다. ChatGPT Enterprise처럼 WorkOS를 쓰는 서비스를 추가할 때도 새 서비스의 이름으로 등록합니다. WorkOS를 별도 신청 항목으로 만들 필요는 없습니다. ChatGPT에 연결해 둔 디렉터리도 새 서비스와 공유하지 않습니다.

```yaml
---
apiVersion: portal.syscall.io/v1alpha1
kind: Component
metadata:
  namespace: portal
  name: test-forecast
spec:
  type: saas
  lifecycle: experimental
  owner: employees
  title: 매출 예측
  description: 월 매출을 예측합니다.
```

아래 `ScimConnection`은 [portal/config/scim-connections.yaml](../portal/config/scim-connections.yaml) 끝에 추가합니다. `secretRef.name`에 쓴 이름으로 토큰도 준비하세요.

- **실습 토큰을 새로 만들려면** [SCIM Sandbox의 ExternalSecret 목록](../scimsandbox/config/external-secrets.yaml) 맨 끝에 `---`를 적고 기존 `ExternalSecret` 한 건을 복사하세요. 복사한 문서의 `metadata.name`만 `scim-sandbox-forecast-token`으로 바꿉니다. `generatorRef.name`은 `scim-token`으로 유지합니다.
- **발급받은 토큰이 있으면** `external-secrets` 네임스페이스에 같은 이름의 Secret을 준비하고 `token` 키에 저장하세요. 이 경우 같은 이름의 ExternalSecret을 추가하지 않습니다. 토큰 원문은 저장소에 넣지 마세요.

```yaml
---
apiVersion: portal.syscall.io/v1alpha1
kind: ScimConnection
metadata:
  namespace: portal
  name: forecast
spec:
  targetRef: {group: portal.syscall.io, kind: Component, name: test-forecast}
  baseUrl: https://scim.poc.localhost:8443/ws/047b7480-a321-5ead-8472-f2d61c024491/scim/v2
  authentication:
    type: BearerToken
    secretRef: {name: scim-sandbox-forecast-token}
  provisioner: forecastDirectory
  attributes:
    - {name: displayName, label: 표시 이름}
    - {name: email, path: /emails/0/value, label: 이메일}
```

| `ScimConnection.spec` 항목 | 정하는 기준 |
| --- | --- |
| `targetRef` | `AccessPolicy`와 같은 형식으로 같은 네임스페이스의 `Component`를 가리킵니다. 서비스마다 연결 하나를 지정합니다. [Gateway API의 Policy Attachment](https://gateway-api.sigs.k8s.io/geps/gep-713/) |
| `baseUrl` | 서버가 제공한 SCIM 기본 URL입니다. Sandbox에서는 URL의 `/ws/<UUID>/scim/v2`에 사용할 워크스페이스 UUID를 적습니다. |
| `authentication` | `type: BearerToken`과 `scim-`으로 시작하는 `secretRef.name`을 지정합니다. `external-secrets` 네임스페이스의 해당 Secret에서 `token` 키를 읽습니다. |
| `provisioner` | Grouper에 등록할 연결 ID입니다. 영문자로 시작하고 영문자와 숫자만 사용해 48자 이내로 정합니다. 대소문자를 무시하고 비교해도 다른 연결 ID나 `membershipBudget`과 달라야 합니다. |
| `directory` | 포털에 표시하고 워크스페이스를 처음 만들 때 쓰는 이름입니다. 생략하면 Component의 `spec.title`을 사용합니다. |
| `profile` | 서버의 SCIM 호환 동작을 선택합니다. 기본값은 `standard`이며 AWS IAM Identity Center는 `awsIdentityCenter`, Slack은 `slack`을 사용합니다. 프로비저너 ID와 별개로 지정합니다. |
| `syncSchedule` | 전체 동기화와 변경분 동기화의 주기와 오프셋입니다. [ISO 8601 일정 설정](grouper-configuration.md#작업-주기) |
| `attributes` | 포털에서 사용자 ID와 함께 표시할 항목을 지정합니다. 생략할 수 있습니다. 수집하는 값과 경로는 [서비스 계정 조회](grouper-configuration.md#서비스-계정-조회)를 참고하세요. |

### 2. 좌석과 개별 권한 등록

[portal/config/permissions.yaml](../portal/config/permissions.yaml) 끝에 다음 두 문서를 추가합니다. 좌석만 제공하려면 첫 번째 정책만, 개별 권한만 제공하려면 두 번째 정책만 추가합니다.

```yaml
---
apiVersion: portal.syscall.io/v1alpha1
kind: AccessPolicy
metadata:
  namespace: portal
  name: forecast-seats
spec:
  targetRef: {group: portal.syscall.io, kind: Component, name: test-forecast}
  seats:
    fulfillment: groupBudget
    request: {approvers: [maya.patel]}
    options:
      - {code: View, label: 실적 보기, description: 월별 매출 실적을 조회합니다., budget: 5}
      - {code: Planner2, label: 매출 예측, description: 예상 실적을 작성합니다., budget: 35}
---
apiVersion: portal.syscall.io/v1alpha1
kind: AccessPolicy
metadata:
  namespace: portal
  name: forecast-export
spec:
  targetRef: {group: portal.syscall.io, kind: Component, name: test-forecast}
  permissions:
    - id: Export
      title: 실적 내보내기
      description: 실적을 파일로 내려받습니다.
      request: {approvers: [hana.lee]}
```

다른 서비스에 적용할 때는 두 정책의 `targetRef.name`을 새 서비스의 `metadata.name`으로 맞춥니다. 정책 하나에는 `seats`와 `permissions` 중 하나만 넣습니다.

- **좌석**은 서비스별로 [등급과 기본 예산](licenses.md#서비스별-좌석-처리-방식)을 한 정책에 모아 둡니다. 같은 승인자가 모든 등급의 신청·변경·반납을 담당합니다.
- **개별 권한**은 `permissions`에 항목을 추가하거나 담당 팀마다 별도 정책으로 나눌 수 있습니다. 권한마다 `id`를 다르게 정하면 `access:<서비스 ID>:<권한 ID>` 그룹이 하나씩 생깁니다. 각 항목의 `request.approvers`에는 담당자의 AD 로그인 ID를 적습니다.
- **승인자**는 재직 중인 직원으로 지정합니다. 승인자가 한 명이면 그 직원이 본인 신청도 결재합니다. 다른 직원의 검토가 필요하면 승인자를 두 명 이상 지정하세요.

### 3. 적용하고 확인

처음 설치할 때나 기존 연결을 바꿀 때나 [같은 시작 명령으로 반영](setup.md#설정을-바꾼-뒤-반영하기)합니다. 시작이 끝나면 두 번째 명령으로 Grouper에 게시한 연결 정보를 확인하세요.

```sh
./start.sh backstage
./poc exec toolbox sh -c 'poc-runtime permissions | jq ".directories.forecastDirectory"'
```

1. 출력의 `service`가 `test-forecast`, `workspace`가 `047b7480-a321-5ead-8472-f2d61c024491`인지 확인합니다. 관리자가 [매출 예측 워크스페이스](https://scim.poc.localhost:8443/workspaces/047b7480-a321-5ead-8472-f2d61c024491)를 엽니다. 김민지가 처음 권한을 얻기 전에는 김민지의 계정이 없습니다. 기본 관리자 `admin`은 실적 내보내기 권한을 받아 먼저 표시될 수 있습니다.
2. 김민지가 [매출 예측](https://backstage.poc.localhost:8443/grouper?system=test-forecast)에서 **좌석 선택 → 실적 보기**를 신청하고 Maya Patel(`maya.patel`)이 승인합니다. 관리자는 **Users**에서 김민지의 사용자 ID를 복사한 뒤 **Groups**에서 `app:test-forecast:users`에 같은 ID가 있는지 확인합니다. 사용자 생성과 그룹 가입은 두 번의 동기화에 걸쳐 반영될 수 있습니다.
3. 관리자가 [공통 예산 작업](licenses.md#예약-작업과-쓰기-전환)을 실행하면 변경표에 월 예산 5달러가 표시됩니다. 김민지가 **좌석 변경 → 매출 예측**을 신청하고 Maya가 승인합니다. 관리자가 공통 예산 작업을 다시 실행하면 변경표의 월 예산은 35달러로 바뀝니다. 그룹과 사용자 ID는 그대로입니다. 기본 설정에서는 원장에 쓰지 않으므로 두 번째 변경표에도 **추가**가 표시됩니다. 처음에 5달러를 원장에 기록했다면 **변경**으로 나옵니다.
4. 김민지가 **권한 → 실적 내보내기**를 신청하고 이하나(`hana.lee`)가 승인합니다. 관리자는 **Groups**에서 김민지의 사용자 ID가 `access:test-forecast:Export`에도 있는지 확인합니다.
5. 내보내기 권한만 반납하면 김민지는 좌석 그룹에 그대로 남습니다. 좌석 반납까지 승인되면 두 그룹에서 모두 빠지지만 계정은 남습니다. 원장 쓰기를 켰다면 [마지막 예산 해제](licenses.md#연속-반납과-마지막-한-자리)에서 **마지막 예산 해제 확인 · test-forecast**를 선택합니다.

### 등록된 서비스 변경하기

**처음 등록한 서비스 ID와 워크스페이스 UUID를 한 쌍으로 유지합니다.** 등록한 서비스를 정책에서 빼도 워크스페이스 UUID를 다른 서비스에 다시 쓸 수 없습니다. 관리 화면에서 바꾼 워크스페이스 이름은 다시 시작해도 유지됩니다. 설정의 `directory`를 바꾸면 포털에 표시되는 이름이 달라집니다.

다음 명령의 출력에서 등록 당시 이름과 현재 워크스페이스 이름을 대조합니다. 토큰은 출력되지 않습니다. 기존 디렉터리와 이름이 겹치거나 UUID가 다르면 원래 설정부터 확인합니다.

```sh
./poc exec toolbox poc-runtime psql -d scim \
  -c "SET ROLE svc_scim" \
  -c "SELECT d.service, d.workspace_id, d.label, w.name
      FROM ext.portal_directories d LEFT JOIN scim.workspaces w ON w.id = d.workspace_id
      ORDER BY d.service"
```

- **승인자·좌석 코드·그룹을 변경할 때**는 [진행 중인 신청과 기존 권한](grouper-configuration.md#기존-서비스의-정책을-바꾸기-전)을 먼저 확인합니다. `[seed]`에서 멈추면 기존 정책으로 다시 기동해 반납과 결재를 마친 뒤 변경합니다.
- **휴직·퇴사자가 있을 때**는 서비스 연결이 남아 있는 동안 [계정 중지와 그룹 회수](#휴직과-퇴사-처리-확인)를 확인합니다. 휴직 처리로 일시 중지한 계정이 남아 있으면 해당 연결을 제거하거나 바꿀 수 없습니다.
- **추가한 서비스의 연결을 교체하거나 종료할 때**는 미결 신청을 정리하고 모든 권한과 좌석을 반납합니다. 그룹 권한을 회수하고 예산을 해제했는지 확인한 뒤 해당 서비스의 SCIM 계정을 비활성화합니다. 활성 계정이 하나라도 남은 상태에서 연결 ID를 바꾸거나 지우면 `[seed]` 단계에서 기동이 멈춥니다. 연결을 제거해도 비활성 계정과 워크스페이스는 남습니다.

예를 들어 매출 예측의 연결을 제거하려면 [매출 예측 워크스페이스](https://scim.poc.localhost:8443/workspaces/047b7480-a321-5ead-8472-f2d61c024491)의 **Users**에서 활성 계정이 없는지, **Groups**에서 각 그룹이 비었는지 확인합니다. 휴직 중인 직원의 [일시 중지 기록](#복직하거나-적용이-중단됐을-때)도 별도로 확인하세요.

## 휴직과 퇴사 처리 확인

**매출 예측 예시를 등록했다면 이하나가 맡은 결재부터 인계합니다.** 이하나는 실적 내보내기 권한의 승인자입니다. [승인자 인계](workflows.md#승인자-인계하기)에 따라 `forecast-export`의 `request.approvers`를 다른 재직자로 변경합니다. 변경 사항을 적용한 뒤 이하나의 휴직을 처리합니다. 휴직자가 승인자 목록에 남아 있으면 명단 검사 단계에서 기동이 중단됩니다.

[이하나의 휴직 실습](domain.md#휴직과-복직-실습)에서 `./start.sh backstage`를 실행하면 [미결 신청과 그룹 권한 정리](grouper-configuration.md#휴직과-퇴사-처리-확인)에 이어 [서비스 계정 처리](../grouper/mounts/scripts/scim-accounts.gsh)가 시작됩니다. 퇴사자도 같은 방법으로 결과를 확인합니다.

실행 로그의 `[accounts]` 단계에서 `hana.lee`를 찾습니다. 계정 중지와 그룹 권한 회수는 별도 작업입니다.

| 로그 | 의미 |
| --- | --- |
| `inactive` | 비활성 상태를 확인했습니다. 휴직으로 중지한 계정은 복직할 때 다시 활성화할 수 있습니다. |
| `already inactive` | 인사 처리 전부터 계정이 비활성 상태였습니다. 복직해도 그대로 둡니다. |
| `absent` | 해당 서비스에 계정이 없습니다. |
| `group removal pending` | 아직 그룹에 속해 있습니다. 동기화 후 다시 확인하세요. |

[SCIM 관리 화면](https://scim.poc.localhost:8443/)에서 해당 서비스의 **Users**를 엽니다. 직원의 `externalId`를 [Grouper 멤버 ID](#이름이-바뀌어도-같은-사람인지-확인하기)와 대조하고 계정이 비활성 상태인지 확인합니다. **Groups**에 해당 직원의 SCIM `id`가 남아 있으면 워커가 그룹 권한을 회수한 뒤 다시 확인하세요.

사내 앱에서는 직원이 AD의 `Portal-*` 그룹에서 빠졌는지 살펴봅니다. Figma 좌석과 서비스별 월 예산은 [원장에서 해제됐는지](licenses.md#신청과-원장-기록-추적하기) 따로 확인합니다. 수동으로 부여한 권한과 기존 세션도 서비스별로 점검하세요.

### 복직하거나 적용이 중단됐을 때

휴직자의 그룹 권한을 회수한 뒤 명단에서 해당 직원의 상태를 `active`로 바꾸고 `./start.sh backstage`를 실행합니다. `[accounts]`에서 `resumed`를 찾아 서비스 사용자 ID가 휴직 전과 같은지 확인하세요. [일시 중지 기록](../grouper/mounts/postgres/employment.sql)이 있는 계정만 다시 활성화합니다. 퇴사를 처리할 때는 복직 기록을 남기지 않습니다. Slack 직원 그룹은 자동으로 동기화됩니다. 반납했던 권한과 좌석은 필요한 것만 다시 신청합니다.

- **계정이 아직 그룹에 속해 있어 복직 처리가 멈추면** 해당 계정의 소속 그룹과 `grouper-worker` 로그를 확인합니다. 복직할 때 해당 서비스의 `spec.accountProvisioningGroup`에 지정된 그룹은 계정에 남아 있을 수 있습니다. 나머지 그룹의 권한을 회수한 뒤 같은 명단으로 `./start.sh backstage`를 다시 실행합니다.
- **`Check the linked account IDs`가 나오면** 한 서비스에 같은 이름의 계정이 여럿 있는지 살펴봅니다. 아래 명령으로 휴직 기록을 조회하세요. 서비스별로 `user_id`는 SCIM 관리 화면의 사용자 ID와 대조하고 `member_id`는 [Grouper 멤버 ID](#이름이-바뀌어도-같은-사람인지-확인하기)와 대조합니다. 기록에는 휴직 당시 로그인 이름이 남습니다. 계정 연결을 확인한 뒤 시작 명령을 다시 실행합니다.

```sh
./poc exec toolbox poc-runtime psql -d grouper \
  -c "SET ROLE svc_grouper" \
  -c "SELECT service, subject_id, member_id, user_id, paused_at
      FROM ext.portal_paused_accounts WHERE login = 'hana.lee' ORDER BY service"
```

### 이름이 바뀌어도 같은 사람인지 확인하기

| 확인하는 곳 | 식별자 | 무엇과 대조하나요? |
| --- | --- | --- |
| [AD 계정 식별자](ad-identity.md) | Consistency GUID | Grouper 사용자의 `subject_id`와 같습니다. |
| Grouper 멤버 | `grouper_members.id` | SCIM 사용자 정보의 `externalId`로 보내는 값입니다. 조회 결과의 `member_id`와 같습니다. |
| 서비스별 사용자 | SCIM `id` | 서비스가 발급한 ID입니다. 조회 결과의 `user_id`, 그룹의 `members[].value`와 같습니다. |

예를 들어 AD에서 이름을 변경한 직후에는 **내 프로필**의 이름과 **내 서비스 계정**의 표시 이름이 다를 수 있습니다. 포털은 Grouper 멤버 ID로 가입한 그룹을 조회하므로 SCIM에 이전 로그인 이름이 남아 있어도 소속 그룹을 확인할 수 있습니다. 같은 로그인 이름으로 새 AD 계정을 만들어도 이름만으로 이전 권한을 넘기지 않습니다.

아래 예시의 `hana.lee`는 Grouper가 마지막으로 기록한 로그인 이름입니다. 직원의 현재 **Consistency GUID**와 `subject_id`가 일치하는 행을 찾아 `member_id`를 읽습니다. 로그인 이름으로 찾을 수 없으면 `a.login = 'hana.lee'` 대신 `a.subject_id = '확인한 Consistency GUID'`를 지정합니다.

```sh
./poc exec toolbox poc-runtime psql -d grouper \
  -c "SET ROLE svc_grouper" \
  -c "SELECT a.login, a.subject_id, m.id AS member_id
      FROM ext.portal_ad_subjects a JOIN grouper.grouper_members m USING (subject_id)
      WHERE m.subject_source = 'ad' AND a.login = 'hana.lee'"
```

[직원 명단 관리 도구](domain.md)는 기존 로그인 ID를 삭제하거나 다른 직원에게 다시 배정하지 못하게 합니다. 위 절차는 계정을 대조할 때 사용하세요. 명단의 ID를 수정해 로그인 이름을 바꾸는 절차는 제공하지 않습니다.

## 실제 서비스로 전환할 때

위 절차로 만든 워크스페이스는 로컬 실습용입니다. 로컬 호스트 `scim.poc.localhost`를 지정하면 [신청서 등록 작업](../grouper/mounts/scripts/seed.gsh)이 URL과 워크스페이스 UUID를 대조합니다. 외부 서비스를 연결하려면 먼저 실습망에서 해당 서비스의 주소로 접속할 수 있는지 확인하세요. 실제 서비스에 연결하기 전에 계약한 플랜에서 사용자·그룹·좌석별로 어떤 API를 제공하는지 확인합니다. [로그인 공급자 교체](../keycloak/README.md#실습용-로그인을-교체할-때)는 별도로 진행합니다.

### SCIM 응답에서 알 수 있는 것

`id`는 [서비스가 발급한 리소스 식별자][rfc-id]입니다. [생성 응답][rfc-user] 또는 사용자 조회 결과에서 받은 문자열을 디렉터리별로 보관합니다. 아래 표는 **공개 문서를 기준으로 정리한 연동 범위**입니다. 공급사 계정으로 실제 응답이나 계약별 기능을 검증하지 않았습니다.

| 서비스 | 응답에서 확인할 값 | 실제 연동에서 확인할 사항 |
| --- | --- | --- |
| Slack | [생성][slack-post]과 [조회][slack-get] 응답의 `id`가 `U123ABC456` 같은 사용자 ID입니다. [Enterprise에서는 U 또는 W로 시작][slack-ids]할 수 있습니다. 로컬 서버는 UUID를 반환합니다. | [기존 사용자의 `externalId`를 변경할 수 없습니다](https://docs.slack.dev/reference/scim-api/). 이 값은 계정을 만들 때만 보냅니다. 값이 비어 있어도 `id`는 따로 확인할 수 있습니다. |
| AWS IAM Identity Center | [CreateUser][aws-create]와 [GetUser][aws-get]에서 받은 `id`를 그대로 씁니다. [ListGroups][aws-groups]와 GetGroup 응답에서는 구성원 목록이 비어 있습니다. 사용자가 속한 그룹은 `members.value` 필터로 확인합니다. | 그룹마다 대상 AWS 계정과 권한 세트를 연결합니다. 그룹 가입 후 실제 계정에서 승인한 작업만 가능한지 확인합니다. |
| Figma | [사용자 생성][figma-post] 시 `userName`은 이메일입니다. 숫자처럼 보이는 `id`도 문자열로 보관합니다. Enterprise의 [사용자 스키마][figma-schema]에 따르면 `roles`에 `type: seatType`이 올 수 있습니다. | 팀 가입 여부와 파일 접근 권한, 좌석 등급을 각각 대조합니다. 좌석 관련 설명은 [공개 문서 사본][figma-archived]을 기준으로 했으므로 계약한 플랜에서 좌석을 조회하고 변경할 수 있는지 확인합니다. |
| ChatGPT Enterprise | SCIM 응답의 `id`를 보관합니다. [WorkOS Directory Sync API][workos-user]의 `directory_user_…`나 OpenAI 내부 계정 ID와 같다고 가정하지 않습니다. | [그룹과 워크스페이스 연결][chatgpt-scim] 및 [신규 구성원의 기본 좌석][chatgpt-seats]을 확인합니다. SCIM 사용자 정보만으로 사용액과 청구 한도를 알 수 없습니다. |

같은 WorkOS 기반이라도 다른 SaaS에서 받은 SCIM `id`는 해당 값을 발급한 서비스에 연결할 때만 사용합니다. 이 구성에서 ChatGPT Enterprise와 추가한 서비스는 [공통 SCIM 2.0 설정](../grouper/templates/scim-generic.properties)을 공유합니다. WorkOS Directory Sync API를 직접 호출하지 않습니다.

### 한 서비스씩 전환하기

1. **한 서비스의 시험용 디렉터리에서 시작합니다.** 공급자가 발급한 주소와 새 자격 증명 Secret을 [ScimConnection](../portal/config/scim-connections.yaml)에 지정합니다. 기존 연결을 다른 서버로 옮기려면 기존 계정을 먼저 정리하고 새 프로비저너 ID를 지정합니다. Grouper는 이전 대상의 사용자 ID와 그룹 ID를 기존 프로비저너에 연결해 보관합니다. 공급자가 어떤 사용자 이름 형식을 요구하고 어떤 속성을 지원하는지 확인합니다. 그에 맞춰 [속성 매핑](../grouper/templates/scim-provisioner.properties)을 조정합니다.
2. **기존 계정과 새 계정을 구분합니다.** 사용자를 만들기 전에 직원의 기존 계정을 찾습니다. 공급자와 디렉터리별로 대상 `id`를 기록합니다. `externalId`가 없거나 기존 기록과 다르면 자동 연결을 보류합니다.
3. **지원하는 필터를 확인합니다.** 비활성 계정을 조회할 때와 결과가 두 페이지 이상일 때도 아래 요청을 시험합니다. 공급자가 `externalId`를 돌려주지 않거나 지원하지 않는 필터를 무시한다면 먼저 서비스에 맞는 조회 방법을 마련하세요.
4. **직원 한 명을 대상으로 전체 절차를 시험합니다.** 처음 가입할 때 사용자 ID와 그룹 목록을 대조합니다. 권한 두 개 중 하나를 반납할 때와 마지막 권한을 돌려줄 때도 각각 대조합니다. 휴직과 복직도 같은 ID로 시험합니다. 서비스 관리 화면에서 로그인 가능 여부와 유료 좌석 회수 결과까지 확인한 뒤 적용 대상을 늘립니다.

| 확인할 내용 | [Grouper의 SCIM 조회](../grouper/image/src/java/io/syscall/identity/grouper/ScimDirectory.java) |
| --- | --- |
| 계정 식별과 상태 변경 | `Users?filter=externalId eq "<멤버 ID>"`로 계정을 찾습니다. [휴직·복직 처리](../grouper/mounts/scripts/scim-accounts.gsh)에서는 `userName`이 다른 계정과 겹치는지 확인하고 `active`를 바꾼 뒤 같은 ID로 다시 조회합니다. |
| 포털 표시와 복직 | `Groups?filter=members.value eq "<사용자 ID>"`로 그룹을 찾습니다. [AWS](https://docs.aws.amazon.com/singlesignon/latest/developerguide/listgroups.html)에서는 그룹 응답의 `members`가 비어 있어도 사용자가 속해 있을 수 있습니다. |
| 그룹이나 연결 종료 | [정책 변경 검사](../grouper/mounts/scripts/seed.gsh)에서 그룹 ID와 이름을 대조하고 `Users?filter=groups.value eq "<그룹 ID>"`로 남은 회원을 찾습니다. 연결을 종료할 때는 그룹이 없는 계정까지 모두 조회합니다. |

## 설정과 저장 위치

### 어떤 프로필을 주고받나요?

Grouper는 [공통 매핑](../grouper/templates/scim-provisioner.properties)에 따라 동기화 대상 직원의 AD 속성을 아래 표와 같이 서비스로 보냅니다. 서비스 응답에서 추가로 수집해 포털에 표시할 항목은 [ScimConnection](../portal/config/scim-connections.yaml)의 `spec.attributes`에 지정합니다.

| AD | SCIM 사용자 속성 | 내 서비스 계정에 표시 |
| --- | --- | --- |
| `sAMAccountName` | `userName` | 모든 서비스의 로그인 이름 |
| `displayName`, `mail` | `displayName`, `emails[0].value` | 기본 네 서비스의 표시 이름과 이메일 |
| `givenName`, `sn` | `name.givenName`, `name.familyName` | 성과 이름을 따로 표시하지 않습니다. |
| `title`, `department` | `title`, 기업용 확장의 `department` | Slack의 직책과 부서 |
| `businessCategory` | `userType` | 서비스 계정에서는 생략합니다. 직원 프로필에는 AD의 직무가 보입니다. |

모든 디렉터리에서 `id`, `userName`, `externalId`, `active`를 기본으로 수집합니다. `externalId`로 계정이 Grouper 멤버와 올바르게 연결됐는지 확인합니다. 서비스가 반환하지 않은 항목은 비어 있을 수 있습니다.

[Backstage의 동료 프로필](portal.md#동료의-소속과-계정-찾기)과 [Grouper 상세 화면·웹 서비스](grouper.md)에는 서비스 이름과 사용자 ID를 표시합니다. 서비스 로그인 이름, 계정 활성 상태와 추가 SCIM 속성은 Backstage에서 본인만 볼 수 있습니다.

### 연결과 조회

- [Gateway 설정 생성기](../bootstrap/tool_routes.py)가 워크스페이스별 `/ws/<UUID>/scim/v2` 경로를 등록합니다. 실제 서비스에 연결할 때는 관리 화면에서 받은 SCIM URL과 아래 표의 자격 증명을 사용합니다. 실습에서는 URL을 SCIM Sandbox의 워크스페이스 주소로 바꾸고 별도로 발급한 실습 자격 증명을 같은 `Authorization: Bearer` 헤더로 전달합니다.
- Grouper는 `/run/secrets/scim-<서비스 ID>-token`에서 토큰을 읽습니다. [모의 SCIM 서버의 DB 초기화](../scimsandbox/mounts/postgres/init.sql)에는 워크스페이스 정보와 토큰의 SHA-256 해시만 전달합니다. 토큰을 교체해도 기존 워크스페이스와 토큰 ID가 유지되며 관리자가 폐기한 토큰은 다시 활성화되지 않습니다.

| 연결 | 실제 관리 설정에서 복사할 값 |
| --- | --- |
| Slack | [관리자 권한으로 설치한 Slack 앱의 `admin` 범위 사용자 OAuth 토큰][slack-scim] |
| Figma | [조직의 SCIM 설정에서 생성한 API 토큰][figma-entra] |
| ChatGPT Enterprise | [워크스페이스의 Directory Sync 설정][chatgpt-scim]에서 해당 테넌트용으로 제공하는 SCIM 자격 증명 |
| AWS IAM Identity Center | [자동 프로비저닝 설정에서 생성한 SCIM 액세스 토큰][aws-provisioning] |

[ScimConnection](../portal/config/scim-connections.yaml)의 `baseUrl`과 `authentication`은 Microsoft Entra의 **Tenant URL**·**Secret Token**, Okta의 **SCIM connector base URL**·**HTTP Header** 입력에 대응합니다. 현재 지원하는 `BearerToken` 방식은 Secret의 `token` 키를 읽습니다. 기본 실습용 Secret은 [SCIM Sandbox의 ExternalSecret 목록](../scimsandbox/config/external-secrets.yaml)에 따라 External Secrets가 만듭니다. [Microsoft Entra SCIM 설정][entra-client] · [Okta SCIM 설정][okta-client]

기존 Component의 인라인 `spec.scim` 설정은 계속 읽습니다. 연결을 별도 리소스로 옮길 때는 Component에서 인라인 설정을 지우고 그 서비스를 가리키는 ScimConnection을 하나 둡니다.

- [설정 생성기](../bootstrap/sync_access.py)가 [연결 주소와 작업](../grouper/templates/scim-jobs.properties), [공통 SCIM 설정](../grouper/templates/scim-generic.properties)과 [AWS·Slack 예외 설정](../grouper/templates/scim-targets.properties)을 조합합니다. Grouper 7.10.1은 기본 설정에서 사용자 정보 응답의 직책을 읽지 않으므로 `/title`을 직접 매핑합니다.
- 대상 서비스의 사용자 ID는 `grouper.grouper_sync_member`의 `member_from_id2`에 보관합니다. [ScimAttributes](../grouper/image/src/java/io/syscall/identity/grouper/ScimAttributes.java)는 Grouper 내장 뷰 `grouper.grouper_prov_user_attr_v`에서 직원 한 명의 디렉터리별 계정 정보를 한 번에 읽습니다. 직원 프로필을 열 때마다 외부 서비스를 호출하지 않습니다. [조회 SQL과 표시 항목](grouper-configuration.md#서비스-계정-조회)을 참고하세요.
- [업무 도구](../grouper/mounts/scripts/portal-workflow.gsh)를 열면 각 서비스의 SCIM API로 계정과 그룹을 조회합니다. AD 로그인 이름이 바뀌어도 Grouper 멤버 ID는 유지됩니다. 활성 계정의 멤버십만 사용 중으로 표시합니다. 비활성 계정도 그룹에서 빠져야 반납이 완료됩니다.
- SCIM API에는 한 번에 최대 100개를 요청합니다. AWS는 `nextCursor`를, 나머지는 `startIndex`와 `totalResults`를 사용합니다. ID가 중복되거나 응답이 불완전하거나 요청이 실패하면 권한 회수 여부를 판단하지 않습니다.

Toolbox는 실습 서버를 준비할 때 [워크스페이스 등록 검사](../scimsandbox/mounts/postgres/check.sql)를 실행합니다. Grouper에는 SCIM 데이터베이스 접속 권한이 없습니다. 로컬 서버는 [SCIM Deployment](../scimsandbox/config/deployment-server.yaml)에서 `scim-server-impl-go` 0.2.4와 [고정한 DB 스키마](https://github.com/scimsandbox/scim-server-db/tree/79e42dd903a740c633694c0f4f038c89dcbfd34a)를 씁니다.

## 동기화가 늦거나 결과가 다를 때

ScimConnection의 `spec.provisioner`에 적은 연결 ID로 [Grouper 예약 작업](grouper-configuration.md#작업-주기)을 검색하세요. 기본 설정에서는 **변경분 동기화는 15초마다, 전체 동기화는 5분마다** 시작합니다. 여러 단계가 이어지거나 전체 동기화와 승인이 겹치면 다음 주기에 변경 사항이 반영될 수 있습니다. [좌석·예산 작업](licenses.md#예약-작업과-쓰기-전환)은 따로 실행됩니다.

서비스별로 [전체 동기화 시작 시각](../portal/config/scim-connections.yaml)을 다르게 설정합니다. 10시 5분을 예로 들면 AWS 동기화는 6초에, Figma는 20초에, ChatGPT는 37초에, Slack은 40초에 시작합니다.

| 증상 | 확인 순서 |
| --- | --- |
| 추가한 서비스가 안 보임 | [적용 확인](#3-적용하고-확인) 명령으로 게시된 디렉터리를 조회합니다. 값이 `null`이면 시작 로그에서 `[seed]`와 `[publish]`를 확인합니다. 디렉터리는 있지만 신청할 수 없다면 정책의 `targetRef.name`과 승인자·신청 자격을 대조합니다. |
| 신청은 승인됐는데 그룹에 없음 | 새 계정은 먼저 **Users**에 생성되고 다음 동기화에서 **Groups**에 추가될 수 있습니다. 다음 전체 동기화 후에도 그룹에 없다면 Grouper의 그룹과 `grouper-worker` 로그, 해당 워크스페이스의 요청 로그를 대조합니다. |
| Slack에 새 직원이 없음 | 직원과 그룹에 각각 Consistency GUID가 있는지 확인합니다. AD `Employee` → Grouper `access:org:Employee` → Slack 그룹 순으로 각 그룹의 구성원 목록에서 직원을 찾습니다. |
| 직책만 바꿨는데 이전 값이 보임 | 그룹 구성원 변경이 없으면 다음 `OTHER_JOB_provisioner_full_slackDirectory`가 끝난 뒤 포털을 새로 고칩니다. |
| IAM Identity Center에서만 바꾼 멤버십이 유지됨 | AWS 연결에서는 `selectMemberships=false`이므로 전송 이력을 기준으로 비교합니다. IAM Identity Center에서만 바꾼 멤버십은 전체 동기화를 해도 감지하지 못합니다. |
| 계정만 보이고 처리 상태를 알 수 없음 | 사용자 ID와 대상 그룹 가입 여부를 따로 대조합니다. 포털에 **반영 상태 확인 불가**가 표시되면 조회에 실패했을 수 있습니다. |

### 추가·회수 테스트

[테스트 가이드](testing.md)에 따라 환경을 준비합니다. [`python3 -B test/scim-org.py`](../test/scim-org.py)로 워크스페이스가 서로 격리됐는지 확인하고 직원 프로필을 조회합니다. **처음 설치한 뒤 첫 신청 전**에는 `--fresh`를 붙여 관리자에게 기본으로 부여한 권한만 있는지 확인하세요. 기본 명단이라면 Slack에 직원 23명, AWS와 Figma에 각각 `admin` 한 명이 있고 ChatGPT Enterprise에는 아직 사용자가 없습니다.

이 검사는 전체 직원을 Slack에 동기화하는 기본 정책을 기준으로 합니다. 사용자와 그룹은 100건씩 마지막 페이지까지 조회합니다. Slack 동기화 대상을 특정 부서로 한정했다면 검사에서 기대하는 직원 명단도 달라집니다.

아래 두 검사는 **전용 실습 환경**에서 실행합니다.

- `scim-protocol`은 로컬 HTTP 응답으로 AWS의 페이지 구분 방식, WorkOS 요청 형식과 Slack 사용자 ID를 확인합니다.
- `scim-membership`은 이하나(`hana.lee`)에게 ChatGPT 그룹 멤버십과 등록된 서비스의 개별 권한을 직접 부여하고 회수합니다. 이하나에게 검사 대상 그룹의 권한이 없을 때만 실행하세요. 마지막 권한을 반납한 뒤 같은 ID로 재가입하는지 확인합니다. 검사에서 생성한 계정과 동기화 이력은 남깁니다. 추가한 서비스의 좌석과 승인 과정은 [포털 검사](licenses.md#브라우저-검사와-재실행)로 확인합니다.

```sh
gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
for check in scim-protocol scim-membership; do
  ./poc exec grouper-web tee "/tmp/$check.gsh" < "test/$check.gsh" >/dev/null || break
  ./poc exec grouper-web "$gsh" "/tmp/$check.gsh" || break
done
```

[slack-post]: https://docs.slack.dev/reference/scim-api/#post-users-2
[slack-scim]: https://docs.slack.dev/reference/scim-api/
[entra-client]: https://learn.microsoft.com/en-us/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups
[okta-client]: https://help.okta.com/en-us/content/topics/apps/apps_app_integration_wizard_scim.htm
[slack-get]: https://docs.slack.dev/reference/scim-api/#get-users-id-2
[slack-ids]: https://docs.slack.dev/enterprise/developing-for-enterprise-orgs/#user_ids
[aws-create]: https://docs.aws.amazon.com/singlesignon/latest/developerguide/createuser.html
[aws-get]: https://docs.aws.amazon.com/singlesignon/latest/developerguide/getuser.html
[aws-groups]: https://docs.aws.amazon.com/singlesignon/latest/developerguide/listgroups.html
[aws-provisioning]: https://docs.aws.amazon.com/singlesignon/latest/userguide/provision-automatically.html
[figma-post]: https://developers.figma.com/docs/rest-api/scim-endpoints/#post-users-endpoint
[figma-schema]: https://developers.figma.com/docs/rest-api/scim-supported-schemas/#core-user-schema
[figma-entra]: https://learn.microsoft.com/en-us/entra/identity/saas-apps/figma-provisioning-tutorial
[chatgpt-scim]: https://help.openai.com/en/articles/10011769-scim-provisioning-and-management
[chatgpt-seats]: https://help.openai.com/en/articles/8266401-managing-members-workspace-roles-and-seats-in-chatgpt-enterprise-and-edu
[workos-user]: https://workos.com/docs/reference/directory-sync/directory-user
[rfc-id]: https://www.rfc-editor.org/rfc/rfc7643.html#section-3.1
[rfc-user]: https://www.rfc-editor.org/rfc/rfc7644.html#section-3.3
[figma-archived]: https://github.com/Amal-David/docingest/blob/86c1a6a0ff8ba7ae44f7ebdd9f1c9faf39c490b5/server/storage/docs/developers.figma.com/documentation_2025-10-05T14:50:43.662Z.md#L20124-L20195
