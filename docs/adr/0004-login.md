# 0004. Keycloak에서 앱별 로그인을 허용하고 직원 식별자를 전달한다

상태 · 채택

## 배경

직원이 포털에 로그인할 수 있어도 VPN을 사용하거나 경영 지표를 열람하려면 각각 승인을 받아야 합니다. 포털에서 링크만 숨겨 두면 앱 주소로 직접 접속한 직원의 권한을 확인할 수 없습니다. 앱이 이메일로 사용자를 구분하면 주소를 바꾼 직원의 문서와 권한이 새 계정에 연결될 수도 있습니다.

## 결정

Keycloak의 `world` realm에서 업무 앱마다 `signin` 역할을 정의하고 로그인할 때 `restrict-client-auth-enforce`로 검사합니다. 예를 들어 담당자가 VPN 신청을 승인하면 Grouper가 신청자를 AD의 `Portal-VPN` 그룹에 추가합니다. 이 그룹에 연결된 Keycloak 역할은 `vpn` 클라이언트의 `signin` 하나입니다. 앱 안에서 어떤 데이터를 열 수 있는지는 각 앱이 결정합니다. Gateway 요청 한도 데모(`shedding-client`)는 외주 직원도 로그인할 수 있도록 `signin` 역할을 두지 않습니다.

AD 연결에는 [사용자와 그룹의 Consistency GUID](0003-directory.md)를 사용합니다. Keycloak 26.8.4의 LDAP 모듈은 AD의 바이너리 키 중 `objectGUID`만 별도로 처리합니다. 기본 그룹 매퍼는 이름으로 그룹을 찾습니다. [패치](../../keycloak/image/ldap/consistency-guid.patch)로 Consistency GUID를 변환하고 이 값으로도 역조회할 수 있게 했습니다. 읽기 전용 그룹은 모두 `/ldap` 바로 아래에 두고 GUID로 연결합니다. Keycloak 자체 사용자 ID는 유지합니다.

앱을 추가할 때 식별자 설정을 빠뜨리지 않도록 `world`의 [기본 범위](../../keycloak/mounts/realms/world/realm.yaml)에 `subject-from-ConsistencyGuid`를 넣습니다. AD 사용자가 로그인하면 Keycloak은 읽기 전용 속성 `mS-DS-ConsistencyGuid`에서 Consistency GUID를 읽어 OIDC 토큰의 `sub`에 넣습니다. 앱은 발급자와 주체를 묶은 `(iss, sub)`로 계정을 구분합니다. 로컬 사용자와 서비스 계정은 Keycloak의 사용자 ID를 유지합니다.

이름은 [`profile` 범위의 전체 이름 매퍼](../../keycloak/image/oidc/DirectoryFullNameMapper.java)에서 한 번만 정합니다. `world`에서 AD 사용자의 `displayName`이 있으면 매퍼가 그 값을 표준 `name` 클레임에 넣습니다. 기본 전체 이름 매퍼와 사용자 속성 매퍼의 우선순위는 같습니다. 두 매퍼가 모두 `name`을 쓰면 최종 값이 달라질 수 있습니다. 그래서 기존 전체 이름 매퍼를 확장했습니다. 표시 이름이 없으면 Keycloak의 기본 이름 규칙을 따릅니다. `profile`을 부여하지 않은 앱에는 이 매퍼가 이름을 전달하지 않습니다.

SAML 연동은 서비스 제공자와 NameID 형식을 합의하고 별도 매퍼를 설정해야 합니다. 로컬 임시 서비스로 브라우저 로그인과 서명된 NameID를 확인했습니다. 외부 서비스 연결 전에는 [해당 서비스에서 다시 검증](../../keycloak/immutable-id.md#saml-서비스에-같은-식별자-전달하기)합니다.

VPN·Reporting·DataResearch 실습에는 별도 웹 앱을 두지 않습니다. Envoy Gateway의 앱별 `SecurityPolicy`가 OIDC 로그인과 ID 토큰의 서명·발급자·대상을 확인합니다. 게이트웨이는 확인한 로그인 이름과 클라이언트 ID, 로그아웃 링크를 표시합니다.

## 대안과 비용

기본 LDAP 모듈에 토큰 매퍼만 추가하면 앱에는 GUID를 보낼 수 있지만 LDAP 역조회와 그룹 연결은 바뀌지 않습니다. 패치를 유지하는 동안 Keycloak 버전을 올릴 때마다 바이너리 변환, 이름 변경, 중복 계정과 그룹 교체를 다시 검사해야 합니다.

데모 공급자는 미리 정한 이메일을 신뢰해 실습 계정을 자동으로 연결합니다. 회사의 로그인 공급자를 연결할 때는 이메일 주소를 언제 재사용할지, 퇴사자 계정을 어떻게 처리할지 먼저 정해야 합니다.

권한을 회수해도 이미 발급한 토큰이나 앱의 세션은 남을 수 있습니다. VPN, Reporting, DataResearch 실습 앱에서는 액세스 토큰 수명을 60초로 정하고 자동 갱신을 껐습니다. 토큰이 만료된 뒤 첫 요청이 오면 로그인 권한을 다시 확인합니다.

## 다시 검토할 때

공식 LDAP 모듈이 같은 동작을 지원하거나 중첩 그룹이 필요해지면 패치 범위를 재검토합니다. 실제 업무 앱을 연결할 때는 앱 내부 권한, 세션 종료와 기존 계정 이관을 검증합니다. 외부 앱 간 사용자 추적을 막아야 한다면 앱별로 다른 주체 식별자를 검토합니다.

관련 문서 · [Keycloak의 계정 연결과 SAML](../../keycloak/immutable-id.md) · [로그인 역할과 공급자 교체](../../keycloak/README.md) · [앱별 로그인 확인](../oidc.md#업무-도구별-로그인-확인) · [Envoy 정책](../../portal/config/tool-routes.yaml)
