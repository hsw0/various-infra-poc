# Kubernetes 배포 원본

## 설정 위치

| 변경할 내용 | 수정할 파일 |
| --- | --- |
| 클러스터 공통 설정 | [네임스페이스](config/namespaces.yaml) · [API 서버의 OIDC 인증](config/authentication.yaml) |
| 버전과 다이제스트 | [공식 차트와 CRD](upstream.yaml) |
| Envoy Gateway와 요청 제한 서버 | [컨트롤러 values](../gateway/config/controller/values.yml) · [RLS 추가 설정](../gateway/config/controller/values-limits.yml) |
| GatewayClass, EnvoyProxy와 진입점 | [기반 리소스](../gateway/config/infrastructure/system.yml) · [Service](../gateway/config/infrastructure/services.yml) |
| Headlamp | [Helm values](../headlamp/config/values.yaml) · [사용자별 조회 권한](../headlamp/config/access.yaml) |
| 인증서 | [cert-manager values](../cert-manager/config/values.yaml) · [실습용 CA](../cert-manager/config/ca.yaml) · [외부 HTTPS](../gateway/config/infrastructure/certificate.yml) · [모의 메트릭](../mock-metrics/config/certificate.yaml) · [AD CA](../ad/config/issuer.yaml)와 [LDAPS](../ad/config/certificate.yaml) |
| Valkey와 ACL 마운트 | [Valkey values](../valkey/config/values.yaml) |
| 부하 실험 | [실험용 Pod](../mock-metrics/config/origins.yaml) · [집계 API](../mock-metrics/config/api.yaml) · [모의 메트릭 서버](../mock-metrics/config/deployment.yaml) |
