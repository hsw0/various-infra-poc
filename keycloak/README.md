# Keycloak 로그인 설정 관리

직원이 브라우저에서 여는 주소는 `https://sso.poc.localhost:8443`입니다. HTTPS를 써도 웹 서비스의 SPN은 `HTTP/sso.poc.localhost`입니다. [Kerberos KDC](mounts/krb5.conf)와 LDAP 서버에 연결할 때는 도메인 컨트롤러의 주소인 `dc.directory.poc.test`를 씁니다. Keycloak은 로그인 폼에서 받은 암호를 검증할 때 서비스 티켓과 키탭을 사용합니다. 브라우저가 Kerberos 티켓으로 자동 로그인하는 SPNEGO는 꺼져 있습니다.

로그인 호스트를 바꾸면 [AD의 `svc_keycloak`](../bootstrap/directory.py), [키탭 내보내기](../ad/mounts/service-access.sh), [Keycloak의 `serverPrincipal`](mounts/realms/world/federation.yaml) 세 곳에서 SPN을 맞추세요. 실습 환경에서 `./start.sh sso`를 실행하면 세 설정이 함께 적용됩니다. 초기화 스크립트는 계정의 기존 SPN 목록을 모두 교체하므로 Keycloak 전용 계정을 사용하세요.

## 버전과 생성 경로에 따른 기본값

[실습 이미지](Dockerfile)는 Keycloak **26.8.3**과 keycloak-config-cli **6.6.0**을 사용합니다. [26.8.0부터](https://www.keycloak.org/docs/26.8.3/upgrading/index.html#full-scope-allowed-switch-on-clients-is-deprecated) Full Scope Allowed는 사용 중단 예정입니다. 이 옵션이 켜진 OIDC 앱에 토큰을 발급하면 경고가 남습니다. 내장 관리 클라이언트 `admin-cli`와 `security-admin-console`은 경고 대상에서 제외됩니다.

| 생성 경로 | `fullScopeAllowed`를 생략하면 |
| --- | --- |
| 관리 콘솔과 Admin REST API를 통한 일반 생성 | 26.8.2와 [26.8.3](https://github.com/keycloak/keycloak/blob/26.8.3/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L616-L622) 모두 사용자 동의를 요구하지 않으면(`consentRequired: false`) 기본값이 `true`입니다. 이 프로젝트의 설정 CLI도 Admin REST API를 사용합니다. |
| 인증된 동적 클라이언트 등록(DCR) | [26.8.2에서 추가된 기본 정책](https://www.keycloak.org/docs/26.8.3/upgrading/index.html#client-registration-policies-restrict-default-roles-and-full-scope-cve-2026-109081)에 따라 새 클라이언트의 기본값은 `false`입니다. `Full Scope Disabled` 정책이 적용된 상태에서 이 옵션을 다시 켜려고 하면 서버가 403을 반환합니다. |

비밀번호 직접 로그인(`directAccessGrantsEnabled`)의 기본값은 **클라이언트의 `protocol`을 명시하는지**에 따라 달라집니다. 현재 YAML처럼 `protocol`을 생략한 채 클라이언트를 만들면 Keycloak이 OIDC를 선택하고 비밀번호 직접 로그인, 암시적 흐름, 서비스 계정을 모두 끕니다.

Admin REST API나 설정 CLI에서 `protocol: openid-connect`를 직접 적을 때는 `directAccessGrantsEnabled: false`도 함께 적으세요. 이 값을 생략하면 [서버가 호출하는](https://github.com/keycloak/keycloak/blob/26.8.3/services/src/main/java/org/keycloak/services/managers/ClientManager.java#L84-L93) [OIDC 초기화 코드](https://github.com/keycloak/keycloak/blob/26.8.3/services/src/main/java/org/keycloak/protocol/oidc/OIDCLoginProtocolFactory.java#L783-L796)가 비밀번호 직접 로그인을 켭니다. [26.8.3 관리 콘솔의 생성 폼](https://github.com/keycloak/keycloak/blob/26.8.3/js/apps/admin-ui/src/clients/add/NewClientForm.tsx#L61-L76)은 직접 로그인 값을 `false`로 보냅니다.

## 새 앱을 연결할 때

**새 앱을 등록할 때는 `defaultClientScopes`와 `optionalClientScopes`를 모두 생략하세요.** 그러면 앱이 `world`의 기본 범위를 상속합니다. AD 계정으로 로그인하면 [토큰의 `sub`](immutable-id.md#앱에서-받는-토큰)에 직원의 `mS-DS-ConsistencyGuid`가 들어갑니다. 앱에서 `subject-from-ConsistencyGuid`를 따로 요청할 필요가 없습니다.

Keycloak 26.8.3은 [클라이언트를 만들 때](https://github.com/keycloak/keycloak/blob/26.8.3/server-spi-private/src/main/java/org/keycloak/models/utils/RepresentationToModel.java#L716-L751) 두 목록 중 하나만 지정해도 나머지 목록을 비웁니다. 선택 범위가 필요하면 [api-scopes.yaml](mounts/realms/world/api-scopes.yaml)에 앱 ID와 범위 이름을 적으세요. 설정 스크립트가 앱을 만든 뒤 선택 범위를 연결합니다. 새 앱에 `offline_access` 등의 선택 범위를 일괄 부여하지 않습니다.

[AD 영구 식별자와 OIDC `sub`](immutable-id.md)
