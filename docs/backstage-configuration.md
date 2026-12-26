# Backstage 설정과 플러그인 운영

[직원 포털 사용법](portal.md) · [설치와 이미지 빌드](../backstage/README.md) · [설정 검사](#변경-후-다시-확인하기)

| 바꾸려는 내용이나 증상 | 먼저 볼 곳 |
| --- | --- |
| 도구 이름·검색어·승인자·좌석을 바꾸고 싶습니다. | [권한 원장과 카탈로그](#권한-원장과-카탈로그) |
| 새 메뉴를 추가하거나 버튼을 바꾸고 싶습니다. | [화면 구성과 BlueprintJS](#화면과-메뉴를-바꾸려면) |
| 동료의 프로필이 열리지 않거나 표시 항목을 바꾸고 싶습니다. | [본인과 동료의 프로필 조회](#본인과-동료의-프로필-조회) |
| 승인은 끝났지만 계속 반영 중입니다. | [화면 상태를 결정하는 값](#신청과-승인은-어디에서-처리하나요) |
| 로그인이나 권한 신청이 실패합니다. | [계정과 연결 설정](#로그인이나-신청이-안-될-때) |
| 승인 알림이나 카탈로그 반영이 늦습니다. | [저장 위치와 반영 시점](#저장-위치와-반영-시점) |

## 어디를 바꾸면 되나요?

Backstage는 [실행 명령](../backstage/image/Dockerfile)에 지정된 순서대로 아래 세 파일을 읽습니다. 여러 파일에 같은 키가 있으면 [나중에 읽은 값이 우선합니다](https://github.com/backstage/backstage/blob/v1.58.0/packages/config/src/reader.ts#L113-L130). 객체는 병합하고 배열은 통째로 교체합니다.

| 순서와 원본 | 설정하는 내용 | 반영 방법 |
| --- | --- | --- |
| 1. [공통 설정](../backstage/image/src/app-config.yaml) | 포털·회사 이름, 메뉴와 탭, 바로가기, 인증 환경, 프런트엔드 플러그인 자동 등록 | 프런트엔드 빌드에도 사용하므로 이미지를 다시 만듭니다. |
| 2. [백엔드 설정](../backstage/mounts/app-config.backend.yaml) | 80번 포트, CORS, PostgreSQL 연결과 스키마, 로그인 세션, 이벤트 전달, 권한 검사 | 실행 시 `/run/configmaps/backstage/app-config.backend.yaml`을 읽습니다. |
| 3. [외부 연동 설정](../backstage/mounts/app-config.integrations.yaml) | Keycloak OIDC 공급자, Grouper 토큰 교환·웹 서비스 주소, 카탈로그 위치와 허용 유형 | 실행 시 `/run/configmaps/backstage/app-config.integrations.yaml`을 읽습니다. |

[Backstage Deployment](../backstage/config/deployment.yaml)는 [설정 디렉터리](../backstage/mounts/)에서 백엔드 설정, 외부 연동 설정과 API 목록을 골라 `/run/configmaps/backstage`에 읽기 전용으로 마운트합니다. Backstage는 마운트한 디렉터리에서 `examples/catalog.yaml`을 읽고 이미지의 `/app/examples/api/`에서 API 명세 파일을 읽습니다.

`BACKSTAGE_BASE_URL`을 바꾸면 CORS와 [Keycloak 로그인 콜백](../keycloak/mounts/realms/world/clients/backstage.yaml), [Gateway 호스트](../gateway/config/routes/grouper.yml)도 확인합니다.
DB 암호와 세션 키는 Backstage를 시작할 때 환경 변수로 전달합니다. OIDC 클라이언트 비밀값은 백엔드가 `/run/secrets/backstage-oidc`에서 읽습니다.
마운트한 파일을 변경했다면 [변경 후 반영 절차](setup.md#설정을-바꾼-뒤-반영하기)에 따라 Backstage가 파일을 다시 읽도록 합니다. 파일을 추가하거나 옮길 때는 [ConfigMap 파일 목록](../backstage/kustomization.yaml)과 [Deployment의 `items`](../backstage/config/deployment.yaml)를 함께 수정합니다.

## 권한 원장과 카탈로그

예를 들어 Figma의 설명은 [서비스 정의](../portal/config/components.yaml)에서 바꿉니다. Dev 좌석의 월 예산과 제품 디자인 팀의 승인자는 [권한 원장](../portal/config/permissions.yaml)에서 변경합니다.
[AccessPolicy 스키마](../portal/config/crds/accesspolicies.yaml)의 `spec.targetRef.name`에는 같은 네임스페이스에 있는 [Component](../portal/config/crds/components.yaml)의 `metadata.name`을 적습니다.
`PORTAL_CATALOG_SOURCE=file`이 기본값입니다. 서비스 정의와 권한 원장, [SCIM 연결](../portal/config/scim-connections.yaml)을 클러스터에 적용한 뒤 [동기화 작업](../bootstrap/sync_access.py)이 세 파일에 선언한 항목을 다시 읽습니다. `cluster`로 바꾸면 파일 적용을 건너뛰고 `portal`에 등록된 모든 `Component`, `AccessPolicy`, `ScimConnection`을 읽습니다. 전환하기 전에 [클러스터와 파일의 목록](poc-infra.md#리소스-변경)을 대조하세요.

| 사용할 곳 | 생성 과정과 경로 |
| --- | --- |
| [서비스 목록](https://backstage.poc.localhost:8443/catalog) | [변환 함수](../bootstrap/permissions.py)가 공개할 서비스 정보만 `/run/configmaps/catalog/components.yaml`에 씁니다. 신청 정책이 있으면 **업무 도구에서 보기**를 눌렀을 때 해당 도구가 열립니다. 승인자 명단과 내부 그룹 이름은 공개 항목에 넣지 않습니다. |
| 직원 카탈로그 | [직원 명단 변환](../bootstrap/roster.py)과 [초기화 작업](../bootstrap/bin/poc-init)을 거쳐 `/run/configmaps/catalog/people.yaml`에 재직 중인 직원의 `User`와 `employees` 그룹을 만듭니다. 이 파일에서만 `User`와 `Group` 등록을 허용합니다. |
| 업무 도구와 승인함 | [Grouper 초기화](../grouper/mounts/scripts/seed.gsh)가 `/run/configmaps/catalog/permissions.json`으로 그룹과 신청서를 준비합니다. 담당자 그룹의 구성원을 조회해 현재 승인자를 확인합니다. |
| 직원 프로필 | [Grouper 조직 동기화](../grouper/mounts/scripts/organization.gsh)가 AD 그룹과 구성원을 읽습니다. [프로필 카드](../backstage/image/src/plugins/grouper/src/profile.jsx)는 AD 인사 정보와 소속 본부·부서·팀, 최근 동기화한 서비스 계정을 함께 표시합니다. |
| [API 문서](https://backstage.poc.localhost:8443/api-docs) | [API 목록](../backstage/mounts/examples/catalog.yaml)과 이미지에 담긴 명세를 [서버 시작 전](../backstage/image/src/plugins/api-test-backend/api-catalog.mjs)에 합쳐 `/tmp/apis.yaml`을 만듭니다. |

서비스 정의나 권한 원장을 바꾼 뒤에는 [설정 적용 절차](setup.md#설정을-바꾼-뒤-반영하기)를 따르세요. 승인자가 바뀌면 [미결 신청 인계](workflows.md#승인자-인계하기)도 확인합니다. 카탈로그에 도구가 보여도 직원마다 신청할 수 있는 항목은 다릅니다.

## 화면과 메뉴를 바꾸려면

[앱 등록 코드](../backstage/image/src/packages/app/src/App.tsx)는 포털에 처음 접속한 사용자를 `/grouper`로 리디렉션합니다. 메뉴, 번역, 공통 화면과 테마도 이 코드에서 등록합니다.
현재 화면은 BlueprintJS 6.25.1과 Backstage의 기본 플러그인을 함께 사용합니다.

| 범위 | 적용한 방식 |
| --- | --- |
| 직접 만든 화면 | [회사 로그인](../backstage/image/src/plugins/app-module-keycloak/src/index.tsx), [계정 메뉴](../backstage/image/src/packages/app/src/AccountMenu.tsx), [업무 도구·내 신청·승인함·좌석 배정](../backstage/image/src/plugins/grouper/src/index.tsx)은 BlueprintJS 버튼, 카드, 대화 상자 등을 사용합니다. |
| 기존 화면에 추가한 프로필 | [앱 확장](../backstage/image/src/packages/app/src/modules/profiles.tsx)에서 개인 설정의 **일반** 탭과 카탈로그의 `User` 상세 화면에 [공통 프로필 카드](../backstage/image/src/plugins/grouper/src/profile.jsx)를 등록합니다. |
| 기본 화면에 공통 적용 | [교체 가능한 네 컴포넌트](../backstage/image/src/packages/app/src/theme/blueprintComponents.tsx)는 `SwappableComponentBlueprint`로 등록합니다. 하나는 페이지 머리글과 탭을 그립니다. 나머지 세 개는 로딩 화면, 404 화면, 오류 표시를 각각 담당합니다. 이 컴포넌트를 호출하는 페이지에만 변경이 적용됩니다. [밝은 테마와 어두운 테마](../backstage/image/src/packages/app/src/theme/blueprintTheme.tsx)는 `ThemeBlueprint`로 등록합니다. |
| 기본 기능 | [사이드바](../backstage/image/src/packages/app/src/modules/nav/Sidebar.tsx)는 읽지 않은 알림 수를 표시합니다. 메뉴·탭 제목은 `app.extensions`에서 바꾸고 알림·개인 설정 문구는 [한국어 번역 모듈](../backstage/image/src/packages/app/src/modules/portalMessages.ts)에서 바꿉니다. |
| 페이지별 교체가 필요한 부분 | 카탈로그 표와 필터, 알림 목록, 설정 양식은 각 플러그인이 렌더링합니다. API 문서의 OpenAPI 본문은 [Scalar 모듈](../backstage/image/src/plugins/api-docs-module-scalar/src/index.tsx)이 표시합니다. |

공통 색상과 글꼴은 [테마 스타일](../backstage/image/src/packages/app/src/theme/blueprintTheme.css)에서 조정합니다. 기본 플러그인의 본문까지 BlueprintJS로 옮기려면 페이지나 위젯을 하나씩 교체하면서 기존 기능을 직접 유지해야 합니다. 여기에는 페이지 필터, 경로와 탭 이동, 권한, 읽음 상태, 키보드 조작과 모바일 동작이 포함됩니다. 현재는 자주 쓰는 신청·결재 화면과 여러 페이지의 공통 구성 요소에 주로 BlueprintJS를 적용했습니다.

**Grouper 메뉴 네 개**의 경로는 [플러그인 등록](../backstage/image/src/plugins/grouper/src/index.tsx)에서 지정합니다. [페이지 구성](../backstage/image/src/plugins/grouper/src/groups.jsx)에서는 화면 제목과 안내 문구를 정하고 데이터를 언제 다시 조회할지 설정합니다. 메뉴 순서와 표시 조건은 [사이드바](../backstage/image/src/packages/app/src/modules/nav/Sidebar.tsx)에서 관리합니다.

**업무 도구**의 검색은 이 화면에 불러온 도구 목록을 필터링합니다. 전역 검색 플러그인을 설치하거나 검색 색인을 생성할 필요가 없습니다.

| 메뉴와 경로 | 주로 수정하는 파일 |
| --- | --- |
| 업무 도구 `/grouper` | [검색과 도구 카드](../backstage/image/src/plugins/grouper/src/catalog.jsx) · [신청·반납 양식](../backstage/image/src/plugins/grouper/src/requests.jsx) |
| 내 신청 `/my-requests` | [검토 중·처리 내역](../backstage/image/src/plugins/grouper/src/activity.jsx) · [이력 정렬과 표시 상태](../backstage/image/src/plugins/grouper/src/services.mjs) |
| 승인함 `/approvals` | [결재 목록](../backstage/image/src/plugins/grouper/src/activity.jsx) · [승인·반려 확인 창](../backstage/image/src/plugins/grouper/src/requests.jsx) |
| 좌석 배정 `/seat-assignments` | [승인된 변경 내역과 배정 전 최종 확인](../backstage/image/src/plugins/grouper/src/activity.jsx) |

## 본인과 동료의 프로필 조회

내 프로필과 동료의 프로필에서 모두 이름, 사내 아이디, 이메일, 본부·부서·소속 팀, 직무와 직책을 확인합니다. AD의 SID, Object GUID, Consistency GUID와 서비스별 사용자 ID를 복사할 수 있습니다.

| 화면 | 요청과 표시 범위 |
| --- | --- |
| [개인 설정 → 일반 → 내 프로필](https://backstage.poc.localhost:8443/settings) | `GET /api/groups`로 로그인한 직원의 정보를 읽습니다. **내 서비스 계정**에는 로그인 이름, 활성 상태와 추가 SCIM 속성까지 표시합니다. **내 업무 권한**에서 권한별 반영 상태를 확인합니다. [Slack 카드](../backstage/image/src/plugins/grouper/src/catalog.jsx)의 **내 프로필** 링크도 `/settings`를 엽니다. |
| [서비스 목록 → User → Bob](https://backstage.poc.localhost:8443/catalog/default/user/bob) | 카탈로그의 `metadata.name`을 사내 아이디로 사용해 `GET /api/groups/profile?login=bob`을 호출합니다. 서비스 계정에는 서비스 이름과 사용자 ID만 표시합니다. 개인별 신청·승인 내역, 업무 권한, 좌석과 예산은 응답에 포함하지 않습니다. |

동료 프로필을 조회할 때는 [Grouper의 `portalWorkflow`](../grouper/mounts/scripts/portal-workflow.gsh)만 호출해 요청자와 조회 대상이 모두 `access:org:Employee`에 속하는지 확인합니다. [Backstage 백엔드](../backstage/image/src/plugins/grouper-backend/src/profile.ts)는 허용한 필드만 골라 `login`, `employee`, `profile`, `directory`, `accounts`로 반환합니다. 카탈로그에서 자기 이름을 눌러도 동료 프로필과 같은 항목만 표시됩니다.

**동료 프로필을 불러오지 못하면** 카탈로그에 등록된 이메일과 그룹이 표시됩니다. 새로 고침 후에도 인사 정보와 서비스 계정이 보이지 않으면 [API 문서에서 요청을 시험](#api-문서와-요청-시험)하고 응답 코드를 확인하세요.

| 응답 | 확인할 내용 |
| --- | --- |
| 400 | `login`에는 사내 아이디 하나만 입력합니다. 이메일이나 GUID는 사용할 수 없습니다. |
| 401 | [로그인과 토큰 교환](#로그인이나-신청이-안-될-때)이 모두 성공했는지 확인합니다. |
| 403 | 요청자의 Backstage 계정을 확인하고 요청자가 직원 그룹에 가입했는지 살펴봅니다. |
| 404 | 조회 대상의 사내 아이디와 재직 상태를 확인합니다. 휴직·퇴사자와 외주 인력은 직원 카탈로그에서 제외됩니다. |

프로필은 열리는데 서비스 계정이 보이지 않으면 `accounts`를 확인하세요. 빈 배열이면 [마지막 동기화](grouper-configuration.md#서비스-계정-조회)에서 확인한 계정이 없습니다. `null`이면 계정 조회에 실패했습니다.

## 신청과 승인은 어디에서 처리하나요?

1. [회사 로그인](../backstage/image/src/plugins/app-module-keycloak/src/index.tsx)은 Keycloak `world` 영역의 `backstage` 클라이언트를 사용합니다. 인증 코드 흐름에는 S256 PKCE를 적용합니다. [OIDC 어댑터](../backstage/image/src/packages/backend/src/oidc.ts)는 이메일로 카탈로그 사용자를 찾습니다. 계정 메뉴에는 UserInfo의 `name`이 나타납니다. [Keycloak 이름 매퍼](../keycloak/image/oidc/DirectoryFullNameMapper.java)는 직원의 AD `displayName`을 우선합니다.
2. [사이드바, 업무 화면과 내 프로필](../backstage/image/src/plugins/grouper/src/client.ts)은 같은 로그인 세션에서 `GET /api/groups` 응답을 공유합니다. `canReview`가 참이면 승인함을, `licenses.operator`가 참이면 좌석 배정을 표시합니다.
3. [신청 백엔드](../backstage/image/src/plugins/grouper-backend/src/index.ts)는 직원의 Keycloak 액세스 토큰을 Grouper용 토큰으로 교환합니다. 교환 요청에는 `audience=grouper`를 지정합니다. 원래 토큰이 Backstage에 발급됐는지(`azp`), 이메일이 검증됐는지(`email_verified`)도 확인합니다. [Grouper 웹 서비스](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-oidc.properties)는 교환한 토큰을 검증한 뒤 `sub`로 AD 사용자를 찾습니다.
4. `GET /api/groups`를 처리할 때는 `portalWorkflow`와 `portalLicenses`를 병렬로 실행합니다. 변경을 요청하면 해당 템플릿이 현재 신청 자격과 결재 권한을 다시 확인합니다.

**로그아웃**하면 Backstage가 세션을 종료합니다. 포털은 다른 탭에도 로그아웃을 알리고 포털 호스트에만 유효한 세션 쿠키 `__Host-portal.signedOut=1`을 남깁니다. 브라우저의 `localStorage`가 가득 차도 이 쿠키를 쓸 수 있습니다. 쿠키에는 사용자 정보나 토큰이 없습니다.

다른 업무 도구가 Keycloak 세션을 유지하더라도 이 쿠키가 있으면 포털은 자동 로그인을 시작하지 않습니다. **다시 로그인**을 누르면 쿠키를 지우고 인증을 시작합니다. 다시 로그인하지 않으면 브라우저 세션이 끝날 때 쿠키가 만료됩니다.

**각 서비스에서 같은 직원으로 인식하는지 확인하려면** [내 프로필](https://backstage.poc.localhost:8443/settings)에서 **Consistency GUID**를 복사하세요. 토큰의 `sub`, `GET /api/groups` 응답의 `subjectId`, `profile["mS-DS-ConsistencyGuid"]`는 모두 복사한 GUID와 같습니다. `login`은 현재 사내 아이디입니다. 카탈로그에서는 사내 아이디를 `user:default/minji.kim`처럼 사용합니다. [AD와 Keycloak의 식별자](ad-identity.md#각-시스템이-기억하는-값)를 참고하세요.

**조직과 권한을 대조할 때**는 `directory.division`, `directory.department`, `directory.team`의 표시 이름과 `memberships`의 정책용 그룹 경로를 구분하세요. 팀 이름이 바뀌어도 같은 AD 그룹이라면 표시 이름만 바뀌고 기존 Grouper 경로는 유지됩니다. 부서별 신청 자격은 [소속 그룹](workflows.md#어디를-바꿀까)으로 판정합니다.

| 확인할 내용 | 판정에 쓰는 값 |
| --- | --- |
| [권한 신청과 승인](../grouper/mounts/scripts/portal-workflow.gsh) | 지금 신청할 수 있는 그룹은 `available`에, 현재 소속과 권한은 `memberships`에 나옵니다. 권한이 실제로 반영됐는지는 `memberships`와 각 서비스의 값을 대조해 확인합니다. 사내 앱은 AD에서 읽은 `appAccess`, AWS·Figma 팀 권한은 실습용 SCIM에서 읽은 `provisioned`를 봅니다. |
| [좌석과 예산](../grouper/mounts/scripts/portal-licenses.gsh) | [신청 이력](../grouper/mounts/postgres/seat-requests.sql)과 승인한 멤버십을 관리합니다. [처리 방식](licenses.md#서비스별-좌석-처리-방식)은 카탈로그의 `product.fulfillment`로 구분합니다. `groupBudget`이면 `provisioned`에서 SCIM 그룹 가입 여부를 확인합니다. `manual`이면 Figma 담당자가 확정한 배정 내역과 대조합니다. |
| [내 서비스 계정](../grouper/image/src/java/io/syscall/identity/grouper/ScimAttributes.java) | `portalWorkflow`는 Grouper의 최근 동기화 결과에서 로그인한 직원의 서비스별 사용자 ID와 [설정에 지정한 추가 속성](scim.md#어떤-프로필을-주고받나요)을 읽어 본인의 `accounts`로 반환합니다. 권한을 모두 반납한 뒤에도 계정은 남을 수 있습니다. |

**AWS 권한이나 Figma 팀 권한을 반납했는데 계정이 남아 있다면** `retainedGroups`를 확인하세요. `provisioned`에는 활성 계정이 속한 그룹만 표시됩니다. `retainedGroups`에는 비활성 계정이 여전히 속한 그룹도 표시됩니다. Grouper와 SCIM 양쪽에서 해당 그룹을 탈퇴했다면 서비스 계정이 남아 있어도 반납은 끝났습니다. `accounts`, `appAccess`, `provisioned`, `retainedGroups`에서 빈 배열은 조회된 항목이 없다는 뜻이고 `null`은 조회 실패입니다.

**처리 내역을 더 보려면** [내 신청](https://backstage.poc.localhost:8443/my-requests)에서 **더 보기**를 누릅니다. 처음에는 `historyLimit=20`으로 조회하고 버튼을 누를 때마다 조회 한도를 20건씩 늘립니다. [이력 병합](../backstage/image/src/plugins/grouper-backend/src/history.ts) 단계에서 권한 신청과 좌석 신청 중 처리가 완료된 건을 합칩니다. 최신순으로 정렬한 뒤 조회 한도를 적용합니다. 검토가 필요하거나 가입 처리가 아직 끝나지 않은 신청은 한도에서 제외합니다. 다른 메뉴의 조회 범위는 20건으로 유지합니다.

## 포털 구성도에서 인증 API 확인하기

[포털 구성도](https://backstage.poc.localhost:8443/visualizer/tree)의 **트리**에서 `api:app/sso-auth`와 `api:app/oauth-request`를 확인하세요. [Keycloak 로그인 모듈](../backstage/image/src/plugins/app-module-keycloak/src/index.tsx)은 `sso-auth`를 등록하고 Backstage의 `oauth-request`를 사용합니다. `world`는 Keycloak의 realm 이름입니다.

[공통 설정](../backstage/image/src/app-config.yaml)의 `app.extensions`에서 외부 인증 API 11개와 `api:app/scm-auth`를 껐습니다. 꺼 둔 항목은 **트리**에서 사라지지만 **Copy as JSON**으로 내보낸 구성도에는 `disabled: true`로 남습니다.

카탈로그는 저장소 링크를 표시할 때 `api:app/scm-integrations`를 쓰므로 이 설정은 그대로 둡니다. 나중에 [기본 scm-auth](https://github.com/backstage/backstage/blob/v1.58.0/packages/integration-react/src/api/ScmAuth.ts#L93-L108)를 다시 사용하려면 GitHub, GitLab, Microsoft, Bitbucket 인증 API 네 개도 함께 켜야 합니다.

## 로그인이나 신청이 안 될 때

1. `auth.environment` 값과 `auth.providers.oidc` 아래의 환경 이름이 일치하는지 확인합니다.
   로그인 모듈과 신청 백엔드가 같은 환경을 사용합니다.
   `prompt: auto`로 두면 Keycloak이 로그인 화면을 표시할지 결정합니다. [OIDC 모듈의 기본값](https://github.com/backstage/backstage/blob/v1.58.0/plugins/auth-backend-module-oidc-provider/src/authenticator.ts#L154-L169)인 `none`을 그대로 쓰면 새 브라우저에서 사용자 입력이 필요할 때 로그인이 실패할 수 있습니다.
2. Keycloak의 이메일과 카탈로그 사용자의 `spec.profile.email`을 대조합니다.
   `emailMatchingUserEntityProfileEmail`은 두 이메일 주소가 일치하는 사용자를 찾습니다.
   OIDC 모듈 0.4.24의 [스키마](https://github.com/backstage/backstage/blob/v1.58.0/plugins/auth-backend-module-oidc-provider/config.d.ts#L31-L56)에는 `preferredUsernameMatchingUserEntityName`도 있습니다. 실제로 [모듈이 등록하는 함수](https://github.com/backstage/backstage/blob/v1.58.0/plugins/auth-backend-module-oidc-provider/src/resolvers.ts#L24-L38)는 두 가지뿐이며 둘 다 이메일로 사용자를 찾습니다.
3. **직원 계정으로 로그인해 주세요**가 표시되면 [인사 명단](domain.md#입사부터-퇴사까지-명단-관리)에서 직원을 찾고 Grouper의 `access:org:Employee` 그룹에 가입했는지 확인합니다. 새 직원이 Keycloak에 나타나지 않으면 [AD 식별자 초기화 상태](ad-identity.md#새-직원이-검색되지-않을-때)부터 살펴봅니다.
4. **사용자 토큰을 교환할 수 없습니다**가 표시되면 `grouper.tokenEndpoint`가 로그인에 쓰는 Keycloak 영역을 가리키는지 확인합니다. [Backstage 클라이언트](../keycloak/mounts/realms/world/clients/backstage.yaml)에 토큰 교환이 허용되고 `grouper-ws` 범위가 지정됐는지 살펴보세요. `grouper.wsUrl`의 웹 서비스 버전도 대조하세요.
   [Grouper 연결 설정](../backstage/image/src/plugins/grouper-backend/package.json)과 [API 명세 경로 `apiTest.catalog`](../backstage/image/src/plugins/api-test-backend/package.json)는 각 플러그인의 `configSchema`에서 관리합니다.
5. **신청 불가**가 보이거나 신청 버튼이 없으면 신청 자격과 [승인 담당자](workflows.md#그룹별-가입-정책)를 확인합니다. 담당자가 없으면 권한은 `available`에서 빠지고 좌석은 `canRequest: false`로 표시됩니다. 본인이 단독 승인자면 신청한 뒤 승인함에서 직접 처리합니다. 이미 받은 팀 권한은 직접 반납할 수 있습니다.
6. Grouper를 재시작한 뒤 첫 조회만 느리다면 `portalWorkflow`와 `portalLicenses`의 첫 컴파일 시간을 확인합니다.
   [Backstage 백엔드](../backstage/image/src/plugins/grouper-backend/src/index.ts)에서 Keycloak 토큰 교환의 제한 시간은 10초입니다. Grouper 웹 서비스의 응답을 기다리는 시간은 요청에 따라 다릅니다. 본인 목록을 조회할 때는 템플릿당 최대 60초, 동료 프로필을 조회하거나 변경을 요청할 때는 최대 30초까지 기다립니다.
   [Gateway](../gateway/config/routes/grouper.yml)의 제한 시간은 `GET /api/groups`가 75초, `GET /api/groups/profile`을 포함한 나머지 Backstage 요청은 45초입니다. 본인 목록을 조회할 때는 두 템플릿을 병렬로 실행합니다. 전체 제한 시간을 조정할 때는 두 조회 시간 중 긴 쪽에 토큰 교환 시간을 더합니다.

**사내 배포 전에 Backstage 자체 권한도 검토하세요.** `permission.enabled: true`는 Backstage 권한 검사를 켭니다. 현재 [허용 정책](https://github.com/backstage/backstage/blob/v1.58.0/plugins/permission-backend-module-policy-allow-all/src/policy.ts#L27-L35)은 모든 Backstage 권한 질의에 `ALLOW`를 반환합니다. 카탈로그와 관리 기능의 이용 범위를 정하고 필요한 정책을 적용하세요. Grouper가 담당하는 신청·결재 권한은 신청자와 승인자로 각각 로그인해 대조합니다.

## 저장 위치와 반영 시점

[업무 화면](../backstage/image/src/plugins/grouper/src/groups.jsx)은 브라우저 탭이 보일 때 데이터를 자동으로 조회합니다. 검토 중이거나 반영 중인 신청이 있으면 20초마다, 그 외에는 2분마다 조회합니다. 신청 창이 열려 있거나 신청을 전송하는 동안에는 자동 조회를 멈춥니다. 바로 확인하려면 신청 창을 닫고 화면 위쪽의 **새로 고침**을 누르세요.

Backstage는 `backstage` DB 안에서 플러그인마다 스키마를 나눠 씁니다. [Knative 알림 경로](../knative/README.md#포털-신청승인반려-알림)의 중계기가 신청 결과를 [Backstage 알림 API](https://github.com/backstage/backstage/blob/v1.58.0/plugins/notifications-backend/src/service/router.ts)에 보냅니다. Backstage는 Grouper DB에 접속할 수 없습니다.

중계기는 [`portal:relay` 서비스 계정](../slack-relay/config/service-account.yaml)의 토큰으로 [Keycloak](../keycloak/mounts/realms/world/workloads.yaml)에서 유효 기간이 2분인 액세스 토큰을 받습니다. [Backstage](../backstage/mounts/app-config.backend.yaml)는 서명과 발급자 외에 `aud=backstage-notifications`, `azp=grouper-notifications`를 확인합니다. 중계기가 받은 액세스 토큰은 알림 플러그인에서만 쓸 수 있습니다.

1. [Knative PingSource](../knative/config/portal-ping.yaml)가 15초마다 중계기를 호출합니다. 중계기는 [조회용 뷰](../grouper/mounts/postgres/workflow-notifications.sql) `relay.portal_pending_notifications`에서 알림을 한 번에 최대 50개 읽어 RabbitMQ의 `grouper-portal` 큐에 발행합니다. 승인 대기 중에는 결재 담당자에게, 승인·반려 후에는 신청자에게 알립니다.
2. `RabbitmqSource`가 중계기에 이벤트를 전달하면 중계기는 발송 직전에 신청 번호·동작·수신자 GUID로 알림을 다시 조회합니다. 재직자 명단에서 수신자의 GUID와 사내 아이디가 일대일로 대응할 때만 알림을 보냅니다. 이때 `recipient_login`을 사용해 Backstage의 `user:default/<사내 아이디>`로 전달합니다. 소속이나 담당자가 바뀌었다면 [인계 후 확인 순서](workflows.md#알림)를 따릅니다.
3. [중계기](../slack-relay/image/src/portal.go)는 API가 알림 목록을 반환하면 `relay.portal_notification_receipts`에 신청 번호·동작·수신자 GUID와 발송 시각을 기록합니다. 전송에 실패하면 RabbitmqSource가 재시도합니다. 발행 후 15분이 지나도 발송 기록이 없으면 중계기는 여전히 유효한 알림만 다시 발행합니다. API가 요청을 받은 직후 중계기가 기록을 남기지 못하면 같은 `scope`로 재전송하므로 이미 읽은 알림이 다시 표시될 수 있습니다.

| 현상 | 현재 동작과 조치 |
| --- | --- |
| 신청 내역은 보이는데 알림이 안 옵니다 | 아래 명령으로 이벤트 소스와 중계기를 확인합니다. [RabbitMQ 관리 화면](../rabbitmq/README.md)에서 `world`의 `grouper-portal-failed` 큐도 살펴보세요. 수신자가 조회되지 않으면 `ext.portal_employees`에서 사내 아이디가 누락되거나 중복됐는지 살펴보세요. |
| 서버를 늘린 뒤 일부 직원만 실시간 알림을 받습니다 | 단일 서버에서는 `events.useEventBus: never`로 같은 프로세스에 이벤트를 전달합니다. [기본값 `auto`](https://github.com/backstage/backstage/blob/v1.58.0/plugins/events-node/src/api/DefaultEventsService.ts#L295-L304)는 이벤트 서버가 없으면 404를 기록하고 로컬 전달로 전환합니다. 서버가 여러 대라면 `@backstage/plugin-events-backend`를 등록하고 인스턴스 간 전달을 검증합니다. |
| 새 서비스가 카탈로그에 늦게 나타납니다 | `catalog.readonly: true` 상태에서도 등록된 파일을 읽습니다. [카탈로그 재처리](https://github.com/backstage/backstage/blob/v1.58.0/plugins/catalog-backend/src/service/CatalogBuilder.ts#L773-L805)는 기본적으로 100~150초마다 실행합니다. 주기를 바꾸려면 `catalog.processingInterval`을 설정합니다. |

```sh
./poc kubectl -n portal get pingsource.sources.knative.dev/portal-notifications
./poc kubectl -n rabbitmq get rabbitmqsource.sources.knative.dev/grouper-portal
./poc kubectl -n portal logs deploy/relay --since=15m
```

두 소스가 모두 `Ready`인데 발송 기록만 있고 화면에 알림이 없으면 수신자의 알림 설정을 확인하세요. Backstage가 빈 목록을 반환해도 중계기는 발송을 마친 것으로 기록합니다. 발송 기록만으로 직원이 알림을 읽었는지는 알 수 없습니다.

## API 문서와 요청 시험

Alice 계정으로 [업무 도구 신청·승인 API](https://backstage.poc.localhost:8443/catalog/default/api/grouper-portal/definition)를 열고 다음 두 요청의 응답을 비교하세요.

1. **GET /api/groups → Test Request → Send**를 선택합니다. 응답의 `login`이 `alice`인지 확인합니다. 소속, 서비스 계정과 업무 권한은 [내 프로필](https://backstage.poc.localhost:8443/settings)에 표시된 내용과 대조합니다.
2. **GET /api/groups/profile → Test Request**를 열고 `login`에 `bob`을 입력한 뒤 **Send**를 누릅니다. 응답을 [Bob의 프로필](https://backstage.poc.localhost:8443/catalog/default/user/bob)과 비교합니다. `accounts`의 각 항목에는 `service`, `name`, `directory`, `id`만 있어야 합니다. `memberships`, `history`, `approvals`, `licenses`는 응답에 없어야 합니다.

**Bearer Token**을 비우면 `portal.example.org/token-scopes`가 있는 명세에 한해 로그인한 사용자의 Keycloak 토큰을 사용합니다.
[API 시험 백엔드](../backstage/image/src/plugins/api-test-backend/src/index.ts)는 요청자가 Backstage 사용자인지, 요청 경로가 허용된 경로인지 확인합니다. 대상 서버에는 브라우저 쿠키를 전달하지 않습니다. **변경 요청은 실습 데이터에 반영됩니다.**

| 카탈로그 항목 | 확인할 내용 |
| --- | --- |
| 업무 도구 신청·승인 API | [OpenAPI 명세](../backstage/image/src/examples/api/grouper.yaml)에서 [본인과 동료의 조회 범위](#본인과-동료의-프로필-조회)를 확인합니다. |
| [Keycloak Admin REST API 26.8.4](https://backstage.poc.localhost:8443/catalog/default/api/keycloak-admin/definition) | `kc-admin-api` 범위를 사용합니다. 실습 환경에서 `GET /admin/realms/world/users/count`를 호출하면 일반 직원은 403, `admin`은 200을 받아야 합니다. 사용자가 명세를 볼 수 있어도 Keycloak은 관리 권한을 따로 확인합니다. |
| SCIM 2.0과 서비스별 명세 | 기본 항목은 AWS IAM Identity Center입니다. ChatGPT Enterprise, Slack, Figma를 포함한 네 [실습용 워크스페이스](scim.md)는 각각 독립적으로 인증합니다. |
| Grouper Web Services 7.10.1 | Swagger 명세를 참조용으로 제공합니다. |

[브라우저 준비](testing.md#브라우저)를 마치면 저장소 루트에서 다음 명령을 실행합니다. [브라우저 검사](../test/backstage-smoke.ts)는 `alice`와 `admin`으로 각각 Keycloak 사용자 수를 조회해 응답 코드가 각 계정의 권한과 일치하는지 확인합니다.

```sh
node test/backstage-smoke.ts alice
```

새 API를 추가할 때는 [목록 파일](../backstage/mounts/examples/catalog.yaml)의 `portal.example.org/test-server`에 공개 주소와 경로를, `portal.example.org/test-upstream`에 내부 서버 주소를 적습니다.
참조용 명세라면 두 항목을 생략합니다. 명세 파일을 교체했다면 [이미지를 다시 빌드](../backstage/README.md#이미지-빌드와-캐시)합니다.

## 버전과 검토 범위

업그레이드할 때는 [Backstage 공식 배포 목록](https://versions.backstage.io/v1/releases/1.58.0/manifest.json)과 [잠금 파일](../backstage/image/src/pnpm-lock.yaml)에서 설치한 버전을 대조하세요. 각 패키지의 `backstage.role`은 플러그인이나 모듈의 역할을, `configSchema`는 설정 스키마의 위치를 알려 줍니다.

[직접 만든 플러그인과 모듈](../backstage/image/src/plugins)은 Keycloak 로그인, Grouper 화면과 백엔드, Scalar 표시와 API 시험을 담당합니다. 두 백엔드가 설정 스키마에 `grouper`와 `apiTest`를 추가합니다.

`app.packages: all`로 설정하면 [프런트엔드 의존성](../backstage/image/src/packages/app/package.json)을 읽을 때 앱이 직접 의존하는 플러그인과 모듈을 [자동으로 찾습니다](https://github.com/backstage/backstage/blob/v1.58.0/packages/cli-module-build/src/lib/bundler/packageDetection.ts#L65-L99).
카탈로그·서비스 관계도·조직·API 문서·바로가기·알림·실시간 신호·인증·개인 설정·포털 구성도를 사용합니다.
기본 앱은 [별도로 등록](https://github.com/backstage/backstage/blob/v1.58.0/packages/frontend-defaults/src/createApp.tsx#L125-L138)합니다. 특정 패키지를 제외하려면 `app.packages`를 객체로 바꾸고 `exclude` 목록에 패키지를 추가합니다.

[백엔드 의존성](../backstage/image/src/packages/backend/package.json)을 바꾸면 [등록 코드](../backstage/image/src/packages/backend/src/index.ts)도 확인합니다.
백엔드에는 앱 제공, 인증, 카탈로그와 처리 로그, 권한 정책, 사용자 설정, 알림과 실시간 신호를 등록합니다.
커뮤니티 패키지나 새로 추가한 모듈은 [설정 검사](#변경-후-다시-확인하기)를 거친 뒤 실제 화면과 API 응답도 확인하세요.

## 추가 기능을 고르는 순서

알림 보관 기간은 현재 설치된 플러그인에서 조정합니다. 나머지 기능을 사용하려면 아래 표에서 필요한 패키지를 골라 설치하고 등록해야 합니다.
[Slack 중계기](../slack-relay/image/src/main.go)는 `spec.application.notifications`에 지정한 앱의 가입·탈퇴를 알립니다. 기본 설정에서는 로그만 남깁니다. [Slack 전송을 켜면](workflows.md#slack-채널로-전달하려면) 해당 채널에 메시지를 보냅니다. 승인 요청을 담당자의 Slack 개인 메시지로 보내려면 아래 알림 모듈을 검토하세요.

| 필요한 기능 | 선택지 | 적용 전 확인할 사항 |
| --- | --- | --- |
| 알림 보관 기간을 정할 때 | [기존 알림 백엔드 0.6.12](https://github.com/backstage/backstage/blob/v1.58.0/plugins/notifications-backend/src/service/NotificationCleaner.ts#L27-L66) | 포털 알림의 보관 기간은 `notifications.retention`으로 정합니다. 기본값은 1년입니다. Grouper의 신청·승인 기록은 별도로 관리합니다. |
| 담당자가 Slack으로 승인 요청을 받을 때 | [Slack 알림 모듈 0.4.9](https://github.com/backstage/backstage/blob/v1.58.0/plugins/notifications-backend-module-slack/src/lib/SlackNotificationProcessor.ts#L458-L487) | 카탈로그의 `slack.com/bot-notify` 또는 이메일로 수신자를 찾습니다. 실제 요청을 보내기 전에 테스트용 워크스페이스에서 개인 메시지 수신자를 확인합니다. |
| 알림 메일을 한곳에서 관리할 때 | [메일 알림 모듈 0.3.28](https://github.com/backstage/backstage/blob/v1.58.0/plugins/notifications-backend-module-email/config.d.ts) | Grouper도 승인 메일을 보냅니다. 메일이 두 번 가지 않도록 Grouper와 포털 중 어디서 보낼지 먼저 정합니다. 포털에서 보낸다면 `notifications.processors.email`에 SMTP 서버를 지정하고 Mailpit에서 TLS와 수신자를 확인합니다. |
| 인사 이동을 자동 반영할 때 | [LDAP 카탈로그 모듈 0.13.1](https://github.com/backstage/backstage/blob/v1.58.0/plugins/catalog-backend-module-ldap/config.d.ts) | `catalog.providers.ldapOrg`를 검토합니다. 같은 직원·조직을 중복 등록하지 않도록 사용자 이름, 이메일, 그룹 매핑을 기존 사용자 파일과 먼저 대조합니다. |
| 도구별 이용 안내를 포털에 게시할 때 | [TechDocs 1.20.1과 백엔드 2.5.0](https://github.com/backstage/backstage/blob/v1.58.0/plugins/techdocs-backend/config.d.ts) | 문서 담당자와 게시 위치를 정합니다. |

[AWS 카탈로그 모듈](https://github.com/backstage/backstage/blob/v1.58.0/plugins/catalog-backend-module-aws/config.d.ts)은 S3에서 카탈로그를 읽습니다.
AWS IAM Identity Center의 계정별 권한은 Grouper 승인 결과를 대상 시스템에 반영할 때 부여합니다.

## 변경 후 다시 확인하기

저장소 루트에서 [Dockerfile의 두 검사 단계](../backstage/image/Dockerfile)를 따로 실행할 수 있습니다. 두 검사 모두 서비스를 시작하지 않아도 되고 실제 로그인 정보도 필요 없습니다.

- `check`는 앱 템플릿과 플러그인을 준비한 뒤 [Backstage의 TypeScript 6](../backstage/image/src/package.json)으로 앱과 백엔드의 타입을 검사합니다. [브라우저 테스트의 TypeScript 7](testing.md#서비스-기동-없이-실행하는-회귀-테스트)은 별도 패키지에서 실행합니다.
- `config-check`는 임시 파일과 일회용 환경 변수를 사용해 플러그인 설정과 설정 파일 세 개를 함께 검사합니다.

```sh
./poc build backstage:check
./poc build backstage:config-check
```

병합된 스키마를 직접 살펴보려면 [프로젝트 지정 버전](../backstage/image/src/package.json)에 맞춰 Node.js 24.15.0 이상의 24.x 버전과 pnpm 12.30.1을 준비합니다.

```sh
cd backstage/image/src
pnpm install --frozen-lockfile --ignore-scripts
pnpm exec backstage-cli config:schema --merge --format json
```

빌드 단계의 [`config:check --strict` 검사](https://github.com/backstage/backstage/blob/v1.58.0/packages/cli-module-config/src/lib/config.ts#L110-L117)는 선언되지 않은 키를 찾습니다. `app.extensions`의 개별 옵션은 플러그인이 실행될 때도 확인해야 합니다.
CLI를 직접 실행할 때 [`--lax`](https://github.com/backstage/backstage/blob/v1.58.0/packages/cli-module-config/src/lib/config.ts#L62-L79)를 쓰면 누락된 환경 변수를 임시 값으로 채웁니다. 이때도 CLI는 `$file`이 가리키는 파일을 직접 읽습니다.
[현재 설정 로더](https://github.com/backstage/backstage/blob/v1.58.0/packages/config-loader/src/schema/compile.ts#L55-L68)는 `uri` 형식을 등록하지 않습니다. 자체 스키마에 `format: uri`를 넣으면 [Ajv 8.20.0이 컴파일 오류를 냅니다](https://github.com/ajv-validator/ajv/blob/v8.20.0/lib/vocabularies/format/format.ts#L81-L92).

검사가 끝나면 [브라우저 점검](testing.md#브라우저)으로 실제 페이지를 확인합니다. 신청·승인·반납 순서는 [직원 포털 사용법](portal.md)을 참고합니다.
