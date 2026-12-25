# 앱 로그인과 권한 확인하기

같은 Keycloak 계정으로 로그인해도 앱마다 열리는 화면이 다릅니다. 먼저 [실습 계정과 TLS 설정](setup.md#로컬-계정과-tls)을 확인하세요. 아래 표에서 실습할 항목을 고르고 저장소 루트에서 해당 명령으로 서비스를 시작합니다. 두 사람의 결과를 비교할 때는 브라우저 프로필을 분리합니다.

| 확인할 내용 | 시작 명령 |
| --- | --- |
| [김민지가 VPN을 승인받고 반납하면 언제부터 접속이 거절되나요?](#업무-도구별-로그인-확인) | `./start.sh backstage` |
| [앱이 로그인한 직원과 소속을 어떻게 구별하나요?](#브라우저에서-로그인하기) | `./start.sh gateway-tests` |
| [사무실 IP가 같으면 요청 한도도 함께 쓰나요?](#공유-ip-한도) | `./start.sh gateway-tests` |
| [Headlamp에서 계정별로 어떤 작업을 할 수 있나요?](#headlamp에서-라우트-보기) | `./start.sh dashboards` |
| [kubectl에서도 직원 계정으로 로그인할 수 있나요?](#kubernetes-로그인-확인) | `./start.sh dashboards` |

전체 실습은 `./start.sh all`로 시작합니다. 게이트웨이와 로그인만 확인하려면 [`gateway-tests`](gateway.md#빠른-실행)를 선택하세요.

## 업무 도구별 로그인 확인

[경영 지표 열람을 승인받고 로그인한 화면과 반납 후 접근이 거절된 화면](walkthrough.md#경영-지표-열람)

김민지는 출장 중 사내 발주 시스템에 접속해야 합니다. Bob이 **사내망 원격 접속**만 승인하면 나머지 두 앱은 열리지 않아야 합니다. 아래 주소를 열면 실습 화면에 로그인한 직원과 앱이 표시됩니다. 실제로 VPN에 연결하거나 사내 자료를 표시하지는 않습니다.

| 포털에서 신청할 권한 | 로그인한 뒤 보이는 도구 ID | 접근에 필요한 AD 그룹 |
| --- | --- | --- |
| [사내망 원격 접속](https://vpn.poc.localhost:8443/) | `vpn` | `Portal-VPN` |
| [경영 지표 열람](https://reporting.poc.localhost:8443/) | `reporting` | `Portal-Reporting` |
| [데이터 연구 자료 열람](https://data-research.poc.localhost:8443/) | `data-research` | `Portal-DataResearch` |

1. **신청 전** 김민지(`minji.kim@example.org`)로 [업무 도구](https://backstage.poc.localhost:8443/grouper)에 로그인합니다. 세 권한이 모두 없는 상태에서 위 링크를 열면 세 앱 모두 접근을 거절합니다. [계정 콘솔](https://sso.poc.localhost:8443/realms/world/account/applications)에 앱이 보여도 승인이 필요합니다.
2. **신청과 승인** 김민지가 [사내망 원격 접속을 신청](portal.md#사내-앱을-열고-싶어요)하고 Bob이 별도 브라우저 프로필에서 [승인](workflows.md#출장에-필요한-권한만-승인하기)합니다. 김민지의 화면에 **사용 중**이 표시되면 **열기**를 누릅니다. **접근 권한 확인 완료** 화면에서 로그인 계정이 `minji.kim`이고 도구 ID가 `vpn`인지 확인하세요. 나머지 앱에는 여전히 접근할 수 없습니다.
3. **반납 후** VPN 탭을 열어 둔 채 김민지의 포털 화면에서 **사내망 원격 접속 → 반납 → 권한 반납**을 누릅니다. 반납 내역이 AD에 반영되면 아래 두 방법 중 하나로 접속이 거절되는지 확인합니다.

| 확인 방법 | 예상 결과 |
| --- | --- |
| VPN에서 **로그아웃**을 누르고 [다시 접속](https://vpn.poc.localhost:8443/) | `/signed-out`에 **로그아웃 완료**가 뜹니다. 다시 접속하면 VPN에서만 인증을 요청하고 접근을 거절합니다. Backstage와 다른 앱은 계속 쓸 수 있습니다. |
| 로그아웃하지 않고 1분 뒤 VPN 탭 새로 고침 | 새로 고치기 전까지는 기존 화면이 남아 있습니다. 새로 고치면 Keycloak이 권한을 다시 검사해 접근을 거절합니다. |

세 앱의 [액세스 토큰 수명](../keycloak/mounts/realms/world/application.yaml)은 **발급 후 60초**입니다. [Gateway 정책](../portal/config/tool-routes.yaml)에서 자동 갱신을 꺼 두었습니다(`refreshToken: false`). 토큰이 만료된 뒤 첫 요청이 들어오면 Keycloak이 접근 권한을 다시 확인합니다. 로그인 세션이 유효하면 비밀번호를 다시 입력하지 않아도 됩니다.

### 승인이나 반납이 반영되지 않을 때

1. [포털의 신청 상태](portal.md#신청을-바꾸거나-반납하기)와 [Grouper의 AD 반영](grouper-configuration.md#사내-앱-권한을-ad에-반영하는-과정)을 확인합니다. VPN이라면 `access:VPN`과 AD의 `Portal-VPN`에 속한 직원 목록이 같아야 합니다.
2. [Keycloak의 앱별 역할](../keycloak/README.md#앱-로그인-권한-변경)에서 `/ldap/Portal-VPN`이 `vpn` 클라이언트의 `signin` 역할을 받는지 확인합니다. [계정 설정 검사](../test/keycloak-directory.py)로 이 연결을 검증할 수 있습니다.
3. 로그인 후 원래 앱으로 돌아오지 못하면 [앱별 라우트와 정책](poc-infra.md#사내-앱의-라우트와-로그인-정책)을 대조합니다. VPN의 콜백 주소는 `https://vpn.poc.localhost:8443/.proxy/oauth2/callback`입니다. Envoy는 앱 전용 시크릿과 PKCE(S256)로 인증 코드를 교환합니다. ID 토큰의 서명, 발급자와 대상 앱을 검증한 뒤 `preferred_username` 값을 `Proxy-Identity-Subject` 헤더로 전달합니다. [실습 화면](../portal/config/tool-routes.yaml)에는 이 헤더의 값과 미리 지정한 도구 ID가 표시됩니다.

## 브라우저에서 로그인하기

여기부터는 [요청 한도 데모](../keycloak/mounts/realms/world/clients/gateway.yaml)를 사용합니다. **로컬 테스트 계정만 사용하세요.** `/profile`에는 ID 토큰 원문과 일반 앱 쿠키가 보이므로 화면이나 응답을 공유하지 마세요.

1. 테스트용 브라우저 프로필에서 [앱 /ingest](https://app.poc.localhost:8443/ingest)를 엽니다.
2. Keycloak의 **데모 계정으로 로그인**을 누르고 Alice를 선택합니다. AD 계정으로 로그인할 때는 `.local/demo-accounts`에서 테스트 계정의 이메일과 비밀번호를 찾습니다.
3. 로그인 후 화면이 비어 있어도 정상입니다. [앱 라우트](../gateway/config/routes/app.yml)가 HTTPbun의 `/status/200`을 호출하므로 브라우저 개발자 도구의 네트워크 탭에서 마지막 응답의 상태 코드가 200인지 확인합니다.
4. 같은 프로필에서 [앱 /profile](https://app.poc.localhost:8443/profile)을 엽니다. HTTPbun의 `/headers`는 요청에서 받은 헤더를 JSON으로 돌려줍니다. Bob의 결과와 비교할 때는 Keycloak 세션을 공유하지 않는 새 브라우저 프로필을 씁니다.

외주 직원 윤서진(`seojin.yun@xwf.example.org`)도 요청 한도 데모에 로그인할 수 있습니다. 새 브라우저 프로필에서 윤서진으로 로그인해 `/ingest`가 200을 반환하는지 확인하세요. 같은 계정으로 [Grouper](https://grouper.poc.localhost:8443/)를 열면 접근이 거절됩니다. [앱별 로그인 정책](../keycloak/README.md#앱-로그인-권한-변경)에 따라 Grouper에는 직원 그룹의 `signin` 역할이 필요합니다.

## HTTPbun에 전달되는 헤더

| 헤더 | Alice | Bob | 토큰에서 읽는 값 |
| --- | --- | --- | --- |
| `Proxy-Identity-Subject` | `alice` | `bob` | `preferred_username` |
| `Proxy-Identity-Tenant` | `tenant-alice` | `tenant-bob` | `tenant_id` |
| `Proxy-Identity-Id-Token` | ID 토큰 원문 | ID 토큰 원문 | 서명과 발급자, 대상 앱을 검증한 토큰 |

[AD 연동 설정](../keycloak/mounts/realms/world/federation.yaml)은 `company`를 `tenant_id`에 매핑합니다. 이 예제에서 테넌트는 한도를 함께 쓰는 고객이나 부서를 뜻합니다. Alice와 Bob은 테넌트가 다르고 데이터팀 네 명은 `tenant-data`를 공유합니다.

공개 HTTP·HTTPS 리스너는 [ClientTrafficPolicy](../gateway/config/routes/example-gateway.yml)의 `earlyRequestHeaders` 설정에 따라 인증 전에 `Proxy-Identity-`로 시작하는 헤더를 제거합니다. [브라우저의 Fetch 규칙](https://fetch.spec.whatwg.org/#forbidden-request-header)은 다른 HTTP 클라이언트에는 적용되지 않습니다. 백엔드는 신뢰하는 [API 게이트웨이](https://system-pattern-atlas.turastory.com/patterns/api-gateway)를 거친 요청에서만 이 헤더를 사용합니다.

일반 로그인 요청에는 `Authorization` 헤더가 없습니다. 이 앱은 클라이언트가 직접 보낸 `Authorization`과 `Proxy-Authorization` 헤더를 그대로 전달합니다. `/profile` 응답에는 `Cache-Control: no-store`를 설정합니다.

## 라우트별 한도 확인하기

Alice로 [앱 /ingest](https://app.poc.localhost:8443/ingest)에 로그인하고 1초 이상 기다립니다. 같은 탭에서 개발자 도구를 열고 콘솔에서 아래 코드를 실행합니다.

```js
await Promise.all(Array.from({length: 4}, () =>
  fetch('/ingest', {cache: 'no-store'}).then(r => r.status)
))
```

요청 네 건이 같은 1초 구간에 도착하면 세 건에는 200, 한 건에는 429가 반환됩니다. 요청을 병렬로 보내므로 결과 배열에서 429의 위치는 달라질 수 있습니다. 네 건 모두 성공했다면 요청이 두 구간에 걸쳐 도착했을 수 있으니 잠시 후 다시 실행하세요.

그 1초 동안에도 Alice의 `/profile`과 Bob의 `/ingest`에는 각각 별도의 한도가 적용됩니다. 다음 초에는 Alice의 `/ingest`도 다시 허용됩니다. [라우트와 테넌트별 고정 한도](load-shedding.md#고정-한도와-cpu-기반-차단)는 브라우저 앱에 적용됩니다.

## 공유 IP 한도

새 브라우저 프로필에서 [앱 /quota](https://app.poc.localhost:8443/quota)를 열면 익명 요청의 응답 코드는 200입니다. 같은 프로필에서 `/ingest`에 로그인한 뒤 앞의 링크를 다시 열면 기존 세션을 사용합니다. 두 경우 모두 화면이 비어 있으므로 네트워크 탭에서 상태 코드를 확인합니다.

| `/quota`가 세는 항목 | 초당 한도 | 익명 요청 | 로그인 요청 |
| --- | ---: | --- | --- |
| Envoy가 판별한 클라이언트 IP | 5 | 한도 검사 후 증가 | 허용 시 증가하되 IP 한도는 검사하지 않음 |
| 테넌트 | 10 | 집계하지 않음 | 한도 검사 후 증가 |
| 테넌트와 사용자 이름의 조합 | 3 | 집계하지 않음 | 한도 검사 후 증가 |

데이터팀 네 명과 익명 사용자가 **같은 IP에서 1초 구간 안에** 다음 순서로 요청을 보낸다고 가정합니다. [자동 검증](#자동-검증)을 실행하면 이 순서를 그대로 재현할 수 있습니다.

1. `minji.kim`이 요청 세 건을 보내면 모두 성공합니다. 네 번째 요청은 사용자 한도를 넘어 거절됩니다.
2. 익명 사용자의 요청은 두 건까지 성공합니다. 로그인한 직원이 보낸 세 건이 이미 IP 한도에 포함됐기 때문입니다.
3. `daniel.cho`와 `hana.lee`는 세 건씩 더 보낼 수 있습니다. 로그인한 직원에게는 IP 한도가 적용되지 않습니다.
4. `jisoo.han`의 첫 요청은 팀에서 허용된 열 번째 요청입니다. 두 번째 요청은 팀 한도에 걸려 거절됩니다. 다른 테넌트의 Alice는 여전히 요청할 수 있습니다.

ID 토큰 쿠키가 있으면 Envoy가 [라우트 설정](../gateway/config/limits/shared-ip.yml)의 `session` 규칙에 따라 세션과 JWT를 검증합니다. 세션이 유효하지 않으면 로그인 화면으로 돌아갑니다. 쿠키가 없으면 `guest` 규칙을 씁니다. 두 규칙은 같은 라우트 키를 사용합니다. Envoy는 토큰의 `preferred_username` 값을 `proxy-identity-subject` 헤더에 넣습니다. 요청 한도 정책은 이 헤더의 값을 `sub`라는 키로 전달합니다.

[요청 제한 서비스(RLS)](../loadshed/image/quota/main.go)는 [Valkey 스크립트](../loadshed/image/quota/admit.lua)를 한 번 실행해 한도를 검사하고 허용한 요청만 셉니다. 인증에 실패하거나 한도를 넘어 429를 받은 요청은 제외합니다. 일단 허용한 요청은 백엔드에서 오류가 나도 집계에 남습니다. Valkey의 시각을 기준으로 초를 구분합니다. RLS를 재시작해도 카운터는 다음 초까지 남습니다.

[RLS Deployment](../gateway/config/controller/values-limits.yml)에서는 `REDIS_URL`과 `QUOTA_VALKEY_ADDR`에 같은 Valkey 주소를 지정합니다. RLS 인스턴스가 여러 개일 때도 모두 같은 주소를 사용합니다. 공유 한도 집계에 실패하면 RLS가 `UNAVAILABLE`을 반환하고 Envoy가 503을 보냅니다.

## 공개 정적 경로

[앱 /robots.txt](https://app.poc.localhost:8443/robots.txt)는 로그인 없이 200을 반환합니다. [app-static](../gateway/config/routes/app.yml)은 `/robots.txt`와 `/favicon.ico`의 경우 경로 전체가 일치하는 요청만 처리합니다. `/static/`은 접두사가 일치하는 모든 경로에 적용합니다. 파일이 없으면 HTTPbun이 404를 반환합니다. 세 경로의 요청은 합산하고 `/quota` 요청은 따로 셉니다.

| 주소 체계 | 1,000건/초 | 2,000건/초 | 4,000건/초 | 8,000건/초 |
| --- | --- | --- | --- | --- |
| IPv4 | `/32` | `/25` | `/24` | — |
| IPv6 | `/128` | `/64` | `/56` | `/48` |

Envoy의 `remote_address`에서 IP 대역을 구합니다. IPv4 매핑 IPv6 주소는 IPv4로 처리합니다. 한도 중 하나라도 소진되면 429와 `Retry-After: 1`을 반환하고 거절한 요청은 집계하지 않습니다. 예를 들어 같은 초에 `192.0.2.1`과 `192.0.2.2`에서 보낸 요청이 각각 1,000건 허용되면 같은 `/25`의 `192.0.2.3`도 차단됩니다. 다른 `/25`의 `192.0.2.128`은 남은 `/24` 한도 안에서 요청할 수 있습니다.

[k6 측정](robots.md)은 `httpbun.poc.localhost`를 직접 사용합니다. 위 한도는 `app.poc.localhost`에만 적용됩니다.

## Headlamp에서 라우트 보기

[Headlamp](https://headlamp.poc.localhost:8443/)는 [Keycloak 공개 클라이언트](../keycloak/mounts/realms/world/clients/kubernetes.yaml) `kubernetes`로 직접 로그인합니다. PKCE(S256)를 사용해 `/oidc-callback`에서 인증 코드를 교환합니다. [Gateway](../gateway/config/observability/headlamp.yml)는 Headlamp의 쿠키를 전달합니다. [Headlamp 차트 설정](../headlamp/config/values.yaml)에서 서비스 계정에 `cluster-admin`을 부여하는 옵션을 끕니다. 클러스터 내부 컨텍스트는 차트 기본값인 `main`을 사용합니다. 기본 네임스페이스는 지정하지 않습니다.

[Headlamp가 클러스터 접속 정보를 만들 때](https://github.com/kubernetes-sigs/headlamp/blob/v0.46.0/backend/pkg/kubeconfig/kubeconfig.go#L1270-L1345) `InClusterConfig()`가 토큰 파일을 읽습니다. 파일이 없으면 Pod가 준비 상태여도 `main` 컨텍스트가 생기지 않습니다. 그래서 수신자가 `headlamp`인 10분짜리 서비스 계정 토큰을 마운트합니다. API 서버는 이 토큰을 받지 않습니다. 사용자가 화면에서 리소스를 조회하면 API 서버는 Keycloak이 발급한 ID 토큰으로 사용자별 권한을 확인합니다.

**클러스터를 관리하려면** Keycloak 로그인 화면에서 `admin@example.org`와 [실습 암호](setup.md#로컬-계정과-tls)를 입력하세요. Kubernetes는 이 계정을 `idp:admin`으로 인식합니다. [관리자 바인딩](../headlamp/config/access.yaml)이 `cluster-admin` 역할을 부여하므로 Headlamp와 kubelogin에서 모든 네임스페이스의 Secret을 읽고 리소스를 변경하거나 삭제할 수 있습니다.

**조회만 하려면** 데모 로그인 화면에서 Alice나 Bob을 선택하세요.

1. **Overview**에서 노드와 이벤트를 확인합니다. 경고가 없을 때는 **Only warnings**를 끄면 일반 이벤트도 표시됩니다.
2. [HTTPRoute 목록](https://headlamp.poc.localhost:8443/c/main/httproutes)에서 `poc-gateway` 네임스페이스의 라우트를 찾습니다. 두 계정 모두 워크로드와 Pod 로그, 네트워크, 스토리지, RBAC 설정을 조회할 수 있습니다.
3. [Flux 플러그인](https://github.com/headlamp-k8s/plugins/tree/main/flux#readme)의 **Overview**는 `GitRepository` CRD에서 Flux 버전과 관리 주체를 읽어 `Bootstrapped` 상태를 표시합니다. 다른 네임스페이스의 Helm 릴리스가 보이지 않으면 **Show → All Resources**를 선택하세요. **Kustomizations**와 **HelmReleases**에서 개별 배포 상태를 확인할 수 있습니다.
4. [데모 조회 역할](../headlamp/config/access.yaml)은 `idp:alice`와 `idp:bob`에만 연결됩니다. 두 계정은 코어 API를 제외하고 이 역할에 명시한 API 그룹의 모든 리소스를 읽을 수 있습니다. 코어 API에서는 읽을 리소스를 명시해 Secret과 대화형 세션, 프록시를 제외합니다. Flux 동기화 요청이나 리소스 변경은 할 수 없습니다.

플러그인은 구버전 API와 설치하지 않은 선택 API도 조회합니다. 예를 들어 HelmRelease의 `v2beta1` 요청이 `404`여도 `v2`가 `200`이면 목록이 표시됩니다. 알림 컨트롤러가 없는 클러스터에서는 `providers` 요청도 `404`입니다.

노드 메트릭을 조회할 권한이 있어도 CPU와 메모리 그래프는 비어 있을 수 있습니다. 이 실습에는 Metrics Server가 없습니다. [부하 실험용 API](poc-infra.md#podmetrics)는 실험 대상 Pod 두 개의 CPU 값만 반환합니다.

## Kubernetes 로그인 확인

[공개 클라이언트 `kubernetes`](../keycloak/mounts/realms/world/clients/kubernetes.yaml)는 Headlamp와 [kubelogin](https://github.com/int128/kubelogin)에서 함께 사용합니다. 두 앱 모두 PKCE(S256)로 로그인하고 발급받은 ID 토큰으로 Kubernetes API를 호출합니다.

[kubelogin의 기본 주소](https://github.com/int128/kubelogin/blob/v1.36.5/docs/usage.md)는 `http://localhost:8000`입니다. 8000번 포트를 이미 사용 중이면 18000번을 씁니다. Keycloak은 [HTTP 루프백 주소가 등록된 주소와 다르면 포트를 기본값으로 바꿔 한 번 더 비교합니다](https://github.com/keycloak/keycloak/blob/26.8.4/services/src/main/java/org/keycloak/protocol/oidc/utils/RedirectUtils.java#L132-L137). 그래서 `http://localhost`만 등록해도 두 포트는 물론 다른 포트도 쓸 수 있습니다. 콜백에 경로를 추가하거나 호스트를 `127.0.0.1`로 바꾸면 해당 주소를 따로 등록하세요.

이 실습의 [`world` realm](../keycloak/mounts/realms/world/realm.yaml)에서는 `Secure Redirect URIs Enforcer`를 사용하지 않습니다. 이 정책을 쓰는 환경에서는 [Keycloak 26.8.4부터](https://www.keycloak.org/docs/26.8.4/upgrading/index.html#redirect-uri-loopback-exceptions-require-literal-ip-addresses) 루프백 예외가 IP 주소에만 적용됩니다. `localhost` 주소를 이미 등록했어도 로그인할 때 Keycloak이 허용 도메인과 HTTP 설정을 검사합니다. `OAuth 2.1 Compliant`를 켜면 `localhost`를 사용할 수 없습니다.

### kind에서 kubectl로 로그인하기

호스트에 `kubectl`과 `kubectl oidc-login` 플러그인을 설치합니다. 저장소 루트에서 아래 명령을 실행하면 사용자 설정만 별도 파일에 저장됩니다. 클러스터 주소와 CA는 이 체크아웃에서 띄운 kind의 설정을 그대로 사용합니다.

```sh
login="$PWD/.local/kind/oidc.yaml"
kubectl --kubeconfig="$login" config set-credentials employee \
  --exec-api-version=client.authentication.k8s.io/v1 --exec-interactive-mode=IfAvailable \
  --exec-command=kubectl --exec-arg=oidc-login --exec-arg=get-token \
  --exec-arg=--oidc-issuer-url=https://sso.poc.localhost:8443/realms/world \
  --exec-arg=--oidc-client-id=kubernetes --exec-arg=--oidc-pkce-method=S256 \
  --exec-arg="--certificate-authority=$PWD/.local/kind/ca.pem"
KUBECONFIG="$login:$PWD/.local/kind/kubeconfig" kubectl --user=employee auth whoami
```

브라우저에서 Bob으로 로그인하면 `Username`에 `idp:bob`이 표시됩니다. `--user=employee`를 빼면 kubectl이 kind의 기본 관리자 권한으로 명령을 실행합니다. 평소 쓰는 kubeconfig나 현재 컨텍스트는 바뀌지 않습니다.

### 토큰과 권한 검사

```sh
./poc exec toolbox /poc/.venv/bin/python - < tests/verify_oidc.py
```

[로그인 검사](../tests/verify_oidc.py)는 Alice와 Bob으로 각각 라우트와 네임스페이스를 조회합니다. 두 계정은 노드 메트릭을 볼 수 있지만 Secret을 읽거나 리소스를 변경할 수 없어야 합니다. `admin@example.org`에는 클러스터 전체 관리 권한이 있어야 합니다. 이 권한은 `SelfSubjectAccessReview`로 확인하므로 Secret 값을 읽거나 리소스를 변경하지 않습니다. 다른 클라이언트용 토큰으로 Kubernetes API를 호출하면 401이 반환됩니다.

노드는 Keycloak보다 먼저 시작합니다. [초기화 단계](../scripts/k8s/engine.py)에서 인증 설정 파일에 발급자 URL과 공개 CA를 넣습니다. 토큰의 대상(`aud`)과 발급을 요청한 클라이언트(`azp`)는 둘 다 `kubernetes`여야 합니다. API 서버는 사용자 이름을 `idp:<preferred_username>`으로 매핑합니다. 인증 설정 파일이 갱신되면 API 서버가 파일을 다시 읽습니다. 401이 계속되면 [발급자 정보](https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration)의 `issuer`, 토큰 대상과 [CA 갱신](poc-infra.md#인증서와-키-갱신) 여부를 점검하세요.

## Pod에서 Keycloak으로 인증하기

`./poc up gateway-tests` 또는 `./poc up all`을 실행한 뒤 다음 명령으로 Pod가 Keycloak 인증에 성공하는지 확인합니다. [검사 코드](../tests/verify_workload.py)는 토큰을 출력하거나 호스트에 저장하지 않습니다.

```sh
./poc kubectl get --raw /.well-known/openid-configuration
./poc exec tests python -m tests.verify_workload
```

1. kubelet이 [테스트 Pod](../tests/config/deployment.yaml)에 `/run/secrets/keycloak/token`을 마운트합니다. [ServiceAccount](../tests/config/service-account.yaml)의 토큰은 10분간 유효하며 대상은 Keycloak의 `world` 발급자 URL입니다. 애플리케이션은 매번 파일을 다시 읽습니다.
2. Keycloak의 [Kubernetes 공급자](../keycloak/mounts/realms/world/identity-providers.yaml)는 API 서버의 발급자 정보와 공개 서명 키를 가져옵니다. [Keycloak 전용 계정](../keycloak/config/service-account.yaml)은 클러스터 기본 검색 권한만 사용합니다.
3. Pod가 토큰을 `client_assertion`으로 보내면 Keycloak은 서명, 발급자, 대상과 [클라이언트에 등록한 주체](../keycloak/mounts/realms/world/workloads.yaml)를 검증합니다. `client_credentials` 흐름에서 `workload-probe`는 공유 비밀값 없이 인증됩니다.
4. Keycloak이 발급한 액세스 토큰의 대상은 `workload-api`이고 유효 시간은 120초입니다. [내부 전용 경로](../gateway/config/identity/workload.yml)에서 Envoy가 서명, `iss`, `aud`와 요청 클라이언트 `azp=workload-probe`를 확인합니다. `GET /workload` 요청에 토큰이 없으면 응답 코드는 401, 유효한 토큰이 있으면 204입니다.

[Backstage 알림](backstage-configuration.md#저장-위치와-반영-시점)도 같은 방식으로 보냅니다. `grouper-notifications`의 인증 주체는 `system:serviceaccount:portal:relay`입니다. Keycloak이 발급한 토큰의 대상은 `backstage-notifications`입니다. Backstage를 함께 띄울 때만 중계기에 서비스 계정 토큰을 마운트합니다.

다른 Pod를 추가하면 전용 ServiceAccount를 만들고 `jwt.credential.sub`에 `system:serviceaccount:<namespace>:<name>`을 지정하세요. 토큰의 대상도 이 Pod가 호출할 API로 한정합니다. 해당 계정으로 Pod를 만들 수 있는 사용자도 같은 자격으로 인증할 수 있으므로 Pod 생성 권한을 제한하세요.

## 인증 코드 교환과 JWT 검증

`app.poc.localhost`에서 로그인한 뒤 원래 페이지로 돌아오지 못하면 [앱의 OIDC 정책](../gateway/config/identity/oidc-local.yml)과 [Keycloak 클라이언트 설정](../keycloak/mounts/realms/world/clients/gateway.yaml)을 다음 순서로 대조합니다.

1. **콜백 주소에 포트가 포함됐는지 확인하세요.** 호스트의 `127.0.0.1:8443`은 게이트웨이의 443 포트로 연결됩니다. `strip_matching_host_port`는 리스너와 같은 포트만 제거합니다. `redirectURL`의 `%REQ(x-forwarded-proto)%://%REQ(:authority)%/.proxy/oauth2/callback`은 `https://app.poc.localhost:8443/.proxy/oauth2/callback`이 됩니다. 이 전체 URL을 Keycloak에 등록합니다.
2. **Envoy가 인증 코드를 토큰으로 교환합니다.** `app-oidc-callback`은 앱 호스트에서 콜백 경로와 정확히 일치하는 요청만 처리합니다. 교환을 마치면 사용자는 원래 페이지로 돌아갑니다. Envoy는 HTTPbun에 코드를 전달하지 않습니다. 코드를 교환하거나 공개 키를 조회할 때는 `backendRefs`를 통해 내부 HTTPS 리스너에 연결합니다. 이때 Envoy는 `BackendTLSPolicy`에 따라 게이트웨이 CA로 `sso.poc.localhost` 인증서를 검증합니다.
3. **JWT 필터가 서명과 발급자, 대상 앱을 검증합니다.** Envoy는 `forwardIDToken` 설정에 따라 ID 토큰을 `Proxy-Identity-Id-Token` 헤더에 넣습니다. 서명 검증에는 `/realms/world/protocol/openid-connect/certs`의 공개 키를 씁니다. `iss`는 `https://sso.poc.localhost:8443/realms/world`, `aud`는 `shedding-client`여야 합니다.
4. **테넌트 값이 올바른지 확인하세요.** Envoy는 `claimToHeaders` 설정에 따라 사용자와 테넌트 헤더를 만듭니다. `tenant_id`가 빠졌거나 값이 1~64자 범위를 벗어나면 403을 반환합니다. 영문자, 숫자, 밑줄, 하이픈 이외의 문자가 들어가도 같은 응답을 반환합니다.

## 세션 쿠키

브라우저에 저장하는 세션 쿠키에는 `Secure`와 `Path=/`를 설정하고 `Domain`은 생략합니다. [app-oidc-cookies](../gateway/config/identity/oidc-local.yml)는 `/ingest`, `/profile`, `/quota`와 공개 정적 경로에 적용됩니다. Envoy는 HTTPbun으로 요청을 보내기 전에 `__Host-GatewayAuth-`로 시작하는 쿠키를 제거합니다. 일반 앱 쿠키와 브라우저로 돌아가는 `Set-Cookie`는 유지합니다.

인증 코드 교환용 nonce와 PKCE 쿠키는 `Path=/.proxy/oauth2/callback`으로 제한하고 `suffix: app`을 사용합니다. 쿠키 이름을 변경했다면 `app.poc.localhost`의 쿠키를 지운 뒤 다시 로그인합니다. 예전 이름의 인증 쿠키가 HTTPbun에 전달될 수 있습니다.

## 자동 검증

**사내 앱**은 `backstage`에서 [브라우저 준비](testing.md#브라우저)를 마친 뒤 확인합니다. [브라우저 테스트](../test/tool-access.ts)는 권한 상태마다 별도 브라우저를 열어 앱 접근 결과를 검사합니다. 아래 명령은 신청이나 반납을 실행하지 않습니다. 김민지의 현재 권한에 맞는 명령 한 줄을 고르세요.

| 김민지의 현재 권한 | 명령 |
| --- | --- |
| 신청 전, 세 앱 모두 미보유 | `node test/tool-access.ts minji.kim before` |
| VPN만 승인됨 | `node test/tool-access.ts minji.kim after vpn --logout` |
| VPN을 반납해 세 앱 모두 미보유 | `node test/tool-access.ts minji.kim returned` |

열려 있는 탭에서 만료 시점까지 확인하려면 [로그인한 채로 권한 반납과 만료 확인하기](testing.md#로그인한-채로-권한-반납과-만료-확인하기)를 따르세요. 이 검사는 선택한 권한을 **실제로 반납합니다.**

**요청 한도와 대시보드**는 `gateway-tests`에서 다음 명령으로 확인합니다.

```sh
./poc kubectl -n tests exec deployment/tests -- python -m tests.verify_login
```

[로그인 테스트](../tests/verify_login.py)는 헤더와 쿠키, 공유 IP와 테넌트 한도, Headlamp와 Aspire 로그인을 확인합니다. HTTPbun의 동시 요청 한도를 채운 뒤 응답이 503에서 200으로 돌아오는 과정도 검사합니다. 다른 부하 테스트와 동시에 실행하지 않습니다. [게이트웨이 전체 검사](gateway.md#자동-검증과-종료)에는 Kubernetes 권한 검사 명령도 있습니다.
