# Keycloak 로그인 설정 관리

Keycloak은 로그인할 때 **직원이 해당 앱을 열 수 있는지** 확인합니다. **누가 권한을 신청하고 승인할 수 있는지**는 [업무 권한 원장](../portal/config/permissions.yaml)에서 정합니다. 예를 들어 VPN 승인자를 바꾸거나 Figma 좌석을 추가할 때는 Keycloak 클라이언트를 수정할 필요가 없습니다.

- 로그인 결과를 직접 보려면 [김민지의 VPN 신청과 반납](../docs/oidc.md#업무-도구별-로그인-확인)을 따라 하세요.
- 새 앱을 연결하려면 [설정 파일](#변경할-파일-찾기)과 [등록 방법](#새-앱을-연결할-때)을 확인하세요.
- 사내 인증을 도입한다면 [실습용 로그인 교체 절차](#실습용-로그인을-교체할-때)를 참고하세요.
- 직원의 로그인 이름을 바꾸거나 기존 앱을 연결한다면 [AD 영구 식별자와 OIDC `sub`](immutable-id.md)를 먼저 확인하세요.
- 설정을 고쳤다면 [적용과 확인](#적용과-확인)에서 변경한 항목에 맞는 검사를 고르세요.

## 변경할 파일 찾기

초기 관리자 `poc-admin`은 [`master`](mounts/realms/master/realm.yaml)에서 realm을 관리합니다. 직원과 AD 관리자 `admin`은 [`world`](mounts/realms/world/)에 로그인합니다. [실습 계정과 콘솔 주소](../docs/setup.md#로컬-계정과-tls)를 참고하세요. 데모 계정을 선택하기만 해도 로그인할 수 있으므로 이 환경은 로컬에서만 사용합니다.

| `world`에서 바꾸려는 항목 | 수정할 파일 |
| --- | --- |
| 사용자 이벤트 보존 기간, SMTP, 로그인 제한 정책, 새 앱이 상속하는 기본 범위 | [realm.yaml](mounts/realms/world/realm.yaml) |
| Backstage와 Grouper가 API를 호출할 때 요청할 수 있는 선택 범위 | [api-scopes.yaml](mounts/realms/world/api-scopes.yaml) |
| 프로필 편집 권한, 외부 접속 주소, 관리자 이벤트 보존 기간 | [profile.yaml](mounts/realms/world/profile.yaml) |
| AD 검색 범위, 사용자 속성, 그룹 동기화 | [federation.yaml](mounts/realms/world/federation.yaml) |
| 브라우저 로그인 단계와 첫 로그인 시 AD 계정 연결 | [authentication.yaml](mounts/realms/world/authentication.yaml) · [identity-providers.yaml](mounts/realms/world/identity-providers.yaml) |
| Kubernetes ServiceAccount로 클라이언트 인증 | [공급자](mounts/realms/world/identity-providers.yaml) · [클라이언트와 대상 API](mounts/realms/world/workloads.yaml) · [실행 방법](../docs/oidc.md#pod에서-keycloak으로-인증하기) |
| Backstage, Grouper 등 개별 앱의 콜백 주소, 역할, 토큰 | [clients/](mounts/realms/world/clients/) · [groups.yaml](mounts/realms/world/groups.yaml) |
| VPN, 경영 지표 열람, 데이터 연구 자료 열람의 공통 로그인 설정 | [application.yaml](mounts/realms/world/application.yaml) · [Gateway 정책](../portal/config/tool-routes.yaml) |

직원의 이름과 이메일은 [AD에서 고칩니다](../docs/domain.md#직원-한-명이-포털에-나타나기까지). `world`에서는 AD 사용자와 `/ldap` 아래 그룹을 읽기 전용으로 연결합니다. Keycloak에서 직접 관리할 그룹은 `/ldap` 밖에 만드세요. 이 실습에서는 사용자 캐시를 끕니다(`NO_CACHE`). AD 조회 횟수는 늘지만 다음 인증 때 그룹 변경 사항을 확인할 수 있습니다.

**`world`의 realm 속성은 `profile.yaml` 한 곳에 둡니다.** Keycloak이 `attributes`를 한 번에 교체하기 때문입니다. [keycloak-config-cli 6.6.0](https://github.com/adorsys/keycloak-config-cli/blob/v6.6.0/src/main/java/de/adorsys/keycloak/config/service/UserProfileImportService.java#L43-L56)은 같은 파일에 `attributes.userProfileEnabled: 'true'`가 있어야 `userProfile`을 적용합니다. 두 설정을 서로 다른 파일에 두면 `unmanagedAttributePolicy: ADMIN_EDIT`와 AD 필드의 편집 제한이 누락될 수 있습니다.

## 실습용 로그인을 교체할 때

실습에서는 직원이 AD 암호를 입력하거나 [데모 화면](../mock-idp/mounts/accounts.html)에서 계정을 선택해 로그인합니다. 어느 쪽을 택해도 `world`의 같은 AD 사용자 계정에 연결됩니다. **데모 화면에서는 본인 확인 없이 계정을 선택할 수 있습니다.** 회사 계정을 연결하기 전에 데모 로그인을 중지하세요.

### 데모 로그인 중지하기

1. [데모 공급자](mounts/realms/world/identity-providers.yaml)에서 `alias: demo`의 `enabled`를 `false`로 바꿔 [적용](#적용과-확인)합니다. 관리 콘솔의 **world → Identity providers**에서 `demo`가 꺼졌는지 확인합니다. 공급자 설정 파일을 교체할 때는 [적용 목록](mounts/reconcile.sh)과 [공개 파일 목록](kustomization.yaml)도 함께 갱신합니다.
2. [Gateway 설정](../gateway/config/identity/keycloak.yml)에서 `demo-login`과 `demo-broker` 라우트, `demo-login` 확장 정책, `mock-idp` 백엔드를 제거합니다. `BackendTrafficPolicy`에서도 두 데모 라우트를 가리키는 참조를 지웁니다. 직원용 `keycloak`과 관리자용 `keycloak-admin` 라우트는 유지합니다.
3. [서비스 묶음](../scripts/k8s/runtime.py)의 `SSO`에서 `mock-idp`를 제거합니다. 기존 데모 세션과 계정 연결을 정리한 뒤 브라우저를 새로 열어 계정 선택 버튼이 사라졌는지 확인합니다. 실습 명단과 [공용 암호로 만드는 계정](../bootstrap/roster.py)도 운영 환경에 배포하지 않습니다.

### 사내 인증 방식 선택하기

**AD로 직접 로그인한다면** [AD 연결](mounts/realms/world/federation.yaml)의 도메인, LDAPS 신뢰 인증서, 사용자·그룹 검색 위치, Kerberos 설정과 서비스 계정을 회사 기준에 맞춥니다. 현재 [브라우저 흐름](mounts/realms/world/authentication.yaml)에서는 사용자 이름을 먼저 입력하고 다음 화면에서 암호를 입력합니다.

[서버 기본 주소와 관리 주소](config/deployment.yaml)에는 모두 `sso-admin.poc.localhost`를 사용합니다. [`master`](mounts/realms/master/realm.yaml)는 같은 주소를 발급자 호스트로 쓰고 [직원용 `world` realm](mounts/realms/world/profile.yaml)에는 별도의 `frontendUrl`을 지정합니다.

직원이 브라우저에서 여는 주소는 `https://sso.poc.localhost:8443`입니다. HTTPS를 써도 웹 서비스의 SPN은 `HTTP/sso.poc.localhost`입니다. [Kerberos KDC](mounts/krb5.conf)와 LDAP 서버에 연결할 때는 도메인 컨트롤러의 주소인 `dc.directory.poc.test`를 씁니다. Keycloak은 로그인 폼에서 받은 암호를 검증할 때 서비스 티켓과 키탭을 사용합니다. 브라우저가 Kerberos 티켓으로 자동 로그인하는 SPNEGO는 꺼져 있습니다.

로그인 호스트를 바꾸면 [AD의 `svc_keycloak`](../bootstrap/directory.py), [키탭 내보내기](../ad/mounts/service-access.sh), [Keycloak의 `serverPrincipal`](mounts/realms/world/federation.yaml) 세 곳의 SPN을 일치시키세요. 실습 환경에서 `./start.sh sso`를 실행하면 세 설정이 함께 적용됩니다. 초기화 스크립트는 계정의 기존 SPN 목록을 모두 교체하므로 Keycloak 전용 계정을 사용하세요.

**회사 OIDC 공급자를 통해 로그인한다면** 해당 공급자에 Keycloak을 클라이언트로 등록합니다. `world`에 새 공급자 별칭을 만든 뒤 Keycloak에 표시되는 리디렉션 URI를 회사 OIDC 공급자에 등록합니다. 발급자, 인가·토큰·서명 키 주소와 클라이언트 인증 방식은 회사 공급자의 설정과 대조합니다. 회사 로그인만 허용할 계획이라면 브라우저 흐름에 남아 있는 AD 암호 로그인도 함께 검토하세요.

[데모 응답](../mock-idp/mounts/config.json)에는 세 사람의 `sub`와 이메일이 미리 정해져 있습니다. 처음 로그인하면 Keycloak이 `trustEmail: true`와 `trusted-idp-first-login` 설정에 따라 데모 계정을 기존 계정에 자동으로 연결합니다. 회사 공급자를 쓸 때는 어느 직원의 계정과 연결할지 확인하는 절차를 먼저 정합니다. 다시 로그인했을 때 같은 계정으로 연결되는지, 이메일 주소가 바뀌거나 직원이 퇴사했을 때 다른 사람의 계정에 연결되지 않는지 확인하세요.

### 전환 결과 확인하기

인증 방식을 바꿔도 앱은 Keycloak `world`에서 발급한 토큰을 받습니다. [Backstage](../backstage/mounts/app-config.integrations.yaml)는 직원 명단에서 이메일로 사용자를 찾고 [사내 앱](../portal/config/tool-routes.yaml)은 `preferred_username`으로 사용자를 표시합니다. 시험 환경에서 직원 한 명을 골라 두 값을 그 직원의 AD 정보와 대조합니다. [앱별 로그인 권한](#앱-로그인-권한-변경)이 유지되는지도 확인합니다. 외주 계정으로는 직원 전용 앱이 열리지 않아야 합니다.

[로그인 검사](../test/oidc.ts)와 [realm 검사](../test/keycloak-world.py)는 데모 공급자가 있다고 가정합니다. 인증 방식을 바꿨다면 검사 코드의 공급자 이름과 로그인 단계를 새 환경에 맞춘 뒤 실행하세요. SaaS 사용자 생성과 회수는 [SCIM 전환 절차](../docs/scim.md#실제-서비스로-전환할-때)에서 따로 확인합니다.

## 앱 로그인 권한 변경

[로그인 정책](mounts/realms/world/realm.yaml)은 `any-client` 조건으로 `restrict-client-auth-enforce`를 실행합니다. [로그인 제한 플러그인](https://github.com/sventorben/keycloak-restrict-client-auth/blob/v26.2.0/src/main/java/de/sventorben/keycloak/authorization/client/access/role/ClientRoleBasedAccessProvider.java#L19-L29)은 `signin` 역할을 정의한 앱에서만 사용자의 역할을 확인합니다.

[Keycloak 이미지](image/Dockerfile)의 `KC_SPI_RESTRICT_CLIENT_AUTH_ACCESS_PROVIDER__CLIENT_ROLE__CLIENT_ROLE_NAME` 기본값은 `signin`입니다. 배포할 때 이 값만 바꾸면 플러그인이 기존 앱의 로그인 제한을 건너뜁니다. 역할 이름을 바꿀 때는 [앱 설정](mounts/realms/world/clients/)과 [그룹별 역할](mounts/realms/world/groups.yaml), [사내 앱 설정을 생성하는 코드](../bootstrap/tool_clients.py)도 함께 갱신하세요.

| 앱 | 클라이언트 ID | `signin`을 받는 AD 그룹 |
| --- | --- | --- |
| [업무 도구](mounts/realms/world/clients/backstage.yaml) | `backstage` | `Employee` |
| [Grouper](mounts/realms/world/clients/grouper.yaml) | `grouper` | `Employee` |
| [Gateway 요청 한도 데모](mounts/realms/world/clients/gateway.yaml) | `shedding-client` | 역할 없이 로그인 가능 |
| [Kubernetes API](mounts/realms/world/clients/kubernetes.yaml) · [Headlamp와 kubelogin](../docs/oidc.md#kubernetes-로그인-확인) | `kubernetes` | `Employee` |
| [Aspire](mounts/realms/world/clients/aspire.yaml) | `aspire-dashboard` | `Employee` |
| [SCIM 관리 UI](mounts/realms/world/clients/scim-ui.yaml) | `scim-ui` | `KC Realm Admin` |
| [사내망 원격 접속](https://vpn.poc.localhost:8443/) | `vpn` | `Portal-VPN` |
| [경영 지표 열람](https://reporting.poc.localhost:8443/) | `reporting` | `Portal-Reporting` |
| [데이터 연구 자료 열람](https://data-research.poc.localhost:8443/) | `data-research` | `Portal-DataResearch` |
| [Vaultwarden 웹 금고](https://vaultwarden.poc.localhost:8443/#/sso?identifier=00000000-01DC-01DC-01DC-000000000000) | `vaultwarden` | `Portal-Vaultwarden` |
| [RabbitMQ 관리 화면](https://rabbitmq.poc.localhost:8443/) | `rabbitmq` | `Portal-RabbitMQ`, `RabbitMQ Administrators` |
| [OpenBao](https://openbao.poc.localhost:8443/ui/) | `openbao` | `Portal-OpenBao`, `OpenBao Administrators` |

[groups.yaml](mounts/realms/world/groups.yaml)에서 직원과 관리자 그룹에 역할을 연결합니다. 포털에서 신청하는 앱은 [권한 원장](../portal/config/permissions.yaml)에서 설정을 생성합니다. 예를 들어 Bob이 김민지의 VPN 신청을 승인하면 [Grouper가 AD 그룹을 갱신](../docs/grouper-configuration.md#사내-앱-권한을-ad에-반영하는-과정)합니다. 김민지는 다음에 로그인할 때 `/ldap/Portal-VPN` 그룹을 통해 `vpn`의 `signin` 역할을 받습니다.

`RabbitMQ Administrators`와 `OpenBao Administrators`는 각 앱의 `signin`과 `administrator` 역할을 모두 받습니다. 포털에서 가입을 승인하는 `Portal-*` 그룹은 `signin`만 받습니다.

**요청 한도 데모**는 외주 직원도 사용할 수 있습니다. 이 앱도 [OIDC 로그인과 테넌트 검증](../docs/oidc.md#인증-코드-교환과-jwt-검증)을 거칩니다. 기존 환경에서 역할을 없앨 때는 그룹 연결과 앱의 역할 정의를 모두 지우세요. [설정 적용 스크립트](mounts/reconcile.sh)는 기존 역할을 보존합니다. 관리 콘솔의 **Clients → shedding-client → Roles**에 `signin`이 남아 있다면 `shedding-client`의 `signin` 역할만 삭제하세요.

표에 있는 앱은 모두 `alwaysDisplayInConsole: true`로 등록하므로 [계정 콘솔](https://sso.poc.localhost:8443/realms/world/account/applications)에서 처음 쓰는 앱도 찾을 수 있습니다. 사용자가 앱 링크를 열면 Keycloak이 로그인 권한을 검사합니다. 앱 안에서 쓸 수 있는 권한은 별도로 확인합니다. 예를 들어 Headlamp에는 재직 중인 직원이 로그인할 수 있습니다. [라우트 조회 권한](../docs/oidc.md#headlamp에서-라우트-보기)은 Alice와 Bob에게 부여합니다.

### 새 앱을 연결할 때

**직원이 포털에서 신청할 사내 앱**을 연결하려면 [components.yaml](../portal/config/components.yaml)에 앱을 등록하고 [permissions.yaml](../portal/config/permissions.yaml)에 `AccessPolicy`를 추가합니다. VPN을 예로 들면 `spec.targetRef.name`은 클라이언트 ID `vpn`이고 `spec.application.name`은 `VPN`입니다. 이 앱 이름에 따라 AD 그룹 이름이 `Portal-VPN`으로 정해집니다.

[초기화 코드](../bootstrap/sync_access.py)는 VPN처럼 Gateway가 로그인을 처리하는 앱의 원장을 읽어 [Gateway 경로와 정책](../docs/poc-infra.md#사내-앱의-라우트와-로그인-정책)을 만듭니다. [공통 템플릿](mounts/realms/world/application.yaml)에는 [생성기](../bootstrap/tool_clients.py)가 앱 이름과 ID를 채웁니다. 생성기가 만든 클라이언트, `signin` 역할, 그룹 연결 정보는 Keycloak의 `/run/configmaps/catalog/applications.yaml`에 들어갑니다. 생성 결과를 직접 편집하거나 `clients/`와 `groups.yaml`에 중복 등록하지 마세요.

[Vaultwarden](mounts/realms/world/application-vaultwarden.yaml), [RabbitMQ](mounts/realms/world/application-rabbitmq.yaml), [OpenBao](mounts/realms/world/application-openbao.yaml)는 각 앱이 직접 Keycloak과 인증 코드를 교환합니다. 이 세 앱은 전용 클라이언트 템플릿과 자체 콜백 주소를 사용합니다.

**별도 로그인 연동이 필요한 앱**은 다음 순서로 등록합니다.

1. [공개 클라이언트](mounts/realms/world/clients/aspire.yaml) 또는 [서버가 시크릿을 보관하는 클라이언트](mounts/realms/world/clients/grouper.yaml)를 참고해 `clients/`에 YAML 파일을 추가합니다. 계정 콘솔에 표시할 이름은 `name`에 넣고 앱의 홈 주소는 `baseUrl`에 넣습니다. 콜백 주소는 앱에서 쓰는 주소와 포트, 경로까지 일치시킵니다. PKCE는 `S256`을 씁니다.
2. 시크릿이 필요하면 [ESO 생성기](../external-secrets/config/generators.yaml)에 키를 추가하고 앱의 `config/credentials.yaml`과 [Keycloak 파일 Vault](config/vault.yaml)에서 같은 키를 참조합니다. 예를 들어 `${vault.grouper-oidc}`는 `/run/secrets/vault/world_grouper-oidc`를 가리킵니다. YAML에는 참조만 남깁니다.
3. 앱의 `signin` 역할을 정의하고 `groups.yaml`에서 대상 그룹에 연결합니다. `clients/`에 작성한 파일을 `git add`로 등록합니다. 다음에 기동하면 [Kustomize](../scripts/k8s/plan.py)가 `keycloak-clients` ConfigMap을 만듭니다. [Keycloak Pod](config/deployment.yaml)는 이를 `/run/configmaps/clients`에 마운트합니다. [reconcile.sh](mounts/reconcile.sh)가 해당 파일을 읽습니다.

**새 앱을 등록할 때는 `defaultClientScopes`와 `optionalClientScopes`를 모두 생략하세요.** 그러면 앱이 `world`의 기본 범위를 상속합니다. AD 계정으로 로그인하면 [토큰의 `sub`](immutable-id.md#앱에서-받는-토큰)에 직원의 `mS-DS-ConsistencyGuid`가 들어갑니다. 앱에서 `subject-from-ConsistencyGuid`를 따로 요청할 필요가 없습니다.

Keycloak 26.8.4는 [클라이언트를 만들 때](https://github.com/keycloak/keycloak/blob/26.8.4/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L716-L751) 두 목록 중 하나만 지정해도 나머지 목록을 비웁니다. 선택 범위가 필요하면 [api-scopes.yaml](mounts/realms/world/api-scopes.yaml)에 앱 ID와 범위 이름을 적으세요. 설정 스크립트가 앱을 만든 뒤 선택 범위를 연결합니다. 새 앱에 `offline_access` 등의 선택 범위를 일괄 부여하지 않습니다.

## 토큰에 넣을 역할 고르기

[위 표의 앱](#앱-로그인-권한-변경)은 모두 **`fullScopeAllowed: false`**를 명시합니다. Keycloak은 사용자가 가진 역할 중 앱에서 직접 정의했거나 앱의 역할 범위에 추가한 역할만 토큰에 담을 수 있습니다.

[Backstage](mounts/realms/world/clients/backstage.yaml)에만 `clientScopeMappings`로 `realm-management`의 `realm-admin`을 연결합니다. 사용자가 이미 `realm-admin` 역할을 가진 경우에만 Keycloak이 이 역할을 토큰에 넣을 수 있습니다. 사용자는 [`KC Realm Admin` 그룹](mounts/realms/world/groups.yaml)을 통해 이 역할을 받습니다.

- [Backstage 로그인](../backstage/mounts/app-config.integrations.yaml)은 `kc-admin-api` 범위를 요청합니다. [Keycloak API 문서](https://backstage.poc.localhost:8443/catalog/default/api/keycloak-admin/definition)에서 `GET /admin/realms/world/users/count`를 호출하면 일반 직원 `alice`는 403, 관리자 `admin`은 200을 받습니다.
- [Grouper API 호출](../backstage/image/src/plugins/grouper-backend/src/index.ts) 때 Backstage는 `grouper-ws` 범위를 요청해 대상이 `grouper`인 액세스 토큰으로 교환합니다. [Grouper가 직접 토큰 상태를 조회](immutable-id.md#grouper에서-토큰-상태를-조회할-때)할 때도 같은 선택 범위를 사용합니다.
- Backstage는 UserInfo의 표준 `name`을 계정 메뉴에 표시합니다. [이름 매퍼](image/oidc/DirectoryFullNameMapper.java)는 `world`에서 AD 직원의 `displayName`을 우선합니다. 값이 비어 있거나 로컬 계정이면 Keycloak이 기존 방식대로 이름과 성을 조합합니다.

### 액세스 토큰 만료 시간

`world`의 [기본 수명](mounts/realms/world/realm.yaml)은 300초입니다. 클라이언트의 `access.token.lifespan`이 이 값을 덮어씁니다.

| 클라이언트 | 수명 | 설정을 확인할 곳 |
| --- | --- | --- |
| VPN, 경영 지표 열람, 데이터 연구 자료 열람 | 60초 | [실습 앱 공통 설정](mounts/realms/world/application.yaml). [권한을 반납한 뒤](../docs/oidc.md#업무-도구별-로그인-확인) 기존 토큰이 만료되면 다음 요청에서 접근 권한을 다시 확인합니다. |
| RabbitMQ | 300초 | [관리 화면 설정](mounts/realms/world/application-rabbitmq.yaml). 만료 60초 전에 갱신하므로 수명을 60초로 줄이면 1초마다 갱신을 시도합니다. |
| Vaultwarden | 600초 | [웹 금고 설정](mounts/realms/world/application-vaultwarden.yaml) |
| OpenBao | 300초 | [전용 클라이언트](mounts/realms/world/application-openbao.yaml)는 기본 수명을 상속합니다. |
| `workload-probe`, `grouper-notifications` | 120초 | [서비스 계정 설정](mounts/realms/world/workloads.yaml) |

### 버전과 생성 경로에 따른 기본값

[실습 이미지](image/Dockerfile)는 Keycloak **26.8.4**와 keycloak-config-cli **6.6.0**을 사용합니다. [26.8.0부터](https://www.keycloak.org/docs/26.8.4/upgrading/index.html#full-scope-allowed-switch-on-clients-is-deprecated) Full Scope Allowed는 사용 중단 예정입니다. Keycloak은 이 옵션을 켠 OIDC 앱에 토큰을 발급할 때 경고를 남깁니다. 내장 관리 클라이언트 `admin-cli`와 `security-admin-console`은 경고 대상에서 제외됩니다.

| 생성 경로 | `fullScopeAllowed`를 생략하면 |
| --- | --- |
| 관리 콘솔과 Admin REST API를 통한 일반 생성 | 26.8.2부터 [26.8.4](https://github.com/keycloak/keycloak/blob/26.8.4/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L616-L622)까지 사용자 동의를 요구하지 않으면(`consentRequired: false`) 기본값이 `true`입니다. 이 프로젝트의 설정 CLI도 Admin REST API를 사용합니다. |
| 인증된 동적 클라이언트 등록(DCR) | [26.8.2에서 추가된 기본 정책](https://www.keycloak.org/docs/26.8.4/upgrading/index.html#client-registration-policies-restrict-default-roles-and-full-scope-cve-2026-109081)에 따라 새 클라이언트의 기본값은 `false`입니다. `Full Scope Disabled` 정책이 적용된 상태에서 이 옵션을 다시 켜려고 하면 서버가 403을 반환합니다. |

비밀번호 직접 로그인(`directAccessGrantsEnabled`)의 기본값은 **클라이언트의 `protocol`을 명시하는지**에 따라 달라집니다. 현재 YAML처럼 `protocol`을 생략한 채 클라이언트를 만들면 Keycloak이 OIDC를 선택하고 비밀번호 직접 로그인, 암시적 흐름, 서비스 계정을 모두 끕니다.

Admin REST API나 설정 CLI로 클라이언트를 만들 때 `protocol: openid-connect`를 명시한다면 `directAccessGrantsEnabled: false`도 함께 적으세요. 직접 로그인 설정을 생략하면 [서버가 호출하는](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/services/managers/ClientManager.java#L84-L93) [OIDC 초기화 코드](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/oidc/OIDCLoginProtocolFactory.java#L783-L796)가 비밀번호 직접 로그인을 켭니다. [26.8.4 관리 콘솔의 생성 폼](https://github.com/keycloak/keycloak/blob/26.8.4/js/apps/admin-ui/src/clients/add/NewClientForm.tsx#L61-L76)은 직접 로그인 값을 `false`로 보냅니다.

## 적용과 확인

저장소 루트에서 아래 명령을 실행합니다. 첫 번째 명령은 설정 파일 간 참조를 확인합니다. 두 번째 명령은 사내 앱 신청부터 로그인까지 각 단계의 설정을 검사합니다. 두 검사 모두 서비스를 시작할 필요가 없습니다.

```sh
uv run --frozen --package bootstrap python -m unittest discover -s test -p test_keycloak_config.py
uv run --frozen --package bootstrap python -m unittest discover -s test -p test_tool_config.py
```

- **Keycloak 설정이나 앱 클라이언트 템플릿을 바꿨다면** `./start.sh sso`로 적용합니다. 이 명령은 이미 승인된 앱의 클라이언트 설정을 현재 템플릿으로 다시 만듭니다. Keycloak이 실행 중이면 `./poc exec keycloak bash /run/configmaps/keycloak/reconcile.sh`로 이미 마운트한 파일을 다시 적용할 수 있습니다. 기본 이미지에 포함된 [LDAP 공급자 패치](immutable-id.md)를 직접 수정했다면 이미지를 먼저 다시 빌드해야 합니다.
- **권한 원장에서 앱이나 승인 규칙을 바꿨다면** `./start.sh backstage`로 Grouper 검증을 거쳐 반영합니다.

Keycloak 서버가 준비되면 [초기화 Job](config/init-realm.yaml)이 [reconcile.sh](mounts/reconcile.sh)를 `--realm-only`로 실행합니다. 스크립트는 `master`와 `world`의 정책, 인증 흐름, 사용자 프로필, `scim-ui` 클라이언트를 적용합니다. 이어 공개 HTTPS 주소에서 OIDC 검색 문서를 받아 발급자가 [공통 설정](../k8s/config/endpoints.yaml)의 `OIDC_ISSUER`와 같은지 확인합니다. 이 검사가 끝나야 Flux가 SCIM 관리 UI를 배포합니다. 검사에 실패하면 `./poc kubectl -n keycloak get jobs`에서 `init-keycloak-`으로 시작하는 Job을 찾아 로그를 확인하세요.

AD 사용자의 Consistency GUID가 준비되면 `--integrations-only`로 LDAP, 나머지 클라이언트와 데모 IdP를 설정합니다. 공급자를 만들 때 Keycloak은 `krbPrincipalAttribute=userPrincipalName`을 설정합니다. 이 실습에서는 이메일 도메인과 [Kerberos 영역](mounts/krb5.conf)이 달라 이 설정이 맞지 않습니다. 두 번째로 설정을 적용할 때 `krbPrincipalAttribute`를 비워 `sAMAccountName@DIRECTORY.POC.TEST`로 인증합니다. [그룹과 사용자를 GUID로 동기화](immutable-id.md)한 뒤 클라이언트를 만들고 해당 그룹에 역할을 연결합니다.

설정을 다시 적용하면 YAML에 명시한 값은 파일 기준으로 돌아가고 [생략한 값은 유지](https://github.com/adorsys/keycloak-config-cli/blob/v6.6.0/src/main/java/de/adorsys/keycloak/config/service/ClientImportService.java#L229-L239)됩니다. 이미 켜진 서비스 계정을 끄려면 `serviceAccountsEnabled: false`를 명시합니다. `IMPORT_MANAGED_CLIENTSCOPEMAPPING=no-delete`는 Backstage의 역할 범위를 적용할 때 내장 `account-console`의 `view-groups`와 `manage-account`를 보존합니다. 앱을 폐기할 때는 `no-delete`로 남을 수 있는 클라이언트, 그룹, 역할과 역할 범위를 따로 점검합니다.

호스트에서 실행할 때는 먼저 `./poc run bash`를 열어 [현재 클러스터의 설정](../docs/testing.md#호스트에서-테스트-실행하기)을 불러옵니다.

| 실행 환경 | 확인할 내용 | 저장소 루트에서 실행할 명령 |
| --- | --- | --- |
| `sso` | AD 그룹과 앱의 `signin`, 클라이언트 설정, Backstage와 계정 콘솔의 역할 범위 | `python3 test/keycloak-directory.py` |
| `sso` | 새 앱이 기본 범위를 상속하는지, AD 사용자와 로컬 사용자의 `sub`가 각각 올바른지 확인 | `python3 test/keycloak-subject.py` |
| `sso` | 프로필 편집 제한, 로그인 흐름, 감사 로그와 확인 메일 | `python3 test/keycloak-world.py` |
| `sso` | 재적용 후 realm ID, 로컬 그룹, 로그 보존 기간을 확인한 뒤 역할 범위 재검사 | `python3 test/keycloak-reconcile.py` 후 `python3 test/keycloak-directory.py` |
| `backstage` | 비밀번호 및 데모 로그인, 외주 인력의 Grouper 접근 제한 | `node test/oidc.ts` |
| `backstage` | [포털 테스트](../test/backstage-smoke.ts)에서 Keycloak 관리 API를 Alice와 관리자 계정으로 차례로 호출해 응답 코드 403과 200 비교 | `node test/backstage-smoke.ts alice` |

[관리자 검사](../docs/testing.md#디렉터리와-관리자-권한)는 임시 사용자와 그룹을 만들거나 보존 기간을 변경하고 Mailpit에 확인 메일을 남깁니다. 실습 환경에서 하나씩 실행하세요. Node.js 검사는 [브라우저 준비](../docs/testing.md#브라우저)를 마친 뒤 실행합니다.
