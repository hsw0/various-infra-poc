# 호스트 실행 메모

저장소 루트에서 실행한다. HTTPS 리스너에는 `poc` 네임스페이스의 `cert-1` TLS Secret이 필요하다. [Compose로 실행](../README.md)하면 bootstrap이 이 Secret을 만든다.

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
