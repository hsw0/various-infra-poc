# 라우트와 JWT 클레임별 요청 한도

한 테넌트가 `/ingest`의 분당 요청 한도를 다 써도 `/profile`과 다른 테넌트의 요청에는 영향을 주지 않는지 확인한다.

Envoy는 요청을 백엔드로 보내기 전에 외부 요청 제한 서비스(Rate Limit Service, RLS)에 요청을 허용할지 묻는다. 이때 라우트 식별자와 JWT에서 읽은 `tenant_id`를 한 묶음으로 보낸다. 이 묶음을 RLS에서는 descriptor라고 부른다. 이 실험에서 요청을 구분하는 키는 `(HTTPRoute, tenant_id)`다.

[빠른 실행](../README.md#빠른-실행)으로 Gateway를 띄운 뒤 아래 명령으로 OIDC 로그인과 요청 한도를 검증한다.

```sh
podman compose run --rm --build --no-deps tests
```

## Envoy에서 RLS로 보내는 키

1. `SecurityPolicy.jwt`가 JWKS, 발급자, audience로 토큰을 검증한다. 클라이언트가 보낸 `x-shed-tenant` 헤더는 인증 필터가 지운다. `claimToHeaders`는 검증한 `tenant_id`를 이 헤더에 넣는다. 필수 값이 없으면 RBAC가 403을 반환한다.
2. `BackendTrafficPolicy.rateLimit.global`에서 `shared: false`와 `x-shed-tenant` 헤더의 `type: Distinct`를 지정한다. Envoy Gateway(EG)가 라우트 식별자와 검증된 클레임을 **같은** descriptor에 넣는다.
3. RLS가 `OK`를 반환하면 Envoy는 요청을 업스트림으로 보낸다. `OVER_LIMIT`이면 429로 응답한다. RLS에 연결할 수 없으면 500을 반환한다.

각 HTTPRoute에는 매칭 규칙이 하나씩 있다. 기본 RLS는 EG가 생성한 식별자 전체를 키로 사용한다.

## EG 기본 설정

`EnvoyGateway.rateLimit`으로 전역 요청 제한 기능을 켠다. EG는 이 설정을 바탕으로 HTTP 필터와 라우트별 descriptor, RLS 설정을 생성한다.

Host provider는 RLS 프로세스를 시작하지 않으므로 Compose에서 따로 실행한다. 시작 로그에 `create/update ratelimit infrastructure is not supported yet for host infrastructure`가 남아도 EG의 xDS 서버는 계속 동작한다. [Gateway 설정](../gateway/config.yaml) · [Host provider 구현](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/infrastructure/host/ratelimit_infra.go)

[Gateway 설정](../gateway/config.yaml)의 `rateLimit.serviceSettings.dns`는 `dnsRefreshRate: 1s`, `respectDnsTtl: false`로 지정했다. Envoy가 `ratelimit_cluster`만 1초마다 조회한다. 다른 백엔드의 DNS 설정은 유지한다. [EG v1.10 서비스 설정](https://github.com/envoyproxy/gateway/blob/v1.10.1/api/v1alpha1/envoygateway_types.go#L782-L800)

| 용도 | RLS용 패치 |
| --- | --- |
| 고정 한도 + OIDC | 0개. 공식 RLS가 EG의 xDS에서 고정 한도를 구독한다. Envoy도 EG가 생성한 `ratelimit_cluster`로 연결한다. |

File provider의 오프라인 컨트롤러는 시작할 때 자체 CA와 Envoy 클라이언트 Secret을 만든다. Gateway 시작 스크립트는 `certgen --local`로 인증서를 발급한 뒤 `envoy-gateway-system/envoy` Secret에 담아 Gateway 전용 tmpfs에 저장한다. File provider가 이 Secret을 읽으면 Envoy와 참조 RLS가 같은 CA를 신뢰하게 된다. [시작 스크립트](../gateway/start.sh) · [EG 오프라인 컨트롤러](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/provider/kubernetes/controller_offline.go)

## 라우트와 테넌트별 한도

**기본 RLS**는 `(HTTPRoute, tenant_id)` 조합마다 분당 2회까지 요청을 허용한다. 같은 테넌트의 사용자는 라우트별 한도를 공유한다. 예를 들어 `/ingest` 한도를 다 쓴 뒤 새 세션에서 같은 테넌트로 로그인해도 시계의 분이 바뀔 때까지 `/ingest`는 429를 반환한다.

[mock IdP](../mockidp/config.json)는 `alice`와 `bob`에게 각각 `tenant-alice`와 `tenant-bob`을 발급한다. 로그인 테스트는 이전 실행의 요청 수가 누적되지 않도록 매번 두 로그인 이름에 고유한 접미사를 붙인다. 이 접미사는 `tenant_id`에도 포함된다.

Envoy가 인증 코드를 교환하고 `forwardIDToken`으로 ID 토큰을 전달하면 JWT 필터가 IdP의 `/poc/jwks`에서 받은 공개 키로 서명을 검증한다. 발급자와 audience `shedding-client`도 확인한다. [OIDC 정책](../config/resource/oidc-local.yaml) · [고정 한도 정책](../config/resource/kubernetes-fixed-quota.yaml)

[앱의 /profile](../config/resource/app.yaml)은 HTTPbun의 `/headers`로 연결된다. `SecurityPolicy.jwt`의 `claimToHeaders`가 검증된 `sub`와 `tenant_id`를 각각 `X-Poc-Sub`와 `X-Shed-Tenant`로 전달한다. 클라이언트가 이 헤더에 다른 값을 넣어 보내도 JWT 필터가 검증한 클레임 값으로 덮어쓴다. `sub`는 로그인 사용자를 확인하는 용도이며 고정 한도의 키는 계속 `(HTTPRoute, tenant_id)`다.

[앱 라우트](../config/resource/app.yaml)는 `app-ingest`와 `app-profile`이다. 브라우저와 JWT 검증기가 사용하는 발급자는 `https://idp.poc.localhost:8443/poc`이다. 토큰 교환과 JWKS 조회는 `backendRefs`로 mock IdP에 직접 연결한다. `BackendTLSPolicy`가 bootstrap이 만든 CA로 `mock-idp.poc.svc.cluster.local`을 검증한다. [로그인 테스트](../tests/verify_login.py)

## 검증 항목

| 조건 | 기대 결과 |
| --- | --- |
| Alice가 OIDC로 로그인해 시계의 분이 바뀌기 전에 `/ingest`에 세 번 요청 | 차례로 200, 200, 429. Alice의 `/profile`과 다른 테넌트에 속한 Bob의 `/ingest`는 모두 200 |
| `/profile` 요청에 임의의 `X-Poc-Sub`와 `X-Shed-Tenant` 설정 | HTTPbun은 로그인한 사용자의 `sub`와 `tenant_id`를 받는다. ID 토큰과 세션 쿠키도 확인할 수 있다. |
