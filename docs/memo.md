# 호스트 실행 메모

아래는 [이전 호스트 실행 설정](https://github.com/hsw0/envoygateway-standalone-poc/tree/8d506e9cfce3ed52937893fb44144c5daeaa621f/config)으로 실행했던 명령이다. 현재 실행 방법은 [Compose 빠른 실행](../README.md#빠른-실행)을 참조한다.

```bash
mkdir -p ./config/gateway/certs/envoy-gateway ./local/{data,state} ./run

./bin/envoy-gateway certgen --local --config-home ./config/gateway/
./bin/envoy-gateway server --config-path=./config/EnvoyGateway.yml
```

## 사용하지 않는 인증서 생성 명령

아래 OpenSSL 명령은 참고용으로 남겨 둔다. Compose로 실행할 때는 인증서를 직접 만들 필요가 없다.

```bash
(umask 0077 && openssl genpkey -out ./config/gateway/certs/envoy-gateway/ca.key -algorithm EC -pkeyopt ec_paramgen_curve:secp384r1)
openssl req -new -x509 -out ./config/gateway/certs/envoy-gateway/ca.crt -key ./config/gateway/certs/envoy-gateway/ca.key -subj '/CN=Envoy Gateway CA/' -days 365

(umask 0077 && openssl genpkey -out ./config/gateway/certs/envoy-gateway/tls.key -algorithm EC -pkeyopt ec_paramgen_curve:secp384r1)
openssl req -new -x509 -out ./config/gateway/certs/envoy-gateway/tls.crt -key ./config/gateway/certs/envoy-gateway/tls.key -CAkey ./config/gateway/certs/envoy-gateway/ca.key -CA ./config/gateway/certs/envoy-gateway/ca.crt  -subj '/CN=Envoy Gateway/' -addext "basicConstraints = critical,CA:FALSE" -addext 'extendedKeyUsage = serverAuth' -days 3650 -addext "subjectAltName = DNS:localhost,IP:127.0.0.1"
```
