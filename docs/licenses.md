# 좌석 승인부터 월 예산 대조까지

**승인 후 언제부터 쓸 수 있나요?** [내 신청][mine]에서 승인 결과와 현재 상태를 함께 확인하세요. Figma 좌석은 운영자가 배정을 확정해야 합니다. ChatGPT Enterprise 전용 디렉터리에서 신청자의 계정이 활성 상태이고 서비스 그룹에 가입돼 있으면 신청 상태가 **사용 중**으로 바뀝니다.

좌석은 직원에게 배정하는 이용 등급이고 월 예산은 회사가 승인한 금액입니다. 결과는 로컬 디렉터리와 PostgreSQL 원장에서 확인합니다.

처음 실습한다면 Figma와 ChatGPT Enterprise 중 하나를 고르세요. Figma는 두 직원에게 좌석을 배정하고 [한 자리씩 반납](#두-명에서-한-명으로-한-명에서-0명으로)합니다. ChatGPT Enterprise는 접근 권한과 월 예산을 따로 확인합니다. 원장에 금액을 기록해 보려면 **처음 30달러를 승인한 직후** [쓰기 설정](#예약-작업과-쓰기-전환)을 바꾸세요.

[직원 포털 사용법](portal.md) · [Figma 일괄 배정](#figma-두-자리를-한-번에-배정하기) · [ChatGPT 예산](#chatgpt-enterprise-접근과-월-예산-확인하기) · [반납 한도](#연속-반납과-마지막-한-자리) · [변경표 재시도](#grouper에서-변경표-조회와-재시도) · [좌석 정책](#서비스별-좌석-처리-방식) · [Web Services](#web-services)

| 확인할 항목 | 승인 후 달라지는 값 | 반영 확인 |
| --- | --- | --- |
| Figma 좌석 | `app:figma:users` 직접 멤버십의 등급과 월 예산 | 운영자가 [좌석 배정][assignments]에서 확정한 뒤 원장의 등급과 금액이 일치하면 **사용 중** |
| Figma 팀 참여 | 제품 디자인 또는 브랜드 디자인 그룹 가입·탈퇴 | [서비스 디렉터리](scim.md#chatgpt-enterprise와-figma의-차이)에서 해당 팀의 가입 상태 확인 |
| ChatGPT Enterprise 접근 | `app:chatgpt:users` 가입·탈퇴 | ChatGPT 전용 디렉터리에서 활성 사용자의 그룹 가입까지 확인하면 **사용 중** |
| ChatGPT 월 예산 | 같은 멤버십에 승인 금액 저장 | [Grouper 변경표][desk]에서 원장 반영 여부 확인. 기본 설정에서는 승인 금액과 원장 금액의 차이만 표시 |

## Figma 두 자리를 한 번에 배정하기

[📷 Figma 좌석과 팀 권한을 고르는 화면](walkthrough.md#figma-두-자리-배정)

[설치와 로그인](setup.md)을 마치면 김민지와 이하나 모두 Figma 좌석이 없고 배정 대기 중인 건도 없는지 확인합니다. 마지막 반납까지 따라 하려면 다른 직원의 좌석도 없는 **전용 실습 환경**을 쓰세요. [빈 환경에서 시작하는 동기화 검사](testing.md#좌석-동기화와-승인)도 할 예정이라면 먼저 마치세요.

신청자와 담당자는 쿠키를 공유하지 않도록 서로 다른 브라우저 프로필로 로그인합니다. `.local/demo-accounts`에서 로그인 ID 뒤에 `@example.org`가 붙은 계정을 찾습니다.

| 담당 | 로그인 ID | 이번에 할 일 |
| --- | --- | --- |
| 김민지 | `minji.kim` | 결제 화면을 구현할 Dev 좌석 신청 |
| 이하나 | `hana.lee` | 결제 화면의 공통 컴포넌트를 편집할 Full 좌석 신청 |
| 신서연 | `ella.shin` | 두 신청의 업무 사유, 등급과 월 예산 검토 |
| Bob | `bob` | 두 사람에게 좌석을 한 번에 배정하고 결과 확인 |

1. 김민지가 [업무 도구][tools]에서 **Figma → 좌석 선택 → Dev · 개발**을 고릅니다. 월 예산 `15`를 확인하고 “결제 화면을 구현하려고 Dev Mode에서 여백과 색상을 확인합니다.”라고 적어 신청합니다.
2. 이하나는 **Full · 디자인**과 월 예산 `25`를 선택하고 “결제 버튼과 오류 안내 컴포넌트를 수정합니다.”라고 적어 신청합니다.
3. 신서연은 [승인함][approvals]에서 두 사람의 이름과 로그인 ID, 부서, 사유를 확인합니다. 신청한 좌석 등급과 월 예산을 검토한 뒤 각 신청에서 **승인 → 승인하기**를 누릅니다. 두 직원의 [내 신청][mine]에는 결정이 **승인**, 현재 상태가 **배정 대기**로 표시됩니다. 기본 설정에서는 Bob도 Figma 좌석을 승인할 수 있습니다.
4. Bob이 [좌석 배정][assignments]에서 두 사람의 로그인 ID, 좌석 종류와 **월 예산 변동 +$40**을 대조합니다. **배정 내역 검토**를 누르고 **Figma · 배정 전 최종 확인**에서 배정할 내역이 두 건인지 다시 확인합니다.
5. Bob이 **2건 배정 확정**을 누릅니다. “2건의 배정을 확인했습니다.”가 나오면 두 직원은 각자 **내 신청**에 **사용 중**이 표시되는지 확인합니다. 처리한 행은 배정 목록에서 사라집니다.

**배정 내역 검토**를 누르면 아직 반영하지 않은 Figma 변경 사항이 모두 새 변경표에 담깁니다. 다른 담당자가 승인한 건과 Grouper에서 직접 편집한 건도 포함됩니다. 이 중 일부만 고를 수는 없습니다. 예상 밖의 행이 있으면 **돌아가기**를 누르고 원인을 확인하세요. **확인 필요** 행은 합계에 포함되지 않고 원장에도 반영되지 않습니다.

같은 서비스에는 한 번에 한 건만 **좌석 신청**을 할 수 있습니다. 승인 대기 중인 신청이 있으면 그 건부터 처리하거나 취소하세요. 팀 권한은 별도로 신청합니다. 좌석 승인 전에는 **내 신청 → 신청 취소**로 철회할 수 있습니다. 신청서를 열어 둔 사이 좌석이나 금액이 달라지면 창을 닫고 최신 값을 확인한 뒤 신청서를 다시 엽니다. 접수 후 조건이 바뀌었다면 신청자가 기존 신청을 취소하거나 담당자가 반려한 뒤 다시 신청합니다. 담당자가 남긴 **반려 사유**는 **내 신청**에 표시됩니다.

좌석을 새로 받거나 변경하려면 신청할 때와 승인받을 때 모두 직원 그룹(`access:org:Employee`)에 속해 있어야 합니다. 신청자가 직원 그룹에서 빠진 직후에도 반납 신청의 좌석과 예산이 기존 값과 일치하면 담당자가 승인할 수 있습니다. 이후 [휴직·퇴사 처리](grouper-configuration.md#휴직과-퇴사-처리-확인)가 실행되면 남은 신청은 반납 건까지 모두 취소됩니다. Figma에서 실제로 회수할 좌석은 담당자가 **좌석 배정**에서 확인하고 반영합니다.

### 승인함에서 등급과 금액 확인하기

신서연의 승인함을 휴대전화 화면 너비로 표시한 예입니다. 김민지의 **첫 좌석 신청**과 **기존 좌석 변경 신청**이 어떻게 다른지 비교하세요.

| 처음 Dev를 신청했을 때 | 나중에 Full로 변경을 신청했을 때 |
| --- | --- |
| <img src="images/figma-approve-mobile.png" width="318" alt="좌석이 없는 김민지가 월 15달러의 Dev를 신청했습니다. 승인 후 일괄 배정한다는 안내가 보입니다."> | <img src="images/figma-reject-mobile.png" width="318" alt="월 15달러 Dev에서 월 25달러 Full로 바꾸는 신청에 반려 사유를 작성하는 화면입니다."> |
| 개발 사양을 확인하는 데 Dev가 필요해 승인합니다. Bob이 배정하면 사용할 수 있습니다. | 편집은 이하나가 맡기로 했다면 사유를 적어 반려합니다. 김민지는 기존 Dev 좌석을 계속 씁니다. |

### 좌석 변경과 팀 참여 구분하기

기본 월 예산은 View 0달러, Collab 5달러, Dev 15달러, Full 25달러입니다. 김민지가 구현을 마치고 검토만 한다면 **좌석 변경 → View · 보기**를 선택합니다. 신청서의 월 예산은 자동으로 0이 됩니다.

| 단계 | 김민지에게 배정된 좌석과 월 예산 | 승인된 변경 |
| --- | --- | --- |
| 신청 후 승인 대기 | Dev · $15 | 아직 승인되지 않았습니다. |
| 신서연이 승인한 뒤 **변경 대기** | 현재 Dev · $15 | 예정 View · $0 |
| Bob이 월 예산 변동 **-$15**를 확인하고 배정 확정 | View · $0 | 변경이 끝났습니다. 이하나의 Full은 유지됩니다. |

Figma의 **팀 권한**은 [제품 디자인과 브랜드 디자인](workflows.md#그룹별-가입-정책)으로 나뉩니다. 제품 디자인은 신서연이 승인합니다. 브랜드 디자인은 유지훈(`ian.yoo`)이 승인합니다. 팀 가입 내역은 SCIM 그룹에 반영되며 좌석 변경표에는 표시되지 않습니다. 좌석을 반납할 때 팀에서도 탈퇴해야 한다면 팀별로 권한을 따로 반납합니다.

### 반납 창을 열어 둔 사이에 좌석이 바뀌면

이미 View로 변경했다면 이 예시는 건너뛰세요. 김민지가 Dev 반납 창을 열어 둔 채 다른 탭에서 View로 변경을 신청했고 신서연이 변경을 승인했습니다. 먼저 열어 둔 창에 Dev가 그대로 보여도 **반납 신청**을 누르면 접수가 거절됩니다. 상태가 바뀌었다는 안내가 뜨고 버튼이 비활성화됩니다.

<img src="images/figma-stale.png" width="363" alt="상태가 바뀌었다는 안내와 함께 Dev 반납 신청 버튼이 비활성화된 창">

**닫기**를 누르고 [내 신청][mine]에서 **현재**와 **예정**을 확인하세요. 배정이 끝나면 새 좌석을 확인하고 필요 없을 때만 다시 반납을 신청합니다.

## ChatGPT Enterprise 접근과 월 예산 확인하기

1. 김민지가 **ChatGPT Enterprise → 좌석 신청**에서 월 예산 30달러를 확인하고 “주간 고객 인터뷰를 요약해 제품팀과 공유합니다.”라고 적어 신청합니다. Maya Patel(`maya.patel`) 또는 Bob이 승인합니다.
2. 김민지는 [내 신청][mine]에서 상태가 **사용 중**인지 확인합니다. **반영 중**이면 관리자가 [ChatGPT Enterprise 디렉터리](scim.md#동기화가-늦거나-결과가-다를-때)에서 김민지의 계정이 활성 상태인지, `app:chatgpt:users`에 가입했는지 확인합니다. 변경분은 15초마다 처리하지만 첫 가입은 다음 전체 동기화 때 반영될 수도 있습니다. **원장에 첫 예산을 기록하려면 여기서 [쓰기 전환](#예약-작업과-쓰기-전환)을 진행하세요.**
3. 인터뷰가 늘면 김민지가 **예산 변경**으로 45달러를 신청합니다. 승인 후 기존 멤버십에 새 금액이 저장되고 카드에 승인된 예산이 표시됩니다.
4. 작업이 끝나면 **반납 → 사유 입력 → 반납 신청** 순서로 진행하고 Maya 또는 Bob의 승인을 받습니다. 계정이 비활성 상태여도 디렉터리 그룹에서 빠져야 반납이 완료됩니다. 계정 ID는 다음 신청 때 다시 씁니다. 원장에 예산을 기록했다면 예산이 해제됐는지도 확인합니다.

한 사람이 Figma와 ChatGPT Enterprise를 함께 쓰더라도 예산은 각각의 멤버십에 저장합니다. 예를 들어 ChatGPT 예산을 45달러로 바꿔도 Figma Dev 좌석의 승인 금액은 15달러 그대로입니다. 사내 월 예산은 실제 사용액이나 공급자 청구 한도를 나타내지 않습니다.

### 예약 작업과 쓰기 전환

[기본 일정](../grouper/mounts/connections/grouper-loader.properties)은 매일 **한국 시각 08시와 20시**입니다. 컨테이너의 UTC 기준으로는 `0 0 11,23 * * ?`입니다. 각 작업은 실행 시점의 멤버십과 원장을 다시 읽습니다. 직원이 가입했다가 작업 시작 전에 탈퇴하고 원장에도 배정 내역이 없으면 변경표에 그 직원이 나타나지 않습니다.

| [Grouper 예약 작업][jobs] | 처리 범위 |
| --- | --- |
| `OTHER_JOB_manualSeatPlans` | [수동 좌석 서비스별 변경표](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-licenses.properties)를 발행합니다. 운영자의 승인과 반영이 필요합니다. |
| `OTHER_JOB_membershipBudgetFull` | [공통 예산 작업](grouper-configuration.md#공통-예산-작업)이 `groupBudget` 서비스마다 전체 명단과 원장을 비교합니다. `provisioner.membershipBudget.readOnly = true`에서는 변경표만 남깁니다. |

사내 원장에 월 예산을 기록하는 실습은 **첫 30달러 승인 직후**, 45달러로 변경하기 전에 시작합니다. **쓰기를 켜면 모든 `groupBudget` 서비스에 적용됩니다.** 기본 구성에서는 ChatGPT Enterprise가 해당합니다.

1. Grouper 관리자가 [Daemon jobs][jobs]에서 `OTHER_JOB_membershipBudgetFull`을 한 번 실행합니다. Bob은 [서비스 라이선스 변경표][desk]에서 번호 칸을 비워 둔 채 **조회**를 누릅니다. 김민지의 30달러 예산이 **추가 · 반영 대기**로 표시되는지 확인합니다.
2. 대상 서비스마다 변경표에 나온 **모든 직원**의 배정 내역을 대조합니다. 쓰기를 허용하려면 [로더 설정](../grouper/mounts/connections/grouper-loader.properties)에서 `provisioner.membershipBudget.readOnly`를 `false`로 바꾸고 `./poc up backstage`를 실행합니다. 읽기 전용 설정이 바뀌지 않으면 [설정 우선순위](grouper-configuration.md#설정이-적용되는-순서)를 확인합니다.
3. 같은 예산 작업을 다시 실행하고 새 변경표에서 **반영 확인**을 찾습니다. 예산을 45달러로 바꾸는 신청을 승인한 뒤 작업을 한 번 더 실행하면 **변경** 한 건이 나와야 합니다. 원장과 멤버십의 예산이 일치한 뒤 다시 실행하면 해당 직원의 변경은 0건입니다.
4. [마지막 예산 해제](#연속-반납과-마지막-한-자리)까지 마친 뒤 `readOnly`를 `true`로 복원하고 `./poc up backstage`를 다시 실행해 Grouper 웹과 워커에 적용합니다.

예산 작업은 실행할 때마다 원장과 멤버십의 예산 차이를 새로 계산합니다. 예산 원장이 읽기 전용이어도 각 서비스의 SCIM 디렉터리에는 그룹 가입과 탈퇴가 반영됩니다. **사용 중**인데 예산 변경표가 비어 있다면 먼저 수집 시각과 승인 시각을 대조하세요. 승인 금액이 이미 원장에 기록돼 있어도 변경표에 나오지 않습니다.

## 연속 반납과 마지막 한 자리

서비스별로 **직원이 그룹을 탈퇴한 뒤에도 원장에 남아 있는 관리 대상 좌석**을 셉니다. 아래 한도에 이르면 다른 직원의 반납 신청은 접수해도 바로 승인할 수 없습니다. 먼저 승인한 반납 건을 원장에 반영한 뒤 대기 중인 신청을 다시 열어 승인하세요. 반려하거나 새로 신청할 필요는 없습니다.

| 원장이 관리하는 좌석 수 | 한 번에 회수 가능한 수 |
| --- | --- |
| 1~3개 | 1개 |
| 4~9개 | 절반에서 소수점 이하를 버린 값. 예를 들어 5개면 2개 |
| 10개 이상 | 5개 |

원장에 아직 배정 내역이 없는 좌석은 반납해도 회수 건수에 포함되지 않습니다. 한도는 서비스마다 따로 계산합니다. 포털 밖에서 여러 멤버십을 한 번에 삭제해 한도를 넘으면 변경표 발행이 중단됩니다. 이때는 원래 승인 내역과 실제 명단부터 대조합니다.

**마지막 좌석을 다른 직원에게 넘길 때**는 새 직원의 좌석부터 배정합니다. 새 직원의 신청에 속성이 빠져 있거나 미리 보기 후 예산이 바뀌어 새 좌석을 배정하지 못하면 기존 좌석은 그대로 남습니다. 새 직원이 신청한 등급과 예산을 확인하고 변경표를 다시 만들어 배정과 반납 두 건을 함께 처리하세요.

### 여러 명이 동시에 퇴사했을 때

**다음은 별도의 복구 예시입니다.** 두 직원의 반납을 실습하고 있다면 [두 자리에서 한 자리로 줄이는 단계](#두-명에서-한-명으로-한-명에서-0명으로)로 넘어가세요.

예를 들어 Figma 사용자 두 명이 모두 퇴사하면 [퇴사 처리](grouper-configuration.md#휴직과-퇴사-처리-확인) 단계에서 두 사람을 즉시 그룹에서 제외합니다. 원장에는 두 자리 모두 남지만 일괄 반납 한도는 한 자리입니다. **퇴사자를 다시 그룹에 넣지 마세요.** 다음 순서로 한 자리씩 정리합니다.

1. Bob이 [Grouper 변경표][desk]에서 번호를 비우고 **조회**합니다. **한도 초과 대상자**의 로그인 ID와 좌석, 월 예산을 인사 기록과 대조합니다. 명단에서 직원이 누락됐거나 동기화 장애가 생겼다면 반납을 멈추고 명단부터 복구합니다.
2. 첫 번째 직원의 행에서 `R-`로 시작하는 **개별 반납 코드**를 복사합니다. **초과 반납 1건 확정 · figma**를 고르고 코드를 입력해 실행합니다. **실행 즉시 한 건이 반영**됩니다. 변경표에는 첫 번째 직원만 나옵니다. 승인자가 누구인지, 처리 상태가 **반영 확인**인지 살펴봅니다.
3. 다시 번호를 비워 조회합니다. 여전히 한도를 넘으면 다음 직원 한 명의 내역을 대조합니다. 한도 안에 들어오면 개별 코드는 사라지고 기존 코드도 쓸 수 없습니다. 이 예에서 남은 한 자리는 아래의 **마지막 좌석** 절차를 따릅니다.

사내 월 예산에도 같은 절차를 씁니다. **월 예산 원장 읽기 전용**이 표시되면 [쓰기 설정](#예약-작업과-쓰기-전환)을 먼저 확인하세요. 반납 코드는 해당 서비스의 현재 원장 행에만 유효합니다. 새로 가입했거나 좌석이 바뀌면 다시 조회하세요. 이 작업은 원장만 정리하므로 [서비스 계정과 그룹 회수](scim.md#휴직과-퇴사-처리-확인)도 확인합니다.

### 두 명에서 한 명으로, 한 명에서 0명으로

앞서 [Figma 두 자리를 배정](#figma-두-자리를-한-번에-배정하기)하고 [김민지의 좌석을 View로 변경](#좌석-변경과-팀-참여-구분하기)한 상태에서 시작합니다.

1. 이하나가 Full 좌석 반납을 신청하고 신서연이 승인합니다. 이어서 김민지도 View 좌석 반납을 신청합니다. 원장에 두 사람의 좌석이 남아 있어 한 번에 한 자리만 회수할 수 있습니다. 이미 이하나의 반납을 승인했으므로 김민지의 신청에서는 **승인** 버튼이 비활성화됩니다.
2. Bob이 **좌석 배정**에서 이하나의 반납을 먼저 확정합니다. 신서연이 [승인함][approvals]을 새로 고쳐 김민지 건을 승인합니다.
3. Bob은 마지막 좌석이 김민지(`minji.kim`)의 View · 월 $0인지 대조합니다. **마지막 좌석 반납 후 Figma를 사용하는 직원이 없음을 확인했습니다**를 선택하고 **배정 내역 검토 → 1건 배정 확정**까지 10분 안에 마칩니다. 두 직원의 **내 신청**에 **반납 완료**가 표시되는지 확인합니다.

**신서연의 승인함**에 다음 안내가 보이면 김민지의 신청을 반려할 필요가 없습니다. 이하나의 반납은 이미 승인됐으므로 Bob이 처리할 때까지 기다립니다.

<img src="images/figma-return-order.png" width="840" alt="앞서 승인한 반납을 먼저 반영하라는 안내와 함께 김민지의 반납 승인 버튼이 잠긴 화면">

**Bob의 좌석 배정** 화면입니다. 마지막 한 자리는 월 예산 변동이 0달러여도 확인이 필요합니다.

<img src="images/figma-last.png" width="840" alt="김민지의 View 좌석을 반납하면 Figma 사용자가 아무도 남지 않음을 확인하고 배정 내역 검토로 넘어가는 화면">

**배정 내역 검토**를 누르면 Backstage가 검토 시점의 원장 기록에 맞는 반납 코드를 자동으로 보냅니다. 같은 직원에게 같은 등급과 금액으로 다시 배정해도 반납 코드는 바뀝니다. 확인 표시가 사라지거나 검토가 중단되면 화면을 새로 고친 뒤 마지막 사용자를 다시 대조하고 확인란을 선택하세요. 검토를 마친 뒤라도 반영 직전에 원본이 바뀌면 변경표에서 해당 행의 처리를 보류합니다.

**사내 예산도 서비스별로 마지막 한 명을 확인합니다.** 예를 들어 ChatGPT 예산에 아직 반영하지 않은 반납 건이 있으면 관리자가 쓰기를 켠 상태에서 `OTHER_JOB_membershipBudgetFull`을 먼저 실행합니다. 마지막 한 명의 반납을 승인한 뒤 다음 순서로 처리합니다.

1. Bob이 [변경표][desk]에서 **변경표 번호 또는 반납 확인 코드** 칸을 비우고 **조회**합니다.
2. ChatGPT Enterprise의 마지막 사용자, 좌석과 월 한도를 대조하고 같은 줄에 표시된 **반납 확인 코드**를 복사합니다.
3. **마지막 예산 해제 확인 · chatgpt**를 선택해 복사한 코드를 입력하고 실행합니다. 확인이 끝나면 관리자가 10분 안에 예산 동기화를 실행합니다.

**그룹에 구성원이 없고 원장에 관리 대상 좌석이 한 자리만 남았을 때** 마지막 반납을 확인할 수 있습니다. 반납 확인 코드는 마지막 남은 좌석에만 유효합니다. 마지막 사용자가 바뀌거나 같은 직원에게 같은 좌석과 예산을 다시 배정하면 코드가 달라집니다. 코드가 거절되면 다시 조회해 대상과 금액부터 확인하세요. 반영에 실패해 원본 행이 그대로 남아 있다면 유효 시간 안에 재시도할 수 있습니다.

한 서비스에서 마지막 반납을 확인하지 않으면 공통 작업이 실패로 표시될 수 있습니다. 이때도 다른 서비스의 예산은 이미 반영됐을 수 있습니다. 변경표를 서비스별로 조회해 수집 시각과 처리 상태를 확인합니다.

## Grouper에서 변경표 조회와 재시도

운영자는 [서비스 라이선스 변경표][desk]에서 먼저 **조회**를 누릅니다. Backstage와 [Grouper의 관리 화면](../grouper/mounts/scripts/forms/licenseDesk.gsh)이 같은 변경표를 쓰기 때문입니다. **새 표를 만들면 같은 서비스의 이전 표가 즉시 만료**됩니다. 예약 작업이 새 표를 발행해도 마찬가지입니다.

| 작업 | 변경표 번호 또는 반납 확인 코드 | 확인할 결과 |
| --- | --- | --- |
| 조회 | 비우거나 특정 번호 | 서비스별 최신 표 또는 지정한 표를 엽니다. 비우면 한도 초과 대상자와 마지막 반납 대기도 표시합니다. |
| 초과 반납 1건 확정 · figma | 한도 초과 대상자의 개별 반납 코드 | [해당 직원 한 명](#여러-명이-동시에-퇴사했을-때)의 좌석만 회수하고 결과를 검증한 뒤 새 변경표를 남깁니다. |
| Figma 변경표 생성 | 비움 | 멤버십과 원장을 다시 읽고 새 번호를 발급합니다. |
| 승인 | Figma 변경표 번호 | 변경 전후 값, 회수 건수, 수집·만료 시각과 SHA-256을 대조합니다. 해당 변경표에 승인자와 승인 시각을 기록합니다. |
| 반영 및 재시도 | 승인한 Figma 변경표 번호 | 대기·실패한 행만 처리하고 원장을 다시 읽습니다. |
| Figma 마지막 좌석 반납 확인 | 조회한 Figma 사용자의 반납 확인 코드 | 10분 안에 Figma 변경표 생성, 승인, 반영을 마칩니다. |
| 마지막 예산 해제 확인 · chatgpt | 조회한 ChatGPT 사용자의 반납 확인 코드 | 원장 쓰기를 켠 상태에서 10분 안에 예산 동기화를 실행합니다. |

변경표는 수집 후 **최대 12시간** 유효합니다. Backstage의 **배정 확정**은 Figma 변경표의 승인과 반영을 함께 처리합니다. Figma 배정 결과가 불분명하면 새 표를 만들기 전에 **기존 번호로 조회**합니다.

- 김민지가 `VERIFIED`, 이하나가 `FAILED`라면 이하나의 행에서 오류 코드부터 확인합니다. 원인을 해결한 뒤 같은 번호로 **반영 및 재시도**를 실행하면 김민지의 좌석은 건너뜁니다.
- 작업이 취소되거나 연결이 끊겼다면 승인이나 반영 결과가 저장되지 않았을 수 있습니다. 변경표의 만료 시각과 승인 시각을 확인합니다. 표가 유효하면 대기 중이거나 실패한 행을 찾습니다. 해당 행이 남아 있으면 미승인 표는 **승인**부터, 이미 승인한 표는 **반영 및 재시도**부터 진행합니다.

### 변경표 읽는 법

| 작업 | 원장에 있는 값 | Grouper에서 승인한 값 |
| --- | --- | --- |
| 추가 `ADD` | 없음 | Dev · $15 |
| 변경 `UPDATE` | Dev · $15 | View · $0 |
| 회수 `REMOVE` | Full · $25 | 탈퇴 |
| 확인 필요 `REVIEW` | Dev · $15 | Full · 월 한도 누락 |
| 확인 필요 `REVIEW` | 외부에서 관리하는 Full · $25 | 미가입 |

처리 직전에 멤버십 ID, 등급·금액과 원장 버전을 다시 대조합니다. 원장의 값이 승인한 값과 이미 일치하면 다시 쓰지 않습니다. 값을 변경했다면 원장을 다시 읽어 처리 결과를 판정합니다.

| 처리 상태 | 담당자가 할 일 |
| --- | --- |
| `PENDING` 반영 대기 | Figma는 승인 여부를, 공통 예산 작업은 읽기 전용 설정을 확인합니다. |
| `REVIEW` 자동 처리 보류 | 누락·중복 속성, 허용 등급, 금액과 관리 주체를 확인합니다. 원본을 바로잡고 새로 비교합니다. |
| `STALE` 원본 변경 | 검토 중 멤버십이나 원장이 달라졌습니다. 현재 명단을 기준으로 새 표를 검토합니다. |
| `FAILED` 실패 | 해당 행의 변경만 취소됩니다. 오류 코드를 확인합니다. Figma는 변경표가 유효한 동안 같은 번호로 재시도하고 사내 예산은 전체 동기화를 다시 실행합니다. |
| `VERIFIED` 반영 확인 | 원장에 기록된 값이 변경표의 값과 일치합니다. 같은 변경표로 재시도하면 이 행은 건너뜁니다. |
| `EXPIRED` 또는 만료 시각 경과 | 최신 표를 확인하고 필요한 변경을 다시 검토합니다. |

잘못된 배정을 발견하면 추가 반영을 멈추고 기존 변경표의 변경 전 값과 현재 명단을 비교합니다. 좌석 변경이나 반납을 신청해 올바른 값을 승인받습니다. 그런 다음 새 표에 복구할 행만 남았는지 확인합니다. 실제 서비스에서 긴급 회수가 필요하면 서비스 관리자가 즉시 권한을 회수합니다. 다음 동기화 때 권한이 다시 부여되지 않도록 원본도 수정합니다.

## 서비스별 좌석 처리 방식

[권한 원장](../portal/config/permissions.yaml)의 `AccessPolicy.spec.seats.fulfillment`에서 승인된 좌석의 반영 방식을 정합니다. [Grouper 초기 설정](../grouper/mounts/scripts/seed.gsh) 단계에서 이 값을 포털 카탈로그의 `product.fulfillment`로 게시합니다.

| 처리 방식 | 승인 후 달라지는 내용 | 운영자가 확인할 곳 |
| --- | --- | --- |
| `groupBudget` | `app:<서비스 ID>:users`의 가입·탈퇴를 해당 서비스의 SCIM 디렉터리에 반영합니다. 좌석 등급과 월 예산은 [공통 예산 작업](grouper-configuration.md#공통-예산-작업)이 사내 원장과 비교합니다. | [디렉터리 그룹](scim.md)에서 접근 권한을, [변경표][desk]에서 월 예산을 확인합니다. |
| `manual` | Figma 전용입니다. 담당자가 [좌석 배정][assignments]에서 확정하면 로컬 원장에 기록합니다. | 좌석 등급과 금액을 대조합니다. 팀 가입은 해당 팀의 SCIM 그룹에서 확인합니다. |

ChatGPT Enterprise의 기본 정책은 `Enterprise` 등급만 허용합니다. 새 `groupBudget` 서비스에는 [좌석 옵션](../portal/config/crds/accesspolicies.yaml)을 한 개 이상 지정합니다.

- `spec.seats.options[].code`는 멤버십에 저장할 좌석 코드입니다. 영문자로 시작하고 영문자와 숫자만 써서 32자까지 지정할 수 있습니다. `Return`과 `REVIEW`는 대소문자에 관계없이 예약어입니다.
- `label`과 `description`에는 직원이 등급을 고를 때 참고할 이름과 설명을 적습니다. `budget`에는 신청서에 미리 채울 금액을 달러 단위의 정수로 적습니다. 기본 예산을 바꿔도 이미 승인한 월 예산은 유지됩니다.

[매출 예측 도구 추가 실습](scim.md#새-서비스-추가하기)의 `test-forecast`는 여러 등급을 제공하는 `groupBudget` 서비스입니다. **실적 보기**(`View`)에서 **매출 예측**(`Planner2`)으로 등급 변경을 신청한 뒤 Maya Patel이 승인하면 월 예산도 바뀝니다. 등급별 기본값을 썼다면 월 5달러에서 35달러로 늘어납니다. 두 등급의 사용자 모두 `app:test-forecast:users`에 속합니다. 등급과 예산은 멤버십 속성에서 확인하세요. **실적 내보내기**는 이하나가 따로 승인합니다. 실적 내보내기 권한만 반납하면 좌석과 월 예산은 유지됩니다.

정책을 적용한 뒤 아래 명령으로 게시된 처리 방식과 등급을 확인합니다. 기본 구성에서는 `chatgpt`가 `groupBudget`, `figma`가 `manual`입니다. 실습 서비스를 추가했다면 `test-forecast`에 `groupBudget`이 두 줄 표시됩니다.

```sh
./poc exec toolbox poc-runtime psql -d grouper \
  -c "SET ROLE svc_grouper" \
  -c "SELECT service, group_name, fulfillment, jsonb_object_keys(seats) AS code
      FROM ext.portal_seat_products ORDER BY service, code"
```

### 사용 중인 좌석 코드를 바꿀 때

1. 새 코드를 기존 코드와 함께 게시합니다. 해당 좌석의 변경·반납 신청이 남아 있는데 기존 코드를 먼저 지우면 [정책 적용](grouper-configuration.md#기존-서비스의-정책을-바꾸기-전)이 중단됩니다.
2. 미결 신청은 담당자가 승인·반려하거나 신청자가 취소합니다. 기존 좌석을 사용 중인 직원은 새 등급으로 변경하거나 반납합니다. 원장에 이전 등급이 남아 있다면 [예산 작업](#예약-작업과-쓰기-전환)까지 마칩니다.
3. 아래 두 쿼리의 결과가 모두 `0`이면 이전 코드를 뺀 정책을 다시 적용합니다. 매출 예측 도구의 `Planner2`를 교체하는 예입니다.

```sh
./poc exec toolbox poc-runtime psql -d grouper \
  -c "SET ROLE svc_grouper" \
  -c "SELECT count(*) AS pending FROM ext.portal_seat_requests
      WHERE service = 'test-forecast' AND state = 'pending' AND 'Planner2' IN (seat, previous->>'seat')" \
  -c "SELECT count(*) AS remaining FROM license.comparison
      WHERE target_id = 'test-forecast' AND 'Planner2' IN (old_seat, new_seat)"
```

## 멤버십과 원장 대조하기

[ChatGPT][chatgpt] 또는 [Figma][figma] 그룹에서 **Members**를 엽니다. 그룹에 직접 가입한 직원을 찾습니다. 직원 이름이 있는 행에서 **Actions → Attribute assignments**를 열어 두 속성을 확인합니다.

- `app:license:seatType`에는 정책에서 허용한 좌석 코드를 저장합니다. 기본 정책에서 허용하는 코드는 ChatGPT의 `Enterprise`와 Figma의 `View`, `Collab`, `Dev`, `Full`입니다.
- `app:license:monthlyLimitCents`는 0~2,147,483,647의 정수입니다. 포털에서 `15.50`달러를 입력하면 `1550`센트로 저장합니다. `0`은 예산 0을 뜻합니다.

[저장 검사](../grouper/image/src/java/io/syscall/identity/grouper/LicenseValues.java)는 AD 사용자가 좌석 정책이 등록된 그룹에 직접 가입했을 때만 두 속성의 저장을 허용합니다. Figma에서 View로 바꿀 때는 한도를 먼저 0으로 설정합니다. 유료 좌석으로 바꿀 때는 등급부터 변경합니다. 포털도 이 순서로 처리합니다. View의 0달러 제한은 Figma에만 적용합니다.

**운영자가 직접 편집하면 포털 결재를 건너뜁니다.** 특히 ChatGPT는 월 예산을 입력하기 전에도 그룹 가입이 ChatGPT Enterprise 디렉터리에 전달될 수 있습니다. 좌석이 잘못된 경우 그룹 가입과 원장을 모두 확인하세요.

### 신청과 원장 기록 추적하기

**승인됐는데 좌석이 보이지 않으면** 신청 번호와 변경표 번호를 구분해 확인합니다. 신청을 승인하면 Grouper 멤버십이 바뀝니다. 예산과 좌석 원장은 변경표를 반영할 때 멤버십에 맞춰 바뀝니다.

1. [신청 처리 스크립트](../grouper/mounts/scripts/portal-licenses.gsh)는 `ext.portal_seat_choices`에서 신청 가능한 좌석과 예산 범위를 조회합니다. Grouper에 마지막으로 게시한 서비스와 좌석 목록(`ext.portal_seat_products`)을 기준으로 삼습니다. 승인할 때는 `ext.portal_pending_seat_checks`에서 신청 당시와 현재의 멤버십 값이 일치하는지, 반납 한도에 걸리지 않는지 다시 확인합니다.
2. 승인 조건을 충족하면 스크립트는 `ext`의 결정 기록과 `grouper`의 멤버십 변경을 한 트랜잭션에 저장합니다. 이후 [Knative에서 이벤트를 받은 중계기](backstage-configuration.md#저장-위치와-반영-시점)가 [Backstage 알림](workflows.md#알림)을 보낸 뒤 `relay.portal_notification_receipts`에 발송 내역을 기록합니다.
3. [SeatLedger](../grouper/image/src/java/io/syscall/identity/grouper/SeatLedger.java)는 [원장 전용 계정](grouper-configuration.md#원장-연결과-쓰기-권한) `svc_license`로 별도 JDBC 트랜잭션을 엽니다. 반영할 때 직원마다 저장점(savepoint)을 둡니다. 한 행에서 SQL 오류가 나면 그 행만 되돌리고 오류 코드(SQLSTATE)를 기록합니다. 쿼리 자체가 취소되면 전체 트랜잭션을 되돌립니다.

| `grouper` 데이터베이스 | 확인할 내용 |
| --- | --- |
| [`ext.portal_seat_requests`](../grouper/mounts/postgres/seat-requests.sql) | 신청·반려 사유, 신청 당시의 멤버십과 값, 처리자·시각 |
| [`license.comparison`](../grouper/mounts/postgres/licenses.sql) | 유효한 직접 멤버십에 기록된 좌석(`desired_seats`)과 원장에 기록된 좌석(`observed_seats`)의 차이. 기존 행은 `managed=true`일 때만 수정·회수합니다. |
| `license.change_plan`과 `license.change_plan_item` | 변경표 번호, 수집·만료 시각, 해시와 승인자, 수집 당시의 멤버십과 원장 사본. 변경이 없는 행도 포함합니다. 개별 반납(`recovery=true`)은 확인한 한 행만 담습니다. |
| `license.worklist` | 차이가 있는 행의 작업, 상태, 시도 횟수, 확인 시각과 오류. 미처리 내용이 같으면 다음 표에서도 티켓 번호를 유지합니다. |

`license.target`에는 처음 등록한 그룹의 UUID를 고정해 둡니다. 그룹을 삭제한 뒤 같은 이름으로 다시 만들거나 그룹이 중첩되면 변경표 발행을 중단합니다. 명단 누락을 일괄 탈퇴로 처리하지 않도록 기존 그룹과 원본을 복원하고 다시 비교합니다.

DB 관리자가 결과를 CSV로 확인할 때는 아래 `1`을 실제 변경표 번호로 바꿉니다. CSV에는 사용자 ID와 예산이 들어 있으므로 운영 담당자에게만 공유하세요.

```sh
./poc exec toolbox poc-runtime psql -d grouper -c \
  "COPY (SELECT * FROM license.worklist WHERE plan_id = 1 ORDER BY subject_id) TO STDOUT WITH CSV HEADER"
```

### AD 식별자 확인

[김민지의 Grouper 상세 화면][minji]에서 **AD SID**, **AD Object GUID**, **AD Consistency GUID**를 확인합니다. Backstage에서 담당자는 [김민지의 프로필](https://backstage.poc.localhost:8443/catalog/default/user/minji.kim)을 엽니다. 김민지 본인은 [개인 설정 → 일반 → 내 프로필](https://backstage.poc.localhost:8443/settings)을 엽니다. 두 화면 모두 **AD 계정 식별자**를 펼치면 같은 값을 복사할 수 있습니다. [각 식별자의 용도](ad-identity.md)를 참고하세요.

변경표에서 직원을 식별하는 `subject_id`는 **Consistency GUID**(`mS-DS-ConsistencyGuid`)입니다. 변경표에는 Grouper가 마지막으로 확인한 로그인 이름이 표시될 수 있습니다. 이름이 바뀌었거나 여러 직원이 같은 이름을 쓴다면 반납을 확정하기 전에 변경표의 `subject_id`를 직원의 Consistency GUID와 대조하세요.

AD에서 SID와 Object GUID를 확인하려면 아래 명령을 씁니다. Consistency GUID는 [웹 서비스](#web-services)로 조회할 수 있습니다.

```sh
./poc exec ad samba-tool user show minji.kim --attributes=objectSid,objectGUID
```

### Web Services

[브라우저 준비](testing.md#브라우저)를 마치고 `node test/ad-profile-ws.ts`를 실행하면 테스트가 직접 로그인합니다. Grouper WS에서 동료의 AD 식별자와 서비스 계정을 대조한 뒤 포털 응답에 본인의 계정이 포함되는지 확인합니다.

평소에는 위 자동 검사를 사용하세요. [허용한 호출자](../grouper/mounts/connections/grouper.properties)는 `backstage`입니다. [Backstage 백엔드](../backstage/image/src/plugins/grouper-backend/src/index.ts)를 통해 본인의 토큰을 이미 교환한 경우에만 아래 예시를 사용하세요. `world`에서 교환한 토큰의 대상은 `grouper`, 필요한 범위는 `grouper-ws`입니다. [WS 클라이언트](../scripts/license_ws.py)는 내부 네트워크의 Toolbox에서 `GROUPER_WS_TOKEN` 환경변수를 읽습니다. 토큰 값을 명령행이나 문서에 남기지 마세요.

```sh
./poc exec -e GROUPER_WS_TOKEN toolbox /poc/.venv/bin/python - sid minji.kim < scripts/license_ws.py
./poc exec -e GROUPER_WS_TOKEN toolbox /poc/.venv/bin/python - guid minji.kim < scripts/license_ws.py
./poc exec -e GROUPER_WS_TOKEN toolbox /poc/.venv/bin/python - consistency-guid minji.kim < scripts/license_ws.py
unset GROUPER_WS_TOKEN
```

아래 명령은 **별도 실습 환경**에서 Figma Dev 좌석과 월 예산 15달러를 직접 지정합니다. 멤버십 편집 권한이 있는 운영자가 본인의 토큰을 설정한 뒤 실행합니다.

```sh
./poc exec -e GROUPER_WS_TOKEN toolbox /poc/.venv/bin/python - \
  set figma minji.kim Dev 1500 < scripts/license_ws.py
unset GROUPER_WS_TOKEN
```

`set` 뒤의 인수는 **서비스 ID, AD 로그인 ID, 좌석 코드, 월 예산(센트)** 순서입니다. [WS 클라이언트](../scripts/license_ws.py)는 Toolbox에서 Grouper에 게시한 `permissions.json`을 읽고 해당 서비스의 그룹과 좌석 코드를 확인합니다. 새 서비스를 추가해도 스크립트는 그대로 씁니다. 예를 들어 [매출 예측 도구](scim.md#새-서비스-추가하기)를 등록한 뒤 위 명령의 인수를 `set test-forecast minji.kim Planner2 3500`으로 바꾸면 월 35달러를 지정합니다.

클라이언트는 `GetSubjects`에 로그인 이름을 `subjectIdentifier`로 전달합니다. 응답의 `id`가 Consistency GUID와 일치하는지 확인합니다. 일치하면 응답의 ID를 `subjectId`로 지정해 `AddMember`와 `GetMemberships`를 호출합니다. 직접 멤버십을 찾으면 `imm_mem` 속성 두 개를 `AssignAttributesBatch`의 `READ_WRITE_NEW` 트랜잭션에서 교체하고 다시 읽습니다.

그룹 가입은 별도 요청으로 처리하므로 속성 저장에 실패해도 가입 상태가 유지될 수 있습니다. 저장에 실패하면 그룹과 `REVIEW` 행을 확인합니다. 저장에 성공하면 Figma에서는 담당자가 배정을 확정합니다. 예산형 서비스에서는 그룹 가입과 월 예산을 각각 확인합니다.

## 브라우저 검사와 재실행

[검사 환경](testing.md#브라우저)을 준비한 뒤 김민지와 이하나에게 배정된 Figma 좌석이나 대기 중인 신청이 없는지 확인합니다. 검사는 빈 원장에서 실행하세요. [포털 검사](../test/portal-seats.ts)는 승인, 반려, 취소, 일괄 배정과 마지막 반납까지 실제로 처리합니다.

```sh
node test/portal-seats.ts minji.kim figma
```

마지막 인수로 `chatgpt`, `figma`, `figma-groups`, `aws`, `all` 또는 추가한 서비스 ID를 지정합니다. `figma`는 좌석, `figma-groups`는 팀 권한을 검사합니다. `test-forecast`는 두 등급과 내보내기 권한을 함께 검사합니다. `--fresh`를 지정하면 검사를 시작할 때 서비스 디렉터리에 신청자의 계정이 없는지도 확인합니다. 권한을 모두 반납해도 계정은 남아 있으므로 다시 검사할 때는 이 옵션을 생략합니다.

검사가 중단되면 실행 번호와 [내 신청][mine]의 사유를 대조해 **이번 실행에서 만든 건만** 정리하세요.

1. 대기 중인 좌석 신청은 직원이 취소합니다. 좌석 신청이 이미 승인됐다면 직원은 배정 전에도 반납을 신청할 수 있습니다. 반납은 한 명씩 승인합니다. Figma 원장에 좌석이 남아 있으면 Bob이 반납을 확정합니다.
2. 대기 중인 AWS·Figma 팀 신청은 권한별 승인자가 반려합니다. 이미 권한을 받았다면 신청자는 이번 검사에서 신청한 그룹의 권한만 반납합니다.
3. **신청 가능**으로 돌아온 뒤 중단된 서비스만 다시 검사합니다. 신청 이력은 남습니다.

## 실서비스 연결 전 확인할 사항

서비스별로 계약한 플랜에서 [SCIM으로 관리할 수 있는 범위](scim.md#실제-서비스로-전환할-때)를 먼저 확인합니다. ChatGPT Enterprise에서는 그룹에 가입하면 워크스페이스에 어떤 좌석이 배정되는지 살펴봅니다. Figma에서는 팀 가입과 별도로 좌석을 배정·회수하고 결과를 다시 조회할 수 있는지 확인합니다.

`groupBudget`은 기본 설정에서 월 예산과 로컬 원장을 대조합니다. [쓰기를 켰을 때](#예약-작업과-쓰기-전환)만 승인 금액을 기록합니다. 실제 지출을 제한하려면 공급자의 API가 직원별 한도 설정과 결과 조회를 지원하는지 확인합니다. 한도가 적용되는 비용 항목과 기간도 살펴봅니다. 서비스가 이 기능을 지원하지 않으면 청구 내역과 사내 예산을 별도로 대조합니다. 포털의 **사용 중** 표시는 예산 한도 적용을 보장하지 않습니다.

### AWS 개발과 운영 권한 따로 관리하기

AWS의 개발 환경 관리·운영 환경 조회·비용 분석은 각각 승인자가 다릅니다. [권한별 승인과 반납](workflows.md#aws-개발운영비용-권한-나누기)에서 승인과 반납이 각 그룹에 어떻게 반영되는지 확인하세요. 실제 IAM Identity Center에서는 각 그룹을 대상 계정과 권한 세트에 연결합니다. 운영 환경 조회 권한만 승인받은 직원이 설정을 변경할 수 없는지 확인합니다.

[tools]: https://backstage.poc.localhost:8443/grouper
[mine]: https://backstage.poc.localhost:8443/my-requests
[approvals]: https://backstage.poc.localhost:8443/approvals
[assignments]: https://backstage.poc.localhost:8443/seat-assignments
[minji]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Subject.viewSubject&sourceId=ad&subjectIdentifier=minji.kim
[chatgpt]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Group.viewGroup&groupName=app%3Achatgpt%3Ausers
[figma]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Group.viewGroup&groupName=app%3Afigma%3Ausers
[jobs]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Admin.daemonJobs
[desk]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.indexGshSimplifiedUi?operation=UiV2Template.newTemplateSimplifiedUi&templateType=licenseDesk
