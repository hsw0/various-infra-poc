# Envoy Gateway 실행 예제

저장소 루트에서 [환경 점검](../../SKILL.md)을 마친 뒤 실행한다.

```bash
./poc up gateway-tests
./poc kubectl -n poc-gateway get gateway,httproute
./poc kubectl -n httpbun get endpointslices -l kubernetes.io/service-name=httpbun
./poc kubectl get apiservice v1beta1.metrics.k8s.io
curl --noproxy '*' -fsS http://127.0.0.1:19001/ready
curl --noproxy '*' --cacert .local/codex-cloud/ca.pem \
  --resolve httpbun.poc.localhost:8443:127.0.0.1 -fsS -o /dev/null \
  -w '%{http_code}\n' https://httpbun.poc.localhost:8443/get
./poc test
```

첫 번째 curl 명령으로 `/ready`를 호출하면 `LIVE`가 나와야 한다. 두 번째 명령의 예상 HTTP 상태 코드는 `200`이다. Gateway의 `status.addresses`에는 컨트롤러가 만든 `envoy` Service의 ClusterIP가 표시된다. API의 라우트 조건, 실제 리스너와 HTTPS 응답을 함께 확인한다. [검사 범위와 종료 방법](../../../../../docs/gateway.md#자동-검증과-종료)을 참고한다.
