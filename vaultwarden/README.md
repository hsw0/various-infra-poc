# Vaultwarden 금고 실습

[Vaultwarden](https://github.com/dani-garcia/vaultwarden)은 Bitwarden 클라이언트와 호환되는 자체 호스팅 금고입니다. 공식 컨테이너 이미지와 이 저장소의 Kubernetes 매니페스트로 실행합니다. Envoy Gateway가 HTTPS를 처리합니다.

기존 PostgreSQL 인스턴스에 `vaultwarden` 데이터베이스와 전용 계정 `svc_vaultwarden`을 만듭니다. 계정과 금고 항목은 PostgreSQL에 저장됩니다. `vaultwarden-data` PVC는 첨부 파일, Send 파일, 서버 서명 키를 `/data`에 보존합니다. 백업할 때는 DB와 이 PVC가 모두 필요합니다.

```sh
./start.sh vaultwarden
curl --noproxy '*' --cacert local/kind/ca.pem \
  --resolve vaultwarden.poc.localhost:8443:127.0.0.1 \
  -fsS https://vaultwarden.poc.localhost:8443/alive
```

[실습 CA를 등록한 브라우저](../docs/setup.md#로컬-계정과-tls)에서 [Vaultwarden SSO](https://vaultwarden.poc.localhost:8443/#/sso?identifier=vaultwarden)를 열면 금고에 이메일을 입력하는 화면을 건너뛰고 Keycloak으로 이동합니다. 포털과 Keycloak 계정 콘솔의 Vaultwarden 링크도 이 주소를 사용합니다. `admin@example.org`에는 금고 접근 권한이 부여되어 있습니다. 직원은 `./start.sh all` 실행 후 [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 **Vaultwarden 웹 금고**를 신청합니다. 관리자가 승인하면 같은 직원 계정으로 로그인할 수 있습니다.

처음 로그인할 때 실습용 마스터 암호를 정하고 임의의 로그인 항목을 저장합니다. 마스터 암호로 금고의 잠금을 해제합니다. 실제 비밀값을 저장하거나 실습 포트를 외부에 공개하지 마세요.

`./stop.sh vaultwarden`으로 금고만 중지하고 `./start.sh vaultwarden`으로 다시 시작한 뒤 같은 계정으로 로그인하면 저장한 항목이 남아 있습니다. 클러스터를 삭제하면 PostgreSQL과 파일 PVC의 데이터도 사라집니다.
