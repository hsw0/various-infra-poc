# Envoy Gateway Standalone PoC

[Envoy Gateway](https://github.com/envoyproxy/gateway) v1.10과 Envoy v1.40의 기능을 로컬에서 실험하는 저장소다. Kubernetes 클러스터 없이 Compose로 실행한다. Envoy Gateway는 로컬 파일에서 Gateway API 리소스를 읽고 같은 컨테이너에서 Envoy를 실행한다.

## 실험 목록

### [라우트와 테넌트별 요청 한도](docs/load-shedding.md)

JWT의 `tenant_id`로 테넌트를 구분한다. 브라우저에서 로그인하면 테넌트별로 각 라우트에 분당 2회까지 요청할 수 있다. `/ingest`의 한도를 다 써도 `/profile`에는 별도 한도가 적용된다.

## 빠른 실행

저장소 루트에서 실행한다. Docker를 쓰면 `podman compose`를 `docker compose`로 바꾼다. [macOS에서 Podman Machine을 쓰는 경우](docs/poc-infra.md#macos에서-podman-machine을-쓰는-경우)

```sh
podman compose up -d --build
mkdir -p local
podman compose cp gateway:/resources/ca.pem local/ca.pem
curl --retry 10 --retry-all-errors --retry-delay 1 --noproxy '*' --cacert local/ca.pem https://httpbun.poc.localhost:8443/get
```

브라우저에서는 테스트용 프로필에만 `local/ca.pem`을 신뢰할 CA로 등록한다. [인증서 갱신 방법](docs/poc-infra.md#인증서와-키-갱신)

## 데모 URL

| URL | 확인할 내용 |
| --- | --- |
| [앱 /ingest](https://app.poc.localhost:8443/ingest) | `alice`로 로그인하면 200. 시계의 분이 바뀌기 전에 두 번 새로고침하면 차례로 200, 429 |
| [앱 /profile](https://app.poc.localhost:8443/profile) | HTTPbun이 받은 전체 요청 헤더에서 `X-Poc-Sub`와 `X-Shed-Tenant` 확인. **ID 토큰과 쿠키가 포함되므로 응답 공유 금지** |
| [HTTPbun /get](https://httpbun.poc.localhost:8443/get) | 로그인 없이 요청 헤더 확인 |
| [mock IdP](https://idp.poc.localhost:8443/poc/.well-known/openid-configuration) | OIDC 발급자와 엔드포인트 확인 |
| [Envoy Gateway](http://127.0.0.1:19000/) · [Envoy](http://127.0.0.1:19001/) | 관리 콘솔과 적용된 설정 확인 |

```sh
podman compose run --rm --build --no-deps tests  # OIDC 한도 검증
podman compose down
```

[실행 환경과 설정](docs/poc-infra.md) · [호스트 실행 메모](docs/memo.md)
