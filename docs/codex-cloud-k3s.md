# Codex Cloud에서 단일 노드 k3s로 실행하기

앱 배포, 라우팅, 포털 권한, 로그인과 모의 메트릭을 한 노드의 Kubernetes API에서 관리합니다. [아키텍처 결정](adr/0011-k3s.md)과 [Kubernetes 매니페스트와 Helm values](../k8s/README.md)에서 구성과 변경 이유를 확인할 수 있습니다.

## 실행

Codex Cloud의 Linux x86-64 환경에서 UID 1000인 사용자로 실행합니다. rootless Docker 소켓 `/var/run/docker.sock`과 `/dev/fuse`에 접근할 수 있어야 합니다. 아래 명령은 저장소 루트에서 실행하세요. Bash, Python 3.12 이상, PyYAML 6, curl, jq, tar, flock, sha256sum을 사용합니다. 첫 실행에는 외부 릴리스와 이미지 레지스트리에 접근할 수 있어야 합니다.

```sh
bash .agents/skills/codex-cloud/scripts/probe.sh
./poc up all
./poc kubectl -n envoygateway-system get deploy,envoyproxy
./poc kubectl get deployments,statefulsets,pods -A
./poc kubectl get httproutes -A
./poc test
```

기본 묶음은 `core`입니다. 포털을 실습하려면 `./poc up backstage`를, Gateway와 SSO를 함께 테스트하려면 `./poc up gateway-tests`를 실행해도 됩니다. [묶음별 구성](setup.md#서비스-묶음)을 참고하세요. 기존 `./start.sh all`과 `bash scripts/codex-cloud.sh k3s up all`도 같은 실행기를 호출합니다.

이전 구성의 볼륨은 [호환되지 않습니다](#데이터와-종료). 새 볼륨에서 시작하세요.

## 실행 구조와 제약

1. [실행기](../scripts/codex-cloud.sh)가 k3s와 crun의 체크섬을 확인하고 노드 컨테이너 하나를 기동합니다. 호스트의 Docker는 이 노드의 볼륨과 루프백 포트를 관리합니다. 노드에는 FUSE와 iptables가 있는 이미지를 쓰고 [시작 스크립트](../scripts/k3s/node.sh)가 k3s 서버를 실행합니다.
2. [워크로드 원본](../k8s/README.md)에서 필요한 이미지를 고릅니다. 전체 구성은 GHCR의 프로젝트 이미지 8종과 외부 이미지 12종을 다이제스트로 고정합니다. cert-manager용 이미지 4종은 별도로 고정합니다. 각각 컨트롤러, 웹훅, CA 주입기, API 준비 상태를 확인하는 Job에 쓰입니다. External Secrets Operator는 컨트롤러 이미지 하나를 더 사용합니다. Grouper 웹과 워커는 같은 이미지를 쓰고 검증용 Pod는 Toolbox 이미지를 재사용합니다.
3. [노드 관리 코드](../scripts/k8s/engine.py)가 Namespace, Service와 RBAC를 준비합니다. 각 릴리스에서 받은 Gateway API와 Envoy Gateway의 CRD를 검증해 별도로 설치한 뒤 [포털 CRD](../portal/config/crds/)와 [오류 정책 CRD](../gateway/config/crds/)를 설치합니다. 이 작업에는 호스트의 kubeconfig를 쓰지 않습니다.
4. [Toolbox](toolbox.md)가 공개 설정과 실행 시 만든 비밀값을 사용해 정책을 게시합니다. cert-manager가 외부 HTTPS, 모의 메트릭과 AD의 LDAPS 인증서를 발급합니다. EG 내부 인증서와 OIDC HMAC 키는 공식 차트의 `certgen` Job이 관리합니다. [시작 스크립트](../start.sh)가 앱과 디렉터리를 초기화합니다. Keycloak의 ID 토큰은 k3s API 서버가 검증합니다.
5. `all`에서는 서비스별 네임스페이스에 Deployment 20개와 StatefulSet 2개, CPU 실험용 Pod 2개를 기동합니다. 이 수에는 CoreDNS, 로컬 볼륨 프로비저너, cert-manager와 External Secrets Operator가 포함되지 않습니다. [모의 메트릭](load-shedding.md#kubernetes-pod-cpu로-차단하기)은 실제 Pod의 UID와 EndpointSlice를 사용합니다. `certgen` Job과 전용 권한은 발급 직후 삭제합니다.

Codex Cloud에서 kube-proxy가 `iptables-nft`로 전체 규칙을 동기화할 때 `sendmsg() failed: Message too large` 오류가 발생하면 Service가 이전 Pod IP를 계속 가리킬 수 있습니다. 이를 방지하기 위해 [노드 시작 스크립트](../scripts/k3s/node.sh)에서만 `iptables-legacy`를 우선합니다. 새로 연 `docker exec` 셸은 기본 `PATH`를 사용하므로 규칙은 `iptables-legacy-save -t nat`로 확인하세요.

Codex Cloud 노드가 이미 실행 중이면 `./poc down`으로 종료한 뒤 `./poc up all`로 다시 시작해 변경 사항을 적용하세요. 같은 버전의 노드 데이터 볼륨은 유지됩니다.

**단일 사용자용 실습 환경입니다.** rootless Docker에서 노드 컨테이너를 `--privileged`로 실행하고 `/dev/fuse`를 연결합니다. Codex Cloud에 위임된 cgroup 하위 트리가 없어 crun의 cgroup 관리를 끕니다. Pod별 자원 상한과 Kubernetes 네트워크 정책은 제공하지 않습니다. 노드는 Pod 브리지에서 외부로 나가는 새 연결을 차단합니다. 데모 로그인, 관리 포트와 키를 외부에 공개하지 마세요.

공식 Envoy Gateway 컨트롤러가 [EnvoyProxy](../gateway/config/infrastructure/system.yml) 설정으로 공식 Envoy 이미지를 실행합니다. Gateway의 `status.addresses`에는 컨트롤러가 만든 `envoy` Service의 ClusterIP가 표시됩니다. 초기화 때 IP가 필요한 앱은 별도의 `gateway` Service로 같은 프록시 Pod에 접속합니다. 호스트에서는 루프백 포트로 [실제 요청과 준비 상태](poc-infra.md#gateway-준비-상태)를 확인하세요.

## Gateway 배치와 감시 범위

[공식 차트 설정](../gateway/config/controller/values.yml)에서 `GatewayNamespace`를 선택하고 [EnvoyProxy](../gateway/config/infrastructure/system.yml)에서 `mergeGateways: false`를 명시했습니다.

| 네임스페이스 | 주요 리소스 |
| --- | --- |
| `envoygateway-system` | Envoy Gateway, 오류 확장 서버(`custom-extension`), `EnvoyProxy/envoy-defaults`, EG 내부 Secret, 선택 기능인 RLS와 CPU 조회용 ServiceAccount |
| `poc-gateway` | Gateway와 Envoy, HTTPRoute와 라우트별 트래픽·인증 정책, 외부 HTTPS 인증서, RLS 전용 Valkey |
| `poc-datastore` | PostgreSQL과 Toolbox DB 계정 초기화 |
| `portal` | Backstage, 카탈로그, Component와 AccessPolicy |
| `grouper` | Grouper 웹과 워커 |
| `httpbun` | HTTPbun과 [Service에 연결하는 공통 요청 한도](../httpbun/config/traffic-policy.yaml) |
| `observability` | `aspire-dashboard`와 [UI용 `aspire`, OTLP 수집용 `otel-collector` Service](../aspire/config/service.yaml) |
| `mock-metrics` | 모의 메트릭 API와 인증서, 부하 실험용 Pod |
| `scimsandbox` | SCIM API 서버(`scim-server-impl-go`)와 관리 화면(`scim-server-ui-spring`) |
| 서비스 이름 | `ad`, `headlamp`, `keycloak`, `mailpit`, `mock-idp`, `relay`, `tests`, `toolbox` |
| `cert-manager` | 인증서 컨트롤러, 웹훅, CA 주입기와 실습용 서명 키 |
| `external-secrets` | [공유 키와 앱별 OIDC 비밀값](../k8s/README.md#공유-키와-인증-정보)을 발급하는 컨트롤러와 생성기 |

`NamespaceSelector`는 `kubernetes.io/metadata.name`에 `NotIn`을 적용합니다. `cert-manager`, `default`, `external-secrets`, `kube-node-lease`, `kube-public`, `kube-system`을 제외한 모든 네임스페이스를 감시하므로 새 업무 네임스페이스도 자동으로 포함됩니다. 공식 차트는 이 모드에서 클러스터 전체의 Secret 조회 권한을 부여하므로 이 목록으로 Secret 접근을 제한할 수는 없습니다.

[GatewayClass](../gateway/config/infrastructure/system.yml)의 `parametersRef`가 가리키는 `EnvoyProxy`도 감시 대상이어야 합니다. GatewayClass에서 EnvoyProxy를 참조할 때는 별도 ReferenceGrant가 필요 없습니다. 모든 HTTPRoute는 `poc-gateway`에 있으며 각 백엔드의 `config/reference-grant.yaml`이 해당 Service만 허용합니다. [관측용 ReferenceGrant](../aspire/config/reference-grant.yaml)는 `envoygateway-system`의 EnvoyProxy가 `observability`의 [OTLP Backend](../aspire/config/otlp.yaml)를 참조하도록 허용합니다. 이 Backend는 `otel-collector`의 DNS 이름을 사용하므로 Aspire Pod가 없는 구성에서도 Gateway가 시작됩니다. EG에서 `PermissiveTelemetryReferenceGrant`를 껐기 때문에 로그와 트레이스, 메트릭 전송에 이 권한이 필요합니다.

프록시 Pod는 네트워크 네임스페이스 안에서만 `net.ipv4.ip_unprivileged_port_start=1`을 설정합니다. EG의 기본 설정에서 두 컨테이너는 일반 사용자로 실행되며 Linux capability가 모두 제거됩니다. 루트 파일시스템은 [읽기 전용으로 명시](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/infrastructure/kubernetes/proxy/resource.go#L512-L554)합니다. 미리 만든 Service 세 개는 EG가 붙인 `gateway.networking.k8s.io/gateway-name: example` 레이블로 프록시 Pod를 찾습니다.

## CRD와 Helm 릴리스

`./poc up`을 실행하면 필요한 CRD와 차트를 순서대로 설치합니다. 컨트롤러만 시험할 때는 각 단계를 따로 실행할 수 있습니다.

```sh
./poc install gateway-api-crds
./poc install envoy-gateway-crds
./poc install envoy-gateway
./poc install cert-manager-crds
./poc install cert-manager
./poc install external-secrets-crds
./poc install external-secrets
./poc helm list
```

- [고정한 원본](../k8s/upstream.yaml)에서 Gateway API v1.7.1의 실험 채널 CRD 14개와 검증 정책 2개와 Envoy Gateway v1.10.1의 CRD 8개를 각각 적용합니다. 각 명령은 해당 묶음이 `Established`가 될 때까지 기다립니다.
- [gateway-helm](../gateway/config/controller/values.yml)은 `crds.enabled: false`와 `--skip-crds`로 컨트롤러를 설치합니다. 실습을 시작하면 오류 확장을 연결합니다. 부하 시험이 포함된 묶음에는 [RLS 설정](../gateway/config/controller/values-limits.yml)도 적용합니다.
- `./poc install cert-manager-crds`는 공식 릴리스 v1.22.0의 CRD 6개를 설치합니다. `./poc install cert-manager`는 [공식 Helm 차트](../cert-manager/config/values.yaml)를 설치하고 웹훅이 준비되면 [실습용 CA](../cert-manager/config/ca.yaml)를 만듭니다. EG만 단독으로 설치할 때는 두 단계를 생략할 수 있습니다.
- `./poc install external-secrets-crds`는 공식 차트 3.0.0에서 Password 생성기에 필요한 CRD 3개를 추출해 설치합니다. `./poc install external-secrets`는 [네임스페이스 범위로 제한한 컨트롤러](../external-secrets/config/values.yaml)를 설치합니다.
- `./poc up dashboards`는 [Headlamp 공식 차트](https://headlamp.dev/docs/latest/installation/in-cluster/#using-helm) 0.46.0을 설치합니다. Keycloak 주소를 클러스터 안에서 찾을 수 있도록 [차트 설정](../headlamp/config/values.yaml)에 Gateway의 IP를 추가합니다. 같은 릴리스에 포함된 [HTTPRoute](../gateway/config/observability/headlamp.yml)는 Service의 80번 포트를 거쳐 Pod의 4466번 포트로 연결됩니다. 차트 설정이나 이 경로를 수정했다면 `./poc install headlamp`로 다시 적용합니다.
- `./poc up limits`는 사용자별 암호를 준비한 뒤 [Valkey 차트 1.1.1](../valkey/config/values.yaml)을 설치합니다. [접근 권한](poc-infra.md#valkey-영속화)은 차트의 `auth.aclUsers`에서 설정합니다. 설정을 다시 적용할 때는 `./poc install valkey`를 사용합니다. 데이터는 `poc-gateway`의 `valkey-data` PVC에 남습니다.
- `./poc helm list`로 모든 릴리스를 확인합니다. 개별 릴리스는 `./poc helm status envoy-gateway -n envoygateway-system`, `./poc helm status headlamp -n headlamp`, `./poc helm status valkey -n poc-gateway`, `./poc helm status cert-manager -n cert-manager`, `./poc helm status external-secrets -n external-secrets`로 조회합니다. `./poc down`은 Envoy Gateway, Headlamp, Valkey 릴리스를 제거합니다. cert-manager, External Secrets Operator, CRD와 데이터는 유지합니다.

컨트롤러 메트릭을 수동으로 조회할 수 있습니다. 컨트롤러, Envoy와 RLS의 Pod 템플릿에서 `prometheus.io/*` 어노테이션만 제거했습니다. cert-manager는 [Helm 후처리 플러그인](../cert-manager/config/helm-plugins/manual-metrics/plugin.yaml)으로 수집 어노테이션을 제거하고 리스너를 유지합니다. 호스트의 19001 포트는 Envoy 관리용입니다.

```sh
./poc kubectl get --raw /api/v1/namespaces/envoygateway-system/services/envoy-gateway:19001/proxy/metrics
./poc kubectl get --raw /api/v1/namespaces/cert-manager/services/cert-manager:9402/proxy/metrics
```

## Secret과 파일 마운트

[배포 원본](../k8s/README.md#공유-키와-인증-정보)에서 발급 주체와 사용처를 확인할 수 있습니다. Git에는 발급 설정, Secret 이름과 키 이름만 저장합니다. `./poc kubectl get secrets -A`는 클러스터의 실제 이름, 유형과 키 개수를 보여 줍니다. Helm 릴리스 기록과 웹훅 CA도 포함됩니다. 공개 GHCR 이미지를 받는 데 레지스트리 Secret은 필요하지 않습니다.

워크로드의 설정과 비밀 파일은 ConfigMap과 Secret으로 전달합니다. [영속 데이터](../k8s/README.md#영속-데이터)는 PVC에 저장합니다. 앱에서 [노드 경로](../k8s/README.md#노드에-남은-경로)를 직접 마운트하는 경우는 두 가지입니다. [노드 볼륨 백업](poc-infra.md#백업과-별도-프로젝트-복원)에는 Kubernetes Secret과 계정 정보가 포함되므로 접근을 제한하세요.

## 이미지 저장소

`./poc up all`은 [이미지 잠금 파일](../k8s/images.lock.json)에 기록된 GHCR 이미지와 공식 이미지를 k3s의 containerd로 직접 받습니다. 같은 다이제스트의 이미지가 노드에 있으면 다시 받지 않습니다. 이 경로에서는 BuildKit을 설치하거나 실행하지 않습니다. 호스트 Docker에는 노드 이미지만 필요합니다.

빌드마다 `image/`에 있는 Dockerfile과 제외 규칙을 함께 사용합니다. 기본 컨텍스트는 각 서비스의 `image/`이며 `.dockerignore`로 입력을 제한합니다. [Backstage](../backstage/image/Dockerfile.dockerignore)는 설정 검사를 위해 `backstage/`를, [Toolbox](../toolbox/image/Dockerfile.dockerignore)는 `uv.lock`을 읽기 위해 저장소 루트를 컨텍스트로 씁니다. 이 두 서비스에서는 [Dockerfile 전용 제외 파일](https://docs.docker.com/build/concepts/context/#filename-and-location)인 `image/Dockerfile.dockerignore`에 빌드 컨텍스트를 기준으로 제외할 경로를 적습니다.

`./poc storage`로 노드 볼륨의 실제 사용량과 CRI 이미지 목록을 확인합니다. `./k3s`에는 containerd 사용량이, `./storage`에는 각 PVC의 사용량이 이미 포함돼 있습니다. 이미지별 크기를 단순히 더하면 여러 이미지가 공유하는 레이어를 중복해서 세게 됩니다. [containerd 설정](../scripts/k3s/containerd.toml)에 따라 압축된 레이어는 해제 후 폐기할 수 있습니다.

[첫 이식 때의 6.4 GiB](adr/0011-k3s.md)는 기존 이미지 저장소를 그대로 둔 채 노드를 추가했을 때의 증가분입니다. 아래 표의 노드 전체 크기와는 측정 기준이 다릅니다.

### Codex Cloud에서 측정한 사용량

빈 `v5` 노드 볼륨으로 `./poc up all`을 실행해 앱 워크로드 22개가 준비될 때까지 **13분 23초** 걸렸습니다. 호스트에 있던 노드 이미지, 실행 파일과 Helm 차트를 재사용했고 노드의 containerd가 앱 이미지 20종을 새로 받았습니다.

`./poc down` 후 같은 볼륨으로 `./poc up all`을 다시 실행하니 **5분 16초** 걸렸습니다. 종료에 걸린 33초는 별도입니다. 앱 이미지를 다시 받지 않았고 PVC와 PV 6쌍, PostgreSQL의 DB 식별자와 소유자, SCIM 워크스페이스, 두 CA와 ESO가 생성한 키가 유지됐습니다. 실제 소요 시간은 이미지 다운로드 속도와 AD, Keycloak, Grouper 초기화 시간에 따라 달라집니다.

| 첫 기동 직후 측정 대상 | 사용량 |
| --- | ---: |
| containerd 이미지와 스냅샷 | 5.78 GiB |
| containerd를 제외한 k3s 파일과 클러스터 상태 | 0.30 GiB |
| PVC 6개와 노드 설정 | 0.20 GiB |
| **노드 데이터 볼륨 합계** | **6.28 GiB** |
| 별도로 보관한 호스트 실행 파일과 차트 등 | 0.15 GiB |

첫 기동 직후 PVC의 요청 용량은 총 3.89 GiB였고 실제로 사용한 공간은 약 203 MiB였습니다. containerd 사용량의 99% 이상은 `fuse-overlayfs` 스냅샷이 차지했습니다. 압축 콘텐츠 디렉터리에는 424 KiB가 남았습니다. 앱 이미지는 노드의 containerd에서만 보관했고 로컬 BuildKit 캐시는 만들지 않았습니다. 실행 중인 노드 컨테이너 등을 포함한 호스트 전체의 `df` 증가분은 약 6.97 GiB였습니다.

### 프로젝트 이미지 갱신

[워크플로](../.github/workflows/build-image.yml)가 `main`과 `codex/k3s-fuse-overlayfs`에 올라온 빌드 입력을 확인합니다. [빌드 대상 8종](../scripts/k8s/images.py) 중 입력이 바뀐 이미지만 AMD64와 ARM64 러너에서 각각 빌드합니다. 입력이 그대로인 이미지는 기존 다이제스트와 소스 커밋을 유지합니다. 수동 실행은 8종을 모두 다시 빌드합니다.

- 이미지와 OCI 인덱스를 게시하는 작업은 `GITHUB_TOKEN`과 `packages: write` 권한을 씁니다. 두 아키텍처의 이미지를 `ghcr.io/<소유자>/<저장소>/<서비스>:<소스 커밋>` 태그 하나로 묶습니다. 실행기는 인덱스 다이제스트로 노드에 맞는 이미지를 내려받습니다.
- [actions.lock](../.github/workflows/actions.lock)은 워크플로의 액션과 커밋을 고정합니다. 액션을 바꿀 때는 [공식 확장](https://gh.io/actions-lockfile)으로 `gh actions-lock`을 실행하고 `gh actions-lock --verify`로 확인합니다.
- `k8s-images` 산출물은 게시가 끝난 8개 이미지의 다이제스트, 소스 커밋과 입력 파일 해시를 담습니다. 이미지를 갱신할 때는 빌드에 성공한 워크플로의 실행 ID를 사용하세요. 이 단계에만 인증된 GitHub CLI가 필요합니다.

```sh
gh run list --branch "$(git branch --show-current)" --json databaseId,name,conclusion
./poc images "$RUN_ID"
git diff -- k8s/images.lock.json
./poc up all
```

`Build k8s images` 실행 목록에서 빌드에 성공하고 `k8s-images` 산출물이 남아 있는 실행을 고르세요. 그 실행의 `databaseId`가 `RUN_ID`입니다. GitHub CLI가 산출물 저장소로 리디렉션할 수 없는 환경에서는 해당 실행의 ZIP을 받아 `./poc images "$RUN_ID" --archive k8s-images.zip`으로 가져올 수 있습니다. 이때 GitHub API에서 ZIP의 SHA-256을 확인합니다.

`./poc images`는 실행 결과와 커밋, 현재 체크아웃에서 Git이 추적하는 빌드 입력을 검증한 후 파일을 교체합니다. 다이제스트를 확인한 뒤 변경된 잠금 파일을 커밋하세요. 빌드 입력이 그대로라면 다음 실행에서는 빌드를 건너뛰고 새 러너에서 로그인 없이 이미지를 받을 수 있는지 확인합니다. 포크에서는 처음 게시한 패키지의 공개 범위도 확인하세요.

### 직접 빌드할 때

```sh
POC_IMAGES=local ./poc up all
./poc build eg-extension
POC_PREBUILT=1 ./poc up all
```

첫 명령은 선택한 묶음의 프로젝트 이미지를 노드에서 빌드합니다. 두 번째 명령은 확장 이미지만 다시 빌드합니다. 세 번째 명령은 방금 빌드한 확장 이미지와 노드에 남아 있는 나머지 로컬 이미지로 서비스를 시작합니다. `./poc build all`로 빌드만 할 수도 있습니다. 다음 기동에서 환경 변수를 생략하면 잠금 파일의 이미지로 돌아갑니다.

[빌드 클라이언트](../scripts/k3s/build.py)는 `type=image,unpack=true`로 이미지를 등록합니다. 이때 kubelet과 같은 containerd의 `k8s.io` 네임스페이스와 `fuse-overlayfs` 스냅샷을 사용합니다. 로컬 태그는 kubelet이 회수하지 않도록 고정합니다. 두 모드를 번갈아 쓰면 양쪽에서 만든 이미지가 함께 남을 수 있습니다.

`POC_IMAGES=local POC_COMPACT_BUILD=1 ./poc up all`은 각 이미지 등록 후 **이 노드의 기존 BuildKit 캐시 전체를 정리**합니다. 공간이 부족한 전용 노드에서만 선택하세요. 재빌드 시 의존성을 다시 받습니다. 앱 데이터와 외부 이미지에는 영향을 주지 않습니다.

## HTTP/3 응답 확인

`./poc test`는 호스트에서 HTTP/2와 HTTP/3로 접속해 각각 200 응답을 확인합니다. `curl -V`의 Features를 확인하세요. Codex Cloud 기본 curl로 HTTP/3 단독 연결에서 408이 간헐적으로 발생하면 [비교용 curl](../scripts/codex-cloud-curl.sh)을 사용할 수 있습니다. 공개 릴리스의 체크섬을 확인하고 체크아웃 내부에 설치합니다.

```sh
bash scripts/codex-cloud-curl.sh
PATH="$PWD/local/codex-cloud/http3/bin:$PATH" ./poc test
```

통합 검사에서는 부하를 의도적으로 올려 차단과 복구를 확인합니다. 다른 빌드나 부하 시험과 병행하면 RLS의 100ms 제한을 초과할 수 있습니다. [단계별 확인](gateway.md#자동-검증과-종료)을 참고하세요.

## 데이터와 종료

```sh
./poc stop limits
./poc down
```

노드 이름은 `envoygateway-cloud-<체크아웃 절대 경로 SHA-256 앞 12자>-k3s`입니다. 같은 이름에 `-data-v5`를 붙인 볼륨을 `/var/lib/poc`에 마운트합니다. k3s와 이미지 저장소는 `k3s/`, 노드 인증 설정은 `node/`, 로컬 빌드를 선택했을 때 생기는 캐시는 `buildkit/`에 남습니다. 기본 StorageClass `local-path`의 프로비저너는 [노드 설정](../scripts/k3s/node.sh)에 따라 `storage/` 아래에 PVC별 디렉터리를 만듭니다. 이 클래스는 `WaitForFirstConsumer`를 사용하므로 첫 Pod가 배치되기 전까지 PVC가 `Pending`이어도 정상입니다.

`./poc storage`에서 PVC의 연결 상태, 할당 용량과 디렉터리별 실제 사용량을 확인합니다. 이 노드에서는 PV 6개가 모두 `spec.local`을 사용합니다. 데이터는 해당 노드에 묶이며 로컬 프로비저너는 요청한 크기만큼 디스크를 미리 점유하거나 그 크기로 사용량을 제한하지 않습니다. `./poc down`은 PVC를 유지합니다. **PVC 자체를 삭제하면** 기본 회수 정책 `Delete`에 따라 해당 PV와 데이터가 삭제됩니다.

**이전 볼륨과 호환되지 않습니다.** `v5`부터 첫 기동 때 PostgreSQL에 `svc_toolbox`를 만들고 ESO가 Valkey 상태 검사용 암호를 발급합니다. `v4`까지의 볼륨은 보존하고 새 볼륨을 처음부터 초기화합니다. 이전 버전이 실행 중이면 업데이트 전에 `./poc down`으로 종료하세요. 새 볼륨에서 발급된 [공개 CA를 다시 등록](setup.md#로컬-계정과-tls)해야 합니다.

Samba AD를 처음 구성할 때는 POSIX ACL을 지원하는 파일시스템이 필요합니다. 기본 디스크 볼륨을 사용하세요. Codex Cloud에서 노드 볼륨 전체를 `tmpfs`로 바꾸면 도메인 생성 중 ACL 설정이 실패하고 재시작 후 `NT_STATUS_CANT_ACCESS_DOMAIN_INFO`가 나타날 수 있습니다.

`down`은 이 노드에서 관리하는 앱과 메트릭 API를 종료하고 노드 컨테이너를 제거합니다. 노드의 데이터 볼륨은 유지합니다. [백업과 복원](poc-infra.md#백업과-별도-프로젝트-복원) 전에 요청과 배치 처리가 끝났는지 확인하세요.
