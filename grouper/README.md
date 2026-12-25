# Grouper 7.10.1 이미지와 Java 확장

[직원 프로필과 웹 서비스](../docs/grouper.md) · [설정과 플러그인](../docs/grouper-configuration.md) · [접속 설정](../docs/setup.md#grouper-접속-설정) · [통합 테스트](../docs/testing.md)

[한 이미지](image/Dockerfile)로 웹과 워커를 실행합니다. `grouper-web`은 [Grouper 화면](https://grouper.poc.localhost:8443/)과 Backstage가 호출하는 Web Services를 제공합니다. `grouper-worker`는 AD 식별자를 초기화하고 조직도를 가져옵니다. 승인된 권한도 워커가 반영합니다. [Deployment 설정](../k8s/README.md)에서 두 서비스에 같은 스크립트를 연결합니다. 워커에 마운트하는 로더 설정 파일은 시작 단계에 따라 달라집니다.

## 변경할 파일 찾기

| 변경하려는 내용 | 위치 | 반영 방법 |
| --- | --- | --- |
| LDAP 연결·그룹 OU·식별자 작업 | [ad.properties](mounts/connections/ad.properties) | 워커는 디렉터리 초기화와 이후 전체 작업에서 이 파일을 읽습니다. 사용자 OU는 [subject.properties](mounts/connections/subject.properties)에 설정합니다. 두 OU를 바꿀 때는 [AD 식별자 적용 범위](../docs/ad-identity.md)도 확인하세요. |
| 환경별 SMTP·OIDC·원장 작업 주기 | [mounts/connections](mounts/connections/) | [설정 우선순위](../docs/grouper-configuration.md#설정이-적용되는-순서)를 확인한 뒤 [배포 설정 반영 절차](../docs/setup.md#설정을-바꾼-뒤-반영하기)를 따릅니다. |
| 앱 소개, 기존 권한과 승인자 | [components.yaml](../portal/config/components.yaml), [permissions.yaml](../portal/config/permissions.yaml) | [미결 신청과 사용 중인 권한](../docs/grouper-configuration.md#기존-서비스의-정책을-바꾸기-전)을 점검하고 `./start.sh backstage`로 적용합니다. |
| 신청서 등록, 승인 처리, AD 반영 로직 | [mounts/scripts](mounts/scripts/) | 웹과 워커에 마운트한 GSH 스크립트를 사용합니다. 초기 그룹이나 신청서 등록 방식을 바꾸면 `./start.sh grouper`를 다시 실행합니다. |
| 새 서비스의 SCIM 연결과 신청 정책 | [ScimConnection](../portal/config/scim-connections.yaml), [좌석과 권한](../portal/config/permissions.yaml) | [매출 예측 도구 추가 실습](../docs/scim.md#새-서비스-추가하기)에 따라 서비스와 연결, 정책을 등록하고 토큰을 준비합니다. |
| SCIM 공통 매핑과 공급자별 예외 | [templates](templates/) | [설정 생성기](../bootstrap/sync_access.py)가 공통 설정에 AWS·Slack 예외와 앱별 수집 항목을 적용합니다. [설정과 저장 위치](../docs/scim.md#설정과-저장-위치)에서 생성 결과를 확인합니다. |
| 사용자 검색·포털 작업·OIDC 공통값·화면 문구 | [WEB-INF/classes](image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/) | 이 디렉터리의 파일은 이미지에 포함됩니다. 이미지를 다시 빌드하고 새 이미지로 웹과 워커를 시작합니다. |
| 프로젝트 Java 코드, 배포본 수정 | [src/java](image/src/java/io/syscall/identity/grouper/), [src/patches](image/src/patches/) | 아래 절차에 따라 이미지를 빌드하고 클래스 출처를 검사합니다. |

**서비스 계정을 프로필에 추가할 때**는 `ScimConnection.spec.attributes`에 서비스가 반환하는 필드를 적으세요. [프로필 조회](../docs/grouper-configuration.md#서비스-계정-조회)에서는 서비스별 계정 정보를 같은 `serviceAccounts` 항목에 담으므로 서비스를 추가할 때마다 Java 클래스나 UI 속성을 늘릴 필요가 없습니다.

런타임에 마운트할 파일은 [Kustomize의 `configMapGenerator`](kustomization.yaml)에 등록합니다. 하위 디렉터리가 필요하면 Pod의 `items[].path`도 지정합니다.

## 빌드하고 확인하기

저장소 루트에서 아래 명령을 실행하면 기본으로 배포하는 이미지의 클래스를 검사합니다. 로컬에서 수정한 코드까지 빌드하려면 첫 명령을 `POC_IMAGES=local ./start.sh grouper`로 바꾸세요. [Dockerfile](image/Dockerfile)의 빌드 단계에 JDK가 포함돼 있어 호스트에 따로 설치할 필요가 없습니다.

```sh
./start.sh grouper
./poc exec grouper-web tee /tmp/grouper-java.gsh <test/grouper-java.gsh >/dev/null
./poc exec grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/grouper-java.gsh
```

[출처 검사](../test/grouper-java.gsh)는 실행 중인 컨테이너에서 Grouper Shell(GSH)을 열어 각 클래스를 어느 JAR이나 디렉터리에서 불러왔는지 확인합니다. 검사에 성공하면 `Verified Grouper extension JAR and class overrides`가 출력됩니다. 이미지만 빌드하려면 `./poc build grouper-worker`를 실행합니다.

**Grouper 웹이 포함된 묶음**(`./start.sh scim`, `./start.sh backstage` 등)은 워커가 없고 게시를 기다리는 정책 변경이나 비활성 직원도 없을 때 초기화 Job을 사용합니다. Flux가 `grouper` 네임스페이스에 `init-grouper-…` Job을 만듭니다. [초기화 스크립트](mounts/scripts/initialize.gsh)는 한 번의 GSH 실행으로 스키마를 만들고 [AD 식별자 작업](../docs/ad-identity.md)을 호출한 뒤 [조직과 관리자 그룹](mounts/scripts/bootstrap.gsh), [권한과 신청서](mounts/scripts/seed.gsh)를 준비합니다. [좌석 원장](mounts/postgres/licenses.sql)과 승인용 뷰까지 설치하면 [전체 작업](mounts/connections/grouper-loader.properties)을 맡는 워커를 한 번만 시작합니다. 웹은 워커가 준비된 뒤에 배포합니다.

기존 워커가 있거나 정책 변경, 휴직·퇴사 처리가 남아 있으면 [시작 스크립트](../start.sh)가 AD를 갱신한 뒤 시작된 예약 작업의 성공을 확인합니다. 그런 다음 웹 Pod에서 GSH를 실행해 정책을 검증합니다.

**`./start.sh sso`로 처음 시작하면** [디렉터리 전용 워커](mounts/connections/directory-loader.properties)가 AD 식별자를 관리합니다. 이때는 Grouper 웹을 배포하지 않습니다.

### 변경한 기능 검증하기

| 변경 범위 | 확인할 내용 |
| --- | --- |
| AD 검색·표시 | [프로필 검사](../docs/grouper.md#기본-명단으로-대조하기)에서 사내 아이디와 Consistency GUID로 같은 사람을 찾는지, 세 식별자가 AD 원본과 일치하는지 대조합니다. |
| AD 동기화 | [식별자 초기화](../test/ad-consistency-guid.groovy)와 [조직·앱 그룹](../test/organization.groovy) 모의 검사로 GUID 중복, 조회 결과 누락, 직원 일부의 그룹 탈퇴를 각각 확인합니다. |
| SCIM·원장 | [SCIM 요청](../test/scim-protocol.gsh)과 [좌석 변경 검사](../docs/testing.md#좌석-동기화와-승인)를 선택해 가입, 반납과 재시도를 확인합니다. |
| DB 연결 | [연결 풀 검사](../docs/setup.md#postgresql과-연결-풀)로 같은 JVM 안에서 기본 풀을 공유하는지, 원장 계정을 따로 쓰는지 확인합니다. |

## Java 코드가 들어가는 위치

BuildKit은 공식 배포 이미지의 `WEB-INF/lib`를 읽기 전용으로 마운트합니다. [빌드 스크립트](image/src/build-java.sh)는 추가한 라이브러리가 배포본 라이브러리보다 먼저 오도록 클래스 경로를 지정합니다. 네트워크를 끈 빌드 단계에서 `javac --release 21 -encoding UTF-8 -proc:none -implicit:none`을 두 번 실행합니다.

**첫 번째 컴파일에서는 프로젝트 확장을 만듭니다.** `io.syscall.identity.grouper` 패키지 아래의 코드를 컴파일한 뒤 항목 순서와 시각을 고정해 `WEB-INF/lib/syscall-grouper-extensions.jar` 하나로 묶습니다.

| 클래스 | 역할 |
| --- | --- |
| [AdIdentifiers](image/src/java/io/syscall/identity/grouper/AdIdentifiers.java) | 사용자·그룹의 SID와 GUID를 해석합니다. 입력값만으로 처리하므로 디렉터리나 DB에 연결하지 않고도 검증할 수 있습니다. |
| [AdSubjectSource](image/src/java/io/syscall/identity/grouper/AdSubjectSource.java) | `mS-DS-ConsistencyGuid`를 Grouper의 `subjectId`로 변환하고 UUID로 AD를 일괄 조회합니다. 사내 아이디·메일·DN 검색 결과도 같은 키로 검증합니다. |
| [ScimAttributes](image/src/java/io/syscall/identity/grouper/ScimAttributes.java) | AD 사용자 한 명당 `GcDbAccess`로 `grouper_prov_user_attr_v`를 한 번 조회합니다. [Grouper 상세 화면과 웹 서비스, Backstage](../docs/grouper-configuration.md#서비스-계정-조회)가 이 결과를 사용합니다. |
| [LicenseValues](image/src/java/io/syscall/identity/grouper/LicenseValues.java) | 직접 가입한 그룹의 멤버십에 저장할 좌석 등급과 월 예산의 조합을 검사합니다. |
| [MembershipBudgetProvisioner](image/src/java/io/syscall/identity/grouper/MembershipBudgetProvisioner.java) | [`groupBudget` 서비스](../docs/licenses.md#서비스별-좌석-처리-방식)의 멤버십과 사내 원장을 비교합니다. 같은 직원도 그룹마다 좌석과 월 예산을 따로 관리합니다. |
| [SeatLedger](image/src/java/io/syscall/identity/grouper/SeatLedger.java) | 서비스별로 변경표를 만들고 검증합니다. 예산을 반영할 때는 `applyBudget`에 서비스 ID, 변경표 번호와 직원별 변경 항목을 전달합니다. Figma는 운영자가 배정을 확정합니다. |
| [ScimDirectory](image/src/java/io/syscall/identity/grouper/ScimDirectory.java) | Grouper에 등록한 SCIM 연결로 계정과 실제 소속 그룹을 확인합니다. [API 요청](../docs/scim.md#연결과-조회)에 실패하면 반납이나 복직이 끝났다고 표시하지 않습니다. |
| [GrouperDataSource](image/src/java/io/syscall/identity/grouper/GrouperDataSource.java) | 같은 JVM의 Hibernate와 기본 DB 로더가 HikariCP 연결 풀을 공유합니다. 원장 쓰기에는 [전용 연결](../docs/grouper-configuration.md#원장-연결과-쓰기-권한)을 씁니다. |
| [NotificationPublisher](image/src/java/io/syscall/identity/grouper/NotificationPublisher.java) | [알림을 켠 앱](mounts/connections/slack-loader.properties)의 가입·탈퇴 이벤트를 RabbitMQ로 보냅니다. 브로커가 발행을 확인해도 메시지를 받을 큐가 없으면 작업을 실패로 기록합니다. |

**두 번째 컴파일에서는 원본 수정이 필요한 클래스만 교체합니다.** BuildKit이 Maven Central에서 [Grouper 7.10.1 소스 JAR](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper/7.10.1/grouper-7.10.1-sources.jar)을 내려받고 `ADD --checksum`으로 SHA-256을 검증합니다. 빌드 스크립트는 지정한 파일만 꺼내 줄바꿈을 LF로 통일한 뒤 `patch --batch --forward --fuzz=0`으로 패치를 적용합니다. 컴파일할 때는 첫 단계에서 만든 확장 JAR도 클래스 경로에 넣습니다.

- [GrouperLoaderDb 패치](image/src/patches/loader-datasource.patch)는 기본 DB 로더가 Hibernate와 같은 풀을 쓰도록 `DatabaseConfigType.grouper` 연결만 HikariCP로 보냅니다.
- [GrouperScim2ApiCommands 패치](image/src/patches/scim-provider-compatibility.patch)는 IAM Identity Center에서 커서로 다음 페이지를 조회하고 AWS가 지원하는 형식으로 그룹 구성원을 제거합니다. 한글 이름을 보낼 때는 SCIM 요청 본문을 UTF-8로 인코딩합니다. 멤버십은 [공통 설정](templates/scim-provisioner.properties)의 `replaceMemberships = false`로 변경분만 전송하고 [AWS 설정](templates/scim-targets.properties)의 `scimMembershipBatchSize = 100`으로 나눠 보냅니다. [프로토콜 테스트](../test/scim-protocol.gsh)는 101명분의 변경이 100건과 1건으로 나뉘는지 확인합니다.
- [PrivilegeHelper 패치](image/src/patches/wheel-cache.patch)는 관리자 권한 캐시를 처음 등록할 때 여러 요청이 동시에 캐시를 만들지 않도록 합니다. Grouper 재시작 직후 포털이 신청 내역과 좌석을 동시에 읽을 때 한쪽 요청이 `Cache name already in use` 오류로 실패하던 문제를 막습니다.

클래스를 로드할 때는 배포본 JAR보다 `WEB-INF/classes`를 먼저 확인합니다. 빌드할 때 이 경로에 위 세 클래스와 그 내부 클래스만 생성됐는지 검사합니다. 수정하지 않은 `Group` 클래스는 계속 배포본 JAR에서 읽어야 합니다.

[기본 기능과 확장 코드 대조표](../docs/integrations.md#grouper-7101에서-직접-구현한-범위)에서 기본 기능만으로 처리하기 어려운 경우와 해당 코드를 확인할 수 있습니다.

### Java 파일을 추가할 때

먼저 [등록 가능한 확장 지점](../docs/grouper-configuration.md#플러그인과-설정-스키마-검토)을 확인합니다. 사용자 소스나 값 검증 훅이라면 `src/java/io/syscall/identity/grouper/`에 클래스를 추가하고 해당 설정에서 클래스 이름을 등록하세요. [빌드 스크립트](image/src/build-java.sh)가 하위 디렉터리의 Java 파일도 함께 컴파일하므로 [출처 검사](../test/grouper-java.gsh)에 새 클래스를 추가하면 됩니다.

배포본을 직접 수정해야 한다면 [src/patches](image/src/patches/)에 패치 파일을 보관하고 [빌드 스크립트](image/src/build-java.sh)의 `patches`에 클래스 경로와 패치 파일 이름을 한 쌍으로 추가합니다. 빌드 스크립트는 이 목록에 따라 패치를 적용하고 허용한 클래스만 교체했는지 검사합니다. [출처 검사](../test/grouper-java.gsh)와 변경한 동작을 확인하는 회귀 검사도 갱신하세요.

## 이미지 레이어와 버전 변경

[Dockerfile](image/Dockerfile)은 원본 배포본에 HikariCP 7.1.0을 추가하고 Java 21 클래스 파일을 읽을 수 있도록 Byte Buddy 1.12.18을 1.18.17로 교체합니다. Tomcat 설정까지 끝낸 `/opt`를 최종 이미지에 먼저 복사합니다. 이어서 Java 빌드 결과, 기본 설정, [실행 스크립트](image/src/rootfs/usr/local/bin/start-tomcat)를 각각 추가합니다. 설정만 수정하면 `/opt` 복사 단계와 Java 컴파일 단계의 캐시를 재사용할 수 있습니다.

1. 버전을 올릴 때는 이미지 다이제스트와 소스 JAR의 버전 및 SHA-256을 함께 갱신합니다. 새 배포본에서 같은 문제가 해결됐다면 해당 패치와 허용 목록, 출처 검사를 함께 정리합니다.
2. [클래스 출처](../test/grouper-java.gsh), [연결 풀 공유](../docs/setup.md#postgresql과-연결-풀), [SCIM 요청 형식](../test/scim-protocol.gsh)을 확인합니다. 패치가 적용됐어도 상위 버전의 메서드나 동작은 달라질 수 있습니다.
3. [설정 재검토](../docs/grouper-configuration.md#버전을-바꿀-때) 후 별도 실습 환경에서 신청과 회수를 확인합니다.

### Maven으로 관리하려면

여러 프로젝트가 확장 코드를 공유하게 되면 확장 JAR부터 독립 Maven 모듈로 분리할 수 있습니다. 배포본에 포함된 라이브러리는 `provided` 범위로 선언하고 Java 21 및 Grouper 버전을 이미지와 맞춥니다. 모듈을 분리한 뒤에도 패치한 세 클래스가 배포본 JAR의 원본보다 먼저 로드되는지 검증합니다.

JSP나 `web.xml`까지 한 웹 애플리케이션으로 배포해야 한다면 [Maven WAR Plugin의 overlay](https://maven.apache.org/plugins/maven-war-plugin/overlays.html)를 검토합니다. 이때 기준으로 쓸 웹 앱 묶음이 필요합니다. 웹 앱 버전은 배포본에 맞추고 파일이 중복될 때의 적용 순서도 정합니다.

Maven Central에서 7.10.1의 [API](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper/7.10.1/), [UI](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper-ui/7.10.1/), [WS](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper-ws/7.10.1/)는 JAR로 배포됩니다. [grouper-ui-webapp 버전 목록](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper-ui-webapp/maven-metadata.xml)은 5.7.1까지입니다. 7.10.1을 유지하면서 WAR overlay를 쓰려면 같은 버전의 기준 WAR를 별도로 확보하거나 빌드해야 합니다. 현재 구성은 공식 이미지에 준비된 웹 앱을 재사용합니다.
