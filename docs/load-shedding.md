# Load Shedding — 라우트와 테넌트별 부하 차단

[Honeybadger의 사례](https://www.honeybadger.io/blog/load-shedding/)에서는 한 고객의 트래픽이 갑자기 늘면서 같은 서버를 쓰는 다른 고객의 요청까지 실패했다. 한 테넌트가 공유 자원을 과도하게 써서 다른 테넌트에 영향을 주는 [Noisy Neighbor](https://system-pattern-atlas.turastory.com/concepts/noisy-neighbor) 문제다. 요청 건수가 거의 그대로여도 큰 요청 본문이 몰리면 CPU가 포화됐다. 서버를 추가하는 동안 누구의 요청을 먼저 거절해야 다른 고객이 계속 서비스를 쓸 수 있을까?

이 실험에서는 평소 요청을 많이 보내는 `steady`와 요청이 갑자기 늘어난 `flash`가 같은 백엔드를 쓴다. 과부하 시 `flash`의 요청량이 `steady`보다 적어도 `flash`의 `/ingest`만 먼저 차단되는지 확인한다. `steady`의 `/ingest`와 `flash`의 `/profile`은 계속 통과해야 한다.

## Honeybadger의 방식과 이번 실험의 범위

Honeybadger에서는 [각 수집 서버가 독립적으로](https://www.honeybadger.io/blog/load-shedding/#under-the-hood) CPU 사용률을 보고 차단 시점을 정한다. 차단 단위는 앱이 데이터를 보낼 때 쓰는 키(ingestion key)다. 같은 고객의 다른 키나 여유가 있는 다른 서버에서는 요청을 계속 받을 수 있다.

[최종 구성](https://www.honeybadger.io/blog/load-shedding/#bringing-it-all-together)에서는 서버마다 거절한 요청 수를 집계해 자동 증설에 사용한다. 요청을 곧바로 거절하면 지연 시간과 서버 오류율이 낮게 유지돼 과부하를 놓치기 쉽다. 차단 건수는 그동안 처리하지 못한 수요를 보여 준다.

이 PoC에서는 백엔드 한 대가 부하를 보고하고 외부 요청 제한 서비스 하나가 차단 여부를 결정한다. 브라우저에서 [요청 제한](https://system-pattern-atlas.turastory.com/patterns/rate-limiting)을 시험할 때는 정해진 횟수를 넘기면 요청이 차단되는지 본다. 부하 테스트에서는 [부하 차단](https://system-pattern-atlas.turastory.com/patterns/load-shedding) 정책이 CPU 사용률에 따라 일부 요청을 거절하는지 확인한다. 서버별로 판정을 분리하고 차단 건수에 따라 서버를 늘리는 단계는 아직 구현하지 않았다.

## 요청을 구분하는 기준

Envoy는 요청을 백엔드로 보내기 전에 외부 요청 제한 서비스(Rate Limit Service, RLS)에 요청을 허용할지 묻는다. 이때 라우트 식별자와 JWT에서 읽은 `tenant_id`를 한 묶음으로 보낸다. 이 묶음을 RLS에서는 descriptor라고 부른다. 이 실험에서 요청을 구분하는 키는 `(HTTPRoute, tenant_id)`다.

사용자별로 요청을 제한하려면 JWT 매핑의 `claim: tenant_id`를 `claim: sub`로 바꾼다. 서로 다른 발급자가 같은 `sub`를 쓸 수 있으므로 여러 발급자의 토큰을 받는 서비스는 `iss`도 키에 포함해야 한다.

[빠른 실행](../README.md#빠른-실행)으로 Gateway를 띄운 뒤 아래 명령을 실행해 로컬 부하 테스트와 OIDC 로그인을 검증한다. RLS 이미지를 빌드할 때는 Go 단위 테스트도 실행한다.

```sh
podman compose run --rm --no-deps tests
```

## Envoy에서 RLS로 보내는 키

부하 테스트 라우트는 Bearer 토큰을 검증한다. 브라우저 로그인과 인증 헤더 처리 과정은 [OIDC 인증 데모](oidc.md)를 참고한다.

1. `SecurityPolicy.jwt`가 JWKS, 발급자, audience로 토큰을 검증한다. `claimToHeaders`는 검증한 `tenant_id`를 `Proxy-Identity-Tenant`에 넣는다. 필수 값이 없으면 RBAC가 403을 반환한다.
2. `BackendTrafficPolicy.rateLimit.global`에서 `shared: false`와 `proxy-identity-tenant` 헤더의 `type: Distinct`를 지정한다. Envoy Gateway(EG)가 라우트 식별자와 검증된 클레임을 **같은** descriptor에 넣는다. 컨테이너에서 `https://load.poc.localhost/ingest`를 요청하면 `ShouldRateLimit`은 다음 값을 받는다.

   ```text
   domain = poc/example/https
   route_id = httproute/poc/ingest/rule/0/match/0/load_poc_localhost
   descriptors[0].entries = [(route_id, route_id), (rule-0-match-0, flash)]
   ```

3. RLS가 `OK`를 반환하면 Envoy는 요청을 업스트림으로 보낸다. `OVER_LIMIT`이면 429로 응답한다. 적응형 정책은 `Retry-After: 2`도 보낸다. RLS 호출에 실패하면 Envoy가 503을 반환한다.

부하 실험의 각 HTTPRoute에는 매칭 규칙이 하나씩 있다. 기본 RLS는 EG가 생성한 식별자 전체를 키로 사용한다. 적응형 RLS는 이 테스트의 `poc` 네임스페이스와 첫 번째 헤더 선택자를 확인한 뒤 같은 HTTPRoute의 규칙을 라우트 이름으로 묶는다. [JWT 및 라우트](../config/resource/routes.yaml) · [EG v1.10 변환 코드](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/ratelimit.go)

## EG 기본 설정과 패치 범위

고정 한도와 적응형 차단 모두 `EnvoyGateway.rateLimit`으로 전역 요청 제한 기능을 켠다. EG는 이 설정을 바탕으로 HTTP 필터와 라우트별 descriptor, RLS 설정을 생성한다.

Compose의 `rls`는 [공식 RLS의 Go 패키지](https://github.com/envoyproxy/ratelimit/tree/a7a61514108a/src)와 PoC 정책을 [한 프로세스](../loadshed/server.go)에서 실행한다. Envoy는 모든 요청에 `ratelimit_cluster`를 사용한다. [정책 선택 코드](../loadshed/dispatch.go)가 `app-quota` 도메인은 공유 IP 정책으로, 부하 실험의 `ingest`와 `profile`은 적응형 정책으로 보낸다. 나머지는 원본 요청을 공식 `ShouldRateLimit`에 전달한다. 공식 정책은 xDS와 Valkey를 사용한다. `/quota`와 정적 경로는 같은 Valkey에서 `poc:quota:`로 시작하는 별도 키를 공유한다. ORCA와 Pod CPU 실험의 관측값과 차단 상태는 각 프로세스에서 관리한다.

Host provider는 RLS 프로세스를 시작하지 않으므로 Compose에서 따로 실행한다. 시작 로그에 `create/update ratelimit infrastructure is not supported yet for host infrastructure`가 남아도 EG의 xDS 서버는 계속 동작한다. [Gateway 설정](../gateway/config.yaml) · [Host provider 구현](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/infrastructure/host/ratelimit_infra.go)

Envoy는 1초마다 로컬 백엔드의 [DNS 조회](https://system-pattern-atlas.turastory.com/concepts/dns-resolution)를 수행한다. Compose 컨테이너를 다시 만들 때 바뀐 IP를 빠르게 찾기 위해서다.
`dnsRefreshRate: 1s`와 `respectDnsTtl: false`는 [RLS](../gateway/config.yaml)의 `rateLimit.serviceSettings.dns`,
[HTTPbun Service](../config/resource/example-httpbun.yml)와 [로컬 IdP 라우트](../config/resource/oidc-local.yaml)를 대상으로 하는 `BackendTrafficPolicy`에 적용한다. HTTPbun을 사용하는 모든 라우트는 [하나의 클러스터](poc-infra.md#httpbun-동시-요청-제한)에서 DNS 조회 결과를 공유한다.
OIDC 토큰 요청과 JWT 공개 키 조회는 별도 클러스터를 사용하므로 `SecurityPolicy`의 각 `backendSettings`에도 같은 값을 지정한다.
외부 백엔드는 EG 기본값에 따라 DNS 응답의 TTL을 따른다.

| 용도 | RLS용 패치 |
| --- | --- |
| `/ingest`와 `/profile`의 고정 한도 + OIDC | 0개. 공식 RLS가 EG의 xDS에서 고정 한도를 구독한다. Envoy도 EG가 생성한 `ratelimit_cluster`로 연결한다. |
| [공유 IP 한도](oidc.md#공유-ip-한도)와 [정적 경로](oidc.md#공개-정적-경로) | [라우트 패치](../config/resource/shared-ip.yaml)로 기존 필터의 도메인과 descriptor만 지정한다. |
| 적응형 차단 | [완료 시점 패치](../config/resource/rls-patch.yaml)로 수신 바이트와 ORCA 보고서를 전달한다. 같은 정책에서 모든 리스너의 RLS 오류 코드를 503으로 설정한다. |

`XDSNameSchemeV2`에서 `tcp-80`의 RouteConfiguration 이름은 `http-80`이다. `tcp-443`과 HTTP/3의 `udp-443`은 모두 `poc/example/https`를 구독한다. 두 RouteConfiguration에서 완료 시점 패치는 `load.poc.localhost` 가상 호스트에만 적용한다. [EG v1.10 이름 규칙](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/listener.go#L595-L617)

`targetRef`는 Gateway를 지정한다. `jsonPatches[].name`에는 그 Gateway에 속한 xDS 리소스의 정확한 이름이 필요하다. [EG는 RouteConfiguration 이름이 정확히 일치하는지 확인한다](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/translator.go#L1441-L1454).

EG v1.10의 `cost.response`는 수치 또는 동적 메타데이터 하나를 지원한다. 실제 스트림의 `%BYTES_RECEIVED%`와 ORCA 원문을 함께 보내는 데에만 라우트 패치를 사용했다. 참조 RLS와 EG는 xDS 연결에 mTLS를 쓴다. [초기화 스크립트](../init-local.sh)가 Gateway 이미지에서 `envoy-gateway certgen`을 실행하면 [Toolbox](../bootstrap/certs.sh)가 kcp Secret에서 RLS 인증서·개인 키·CA를 꺼내 저장한다. RLS 컨테이너의 `/run/secrets/rls/`에는 이 파일들이 담긴 `rls-keys` 볼륨을 읽기 전용으로 마운트한다. [적응형 패치](../config/resource/rls-patch.yaml) · [Compose 구성](../compose.yaml) · [EG 비용 API](https://github.com/envoyproxy/gateway/blob/v1.10.1/api/v1alpha1/ratelimit_types.go)

[RLS의 ExternalName Service](../config/resource/rls.yaml)는 `grpc` 포트를 선언한다. EG v1.10은 [이름이 `http`인 포트가 있을 때](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/globalresources.go#L78-L104) RLS용 EndpointSlice를 조회해 정적 엔드포인트를 사용한다. 이 구성에서는 `ratelimit_cluster`가 `envoy-ratelimit.envoy-gateway-system.svc.cluster.local:8081`을 DNS로 조회하므로 Compose에서 해당 별칭을 RLS에 지정한다.

## 고정 한도와 CPU 기반 차단

**기본 RLS**는 `(HTTPRoute, tenant_id)` 조합마다 초당 3회까지 요청을 허용한다. 같은 테넌트의 사용자는 라우트별 한도를 공유한다. 매초 카운터가 초기화되므로 같은 초의 네 번째 요청부터 429를 반환하고 다음 초에는 다시 허용한다.

[고정 한도 정책](../config/resource/kubernetes-fixed-quota.yaml)은 `/ingest`와 `/profile`에 테넌트별 한도를 적용한다. [브라우저에서 한도 확인하기](oidc.md#라우트별-한도-확인하기)

### 백엔드 부하를 측정하는 방법

테스트가 `/metrics/rls.sock` Unix 소켓에서 ORCA 또는 Pod CPU 모드를 켜고 종료 시 해제한다. 이 소켓으로 적응형 정책의 상태도 조회한다. 실험이 꺼져 있으면 부하 실험용 인증 요청은 503을 받는다. 앱의 일반 정책과 공유 IP 정책은 계속 동작한다.

백엔드는 응답 헤더에 부하 정보를 담아 보낸다. 이때 쓰는 보고서 형식이 ORCA(Open Request Cost Aggregation)다. 테스트 백엔드는 측정 구간 동안 프로세스가 쓴 CPU 시간을 경과 시간으로 나눠 1코어 기준 사용률을 구한다. 같은 구간의 초당 요청 수도 보고한다. 아래 예시의 CPU 사용률은 92%다.

```http
endpoint-load-metrics: JSON {"cpu_utilization":0.92,"rps_fractional":12.0}
```

1. `BackendTrafficPolicy.loadBalancer.type: BackendUtilization`이 ORCA 보고서를 엔드포인트 가중치에 사용한다. EG는 기본적으로 ORCA 헤더를 제거하므로 `keepResponseHeaders: true`를 지정한다. 그러면 라우트의 Lua 응답 필터가 헤더를 동적 메타데이터에 복사한 뒤 클라이언트 응답에서 제거할 수 있다. [부하 분산 설정](../config/resource/orca.yaml) · [EG v1.10 BackendUtilization](https://github.com/envoyproxy/gateway/blob/v1.10.1/site/content/en/v1.10/tasks/traffic/backend-utilization.md)
2. 스트림이 끝나면 Envoy는 RLS에 처리 결과를 알린다. 기존 descriptor에 `(orca, 보고서)` 항목을 추가하고 `hits_addend`에 수신한 바이트 수를 담는다.

백엔드의 CPU 사용률은 응답을 받아야 알 수 있다. 그래서 RLS는 **이전 요청에서 수집한 부하 정보**로 새 요청을 허용할지 판단한다. 이 PoC는 응답 헤더의 JSON에서 0~1 사이의 CPU 값을 읽는다. 클라이언트가 보낸 요청 헤더, 누락된 값, 형식이 잘못된 값은 CPU 표본에서 제외한다.

### 어떤 요청부터 차단하는가

적응형 RLS는 CPU 사용률 표본을 1초에 최대 한 번 반영해 지수가중이동평균(EWMA, 가중치 0.35)을 갱신한다. 평균이 85%를 넘으면 차단할 `(HTTPRoute, tenant_id)` 조합을 고른다.

이 실험에서는 적응형 RLS 한 대가 같은 백엔드로 향하는 **`/ingest`와 `/profile`의 후보를 한꺼번에 비교한다.** 브라우저 앱의 고정 한도 요청은 이 계산에서 제외한다.

1. 아직 차단하지 않은 키별로 요청 수와 수신 바이트 수를 직전 구간과 비교한다. 한 구간은 기본 60초이며 통합 테스트에서는 10초다. 값이 줄거나 그대로면 해당 지표의 증가분은 0이다.
2. 두 라우트의 모든 후보를 대상으로 요청 수와 수신 바이트 수의 증가분을 각각 합산한다. 각 키의 증가분을 해당 합계로 나눠 비중을 구한다. 합계가 0이면 해당 지표의 비중도 0으로 본다.
3. 두 비중 중 큰 값을 그 키의 점수로 삼는다. 점수가 높은 키부터 차단한다.

예를 들어 `/ingest`에서 테넌트 A와 B의 트래픽만 늘었다고 하자. 다른 키의 증가분은 모두 0이다.

| 키 | 요청 수 증가분 | 수신량 증가분 | 차단 점수 |
| --- | ---: | ---: | ---: |
| `(ingest, A)` | 80건 (80%) | 10MB (10%) | 80% |
| `(ingest, B)` | 20건 (20%) | 90MB (90%) | 90% |

수신량 증가분 100MB 중 B가 90MB를 차지하므로 `(ingest, B)`를 먼저 차단한다.

같은 구간에 `(profile, C)`의 요청 수는 그대로이고 수신량만 100MB 늘었다면 어떻게 될까? 전체 수신량 증가분이 200MB가 되면서 B의 비중은 45%로 줄고 C의 비중은 50%가 된다. A는 여전히 요청 수 증가분의 80%를 차지하므로 이번에는 **`(ingest, A)`를 먼저 차단한다.** 이때도 A의 `/profile` 요청은 통과한다.

두 구간을 비교할 이력이 부족하면 최근 구간의 요청 수와 수신량을 기준으로 순위를 매긴다. 트래픽이 늘어난 키만으로 차단 후보가 부족할 때도 같은 방식으로 나머지 후보를 고른다.

### 차단 범위와 해제 조건

처음에는 키 1개를 차단한다. 평균이 계속 85%를 넘으면 7초마다 1개, 2개, 4개 순으로 더 차단한다. 평균이 65~85%이면 기존 차단을 유지하고 새로 차단하지 않는다. 평균이 65% 미만으로 떨어지면 차단을 모두 해제한다. [Honeybadger 원문](https://www.honeybadger.io/blog/load-shedding/) · [PoC RLS](../loadshed/policy.go)

요청이 백엔드에 도달해야 새 보고서를 받을 수 있다. 첫 표본을 받기 전에는 요청을 허용한다. 유효한 보고서가 5초간 끊기면 차단과 CPU 평균을 초기화해 트래픽을 다시 받는다. 운영 시에는 목표 복구 시간과 실제 보고 주기에 맞춰 이 값을 정해야 한다. 적응형 RLS가 응답할 수 없으면 Envoy는 503을 반환한다.

업로드 중에 받은 바이트는 스트림이 끝날 때 순위에 반영한다. 완료 통지는 비동기이므로 RLS 장애 중 누락될 수 있다. [Envoy v1.40 API](https://github.com/envoyproxy/envoy/blob/v1.40.2/api/envoy/config/route/v3/route_components.proto)

## 검증 항목

[통합 테스트](../tests/verify.py)는 연속된 두 구간에 `steady`의 요청을 22건씩 보낸다. 두 번째 구간에만 `flash`의 요청을 추가하고 CPU 부하를 일으킨다. `flash` 테넌트의 다른 사용자가 같은 라우트에 요청해도 차단이 유지돼야 한다. CPU가 회복된 뒤에는 같은 요청이 다시 통과해야 한다.

[정책 단위 테스트](../loadshed/policy_test.go)에서는 요청 수가 그대로인데 수신 바이트만 늘어난 경우도 확인한다.

| 조건 | 기대 결과 |
| --- | --- |
| 평상시, 정상 JWT | 두 라우트 모두 200 |
| CPU 과부하 상태에서 급증한 트래픽이 고정 트래픽보다 적을 때 | `(ingest, flash)`만 429. `(ingest, steady)`, `(profile, flash)`는 200 |
| 서명된 토큰의 테넌트는 그대로 두고 `sub`와 클라이언트가 보낸 헤더만 변경 | 같은 라우트에서 해당 테넌트의 요청을 계속 차단 |
| CPU 회복 | `(ingest, flash)`도 200 |
| 토큰 누락·서명 오류·만료·발급자 불일치 | 401, RLS 호출 없음 |
| audience 불일치 또는 클레임 누락 후 동명 헤더 제출 | 403, RLS 호출 없음 |
| 같은 키로 HTTPS 8,192바이트, HTTP 31바이트 POST | 완료 통지로 8,192바이트, 이어서 누적 8,223바이트 기록 |
| 백엔드가 보고서를 생략하고 클라이언트가 같은 이름의 헤더 제출 | 완료 descriptor에 수신 바이트만 기록 |
| 적응형 정책 비활성화 | 유효 토큰은 503, 토큰 누락은 401 |
| Alice가 OIDC로 로그인해 같은 초에 `/ingest`에 네 번 요청 | 차례로 200, 200, 200, 429. Alice의 `/profile`과 다른 테넌트에 속한 Bob의 `/ingest`는 모두 200. 다음 초에는 Alice의 `/ingest`도 200 |

부하 실험에서는 두 라우트가 같은 백엔드 한 개로 요청을 보낸다. RLS 인스턴스 한 개가 두 라우트의 요청을 차단할지 결정한다. 테스트는 생성된 업스트림 클러스터의 [부하 분산 정책](https://system-pattern-atlas.turastory.com/concepts/lb-algorithms)과 ORCA 기반 차단·복구를 확인한다. 여러 엔드포인트에 가중치대로 트래픽이 분산되는지, 운영 환경에서 요청을 얼마나 처리할 수 있는지는 검증하지 않았다.

## 다음 실험 — 서버별 판정과 자동 증설

Honeybadger의 최종 구성을 검증하려면 다음 세 가지를 확인해야 한다.

1. **서버별 차단** — 백엔드 한 대에만 부하를 걸었을 때 같은 키의 요청이 여유 있는 다른 서버에서는 통과하는가?
2. **차단 건수에 따른 증설** — 응답 지연과 서버 오류율이 낮아도 과부하로 거절한 요청이 늘면 서버를 추가하는가? 이때 고정 한도를 초과해 발생한 429는 집계에서 제외한다.
3. **증설 후 복구** — 유입량을 그대로 유지해도 새 서버가 트래픽을 분담하면 CPU 사용률과 차단 건수가 줄어드는가? 그동안 다른 테넌트의 요청은 얼마나 성공했는가?

## Kubernetes Pod CPU로 차단하기

두 라우트가 공유하는 백엔드 풀의 CPU 사용률을 kcp에서 읽어 같은 차단 정책에 넣는다. [테스트](../tests/verify_metrics.py)가 공유 볼륨의 `/metrics/load`에 부하 상태를 지정하면 [mock-metrics](../mock-metrics/main.go)가 조회할 때마다 Pod 두 개의 표본을 생성한다. 실제 요청은 기존 로컬 백엔드 한 대로 간다. 이 실험은 서버별 트래픽 분산이나 실제 컨테이너 CPU 측정까지 검증하지 않는다.

전체 테스트에 이 실험도 포함된다. [빠른 실행](../README.md#빠른-실행) 후 Pod CPU 실험만 실행하려면 아래 명령을 쓴다.

```sh
podman compose exec toolbox kubectl get --raw /apis/metrics.k8s.io/v1beta1/namespaces/poc/pods
podman compose run --rm --no-deps tests python -m tests.verify_metrics
```

toolbox 초기화가 끝나면 조회 결과에 `origin-a`와 `origin-b`가 보인다. 다른 부하 실험과는 적응형 정책의 상태를 공유하므로 한 번에 하나만 실행한다.

### CPU 집계와 만료

[수집기](../loadshed/metrics.go)는 별도 고루틴에서 1초마다 `shedding-origin`의 EndpointSlice, Pod, PodMetrics 목록을 읽는다. 요청 처리 중에는 kcp를 호출하지 않는다. 이때 RLS는 완료 통지에서 수신 바이트만 반영한다. ORCA는 계속 Envoy의 부하 분산에 쓸 수 있다.

1. 준비된 엔드포인트의 `targetRef.uid`로 Pod를 찾고 `PodMetrics.metadata.uid`가 일치하는지 확인한다. 풀의 구성이나 CPU 예산이 바뀌면 기존 평균과 차단을 초기화한다.
2. 각 Pod에서 `app` 컨테이너의 CPU limit을 예산으로 쓴다. limit이 없으면 Pod의 `poc.localhost/cpu-budget` 주석을 사용한다. 둘 다 없으면 집계에서 제외한다. 사이드카 사용량도 제외한다.
3. 대상 Pod 모두에 새 표본이 있으면 사용량의 합을 예산의 합으로 나눈다. `origin-a`가 500m 중 350m, `origin-b`가 1코어 중 1코어를 쓰면 풀 사용률은 **1,350m / 1,500m = 90%**다. 첫 표본부터 85%를 넘으므로 가장 많이 증가한 키를 차단한다.
4. 관측 구간(`window`)은 0초 초과 5초 이하로 제한한다. 중복·과거·미래 표본과 일부 Pod의 값만으로는 차단을 늘리지 않는다. 마지막 집계에서 가장 오래된 `timestamp`로부터 5초가 지나면 다음 요청부터 차단을 해제한다.

`frozen`에서는 90% 표본 한 개를 같은 시각으로 반복해서 반환한다. 테스트는 `(ingest, flash)`만 429가 되고 표본이 만료되면 200으로 돌아오는지 확인한다. 이어 `full`로 100% 부하를 주고 차단되면 파일을 지워 0%로 복구한다. 이동평균이 65%일 때는 차단을 유지하고 42.25%가 되면 해제한다.

### 실제 클러스터와의 차이

kcp에서는 [가상 리소스](poc-infra.md#podmetrics-가상-리소스)를 통해 `metrics.k8s.io/v1beta1`의 Pod 목록을 조회할 수 있다. [Metrics Server](https://github.com/kubernetes-sigs/metrics-server)는 기본 수집 주기가 15초이므로 실제 도입 시 관측 구간과 만료 시간을 늘리고 Pod 식별 정보도 확인해야 한다.
