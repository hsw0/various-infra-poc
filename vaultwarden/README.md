# Vaultwarden 금고 실습

[Vaultwarden](https://github.com/dani-garcia/vaultwarden)은 Bitwarden 클라이언트와 호환되는 자체 호스팅 금고입니다. 공식 컨테이너 이미지와 이 저장소의 Kubernetes 매니페스트로 실행합니다. Envoy Gateway가 HTTPS를 처리합니다.

## 처음 로그인하기

아래 명령은 로컬 kind 환경을 기준으로 합니다. Cloud에서는 CA 경로를 `.local/codex-cloud/ca.pem`으로 바꾸세요.

```sh
./start.sh vaultwarden
curl --noproxy '*' --cacert .local/kind/ca.pem \
  --resolve vaultwarden.poc.localhost:8443:127.0.0.1 \
  -fsS https://vaultwarden.poc.localhost:8443/alive
```

[실습 CA를 등록한 브라우저](../docs/setup.md#로컬-계정과-tls)에서 [Vaultwarden SSO](https://vaultwarden.poc.localhost:8443/#/sso?identifier=00000000-01DC-01DC-01DC-000000000000)를 열면 금고에서 이메일 입력 단계를 건너뛰고 Keycloak으로 이동합니다. 포털과 Keycloak 계정 콘솔도 이 개인 금고용 SSO 주소를 사용합니다.

`admin@example.org`는 이미 금고에 접근할 수 있습니다. 직원이 권한을 신청하려면 먼저 `./start.sh backstage`나 `./start.sh all`로 포털을 시작하세요. [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 **Vaultwarden 웹 금고**를 신청합니다. `admin@example.org`가 승인하면 같은 직원 계정으로 로그인할 수 있습니다.

처음 로그인할 때는 실습용 마스터 암호를 정합니다. 임의의 로그인 항목을 하나 저장하고 금고를 잠가 보세요. 금고를 다시 열 때는 방금 설정한 마스터 암호를 입력합니다. **실제 비밀값을 저장하거나 실습 포트를 외부에 공개하지 마세요.**

`./stop.sh vaultwarden`으로 금고만 중지하고 `./start.sh vaultwarden`으로 다시 시작합니다. 같은 계정으로 로그인하면 저장한 항목이 남아 있습니다.

## 저장 위치와 설정

기존 PostgreSQL 인스턴스에 `vaultwarden` 데이터베이스와 전용 계정 `svc_vaultwarden`을 만듭니다. 계정과 금고 항목은 PostgreSQL에 저장합니다. 첨부 파일, Send 파일과 서버 서명 키는 `/data`에 마운트한 `vaultwarden-data` PVC에 저장합니다. 데이터를 보존하려면 DB와 PVC가 모두 필요합니다.

도메인과 로그인 정책은 [vaultwarden.env](mounts/vaultwarden.env)에 설정합니다. ConfigMap을 읽기 전용으로 마운트하고 `ENV_FILE`에 파일 경로를 지정합니다. 파일을 고친 뒤 `./start.sh vaultwarden`을 다시 실행하면 Pod가 교체됩니다. PostgreSQL 비밀번호와 SSO 클라이언트 비밀은 Kubernetes Secret에서 읽습니다.
