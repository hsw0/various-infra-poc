# AD 영구 식별자로 Keycloak과 앱 계정 연결하기

김민지의 이름이나 메일 주소가 바뀐 뒤에도 기존 계정과 문서를 찾으려면 OIDC 앱에서 **발급자와 주체를 `(iss, sub)` 형태로 함께 저장하세요.** 이 환경의 `world` realm에서는 직원의 AD `mS-DS-ConsistencyGuid`를 LDAP 연결 키로 쓰고 사내 앱에도 같은 값을 `sub`로 보냅니다.

[신규 직원 확인](#신규-직원이-로그인할-수-없을-때) · [이름 변경](#사용자와-그룹의-이름을-바꿀-때) · [OIDC](#앱에서-받는-토큰) · [이관과 장애 대응](#기존-앱을-전환하기-전에) · [SAML](#saml-서비스에-같은-식별자-전달하기) · [재현 검사](#저장소에서-검증하기)

## 어디서 어떤 값이 보이나요?

| 위치 | 확인할 값 |
| --- | --- |
| AD `objectGUID` | AD 개체 자체를 식별하는 값입니다. 다른 포리스트에 개체를 다시 만들면 바뀔 수 있습니다. |
| AD `mS-DS-ConsistencyGuid` | 직원 또는 그룹의 영구 식별자입니다. 이관할 때 원본 16바이트를 보존합니다. |
| Keycloak 사용자의 `attributes.LDAP_ID` | AD에서 사용자를 다시 조회할 때 쓰는 연결 키입니다. Keycloak은 사용자를 가져올 때 Consistency GUID를 소문자 UUID로 저장합니다. |
| Keycloak 사용자의 `attributes["mS-DS-ConsistencyGuid"]` | 프로필을 읽을 때 LDAP에서 직접 가져옵니다. 값은 AD 연결 키와 같은 UUID입니다. [사용자 프로필](mounts/realms/world/profile.yaml)에서 직원도 관리자도 이 값을 바꿀 수 없습니다. |
| Keycloak 사용자 `id` | 내부 기본 키입니다. 관리자 API의 `/users/{id}` 경로에는 이 값을 사용합니다. |
| Keycloak `/ldap` 하위 그룹 `id` | 이 이미지에서는 해당 AD 그룹의 Consistency GUID를 그룹 ID로 씁니다. 그룹 표시 이름은 AD의 `cn`입니다. |
| 사내 앱의 `sub`와 Grouper의 `subjectId` | 직원의 Consistency GUID입니다. 앱이 확인해야 할 토큰 발급자 주소는 `https://sso.poc.localhost:8443/realms/world`입니다. |

AD에 저장한 16바이트가 16진수로 `00840e559be2d441a716446655440000`이면 화면과 토큰에는 `550e8400-e29b-41d4-a716-446655440000`이 표시됩니다. Windows GUID는 처음 세 필드의 바이트 순서가 다르기 때문입니다. [변환 검사](image/ldap/CheckAdGuid.java)에서도 이 예시로 LDAP 검색과 UUID 변환을 확인합니다.

## 신규 직원이 로그인할 수 없을 때

1. **AD 계정과 초기화 결과를 확인합니다.** Consistency GUID가 비어 있으면 [Grouper의 식별자 초기화 작업](../docs/ad-identity.md)만 값을 채웁니다. 이 작업은 매분 실행됩니다. [시작 스크립트](../start.sh)는 AD를 준비한 뒤 워커의 예약 작업이나 [초기화 Job](../grouper/mounts/scripts/initialize.gsh)에서 식별자 초기화가 성공할 때까지 기다립니다. Keycloak은 이 값을 생성하거나 AD에 쓰지 않습니다.
2. **LDAP 조회 범위를 확인합니다.** [LDAP 설정](mounts/realms/world/federation.yaml)에서 `DIRECTORY.POC.TEST`는 `svc_keycloak` 계정으로 LDAPS에 연결합니다. `OU=World` 아래의 `OU=Users`와 `OU=Groups`에 직접 속한 개체만 조회합니다. 사용자 필터 `customUserSearchFilter`와 그룹 필터 `groups.ldap.filter`는 모두 `(mS-DS-ConsistencyGuid=*)`입니다. 값이 있는데도 조회되지 않으면 [속성 읽기 권한](../docs/ad-delegation.md)을 점검하세요.
3. **관리자 API에서 사용자를 대조합니다.** `/admin/realms/world/users?username=minji.kim&exact=true`로 내부 `id`를 찾고 `/admin/realms/world/users/{id}`에서 `LDAP_ID`와 `mS-DS-ConsistencyGuid`를 확인합니다. 두 값 모두 [AD 프로필](../docs/domain.md#동료의-sid와-guid)의 Consistency GUID와 같아야 합니다.
4. **앱 역할을 확인합니다.** 김민지가 `/ldap/Employee`에 속하면 [그룹 설정](mounts/realms/world/groups.yaml)에 따라 Backstage와 Grouper의 `signin` 역할을 받습니다. VPN 로그인에는 `/ldap/Portal-VPN` 그룹 가입도 필요합니다. [승인자 지정](../portal/config/permissions.yaml)과 [앱 로그인 허용](README.md#앱-로그인-권한-변경)은 따로 확인합니다.

| 연동 설정 | 적용한 값과 이유 |
| --- | --- |
| 공급자 | `vendor=ad`, `editMode=READ_ONLY`, `importEnabled=true`, `syncRegistrations=false`, `cachePolicy=NO_CACHE`입니다. |
| 사용자 조회 | 로그인 이름으로 `sAMAccountName`을, RDN으로 `cn`을 씁니다. 사용자 식별자는 **`uuidLDAPAttribute=mS-DS-ConsistencyGuid`**로 설정합니다. |
| 사용자 속성 매퍼 | `ldap.attribute`와 `user.model.attribute`를 모두 `mS-DS-ConsistencyGuid`로 지정합니다. AD에 저장된 16바이트를 Keycloak에서 UUID 문자열로 읽습니다. `read.only`, `always.read.value.from.ldap`, `is.binary.attribute`를 모두 켜고 `binary.attribute.decoder=uuid`로 지정합니다. [기본 바이너리 매퍼](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/mappers/UserAttributeLDAPStorageMapper.java#L84-L93)는 이 프로필 값을 로컬 사용자 속성 테이블에 복제하지 않습니다. |
| 그룹 매퍼 | `READ_ONLY` 모드에서는 그룹을 모두 `/ldap` 바로 아래에 둡니다. `LOAD_GROUPS_BY_MEMBER_ATTRIBUTE`로 그룹의 `member`에 현재 사용자의 DN이 있는지 확인합니다. |

## 사용자와 그룹의 이름을 바꿀 때

**AD 로그인 이름을 바꾸기 전에** Keycloak의 내부 사용자 `id`와 `LDAP_ID`를 기록하세요. 이 환경에서는 메일 주소로 로그인해도 Keycloak이 AD에서 가져온 `username`으로 Kerberos 인증을 요청합니다. 메일 주소는 그대로 두고 `sAMAccountName`만 바꿔도 인증에는 새 로그인 이름이 필요합니다.

1. 이름을 바꾸면 먼저 `/admin/realms/world/users/{id}`에서 기존 사용자를 조회합니다. 이 조회를 마칠 때까지 전체 동기화와 새 이름 검색은 미뤄 두세요. 이 이미지의 LDAP 공급자는 `LDAP_ID`로 사용자를 확인한 뒤 Keycloak의 `username`을 현재 `sAMAccountName`으로 갱신합니다.
2. `LDAP_ID`와 `mS-DS-ConsistencyGuid`가 변경 전의 Consistency GUID와 같은지 확인합니다. 이전 이름으로 검색하면 결과가 없고 새 이름으로 검색하면 기존 `id`가 보여야 합니다. 다른 Keycloak 계정이 이미 새 이름을 쓰고 있다면 갱신을 중단합니다. 두 계정의 `LDAP_ID`와 AD 원본을 대조한 뒤 충돌을 해결하세요.
3. 새 브라우저 프로필에서 메일 주소로 로그인하고 새 ID 토큰을 확인합니다. `sub`는 그대로이고 `preferred_username`은 새 로그인 이름이어야 합니다.

실습용 [직원 명단](../docs/domain.md#시작-전에-확인할-사항)에는 로그인 ID가 고정돼 있습니다. 이름 변경을 시험하려면 아래의 임시 계정 검사를 사용하세요. [Backstage](../backstage/mounts/app-config.integrations.yaml)는 이메일로 사용자를 직원 카탈로그에 연결하고 [Kubernetes API 서버](../k8s/config/authentication.yaml)는 `preferred_username`으로 사용자를 구분합니다. 실제 이관 때는 카탈로그와 역할 바인딩도 점검해야 합니다.

**AD 그룹의 `cn`을 바꿔도** 그룹 GUID가 같으면 Keycloak은 기존 그룹의 이름을 갱신합니다. 기존 역할도 그대로 유지됩니다. 같은 이름이 다른 GUID에 이미 연결돼 있으면 매퍼가 변경을 거절합니다.

- [설정 적용](mounts/reconcile.sh) 단계에서 Kerberos 설정을 확정하고 LDAP 전체 동기화를 요청합니다. [그룹 동기화](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/LDAPStorageProviderFactory.java#L632-L685)가 끝나면 설정 CLI가 앱 역할을 연결합니다.
- [역할 배포](https://github.com/adorsys/keycloak-config-cli/blob/v6.6.0/src/main/java/de/adorsys/keycloak/config/service/GroupImportService.java#L252-L286)에는 그룹 이름을 사용합니다. `Employee`, `KC Realm Admin`, `Portal-*` 이름을 바꾸기 전에 AD와 설정에서 각 이름이 어느 GUID에 대응하는지 확인하세요. 앱 그룹은 [권한 원장](../portal/config/permissions.yaml)과 AD 위임도 함께 검토합니다. Grouper는 등록된 이름과 GUID가 일치할 때만 멤버십을 씁니다.
- **이 Keycloak DB에서는 `world` realm만 해당 AD 그룹을 가져옵니다.** 그룹 ID는 DB 전체에서 고유해야 합니다. 같은 그룹을 다른 realm에도 연결하려면 별도 DB를 사용하거나 realm별 그룹 ID와 원본 GUID를 분리해야 합니다.

## 앱에서 받는 토큰

`world`에 새 OIDC 클라이언트를 등록할 때 [`defaultClientScopes`와 `optionalClientScopes`를 모두 생략하면](README.md#새-앱을-연결할-때) [기본 범위](mounts/realms/world/realm.yaml)의 `subject-from-ConsistencyGuid`를 상속합니다. [직접 등록한 앱](mounts/realms/world/clients/)과 [권한 원장에서 만든 앱](mounts/realms/world/application.yaml) 모두 AD 사용자의 `sub`로 `mS-DS-ConsistencyGuid`를 받습니다. 앱에서 별도 범위를 요청할 필요가 없습니다.

기본 범위를 바꿔도 기존 클라이언트의 설정은 바뀌지 않습니다. 기존 앱은 관리 콘솔의 **Clients → 해당 앱 → Client scopes**에서 `basic`과 `subject-from-ConsistencyGuid`가 모두 **Default**인지 확인하세요. 내장 관리 콘솔과 계정 콘솔은 기존 설정을 유지합니다. 여러 앱이 같은 식별자를 받으므로 외부 서비스에 연결하기 전에 서비스 간에 계정을 연결해도 되는지 확인하세요.

- `basic`의 [기본 Subject 매퍼](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/oidc/mappers/SubMapper.java#L77-L87)는 액세스 토큰과 인트로스펙션 응답에 내부 ID를 넣습니다. [우선순위](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/ProtocolMapperUtils.java#L85-L100)가 `-10`인 기본 매퍼가 먼저 실행되고 사용자 속성 매퍼(`0`)가 이어서 [`sub`를 갱신](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/oidc/mappers/OIDCAttributeMapperHelper.java#L107-L109)합니다. 같은 클라이언트에 다른 `sub` 매퍼나 Pairwise Subject 매퍼를 추가하지 마세요.
- `oidc-usermodel-attribute-mapper`는 `mS-DS-ConsistencyGuid`를 문자열 하나로 전달합니다. 사용자 세션이 있는 인증 코드 흐름에서는 ID 토큰과 액세스 토큰, UserInfo, 인트로스펙션 응답과 경량 액세스 토큰에 이 매퍼가 적용됩니다. [세션 없는 토큰](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/oidc/TokenManager.java#L317-L344)은 내부 사용자 ID에 의존하는지 별도로 검증해야 합니다.
- 로컬 사용자와 서비스 계정은 `mS-DS-ConsistencyGuid`가 없어 기본 주체를 유지합니다. [속성 조회 로직](https://github.com/keycloak/keycloak/blob/26.8.4/server-spi-private/src/main/java/org/keycloak/models/utils/KeycloakModelUtils.java#L776-L796)은 사용자에게 값이 없으면 그룹에서도 찾습니다. **그룹 속성에는 `mS-DS-ConsistencyGuid`를 지정하지 마세요.**

### Grouper에서 토큰 상태를 조회할 때

`sub`는 누가 로그인했는지, 액세스 토큰의 `aud`는 어느 서비스가 토큰을 받을 수 있는지 나타냅니다. Grouper가 Keycloak 26.8.4에 토큰 상태를 조회하면 Keycloak은 `aud`에 `grouper`가 있는지 확인합니다. `grouper`가 없으면 토큰이 만료되기 전이라도 `active: false`를 반환합니다. 이때 `INTROSPECT_TOKEN_ERROR` 이벤트에서 수신 대상이 일치하는지 확인합니다.

일반 화면에 로그인할 때는 API 범위가 필요 없습니다. [OIDC 검사](../test/oidc.ts)는 Grouper가 직접 상태를 조회할 토큰을 받기 위해 `openid email grouper-ws`를 요청합니다. Backstage는 [토큰 교환](../backstage/image/src/plugins/grouper-backend/src/index.ts) 때 `grouper-ws`를 요청합니다. [이 범위를 요청할 수 있는 클라이언트](mounts/realms/world/api-scopes.yaml)는 `grouper`와 `backstage`입니다. 클라이언트가 이 범위를 요청한 경우에만 매퍼가 액세스 토큰의 수신 대상에 `grouper`를 추가합니다.

## 기존 앱을 전환하기 전에

1. 기존 앱의 `(iss, sub)`, Keycloak 사용자의 `id`와 `LDAP_ID`, AD Consistency GUID를 일대일로 연결한 대응표를 만듭니다. 이관된 계정에서는 AD의 `objectGUID`와 Consistency GUID가 다를 수 있습니다. 이메일이 같다는 이유만으로 계정을 합치지 마세요.
2. 앱 로그인과 자동 가입을 잠시 중지하고 매핑을 백업합니다. 이전 `LDAP_ID`가 `objectGUID`였거나 그룹을 이름으로 만들었다면 별도 환경에서 계정과 그룹이 다시 연결되는지, 역할과 인증 수단이 보존되는지 확인합니다. 이 설정을 적용해도 기존 레코드는 자동으로 이관되지 않습니다.
3. 앱의 기존 사용자 레코드에 새 `(iss, sub)`를 연결합니다. 기존 세션과 오프라인 세션을 정리하고 이미 발급된 토큰의 만료 시간을 확인합니다. 대표 계정으로 로그인과 토큰 재발급을 시험하고 문서 소유권이 유지되는지 확인한 뒤 서비스를 엽니다. 실패하면 로그인을 계속 차단한 채 기존 매핑과 Keycloak 설정을 함께 복구합니다.

### GUID 누락과 중복에 대응하기

**검색 필터만으로는 세션이 회수되지 않습니다.** `NO_CACHE`를 사용해도 이미 발급된 JWT와 앱의 세션은 남을 수 있습니다. 퇴사 등으로 모든 접근 권한을 회수할 때는 AD 계정을 중지하고 Keycloak과 각 앱의 세션을 종료합니다. 특정 앱의 권한만 회수할 때는 해당 그룹에서 직원을 제외하고 그 앱에 남아 있는 세션을 확인합니다.

- **값이 없어졌을 때**는 해당 계정의 로그인을 중지하고 [변경 기록](../docs/ad-delegation.md#windows에서-변경과-삭제-감시하기)을 확인합니다. 예약 작업이 빈 값을 다시 채울 수 있으므로 이관 식별자가 사라졌다면 작업을 멈추고 원본을 대조하세요. 기존 키로 다시 조회했을 때 [LDAP 검증](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/LDAPStorageProvider.java#L197-L204)이 사용자를 찾지 못하면 [기본 설정](https://github.com/keycloak/keycloak/blob/26.8.4/model/storage/src/main/java/org/keycloak/storage/UserStorageProviderModel.java#L128-L138)에 따라 [로컬 사용자 레코드도 삭제될 수 있습니다](https://github.com/keycloak/keycloak/blob/26.8.4/model/storage-private/src/main/java/org/keycloak/storage/UserStorageManager.java#L166-L197). GUID를 지워 계정을 중지하지 마세요.
- **여러 개체에서 같은 GUID가 조회되면** 로그인을 중지하고 이관 기록과 양쪽 OU를 대조합니다. AD는 여러 개체에 같은 값을 저장할 수 있습니다. 이 저장소의 패치를 적용한 Keycloak은 같은 UUID로 사용자가 여러 명 조회되면 연결을 거절합니다. 다른 DN의 사용자를 기존 `LDAP_ID`에 다시 연결할 때도 일치하는 사용자가 한 명뿐인지 확인합니다. 그룹 전체를 동기화할 때도 GUID가 중복된 그룹은 가져오지 않습니다. 신규 개체를 포함해 모든 사용자와 그룹 사이에 중복이 있는지는 [Grouper 식별자 초기화 작업](../docs/ad-identity.md)이 검사합니다.

## SAML 서비스에 같은 식별자 전달하기

서비스 공급자(SP)와 NameID 형식에 합의한 뒤 SAML 클라이언트에 아래 항목을 추가합니다. 예시에서는 `unspecified` 형식을 사용합니다. [클라이언트 설정](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/saml/SamlClient.java#L74-L106)에서 이 형식의 키는 `username`입니다. 실제 값은 [NameID 매퍼](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/saml/mappers/UserAttributeNameIdMapper.java)에서 정합니다.

```yaml
attributes:
  saml_name_id_format: username
  saml_force_name_id_format: 'true'
protocolMappers:
  - name: mS-DS-ConsistencyGuid
    protocol: saml
    protocolMapper: saml-user-attribute-nameid-mapper
    config:
      user.attribute: mS-DS-ConsistencyGuid
      mapper.nameid.format: urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified
```

실제 서비스에 연결할 때는 다음 순서로 검증합니다.

1. SP에서 로그인을 시작합니다. 응답을 받을 주소(ACS)와 SP의 Entity ID가 Keycloak에 등록한 값과 일치해야 합니다.
2. 신뢰하는 발급자의 인증서로 응답과 Assertion의 서명을 확인합니다. 발급자, 대상, 수신 주소, 요청 ID와 유효 기간도 대조합니다.
3. 검증을 통과한 응답의 `Assertion/Subject/NameID`를 같은 직원의 Consistency GUID 및 OIDC `sub`와 비교합니다. SP가 다른 형식을 요구하면 클라이언트 설정과 매퍼 URI를 함께 바꿉니다.

일회용 SP로 Alice의 브라우저 로그인을 시험했을 때 ACS가 받은 응답과 Assertion의 RSA-SHA256 서명은 `world`의 인증서로 검증했습니다. 이때 `unspecified` 형식의 NameID는 AD의 Consistency GUID, Keycloak의 `LDAP_ID` 및 `mS-DS-ConsistencyGuid`와 일치했습니다.

저장소의 자동 검사는 관리자 API가 생성한 SAML 응답 예시를 확인합니다. 저장소에는 상시 실행하는 SP가 없으므로 외부 서비스 로그인은 별도로 확인해야 합니다.

## Keycloak을 업그레이드할 때

### 바이너리 속성 매퍼만 설정해도 될까

**Keycloak 26.8.4에서 프로필에 Consistency GUID만 표시한다면 가능합니다.** LDAP 공급자의 **UUID LDAP attribute**를 `objectGUID`로 두고 `mS-DS-ConsistencyGuid` 매퍼에서 **Is Binary Attribute**를 켠 뒤 **Decode Binary Attribute As**를 `uuid`로 지정합니다. 이때 Keycloak은 여전히 `objectGUID`로 기존 계정을 찾습니다.

LDAP 공급자의 연결 키까지 바꾸면 결과가 달라집니다. 두 옵션을 유지하고 같은 16바이트를 [속성 매퍼](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/mappers/UserAttributeLDAPStorageMapper.java#L410-L426)에 넘겨 비교했습니다.

| LDAP 공급자의 연결 키 | 프로필의 Consistency GUID | Keycloak이 다시 조회할 때 쓰는 `LDAP_ID` |
| --- | --- | --- |
| 기본 모듈의 `objectGUID` | UUID | AD의 Object GUID |
| 기본 모듈의 `mS-DS-ConsistencyGuid` | Base64 문자열 | `[B@…` 형태의 자바 배열 문자열. 같은 값도 다시 읽으면 달라질 수 있습니다. |
| 패치한 모듈의 `mS-DS-ConsistencyGuid` | UUID | 프로필과 같은 Consistency GUID |

[LDAPConfig](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/LDAPConfig.java#L171-L187)는 연결 키가 `objectGUID`일 때만 AD GUID 형식을 선택합니다. 이 조건을 [프로필 값 변환](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/idm/store/ldap/LDAPUtil.java#L261-L277), [내부 키 읽기](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/idm/store/ldap/LDAPOperationManager.java#L783-L794), [바이너리 검색 필터 생성](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/idm/store/ldap/LDAPOperationManager.java#L418-L437)에 모두 사용합니다.

### 버전을 올릴 때 다시 확인할 패치

[이미지 빌드](image/Dockerfile) 단계에서 버전과 체크섬을 고정한 공식 소스에 [패치](image/ldap/consistency-guid.patch)를 적용합니다. 기존 LDAP 모듈의 클래스 다섯 개를 다시 컴파일한 뒤 `kc.sh build`를 실행합니다. 별도 LDAP SPI는 설치하지 않습니다.

| 클래스 | 패치를 빼기 전에 확인할 동작 |
| --- | --- |
| `LDAPConfig` | 프로필 값 변환, 내부 키 읽기, 검색 필터 생성 시 Consistency GUID를 같은 UUID로 읽고 바이너리로 검색합니다. |
| `LDAPUtil` | 16바이트가 아닌 GUID를 거절합니다. 실습용 AD에서는 Consistency GUID의 길이를 제한하지 않습니다. 기본 변환 함수는 17번째 바이트를 버려 다른 두 값을 같은 UUID로 읽을 수 있습니다. |
| `LDAPStorageProvider` | `sAMAccountName`을 바꾸고 기존 이메일로 로그인해도 다음 전체 동기화를 기다리지 않고 새 이름으로 Kerberos 인증을 받습니다. GUID 검색 결과가 여러 건이면 첫 번째 계정을 임의로 선택하지 않습니다. |
| `LDAPStorageProviderFactory` | 전체·증분 동기화에서도 같은 GUID의 DN이 바뀌면 계정을 다시 확인합니다. 로그인할 때와 동기화 작업으로 사용자를 갱신할 때는 서로 다른 코드가 실행됩니다. |
| `GroupLDAPStorageMapper` | [기본 매퍼](https://github.com/keycloak/keycloak/blob/26.8.4/federation/ldap/src/main/java/org/keycloak/storage/ldap/mappers/membership/group/GroupLDAPStorageMapper.java#L355-L407)는 이름으로 그룹을 찾습니다. AD 그룹의 이름이 바뀌어도 기존 역할은 유지하고 같은 이름으로 새로 만든 그룹에는 역할을 넘기지 않아야 합니다. 패치는 `/ldap` 아래에서 `cn`을 이름으로 쓰는 읽기 전용 평면 그룹에만 적용합니다. |

버전을 올릴 때는 이미지 다이제스트를 갱신하고 소스 체크섬도 해당 버전에 맞춥니다. 공식 구현에 같은 기능이 추가됐다면 [GUID 변환 검사](image/ldap/CheckAdGuid.java)와 [사용자·그룹 충돌 검사](image/ldap/CheckAdGroups.java)를 실행하고 실제 LDAP에 연결해 해당 패치가 여전히 필요한지 확인합니다.

## 저장소에서 검증하기

[통합 검사 환경](../docs/testing.md)을 준비하고 기본 명단으로 `./start.sh backstage`를 실행합니다. 아래 검사는 저장소 루트에서 한 번에 하나씩 실행하세요.

| 명령 | 확인할 내용 |
| --- | --- |
| `./test/directory.sh` | 직원과 외주 인력의 프로필과 권한을 확인합니다. AD 원본 바이트에서 변환한 사용자·그룹 GUID를 Keycloak과 Grouper의 값과 대조합니다. |
| `python3 -B test/immutable-directory.py --demo` | 비활성 임시 사용자와 배포 그룹을 만듭니다. 초기화 전에는 검색 결과에서 제외되는지, 작업을 처음 실행했을 때 원본 값이 복사되는지 확인합니다. 이름을 바꾼 뒤 첫 조회에서 새 로그인 이름이 보이는지, 사용자·그룹 ID와 예시 토큰의 `sub`가 그대로인지, 다음 실행의 변경 건수가 0건인지 검사합니다. 전용 실습 환경에서만 실행하고 검사가 진행되는 약 2~3분 동안은 다른 AD 변경을 중단하세요. |
| `node test/oidc.ts` | 실제 브라우저 로그인, 서명된 ID·액세스 토큰, UserInfo와 인트로스펙션 응답을 확인합니다. 토큰 갱신 후에도 `sub`가 같은지, 로그아웃 후에는 토큰이 비활성으로 표시되는지 검사합니다. |
| `node test/ad-profile-ws.ts` | Backstage에서 Grouper용 토큰으로 교환하기 전후의 주체를 비교하고 Web Services의 프로필을 확인합니다. |
| `python3 -B test/keycloak-subject.py` | 범위를 지정하지 않은 임시 클라이언트에서 AD 사용자의 `sub`와 로컬 사용자·서비스 계정의 기본 ID를 대조합니다. 경량 액세스 토큰과 SAML NameID도 확인합니다. |
