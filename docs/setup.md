# 실행 환경과 설정

플랫폼별 실행 환경과 첫 구동 절차는 [프로젝트 README](../README.md#빠른-실행)에 있다. `*.localhost`가 루프백으로 해석되지 않으면 hosts 파일에
다음 주소를 추가한다.

```text
127.0.0.1 grouper.poc.localhost sso.poc.localhost sso-admin.poc.localhost mail.poc.localhost
127.0.0.1 scim.poc.localhost backstage.poc.localhost headlamp.poc.localhost aspire.poc.localhost
127.0.0.1 httpbun.poc.localhost load.poc.localhost app.poc.localhost
```

macOS에서 처음에는 `podman machine init`으로 Podman 머신을 만들고 `podman machine start`로 기동한다.
스크립트는 기본으로 `docker` 실행 파일을 호출한다. `podman` 명령을 쓰려면 `export CONTAINER_ENGINE=podman`을 설정한다.
이 경우 아래 문서의 `docker compose` 명령도 `podman compose`로 실행한다.

## 서비스 묶음

지금은 Compose가 컨테이너를 실행하고 kcp가 Kubernetes API를 제공한다. [Kubernetes로 옮길 때](kubernetes.md)에는 서비스 이름과 초기화 순서를 기준으로 매니페스트를 나눈다.

`./start.sh`는 기본 서비스만 시작한다. 이미 실행 중인 서비스는 그대로 두고 필요한 묶음을 추가한다. 예를 들어 `./start.sh sso limits`는 로그인과 요청 한도 실험에 필요한 서비스를 함께 띄운다.

| 명령 | 실행 범위 |
| --- | --- |
| `./start.sh toolbox` | Toolbox 단독 실행. SSH만 준비하며 kcp나 AD가 없어도 된다. |
| `./start.sh` 또는 `./start.sh core` | Toolbox, kcp, extension, Envoy Gateway, HTTPbun |
| `./start.sh ad` | 기본 서비스와 Samba AD, 사용자와 그룹 등록 |
| `./start.sh limits` | 기본 서비스와 Valkey, RLS, mock-metrics |
| `./start.sh sso` | AD, PostgreSQL, Mailpit을 먼저 준비한 뒤 Keycloak과 로그인 전용 mock IdP 시작 |
| `./start.sh dashboards` | SSO와 Headlamp, Aspire |
| `./start.sh gateway-tests` | `dashboards`와 `limits`를 함께 실행해 게이트웨이 테스트 준비 |
| `./start.sh grouper` | SSO와 Grouper UI·API, Grouper 데몬, SCIM 서버와 UI, relay |
| `./start.sh backstage` | `grouper`와 Backstage |
| `./start.sh all` | 모든 데모. 별도 테스트 컨테이너는 테스트할 때만 실행 |

`./stop.sh limits`는 Valkey, RLS, mock-metrics만 종료한다. 요청 한도를 적용하는 앱과 부하 테스트 경로는 RLS가 없으면 503을 반환한다. HTTPbun과 SSO, Grouper에는 RLS가 필요 없다.
`./stop.sh dashboards`, `./stop.sh backstage`, `./stop.sh grouper`는 SSO를 남긴다. Grouper를 내리면 Backstage도 종료한다.
`./stop.sh sso`는 SSO를 쓰는 서비스와 DB를 함께 내리고 AD를 남긴다. `./stop.sh ad`는 AD도 내린다. `./stop.sh`는 기본 서비스만 남기고 `docker compose down`은 전체를 종료한다.

## 초기화와 재실행

[초기화 명령](../init-local.sh)은 Toolbox와 kcp를 시작하고 인증서와 자격 증명을 준비한 뒤 kcp 리소스를 다시 적용한다. Toolbox만 재시작하면 이 작업을 실행하지 않는다.
시작 스크립트는 `toolbox` 단독 실행을 제외하고 매번 이 명령을 먼저 호출한다. 실패한 단계는 로그에 대괄호로 표시된다. 같은 명령을 다시 실행하면 빠진 설정과 계정을 보완한다. 예를 들어 Keycloak 설정을 적용하다 멈췄다면 `./start.sh sso`를 다시 실행한다. 기존 볼륨은 유지한다.

[도메인 초기화](../ad/mounts/ad.sh)는 보안 정책, UPN 접미사와 OU를 구성한다. LDAPS가 준비되면 Toolbox가 DC의 공개 CA를 받아 [디렉터리 초기화](../bootstrap/directory.py)를 실행한다. 사용자와 서비스 계정은 첫 등록 시에만 암호를 설정한다. 기존 계정의 프로필과 소속은 명단을 다시 읽어 반영한다. [서비스 접근 설정](../ad/mounts/service-access.sh)은 DC에서 Grouper의 읽기 권한을 설정하고 Keycloak용 keytab을 내보낸다.

Toolbox는 명단에 따라 등록한 조직 그룹 멤버십을 `poc_state` 볼륨에 기록한다. 직원이 팀을 옮기면 기록에 있는 이전 멤버십을 회수한다. 마지막 직원이 옮겨도 그룹을 보존하고 수동으로 등록한 멤버십도 유지한다. 기존 설치를 처음 갱신할 때는 현재 명단과 일치하는 멤버십부터 관리한다. 그 전에 명단에서 빠진 멤버십은 관리자가 확인해 정리한다.

Toolbox의 [Wait4X 검사](../bootstrap/bin/poc-runtime)는 Gateway 공개 CA로 TLS를 검증한다. Keycloak 발급자 주소와 Grouper·SCIM UI의 로그인 리다이렉트, Backstage 준비 상태와 인증 전 API의 401 응답을 확인한다.

Keycloak의 `world` 설정을 적용하면 Grouper와 SCIM UI를 시작한다. Grouper가 로그인 요청을 받을 수 있으면 디렉터리와 데모 데이터를 차례로 등록한다.

## 이미지를 다시 빌드해야 하는 경우

Grouper, Backstage, Relay의 이미지 빌드 입력은 서비스별 `src/`에 둔다. 그대로 설치할 파일은 `src/rootfs/` 아래에 컨테이너의 절대 경로를 재현한다. 직접 마운트할 파일은 `mounts/`에 둔다. Keycloak처럼 배포 이미지에서 실행 파일을 가져오는 서비스는 별도 소스 디렉터리가 필요 없다.

Grouper의 `templates/`는 Toolbox가 SCIM 접속 설정과 시크릿을 조합할 때만 읽는다. Backstage는 시작할 때 이미지의 API 명세와 마운트한 카탈로그를 합쳐 `/tmp/apis.yaml`을 생성한다.

명단, AD·Grouper 초기화 코드와 신청서, Grouper 접속 설정, Keycloak realm, Backstage의 백엔드 설정과 카탈로그 항목, HTTPRoute는 실행할 때 읽기 전용으로 마운트한다.
변경 후 필요한 묶음을 다시 시작하면 기존 이미지를 재사용한다. 테스트 코드는 마운트하거나 호스트에서 컨테이너에 전달한다.
Codex Cloud에서는 [전용 실행 스크립트](poc-infra.md#codex-cloud)가 이 파일들을 새 디렉터리에 복사한다.

## 회사 프록시 뒤에서 이미지 빌드

HTTPS를 검사하는 회사 프록시에서 빌드할 때는 시스템 CA와 회사 CA가 모두 들어 있는 PEM 번들을 준비한다.
시스템 번들에 회사 CA가 이미 있다면 그 파일을 `ca-bundle.pem`으로 사용한다. 별도 인증서를 받았다면 아래처럼 합친다.

```sh
export BUILD_CA_DIR="$(mktemp -d)"
{
  cat /absolute/path/to/system-ca-bundle.pem
  printf '\n'
  cat /absolute/path/to/company-root-ca.pem
} >"$BUILD_CA_DIR/ca-bundle.pem"
export CODEX_BUILD_CA="$BUILD_CA_DIR/ca-bundle.pem"
export COMPOSE_FILE=compose.yaml:compose.build-ca.yaml
./start.sh all
```

공개 CA 인증서 번들에는 개인 키를 넣지 않는다. BuildKit은 빌드할 때만 `build_ca` secret을 마운트한다. 이 파일은 RPM·npm 등 패키지 설치에만 쓰고 최종 이미지에는 기본 CA 번들이 남는다. CA 파일만 바꾸면 빌드 캐시가 자동으로 갱신되지 않는다. 필요한 서비스에 `docker compose build --no-cache 서비스명`을 실행한다.
기본 이미지 pull이나 Dockerfile의 HTTPS `ADD`도 프록시를 거친다면 Docker·BuildKit 또는 Podman 머신의 신뢰 저장소에도 회사 CA를 등록한다.

## 로컬 계정과 TLS

호스트의 `.local/`에는 `keycloak-admin`, `samba-admin`, `demo-accounts`를 저장한다. 서비스 자격 증명과 30일 Gateway 인증서는 Compose 볼륨에 저장한다.
테스트 브라우저에 가져올 공개 인증서가 필요하면 아래 첫 번째 명령을 파일로 리디렉션한다. curl에서는 Toolbox에서 읽어 바로 검증할 수 있다.

```sh
docker compose exec -T toolbox poc-runtime gateway-ca
curl --cacert <(docker compose exec -T toolbox poc-runtime gateway-ca) \
  https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration
cat .local/demo-accounts
```

Envoy Gateway가 웹 서비스의 `127.0.0.1:8443`을 담당한다. [kcp와 관리 포트](poc-infra.md#네트워크와-설정-파일)도 루프백에만 공개한다. `docker compose down`으로 종료한 뒤 `./start.sh all`로 다시 실행할 수 있다.
서비스를 생성하거나 다시 만들 때는 시작 스크립트로 Toolbox의 런타임 설정을 전달한다. AD와 PostgreSQL 볼륨을 백업할 때는
`poc_state` 볼륨도 함께 보관한다. Toolbox 볼륨 방식으로 처음 전환할 때는 새 PoC 상태를 사용한다.

## Keycloak과 PostgreSQL

PostgreSQL이 준비되면 [초기화 SQL](../postgres/mounts/init-db.sql)이 서비스별 역할과 DB, 스키마를 만든다. Keycloak과 Grouper, SCIM UI는 JDBC의 `currentSchema`로, SCIM 서버는 pgx의 `search_path`로 스키마를 선택한다. Backstage는 `pluginDivisionMode: schema`로 플러그인마다 별도 스키마를 사용한다.
Grouper를 시작할 때는 [SCIM 초기화](../postgres/mounts/scim/init.sql)가 새 스키마의 마이그레이션을 한 트랜잭션으로 적용하고 두 워크스페이스를 확인한다.
기존 DB가 있어도 같은 명령으로 다시 실행할 수 있다.

`[database]` 단계에서 `/opt/poc/init-db.sql: No such file or directory`가 나오면 저장소 루트에서 호스트와 컨테이너의 파일을 비교한다.

```sh
ls -l "${POC_CONFIG_ROOT:-.}/postgres/mounts/init-db.sql"
podman compose exec -T postgres ls -l /opt/poc
podman inspect --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}' "$(podman compose ps -q postgres)"
```

`postgres/mounts/`가 `/opt/poc`에 연결돼 있어야 한다. macOS에서는 Podman 머신에서도 원본 디렉터리를 읽을 수 있어야 한다. 경로를 바로잡은 뒤 같은 `./start.sh` 명령을 다시 실행한다. DB 볼륨을 삭제할 필요는 없다.

PostgreSQL 연결 시도는 2초로 제한한다. 연결 풀은 55초 이상 사용하지 않은 연결을 다음 정리 주기에 닫는다. Keycloak은 55초마다 확인하므로 유휴 상태가 된 시점에 따라 연결이 약 110초까지 남을 수 있다. SCIM 서버 0.2.4는 풀의 유휴 시간을 30분으로 고정하므로 이 서버의 연결 URL에만 `idle_session_timeout=55s`를 지정한다.

Keycloak의 기본 호스트는 `sso-admin.poc.localhost`다. `world` realm의 Frontend URL은 `https://sso.poc.localhost:8443`로
지정한다. 각 realm의 로그인 화면, 쿠키 검사 iframe, OIDC issuer가 같은 호스트를 사용한다.
유효한 SSO 세션이 없는 사용자는 `world` 로그인 화면에서 사용자명 또는 이메일을 제출한 뒤 다음 화면에서 AD 비밀번호를 입력한다.

**데모 계정으로 로그인**을 선택하면 `sso.poc.localhost:8443/mockidp/authorize`에서 Alice, Bob 또는 윤서진을 고를 수 있다.
누구든 Alice의 신청 권한이나 Bob의 승인 권한을 사용할 수 있으므로 게이트웨이는 루프백에 바인드한다.
윤서진은 외주 계정으로 `world` 계정 콘솔에는 접근할 수 있고 Grouper에서는 403을 받는다.
첫 로그인에서는 Keycloak이 `trusted-idp-first-login` 흐름에서 AD 계정을 연결한다. 이후에는 같은 공급자의 `sub`로 연결된 계정을 찾는다.
공개 포트에서는 계정 선택 화면과 세 계정의 선택 경로만 제공한다. Keycloak은 Compose 내부 전용 TLS 리스너 8443에서 코드를 교환하고 서명 키를 조회한다.

새 DB에서는 Keycloak이 `master`와 초기 관리자 계정을 만든다. `sso`를 시작할 때마다 keycloak-config-cli로 두 realm의 YAML을 적용한다.
콘솔에서 관리 대상 값을 바꿔도 다음 실행에서 YAML 값으로 복원된다. 실행 중 바로 적용하려면 다음 명령을 실행한다.

```sh
docker compose exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh
```

Keycloak은 `/run/configmaps/keycloak/realms`에서 설정을 읽는다. Keycloak, Grouper, Backstage, SCIM UI는
`/run/configmaps/trust`에서 신뢰할 CA 인증서를 읽는다.
[master 설정](../keycloak/mounts/realms/master/realm.yaml) · [world 설정](../keycloak/mounts/realms/world/realm.yaml) ·
[데모 IdP](../keycloak/mounts/realms/world/idp-demo.yaml) · [클라이언트별 설정](../keycloak/mounts/realms/world/clients) · [그룹과 역할 매핑](../keycloak/mounts/realms/world/groups.yaml)

Grouper OIDC 클라이언트의 secret은 Toolbox가 생성한다. Keycloak은 파일 Vault의
`${vault.grouper-oidc}` 참조를 `/run/secrets/vault/world_grouper-oidc`에서 해석한다. Grouper는 같은 값을
`/run/secrets/grouper-oidc`에서 읽는다. 호스트의 `.local` 디렉터리는 소유자만 접근할 수 있다.
Toolbox는 LDAPS로 `svc_keycloak` 계정을 생성한다.
Keycloak은 `${vault.keycloak-ldap}` 참조로 같은 값을 읽는다.

`world`의 AD 그룹은 `/ldap` 아래에 동기화된다. 예를 들어 인사 부서 그룹의 경로는 `/ldap/department-People`이다. Keycloak 로컬 그룹은 이 경로 밖에 만든다.

AD 공급자를 만들면 Keycloak은 기본 Kerberos principal 속성으로 `userPrincipalName`을 지정한다. 이 PoC에서 UPN 접미사 `example.org`와
Kerberos realm `DIRECTORY.POC.TEST`는 다르다. 첫 단계에서 `world`와 AD 공급자를 만든다. 다음 단계에서 realm 설정과 클라이언트,
그룹 역할을 적용한다. 마지막에 같은 AD 설정을 다시 적용해 이 속성을 비우면 Keycloak이 `sAMAccountName@DIRECTORY.POC.TEST`로
비밀번호를 검증한다. [AD federation과 Kerberos 설정](../keycloak/mounts/realms/world/federation.yaml)

Keycloak과 Grouper는 같은 PostgreSQL 인스턴스에서 각자의 데이터베이스를 사용하며 각각 `svc_keycloak`, `svc_grouper` 역할로 연결한다.

Grouper의 Hibernate와 기본 DB 로더는 JVM 안에서 HikariCP DataSource를 공유한다. 웹과 워커는 각각 최대 32개까지 연결한다.
`GROUPER_DATABASE_CONNECTION_POOL_SIZE`로 상한을 조절한다. 별도로 실행하는 GSH도 자체 풀을 사용하므로 DB 연결 수를 산정할 때 포함한다.
Grouper 7.10.1 로더는 기본적으로 c3p0 레지스트리에서 풀을 찾는다. `grouper/src/patches/loader-datasource.patch`가 기본 DB 연결을 HikariCP로 보낸다.
업그레이드 후 아래 명령으로 로더가 Hibernate와 같은 풀에서 연결을 빌리고 반납하는지 확인한다.

```sh
docker compose exec -T grouper-web tee /tmp/grouper-pool.gsh <test/grouper-pool.gsh >/dev/null
docker compose exec -T grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/grouper-pool.gsh
```

디렉터리·DB 서비스의 로캘은 `LANG=C`, `LC_CTYPE=C.UTF8`, `LC_COLLATE=C`로 설정하고 시간대는 `TZ=:/etc/localtime`을 따른다. PostgreSQL은 새
데이터 볼륨을 초기화할 때 UTF-8 인코딩과 이 문자 분류·정렬 기준을 적용한다. 기존 데이터베이스는 생성 당시의 로캘을 유지한다.

Keycloak 26.8.2에서 클라이언트 관리 API v2(`client-admin-api:v2`, 프리뷰), 외부 IdP 토큰 조회 API
v2(`identity-brokering-api:v2`), `stateless`를 활성화한다. Keycloak은 인증 세션, 액션 토큰 사용 기록, 로그인 실패 기록을 PostgreSQL에
저장한다. 사용자 계정 콘솔 v3(`account:v3`)는 기본 활성화된다.

## 인증과 네트워크

프로필·그룹 조회와 권한 신청을 재현하는 방법은 [통합 테스트](testing.md)에 있다.

- Grouper UI의 내장 pac4j 플러그인은 `grouper` 클라이언트 ID로 인증한다. 브라우저를 Keycloak의 `world` realm으로 보낸 뒤 콜백과 토큰 교환을 직접
  처리한다. 클라이언트는 Authorization Code 흐름, S256 PKCE, state, nonce를 사용한다. Keycloak이 S256을 강제한다. Grouper는 이메일 클레임을
  AD의 `mail`과 매칭한다. Keycloak은 `/ldap/Employee`에만 `grouper`의 `restricted-access` 역할을 부여한다.
  외주 계정은 `world` 계정 콘솔에 로그인할 수 있고, Grouper에 접근하면 Keycloak이 403을 반환한다.
- `world`의 Samba AD 연동은 읽기 전용이다. 사용자 조회에는 서버 인증서를 검증하는 LDAPS를 쓴다. 로그인 폼에서 받은 비밀번호는 Samba
  KDC(`DIRECTORY.POC.TEST`)에서 Kerberos로 검증한다. Keycloak은 `/run/configmaps/keycloak/krb5.conf`에서 KDC 주소를 읽고
  AD가 발급한 `/run/secrets/keytabs/keycloak.keytab`을 사용한다.
  브라우저는 로그인 폼이나 데모 계정 선택 화면을 사용한다. KDC의 88번 포트는 기본적으로 Docker 네트워크 내부에서만 접근한다.
- Keycloak은 Samba AD 공급자의 `trustEmail`을 켜서 AD의 `mail`을 검증된 주소로 가져온다. 로그인 사용자는 이 주소를 Keycloak에서 수정할 수 없다.
- AD 상태 검사는 LDAPS로 RootDSE의 기본 도메인을 확인한다. 서비스 계정을 만들기 전에도 실행할 수 있다.
  Toolbox가 사람 계정을 `OU=Users,OU=World`에, 서비스 계정 `svc_grouper`와 `svc_keycloak`을 `OU=Services,OU=World`에 생성한다.
  Grouper와 Keycloak은 각각 전용 계정으로 사용자 OU를 검색한다. Keycloak의 Kerberos 서비스 주체는 `svc_keycloak`에 등록한다.
- Samba 계정 `POC\admin`은 두 애플리케이션이 조회하는 사용자 OU에 둔다. `Domain Admins`, `Enterprise Admins`, `KC Realm Admin`,
  `Grouper Admin`에 가입하며 초기 비밀번호는 `.local/samba-admin`에 저장한다.
- Alice와 Bob 외에 직원 20명과 3개 부문, 6개 부서, 10개 팀을 생성한다. 직원은 각 수준의 그룹 하나에 직접 가입한다. [직원 명단](../ad/mounts/staff.psv)에 로그인
  ID와 이름, 소속, 직책이 있다. [외주 인력 5명](../ad/mounts/contractors.psv)은 `@xwf.example.org`를 UPN과 이메일에 사용한다.
  데모 사용자 28명의 AD 프로필은 직급을 `personalTitle`, 직군을 `businessCategory`, 부서를 `department`에 저장한다.
  `manager`는 직속 상사의 DN을 가리킨다. 상사의 `directReports`에서 직속 보고자를 조회할 수 있다. 조직 최상위인 Bob은 상사가 없다.
  Alice, Bob, 직원 20명과 외주 인력은 `.local/demo-accounts`에 기록된 데모 암호를 공유한다.
  Toolbox가 초기화할 때 사용자 OU에서 UPN이 정확히 `@example.org`로 끝나는 계정을 찾아 `Employee` 그룹의 멤버십을 갱신한다.
- `access:directoryLoader`는 30초마다 AD 그룹 OU에서 `division-*`, `department-*`, `team-*`, `Grouper Admin`을 조회한다.
  `LDAP_GROUP_LIST`가 `access:org`에 그룹을 만들고 AD의 `member`로 멤버십을 갱신한다. 이름에 Grouper 경로 구분자 `:`가 있는 그룹은 제외한다.
- Grouper 로컬 그룹 `etc:sysadmingroup`에는 `access:org:Grouper-Admin`을 멤버로 둔다. AD 관리자는 이 중첩 멤버십을 통해 wheel 권한을 받는다.
  VPN·회의실·운영비 등 신청 대상과 역할은 Grouper에서 관리한다.
- `sso.poc.localhost`는 `/realms/world`, `sso-admin.poc.localhost`는 `/admin` 및 `/realms/master`를 제공한다. 두 호스트에서 로그인 화면의
  정적 리소스도 읽을 수 있다. 관리자는 `master`에서 로그인해 `world`를 관리한다. 두 호스트 모두 같은 로컬 포트를 사용한다.
- `master`와 `world` 모두 사용자 이벤트와 관리자 이벤트를 PostgreSQL에 30일간 보관한다. 관리자 이벤트에는 변경 내용(Include representation)도 기록한다.
  관리 콘솔에서 **Events → Admin events**를 열어 확인한다.
- `world`에서 User-managed access와 Admin Permissions를 활성화한다. 프로필에 정의하지 않은 속성은 관리자만 쓸 수 있다. 계정 메일은
  `keycloak@example.org`에서 내부 SMTP 서버 `mail:1025`로 보낸다. Mailpit은 연결 시점부터 TLS와 발신자 인증을 요구한다.
  Keycloak은 `svc_keycloak`으로 `${vault.keycloak-smtp}`를 사용한다. Grouper는 `svc_grouper`로 자체 암호 파일을 읽는다.
  두 발신자는 설치 시 만든 Mailpit 인증서를 신뢰한다. SMTP 인증은 Mailpit 웹 UI와 별도로 적용된다.
  로컬 SMTP 인증서는 1,825일 동안 유효하다. 초기화할 때 남은 기간이 90일 이하면 계정과 암호를 유지하고 인증서와 키만 교체한다.
  기존 90일 인증서도 첫 초기화 때 교체된다. 이미 실행 중이던 환경은 `docker compose down` 후 `./start.sh all`로 새 인증서를 읽게 한다.
- Envoy Gateway의 [Grouper](../config/resource/grouper.yaml)와 [Keycloak](../config/resource/keycloak.yaml) HTTPRoute는 호스트와 경로에 따라 `grouper-web:8080`과 `keycloak:8080`으로 요청을 전달한다.
  Keycloak은 `gateway`에서 받은 전달 헤더만 신뢰한다. 내부 OIDC 클라이언트는 브라우저와 같은 HTTPS issuer를 사용한다.
  DB·Grouper ESB 웹훅과 프록시의 백엔드 연결은 Docker 내부에서 평문으로 통신한다.
- Grouper와 디렉터리 서비스는 읽기 전용 루트 파일시스템과 `/tmp`, `/run` tmpfs를 사용한다. Samba 디렉터리, keytab과 PostgreSQL 데이터는 이름 있는 볼륨에 보관한다.
  Grouper의 Tomcat 설정과 Keycloak의 서버 빌드는 이미지를 만들 때 준비한다.
- `docker compose build grouper-web`으로 공통 이미지를 한 번 빌드한다. `grouper-web`은 `ui-ws`로 UI와 REST API를, `grouper-worker`는 `daemon`으로 예약 작업을 실행한다.
  워커는 웹의 초기 DB 구성이 끝난 뒤 시작한다. 워커의 `/grouper/status?diagnosticType=trivial`은 서블릿 기동을 확인한다. 작업별 성공 여부는 Grouper의 **All daemon jobs**에서 확인한다.
- 두 서비스는 AlmaLinux 10의 `java-21-openjdk-headless`를 사용한다. SCIM과 DB 로더 패치도 같은 배포판의 JDK 21로 컴파일한다.
- Hibernate가 Java 21 클래스 파일을 읽을 수 있도록 Grouper 7.10.1에 포함된 Byte Buddy 1.12.18을 1.14.15로 교체한다.
- UI 조직명은 [Grouper 문구 설정](../grouper/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouperText/grouper.text.en.us.properties)의 `institutionName`으로 지정한다. 변경 후 공통 이미지를 다시 빌드한다.
- [이미지 설정](../grouper/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes)은 OIDC·LDAP 기능과 기본 옵션을 정의한다. 웹과 워커는 [접속 설정](../grouper/mounts/connections)을 `/run/configmaps/grouper`에 읽기 전용으로 마운트한다. 같은 키는 이미지, 접속 설정, Grouper DB 순서로 뒤의 값이 우선한다. 비밀번호와 토큰은 기존 환경 변수와 secret 파일로 전달한다.
- `OIDC_CLIENT_ID`는 UI 로그인과 API 인증에 쓰는 Grouper 클라이언트 ID다. API는 이 값을 토큰의 audience로 검사한다. 호출을 허용하는 클라이언트는 외부 `grouper.properties`의 `wsAccessTokenAllowedClientIds`로 관리한다.
- `compose.yaml`에서 `GROUPER_UI_URL`과 `OIDC_ISSUER`를 끝 슬래시 없이 지정한다. 이미지에는 두 주소의 기본값이 없다. `GROUPER_UI_URL`은 OIDC 로그인과 Grouper가 생성하는 링크에 함께 사용되므로 변경할 때 Keycloak의 리다이렉트 URI와 Gateway 설정도 맞춘다.
- UI의 discovery·로그아웃 주소와 API의 토큰·인증·사용자 정보·JWKS 주소는 `OIDC_ISSUER`를 기준으로 만든다. 다른 공급자의 경로는 외부 `grouper-ui.properties`와 `grouper.properties`에서 각각 덮어쓸 수 있다. 예를 들어 UI의 scope는 `external.authentication.oidc.scope`로 변경한다.
- Grouper의 `AD_DOMAIN`은 Compose에서 Samba의 `REALM` 값을 공유한다. LDAP 소스 ID는 `ad`로 유지하고 표시명은 도메인을 대문자로 표시한다. `DIRECTORY.POC.TEST`라면 검색 DN의 도메인 부분은 `DC=directory,DC=poc,DC=test`가 된다.
- Compose는 `POC_GROUPER_LDAP_URL`을 두 컨테이너의 `LDAP_URL`로 전달한다. 기본값은 `ldaps://dc.directory.poc.test:636`이다. `AD_DOMAIN`과 독립적으로 호스트명과 포트를 바꿀 수 있다. LDAPS 인증서에 포함된 호스트명을 사용한다. 외부 `grouper-loader.properties`의 `ldap.ad.*`가 AD 연결을 정의하고 `ldap.ad.isActiveDirectory = true`로 AD 검색 동작을 활성화한다.
- Compose의 `POC_GROUPER_LDAP_BIND_USER`에 바인드 계정의 전체 UPN 또는 DN을 지정한다. 두 컨테이너는 `LDAP_BIND_USER`를 그대로 사용한다. 비밀번호는 별도 `GROUPER_LDAP_PASSWORD`로 전달한다.
- `subject.properties`의 `subjectApi.source.ldap.*`는 사용자 검색과 속성 매핑을 정의한다. `ldapServerId`가 `ad`이므로 조직 그룹 로더와 같은 연결을 쓴다. 사용자 검색 OU는 외부 `subject.properties`에, 그룹 검색 OU는 외부 `grouper-loader.properties`에 둔다. 배포별 설정을 참조하는 키는 `deployment.*`로 구분한다. 두 검색 DN은 `$$deployment.ad.baseDn$$`을 공유한다. 접속 설정만 수정하면 이미지 재빌드 없이 두 서비스를 재생성할 수 있다. 그룹 검색 DN을 바꿨다면 `./start.sh grouper`로 로더 설정도 다시 등록한다.
- `grouper/mounts/scripts/*.gsh`는 호스트에서 읽기 전용으로 마운트한다. Tomcat 사용자가 읽을 수 있도록 체크아웃한 GSH 파일의 권한은 `0644`로 둔다. `./start.sh grouper`를 다시
  실행하면 수정한 부트스트랩과 샘플이 적용된다.
- 외부 이미지는 레지스트리, 태그와 전체 SHA-256 digest로 고정한다. Samba는 `smblds/smblds`의 4.23.14 빌드다. 중계기는 AlmaLinux 10
  Minimal 기반이다. [Compose](../compose.yaml) · [Grouper](../grouper/Dockerfile) ·
  [Keycloak](../keycloak/Dockerfile) · [중계기](../relay/Dockerfile)
