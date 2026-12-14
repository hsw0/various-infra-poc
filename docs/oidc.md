# OIDC 인증 데모

브라우저에서 Keycloak에 로그인하고 HTTPbun이 받은 요청 헤더를 확인한다. [API 게이트웨이](https://system-pattern-atlas.turastory.com/patterns/api-gateway) 역할을 하는 Envoy가 토큰을 검증하고
백엔드에 사용자와 테넌트 정보를 전달하는 과정을 살펴본다. 세션 쿠키가 어디까지 전달되는지도 확인한다.

**로컬 테스트 계정만 사용한다.** `/profile` 응답에는 ID 토큰 원문과 일반 앱 쿠키가 포함될 수 있다.
응답이나 화면 캡처를 공유하지 않는다.

## kcp에서 로그인 확인

`./start.sh gateway-tests`로 Gateway와 Keycloak이 준비되면 저장소 루트에서 실행한다.

```sh
docker compose exec -T toolbox /poc/.venv/bin/python < tests/verify_kcp_oidc.py
```

kcp는 `kubernetes` 클라이언트의 ID 토큰을 검증하고 `preferred_username` 앞에 `keycloak:`을 붙인다.
[keycloak-alice-admin](../config/kcp/access.yaml)은 `keycloak:alice`에게 `root:gateway` 워크스페이스의
`cluster-admin` 권한을 부여한다. 모든 네임스페이스에서 Secret 조회와 리소스 변경·삭제가 가능하다.
**데모 로그인에서 누구나 Alice를 고를 수 있으므로 로컬 테스트에만 사용한다.**

테스트는 Alice의 HTTPRoute, 네임스페이스, `kube-system` ResourceQuota 목록 조회(200),
Bob의 HTTPRoute 목록 조회 거부(403), 앱용 `shedding-client` 토큰 거부(401)를 확인한다.

발급자 주소는 토큰의 `iss`와 같은 `https://sso.poc.localhost:8443/realms/world`이다.
kcp는 bootstrap에서 복사한 Gateway 공개 CA로 HTTPS를 검증한다.
처음에는 kcp가 Gateway보다 먼저 뜨므로 Discovery 연결 오류가 날 수 있다.
Gateway와 IdP가 준비되면 kcp가 자동으로 재시도한다.
CA를 갱신한 뒤에는 kcp도 재시작해 새 CA를 읽게 한다.

## Headlamp에서 kcp 보기

[Headlamp](https://headlamp.poc.localhost:8443/)를 열고 Keycloak에서 **데모 계정으로 로그인**을 누른 뒤 Alice를 선택한다.
`gateway` 컨텍스트는 kcp의 `root:gateway` 워크스페이스를 가리킨다.
다른 브라우저 프로필에서 `bob`으로 로그인하면 같은 리소스를 조회할 수 없다.
[HTTPRoutes](https://headlamp.poc.localhost:8443/c/gateway/httproutes)에서 `headlamp` 라우트를 확인할 수 있다.
이 PoC의 mock-metrics는 Pod 메트릭만 제공하므로 개요 화면의 노드 메트릭 요청은 404를 반환한다.

[Headlamp 전용 정책](../config/resource/headlamp.yaml)과 kcp는 클라이언트 ID `kubernetes`를 공유한다.
Gateway는 클라이언트가 보낸 Authorization 헤더를 세션의 `Authorization: Bearer <ID 토큰>`으로
덮어쓴다. JWT의 발급자와 audience를 검증하고 `preferred_username`을 `proxy-identity-subject`에 담는다.
Headlamp로 전달할 때는 쿠키와 기본 프록시 토큰 헤더 `X-Forwarded-Id-Token`을 제거한다.
Headlamp가 이미 완성된 Authorization 헤더를 그대로 전달하도록 `-proxy-auth-token-header`는 지정하지 않는다.

Headlamp의 [프록시 인증](https://github.com/kubernetes-sigs/headlamp/blob/v0.46.0/docs/installation/in-cluster/identity-aware-proxy.md)은
요청마다 ID 토큰을 kcp로 전달한다. [bootstrap](../bootstrap/kcp.sh)이 만든 전용 kubeconfig에는
서버 주소와 CA, 컨텍스트만 있고 관리자나 서비스 계정의 자격 증명은 없다.
Headlamp 포트는 호스트에 공개하지 않는다. 공용 내부망의 다른 컨테이너에서도 Headlamp에 연결할 수 있지만 kcp가 요청별 ID 토큰과 권한을 검사한다.

## 브라우저에서 로그인하기

[빠른 실행](../README.md#빠른-실행)에서 `./start.sh gateway-tests`로 서비스를 시작한다. Docker에서는 아래 명령의 `podman compose`를 `docker compose`로 바꾼다.

```sh
podman compose ps -a toolbox kcp gateway keycloak mock-idp rls
mkdir -p local
podman compose cp gateway:/resources/ca.pem local/ca.pem
curl --retry 12 --retry-all-errors --retry-delay 1 --cacert local/ca.pem https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration
```

1. 테스트용 브라우저 프로필에서만 `local/ca.pem`을 신뢰할 CA로 등록한다.
2. [앱의 /ingest](https://app.poc.localhost:8443/ingest)를 열고 Keycloak에서 **데모 계정으로 로그인**을 누르고 Alice 또는 Bob을 선택한다. AD 비밀번호로도 로그인할 수 있다.
3. 로그인 후 `/ingest`가 빈 본문과 200을 반환하면 [앱의 /profile](https://app.poc.localhost:8443/profile)을 연다.
   [앱 라우트](../config/resource/app.yaml)가 HTTPbun의 `/headers`로 요청을 보내므로 백엔드가 실제로 받은 헤더를 JSON으로 확인할 수 있다.

## HTTPbun에 전달되는 헤더

`alice`로 로그인하면 다음 값을 확인할 수 있다. [Keycloak](../keycloak/mounts/realms/world/clients/gateway.yaml)은 AD의 `company`를 읽어 `tenant_id`로 발급한다. Bob의 값은 `tenant-bob`이다.

| 헤더 | 값 | 용도 |
| --- | --- | --- |
| `Proxy-Identity-Subject` | `alice` | 검증된 `preferred_username`로 로그인 사용자를 확인한다. |
| `Proxy-Identity-Tenant` | `tenant-alice` | 검증된 `tenant_id`로 라우트별 요청 한도를 구분한다. |
| `Proxy-Identity-Id-Token` | ID 토큰 원문 | JWT 필터가 검증한 토큰을 백엔드에도 전달한다. |

[ClientTrafficPolicy](../config/resource/example-gateway.yml)의 `earlyRequestHeaders`가 공개 HTTP·HTTPS 리스너에서
인증 전에 이름이 `Proxy-Identity-`로 시작하는 요청 헤더를 제거한다. 브라우저 스크립트는
[Fetch 표준](https://fetch.spec.whatwg.org/#forbidden-request-header)에 따라 `Proxy-` 헤더를 직접 설정할 수 없지만
다른 HTTP 클라이언트는 임의의 값을 보낼 수 있다. 백엔드는 신뢰하는 게이트웨이를 거친 요청에서만 이 헤더를 신뢰해야 한다.

일반 로그인 요청에는 `Authorization`이 없다. 클라이언트가 직접 넣은 `Authorization`과 `Proxy-Authorization`은 그대로 전달된다.
`/profile` 응답에는 `Cache-Control: no-store`를 설정했다.

## 인증 코드 교환과 JWT 검증

1. Envoy가 브라우저를 [발급자](https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration)의 로그인 화면으로 보낸다.
   호스트의 `127.0.0.1:8443`은 Gateway의 443 포트에 연결된다. `strip_matching_host_port`는 리스너와 같은 포트만 제거하므로
   `redirectURL`의 `%REQ(x-forwarded-proto)%://%REQ(:authority)%/.proxy/oauth2/callback`은
   `https://app.poc.localhost:8443/.proxy/oauth2/callback`으로 확장된다.
   IdP에 콜백 주소를 등록할 때는 확장된 주소를 사용한다.
2. [OIDC 정책](../config/resource/oidc-local.yaml)에 따라 Envoy가 인증 코드를 토큰으로 교환한다.
   `app-oidc-callback`은 앱 호스트에서 콜백 경로만 정확히 일치시키며 HTTPbun으로 인증 코드를 전달하지 않는다.
   로그인에 성공하면 브라우저가 처음 요청한 경로로 돌아간다.
   코드 교환과 공개 키 조회도 같은 Keycloak 주소를 사용한다. `backendRefs`는 Envoy의 내부 HTTPS 리스너로 연결하고
   `BackendTLSPolicy`는 Gateway CA로 `sso.poc.localhost`의 인증서를 검증한다.
3. `forwardIDToken`이 ID 토큰을 `Proxy-Identity-Id-Token`에 넣는다. JWT 필터는 `/realms/world/protocol/openid-connect/certs`의 공개 키로 서명을 검증하고
   발급자 `https://sso.poc.localhost:8443/realms/world`와 audience `shedding-client`를 확인한다.
4. `claimToHeaders`가 사용자와 테넌트 헤더를 생성한다. 정책에서 허용한 형식의 테넌트 값이 없으면 403을 반환한다.

## 세션 쿠키

[`app-oidc-cookies` 정책](../config/resource/oidc-local.yaml)은 `/ingest`, `/profile`, `/quota`와 공개 정적 경로에 적용된다.
HTTPbun으로 요청을 전달하기 전에 이름이 `__Host-GatewayAuth-`로 시작하는 쿠키만 제거한다.
세션 쿠키는 `Secure`와 `Path=/`를 설정하고 `Domain`은 생략한다. 다른 앱 쿠키와 브라우저로 보내는 `Set-Cookie`는 유지한다.
Envoy가 콜백에서 사용하는 nonce와 PKCE 쿠키는 `Path=/.proxy/oauth2/callback`으로 제한하므로
`__Host-`를 붙이지 않고 `suffix: app`으로 이름을 지정한다.

이전 설정으로 로그인한 브라우저에서는 `app.poc.localhost`의 쿠키를 지우고 다시 로그인한다.
이전 이름의 쿠키는 새 접두사에 해당하지 않아 HTTPbun에 전달될 수 있다.

## 라우트별 한도 확인하기

`/ingest`에서 1초 이상 기다린 뒤 브라우저 개발자 도구 콘솔에서 실행한다.

```js
await Promise.all(Array.from({length: 4}, () => fetch('/ingest', {cache: 'no-store'}).then(r => r.status)))
```

네 요청이 같은 초에 도착하면 200 세 개와 429 한 개를 받는다. 다음 초에는 다시 허용한다.
`/profile`은 별도의 한도를 사용한다. 자세한 기준은 [부하 차단 실험](load-shedding.md#고정-한도와-cpu-기반-차단)을 참고한다.

## 공유 IP 한도

Compose는 공식 RLS의 `REDIS_URL`과 공유 IP 정책의 `QUOTA_VALKEY_ADDR`에 같은 Valkey 주소를 지정한다. 모든 RLS 인스턴스에서 이 주소를 동일하게 설정한다. 집계에 실패하면 RLS는 `UNAVAILABLE`을 반환한다. 각 인스턴스의 로컬 카운터로 대체하지 않는다.

브라우저에서 [앱의 /quota](https://app.poc.localhost:8443/quota)를 연다. 로그인하지 않아도 200을 받는다. `/ingest`에서 로그인한 뒤 같은 URL을 열면 기존 세션을 사용한다. `minji.kim`, `daniel.cho`, `hana.lee`, `jisoo.han`은 모두 `tenant-data`에 속한다. 서로 다른 브라우저 프로필로 로그인하면 같은 테넌트의 여러 사용자를 실험할 수 있다.

| 라우트별 카운터 | 초당 한도 | 익명 요청 | 로그인 요청 |
| --- | ---: | --- | --- |
| Envoy가 판별한 클라이언트 IP | 5 | 검사 후 증가 | 검사 없이 증가 |
| `tenant_id` | 10 | 사용하지 않음 | 검사 후 증가 |
| `tenant_id`와 `preferred_username` 조합 | 3 | 사용하지 않음 | 검사 후 증가 |

예를 들어 같은 초에 같은 IP에서 `minji.kim`이 3건을 보내면 익명 요청은 2건 더 통과한다. 그 뒤 익명 요청은 429를 받지만 `daniel.cho`는 계속 요청할 수 있다. [공유 IP 정책](../loadshed/quota/main.go)은 [Valkey 스크립트](../loadshed/quota/admit.lua) 한 번으로 모든 한도를 검사하고 허용한 요청만 집계한다. 인증 단계에서 거절되거나 RLS에서 429를 받은 요청은 어느 카운터도 올리지 않는다. 허용 후 발생한 백엔드 오류는 집계에 남는다. 여러 RLS 인스턴스가 같은 Valkey를 사용한다. 카운터는 Valkey의 시각을 기준으로 다음 초가 시작될 때 만료되며 RLS를 재시작해도 유지된다.

[`app-quota` 라우트](../config/resource/shared-ip.yaml)의 `session` 규칙은 ID 토큰 쿠키가 있는 요청을 기존 OIDC 정책으로 보낸다. Envoy가 세션을 검증하고 암호화된 쿠키에서 ID 토큰을 꺼내 JWT를 검증한다. 세션이 유효하지 않으면 로그인 화면으로 리다이렉트한다. 쿠키가 없으면 `guest` 규칙이 적용된다. 두 규칙은 동일한 라우트 키를 보낸다.

## 공개 정적 경로

[`app-static` 라우트](../config/resource/app.yaml)는 `/robots.txt`와 `/favicon.ico`를 `Exact`로, `/static/`을 `PathPrefix`로 매칭한다. 로그인 여부와 관계없이 OIDC를 건너뛰고 세 경로를 합산해 IP당 초당 1,000건까지 허용한다. `/quota`와는 별도로 집계한다. HTTPbun의 `/robots.txt`는 200을 반환하고 존재하지 않는 파일은 404를 반환한다.

공유 IP 정책은 Envoy의 `remote_address`에서 아래 대역을 계산한다. IPv4 매핑 IPv6 주소는 IPv4로 처리한다. 하나라도 한도에 도달하면 429와 `Retry-After: 1`을 반환하고 어느 카운터도 올리지 않는다.

| 주소 체계 | 1,000건/초 | 2,000건/초 | 4,000건/초 | 8,000건/초 |
| --- | --- | --- | --- | --- |
| IPv4 | `/32` | `/25` | `/24` | — |
| IPv6 | `/128` | `/64` | `/56` | `/48` |

예를 들어 같은 초에 `192.0.2.1`과 `192.0.2.2`가 각각 1,000건을 쓰면 같은 `/25`의 `192.0.2.3`도 차단된다. `192.0.2.128`은 다른 `/25`에 속하므로 남은 `/24` 한도 안에서 요청할 수 있다.

## 자동 검증

```sh
podman compose run --rm --no-deps tests python -m tests.verify_login
```

[로그인 테스트](../tests/verify_login.py)는 같은 IP에서 익명 요청과 여러 로그인 사용자의 요청을 섞어 세 한도를 검증한다.
위조한 헤더를 보내도 검증된 클레임만 전달되는지 확인한다. 인증 쿠키는 제거하고 일반 쿠키는 유지하는지도 검사한다.
