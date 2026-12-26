# IT 스타트업 인프라 스타터킷

신입 직원은 입사 첫날부터 Slack을 씁니다. 디자인을 구현할 때는 Figma Dev 좌석을 신청하고 장애를 조사할 때는 AWS 운영 환경을 조회할 권한만 받습니다.

로컬에서 **Backstage**를 열고 직원과 승인자 역할을 번갈아 맡아 보세요. 권한을 신청하고 승인한 뒤 앱이 열리는지, 반납하면 다시 접근이 차단되는지 확인하는 실습입니다.

**Samba AD, Keycloak, Grouper 7, Backstage, Envoy Gateway**는 직접 실행합니다. 외부 서비스는 로컬 SCIM 서버와 PostgreSQL 원장으로 재현하므로 기본 설정에서는 실제 SaaS 계정이나 청구액이 바뀌지 않습니다.

[설치와 로그인](docs/setup.md) · [화면으로 따라 하기](docs/walkthrough.md) · [직원 포털 사용법](docs/portal.md) · [권한과 승인자 관리](docs/workflows.md) · [자동 테스트](docs/testing.md)

<img src="docs/images/employee-portal.png" width="1420" alt="김민지의 업무 도구 화면. 서비스별 좌석과 권한, 자동 등록된 Slack 계정, 사내 앱 신청을 한곳에서 확인할 수 있습니다.">

## 경영 지표 열람을 신청하고 승인해 보세요

