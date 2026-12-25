# Codex Cloud에서 단일 노드 k3s로 실행하기

로컬 PC에서 쓰던 매니페스트를 Codex Cloud의 단일 노드 k3s에 배포합니다. 호스트에 kubectl을 설치할 필요는 없습니다. [k3s를 선택한 이유](adr/0011-k3s.md)와 [서비스별 설정 위치](../k8s/README.md)를 참고하세요.

## 실행

Codex Cloud의 Linux x86-64 환경에서 실행합니다. 사용자 UID는 1000이어야 합니다. rootless Docker 소켓 `/var/run/docker.sock`과 `/dev/fuse`에 접근할 수 있어야 합니다. Bash, Git, Python 3.12 이상, PyYAML 6, curl, jq, tar, flock, sha256sum을 사용합니다. 첫 실행에는 외부 릴리스와 이미지 레지스트리에 접근할 수 있어야 합니다. 아래 명령은 저장소 루트에서 실행하세요.

새 셸에서는 먼저 `POC_PROVIDER=codex-cloud`를 지정하세요. 이 값이 없으면 `./poc`와 루트의 시작·종료 스크립트가 로컬 PC용 kind 클러스터를 사용합니다.

```sh
export POC_PROVIDER=codex-cloud
bash .agents/skills/codex-cloud/scripts/probe.sh
./poc up gateway-tests
./poc kubectl -n envoygateway-system get deploy,envoyproxy
./poc kubectl get deployments,statefulsets,pods -A
./poc kubectl get httproutes -A
./poc test
```

