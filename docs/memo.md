# Compose 도입 전의 호스트 실행 기록

**아래 명령은 이전 버전 전용입니다.** 새로 실습하려면 [게이트웨이 빠른 실행](gateway.md#빠른-실행)에서 시작하세요. [초기화 스크립트](../init-local.sh)가 인증서를 준비합니다. 인증서가 만료되면 [인증서와 키 갱신](poc-infra.md#인증서와-키-갱신) 절차를 따릅니다.

## 이전 구성에서 직접 실행한 명령

[이전 호스트 실행 설정](https://github.com/hsw0/various-infra-poc/tree/8d506e9cfce3ed52937893fb44144c5daeaa621f/config)에서는 호스트에 Envoy Gateway 바이너리와 설정 파일을 두고 데이터, 상태, 런타임 디렉터리를 직접 만들었습니다. 아래 경로는 해당 버전의 저장소 기준입니다.

```bash
mkdir -p ./config/gateway/certs/envoy-gateway ./local/{data,state} ./run

./bin/envoy-gateway certgen --local --config-home ./config/gateway/
./bin/envoy-gateway server --config-path=./config/EnvoyGateway.yml
```

## 사용하지 않는 인증서 생성 명령

당시에 검토한 OpenSSL 명령입니다. 이 명령으로 만든 서버 인증서에는 `localhost`와 `127.0.0.1`만 등록돼 있어 현재 앱 도메인과 일치하지 않습니다. 같은 경로에 있는 키를 덮어쓸 수 있으므로 현재 환경에서는 실행하지 마세요.

```bash
(umask 0077 && openssl genpkey -out ./config/gateway/certs/envoy-gateway/ca.key \
  -algorithm EC -pkeyopt ec_paramgen_curve:secp384r1)
openssl req -new -x509 -out ./config/gateway/certs/envoy-gateway/ca.crt \
  -key ./config/gateway/certs/envoy-gateway/ca.key \
  -subj '/CN=Envoy Gateway CA/' -days 365

(umask 0077 && openssl genpkey -out ./config/gateway/certs/envoy-gateway/tls.key \
  -algorithm EC -pkeyopt ec_paramgen_curve:secp384r1)
openssl req -new -x509 -out ./config/gateway/certs/envoy-gateway/tls.crt \
  -key ./config/gateway/certs/envoy-gateway/tls.key \
  -CAkey ./config/gateway/certs/envoy-gateway/ca.key \
  -CA ./config/gateway/certs/envoy-gateway/ca.crt \
  -subj '/CN=Envoy Gateway/' -days 3650 \
  -addext 'basicConstraints = critical,CA:FALSE' \
  -addext 'extendedKeyUsage = serverAuth' \
  -addext 'subjectAltName = DNS:localhost,IP:127.0.0.1'
```