[신청자와 승인자의 화면을 나란히 보기](docs/walkthrough.md#경영-지표-열람)

Mac이나 Linux PC에 [kind](https://kind.sigs.k8s.io/), Docker 또는 Podman, Git, Python 3.11 이상을 준비하세요. [설치 조건](docs/setup.md#첫-실행)을 확인한 뒤 저장소 루트에서 아래 명령을 실행합니다.

**실습 포트를 외부에 공개하지 마세요.** 누구나 데모 계정을 선택해 승인자로 로그인할 수 있습니다. Alice와 Bob은 Headlamp에서 모든 네임스페이스의 Pod 로그까지 읽을 수 있습니다.

이전 버전의 실습 볼륨은 호환되지 않습니다. 기존 데이터를 보관하려면 이전 환경을 중지한 뒤 새 디렉터리에서 시작하세요.

```sh
./start.sh backstage
```

처음 실행하면 이 디렉터리 전용 kind 클러스터를 만들고 GitHub Actions에서 빌드한 [이미지](k8s/images.lock.json)를 내려받습니다. Apple Silicon Mac에서는 ARM64 이미지를 자동으로 선택합니다.

마지막 줄이 `Ready:`로 시작하고 `(backstage)`로 끝나면 포털이 준비된 것입니다. 신청자와 승인자가 로그인 세션을 공유하지 않도록 브라우저 프로필 두 개를 준비하세요. 각 프로필에 [실습용 CA를 등록](docs/setup.md#로컬-계정과-tls)한 뒤 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 열고 **데모 계정으로 로그인**을 선택하세요.

1. **Alice · 신청자**가 **경영 지표 열람 → 신청**을 누릅니다. “월요일 회의에서 지난달 매출과 제품 이용률을 공유합니다.”라고 적고 보냅니다.
2. **Bob · 승인자**가 다른 프로필의 [승인함](https://backstage.poc.localhost:8443/approvals)에서 신청자와 사유를 확인한 뒤 **승인 → 승인하기**를 누릅니다.
3. Alice가 [내 신청](https://backstage.poc.localhost:8443/my-requests)에서 **사용 중**을 확인하고 [보고서 앱](https://reporting.poc.localhost:8443/)을 엽니다. 화면에 `alice`와 `reporting`이 보이면 성공입니다.
4. Alice가 업무 도구에서 **반납 → 권한 반납**을 선택합니다. 반납 처리가 끝나면 보고서 앱에서 로그아웃한 뒤 다시 접속해 접근이 거부되는지 확인하세요.

실습이 끝나면 `./stop.sh`로 kind 노드를 중지하세요. 같은 디렉터리에서 `./start.sh backstage`를 다시 실행하면 기존 계정과 신청 이력을 그대로 쓸 수 있습니다. **클러스터를 삭제하면 이 데이터도 사라집니다.** 다음에 시작할 때는 [실습에 필요한 서비스 묶음](docs/setup.md#서비스-묶음)을 고를 수 있습니다.

## 어떤 동작을 확인할 수 있나요?

| 해볼 일 | 확인할 결과 |
| --- | --- |
| [입사와 부서 이동](docs/scim.md#slack-직원-프로필-자동-동기화) | 입사하면 직원의 Slack 계정이 자동으로 생성됩니다. 이름이나 부서가 바뀌면 같은 사용자 ID로 프로필을 갱신합니다. |
| [동료의 소속과 계정 찾기](docs/portal.md#동료의-소속과-계정-찾기) | 서비스 목록에서 동료의 소속을 확인하고 AD 식별자와 서비스별 사용자 ID를 복사합니다. 내 업무 권한은 개인 설정에서 확인합니다. |
| [고객 인터뷰 요약](docs/licenses.md#chatgpt-enterprise-접근과-월-예산-확인하기) | ChatGPT Enterprise 그룹 가입과 사내 월 예산을 따로 확인합니다. |
| [Figma 좌석 일괄 배정](docs/licenses.md#figma-두-자리를-한-번에-배정하기) | 김민지의 Dev 좌석과 이하나의 Full 좌석을 한 번에 배정합니다. 제품 디자인·브랜드 디자인 팀 참여는 별도로 신청합니다. |
| [AWS 업무 권한](docs/workflows.md#aws-개발운영비용-권한-나누기) | 개발 환경 관리·운영 환경 조회·비용 분석은 각각 담당자가 다릅니다. 마지막 권한을 반납한 뒤 재신청해도 사용자 ID가 유지됩니다. |
| [사내 앱 로그인](docs/oidc.md) | VPN, Reporting, DataResearch에서 승인 전후로 로그인 결과가 어떻게 달라지는지 확인합니다. 각 앱에는 로그인한 사용자와 클라이언트 ID, 로그아웃 버튼이 표시됩니다. |

## 개별 실습

- [Vaultwarden](vaultwarden/README.md)에서 테스트 계정으로 금고를 만든 뒤 재시작해도 데이터가 남아 있는지 확인할 수 있습니다.
- [OpenBao](vault/README.md)에서는 Keycloak으로 로그인해 역할에 따라 접근할 수 있는 경로를 확인합니다.
- [RabbitMQ](rabbitmq/README.md)에서는 관리 화면에서 큐 상태를 확인하고 일반 직원과 관리자의 권한을 비교합니다.
- [Grouper 이벤트 실습](knative/README.md)에서는 앱 그룹에 가입하거나 탈퇴했을 때 이벤트가 RabbitMQ를 거쳐 Knative 서비스에 도착하는지 확인할 수 있습니다.

## 운영자가 바꿀 곳

[시스템 목록](portal/config/components.yaml)에 앱의 이름·설명·검색어를, [권한 원장](portal/config/permissions.yaml)에 신청 자격·승인자·좌석을 적습니다. 실습 환경을 시작할 때 클러스터에서 두 리소스를 검증한 뒤 Grouper에 반영합니다. 사용자가 로그인하면 포털이 Grouper에서 그 직원의 권한과 신청 상태를 읽습니다.

| 목적 | 안내 |
| --- | --- |
| 배포 파일과 설정 변경 | [Kubernetes 매니페스트와 Helm values](k8s/README.md) · [설정 반영 방법](docs/setup.md#설정을-바꾼-뒤-반영하기) |
| 전체 설계와 선택 근거 | [아키텍처 결정 기록 11편](docs/adr/README.md) |
| 직원과 조직 관리 | [도메인 설계](docs/domain.md) · [서비스 계정 권한 위임](docs/ad-delegation.md) · [PC 가입과 복구](docs/domain-join.md) |
| 계정 식별자와 이름 변경 | [AD 사용자와 그룹의 Consistency GUID](docs/ad-identity.md) · [SID·GUID와 외부 계정 조회](docs/grouper.md) · [Keycloak의 로그인 식별자](keycloak/immutable-id.md) |
| 신청과 배정 운영 | [신청 절차와 승인자](docs/workflows.md) · [변경표와 재시도](docs/licenses.md) · [SCIM 동기화](docs/scim.md) |
| 로그인과 포털 설정 | [Keycloak 클라이언트](keycloak/README.md) · [Grouper 설정](docs/grouper-configuration.md) · [Backstage 플러그인](docs/backstage-configuration.md) |
| 이미지와 코드 관리 | [로컬 Git과 Flux](flux/README.md) · [Backstage 빌드](backstage/README.md) · [Grouper Java 확장](grouper/README.md) · [기동 오류 해결](docs/setup.md#시작-로그로-원인-찾기) |
| 서비스 연결과 운영 | [게이트웨이](docs/gateway.md) · [요청 한도와 과부하](docs/load-shedding.md) · [클러스터와 관측 도구](docs/poc-infra.md) |
