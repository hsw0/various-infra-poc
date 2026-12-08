# memo

```bash
mkdir -p ./config/gateway/certs/envoy-gateway ./local/{data,state} ./run

./bin/envoy-gateway certgen --local --config-home ./config/gateway/
./bin/envoy-gateway server --config-path=./config/EnvoyGateway.yml
```


## unused

이거아님

```bash
(umask 0077 && openssl genpkey -out ./config/gateway/certs/envoy-gateway/ca.key -algorithm EC -pkeyopt ec_paramgen_curve:secp384r1)
openssl req -new -x509 -out ./config/gateway/certs/envoy-gateway/ca.crt -key ./config/gateway/certs/envoy-gateway/ca.key -subj '/CN=Envoy Gateway CA/' -days 365

(umask 0077 && openssl genpkey -out ./config/gateway/certs/envoy-gateway/tls.key -algorithm EC -pkeyopt ec_paramgen_curve:secp384r1)
openssl req -new -x509 -out ./config/gateway/certs/envoy-gateway/tls.crt -key ./config/gateway/certs/envoy-gateway/tls.key -CAkey ./config/gateway/certs/envoy-gateway/ca.key -CA ./config/gateway/certs/envoy-gateway/ca.crt  -subj '/CN=Envoy Gateway/' -addext "basicConstraints = critical,CA:FALSE" -addext 'extendedKeyUsage = serverAuth' -days 3650 -addext "subjectAltName = DNS:localhost,IP:127.0.0.1"
```
