# Envoy Gateway Standalone PoC

[Envoy Gateway](https://github.com/envoyproxy/gateway) v1.10과 Envoy v1.40의 기능을 로컬에서 실험하는 저장소다. Kubernetes 클러스터 없이 Compose로 실행한다. Envoy Gateway는 [kcp](docs/poc-infra.md#kcp-워크스페이스)에 등록한 Gateway API 리소스를 읽고 같은 컨테이너에서 Envoy를 실행한다.

## 실험 목록

### [OIDC 인증 데모](docs/oidc.md)

로컬 IdP에 로그인하고 HTTPbun이 받은 사용자·테넌트 헤더를 확인한다. Envoy가 ID 토큰을 검증하고 세션 쿠키를 걸러내는 과정도 살펴본다.

### [Load Shedding](docs/load-shedding.md)

평소 요청을 많이 보내던 테넌트 A와 갑자기 요청을 늘린 테넌트 B가 있다. B의 요청량이 여전히 A보다 적어도 백엔드가 과부하 상태라면 B의 요청부터 차단할 수 있을까?

[Honeybadger의 부하 차단 실험](https://www.honeybadger.io/blog/load-shedding/)에서 출발했다. 먼저 백엔드 한 대에서 어떤 요청을 차단하고 언제 다시 허용할지 확인한다. 최종 목표는 차단 건수에 따라 서버를 자동으로 늘리고 새 서버가 부하를 분담하면 차단이 풀리는지 검증하는 것이다.

아래 두 방식 모두 JWT의 `tenant_id`로 테넌트를 구분한다.

- **고정 한도** — 브라우저에서 로그인하면 테넌트별로 각 라우트에 초당 3회까지 요청할 수 있다. `/ingest`의 한도를 다 써도 `/profile`에는 별도 한도가 적용된다.
- **적응형 차단** — 백엔드의 ORCA 보고서와 [kcp의 모의 Pod CPU](docs/load-shedding.md#kubernetes-pod-cpu로-차단하기)를 각각 실험한다. CPU 사용률이 높아지면 트래픽이 급증한 라우트와 테넌트 조합부터 차단하고 부하가 줄면 차단을 해제한다.

## 빠른 실행

저장소 루트에서 실행한다. [macOS의 Podman Machine](docs/poc-infra.md#macos에서-podman-machine을-쓰는-경우) · [Docker Compose](docs/poc-infra.md#docker-compose)

Codex Cloud에서는 [전용 실행 절차](docs/poc-infra.md#codex-cloud)를 사용한다.

```sh
CONTAINER_ENGINE=podman ./start.sh gateway-tests
podman compose exec toolbox kubectl get gateway,httproute
mkdir -p local
podman compose cp gateway:/resources/ca.pem local/ca.pem
curl --retry 30 --retry-all-errors --retry-delay 1 --noproxy '*' --cacert local/ca.pem https://httpbun.poc.localhost:8443/get
```

브라우저에서는 테스트용 프로필에만 `local/ca.pem`을 신뢰할 CA로 등록한다. [인증서 갱신 방법](docs/poc-infra.md#인증서와-키-갱신)

## 데모 URL

| URL | 확인할 내용 |
| --- | --- |
| [앱 /ingest](https://app.poc.localhost:8443/ingest) | 같은 초에 네 번 요청하면 처음 세 번은 200, 네 번째는 429. 다음 초에 다시 허용 |
| [앱 /quota](https://app.poc.localhost:8443/quota) | [공유 IP 한도](docs/oidc.md#공유-ip-한도) 실험. 익명 요청은 IP당 초당 5회, 로그인 요청은 사용자당 3회와 테넌트당 10회 |
| [앱 /profile](https://app.poc.localhost:8443/profile) | HTTPbun이 받은 전체 요청 헤더에서 `Proxy-Identity-Subject`와 `Proxy-Identity-Tenant` 확인. **ID 토큰과 쿠키가 포함되므로 응답 공유 금지** |
| [HTTPbun /get](https://httpbun.poc.localhost:8443/get) | 로그인 없이 요청 헤더 확인. [Bulkhead 실험](docs/poc-infra.md#httpbun-동시-요청-제한)에서 동시 요청 한도 초과 시 503과 복구 확인 |
| [mock IdP](https://idp.poc.localhost:8443/poc/.well-known/openid-configuration) | OIDC 발급자와 엔드포인트 확인 |
| [Headlamp](https://headlamp.poc.localhost:8443/) | [mock IdP로 로그인](docs/oidc.md#headlamp에서-kcp-보기)한 뒤 `alice`로 kcp `root:gateway` 관리 (로컬 테스트 전용) |
| [Aspire](https://aspire.poc.localhost:8443/) | [대시보드 로그인](docs/poc-infra.md#aspire-대시보드) 후 Envoy의 접근 로그, 트레이스, 메트릭 확인 |
| [Envoy Gateway](http://127.0.0.1:19000/) · [Envoy](http://127.0.0.1:19001/) | 관리 콘솔과 적용된 설정 확인 |

```sh
podman compose run --rm --no-deps tests  # 부하 차단·복구와 OIDC 한도 검증
podman compose exec -T toolbox /poc/.venv/bin/python < tests/verify_kcp_oidc.py  # kcp 인증과 워크스페이스 권한 검증
podman compose down
```

[게이트웨이 오류 응답](docs/gateway-errors.md) · [kcp kubeconfig 꺼내기](docs/poc-infra.md#호스트에서-kcp-kubeconfig-꺼내기) · [실행 환경과 설정](docs/poc-infra.md) · [호스트 실행 메모](docs/memo.md)

[서비스 묶음](docs/setup.md#서비스-묶음) · [Toolbox](docs/toolbox.md)
