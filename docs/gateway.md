# 게이트웨이에서 로그인과 트래픽 확인하기

**업무 도구를 신청하려면** [직원 포털 사용법](portal.md)을 참고하세요. 포털을 직접 띄울 때는 [설치 안내](setup.md)에 따라 `./start.sh backstage`를 실행합니다. 승인받은 VPN이나 보고서 앱이 열리지 않을 때는 [도구별 로그인 확인](oidc.md#업무-도구별-로그인-확인)부터 시작합니다.

**게이트웨이를 운영한다면** 아래 표에서 점검할 항목을 고르세요. Envoy Gateway는 클러스터에서 라우트와 정책을 읽습니다. 로그인 실험용 앱은 요청을 HTTPbun에 전달해 백엔드가 받은 헤더를 보여 줍니다. 이 실험으로 직원의 좌석이나 권한이 바뀌지는 않습니다.

| 할 일 | 확인 방법 |
| --- | --- |
| 포털에 로그인한 뒤 업무 도구 목록이 뜨지 않음 | [Backstage와 Grouper 응답 확인](poc-infra.md#업무-도구-목록이-늦게-열릴-때) |
| 새로 등록한 사내 앱의 주소와 로그인 정책 확인 | [앱별 라우트와 OIDC 정책](poc-infra.md#사내-앱의-라우트와-로그인-정책) |
| 로그인한 직원의 정보와 소속이 백엔드까지 전달되는지 확인 | [Keycloak 로그인과 앱 헤더](oidc.md#브라우저에서-로그인하기) |
| 여러 직원이 같은 사무실 IP를 쓸 때 요청 한도 확인 | [공유 IP 한도](oidc.md#공유-ip-한도) |
| Alice와 Bob의 클러스터 조회 권한 확인 | [Headlamp에서 라우트 보기](oidc.md#headlamp에서-라우트-보기) |
| 한 고객사의 트래픽이 급증할 때 다른 고객사에 미치는 영향 확인 | [테넌트별 고정 한도와 CPU 기반 차단](load-shedding.md) · [모의 Pod CPU](load-shedding.md#kubernetes-pod-cpu로-차단하기) |
| 404·429·503의 원인을 찾고 오류 문구 변경 | [오류 응답과 로그 대조](gateway-errors.md) |
| 동시 요청 수를 늘리면서 지연 시간과 로그 누락 측정 | [k6로 HTTPbun 부하 측정](robots.md) |

## 빠른 실행

저장소 루트에서 실행합니다. `gateway-tests`는 [기본 서비스](setup.md#서비스-묶음)와 AD, Keycloak, 요청 제한 서비스(RLS), 대시보드를 함께 시작합니다. 포털도 필요하면 `./start.sh all`을 실행합니다. 테스트는 서비스가 시작된 뒤 따로 실행합니다.

[실행기](../poc)는 현재 저장소 경로에 해당하는 노드에 연결하고 HTTPS 검증용 CA 인증서를 `.local/kind/ca.pem`에 저장합니다.

```sh
./start.sh gateway-tests
curl --noproxy '*' --cacert .local/kind/ca.pem --resolve sso.poc.localhost:8443:127.0.0.1 \
  -fsS https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration
```

시작 명령의 마지막 줄이 `Ready:`로 시작하고 `(gateway-tests)`로 끝나면 `curl`을 실행하세요. JSON 응답에서 `issuer` 값을 찾아 아래 표와 대조하세요. 연결에 실패하면 [Gateway 준비 상태](poc-infra.md#gateway-준비-상태)에 따라 리스너, 라우트와 HTTPbun 응답을 순서대로 확인합니다.

브라우저에서는 **테스트 전용 프로필**에만 [공개 CA 인증서를 등록](setup.md#로컬-계정과-tls)하세요. 데모 계정으로 관리자 권한을 얻을 수 있으므로 이 환경을 외부에 공개하면 안 됩니다. [인증서 갱신](poc-infra.md#인증서와-키-갱신)

## 데모 URL

| 주소 | 정상 동작 |
| --- | --- |
| [Keycloak 발급자 정보](https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration) | `issuer`가 `https://sso.poc.localhost:8443/realms/world` |
| [앱 /ingest](https://app.poc.localhost:8443/ingest) | 첫 로그인 후 HTTP 200과 함께 빈 화면이 나옵니다. 같은 테넌트가 같은 초에 `/ingest`로 보낸 요청은 네 번째부터 429 응답을 받습니다. |
| [앱 /profile](https://app.poc.localhost:8443/profile) | 사용자와 테넌트 정보가 담긴 헤더가 표시됩니다. **토큰과 쿠키가 포함되므로 응답이나 화면을 공유하지 않습니다.** |
| [앱 /quota](https://app.poc.localhost:8443/quota) | 로그인 전후 모두 HTTP 200. 한도는 세션에 따라 달라집니다. |
| [HTTPbun /get](https://httpbun.poc.localhost:8443/get) | 로그인 없이 요청 정보 표시 |
| [Headlamp](https://headlamp.poc.localhost:8443/) | Alice와 Bob은 노드, 이벤트, [HTTPRoute 목록](https://headlamp.poc.localhost:8443/c/main/httproutes)과 각 네임스페이스의 Flux 리소스를 조회할 수 있습니다. |
| [Aspire](https://aspire.poc.localhost:8443/) | [대시보드 로그인](poc-infra.md#aspire-대시보드) 후 Envoy 접근 로그, 트레이스, 메트릭 조회 |
| [Envoy Gateway](http://127.0.0.1:19000/) · [Envoy](http://127.0.0.1:19001/) | 제어부와 프록시의 관리 화면. 적용된 프록시 설정과 카운터는 `19001`에서 확인 |

## 자동 검증과 종료

브라우저 실험을 마치면 호스트의 `curl -V`에 `HTTP2`와 `HTTP3`가 모두 있는지 확인한 뒤 아래 명령을 실행합니다. 테스트 중에는 HTTPbun의 [동시 요청 한도](poc-infra.md#httpbun-동시-요청-제한)를 채우므로 같은 백엔드를 사용하는 다른 부하 테스트는 멈춥니다.

```sh
./poc test
```

HTTP/2와 HTTP/3, Valkey 권한, [라우트와 ORCA](../tests/verify.py), [모의 Pod CPU](../tests/verify_metrics.py), [브라우저 로그인과 한도](../tests/verify_login.py), [OIDC 권한](oidc.md#kubernetes-로그인-확인), [오류 페이지 변경과 복원](../tests/verify_reload.py)을 검증합니다.

`all`로 시작한 뒤 Backstage를 계속 쓸 때는 `./stop.sh limits`와 `./stop.sh dashboards`로 실험에만 쓴 서비스를 내립니다. 전체 환경을 종료하려면 `./stop.sh`를 실행합니다.

[API 조회](poc-infra.md#kubernetes-api) · [실행 환경](poc-infra.md) · [초기 호스트 실행 메모](memo.md)
