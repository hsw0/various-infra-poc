# 고객별 요청 한도와 과부하 차단

두 고객이 같은 수집 서버를 씁니다. `steady`는 평소에도 요청을 많이 보냅니다. `flash`는 배치 작업을 시작하자 전송량이 급증했습니다. 서버가 바쁠 때 **`flash`의 수집 요청만 잠시 멈추고 `steady`의 수집 요청과 두 고객의 계정 조회는 계속 처리할 수 있을까요?**

게이트웨이 운영자는 테스트 앱에서 어떤 요청이 거절되는지, 언제부터 다시 요청을 보낼 수 있는지 확인합니다. 직원 포털과 [사내 앱의 로그인 정책](poc-infra.md#사내-앱의-라우트와-로그인-정책)에는 아래 한도를 적용하지 않습니다.

## 고정 한도와 CPU 기반 차단

`/ingest`로 요청을 보내도 호스트에 따라 정책이 달라집니다. 두 실험 모두 JWT의 `tenant_id`로 고객을 구분합니다.

| 실험 | 대상 | 언제 429가 나오나요? | 다시 요청할 때 |
| --- | --- | --- | --- |
| [고정 한도](oidc.md#라우트별-한도-확인하기) | 브라우저에서 `app.poc.localhost`에 로그인 | 같은 테넌트가 같은 라우트로 1초 동안 보낸 요청 중 네 번째부터 | 다음 초부터 허용. `Retry-After: 1` |
| [백엔드 CPU](#백엔드-부하를-측정하는-방법) | 테스트 컨테이너에서 `load.poc.localhost` 호출 | CPU 이동평균이 85%를 넘으면 트래픽이 급증한 라우트와 테넌트 조합부터 차단 | 평균이 65% 미만이면 해제. 차단 중에는 `Retry-After: 2` |
| [모의 Pod CPU](#kubernetes-pod-cpu로-차단하기) | 위 테스트의 CPU 사용량을 Kubernetes PodMetrics에서 읽도록 변경 | 같은 차단 기준을 백엔드 풀에 적용 | 표본이 5초간 갱신되지 않은 경우에도 해제 |

[고정 한도 정책](../gateway/config/limits/kubernetes-fixed-quota.yml)은 테넌트마다 `/ingest`와 `/profile`에 각각 초당 3건을 허용합니다. 같은 테넌트의 직원들은 한도를 공유합니다. [사무실 IP를 공유하는 경우](oidc.md#공유-ip-한도)는 `/quota`에서 별도로 시험합니다.

## 검증 항목

[게이트웨이 빠른 실행](gateway.md#빠른-실행)을 마친 뒤 [전체 검사](gateway.md#자동-검증과-종료)를 실행하거나 아래 명령으로 [백엔드 CPU 실험](../tests/verify.py)만 실행합니다. 각 테스트는 `/metrics/rls.sock`을 통해 CPU 사용량을 읽을 곳을 지정합니다. 테스트가 끝나면 정책을 끕니다. 한 번에 한 실험만 실행하세요.

```sh
./poc kubectl -n tests exec deployment/tests -- python -m tests.verify
```

`steady`는 첫 번째 구간과 두 번째 구간에 `/ingest`로 각각 22건을 보냅니다. 두 번째 구간에는 `flash`도 요청 7건과 CPU 부하를 일으키는 요청 1건을 보냅니다. 출력에서 `HOT`과 `Recovered`를 찾아 아래 결과와 비교하세요.

| 조건 | 예상 결과 |
| --- | --- |
| 평상시 유효한 토큰 | 두 라우트 모두 200 |
| CPU 과부하 | `(ingest, flash)`만 429. `(ingest, steady)`와 `(profile, flash)`는 200 |
| `flash` 소속의 다른 사용자로 변경 | 같은 라우트에서는 계속 429. 검증된 테넌트를 기준으로 판정 |
| CPU 회복 | `(ingest, flash)`도 200 |
| 토큰 누락, 서명 오류, 만료, 발급자 불일치 | 401. 요청 제한 서비스(RLS)를 호출하지 않음 |
| 토큰 대상 불일치 또는 테넌트 클레임 누락 | 403. RLS를 호출하지 않음 |
| HTTPS로 8,192바이트, HTTP로 31바이트를 같은 키에 POST | 완료 통지를 받으면 누적 수신량이 8,192바이트에서 8,223바이트로 증가 |
| 백엔드가 CPU 보고를 생략 | 수신 바이트만 기록. 클라이언트가 보낸 같은 이름의 헤더는 무시 |
| 적응형 정책을 끈 뒤 부하 실험 호스트에 요청 | 토큰이 유효하면 503, 토큰이 없으면 401. 브라우저의 일반 앱 정책은 계속 동작 |

마지막에 `Adaptive policy inactive`와 함께 503이 나오는 이유는 테스트가 정책을 껐기 때문입니다. 실험 도중 503이 나왔다면 [응답 플래그](gateway-errors.md#어떤-응답을-바꾸나)로 RLS 호출 실패(`RLSE`)와 백엔드 동시 요청 한도 초과(`UO`)를 구분합니다.

## 요청을 구분하는 기준

Envoy는 백엔드로 요청을 보내기 전에 외부 요청 제한 서비스(Rate Limit Service, RLS)에 허용 여부를 묻습니다. Envoy는 RLS가 `OK`로 응답하면 요청을 전달하고 `OVER_LIMIT`이면 429를 반환합니다. [게이트웨이 설정](../gateway/config/controller/values-limits.yml)에서 RLS 호출의 제한 시간은 100ms입니다. 호출에 실패하면 요청을 거절하고 [오류 응답](gateway-errors.md)으로 503을 반환합니다.

요청을 차단하는 단위는 **라우트와 테넌트의 조합**입니다. `/ingest`와 `/profile`은 같은 서버를 쓰므로 CPU 부하가 커지면 두 라우트의 트래픽을 함께 비교해 차단할 조합을 고릅니다. 브라우저 앱에서 고정 한도를 적용하는 요청은 계산에서 제외합니다.

### 백엔드 부하를 측정하는 방법

백엔드는 ORCA(Open Request Cost Aggregation) 형식으로 부하 정보를 응답에 담습니다. 테스트 백엔드는 측정 구간에 프로세스가 사용한 CPU 시간을 그 구간의 경과 시간으로 나눕니다. 이렇게 구한 1코어 기준 사용률의 최댓값은 1로 제한합니다. 아래 보고서에서 CPU 사용률은 92%, 처리량은 초당 12건입니다.

```http
endpoint-load-metrics: JSON {"cpu_utilization":0.92,"rps_fractional":12.0}
```

1. [부하 분산 정책](../gateway/config/limits/orca.yml)이 [BackendUtilization](https://github.com/envoyproxy/gateway/blob/v1.10.1/site/content/en/v1.10/tasks/traffic/backend-utilization.md)으로 엔드포인트 가중치를 정합니다. `keepResponseHeaders: true`로 응답 필터까지 보고서를 유지합니다. Lua가 보고서를 동적 메타데이터에 복사하고 클라이언트 응답에서는 제거합니다.
2. 스트림이 끝나면 Envoy가 수신 바이트 수를 `hits_addend`에, 보고서를 `orca` 항목에 담아 RLS에 보냅니다. 요청 본문은 업로드를 마친 뒤에야 차단 순위에 반영됩니다. [완료 통지](https://github.com/envoyproxy/envoy/blob/v1.40.2/api/envoy/config/route/v3/route_components.proto)는 비동기로 보내므로 RLS에 장애가 나면 누락될 수 있습니다.
3. [RLS](../loadshed/image/main.go)는 **이전 응답에서 관측한 부하**를 보고 다음 요청을 허용할지 결정합니다. JSON 형식이 올바르고 `cpu_utilization` 값이 0~1 사이일 때만 그 값을 사용합니다. 첫 유효 표본을 받기 전에는 요청을 허용합니다.

### 어떤 요청부터 차단하는가

[정책 코드](../loadshed/image/policy.go)는 CPU 표본을 1초에 최대 한 번 반영합니다. 첫 유효 표본을 시작값으로 삼고 이후 평균은 `이전 평균 × 0.65 + 새 표본 × 0.35`로 계산합니다. 이 지수가중이동평균(EWMA)이 85%를 넘으면 차단할 조합을 고릅니다.

1. 아직 차단하지 않은 조합별로 최근 구간과 직전 구간의 요청 건수와 수신 바이트 수를 비교합니다. 감소분은 0으로 봅니다. [실험 설정](../loadshed/image/dispatch.go)에서 한 구간의 길이는 ORCA가 10초, 모의 Pod CPU가 60초입니다.
2. 요청 건수와 수신량에 대해 각각 전체 증가분 중 해당 조합이 차지하는 비율을 구합니다. 전체 증가분이 0인 지표의 비중은 0입니다.
3. 둘 중 큰 비율이 그 조합의 점수입니다. 점수가 높은 조합부터 차단합니다. 두 구간을 비교할 이력이 부족하면 최근 구간의 요청 수와 수신량으로 순위를 정합니다. 트래픽이 늘어난 조합을 모두 차단한 뒤에도 과부하가 계속되면 남은 조합도 최근 구간의 요청 수와 수신량으로 비교합니다.

| 조합 | 요청 증가분 | 수신량 증가분 | 차단 점수 |
| --- | ---: | ---: | ---: |
| `(ingest, A)` | 80건 (80%) | 10 MB (10%) | 80% |
| `(ingest, B)` | 20건 (20%) | 90 MB (90%) | 90% |

B는 A보다 요청 건수가 적게 늘었지만 전체 수신량 증가분의 90%를 차지합니다. 그래서 B를 먼저 차단합니다. [단위 테스트](../loadshed/image/policy_test.go)는 요청 건수가 그대로이고 본문만 커지는 경우도 확인합니다.

여기에 `(profile, C)`의 수신량만 100 MB 늘면 전체 수신량 증가분은 200 MB입니다. 이 중 B가 45%, C가 50%를 차지합니다. 이제 요청 건수 증가분의 80%를 차지한 A의 `/ingest`를 먼저 차단합니다. A의 `/profile`은 계속 통과합니다.

### 차단 범위와 해제 조건

| CPU 이동평균 또는 표본 상태 | 동작 |
| --- | --- |
| 85% 초과 | 처음에는 한 조합만 차단. 과부하가 계속되면 최소 7초 간격으로 1개, 2개, 4개씩 추가 차단 |
| 65~85% | 기존 차단 유지 |
| 65% 미만 | 모든 차단 해제 |
| 5초간 유효한 보고서를 받지 못함 | 차단 상태와 CPU 평균을 초기화하고 다음 요청 허용 |

모든 요청을 거절하면 백엔드에서 새 보고서가 오지 않습니다. 그래서 마지막 유효 표본에 만료 시간을 둡니다. 실제 서비스에 적용할 때는 보고 주기와 목표 복구 시간에 맞춰 이 값을 조정하세요.

## Kubernetes Pod CPU로 차단하기

CPU 실험만 할 때는 `./poc up limits`로 시작합니다. 로그인과 고정 한도까지 검증하려면 `./poc up gateway-tests`를 실행합니다. [PodMetrics 등록](poc-infra.md#podmetrics)과 모의 서버 기동은 `limits`, `gateway-tests`, `all` 중 하나를 선택할 때만 이뤄집니다.

테스트가 공유 볼륨의 `/metrics/load`에 상태를 기록하면 [모의 메트릭 서비스](../mock-metrics/image/main.go)가 그 값을 읽어 Pod 두 개의 표본을 만듭니다. 실제 요청은 로컬 백엔드 한 대에서 처리합니다. 이 실험에서는 **용량이 다른 두 Pod의 CPU 사용량을 어떻게 집계하는지, 오래된 표본이 언제 만료되는지** 확인합니다.

API 서버가 메트릭 요청을 전달할 때 쓰는 클라이언트 인증서의 이름은 클러스터마다 다릅니다. 모의 메트릭 서비스는 `kube-system/extension-apiserver-authentication` ConfigMap에 등록된 CA와 허용 이름을 모두 확인합니다.

```sh
./poc exec toolbox kubectl get --raw /apis/metrics.k8s.io/v1beta1/namespaces/mock-metrics/pods
./poc kubectl -n envoygateway-system create token cpu-reader --duration=10m |
  ./poc kubectl -n tests exec -i deployment/tests -- python -m tests.verify_metrics
```

첫 번째 명령이 반환한 목록에서 이름이 `origin-a-`, `origin-b-`로 시작하는 Pod를 찾습니다. 목록이 없다면 [메트릭 API 등록](poc-infra.md#podmetrics)을 확인합니다. 두 번째 명령으로 [Pod CPU 테스트](../tests/verify_metrics.py)를 실행하면 아래 표의 시나리오를 검증합니다.

| 시나리오 | 표본 | 예상 결과 |
| --- | --- | --- |
| `frozen` | `origin-a`가 500m 중 350m, `origin-b`가 1코어 중 1코어를 사용 | 사용량 합계를 용량 합계로 나누면 1,350m / 1,500m = 90%. `(ingest, flash)`만 429 |
| `frozen` 유지 | 같은 시각의 표본을 반복해서 반환 | 표본이 만료되면 같은 요청도 200 |
| `full` 후 부하 파일 제거 | 100%에서 0%로 복귀 | 평균 65%에서는 429 유지, 42.25%에서 200으로 복구 |

### CPU 집계와 만료

첫 요청이 들어오면 [수집기](../loadshed/image/metrics.go)가 별도 고루틴에서 약 1초 간격으로 `shedding-origin`의 EndpointSlice, Pod와 PodMetrics 목록을 읽기 시작합니다. 요청을 처리하는 코드에서는 Kubernetes API를 호출하지 않습니다. 이 모드에서 RLS는 완료 통지에 담긴 수신 바이트 수만 반영합니다. Envoy는 부하 분산에 계속 ORCA를 쓸 수 있습니다.

1. 준비된 엔드포인트의 `targetRef.uid`로 Pod를 찾고 `PodMetrics.metadata.uid`와 대조합니다. 풀 구성이나 CPU 예산이 바뀌면 기존 평균과 차단을 초기화합니다.
2. `app` 컨테이너의 CPU limit을 해당 Pod의 CPU 예산으로 씁니다. limit이 없으면 `poc.localhost/cpu-budget` 어노테이션을 사용합니다. 두 설정이 모두 없는 Pod의 사용량과 사이드카의 사용량은 제외합니다.
3. 대상 Pod 모두에서 새 표본을 받아야 CPU 사용량을 갱신합니다. 표본의 측정 구간(`window`)은 0초보다 길고 5초 이하여야 합니다. 중복된 표본, 이전 시각이나 미래 시각의 표본, 일부 Pod의 표본만으로는 차단 범위를 넓히지 않습니다.
4. 마지막 집계에 쓴 표본 중 `timestamp`가 가장 이른 표본을 기준으로 5초가 지나면 다음 요청부터 차단을 해제합니다.

### 실제 클러스터와의 차이

Kubernetes는 [APIService](poc-infra.md#podmetrics)를 통해 `metrics.k8s.io/v1beta1`의 Pod 목록을 제공합니다. 실제 [Metrics Server](https://github.com/kubernetes-sigs/metrics-server)의 기본 수집 주기는 15초입니다. 5초 만료 설정을 그대로 쓰면 다음 표본이 오기 전에 차단이 풀립니다. 수집 주기에 맞춰 관측 구간과 만료 시간을 조정하고 실제 표본의 Pod 식별 정보도 확인하세요.

## Envoy에서 RLS로 보내는 키

[부하 테스트 라우트](../gateway/config/limits/routes.yml)는 Bearer 토큰을 검증합니다. 브라우저 로그인은 [앱 OIDC 정책](oidc.md#인증-코드-교환과-jwt-검증)을 따릅니다.

1. `SecurityPolicy.jwt`가 공개 키, 발급자, 대상 앱으로 토큰을 검증합니다. `claimToHeaders` 설정에 따라 검증된 `tenant_id`를 `Proxy-Identity-Tenant`에 넣습니다. 필수 값이 없으면 403을 반환합니다.
2. `BackendTrafficPolicy.rateLimit.global`에서 `shared: false`와 헤더 선택자 `type: Distinct`를 지정합니다. Envoy Gateway(EG)가 라우트와 헤더 값을 한 묶음(descriptor)으로 만듭니다. 예를 들어 `flash`가 `https://load.poc.localhost/ingest`로 요청을 보내면 `ShouldRateLimit`은 아래 값을 받습니다.

```text
domain = poc-gateway/example/https
route_id = httproute/poc-gateway/ingest/rule/0/match/0/load_poc_localhost
descriptors[0].entries = [(route_id, route_id), (rule-0-match-0, flash)]
```

공식 RLS는 [EG가 생성한 식별자](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/ratelimit.go) 전체를 씁니다. 적응형 정책은 `poc-gateway` 네임스페이스와 첫 헤더 선택자를 확인하고 같은 HTTPRoute의 규칙을 라우트 이름으로 묶습니다. 이 실험에서는 라우트마다 매칭 규칙이 하나씩 있습니다.

사용자 단위로 바꾸려면 JWT 매핑에서 `tenant_id` 대신 `sub`를 선택할 수 있습니다. 발급자가 여러 곳이면 같은 `sub`가 겹칠 수 있어 `iss`도 키에 포함해야 합니다.

## EG 기본 설정과 패치 범위

[EnvoyGateway.rateLimit](../gateway/config/controller/values-limits.yml)이 HTTP 필터, 라우트별 descriptor와 RLS 설정을 만듭니다. Envoy는 `ratelimit_cluster` 하나로 연결합니다. [RLS 서버](../loadshed/image/server.go)가 [공식 Go 패키지](https://github.com/envoyproxy/ratelimit/tree/1a27121a9a93/src)와 로컬 정책을 한 프로세스에서 실행하며 [분기 코드](../loadshed/image/dispatch.go)가 적용할 정책을 고릅니다.

| 요청 | 정책과 상태 저장 위치 | 별도 설정 |
| --- | --- | --- |
| 앱 `/ingest`와 `/profile` | 공식 RLS가 xDS에서 고정 한도를 구독하고 Valkey에 집계 | 라우트 패치 없음 |
| `app-quota` 도메인의 [공유 IP](oidc.md#공유-ip-한도)와 [정적 경로](oidc.md#공개-정적-경로) | 같은 Valkey에서 `poc:quota:` 키 사용 | [도메인과 descriptor 패치](../gateway/config/limits/shared-ip.yml) |
| 부하 실험 `ingest`와 `profile` | 적응형 정책이 관측값과 차단 상태를 RLS 프로세스에 보관 | [완료 통지 패치](../gateway/config/limits/rls-patch.yml)로 수신 바이트와 ORCA 전달 |

[orca.yaml](../gateway/config/limits/orca.yml)에는 `2/Minute`가 설정돼 있지만 부하 실험 라우트에는 적응형 정책이 적용됩니다. 실제 차단 시점은 CPU 사용률에 따라 달라집니다. [이미지 빌드](../loadshed/image/build.sh) 때 Go 단위 테스트도 실행합니다.

### 설정을 이식할 때 확인할 항목

- **리스너와 라우트 이름을 대조하세요.** `XDSNameSchemeV2`에서 `tcp-80`의 RouteConfiguration은 `http-80`입니다. `tcp-443`과 HTTP/3의 `udp-443`은 `poc-gateway/example/https`를 공유합니다. 완료 통지는 두 설정의 `load.poc.localhost`에만 적용합니다. RLS 오류를 503으로 바꾸는 패치는 세 리스너에 적용합니다. `targetRef`는 Gateway를, `jsonPatches[].name`은 정확한 xDS 리소스 이름을 가리킵니다. [이름 규칙](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/listener.go#L595-L617) · [리소스 일치 조건](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/translator.go#L1441-L1454)
- **완료 통지에서 두 값을 함께 확인하세요.** EG 1.10의 [cost.response](https://github.com/envoyproxy/gateway/blob/v1.10.1/api/v1alpha1/ratelimit_types.go)는 수치 또는 동적 메타데이터 한 항목을 받습니다. `%BYTES_RECEIVED%`와 ORCA 원문을 함께 전달하려고 패치를 사용합니다.
- **컨트롤러가 만든 배포를 확인하세요.** `limits`, `gateway-tests`, `all`로 시작하면 [Envoy Gateway의 HelmRelease](../scripts/k8s/flux.py)가 [추가 설정](../gateway/config/controller/values-limits.yml)을 읽습니다. EG는 `rateLimitDeployment`에 따라 `envoygateway-system`에 `Deployment/rls`를 만들고 `Service/envoy-ratelimit`로 연결합니다.
- **RLS의 xDS 연결에는 mTLS를 사용합니다.** [공식 EG 차트](../gateway/config/controller/values.yml)의 certgen Job이 발급한 `envoy-rate-limit` Secret을 `/run/secrets/rls`에 읽기 전용으로 마운트합니다. Valkey 암호는 별도 볼륨 `/run/secrets/valkey`에서 읽습니다. RLS는 `envoy-gateway.envoygateway-system.svc.cluster.local:18001`에 연결합니다.
- **Service 포트 이름과 EndpointSlice를 확인하세요.** `envoy-ratelimit` Service가 RLS Pod를 선택합니다. EG 1.10은 포트 이름이 [http인 경우](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/globalresources.go#L78-L114) EndpointSlice에서 gRPC 대상 주소를 얻습니다. 실제 프로토콜은 mTLS를 사용하는 gRPC입니다. `./poc kubectl -n envoygateway-system get endpointslice -l kubernetes.io/service-name=envoy-ratelimit`로 확인하세요.

HTTPbun이나 RLS의 Pod 주소가 바뀌면 Envoy Gateway가 해당 Service의 EndpointSlice를 읽어 Envoy의 EDS에 새 주소를 반영합니다. HTTPbun을 쓰는 라우트는 [클러스터 하나](poc-infra.md#httpbun-동시-요청-제한)를 공유합니다. [로컬 IdP](../gateway/config/identity/oidc-local.yml)의 토큰 교환과 공개 키 조회용 `backendSettings`에는 `dnsRefreshRate: 1s`와 `respectDnsTtl: false`를 지정했습니다. 외부 백엔드는 기본적으로 DNS 응답의 TTL을 따릅니다.

## Honeybadger의 방식과 이번 실험의 범위

[Honeybadger 사례](https://www.honeybadger.io/blog/load-shedding/)에서는 한 고객이 보내는 요청 본문이 커지자 같은 서버를 쓰는 다른 고객의 요청도 실패했습니다. 이런 [공유 자원 간섭](https://system-pattern-atlas.turastory.com/concepts/noisy-neighbor)은 [요청 횟수 제한](https://system-pattern-atlas.turastory.com/patterns/rate-limiting)만으로는 발견하기 어렵습니다. [부하 차단](https://system-pattern-atlas.turastory.com/patterns/load-shedding)은 서버가 실제로 바쁜 시점에 일부 요청을 거절합니다.

Honeybadger는 [수집 서버마다](https://www.honeybadger.io/blog/load-shedding/#under-the-hood) CPU 사용률과 수집 키를 보고 요청을 차단할지 결정합니다. 이 저장소에서는 **백엔드 한 대와 RLS 한 대**로 차단과 복구, 생성된 [부하 분산 정책](https://system-pattern-atlas.turastory.com/concepts/lb-algorithms)을 확인합니다. 여러 서버에 트래픽이 어떻게 분배되는지, 운영 환경에서 처리량이 얼마나 나오는지는 검증하지 않습니다.

## 다음 실험 — 서버별 판정과 자동 증설

서버가 요청을 즉시 거절하면 응답 시간은 짧고 서버 오류율은 낮게 나타날 수 있습니다. 그동안 처리하지 못한 요청은 계속 늘어날 수 있습니다. Honeybadger의 [자동 증설 방식](https://www.honeybadger.io/blog/load-shedding/#bringing-it-all-together)을 적용하려면 다음을 추가로 검증해야 합니다.

1. 한 서버가 과부하일 때 같은 키의 요청을 여유 있는 다른 서버가 받나요?
2. 고정 한도 초과를 제외한 과부하 차단 건수가 늘면 서버를 자동으로 추가하나요?
3. 유입량을 유지한 채 증설했을 때 CPU와 차단 건수가 줄고 다른 고객의 성공률이 유지되나요?
