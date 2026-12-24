# 0002. Envoy에서 앱별 진입 경로와 트래픽 정책을 관리한다

상태 · 채택

## 배경

브라우저와 컨테이너는 로그인할 때 같은 발급자(issuer) 주소를 사용합니다. [데모 로그인 제공자의 토큰 교환 경로](../../gateway/config/identity/keycloak.yml)는 Keycloak만 사용합니다. 앱마다 포트를 열고 주소를 따로 맞추면 어떤 경로가 호스트에 노출되는지 확인하기 어렵습니다.

직원이 신청 직후 오류 화면을 보면 접수 여부를 몰라 같은 신청을 다시 보낼 수 있습니다. 운영자는 먼저 요청이 앱에 도착했는지 확인해야 합니다.

## 결정

[Envoy Gateway](../../gateway/config/controller/values.yml)가 [전용 서비스 계정](../../gateway/config/infrastructure/access.yml)으로 클러스터의 라우트와 정책을 감시합니다. 컨트롤러와 [EnvoyProxy](../../gateway/config/infrastructure/system.yml)는 `envoygateway-system`에 둡니다. `GatewayNamespace` 모드에서 `mergeGateways: false`를 지정해 Gateway의 네임스페이스에 프록시 Deployment와 Service를 만듭니다. 컨트롤러와 프록시는 공식 이미지를 사용합니다.

- **진입 경로**는 [리스너](../../gateway/config/routes/example-gateway.yml)로 나눕니다. 브라우저가 `sso.poc.localhost:8443`에 접속하면 호스트는 요청을 Envoy의 443번 포트로 전달합니다. Pod에서는 `hostAliases`로 같은 호스트 이름에 해당하는 IP를 찾아 Envoy의 내부 8443번 포트에 연결합니다. 브라우저 요청은 HTTPS 리스너 하나에서 호스트 이름에 따라 라우팅합니다. 브라우저가 다른 앱에 접속할 때 기존 HTTP/2 연결을 재사용해도 올바른 경로를 찾을 수 있습니다.
- **인증서**는 용도별로 발급합니다. [cert-manager의 실습용 CA](../../cert-manager/config/)가 `*.poc.localhost`, 모의 메트릭 서버, [Mailpit SMTP 서버](../../mailpit/config/certificate.yaml)에 인증서를 발급합니다. [공식 차트](../../gateway/config/controller/values.yml)의 `certgen` Job이 EG 내부 인증서와 OIDC HMAC 키를 관리합니다. 프록시는 전용 ServiceAccount 토큰으로 xDS에 인증합니다.
- **요청 한도**는 실험용 라우트에 적용합니다. 테넌트별 고정 한도와 CPU 부하에 따른 임시 차단을 따로 시험합니다. 한도를 넘으면 429, RLS 호출에 실패하면 [503](../../gateway/config/limits/rls-patch.yml)을 반환합니다. 직원 포털은 이 실험의 대상에서 뺍니다.
- **장애 진단**에 쓸 요청 ID는 [공통 오류 화면](../../gateway/mounts/errors.lua)에 표시합니다. 백엔드가 보낸 오류는 그대로 전달합니다. 대시보드를 켜면 접근 로그를 [OpenTelemetry Collector](../../otel-collector/mounts/collector.yaml)로 보냅니다. Aspire에서 요청 ID로 로그를 찾고 트레이스와 메트릭을 함께 살핍니다.

## 대안과 비용

각 앱에 직접 연결하면 게이트웨이 장애의 영향을 줄일 수 있지만 인증서 갱신과 오류 추적을 앱별로 구현해야 합니다. 지금은 Envoy 한 대에 의존하므로 재시작할 때 여러 앱이 함께 중단될 수 있습니다.

새 볼륨으로 실습을 시작할 때마다 해당 볼륨의 CA 인증서를 브라우저에 한 번 등록합니다. 로컬 CA의 개인 키가 클러스터에 남으므로 볼륨 백업도 비밀 자료로 관리합니다. Aspire를 켜기 전의 접근 로그는 나중에 복원할 수 없습니다.

리스너를 나눠도 같은 클러스터의 Pod끼리는 직접 연결할 수 있습니다. 게이트웨이 정책만으로 내부 서비스 간 접근을 제한할 수 없습니다.

## 다시 검토할 때

사내망에 공개하기 전에는 인증서 자동 갱신, 서비스 간 통신 제한과 로그 보존 기간을 정합니다. Gateway 컨트롤러를 여러 대로 늘릴 때는 단일 인스턴스에서 꺼 둔 리더 선출과 Lease 권한을 함께 복원합니다.

[게이트웨이 검증](../gateway.md) · [인증서 갱신](../poc-infra.md#인증서와-키-갱신) · [오류 응답 확인](../gateway-errors.md) · [과부하 차단](../load-shedding.md)
