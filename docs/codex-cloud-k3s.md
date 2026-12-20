# 프로젝트 이미지 갱신

[워크플로](../.github/workflows/build-image.yml)가 `main`과 `codex/k3s-fuse-overlayfs`에 올라온 빌드 입력을 확인합니다. [빌드 대상 8종](../scripts/k8s/images.py) 중 입력이 바뀐 이미지만 AMD64와 ARM64 러너에서 각각 빌드합니다. 입력이 그대로인 이미지는 기존 다이제스트와 소스 커밋을 유지합니다. 수동 실행은 8종을 모두 다시 빌드합니다.

- 이미지와 OCI 인덱스를 게시하는 작업은 `GITHUB_TOKEN`과 `packages: write` 권한을 씁니다. 두 아키텍처의 이미지를 `ghcr.io/<소유자>/<저장소>/<서비스>:<소스 커밋>` 태그 하나로 묶습니다. 실행기는 인덱스 다이제스트로 노드에 맞는 이미지를 내려받습니다.
- [actions.lock](../.github/workflows/actions.lock)은 워크플로의 액션과 커밋을 고정합니다. 액션을 바꿀 때는 [공식 확장](https://gh.io/actions-lockfile)으로 `gh actions-lock`을 실행하고 `gh actions-lock --verify`로 확인합니다.
- `k8s-images` 산출물은 게시가 끝난 8개 이미지의 다이제스트, 소스 커밋과 입력 파일 해시를 담습니다.

## Gateway 배치와 감시 범위

[공식 차트 설정](../gateway/config/controller/values.yml)에서 `GatewayNamespace`를 선택하고 [EnvoyProxy](../gateway/config/infrastructure/system.yml)에서 `mergeGateways: false`를 명시했습니다.

| 네임스페이스 | 주요 리소스 |
| --- | --- |
| `envoygateway-system` | Envoy Gateway, 오류 확장 서버(`custom-extension`), `EnvoyProxy/envoy-defaults`, EG 내부 Secret, 선택 기능인 RLS와 CPU 조회용 ServiceAccount |
| `poc-gateway` | Gateway와 Envoy, HTTPRoute와 라우트별 트래픽·인증 정책, 외부 HTTPS 인증서, RLS 전용 Valkey |
| `poc-datastore` | PostgreSQL과 초기화 SQL |
| `portal` | Backstage, 카탈로그, Component와 AccessPolicy |
| `grouper` | Grouper 웹과 워커 |
| `httpbun` | HTTPbun과 [Service에 연결하는 공통 요청 한도](../httpbun/config/traffic-policy.yaml) |
| `observability` | `aspire-dashboard`와 [UI용 `aspire`, OTLP 수집용 `otel-collector` Service](../aspire/config/service.yaml) |
| `mock-metrics` | 모의 메트릭 API와 인증서, 부하 실험용 Pod |
| `scimsandbox` | SCIM API 서버(`scim-server-impl-go`)와 관리 화면(`scim-server-ui-spring`) |
| 서비스 이름 | `ad`, `headlamp`, `keycloak`, `mailpit`, `mock-idp`, `relay`, `tests`, `toolbox` |
| `cert-manager` | 인증서 컨트롤러, 웹훅, CA 주입기와 실습용 서명 키 |

`NamespaceSelector`는 `kubernetes.io/metadata.name`에 `NotIn`을 적용합니다. `cert-manager`, `default`, `kube-node-lease`, `kube-public`, `kube-system`을 제외한 모든 네임스페이스를 감시하므로 새 업무 네임스페이스도 자동으로 포함됩니다. 공식 차트는 이 모드에서 클러스터 전체의 Secret 조회 권한을 부여하므로 이 목록으로 Secret 접근을 제한할 수는 없습니다.

[GatewayClass](../gateway/config/infrastructure/system.yml)의 `parametersRef`가 가리키는 `EnvoyProxy`도 감시 대상이어야 합니다. GatewayClass에서 EnvoyProxy를 참조할 때는 별도 ReferenceGrant가 필요 없습니다. 모든 HTTPRoute는 `poc-gateway`에 있으며 각 백엔드의 `config/reference-grant.yaml`이 해당 Service만 허용합니다. [관측용 ReferenceGrant](../aspire/config/reference-grant.yaml)는 `envoygateway-system`의 EnvoyProxy가 `observability`의 [OTLP Backend](../aspire/config/otlp.yaml)를 참조하도록 허용합니다. 이 Backend는 `otel-collector`의 DNS 이름을 사용하므로 Aspire Pod가 없는 구성에서도 Gateway가 시작됩니다. EG에서 `PermissiveTelemetryReferenceGrant`를 껐기 때문에 로그와 트레이스, 메트릭 전송에 이 권한이 필요합니다.

프록시 Pod는 네트워크 네임스페이스 안에서만 `net.ipv4.ip_unprivileged_port_start=1`을 설정합니다. EG의 기본 설정에서 두 컨테이너는 일반 사용자로 실행되며 Linux capability가 모두 제거됩니다. 루트 파일시스템은 [읽기 전용으로 명시](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/infrastructure/kubernetes/proxy/resource.go#L512-L554)합니다. 미리 만든 Service 세 개는 EG가 붙인 `gateway.networking.k8s.io/gateway-name: example` 레이블로 프록시 Pod를 찾습니다.

## 노드 안에서 직접 빌드할 때

빌드마다 `image/`에 있는 Dockerfile과 제외 규칙을 함께 사용합니다. 기본 컨텍스트는 각 서비스의 `image/`이며 `.dockerignore`로 입력을 제한합니다. [Backstage](../backstage/image/Dockerfile.dockerignore)는 설정 검사를 위해 `backstage/`를, [Toolbox](../toolbox/image/Dockerfile.dockerignore)는 `uv.lock`을 읽기 위해 저장소 루트를 컨텍스트로 씁니다. 이 두 서비스에서는 [Dockerfile 전용 제외 파일](https://docs.docker.com/build/concepts/context/#filename-and-location)인 `image/Dockerfile.dockerignore`에 빌드 컨텍스트를 기준으로 제외할 경로를 적습니다.

[빌드 클라이언트](../scripts/k3s/build.py)는 `type=image,unpack=true`로 이미지를 등록합니다. 이때 kubelet과 같은 containerd의 `k8s.io` 네임스페이스와 `fuse-overlayfs` 스냅샷을 사용합니다. 로컬 태그는 kubelet이 회수하지 않도록 고정합니다.

## CRD와 Helm 릴리스

- [고정한 원본](../k8s/upstream.yaml)에서 Gateway API v1.7.1의 실험 채널 CRD 14개와 검증 정책 2개와 Envoy Gateway v1.10.1의 CRD 8개를 각각 적용합니다. 각 명령은 해당 묶음이 `Established`가 될 때까지 기다립니다.
- [gateway-helm](../gateway/config/controller/values.yml)은 `crds.enabled: false`와 `--skip-crds`로 컨트롤러를 설치합니다. 실습을 시작하면 오류 확장을 연결합니다. 부하 시험이 포함된 묶음에는 [RLS 설정](../gateway/config/controller/values-limits.yml)도 적용합니다.

## HTTP/3 응답 확인

`./scripts/codex-cloud.sh test`는 호스트에서 HTTP/2와 HTTP/3로 접속해 각각 200 응답을 확인합니다. `curl -V`의 Features를 확인하세요. Codex Cloud 기본 curl로 HTTP/3 단독 연결에서 408이 간헐적으로 발생하면 [비교용 curl](../scripts/codex-cloud-curl.sh)을 사용할 수 있습니다. 공개 릴리스의 체크섬을 확인하고 체크아웃 내부에 설치합니다.

```sh
bash scripts/codex-cloud-curl.sh
PATH="$PWD/local/codex-cloud/http3/bin:$PATH" ./scripts/codex-cloud.sh test
```

통합 검사에서는 부하를 의도적으로 올려 차단과 복구를 확인합니다. 다른 빌드나 부하 시험과 병행하면 RLS의 100ms 제한을 초과할 수 있습니다. [단계별 확인](gateway.md#자동-검증과-종료)을 참고하세요.
