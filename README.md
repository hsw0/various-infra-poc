# Infra PoC

Samba AD에 있는 사용자와 조직 정보를 사용해 Keycloak 로그인, Grouper 권한 신청·결재, SCIM 동기화를 로컬에서 실험한다. 예를 들어 Alice가 Backstage에서 VPN 권한을 신청하고 Bob이 승인하면 Grouper가 Alice를 `access:VPN` 그룹에 추가한다.

모든 웹 요청은 Envoy Gateway의 HTTPRoute를 거친다. Kubernetes 클러스터 없이 kcp에 라우트와 정책을 등록하고 로그인한 사용자의 테넌트별 요청 한도와 과부하 차단을 시험한다.

[권한 관리 실험](docs/grouper.md) · [게이트웨이 실험](docs/gateway.md) · [실행 환경](docs/setup.md) · [통합 테스트](docs/testing.md)

## 빠른 실행

저장소 루트에서 Docker Compose로 실행한다. Podman 사용 시 먼저 `export CONTAINER_ENGINE=podman`을 설정한다. [Codex Cloud 실행 방법](docs/poc-infra.md#codex-cloud)

```sh
./start.sh                         # Toolbox, kcp, extension, Gateway, HTTPbun
./start.sh all                     # 아래 데모 전부
docker compose exec -T toolbox poc-runtime gateway-ca > .local/ca.pem
```

필요한 데모만 추가하려면 `all` 대신 [서비스 묶음](docs/setup.md#서비스-묶음)을 선택한다. `./stop.sh`로 추가 서비스만 내릴 수 있다.

`Ready`가 표시되면 테스트용 브라우저 프로필에서만 [.local/ca.pem을 신뢰하도록 설정](docs/setup.md#로컬-계정과-tls)한다. Keycloak에서 **데모 계정으로 로그인**을 눌러 Alice 또는 Bob을 선택하거나 `.local/demo-accounts`의 AD 계정을 사용한다. **데모 계정으로 관리자 권한을 얻을 수 있으므로 외부에 공개하지 않는다.** 종료할 때는 `docker compose down`을 실행한다.

## 주요 데모 URL

| 서비스 | 확인할 내용 |
| --- | --- |
| [Backstage](https://backstage.poc.localhost:8443/grouper) · [Grouper](https://grouper.poc.localhost:8443/) | [권한 신청과 결재](docs/workflows.md) |
| [Keycloak 계정](https://sso.poc.localhost:8443/) · [관리 콘솔](https://sso-admin.poc.localhost:8443/) | `world` 계정 관리와 `master` 관리자 로그인 |
| [SCIM 관리 UI](https://scim.poc.localhost:8443/) · [Mailpit](https://mail.poc.localhost:8443/) | [SCIM 동기화](docs/scim.md) 결과와 결재 메일 |
| [앱 /ingest](https://app.poc.localhost:8443/ingest) · [/quota](https://app.poc.localhost:8443/quota) | [테넌트별 요청 한도](docs/load-shedding.md)와 [공유 IP 한도](docs/oidc.md#공유-ip-한도) |
| [Headlamp](https://headlamp.poc.localhost:8443/) · [Aspire](https://aspire.poc.localhost:8443/) | [kcp 워크스페이스 권한](docs/oidc.md#headlamp에서-kcp-보기)과 [Envoy 로그·트레이스·메트릭](docs/poc-infra.md#aspire-대시보드) |
