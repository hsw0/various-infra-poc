# 게이트웨이 오류 응답

Envoy와 Envoy Gateway가 직접 생성하는 HTTP 오류의 기본 형식은 [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html)의
`application/problem+json`이다. 외부 요청이 한도를 초과하면 HTTP 429와 함께 다음 본문을 받는다.

```json
{"type":"about:blank","title":"Too Many Requests","status":429,"request_id":"f6e9b44a-3eb3-45fc-8438-41b9f76307e6"}
```

## 공통 요청 정보

외부와 내부 요청 모두 Problem Details 최상위의 `request_id`로 액세스 로그를 찾을 수 있다.
요청에 `X-Client-Request-ID`가 있으면 같은 객체에 `client_request_id`를 추가한다.
클라이언트가 지정한 이 값은 HTML에 표시하지 않는다.
HTML의 **Request details**에는 같은 ID와 요청 메서드, URL, 클라이언트 IP를 표시한다.
[분산 추적](https://system-pattern-atlas.turastory.com/concepts/distributed-tracing)에 쓰는 W3C `traceparent` 헤더도 55자 형식에 맞고 유효하면 함께 표시한다. IP는 Envoy가 판정한 다운스트림 주소에서
포트를 제외한 값이다. 로컬 컨테이너 환경에서는 포트 포워딩을 거쳐 프록시 주소가 보일 수 있다.

URL은 Envoy가 보존한 원래 호스트와 경로를 우선 사용한다. 쿼리에 `code`, `state`, `access_token`,
`signature` 등 [민감한 파라미터](../gateway/errors.lua)가 있으면 경로까지만 표시한다.
다른 쿼리와 경로에도 개인 정보가 있을 수 있으므로 화면을 공유하기 전에 확인한다.
두 요청 ID 모두 영문자, 숫자, 마침표, 밑줄, 하이픈으로 구성된 128자 이하의 값만 표시한다.

## 내부 요청의 진단 정보

Envoy가 내부 요청으로 판정한 경우에만 Problem Details의 최상위에 `envoy` 객체를 추가한다.
영어 HTML에서는 같은 정보를 **Envoy diagnostics**에 표시한다. 예를 들어 라우트를 찾지 못하면
다음과 같이 라우트 이름과 업스트림 클러스터를 생략한다.

```json
{
  "type": "about:blank",
  "title": "Not Found",
  "status": 404,
  "request_id": "f6e9b44a-3eb3-45fc-8438-41b9f76307e6",
  "envoy": {
    "response_code_details": "route_not_found",
    "response_flags": ["NR"],
    "protocol": "HTTP/2"
  }
}
```

| `envoy` 필드 | 의미 |
| --- | --- |
| `response_code_details` | Envoy의 `%RESPONSE_CODE_DETAILS%`에 기록된 상세 사유 |
| `response_flags` | Envoy의 `%RESPONSE_FLAGS%`를 쉼표로 나눈 문자열 배열 |
| `route` | 요청과 일치한 Envoy 라우트 이름 |
| `upstream_cluster` | Envoy가 선택한 클러스터 이름. 인증 단계에서 차단돼 실제로 전송되지 않은 요청에도 표시될 수 있다. |
| `protocol` | 클라이언트와 게이트웨이 사이의 HTTP 버전 |

업스트림 연결이 거부되고 재시도 한도까지 소진되면 `response_flags`에 `["URX", "UF"]`가 함께 들어갈 수 있다.
플래그가 하나일 때도 `["RL"]`처럼 배열로 표시한다.

값이 없는 필드는 생략한다.

[EnvoyProxy](../config/resource/system.yml)의 bootstrap에서 `header_prefix`를 `proxy-envoy`로 지정한다.
Envoy는 일부 헤더만 자동으로 지우므로 [ClientTrafficPolicy](../config/resource/example-gateway.yml)의
`earlyRequestHeaders`에서 클라이언트가 보낸 `x-envoy-*`와 `proxy-envoy-*`를 모두 제거한다.
이후 Envoy 1.40.2의 [HTTP 연결 관리자](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/common/http/conn_manager_utility.cc#L126-L280)가
주소와 `X-Forwarded-For`를 검사하고 내부 요청에만 `proxy-envoy-internal: true`를 설정한다.
[Envoy의 내부 요청 검사](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/common/http/header_utility.cc#L355-L359)도
이 헤더를 읽는다. 첫 필터인 `header_to_metadata`가 판정값을 요청별 동적 메타데이터
`gateway-errors.internal`에 보존한다. 이후 라우트가 헤더를 삭제해도 판정은 유지된다.
이 값이 없거나 `true`가 아니면 진단 정보를 생략한다. [HTTPbun 라우트](../config/resource/example-httpbun.yml)는
업스트림으로 전달하기 전에 `Proxy-Envoy-Internal`을 삭제한다. 메타데이터를 요청 헤더로 복원하지 않는다.

Lua에서 직접 읽을 수 없는 상세 사유, 플래그, 클러스터 이름은 `local_reply_config`가 내부 오류에만
`x-poc-error-*` 헤더로 전달한다. Lua가 이 헤더들을 읽은 즉시 삭제한다.

내부 판정은 사용자 인증을 보장하지 않는다. 이 PoC의 [내부 주소 범위](../config/resource/example-gateway.yml)에는
루프백과 사설망이 포함된다. 프록시나 NAT 뒤에서 외부 요청이 사설 주소로 보일 때는
게이트웨이가 신뢰하는 주소와 전달 헤더 설정을 먼저 확인한다.

## HTML과 JSON 선택

브라우저가 아래처럼 `Accept`의 첫 항목으로 `text/html`을 보내면 영어 오류 페이지를 반환한다
(`Content-Type: text/html; charset=utf-8`, `Content-Language: en`).

```http
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8
```

첫 항목이 `text/html`이고 품질값이 생략됐거나 양수일 때만 HTML을 선택한다. 전체 목록의 품질값을 비교하지 않는다.
`Accept`가 없거나 `*/*`, `text/html;q=0`이면 JSON을 반환한다.

## 응답 헤더

HTML과 JSON 오류 응답 모두 다음 헤더를 포함한다.

```http
Vary: Accept, Accept-Language
X-Robots-Tag: noindex, nofollow
X-Content-Type-Options: nosniff
```

클라이언트 IP와 URL을 표시하는 HTML과 내부 진단 정보가 담긴 JSON은 `Cache-Control: no-store`를 사용한다.
외부 요청의 JSON은 429를 제외하고 `Cache-Control: private, max-age=1`을 사용한다.
429도 [RFC 6585 §4](https://www.rfc-editor.org/rfc/rfc6585#section-4)에 따라 항상 `no-store`를 사용한다.
본문이 있으면 Envoy의 `setBytes()`가 `Content-Length`를 갱신한다. `HEAD`에는 본문과 `Content-Length`를 보내지 않는다.
백엔드가 반환한 오류와 catch-all 라우트의 `text/plain` 응답은 그대로 전달한다.

## 어떤 응답을 바꾸나

| 요청 또는 상황 | Envoy 처리 | 응답 |
| --- | --- | --- |
| 미등록 호스트 `nxdomain.example.invalid/ingest` | `*` 가상 호스트의 catch-all 라우트 | 기존 텍스트 404 |
| 등록된 호스트 `app.poc.localhost/missing` | 일치하는 라우트 없음 (`NR`) | 게이트웨이 404 |
| 요청 한도 초과 (`RL`) | Rate Limit 필터가 요청 차단 | [`Retry-After`](https://system-pattern-atlas.turastory.com/concepts/retry-after)를 유지한 429 |
| [HTTPbun 동시 요청 한도](poc-infra.md#httpbun-동시-요청-제한) 초과 (`UO`) | 업스트림에 보낼 요청 차단 | 503 |
| 부하 테스트 중 RLS 호출 실패 (`RLSE`) | 유효한 JWT를 보낸 요청 차단 | 503 |
| 백엔드가 직접 반환한 404·429·503 | `via_upstream` | 백엔드 응답 유지 |

미등록 호스트는 게이트웨이에 직접 연결해 `Host` 헤더로 지정한다. `.invalid` 도메인을 DNS로 조회할 필요가 없다.

```sh
curl --cacert local/ca.pem --noproxy '*' -H 'Host: nxdomain.example.invalid' https://httpbun.poc.localhost:8443/ingest
curl --cacert local/ca.pem --noproxy '*' https://app.poc.localhost:8443/missing
```

## GatewayErrorPolicy와 Extension Server

[GatewayErrorPolicy](../config/resource/gateway-errors.yaml)는 같은 네임스페이스의 Gateway를 대상으로 한다.
이 PoC의 [Go Extension Server](../extension/)는 `poc/gateway-errors` 정책과 같은 이름의 ConfigMap 하나를 처리한다.
`spec.lua.configMapRef.key`가 Lua 원문이 들어 있는 키를 지정한다.

1. toolbox가 [CRD](../config/kcp/crds/gatewayerrorpolicy.yaml)를 설치하고 [errors.lua](../gateway/errors.lua)를
   `poc/gateway-errors` ConfigMap의 `data["errors.lua"]`에 등록한다.
2. 서버가 client-go로 ConfigMap을 감시한다. 변경을 감지하면 정책의 `spec.configMapVersion`에
   ConfigMap의 `resourceVersion`을 기록한다. 이 필드는 서버가 관리하며 EG의 재변환을 유도한다.
3. EG는 기존 정적 패치를 적용한 뒤 [Translation 훅](../gateway/config.yaml)으로 리스너와 대상 정책을 전달한다.
   라우트, 클러스터, Secret 목록은 전송하지 않는다. gRPC는 공유 Unix 소켓을 사용한다.
4. 서버는 리스너의 기본 필터 체인과 일반 필터 체인에서 RDS를 사용하는 HTTP 연결 관리자를 찾아
   [오류 필터와 진단 설정](../extension/filters.yaml)을 추가한다. EG가 최종 xDS를 Envoy에 배포한다.
   EG의 준비 상태 확인용 인라인 라우트는 유지한다.

일반 HTTP 요청은 Extension Server를 호출하지 않는다. 훅의 제한 시간은 3초다.
`failOpen: false`이므로 훅이 실패하면 EG가 이전 설정을 유지한다. 최초 배포에는 서버가 필요하다.
`Accepted`는 정책이 대상에 연결됐는지를 나타낸다. 실제로 정책이 반영됐는지는 아래 테스트로 확인한다.
[서비스 계정 권한](../config/kcp/access.yaml)을 제한해 지정된 ConfigMap을 조회·감시하고 정책을 패치하는 작업만 허용한다.
이 ConfigMap을 수정하면 Envoy에서 실행되는 코드가 바뀌므로 쓰기 권한은 관리자에게만 부여한다.
Go 코드를 변경할 때는 `cd extension && go test ./...`로 검증한다. Compose 이미지 빌드 중에도
Go 1.27.5로 같은 테스트를 실행한다. [필터 구성](../extension/filters.yaml)은 Go 바이너리에 포함되므로
이 파일을 수정한 경우에는 extension 이미지를 다시 빌드하고 EG에서 재변환을 실행해야 한다.

### 재시작 없이 Lua 변경하기

Problem Details 본문은 [rxi/json.lua v0.1.2](https://github.com/rxi/json.lua/tree/v0.1.2)의 `json.encode`로 직렬화한다.
[gateway 이미지](../gateway/Dockerfile)에 모듈을 설치하므로 처음 도입하거나 버전을 바꿀 때는
`docker compose up -d --build gateway`로 이미지를 다시 빌드한다.

저장소 루트에서 파일을 수정한 뒤 다음 명령으로 kcp에 반영한다. toolbox 초기화 때는 마운트한 파일을 다시 적용한다.

```sh
docker compose exec -T toolbox kubectl -n poc create configmap gateway-errors \
  --from-file=errors.lua=/dev/stdin --dry-run=client -o yaml < gateway/errors.lua | \
  docker compose exec -T toolbox kubectl apply --server-side -f -
docker compose exec toolbox kubectl -n poc get gatewayerrorpolicy gateway-errors -o yaml
```

다음 검증은 로컬 테스트 환경에서 ConfigMap의 404 제목을 잠시 변경한 다음 원복한다.
두 단계 모두 새 HTTPS 연결로 실제 응답을 확인한다. 다른 작업자가 동시에 수정한 경우에는 덮어쓰지 않는다.

```sh
docker compose exec -T toolbox /poc/.venv/bin/python - < tests/verify_reload.py
```

### 적용 범위와 설정 비용

EG 1.10.1에서 Gateway에 `EnvoyExtensionPolicy`로 Lua를 연결하면 같은 정책의 VM은 공유하지만
[라우트마다 원문을 포함한다](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/lua.go).
여기서는 HTTP 연결 관리자마다 Lua를 한 번씩 넣고 같은 VM ID를 사용한다.
같은 리스너에 호스트나 규칙을 추가해도 라우트에 오류 처리용 Lua가 복제되지 않는다.
ORCA용 Lua와 적응형 RLS 패치는 기존 정책을 유지한다.

이 PoC에서 가상 호스트 100개에 경로를 20개씩 추가한 뒤 `config_dump`의 `active_state`를 비교했다.
오류 필터는 추가 전후 모두 TCP 80에 1개, TCP 443에 2개, UDP 443에 2개였다.
준비 상태 확인용 리스너와 추가한 라우트 2,000개에는 오류 필터가 없었다.

`HttpResponseLocalReplyMatchInput`과 응답 코드 조건을 모두 만족하는 Envoy 자체 4xx·5xx에서만 Lua를 실행한다.
라우트가 정해지지 않은 404(`NR`)도 이 필터를 거친다. 라우트가 직접 반환하는 404와
Lua의 `errors` 표에 없는 코드는 그대로 둔다. 본문을 바꿔도 `WWW-Authenticate`, `Set-Cookie`,
`Retry-After`는 유지한다.

DNS 조회 실패로 사용 가능한 엔드포인트가 없으면 503, 백엔드 응답을 기다리다 요청 제한 시간을 넘기면 504를 반환한다.
HTTP 필터 체인이 만들어지기 전에 오류가 나거나 응답 전송을 시작한 뒤 연결이 끊기면 처리할 수 없다.
