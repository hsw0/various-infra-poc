# Envoy Gateway Standalone PoC

[Envoy Gateway](https://github.com/envoyproxy/gateway) v1.10과 Envoy v1.40의 기능을 로컬에서 실험하는 저장소다. Kubernetes 클러스터 없이 Compose로 실행한다. Envoy Gateway는 로컬 파일에서 Gateway API 리소스를 읽고 같은 컨테이너에서 Envoy를 실행한다.

## 실험 목록

- **HTTPS 라우팅** — Gateway를 거쳐 로컬 HTTPbun에 요청을 보내고 HTTPbun이 받은 헤더를 확인한다.
- **트래픽 정책** — HTTP/2 설정과 등록하지 않은 호스트로 요청했을 때의 응답을 확인한다.
- **OIDC 로그인** — 테스트용 인증 서버(mock IdP)로 로그인한 뒤 HTTPbun에 전달된 JWT 클레임을 확인한다.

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
| [앱 /ingest](https://app.poc.localhost:8443/ingest) | `alice` 또는 `bob`으로 로그인하면 200 |
| [앱 /profile](https://app.poc.localhost:8443/profile) | HTTPbun이 받은 전체 요청 헤더에서 `X-Poc-Sub`와 `X-Shed-Tenant` 확인. **ID 토큰과 쿠키가 포함되므로 응답 공유 금지** |
| [HTTPbun /get](https://httpbun.poc.localhost:8443/get) | 로그인 없이 요청 헤더 확인 |
| [mock IdP](https://idp.poc.localhost:8443/poc/.well-known/openid-configuration) | OIDC 발급자와 엔드포인트 확인 |
| [Envoy Gateway](http://127.0.0.1:19000/) · [Envoy](http://127.0.0.1:19001/) | 관리 콘솔과 적용된 설정 확인 |

```sh
podman compose run --rm --build --no-deps tests  # 라우팅과 OIDC 로그인 검증
podman compose down
```

[실행 환경과 설정](docs/poc-infra.md) · [호스트 실행 메모](docs/memo.md)