`./poc up`의 기본 묶음은 `core`입니다. 위 예제는 Gateway와 SSO를 함께 검사하므로 `gateway-tests`를 지정했습니다. HTTP/3에서 408이 반복되면 [curl 버전과 실행 경로](#http3-응답-확인)를 확인하세요. 포털을 실습할 때는 [서비스 묶음](setup.md#서비스-묶음)에서 `backstage`를 고르세요.

**이전 구성의 볼륨은 [호환되지 않습니다](#데이터와-종료).** 다른 버전에서 쓰던 데이터가 필요하면 이전 체크아웃을 남겨 두고 새 디렉터리에서 시작하세요.

### 자원이 부족할 때

가령 Gateway 검사를 마치고 Grouper와 SCIM을 점검할 때는 다음과 같이 전환합니다. `up`은 앞서 띄운 묶음을 자동으로 종료하지 않습니다.

```sh
./poc stop limits
./poc stop dashboards
./poc up scim
```

`scim`은 알림을 쓰지 않아 새 환경에서 RabbitMQ와 Knative를 설치하지 않습니다. 이벤트 전달까지 확인하려면 `./poc up grouper`로 시작하세요. Serving의 수신 예제와 관측 도구까지 필요할 때만 `./poc up knative`를 사용합니다. 이미 설치된 운영자와 컨트롤러는 앱을 중지해도 남습니다.

Pod 로그에 `couldn't initialize inotify: too many open files`나 `The configured user limit (128) on the number of inotify instances has been reached`가 보이면 `cat /proc/sys/fs/inotify/max_user_instances`로 사용자별 한도를 확인하세요. 한도가 128개인 Cloud 환경에서는 RabbitMQ 운영자와 Aspire가 감시를 시작하지 못했습니다. 같은 사용자가 띄운 다른 실습 노드가 있는지도 살펴보세요. 여러 묶음이 필요할 때는 [kind 통합 검사](testing.md)에서 전체 구성을 검증할 수 있습니다.

## 실행 구조와 제약

1. [실행기](../scripts/codex-cloud.sh)가 k3s와 crun의 체크섬을 확인하고 노드 컨테이너 하나를 기동합니다. 호스트의 Docker는 이 노드의 볼륨과 루프백 포트를 관리합니다. 노드 이미지는 FUSE와 iptables를 포함합니다. [시작 스크립트](../scripts/k3s/node.sh)가 k3s 서버를 실행합니다.
2. [워크로드 원본](../k8s/README.md)에서 선택한 묶음에 필요한 이미지를 확인합니다. Grouper 웹과 워커는 같은 이미지를 쓰고 검증용 Pod는 Toolbox 이미지를 재사용합니다. 이미지 버전과 다이제스트는 [프로젝트 이미지](../k8s/images.lock.json)와 [외부 배포본](../k8s/upstream.yaml)에서 확인하세요.
3. 실행기가 [로컬 Git과 Flux](../flux/README.md)를 설치합니다. Flux가 네임스페이스, Service와 RBAC를 적용하고 Gateway API와 Envoy Gateway의 CRD, [포털 CRD](../portal/config/crds/)와 [오류 정책 CRD](../gateway/config/crds/)를 설치합니다. 호스트의 kubeconfig는 사용하지 않습니다.
4. ESO가 생성한 인증 정보는 클러스터 안에서 서비스별 Secret에 전달합니다. cert-manager가 [서버 인증서](poc-infra.md#인증서와-키-갱신)를 발급하고 Envoy Gateway 차트의 `certgen` Job은 내부 인증서와 OIDC 쿠키의 HMAC 키를 관리합니다. 인증서 발급에 성공하면 Helm이 Job과 전용 권한을 삭제합니다.
5. [시작 스크립트](../start.sh)가 선택한 앱에 필요한 초기화 Job을 실행하도록 Flux에 요청합니다. [Toolbox](toolbox.md)는 디렉터리와 실제 서비스 상태를 확인합니다. k3s API 서버는 Keycloak의 ID 토큰을 검증합니다. 부하 실험을 선택하면 [모의 메트릭 서버](load-shedding.md#kubernetes-pod-cpu로-차단하기)가 실험용 Deployment 두 개의 Pod UID와 EndpointSlice를 읽습니다.

Codex Cloud에서 kube-proxy가 `iptables-nft`로 전체 규칙을 동기화할 때 `sendmsg() failed: Message too large` 오류가 날 수 있습니다. 그 결과 Service가 이전 Pod IP를 계속 가리킬 수 있어 [노드 시작 스크립트](../scripts/k3s/node.sh)에서만 `iptables-legacy`를 우선합니다. 새로 연 `docker exec` 셸은 기본 `PATH`를 사용하므로 규칙은 `iptables-legacy-save -t nat`로 확인하세요.

노드 시작 스크립트를 수정했다면 `./poc down`으로 노드를 종료하고 이전과 같은 묶음을 시작하세요. 같은 경로에서 같은 버전을 쓰면 기존 데이터 볼륨을 다시 연결합니다.

**단일 사용자용 실습 환경입니다.** rootless Docker에서 노드 컨테이너를 `--privileged`로 실행하고 `/dev/fuse`를 연결합니다. Codex Cloud에 위임된 cgroup 하위 트리가 없어 crun의 cgroup 관리를 끕니다. Pod별 자원 상한과 Kubernetes 네트워크 정책은 제공하지 않습니다. 노드는 Pod 브리지에서 외부로 나가는 새 연결을 차단합니다. 데모 로그인, 관리 포트와 키를 외부에 공개하지 마세요.

공식 Envoy Gateway 컨트롤러가 [EnvoyProxy](../gateway/config/infrastructure/system.yml) 설정으로 공식 Envoy 이미지를 실행합니다. Gateway의 `status.addresses`에는 컨트롤러가 만든 `envoy` Service의 ClusterIP가 표시됩니다. 초기화 때 IP가 필요한 앱은 별도의 `gateway` Service로 같은 프록시 Pod에 접속합니다. 호스트에서는 루프백 포트로 [실제 요청과 준비 상태](poc-infra.md#gateway-준비-상태)를 확인하세요.

## Gateway 배치와 감시 범위

[공식 차트 설정](../gateway/config/controller/values.yml)에서 `GatewayNamespace`를 선택하고 [EnvoyProxy](../gateway/config/infrastructure/system.yml)에서 `mergeGateways: false`를 명시했습니다.

| 네임스페이스 | 주요 리소스 |
| --- | --- |
| `envoygateway-system` | Envoy Gateway, 오류 확장 서버(`custom-extension`), `EnvoyProxy/envoy-defaults`, EG 내부 Secret, 선택 기능인 RLS와 CPU 조회용 ServiceAccount |
| `poc-gateway` | Gateway와 Envoy, HTTPRoute와 라우트별 트래픽·인증 정책, 외부 HTTPS 인증서, RLS 전용 Valkey |
| `poc-datastore` | PostgreSQL |
| `portal` | Backstage, 알림 중계기, `Component`, `AccessPolicy`, `ScimConnection` |
| `grouper` | Grouper 웹과 워커 |
| `httpbun` | HTTPbun과 [Service에 연결하는 공통 요청 한도](../httpbun/config/traffic-policy.yaml) |
| `observability` | [Aspire UI·OTLP Service](../aspire/config/service.yaml), [OpenTelemetry Collector](../otel-collector/config/values.yaml), Target Allocator |
| `mock-metrics` | 모의 메트릭 API와 인증서, 부하 실험용 Deployment |
| `scimsandbox` | SCIM API 서버(`scim-server-impl-go`)와 관리 화면(`scim-server-ui-spring`) |
| `toolbox` | Toolbox, 카탈로그·DB·AD 초기화 Job |
| `flux-system`, `gitops` | Flux 컨트롤러와 로컬 Git 서버, 공통 리소스 동기화 |
| `vault`, `vaultwarden` | OpenBao, Vaultwarden |
| `rabbitmq-system`, `rabbitmq` | RabbitMQ 운영자, 브로커와 큐 |
| `knative-operator`, `knative-eventing`, `knative-serving` | Knative 운영자, 이벤트 전달과 요청 처리 |
| 각 서비스와 같은 이름 | `ad`, `headlamp`, `keycloak`, `mailpit`, `mock-idp`, `tests` |
| `cert-manager` | 인증서 컨트롤러, 웹훅, CA 주입기와 실습용 서명 키 |
| `external-secrets` | [공유 키와 앱별 OIDC 비밀값](../k8s/README.md#공유-키와-인증-정보)을 발급하는 컨트롤러와 생성기 |

Envoy Gateway의 `NamespaceSelector`는 `kubernetes.io/metadata.name`에 `NotIn`을 적용합니다. `cert-manager`, `default`, `external-secrets`, `kube-node-lease`, `kube-public`, `kube-system`을 제외한 모든 네임스페이스를 감시합니다. 새 업무 네임스페이스도 자동으로 포함됩니다. 공식 차트는 이 모드에서 클러스터 전체의 Secret 조회 권한을 부여하므로 이 목록으로 Secret 접근을 제한할 수는 없습니다.

[GatewayClass](../gateway/config/infrastructure/system.yml)의 `parametersRef`가 가리키는 `EnvoyProxy`도 감시 대상이어야 합니다. GatewayClass에서 EnvoyProxy를 참조할 때는 별도 ReferenceGrant가 필요 없습니다. 고정 HTTPRoute는 `poc-gateway`에 있으며 각 백엔드의 `config/reference-grant.yaml`이 해당 Service를 허용합니다. [관측용 ReferenceGrant](../aspire/config/reference-grant.yaml)는 `envoygateway-system`의 EnvoyProxy가 `observability`의 [OTLP Backend](../aspire/config/otlp.yaml)를 참조하도록 허용합니다. 이 Backend는 `otel-collector`의 DNS 이름을 사용하므로 관측 Pod가 없는 구성에서도 Gateway가 시작됩니다. Collector가 실행 중이면 수신한 데이터에 [Pod 메타데이터](poc-infra.md#aspire-대시보드)를 붙여 Aspire로 보냅니다.

프록시 Pod는 네트워크 네임스페이스 안에서만 `net.ipv4.ip_unprivileged_port_start=1`을 설정합니다. EG의 기본 설정에서 두 컨테이너는 일반 사용자로 실행되며 Linux capability가 모두 제거됩니다. 루트 파일시스템은 [읽기 전용으로 명시](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/infrastructure/kubernetes/proxy/resource.go#L512-L554)합니다. 미리 만든 Service 세 개는 EG가 붙인 `gateway.networking.k8s.io/gateway-name: example` 레이블로 프록시 Pod를 찾습니다.

## CRD와 Helm 릴리스

[공통 설치 절차](../k8s/README.md#crd와-helm-릴리스)를 따릅니다. Codex Cloud에서 `./poc down`은 Envoy Gateway, Headlamp, Valkey 릴리스를 제거합니다. cert-manager, External Secrets Operator, CRD와 데이터는 유지합니다.

## Secret과 파일 마운트

[배포 원본](../k8s/README.md#공유-키와-인증-정보)에서 발급 주체와 사용처를 확인할 수 있습니다. Git에는 발급 설정, Secret 이름과 키 이름만 저장합니다. `./poc kubectl get secrets -A`는 클러스터의 실제 이름, 유형과 키 개수를 보여 줍니다. Helm 릴리스 기록과 웹훅 CA도 포함됩니다. 공개 GHCR 이미지를 받는 데 레지스트리 Secret은 필요하지 않습니다.

워크로드의 설정과 비밀 파일은 ConfigMap과 Secret으로 전달합니다. [영속 데이터](../k8s/README.md#영속-데이터)는 PVC에 저장합니다. 앱에서 [노드 경로](../k8s/README.md#노드에-남은-경로)를 직접 마운트하는 경우는 두 가지입니다. [노드 볼륨 백업](#데이터와-종료)에는 Kubernetes Secret과 계정 정보가 포함되므로 접근을 제한하세요.

## 이미지 저장소

`./poc up all`은 [이미지 잠금 파일](../k8s/images.lock.json)에 기록된 GHCR 이미지와 공식 이미지를 k3s의 containerd로 직접 받습니다. 같은 다이제스트의 이미지가 노드에 있으면 다시 받지 않습니다. 이 경로에서는 BuildKit을 설치하거나 실행하지 않습니다. 호스트 Docker에는 노드 이미지만 필요합니다.

빌드마다 `image/`에 있는 Dockerfile과 제외 규칙을 함께 사용합니다. 기본 컨텍스트는 각 서비스의 `image/`이며 `.dockerignore`로 입력을 제한합니다. [Backstage](../backstage/image/Dockerfile.dockerignore)는 설정 검사를 위해 `backstage/`를, [Toolbox](../toolbox/image/Dockerfile.dockerignore)는 `uv.lock`을 읽기 위해 저장소 루트를 컨텍스트로 씁니다. 두 서비스는 [Dockerfile 전용 제외 파일](https://docs.docker.com/build/concepts/context/#filename-and-location)인 `image/Dockerfile.dockerignore`에 제외할 경로를 적습니다. 각 경로의 기준은 빌드 컨텍스트입니다.

`./poc storage`로 노드 볼륨의 실제 사용량과 CRI 이미지 목록을 확인합니다. `./k3s`에는 containerd 사용량이, `./storage`에는 각 PVC의 사용량이 이미 포함돼 있습니다. 이미지별 크기를 단순히 더하면 공유 레이어를 여러 번 세게 됩니다. [containerd 설정](../scripts/k3s/containerd.toml)에 따라 압축된 레이어는 해제 후 폐기할 수 있습니다.

[이전 구성의 측정 기록](#codex-cloud에서-측정한-사용량)에는 호스트와 노드의 사용량을 따로 기록했습니다.

### 프로젝트 이미지 갱신

[Actions로 서비스별 이미지를 갱신하는 방법](../k8s/README.md#프로젝트-이미지-갱신)은 모든 실행 환경에서 같습니다.

### 직접 빌드할 때

```sh
POC_IMAGES=local ./poc up all
./poc build eg-extension
POC_PREBUILT=1 ./poc up all
```

첫 명령으로 선택한 묶음의 프로젝트 이미지를 노드에서 빌드합니다. 이후 확장 이미지만 다시 빌드하려면 두 번째 명령을 실행하세요. 세 번째 명령으로 서비스를 시작하면 방금 빌드한 확장 이미지와 노드에 남아 있는 다른 로컬 이미지를 씁니다. `./poc build all`로 빌드만 할 수도 있습니다. 다음 기동에서 환경 변수를 생략하면 잠금 파일의 이미지로 돌아갑니다.

[빌드 클라이언트](../scripts/k3s/build.py)는 `type=image,unpack=true`로 이미지를 등록합니다. 이때 kubelet과 같은 containerd의 `k8s.io` 네임스페이스와 `fuse-overlayfs` 스냅샷을 사용합니다. 로컬 태그는 kubelet이 회수하지 않도록 고정합니다. 두 모드를 번갈아 쓰면 양쪽에서 만든 이미지가 함께 남을 수 있습니다.

`POC_IMAGES=local POC_COMPACT_BUILD=1 ./poc up all`은 각 이미지 등록 후 **이 노드의 기존 BuildKit 캐시 전체를 정리**합니다. 공간이 부족한 전용 노드에서만 선택하세요. 재빌드 시 의존성을 다시 받습니다. 앱 데이터와 외부 이미지에는 영향을 주지 않습니다.

### 회사 프록시 뒤에서 이미지 빌드

실행기는 호스트의 프록시 환경을 노드와 BuildKit 빌드에 전달합니다. 프록시가 발급한 인증서를 신뢰해야 한다면 공개 CA가 든 PEM 번들의 절대 경로를 `CODEX_BUILD_CA`로 지정합니다. 기본값은 `/etc/ssl/certs/ca-certificates.crt`입니다. 패키지 설치에는 BuildKit의 `build_ca` 시크릿 마운트를 사용합니다. 호스트에서 실행하는 curl도 다운로드 서버의 인증서를 신뢰할 수 있어야 합니다.

## HTTP/3 응답 확인

`./poc test`는 호스트에서 HTTP/2와 HTTP/3로 접속해 각각 200 응답을 확인합니다. `curl -V`의 Features를 확인하세요. Codex Cloud 기본 curl로 HTTP/3 단독 연결에서 408이 간헐적으로 발생하면 [비교용 curl](../scripts/codex-cloud-curl.sh)을 사용할 수 있습니다. 공개 릴리스의 체크섬을 확인하고 체크아웃 내부에 설치합니다.

```sh
bash scripts/codex-cloud-curl.sh
PATH="$PWD/.local/codex-cloud/http3/bin:$PATH" ./poc test
```

통합 검사에서는 부하를 의도적으로 올려 차단과 복구를 확인합니다. 다른 빌드나 부하 시험과 병행하면 RLS의 100ms 제한을 초과할 수 있습니다. [단계별 확인](gateway.md#자동-검증과-종료)을 참고하세요.

## 데이터와 종료

```sh
./poc stop limits
./poc down
```

노드 이름은 `envoygateway-cloud-<체크아웃 절대 경로 SHA-256 앞 12자>-k3s`입니다. 같은 이름에 `-data-v5`를 붙인 볼륨을 `/var/lib/poc`에 마운트합니다. k3s와 이미지 저장소는 `k3s/`, 노드 인증 설정은 `node/`, 로컬 빌드 캐시는 `buildkit/`에 남습니다. 기본 StorageClass `local-path`의 프로비저너는 [노드 설정](../scripts/k3s/node.sh)에 따라 `storage/` 아래에 PVC별 디렉터리를 만듭니다. 이 클래스는 `WaitForFirstConsumer`를 사용하므로 첫 Pod가 배치되기 전까지 PVC가 `Pending`이어도 정상입니다.

`./poc storage`에서 PVC의 연결 상태, 할당 용량과 디렉터리별 실제 사용량을 확인합니다. `./poc kubectl get pvc -A`로 차트와 운영자가 만든 PVC도 확인하세요. Flux의 `git` PVC는 [읽기 전용 로컬 PV](../flux/config/git.yaml)에 연결합니다. 데이터는 해당 노드에만 저장됩니다. 로컬 프로비저너는 요청한 크기만큼 디스크를 미리 점유하거나 그 크기로 사용량을 제한하지 않습니다. `./poc down`은 PVC를 유지합니다. **회수 정책이 `Delete`인 PVC를 삭제하면 해당 PV와 데이터도 삭제됩니다.** `flux-git` PV의 회수 정책은 `Retain`입니다.

**이전 버전에서 쓰던 볼륨을 새 환경에 연결하지 마세요.** 볼륨 이름에 `v5`가 있어도 새 초기화 절차와 호환된다는 뜻은 아닙니다. 업데이트하기 전에 기존 체크아웃에서 `./poc down`을 실행하고 새 경로에서 초기화하세요. 테스트 브라우저에는 새로 발급된 `.local/codex-cloud/ca.pem`을 [공개 CA로 등록](setup.md#로컬-계정과-tls)하세요.

Samba AD를 처음 구성할 때는 POSIX ACL을 지원하는 파일시스템이 필요합니다. 기본 디스크 볼륨을 사용하세요. Codex Cloud에서 노드 볼륨 전체를 `tmpfs`로 바꾸면 도메인 생성 중 ACL 설정이 실패하고 재시작 후 `NT_STATUS_CANT_ACCESS_DOMAIN_INFO`가 나타날 수 있습니다.

`down`은 이 노드에서 관리하는 앱과 메트릭 API를 종료하고 노드 컨테이너를 제거합니다. 노드의 데이터 볼륨은 유지합니다. 볼륨을 오프라인으로 백업하기 전에 요청과 배치 처리가 끝났는지 확인하세요.

노드를 멈추고 볼륨 전체를 백업하세요. 이때 UID와 GID, 권한, 하드 링크와 확장 속성을 보존하세요. 서버 토큰과 SQLite 데이터, AD, PostgreSQL, 인증서와 계정을 모두 같은 시점에 보관해야 합니다. 복원할 때는 원본을 그대로 두고 같은 커밋으로 만든 별도 노드의 빈 데이터 볼륨에 백업을 풉니다. [상태 비교 절차](poc-infra.md#백업과-별도-프로젝트-복원)에 따라 정책과 신청 이력을 대조합니다.

## Codex Cloud 측정 기록

### Codex Cloud에서 측정한 사용량

아래 수치는 앱 워크로드 22개와 PVC 6개를 쓰던 당시 구성에서 측정했습니다. 이후 Flux, RabbitMQ, Knative 등을 추가해 지금의 `all`을 실행할 때는 더 많은 리소스가 필요합니다. 현재 노드 사용량은 `./poc storage`로 확인하세요.

[첫 이식 때의 6.4 GiB](adr/0011-k3s.md)는 기존 이미지 저장소를 그대로 둔 채 노드를 추가했을 때의 증가분입니다. 아래 표의 노드 전체 크기와는 측정 기준이 다릅니다.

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

### Backstage 이미지 빌드

Codex Cloud에서 Linux/amd64와 `fuse-overlayfs`를 사용했을 때 Backstage 이미지 크기는 **1.86GB에서 455MB로 약 76% 감소**했습니다. 현재 노드의 디스크 사용량은 [이미지 저장소](#이미지-저장소)에서 확인하세요.

디버깅에 쓰는 소스맵은 `build` 단계에 남기고 포털이 공개하는 파일에서는 제외했습니다. 같은 번들을 기준으로 배포용 파일 레이어의 크기가 69.2MB에서 23.4MB로 줄었습니다. 이미지 레이어 저장 시간은 첫 번째 측정에서 49초, 두 번째 측정에서 26초였습니다. 실행 중인 서비스와 디스크 상태에 따라 시간은 달라집니다.

Codex Cloud에서 조건별로 한 번씩 이미지를 다시 빌드했습니다. 첫 설치에서는 패키지 다운로드와 설치 시간도 필요합니다. 아래 표에는 포털 기동과 로그인 준비 시간을 포함하지 않았습니다.

| 다시 빌드한 조건 | 소요 시간 | 빌드 로그에서 확인한 내용 |
| --- | ---: | --- |
| 변경 없이 같은 명령을 다시 실행 | 3.03초 | 39단계에 `CACHED`가 표시됐습니다. |
| 업무 도구 화면의 CSS 색상 한 줄 변경 | 105.2초 | 타입 검사와 프런트엔드 번들 생성은 병렬로 실행됐고 각각 22.4초와 44.1초가 걸렸습니다. 이미지 레이어 저장에는 23.5초가 걸렸습니다. |
| 알림 백엔드의 로그 문구 한 줄 변경 | 95.0초 | 프런트엔드 번들과 서버 의존성 설치 결과를 재사용했습니다. 타입 검사에 16.0초, 이미지 레이어 저장에 37.2초가 걸렸습니다. |

### 메모리와 지연 실험

Codex Cloud는 Pod별 cgroup을 위임하지 않습니다. 노드와 빌드 도구, JVM 및 메모리 기반 임시 볼륨이 환경의 한도를 공유합니다. `/sys/fs/cgroup/memory.current`, `memory.max`, `memory.events`로 전체 사용량과 OOM 발생 여부를 확인하세요. 모의 PodMetrics는 실제 메모리 모니터링에 사용할 수 없습니다.

`all` 환경에서 Valkey와 PostgreSQL에 각각 두 번 지연을 줬습니다. Valkey 지연이 풀린 직후 4초간 `/quota`의 429 응답은 1차에 1건, 2차에 2건이었습니다. PostgreSQL은 두 번 모두 연결 4개가 잠금을 기다렸습니다. 롤백 직후 4초 동안 매번 SCIM 요청을 10건씩 보냈고 모두 200 응답을 받았습니다.

이후 네 차례의 복구 구간에서 세 경로에 보낸 요청 240건은 모두 200이었고 경로별·구간별 p95는 5.9~13.1ms였습니다. 검사 전후 앱 Pod 22개의 UID와 컨테이너 재시작 횟수가 같았습니다.

다른 실행에서는 지연을 주지 않은 경로에서도 p95가 250ms를 넘거나 복구 구간의 `/quota`에서 503이 한 번 발생했습니다. 지연 중에는 경로마다 16건을 측정하므로 가장 느린 요청 한 건의 응답 시간이 p95가 됩니다. 대조군도 함께 느려지면 노드 부하와 CPU 제한을 확인하세요. Envoy가 요청 제한 서비스의 응답을 기다리는 시간은 [100ms](../gateway/config/controller/values-limits.yml)입니다.
