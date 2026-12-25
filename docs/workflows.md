# 업무 권한 승인과 담당자 인계

[승인함][inbox]의 **검토할 신청** 목록에서 가장 먼저 접수한 건이 맨 위에 표시됩니다. 이름이 같은 직원이 있으면 사내 아이디와 부서를 대조하세요. 신청한 권한의 범위와 월 예산이 업무에 적절한지 한 건씩 검토한 뒤 승인하거나 반려합니다.

<img src="images/reporting-review.png" width="840" alt="Bob의 승인함에 도착한 경영 지표 열람 신청. 신청자 Alice의 아이디, 부서, 사유와 반려·승인 버튼이 보입니다.">

[Alice와 Bob의 화면을 비교하며 신청부터 반납까지 따라 하기](walkthrough.md#경영-지표-열람)

| 결정할 일 | 승인 후 확인할 곳 |
| --- | --- |
| 사내 앱, AWS 권한, Figma 팀 참여 | 신청자가 [업무 도구][tools]에서 해당 권한이 **사용 중**인지 확인합니다. |
| ChatGPT Enterprise 좌석과 월 예산 | 신청자가 [내 신청][mine]에서 승인된 금액과 사용 상태를 확인합니다. [예산 원장](licenses.md#chatgpt-enterprise-접근과-월-예산-확인하기)에는 별도의 예약 작업이 금액을 기록합니다. |
| Figma 좌석 | 신청자가 **현재**와 **예정** 좌석을 대조합니다. 담당자가 [좌석 배정][assignments]에서 확정한 뒤 신청자 화면에 **사용 중**으로 표시되는지 확인합니다. |

[직원의 첫 신청](portal.md) · [권한별 담당자](#그룹별-가입-정책) · [담당자 변경](#승인자-인계하기) · [알림](#알림) · [좌석과 월 예산](licenses.md)

## 그룹별 가입 정책

아래 표에는 [기본 정책][policy]에 등록된 승인자의 사내 아이디를 적었습니다. 승인자가 두 명이어도 **한 명만** 결재하면 됩니다. 직원은 Grouper의 가입 신청서로 사내 앱과 팀·환경 권한을 신청합니다. 승인받은 권한은 포털에서 추가 결재 없이 반납할 수 있습니다.

| 업무 도구 | Grouper 그룹 | 신청 대상 | 승인자 |
| --- | --- | --- | --- |
| 사내망 원격 접속 | `access:VPN` | 전 직원 | `bob` |
| 경영 지표 열람 | `access:Reporting` | 전 직원 | `bob`, `maya.patel` |
| 데이터 연구 자료 열람 | `access:DataResearch` | 데이터 부서 | `jisoo.han` |
| Vaultwarden 웹 금고 | `access:Vaultwarden` | 전 직원 | `admin` |
| RabbitMQ 관리 화면 | `access:RabbitMQ` | 전 직원 | `admin` |
| OpenBao | `access:OpenBao` | 전 직원 | `admin` |
| AWS · 개발 환경 관리 | `access:aws:Development` | 전 직원 | `jae.park` |
| AWS · 운영 환경 조회 | `access:aws:Operations` | 전 직원 | `sofia.chen` |
| AWS · 비용 분석 | `access:aws:Billing` | 전 직원 | `owen.song` |
| Figma · 제품 디자인 | `access:figma:ProductDesign` | 전 직원 | `ella.shin` |
| Figma · 브랜드 디자인 | `access:figma:Brand` | 전 직원 | `ian.yoo` |

Vaultwarden, RabbitMQ, OpenBao는 `admin`이 신청을 승인합니다. 포털에서 받는 권한은 [앱 로그인 권한](../keycloak/README.md#앱-로그인-권한-변경)입니다. RabbitMQ와 OpenBao의 관리자 권한은 별도 AD 그룹에서 부여합니다.

[좌석 신청](licenses.md)을 검토할 때는 등급과 월 예산을 함께 확인합니다. 승인 전에는 신청자가 직접 취소할 수 있습니다. 이미 사용 중인 좌석을 반납하려면 다시 승인을 받아야 합니다.

| 맡은 일 | Grouper 담당자 그룹 | 기본 구성원 |
| --- | --- | --- |
| ChatGPT Enterprise 신청·변경·반납 승인 | `app:approvers:chatgptSeats` | `maya.patel`, `bob` |
| Figma 좌석 신청·변경·반납 승인 | `app:approvers:figmaSeats` | `ella.shin`, `bob` |
| Figma 일괄 배정과 서비스별 예산 원장 관리 | `app:license:operators` | `bob`, `jisoo.han`, `admin` |

신서연(`ella.shin`)은 Figma 좌석 신청과 제품 디자인 팀 참여 신청을 각각 승인합니다. 한지수(`jisoo.han`)는 Figma 좌석을 일괄 배정할 수 있지만 좌석 신청을 결재할 권한은 없습니다. Bob은 좌석 신청을 승인하고 배정도 맡습니다. 좌석 운영자 권한만으로는 AWS나 Figma 팀 신청을 결재할 수 없습니다.

**단독 승인자도 신청한 뒤 승인함에서 결재해야 합니다.** Bob이 VPN을 신청하면 **내 신청**과 **승인함** 양쪽에 표시됩니다. 경영 지표 열람은 Bob과 Maya Patel이 함께 담당하므로 Bob의 신청은 Maya Patel의 승인함에만 표시됩니다. 좌석 신청·변경·반납에도 같은 규칙을 적용합니다.

## 신청과 결재 실습

[기동과 로그인 준비](setup.md)를 마칩니다. 신청자와 승인자가 다르면 서로 다른 브라우저 프로필로 로그인합니다. 실습에서는 로컬 AD와 SCIM 디렉터리, 로그인 확인 화면을 사용합니다. 실제 VPN에 연결하거나 사내 자료와 AWS 리소스에 접근하지 않습니다.

### 출장에 필요한 권한만 승인하기

김민지(`minji.kim@example.org`)와 Bob(`bob@example.org`) 계정으로 각각 로그인합니다. 김민지의 화면에서 사내망 원격 접속과 경영 지표 열람이 모두 **신청 가능**인지 확인하세요. 이미 받은 권한이나 승인 대기 중인 신청이 있다면 두 항목 모두 신청할 수 있는 다른 직원 계정을 쓰세요.

1. 김민지가 [업무 도구][tools]에서 **사내망 원격 접속**과 **경영 지표 열람**을 각각 신청합니다. 사유는 1~500자로 적습니다. 예를 들어 사내망 접속에는 “부산 출장 중 사내 발주 시스템에서 납품 일정을 확인합니다.”라고 쓰고 경영 지표 열람에는 “출장 보고서에 전사 매출 추이를 첨부하려고 합니다.”라고 씁니다.
2. Bob은 [승인함][inbox]에서 `minji.kim`의 신청 두 건을 찾습니다. 납품 일정 확인에 필요한 사내망 접속 신청에서 **승인 → 승인하기**를 누릅니다.
3. Bob은 전사 매출 열람 신청에서 **반려**를 선택합니다. “출장 보고서에는 영업팀이 제공하는 부산 지역 매출 요약을 사용해 주세요.”라고 적고 **반려하기**를 누릅니다. 권한과 좌석 모두 반려 사유는 선택 사항이며 입력할 때는 1~500자로 적습니다.
4. 김민지가 [내 신청][mine]에서 두 신청의 처리 결과와 **반려 사유**를 확인합니다. **업무 도구**에서 사내망 접속이 **사용 중**이면 **열기**를 누릅니다. 로그인 계정이 `minji.kim`이고 도구 ID가 `vpn`인지 확인합니다. 경영 지표에는 열기 버튼이 없어야 합니다.
5. 출장 후 김민지가 **사내망 원격 접속 → 반납 → 권한 반납**을 누릅니다. **반납 처리 중**이 끝나면 [VPN](https://vpn.poc.localhost:8443/)에서 로그아웃한 뒤 다시 접속해 접근이 거부되는지 확인합니다. 이미 열려 있는 화면은 자동으로 닫히지 않습니다. [도구별 로그인과 세션 만료](oidc.md#업무-도구별-로그인-확인)를 참고하세요.

### AWS 개발·운영·비용 권한 나누기

김민지가 결제 지연을 분석한 뒤 재현 환경을 만듭니다. 다음 달에는 클라우드 비용을 검토합니다. IAM Identity Center에서 계정이 언제 처음 생성되는지 확인하려면 AWS 권한을 신청한 적이 없는 직원으로 시작하세요.

1. 김민지가 **AWS → 권한 선택 → 운영 환경 조회 → 신청**을 누릅니다. Sofia Chen(`sofia.chen`)이 사유를 확인하고 승인합니다. **사용 중**이 되면 [개인 설정 → 일반 → 내 프로필][profile]을 열고 **내 서비스 계정**에서 IAM Identity Center 사용자 ID를 복사해 둡니다.
2. 이제 AWS 카드에 **권한 관리**가 표시됩니다. 김민지가 **개발 환경 관리**를 별도로 신청합니다. 박재(`jae.park`)가 승인하면 김민지는 **내 업무 권한**에서 운영 환경 조회와 개발 환경 관리가 모두 표시되는지 확인합니다.
3. 김민지가 결제 지연의 원인을 찾으면 **AWS → 권한 관리 → 운영 환경 조회 → 반납 → 권한 반납**을 누릅니다. 개발 권한만 남아야 합니다. 재현 작업이 끝나면 개발 권한도 반납합니다.
4. 두 권한이 모두 사라져도 **내 서비스 계정**에는 기존 사용자 ID가 남습니다. 김민지가 **비용 분석**을 신청하고 송태현(`owen.song`)이 승인합니다. 김민지는 사용자 ID가 처음 복사해 둔 ID와 같은지 확인합니다. **내 업무 권한**의 AWS 항목에는 비용 분석만 있어야 합니다.

관리자는 별도 브라우저에서 `admin@example.org`로 [실습용 SCIM 관리 화면](scim.md)에 로그인해 단계마다 그룹 구성을 대조할 수 있습니다. Figma의 팀 권한도 팀별로 신청하고 반납합니다. 팀을 떠나도 [좌석 등급과 월 예산](licenses.md#figma-두-자리를-한-번에-배정하기)은 유지됩니다.

### 이미 처리한 신청을 바로잡으려면

| 상황 | 처리 방법 |
| --- | --- |
| 두 사람이 같은 건을 열었습니다. | 먼저 승인하거나 반려한 사람의 결정만 기록됩니다. 다른 창에서 처리할 수 없다는 안내가 나오면 **승인함**을 새로 고치세요. |
| 실수로 반려했습니다. | 신청자에게 사유를 설명하고 새 신청을 요청하세요. 처리가 끝난 건과 새 신청은 별도 이력으로 남습니다. |
| 다른 권한을 승인했습니다. | 신청자에게 바로 알리고 해당 권한을 반납하도록 안내하세요. 좌석을 잘못 승인했다면 반납 신청도 승인합니다. 접근 권한을 급히 회수해야 한다면 IT 담당자에게 서비스의 기존 로그인 세션까지 확인해 달라고 요청하세요. |
| Figma 배정을 검토하던 중 금액이 바뀌었습니다. | 확정 전이면 **돌아가기**로 최신 내역을 다시 검토하세요. 일부만 확정됐다는 안내가 나오면 [좌석 배정][assignments]에서 남은 건만 다시 확인하세요. |

## Grouper 기본 화면에서 처리하기

포털과 [Grouper][grouper]에서 사내 앱이나 AWS·Figma 그룹의 권한을 신청할 때는 같은 신청서를 사용합니다. 두 곳 중 한 곳에서만 신청하세요. 좌석 신청은 포털의 승인함에서 처리합니다.

1. 김민지가 Grouper에서 `access:DataResearch`를 찾아 **Group actions → Join group**을 누릅니다. “최근 3개월간 고객 재방문율을 분석합니다.”라고 적고 **Submit**을 누릅니다.
2. 김민지가 **Miscellaneous → Forms → My forms**에서 방금 제출한 신청이 대기 중인지 확인합니다.
3. 한지수가 [Forms waiting for my approval][forms]에서 해당 행의 **Actions → View form**을 열어 처리합니다. Backstage의 [승인함][inbox]에서도 같은 신청을 처리할 수 있습니다.
4. 승인 후 김민지가 포털에서 **사용 중**을 확인하고 **업무 도구 → 데이터 연구 자료 열람 → 열기**를 누릅니다. 작업을 마치면 포털에서 반납합니다.

**이전 신청만 보이거나 Approve 버튼이 없나요?** Grouper의 기본 승인 목록에는 최대 5분간 같은 결과가 표시됩니다. 반납 직후 다시 신청했다면 이전 건이 남아 있을 수 있습니다. [Backstage 승인함][inbox]에서 **새로 고침**을 누르고 신청 시각과 사유를 대조하거나 5분 뒤 Grouper에서 목록을 다시 여세요.

Grouper의 **My groups → My memberships**에서 가입한 그룹을 찾을 수 있습니다. 승인형 그룹의 구성원은 해당 그룹의 `READ` 권한이 있어 다른 가입자도 조회할 수 있습니다.

Grouper 기본 화면에서는 Grouper의 승인 규칙과 관리자 권한이 적용됩니다. 포털은 결재 시점에 다른 승인자가 있으면 본인 결재를 막습니다. 승인 전에는 신청자의 부서도 다시 확인합니다. Grouper 기본 화면에서는 이 본인 결재 제한이 적용되지 않습니다. 관리자가 Grouper에서 멤버십을 직접 바꾸면 이 절차를 거치지 않습니다.

### 신청서 없이 가입하는 예시

| Grouper 그룹 | 가입과 탈퇴 |
| --- | --- |
| `access:examples:Community` | 전 직원이 직접 가입하고 탈퇴할 수 있습니다. |
| `access:examples:DataLab` | 데이터 부서만 직접 가입할 수 있습니다. 탈퇴는 담당자에게 요청합니다. |
| `access:examples:Equipment` | 전 직원이 검색할 수 있고 Bob이 구성원을 지정합니다. |
| `access:examples:IncidentReview` | Bob과 시스템 관리자가 조회하고 구성원을 지정합니다. |
| `access:org:department-Data` | [조직 동기화 작업](../grouper/mounts/scripts/organization.gsh)이 AD의 부서 이동을 반영합니다. |

**My groups → Groups I can join**에서 직접 가입할 수 있는 그룹을 찾습니다. `OPTIN`은 자율 가입, `OPTOUT`은 자율 탈퇴를 허용합니다. 승인형 그룹에는 `OPTIN`을 주지 않습니다. 데이터 부서 직원은 `access:custom` 폴더의 `CREATE` 권한으로 그룹을 만들 수 있습니다.

직원 명단에 `bob`이 없거나 Bob이 재직 중이 아니더라도 예제 그룹의 관리 권한이 다른 직원에게 자동으로 넘어가지는 않습니다. Data 부서가 없으면 DataLab 가입 권한과 `access:custom` 폴더에 그룹을 만들 권한을 부여하지 않습니다. [권한 원장][policy]에서 승인자나 신청 대상으로 지정했다면 해당 계정과 부서가 반드시 존재해야 합니다.

## 승인자 인계하기

### 어디를 바꿀까?

| 변경할 내용 | 원장과 필드 |
| --- | --- |
| 도구 이름, 설명, 검색어, 신청 사유 예시 | [Component](../portal/config/components.yaml)의 `spec.title`, `description`, `keywords`, `placeholder` |
| 서비스 계정에 추가로 표시할 항목 | [ScimConnection](../portal/config/scim-connections.yaml)의 `spec.attributes` |
| 사내 앱 또는 팀·환경 권한의 담당자와 신청 대상 | [AccessPolicy][policy]의 `spec.application.request` 또는 `spec.permissions[].request`에서 `approvers`와 선택 항목 `eligible` |
| 좌석 승인자, 등급별 기본 예산, [승인 후 처리 방식](licenses.md#서비스별-좌석-처리-방식) | [AccessPolicy][policy]의 `spec.seats.request.approvers`, `spec.seats.options[].budget`, `spec.seats.fulfillment` |
| 좌석 배정과 원장 관리 담당자 | `grouper-operators` 정책의 `spec.licenseOperators` |

Component, AccessPolicy, ScimConnection은 `portal` 네임스페이스에 있습니다. AccessPolicy와 ScimConnection의 `spec.targetRef.name`이 같은 네임스페이스의 `Component.metadata.name`을 가리킵니다. Component의 `spec.owner`는 유지보수 팀입니다.

승인자와 배정 담당자는 [직원 명단](../ad/mounts/staff.psv)의 `bob`, `maya.patel`처럼 **사내 아이디**로 지정합니다. 재직 상태가 `active`이고 `access:org:Employee`에 직접 가입한 직원이어야 합니다. [Grouper 초기화 스크립트](../grouper/mounts/scripts/seed.gsh)는 AD에서 아이디를 조회해 **Consistency GUID**로 담당자를 등록합니다. 신청서와 결정 기록에서도 이 GUID로 직원을 구분합니다. [식별자와 조직 동기화](ad-identity.md)에서 로그인 ID와 GUID의 관계를 확인할 수 있습니다.

예를 들어 `data-research-signin` 정책의 `eligible`은 `access:org:department-Data`입니다. 데이터 부서 직원 김민지는 신청할 수 있고 영업 부서 직원 Maya Patel은 신청할 수 없습니다. 이 조건은 Grouper의 그룹 열람 권한과 신청 단계에 모두 적용됩니다.

기본 설정으로 기동하면 [Toolbox](../bootstrap/sync_access.py)가 YAML을 검증해 클러스터에 적용합니다. 그런 다음 클러스터에서 Component, AccessPolicy, ScimConnection을 다시 읽어 서비스별 설정 파일을 만듭니다. Grouper가 담당자 그룹과 신청서를 갱신하고 실제 멤버십을 확인해 신청·결재 자격을 판단합니다. Backstage는 그 결과를 보여 줍니다. [서비스 목록](https://backstage.poc.localhost:8443/catalog)에는 도구 소개와 신청 화면으로 가는 링크를 공개합니다.

### AWS 개발 환경을 엔지니어링 부서만 신청하도록 바꾸기

신청 자격을 좁혀도 기존 사용자가 이미 받은 개발 환경 관리 권한은 유지됩니다. 누구의 권한을 유지하고 누구의 권한을 회수할지 먼저 정하세요. 아래 실습에는 별도 환경을 사용합니다. 권한 원장은 기본 설정대로 파일에서 읽습니다.

1. 데이터 부서의 김민지가 **AWS → 개발 환경 관리**를 신청하고 박재가 승인합니다. **사용 중**이 되면 김민지가 [내 서비스 계정](scim.md#반납-뒤에도-계정이-활성으로-보일-때)에서 AWS 사용자 ID를 복사합니다.
2. 해당 권한의 미결 신청을 모두 처리한 뒤 [권한 원장][policy]의 `aws-permissions`에서 `id: Development`를 찾습니다. `request` 아래 `approvers`와 같은 깊이에 `eligible: access:org:department-Engineering`을 추가하고 `./start.sh backstage`를 실행합니다.
3. 김민지가 **AWS → 권한 관리**에서 **개발 환경 관리**를 반납합니다. SCIM에서 김민지가 해당 그룹의 구성원으로 남아 있는 동안 **반납 처리 중**이 표시될 수 있습니다. [회수가 끝나면](scim.md#aws-권한을-두-개-받았다가-반납하기) 김민지의 화면에서 이 권한의 신청 버튼이 사라집니다. AWS 사용자 ID는 그대로 유지됩니다.

다른 실습을 계속하려면 추가한 `eligible` 한 줄을 지우고 같은 명령으로 다시 반영합니다.

### VPN 담당자를 Bob에서 Maya Patel로 바꾸기

1. 실습 환경에서 김민지가 VPN을 신청합니다. Bob은 이 신청을 대기 상태로 둡니다.
2. [`vpn-signin` 정책][policy]의 `spec.application.request.approvers`를 `[bob, maya.patel]`로 바꿉니다. `./start.sh backstage`를 실행해 두 사람의 승인함에 김민지의 신청이 보이는지 확인합니다.
3. 승인자를 `[maya.patel]`로 바꾸고 같은 시작 명령을 실행합니다. **새로 고침**을 누르면 김민지의 미결 건은 Maya의 승인함에 남고 Bob의 승인함에서는 사라집니다. Maya 본인의 미결 신청이 있으면 이제 Maya가 직접 결재할 수 있습니다.
4. Maya가 김민지의 신청을 결재하고 김민지가 결과를 확인합니다. 기본 실습으로 돌아가려면 먼저 김민지가 VPN 권한을 반납합니다. 그다음 승인자를 `[bob]`으로 복원하고 같은 명령을 실행합니다.

시작 명령을 실행할 때마다 승인자·운영자 그룹을 원장에 맞게 갱신합니다. 일반 직원은 기존에 가입한 그룹에 그대로 남습니다. Grouper에서 수동으로 추가한 담당자는 다음 기동 때 빠질 수 있습니다. 컨테이너만 재시작하면 원장을 다시 적용하지 않습니다.

```sh
./poc exec toolbox kubectl -n portal get accesspolicies.portal.syscall.io vpn-signin -o yaml
./poc exec toolbox sh -c 'poc-runtime permissions | jq ".requests[\"access:VPN\"]"'
```

첫 명령은 클러스터에 저장된 정책을, 두 번째는 현재 서비스에 반영된 설정을 보여 줍니다. `[seed]` 단계에서 변경이 거부됐다면 두 결과가 다를 수 있습니다. 실제 승인자는 Grouper의 `app:approvers:requestVPN`에서 확인합니다.

[클러스터에 직접 정책을 등록하는 환경](poc-infra.md#리소스-변경)에서는 클러스터의 리소스를 바꾸고 `PORTAL_CATALOG_SOURCE=cluster ./start.sh backstage`를 실행합니다. 이 모드는 `portal`에 있는 모든 Component, AccessPolicy, ScimConnection를 읽습니다. 기본 모드는 파일에 선언된 리소스만 다시 읽습니다.

### 인계나 정책 변경이 멈췄을 때

같은 작업 폴더에서 기동 명령을 동시에 실행하면 두 번째 명령은 바로 종료됩니다. 먼저 실행한 명령이 끝나면 잠금이 자동으로 풀립니다. 그때 다시 배포하세요.

담당자가 휴직하면 **후임자에게 먼저 인계**하는 편이 안전합니다. 휴직과 정책 변경을 함께 적용할 때 `[seed]` 단계에서 정책 변경이 거부돼도 AD에는 이미 휴직이 반영됐을 수 있습니다. 설치가 끝난 환경에서는 시작 스크립트가 기존 정책을 유지한 채 휴직자의 미결 신청을 닫고 권한을 회수하며 서비스 계정을 중지합니다. 기동 결과는 실패로 기록됩니다. 로그에서 `[employment]`와 `[accounts]`를 확인하세요. 거절된 변경을 되돌릴 때는 재직 중인 후임자를 남겨 두고 `./start.sh backstage`로 다시 적용하세요. 휴직자를 다시 활성화해서 처리하지 마세요.

| 상황 | 처리 순서 |
| --- | --- |
| `eligible` 변경 | 승인자가 대기 중인 신청을 먼저 처리합니다. 이미 승인한 신청은 Grouper가 그룹 가입 절차를 마칠 때까지 기다립니다. 신청 대상을 줄여도 기존 권한은 남으므로 회수할 대상은 별도로 확인합니다. |
| 담당 부서 이동 | 포털은 승인할 때 신청 자격을 다시 확인합니다. 데이터 부서를 떠난 직원의 연구 자료 신청은 반려하고 새 소속에서 필요한 권한을 확인합니다. |
| 사내 아이디가 비어 있거나 **계정 조회 불가**가 보임 | 신청자의 Consistency GUID로 현재 AD 계정을 찾지 못했습니다. 좌석 신청에는 접수 당시 이름이 남을 수 있습니다. 이름만 보고 승인하지 마세요. [재직 상태](domain.md#입사부터-퇴사까지-명단-관리)를 확인하고 더 이상 필요 없는 신청은 반려합니다. |
| `AD identity changed` | 같은 이름의 사내 앱 그룹이 예전과 다른 GUID를 사용합니다. 이전 AD 그룹과 현재 그룹을 대조하세요. 계정·그룹을 복구하거나 옮길 때는 [식별자 관리 절차](ad-identity.md)를 따릅니다. |
| 권한 삭제, 그룹·신청서·전송 대상 변경 | 이전 설정을 유지한 채 미결 신청을 처리하고 그룹을 비웁니다. AD나 SCIM에서도 해당 그룹에 남은 구성원이 없는지 확인한 뒤 새 설정을 적용합니다. 기동 도중에 멈췄다면 이전 원장을 복원하고 다시 기동해 해당 권한을 반납할 수 있는지부터 확인합니다. |

**사내 앱을 폐기할 때**는 반납을 마친 뒤에도 AD의 `Portal-*` 그룹과 `svc_grouper`의 쓰기 위임, [Keycloak 클라이언트와 역할](../keycloak/README.md#적용과-확인), 클러스터의 앱 전용 Secret이 남아 있는지 확인하세요. 정책에서 항목을 지워도 이 리소스가 모두 자동으로 삭제되지는 않습니다. 다른 앱에 같은 이름을 쓰려면 이전 앱의 설정부터 정리합니다.

## 알림

| 확인할 곳 | 수신자와 시점 |
| --- | --- |
| [Backstage 알림][notifications] | 승인자가 **승인 요청**을 누르면 승인함이 열립니다. 신청자가 **신청 승인** 또는 **신청 반려**를 누르면 내 신청이 열립니다. 좌석 신청도 포함합니다. |
| [Mailpit 공유 메일함](https://mail.poc.localhost:8443/) | Grouper 기본 신청서의 결재 요청과 결과 메일을 받습니다. 직원의 이메일 주소로 필터링해 확인합니다. |
| `./poc kubectl -n portal logs --tail=50 deploy/relay` | 알림을 켠 사내 앱에서 실제 가입·탈퇴가 발생하면 그룹명과 `subjectId`를 기록합니다. 이름과 사내 아이디는 조회할 수 있는 항목만 표시합니다. |

[Knative PingSource](../knative/config/portal-ping.yaml)는 15초마다 중계기를 호출합니다. 중계기는 [전송 대상](../grouper/mounts/postgres/workflow-notifications.sql)을 한 번에 최대 50건 읽어 RabbitMQ에 발행합니다. 승인 요청과 처리 결과 모두 **보내기 직전**에 신청 상태와 수신자를 다시 확인합니다.

- **승인 대기 중**이면 현재 결재할 수 있는 담당자에게 보냅니다. 신청자가 단독 승인자라면 본인에게 보냅니다. VPN 담당자를 Bob에서 Maya로 바꿨다면 미결 신청은 Maya에게 안내합니다.
- **다음 조회 전에 승인하거나 반려**하면 신청자에게 결과만 보냅니다. 직원이 좌석 신청을 취소하면 승인 요청도 전송 대상에서 빠집니다.
- **이미 보냈거나 전송 중인 알림**은 담당자가 바뀌거나 신청이 끝나도 남을 수 있습니다. 알림을 눌렀는데 신청이 안 보이면 [승인함][inbox]을 새로 고쳐 지금 처리할 건을 확인합니다.

**알림이 오지 않으면 먼저 승인함과 내 신청을 확인하세요.** 현재 직원의 Consistency GUID와 사내 아이디가 일대일로 연결되지 않으면 발송을 보류합니다. 운영자는 [알림 저장 위치와 재시도](backstage-configuration.md#저장-위치와-반영-시점)를 확인하세요. 중계기가 알림을 보낸 직후 전송 이력을 저장하지 못하면 이미 읽은 알림이 다시 표시될 수 있습니다.

### Slack 채널로 전달하려면

**Slack 계정 자동 등록**은 `slack-roster`의 `spec.accountProvisioningGroup`을 따릅니다. 기본값은 `access:org:Employee`입니다. [SCIM 동기화](scim.md)로 직원 프로필을 반영합니다.

**사내 앱 가입·탈퇴 알림**은 `spec.application.notifications`에 `{event: MembershipChanged, provider: Slack}`을 추가해 켭니다. 기본 대상은 VPN과 경영 지표 열람입니다. [Grouper 이벤트 필터](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-portal-jobs.properties)와 [중계기](../slack-relay/image/src/main.go)가 같은 목록을 사용합니다. 담당자가 직접 처리한 가입·탈퇴도 RabbitMQ와 Knative를 거쳐 전달됩니다.

기본 설정에서는 중계기에 로그만 남습니다. Slack을 켜면 중계기가 채널에 “access:VPN 그룹에 김민지 (minji.kim) 추가”처럼 그룹명과 직원 정보를 보냅니다. 이름과 사내 아이디 중 어느 쪽도 조회할 수 없으면 **조회할 수 없는 사용자**로 표시합니다.

기본 설정에서는 Pod가 외부로 새 연결을 열려고 하면 노드가 차단합니다. 실습에서는 외부 Slack 채널로 보내는 기능을 끄고 [로컬 중계기](../slack-relay/config/deployment.yaml)와 테스트 수신기로 메시지 내용을 확인합니다.

## 상태가 바뀌지 않을 때

- **담당자 전용 메뉴입니다.** 승인함을 열 때는 현재 로그인한 직원이 [승인자 그룹](#그룹별-가입-정책)에 등록됐는지, 좌석 배정 화면을 열 때는 배정 담당자인지 확인합니다.
- **검토할 신청이 없습니다.** 대상 그룹과 현재 승인자를 확인합니다. 공동 승인자가 있으면 본인 신청은 내 승인함에 표시되지 않습니다. [워크플로 데몬](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-portal-jobs.properties)은 15초마다 동작합니다. Grouper 기본 목록은 갱신에 몇 분이 걸릴 수 있습니다.
- **승인 후 계속 반영 중입니다.** Grouper가 가입 처리를 마쳤는지 먼저 봅니다. 사내 앱은 [30초 주기의 AD 반영 작업](../grouper/mounts/scripts/directory-groups.gsh)과 `Portal-` 그룹, Keycloak의 `signin` 역할을 확인합니다. AWS와 Figma 팀은 [SCIM 디렉터리](scim.md), Figma 좌석은 [배정 내역](licenses.md)을 확인합니다.
- **승인받은 권한에 반납 버튼이 없습니다.** Grouper가 그룹 가입과 완료 메일 처리를 모두 기록할 때까지 기다립니다. 메일 전송이 반복해서 실패하면 워크플로 작업과 [메일 설정](setup.md#keycloak-로그인과-접근-정책)을 확인합니다. 그룹 가입과 완료 메일 처리가 끝나면 AD·SCIM에 반영되기 전에도 반납할 수 있습니다.
- **반납 처리 중으로 남아 있습니다.** 서비스 계정이 비활성 상태여도 그룹에 남아 있으면 화면에는 반납 처리 중으로 표시됩니다. 관리 화면에서 그룹 구성원 목록에 서비스 계정이 남아 있는지 확인합니다. Figma 좌석은 [배정 담당자의 반납 확정](licenses.md#연속-반납과-마지막-한-자리)도 필요합니다.
- **제출 직후 오류가 났습니다.** 처리 결과를 확인할 수 없다는 안내가 뜨면 **다시 조회**를 누릅니다. 상태가 바뀌었다면 창을 닫고 [내 신청][mine] 또는 [승인함][inbox]에서 처리 여부를 확인합니다. **반영 상태 확인 불가**는 대상 조회에 실패했을 때 표시됩니다. 요청과 응답은 [업무 도구 신청·승인 API](../backstage/image/src/examples/api/grouper.yaml)에서 확인합니다.

## 브라우저로 전 과정 검사하기

[브라우저 준비](testing.md#브라우저)를 마친 뒤 기본 환경에서 김민지의 권한과 신청 내역을 확인합니다. 김민지에게 VPN, 경영 지표 열람, 데이터 연구 자료 열람 권한이 모두 없고 대기 중인 신청도 없을 때 검사를 시작합니다. [포털 검사](../test/backstage.ts)는 VPN 신청을 한 번 반려한 뒤 새 신청을 승인합니다. [앱 로그인 검사](../test/tool-access.ts)는 승인 전후와 반납 뒤의 접근 결과를 대조합니다.

```sh
node test/tool-access.ts minji.kim before
node test/backstage.ts minji.kim access:VPN reject
node test/backstage.ts minji.kim access:VPN approve
node test/tool-access.ts minji.kim after vpn --logout
node test/backstage.ts minji.kim access:VPN return
node test/tool-access.ts minji.kim returned
```

기존 탭의 세션이 만료되는지도 확인하려면 승인 직후 위 명령의 마지막 세 줄 대신 `node test/tool-access.ts minji.kim --return-active vpn`을 실행합니다.

Grouper 기본 신청서를 검사할 때는 `node test/workflow.ts minji.kim DataResearch`로 신청합니다. 이어서 `node test/workflow.ts jisoo.han DataResearch minji.kim`으로 승인합니다. 검사를 마치면 `node test/backstage.ts minji.kim access:DataResearch return`으로 반납합니다. 반납 후에도 신청 이력과 이미 받은 알림은 남습니다.

[policy]: ../portal/config/permissions.yaml
[tools]: https://backstage.poc.localhost:8443/grouper
[profile]: https://backstage.poc.localhost:8443/settings
[assignments]: https://backstage.poc.localhost:8443/seat-assignments
[mine]: https://backstage.poc.localhost:8443/my-requests
[inbox]: https://backstage.poc.localhost:8443/approvals
[notifications]: https://backstage.poc.localhost:8443/notifications
[grouper]: https://grouper.poc.localhost:8443/
[forms]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2GrouperWorkflow.formsWaitingForApproval
