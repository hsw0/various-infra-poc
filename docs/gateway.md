# 게이트웨이에서 로그인과 트래픽 확인하기

**업무 도구를 신청하려면** [직원 포털 사용법](portal.md)을 참고합니다. 포털을 직접 띄울 때는 [설치 안내](setup.md)에 따라 `./start.sh backstage`를 실행합니다. 승인받은 VPN이나 보고서 앱이 열리지 않을 때는 [도구별 로그인 확인](oidc.md#업무-도구별-로그인-확인)부터 시작합니다.

**게이트웨이를 운영한다면** 아래 표에서 확인하려는 항목을 고르세요. Envoy Gateway는 kcp에서 라우트와 정책을 읽습니다. 로그인 실험용 앱은 요청을 HTTPbun에 전달해 백엔드가 받은 헤더를 보여 줍니다. 이 실험으로 직원의 좌석이나 권한이 바뀌지는 않습니다.

| 할 일 | 확인 방법 |
| --- | --- |
| 포털에 로그인한 뒤 업무 도구 목록이 뜨지 않음 | [Backstage와 Grouper 응답 확인](poc-infra.md#업무-도구-목록이-늦게-열릴-때) |
| 새로 등록한 사내 앱의 주소와 로그인 정책 확인 | [앱별 라우트와 OIDC 정책](poc-infra.md#사내-앱의-라우트와-로그인-정책) |
| 로그인한 직원의 정보와 소속이 백엔드까지 전달되는지 확인 | [Keycloak 로그인과 앱 헤더](oidc.md#브라우저에서-로그인하기) |
| 여러 직원이 같은 사무실 IP를 쓸 때 요청 한도 확인 | [공유 IP 한도](oidc.md#공유-ip-한도) |
| 관리자와 일반 직원이 볼 수 있는 kcp 리소스 비교 | [Headlamp에서 kcp 보기](oidc.md#headlamp에서-kcp-보기) |
| 한 고객사의 트래픽이 급증할 때 다른 고객사에 미치는 영향 확인 | [테넌트별 고정 한도와 CPU 기반 차단](load-shedding.md) · [모의 Pod CPU](load-shedding.md#kubernetes-pod-cpu로-차단하기) |
| 404·429·503의 원인을 찾고 오류 문구 변경 | [오류 응답과 로그 대조](gateway-errors.md) |
| 동시 요청 수를 늘리면서 지연 시간과 로그 누락 측정 | [k6로 HTTPbun 부하 측정](robots.md) |

## 빠른 실행

저장소 루트에서 실행합니다. `gateway-tests`는 [기본 서비스](setup.md#서비스-묶음)와 AD, Keycloak, 요청 제한 서비스(RLS), 대시보드를 함께 시작합니다. 포털도 필요하면 `./start.sh all`을 사용합니다. 서비스가 시작된 뒤 테스트는 별도로 실행합니다.

아래 명령은 [Docker Compose](poc-infra.md#docker-compose) 기준입니다. [Podman Machine](poc-infra.md#macos에서-podman-machine을-쓰는-경우)을 쓰면 `export CONTAINER_ENGINE=podman`을 먼저 실행하고 `docker compose`를 `podman compose`로 바꾸세요. [Codex Cloud](poc-infra.md#codex-cloud)에서는 `bash scripts/codex-cloud.sh up gateway-tests`로 시작하고 실행기가 준비한 `local/codex-cloud/ca.pem`을 사용합니다.

```sh
./start.sh gateway-tests
docker compose exec -T toolbox poc-runtime gateway-ca > .local/ca.pem
curl --noproxy '*' --cacert .local/ca.pem --resolve sso.poc.localhost:8443:127.0.0.1 \
  -fsS https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration
```

시작 명령이 `Ready: gateway-tests`를 출력하고 끝나면 curl 명령을 실행합니다. JSON 응답에서 `issuer` 값을 찾아 아래 표와 대조하세요. 연결에 실패하면 [Gateway 준비 상태](poc-infra.md#gateway-준비-상태)에 따라 리스너, 라우트와 HTTPbun 응답을 순서대로 확인합니다.

브라우저에서는 **테스트 전용 프로필**에만 [공개 CA 인증서를 등록](setup.md#로컬-계정과-tls)하세요. 데모 계정으로 로그인하면 관리자 권한을 얻을 수 있으므로 이 환경을 외부에 공개하면 안 됩니다. [인증서 갱신](poc-infra.md#인증서와-키-갱신)

## 데모 URL

| 주소 | 정상 동작 |
| --- | --- |
| [Keycloak 발급자 정보](https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration) | `issuer`가 `https://sso.poc.localhost:8443/realms/world` |
| [앱 /ingest](https://app.poc.localhost:8443/ingest) | 첫 로그인 후 HTTP 200과 함께 빈 화면이 나옵니다. 같은 초에 여러 요청이 도착하면 네 번째부터 429 응답을 받습니다. |
| [앱 /profile](https://app.poc.localhost:8443/profile) | 사용자와 테넌트 정보가 담긴 헤더가 표시됩니다. **토큰과 쿠키가 포함되므로 응답이나 화면을 공유하지 않습니다.** |
| [앱 /quota](https://app.poc.localhost:8443/quota) | 로그인 전후 모두 HTTP 200. 한도는 세션에 따라 달라집니다. |
| [HTTPbun /get](https://httpbun.poc.localhost:8443/get) | 로그인 없이 요청 정보 표시 |
| [Headlamp](https://headlamp.poc.localhost:8443/) | Bob은 `root:gateway` 관리자입니다. Alice도 로그인할 수 있지만 [HTTPRoute 목록](https://headlamp.poc.localhost:8443/c/gateway/httproutes)을 조회하면 403 응답을 받습니다. |
| [Aspire](https://aspire.poc.localhost:8443/) | [대시보드 로그인](poc-infra.md#aspire-대시보드) 후 Envoy 접근 로그, 트레이스, 메트릭 조회 |
| [Envoy Gateway](http://127.0.0.1:19000/) · [Envoy](http://127.0.0.1:19001/) | 제어부와 프록시의 관리 화면. 적용된 프록시 설정과 카운터는 `19001`에서 확인 |

## 자동 검증과 종료

브라우저 실험을 마친 뒤 아래 두 명령을 실행합니다. 테스트 중에 HTTPbun의 [동시 요청 한도](poc-infra.md#httpbun-동시-요청-제한)가 차면 같은 백엔드를 쓰는 앱에서 잠시 503이 발생합니다. 다른 부하 테스트는 동시에 실행하지 않습니다.

```sh
docker compose run --rm --no-deps tests
docker compose exec -T toolbox /poc/.venv/bin/python < tests/verify_kcp_oidc.py
```

첫 번째 명령은 [라우트와 ORCA](../tests/verify.py), [모의 Pod CPU](../tests/verify_metrics.py), [브라우저 로그인과 한도](../tests/verify_login.py)를 차례로 검증합니다. 두 번째 명령은 [kcp 인증과 권한](oidc.md#kcp에서-로그인-확인)을 확인합니다. 요청 거절과 복구까지 예상대로 동작하면 두 명령 모두 종료 코드 0을 반환합니다.

Cloud에서는 위 두 명령 대신 `bash scripts/codex-cloud.sh test`를 실행합니다. 이 명령은 [HTTP/2·HTTP/3, Valkey 권한과 오류 페이지 변경·복구](poc-infra.md#codex-cloud)도 함께 검사합니다.

Backstage를 계속 쓸 때는 `./stop.sh limits`와 `./stop.sh dashboards`로 실험에만 쓴 서비스를 내립니다. 전체 환경을 종료할 때는 `docker compose down`을 실행합니다.

[kcp kubeconfig 꺼내기](poc-infra.md#호스트에서-kcp-kubeconfig-꺼내기) · [실행 환경](poc-infra.md) · [이전 호스트 실행 메모](memo.md)
