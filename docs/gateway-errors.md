# 게이트웨이 오류 응답

직원 포털에서 신청이나 반납 직후 오류가 나면 [내 신청](https://backstage.poc.localhost:8443/my-requests)에서 먼저 처리 결과를 확인합니다. 운영자에게 문의할 때는 오류 시각, 앱 이름과 화면에 표시된 **Request ID**를 알려 주세요. 로그인 주소의 쿼리 문자열이나 토큰은 공유하지 않습니다.

**`./start.sh backstage`만 실행하면 Aspire는 시작되지 않습니다.** 운영자는 `./poc kubectl -n observability get deploy aspire-dashboard`로 실행 여부를 확인합니다. 오류가 난 시점에 Aspire가 꺼져 있었다면 [대시보드](poc-infra.md#aspire-대시보드)를 나중에 켜도 이전 접근 로그는 복원되지 않습니다. 아래 명령으로 Envoy, Backstage, Grouper 웹의 최근 15분간 로그에서 같은 시각의 기록을 대조하세요.

```sh
./poc kubectl -n poc-gateway logs deploy/envoy -c envoy --since=15m --prefix
./poc kubectl -n portal logs deploy/backstage --since=15m --prefix
./poc kubectl -n grouper logs deploy/grouper-web --since=15m --prefix
```

오류를 재현하려면 기존 [설정 출처](poc-infra.md#리소스-변경)를 유지한 채 `./start.sh dashboards`를 실행합니다. 그런 다음 목록 조회처럼 데이터를 바꾸지 않는 요청을 보냅니다.

[Aspire 로그](poc-infra.md#한-요청의-로그-읽기)에서 요청 ID를 검색합니다. `via_upstream`이 기록돼 있으면 백엔드가 보낸 응답입니다. `route_not_found`이면 Envoy가 해당 요청을 전달할 경로를 찾지 못했습니다. [포털 첫 조회](poc-infra.md#업무-도구-목록이-늦게-열릴-때)처럼 백엔드와 게이트웨이에 각각 제한 시간이 있다면 어느 쪽에서 먼저 오류가 발생했는지 확인합니다.

## 어떤 응답을 바꾸나

[빠른 실행](gateway.md#빠른-실행)을 마치고 저장소 루트에서 아래 세 요청을 보내 응답을 비교합니다. 세 번째 요청은 게이트웨이에 직접 연결하므로 `.invalid` 도메인을 DNS로 조회하지 않습니다.

```sh
curl -siS --cacert .local/kind/ca.pem --noproxy '*' https://app.poc.localhost:8443/missing
curl -siS --cacert .local/kind/ca.pem --noproxy '*' -H 'Accept: text/html' \
  https://app.poc.localhost:8443/missing
curl -siS --cacert .local/kind/ca.pem --noproxy '*' -H 'Host: nxdomain.example.invalid' \
  https://httpbun.poc.localhost:8443/ingest
```

세 요청의 응답 코드는 모두 404입니다. 첫 번째 응답은 `application/problem+json`, 두 번째는 영어 HTML, 세 번째는 일반 텍스트입니다.

| 상황 | 상태와 주요 플래그 | 확인할 곳 |
| --- | --- | --- |
| 미등록 호스트의 `/ingest` | 404, 일반 텍스트 | `*` 가상 호스트의 기본 라우트. `/robots.txt`는 200 |
| 호스트는 등록됐지만 경로가 등록되지 않음 | 404 `NR` | HTTPRoute의 호스트와 경로 |
| 요청 한도 초과 | 429 `RL` | [요청 한도](load-shedding.md)와 응답의 [Retry-After](https://system-pattern-atlas.turastory.com/concepts/retry-after) |
| HTTPbun 동시 요청 한도 초과 | 503 `UO` | [연결과 요청 한도](poc-infra.md#httpbun-동시-요청-제한), [카운터](robots.md) |
| 요청 제한 서비스(RLS) 호출 실패 | 503 `RLSE` | RLS와 Valkey의 상태, [RLS 응답 제한 시간](../gateway/config/controller/values-limits.yml). 부하 실험용 라우트에서는 실험도 켜야 합니다. |
| DNS 조회에 실패해 사용 가능한 엔드포인트가 없음 | 503 | 백엔드 이름과 준비 상태 |
| Envoy가 업스트림 응답을 기다리다 시간 초과 | 504 | HTTPRoute의 요청 제한 시간과 백엔드 지연 |
| Backstage에서 토큰 교환 또는 Grouper 호출 실패 | 502 `via_upstream` | [포털 플러그인](../backstage/image/src/plugins/grouper-backend/src/index.ts)의 오류 메시지와 Backstage 로그 |
| 백엔드가 직접 보낸 오류 | `via_upstream` | 오류 필터는 백엔드가 보낸 본문과 헤더를 유지합니다. |

[기본 라우트 테스트](../tests/base_routes.py)와 [부하 테스트](../tests/verify.py)는 응답 코드와 본문, 유지해야 하는 헤더를 함께 확인합니다. 전체 검증은 [테스트 실행 절차](gateway.md#자동-검증과-종료)를 따릅니다.

## 공통 요청 정보

기본 오류 응답은 [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457.html) 형식입니다. 아래는 외부 요청이 한도를 초과했을 때 받는 응답의 예입니다.

```json
{"type":"about:blank","title":"Too Many Requests","status":429,"request_id":"f6e9b44a-3eb3-45fc-8438-41b9f76307e6"}
```

- JSON에서 `request_id`를, HTML에서 **Request ID**를 확인합니다. 접근 로그의 `envoy.request.id`에서 같은 값을 찾습니다. 클라이언트가 보낸 `X-Client-Request-ID`는 JSON의 `client_request_id`에만 넣습니다. 두 ID는 모두 128자 이내로 제한하며 영문자, 숫자, 마침표, 밑줄, 하이픈만 허용합니다.
- HTML의 **Request details**에는 메서드, URL, 클라이언트 IP와 유효한 55자 W3C [traceparent](https://system-pattern-atlas.turastory.com/concepts/distributed-tracing)가 표시됩니다. IP는 Envoy가 판별한 다운스트림 주소에서 포트를 뺀 값입니다. 포트 포워딩을 거치면 프록시 주소가 보일 수 있습니다.
- URL은 원래 호스트와 경로를 우선 사용합니다. `code`, `state`, `access_token`, `signature` 등 [민감한 매개변수](../gateway/mounts/errors.lua)가 있으면 쿼리 전체를 생략합니다. 다른 경로와 쿼리에도 개인정보가 있을 수 있어 문의할 때는 요청 ID를 먼저 공유합니다.

## 내부 요청의 진단 정보

Envoy가 내부 요청으로 판정하면 JSON에 `envoy` 객체가 추가됩니다. HTML에서는 **Envoy diagnostics**에 같은 정보가 나옵니다. 아래 예시에서 Envoy는 일치하는 라우트를 찾지 못했습니다. 그래서 라우트와 업스트림 클러스터 필드가 모두 빠져 있습니다.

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

| `envoy` 필드 | 해석 |
| --- | --- |
| `response_code_details` | `%RESPONSE_CODE_DETAILS%`에 기록된 상세 사유 |
| `response_flags` | `%RESPONSE_FLAGS%`를 배열로 변환한 값입니다. 플래그가 하나면 `["RL"]`처럼 표시됩니다. 연결에 실패하고 재시도 횟수까지 소진하면 `["URX", "UF"]`처럼 여러 개가 나올 수 있습니다. |
| `route` | 일치한 Envoy 라우트 이름 |
| `upstream_cluster` | 선택한 클러스터 이름입니다. 인증 단계에서 요청을 거절해 클러스터로 보내지 않았을 때도 표시될 수 있습니다. |
| `protocol` | 클라이언트와 게이트웨이 사이의 HTTP 버전 |

**내부 요청이라는 판정만으로 사용자의 신원이 확인되지는 않습니다.** [내부 주소 범위](../gateway/config/routes/example-gateway.yml)에는 루프백과 사설망이 포함됩니다. 외부 요청도 프록시나 NAT를 거치면 사설망에서 온 것처럼 보일 수 있습니다. 운영 환경으로 옮기기 전에 신뢰할 주소와 전달 헤더 설정을 검토합니다.

### 내부 여부를 판정하는 과정

1. [EnvoyProxy](../gateway/config/infrastructure/system.yml)에서 `header_prefix`를 `proxy-envoy`로 지정합니다. [ClientTrafficPolicy](../gateway/config/routes/example-gateway.yml)의 `earlyRequestHeaders` 설정에 따라 클라이언트가 보낸 `x-envoy-*`와 `proxy-envoy-*` 헤더를 지웁니다.
2. [Envoy HTTP 연결 관리자](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/common/http/conn_manager_utility.cc#L126-L280)가 주소와 `X-Forwarded-For`를 검사합니다. [내부 요청](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/common/http/header_utility.cc#L355-L359)에만 `proxy-envoy-internal: true`를 설정합니다.
3. 첫 번째 필터인 `header_to_metadata`가 판정 결과를 `gateway-errors.internal`에 저장합니다. [HTTPbun 라우트](../gateway/config/routes/example-httpbun.yml)가 헤더를 지워도 판정 결과는 남습니다. 저장된 값이 없거나 `true`가 아니면 진단 정보를 생략합니다.
4. 내부 요청에서 오류가 났을 때만 `local_reply_config`가 상세 사유, 플래그, 클러스터 이름을 `x-poc-error-*` 헤더로 전달합니다. Lua는 값을 읽는 즉시 이 헤더를 지웁니다.

## HTML과 JSON 선택

`Accept`의 **첫 항목**이 `text/html`이면 영어 HTML을 반환합니다. 첫 항목이 `text/html;q=값`일 때도 값이 0보다 크고 1 이하면 같은 형식으로 응답합니다. 브라우저가 아래와 같이 요청을 보내면 응답 헤더에 `Content-Type: text/html; charset=utf-8`과 `Content-Language: en`이 포함됩니다.

```http
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8
```

두 번째 항목부터는 품질값(`q`)이 더 높아도 응답 형식에 영향을 주지 않습니다. `Accept`가 없거나 첫 항목이 `*/*` 또는 `text/html;q=0`이면 JSON을 반환합니다.

## 응답 헤더

변환한 응답에는 다음 헤더가 공통으로 들어갑니다.

```http
Vary: Accept, Accept-Language
X-Robots-Tag: noindex, nofollow
X-Content-Type-Options: nosniff
```

변환한 HTML과 내부 JSON, 게이트웨이가 생성한 [429 응답](https://www.rfc-editor.org/rfc/rfc6585#section-4)은 `Cache-Control: no-store`를 씁니다. 나머지 외부 JSON은 `private, max-age=1`을 사용합니다. `WWW-Authenticate`, `Set-Cookie`, `Retry-After`는 유지합니다. 본문을 바꾸면 `setBytes()`가 `Content-Length`를 갱신합니다. `HEAD`에는 본문과 `Content-Length`가 없습니다.

## GatewayErrorPolicy와 오류 확장 서버

게이트웨이의 공통 오류 문구는 [errors.lua](../gateway/mounts/errors.lua)에 있습니다. 설정이 바뀌면 [Envoy Gateway 오류 확장 서버](../eg-extension/)가 필터를 추가합니다. 요청을 처리할 때는 Envoy가 직접 Lua를 실행합니다. 사내 앱의 로그인 결과와 로그아웃 문구는 [별도 템플릿](../portal/config/tool-routes.yaml)에서 관리합니다.

### 재시작 없이 Lua 변경하기

기본 설정에서 [변경·복구 테스트](../tests/verify_reload.py)를 먼저 실행합니다. 이 테스트는 404 응답의 제목 `Not Found`를 잠시 바꿨다가 복원합니다. 변경과 복원 결과는 각각 새 HTTPS 연결로 확인합니다. `resourceVersion`이 달라지면 검사를 중단하므로 같은 ConfigMap을 배포하는 작업과 동시에 실행하지 마세요.

```sh
./poc exec toolbox /poc/.venv/bin/python - < tests/verify_reload.py
```

직접 수정할 때는 저장소의 `gateway/mounts/errors.lua`를 바꾼 다음 아래 명령으로 반영합니다. 초기화할 때도 이 파일을 다시 적용합니다. ConfigMap에 쓰기 권한이 있으면 Envoy에서 실행되는 코드도 바꿀 수 있으므로 관리자만 수정합니다.

```sh
./poc exec toolbox kubectl -n poc-gateway create configmap gateway-errors \
  --from-file=errors.lua=/dev/stdin --dry-run=client -o yaml < gateway/mounts/errors.lua | \
  ./poc exec toolbox kubectl apply --server-side -f -
./poc exec toolbox kubectl -n poc-gateway get gatewayerrorpolicy gateway-errors -o yaml
curl -siS --cacert .local/kind/ca.pem --noproxy '*' https://app.poc.localhost:8443/missing
```

`Accepted`는 정책이 대상에 연결됐다는 뜻입니다. 변경이 반영되기까지 시간이 걸릴 수 있으므로 새 연결로 해당 경로를 다시 호출해 응답을 확인하세요. 복구할 때는 이전 Lua 원문으로 되돌리고 같은 명령을 실행합니다.

### 변경이 반영되지 않을 때

1. [노드 초기화](../scripts/k8s/engine.py)가 [CRD](../gateway/config/crds/gatewayerrorpolicy.yml)를 설치합니다. [Toolbox](../bootstrap/policies.sh)는 `poc-gateway/gateway-errors` ConfigMap의 `data["errors.lua"]`에 원문을 넣습니다. [GatewayErrorPolicy](../gateway/config/errors/gateway-errors.yml)는 같은 네임스페이스의 Gateway를 지정하며 `spec.lua.configMapRef.key`로 원문을 선택합니다.
2. `envoygateway-system`의 [확장 서버](../eg-extension/config/deployment.yaml) `custom-extension`은 `poc-gateway`의 `gateway-errors` ConfigMap을 감시합니다. [RoleBinding](../eg-extension/config/access.yaml)은 확장 서버의 서비스 계정에 이 ConfigMap을 읽고 같은 이름의 오류 정책을 패치할 권한을 부여합니다. 서버가 ConfigMap의 `resourceVersion`을 정책의 `spec.configMapVersion`에 기록하면 Envoy Gateway가 설정을 다시 변환합니다. `spec.configMapVersion`은 확장 서버가 관리합니다.
3. 정적 패치를 적용한 뒤 [Translation 훅](../gateway/config/controller/values.yml)이 공유 Unix 소켓 `/eg-extension/server.sock`으로 리스너와 정책을 보냅니다. 라우트, 클러스터, Secret 목록은 제외합니다. 제한 시간은 3초입니다. `failOpen: false`이므로 최초 배포 때는 훅을 처리할 서버가 필요합니다. 이후에 훅이 실패하면 이전 설정을 유지합니다.
4. 서버는 기본 필터 체인과 일반 필터 체인에서 RDS를 사용하는 HTTP 연결 관리자를 찾습니다. 각 연결 관리자에 [오류 필터와 진단 설정](../eg-extension/image/filters.yaml)을 추가합니다. Envoy Gateway가 변환한 설정을 Envoy에 배포합니다. 준비 상태 확인용 인라인 라우트는 유지합니다.

Go 코드는 `(cd eg-extension/image && go test ./...)`로 검증합니다. [이미지 빌드](../eg-extension/image/Dockerfile) 중에도 Go 1.27.5로 단위 테스트를 실행합니다. `filters.yaml`은 바이너리에 포함되므로 이 파일을 바꾸면 [확장 이미지를 갱신](../k8s/README.md#프로젝트-이미지-갱신)한 뒤 다시 기동합니다. [오류 필터](../gateway/mounts/errors.lua)는 응답에 쓰는 문자열, 상태 코드, 진단 정보만 직접 직렬화합니다. 공식 Envoy 이미지에 외부 Lua 모듈을 설치할 필요가 없습니다.

### 적용 범위와 설정 비용

게이트웨이가 직접 생성한 4xx·5xx 응답 중 `HttpResponseLocalReplyMatchInput`과 응답 코드 조건을 모두 만족하는 경우에만 필터가 작동합니다. `errors` 표에 없는 상태 코드와 라우트가 직접 반환하는 404는 그대로 둡니다. HTTP 필터 체인이 생기기 전에 오류가 나거나 응답을 보내기 시작한 뒤 연결이 끊기면 이 필터로 처리할 수 없습니다.

Envoy Gateway 1.10.1의 일반 [EnvoyExtensionPolicy](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/xds/translator/lua.go)는 같은 정책의 VM을 공유해도 라우트마다 Lua 원문을 넣습니다. 이 구성은 HTTP 연결 관리자마다 원문을 한 번 넣고 VM ID를 공유합니다. ORCA용 Lua와 적응형 RLS 패치는 별도로 유지합니다.

기존 실험에서는 가상 호스트 100개에 경로를 20개씩 추가하고 `config_dump`의 `active_state`를 비교했습니다. 오류 필터 수는 전후 모두 TCP 80에 1개, TCP 443에 2개, UDP 443에 2개였습니다. 추가한 라우트 2,000개와 준비 상태 확인용 리스너에는 오류 필터가 없었습니다.
