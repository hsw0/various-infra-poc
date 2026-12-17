# 공통 실행 환경

이 문서는 로컬에서 Envoy Gateway와 Envoy를 실행하고 설정을 바꾸는 방법을 다룬다. 처음 실행할 때는 [빠른 실행](../README.md#빠른-실행)부터 따라 한다.

저장소 루트에서 실행한다. 이 PoC는 Envoy Gateway v1.10.1과 Envoy v1.40.2를 사용한다. gateway, toolbox, tests 이미지는 AlmaLinux 10.3을 사용한다. Podman을 쓸 때는 아래의 `docker compose`를 `podman compose`로 바꾼다.

## Docker Compose

Docker와 Podman 모두 [compose.yaml](../compose.yaml)을 사용한다. [시작 스크립트](../start.sh)는 기본 서비스와 [선택한 묶음](setup.md#서비스-묶음)을 시작한다. Podman은 먼저 `export CONTAINER_ENGINE=podman`을 설정한다.

```sh
./start.sh
```

## Codex Cloud

Cloud의 바깥쪽 Docker에서는 엔진 컨테이너 하나만 보입니다. 이 컨테이너 안의 rootless Docker가 앱을 빌드하고 실행합니다. 바깥 엔진의 저장 드라이버가 `vfs`여도 **`prepare`가 출력하는 `inner storage=fuse-overlayfs`**로 안쪽 엔진을 확인할 수 있습니다.

[Cloud 실행기](../scripts/codex-cloud.sh)가 x86_64, UID 1000, `/dev/fuse`와 [UID·GID 매핑](../scripts/codex-cloud-init.sh)을 확인합니다. 바깥 엔진에 접근할 수 있어야 하며 Compose는 `!override`를 지원해야 합니다. 엔진 상태를 먼저 확인하고 포털을 시작하려면 아래 명령을 차례로 실행하세요.

```bash
bash scripts/codex-cloud.sh prepare
bash scripts/codex-cloud.sh up backstage
bash scripts/codex-cloud.sh compose ps -a
```

`up`에 준비 단계가 포함되어 있어 보통은 두 번째 명령만 실행해도 됩니다. `Ready: backstage`가 표시되면 같은 Cloud 환경에서 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 엽니다. 브라우저와 `curl`에서 사용할 CA 인증서는 `local/codex-cloud/ca.pem`입니다. [계정 선택과 CA 등록](setup.md#로컬-계정과-tls)을 참고하세요.

```bash
curl --noproxy '*' --cacert local/codex-cloud/ca.pem \
  --resolve backstage.poc.localhost:8443:127.0.0.1 \
  -fsS -o /dev/null -w 'HTTP %{http_code}\n' \
  https://backstage.poc.localhost:8443/.backstage/health/v1/readiness
```

정상이면 `HTTP 200`이 나옵니다. 호스트 포트는 Cloud 머신의 루프백에만 공개합니다. 다른 작업을 하려면 `bash scripts/codex-cloud.sh` 뒤에 아래 표의 인자를 붙이세요.

| 인자 | 실행 결과 |
| --- | --- |
| `compose logs --tail 60 backstage` | 안쪽 엔진에서 실행 중인 Backstage의 최근 로그를 출력합니다. |
| `compose exec -T toolbox kubectl -n poc get gateway,httproute` | 현재 적용된 리소스를 표시합니다. |
| `up gateway-tests` | 요청 한도와 대시보드를 추가합니다. |
| `test` | `gateway-tests` 또는 `all` 실행 후 HTTP/2·HTTP/3, Valkey 권한, 로그인, kcp 권한, 오류 정책의 변경과 원복을 검사합니다. |
| `stop limits` 또는 `stop` | 앞의 명령은 한도 실험만 멈추고 뒤의 명령은 기본 서비스만 남깁니다. |
| `down` | 앱과 엔진 컨테이너를 내립니다. 전용 데이터 볼륨의 이미지와 앱 상태는 유지합니다. |

### Cloud에서 설정을 바꿨을 때

실행기는 [허용한 공개 파일](../scripts/export-config.sh)만 해시별 디렉터리에 복사합니다. 최신 설정 사본의 경로는 `local/codex-cloud/config-root`에 기록됩니다. 초기화 코드, realm, 라우트를 수정했다면 해당 서비스 묶음의 `up`을 다시 실행하세요. `init`은 이전 사본을 쓰고 `test`는 테스트 코드만 새로 복사합니다.

실행기는 체크아웃한 디렉터리의 절대 경로로 엔진과 기본 데이터 볼륨의 이름을 정합니다. 작업 디렉터리를 바꾸면 다른 엔진을 쓰게 되지만 포트는 같습니다. `address already in use`가 나오면 먼저 [기존 엔진과 포트](../.agents/skills/codex-cloud/SKILL.md)를 확인하세요.

### 빌드가 느리거나 공간이 부족할 때

`fuse-overlayfs`를 써도 이미지와 캐시, DB는 같은 호스트 디스크에 저장됩니다. `df -h .`로 남은 용량을, `df -i .`로 사용 가능한 inode를 확인하세요. Backstage를 처음 빌드할 때 `exporting layers` 단계에서 10분 넘게 걸린 사례가 있습니다. 빌드가 진행 중이라면 같은 작업을 다시 시작하지 마세요.

전체 스택을 처음 검증할 때는 아래 명령을 실행하세요. 호스트의 `curl -V` 출력에 `HTTP2`와 `HTTP3`가 모두 있어야 합니다. 포털만 시작하려면 위의 `up backstage`로 충분합니다.

```bash
bash .agents/skills/codex-cloud/scripts/verify.sh all
```

검사 로그는 시작할 때 화면에 표시된 `local/codex-cloud/verify.*` 파일에 남습니다. `all`을 `gateway-tests`로 바꾸면 게이트웨이 실험에 필요한 서비스만 검사합니다. 검사가 성공한 뒤에도 서비스는 계속 실행됩니다. 포털에서 신청부터 승인까지 확인하려면 [브라우저 테스트](testing.md)를 별도로 실행하세요.

`up backstage`와 `up all`은 Backstage부터 빌드한 뒤 나머지 이미지를 한 번에 최대 두 서비스씩 빌드합니다. 여유 공간이 20 GiB 미만이고 기본 전용 엔진에 이미지·컨테이너·볼륨과 BuildKit 캐시 마운트(`exec.cachemount`)가 하나도 없으면 `compact=true`로 실행합니다. 이때는 Backstage 빌드 직후와 나머지 빌드가 끝난 뒤에 패키지 다운로드용 캐시 마운트만 정리합니다. 설치된 Backstage 의존성과 이미지 레이어는 유지됩니다. 문제가 생기면 [공간 부족과 재개 조건](../.agents/skills/codex-cloud/references/infra-troubleshooting.md#공간이-부족할-때), [회사 프록시용 CA](setup.md#회사-프록시-뒤에서-이미지-빌드)를 확인하세요.

## macOS에서 Podman Machine을 쓰는 경우

바인드 마운트를 쓰면 Podman Machine의 VM이 호스트에 있는 원본 파일을 읽는다. macOS용 Podman 6.2.1의 [기본 공유 경로](https://github.com/containers/podman/blob/v6.2.1/vendor/go.podman.io/common/pkg/config/default_darwin.go#L15-L22)에 없는 디렉터리에서 실행하면 호스트에 파일이 있어도 VM에는 빈 디렉터리가 생길 수 있다. 저장소는 그대로 두고 설정만 공유 경로에 복사하려면 저장소 루트에서 다음과 같이 실행한다.

```sh
config_root=$(mktemp -d /private/tmp/envoygateway.XXXXXX)
bash scripts/export-config.sh "$config_root"
export POC_CONFIG_ROOT="$config_root"
CONTAINER_ENGINE=podman ./start.sh
```

[공개 설정 내보내기](../scripts/export-config.sh)는 Cloud와 같은 파일 목록을 사용한다. 초기화 코드나 설정을 바꿨다면 새 디렉터리에 다시 내보낸다. `POC_CONFIG_ROOT`를 해제하면 저장소의 원본을 다시 마운트한다.

## Toolbox

[s6-overlay](https://github.com/just-containers/s6-overlay)는 [s6-linux-init](https://www.skarnet.org/software/s6-linux-init/)으로 toolbox를 시작한다. PID 1은 `s6-svscan`이다. 루트 파일시스템과 cgroup이 읽기 전용이어도 동작한다. s6가 시작 스크립트를 실행할 수 있도록 toolbox의 `/run`에만 `exec` 옵션을 지정해 tmpfs를 마운트한다.

[초기화 스크립트](../init-local.sh)는 Toolbox의 시작과 별개로 [bootstrap/](../bootstrap/)을 실행한다. `./start.sh toolbox`만 실행한 경우에는 `./init-local.sh`로 kcp와 실행 파일을 준비한다. Toolbox를 재시작해도 kubeconfig는 `poc_state` 볼륨에 남는다.

```sh
podman compose logs toolbox
podman compose exec toolbox /command/s6-rc -b -a list
podman compose exec toolbox kubectl get gateway,httproute,service,endpointslice
podman compose exec toolbox egctl x status httproute -n poc
podman compose exec toolbox valkey-cli -h valkey.poc.svc.cluster.local PING
podman compose exec toolbox sh -c 'kubectl get httproute -o json | jq -r ".items[].metadata.name"'
podman compose exec toolbox sh -c 'kubectl get gateway example -o yaml | yq ".spec.listeners[].port"'
podman compose exec toolbox bash
```

toolbox의 kubectl은 `root:gateway` 워크스페이스의 `poc` 네임스페이스를 기본값으로 쓴다. **관리자 권한이 있고 키 볼륨에 접근할 수 있으므로 로컬 테스트용으로만 사용한다.** 컨테이너 밖에 kubeconfig를 복사할 필요가 없다.

## kcp 워크스페이스

[bootstrap](../bootstrap/kcp.sh)은 [Gateway API v1.6.3 Experimental](https://github.com/kubernetes-sigs/gateway-api/releases/tag/v1.6.3)과 [Envoy Gateway v1.10.1](https://github.com/envoyproxy/gateway/releases/tag/v1.10.1)의 CRD를 설치한다.

kcp의 APIExport 엔드포인트는 Kubernetes 서비스 디스커버리와 용도가 다르다. [Service와 EndpointSlice](../config/kcp/crds/network.yaml)는 Kubernetes v1.37.3 OpenAPI v3에서 필드와 타입을 옮긴 CRD다. ClusterIP를 할당하거나 엔드포인트를 자동으로 생성하는 기능은 지원하지 않는다. EG는 [캐시용 API](../config/kcp/crds/watch.yaml)에서 목록을 조회하고 변경을 감시한다.

### PodMetrics 가상 리소스

kcp v0.34.1의 Alpha 기능인 `CacheAPIs`를 켠다. `root`의 [APIExport](../config/kcp/metrics-export.yaml)가 `pods.metrics.k8s.io`의 저장 방식을 `virtual`로 지정한다. `root:gateway`의 [APIBinding](../config/kcp/metrics.yaml)이 이 API를 가져온다. kcp가 요청을 인증하고 권한을 확인한 뒤 [mock-metrics](../mock-metrics/main.go)에 목록 조회를 위임한다.

kcp는 공용 내부망의 서비스 주소 `http://mock-metrics.poc.svc.cluster.local:19081`로 메트릭을 조회한다. 클러스터 내부 DNS 이름은 프록시에서 제외한다. 두 컨테이너는 서로 독립적으로 재시작할 수 있다. 호스트에 이 포트를 공개하지 않는다. kcp의 HTTP 요청에는 인증 헤더가 포함될 수 있으므로 서버는 요청 헤더를 기록하지 않는다. 클라이언트와 kcp 사이에는 HTTPS를 쓴다.

[초기화 스크립트](../bootstrap/metrics.sh)가 `poc`에 모의 Pod 두 개와 EndpointSlice를 만들고 논리 클러스터 ID와 Pod UID를 `metrics-data` 볼륨에 저장한다. kcp는 Pod를 실행하지 않는다. mock-metrics는 이 볼륨을 읽기 전용으로 마운트한다. `client-keys`에는 kcp CA와 `cpu-reader` 토큰을 저장한다. 이 토큰으로는 Pod, EndpointSlice, PodMetrics 목록만 조회할 수 있다.

```sh
podman compose exec toolbox kubectl get apibinding mock-metrics
podman compose exec toolbox kubectl get --raw /apis/metrics.k8s.io/v1beta1/namespaces/poc/pods
```

### 호스트에서 kcp kubeconfig 꺼내기

kcp는 컨테이너에서 UID 10001로 TCP 443을 열고 호스트의 `127.0.0.1:6443`에만 공개한다. Compose 내부 API 주소는 `https://kcp.poc.svc.cluster.local`이다. 아래 명령은 호스트에 kubectl이 설치된 환경을 기준으로 한다. Podman을 쓰면 `docker compose` 대신 `podman compose`를 사용한다.

관리자 kubeconfig에는 컨테이너 IP가 들어 있다. 호스트에 복사한 파일에서만 주소를 바꾼다. 인증서에 포함된 `localhost`와 kubeconfig에 내장된 CA로 서버를 검증한다. **관리자 인증 정보가 들어 있으므로 이 파일을 공유하거나 커밋하지 않는다.**

```sh
umask 077
mkdir -p local
docker compose cp kcp:/var/lib/kcp/admin.kubeconfig local/kcp-admin.kubeconfig
chmod 600 local/kcp-admin.kubeconfig
(
  export KUBECONFIG="$PWD/local/kcp-admin.kubeconfig"
  kubectl config set-cluster base --server=https://localhost:6443
  kubectl config set-cluster system:admin --server=https://localhost:6443/clusters/system:admin
  kubectl config set-cluster root --server=https://localhost:6443/clusters/root
  kubectl get workspace gateway
  kubectl --server=https://localhost:6443/clusters/root:gateway get crd
)
```

기본 컨텍스트는 `root`다. 괄호 안에서만 `KUBECONFIG`를 설정하므로 평소 쓰던 kubectl 설정은 바뀌지 않는다. `kcp-state` 볼륨을 새로 만들면 관리자 kubeconfig도 다시 꺼낸다.

### Gateway 서비스 계정으로 조회하기

Gateway에는 `envoy-gateway-system/gateway` 서비스 계정의 kubeconfig만 전달한다. 이 파일로 `root:gateway` 워크스페이스의 Gateway, HTTPRoute, Service, EndpointSlice를 조회할 수 있다. 이 계정은 Secret을 읽고 정책을 갱신할 수 있으므로 kubeconfig 복사본도 비공개로 보관한다.

```sh
umask 077
mkdir -p local
docker compose cp gateway:/resources/eg.kubeconfig local/kcp.kubeconfig
chmod 600 local/kcp.kubeconfig
(
  export KUBECONFIG="$PWD/local/kcp.kubeconfig"
  kubectl config set-cluster root --server=https://localhost:6443/clusters/root:gateway
  kubectl -n poc get gateway,httproute,service,endpointslice
)
curl --noproxy '*' -fsS http://127.0.0.1:19001/ready
```

토큰은 30일간 유효하다. `docker compose down` 후 `./start.sh`로 다시 시작하면 bootstrap이 새 토큰을 발급한다. 새 토큰이 든 kubeconfig를 호스트에 다시 복사한다.

이 구성에서는 Gateway 한 대만 실행하므로 리더 선출을 끈다. kcp 연결이 끊겨 Lease 갱신에 실패하면 기존 Envoy는 계속 응답해도 설정 감시가 끝나고 이를 대신할 인스턴스가 없기 때문이다. 여러 컨트롤러가 같은 리소스를 관리하도록 바꿀 때는 리더 선출과 Lease 권한을 함께 복원한다.

**여기서는 `Accepted=True`와 함께 `Programmed=False (AddressNotAssigned)`가 표시돼도 정상이다.** Host provider가 Envoy를 직접 실행하므로 프록시용 Kubernetes Service와 Deployment를 만들지 않는다. 따라서 Gateway 상태에 표시할 Service 주소가 없다.

Envoy가 요청을 받을 준비를 마쳤는지는 다음 두 단계로 확인한다.

1. Envoy의 `/ready`가 `LIVE`를 반환하는지 확인한다.
2. [게이트웨이 실험](gateway.md#빠른-실행)의 HTTPS 요청으로 HTTPbun이 응답하는지 확인한다.

### 리소스 변경

[HTTPbun](../config/resource/example-httpbun.yml)의 Service에는 selector가 없다. EndpointSlice에는 Compose DNS 이름 `httpbun.poc.svc.cluster.local`과 포트 80을 지정한다. EG는 kcp의 변경을 감시한다. 로컬 매니페스트를 수정한 뒤에는 toolbox에서 다시 등록한다. macOS에서 별도 공유 디렉터리를 쓴다면 먼저 그 안의 설정을 갱신한다.

```sh
docker compose exec toolbox kubectl apply --server-side -f /run/configmaps/resource/
```

파일에서 삭제한 리소스는 kcp에 남는다. HTTPbun 클러스터를 통합하기 전부터 쓰던 환경이라면 위 명령으로 적용한 뒤 기존 라우트별 DNS 정책을 한 번 삭제한다. 이 정책이 남아 있으면 `/quota`와 정적 경로는 별도 클러스터를 사용한다. 같은 이름의 `HTTPRoute`와 `EnvoyPatchPolicy`는 유지한다.

```sh
docker compose exec toolbox kubectl -n poc delete backendtrafficpolicy.gateway.envoyproxy.io app-quota --ignore-not-found
```

## Python 워크스페이스

[루트 pyproject.toml](../pyproject.toml)의 `tool.uv.constraint-dependencies`에 버전 범위를 지정한다. 각 멤버는 필요한 패키지 이름만 선언하고 하나의 `uv.lock`을 공유한다. [Toolbox 이미지](../toolbox/Dockerfile)는 EL 10.3의 Python 3.14에 `uv.lock`의 의존성만 설치한다. `bootstrap/`과 `tests/` 코드는 실행 시 해당 서비스에 읽기 전용으로 마운트한다. [Go RLS](../loadshed/server.go)는 [전용 Dockerfile](../loadshed/Dockerfile)에서 단위 테스트를 실행한 뒤 `rls` 이미지로 빌드한다.

컨테이너 없이 부하 차단 정책만 테스트하려면 저장소 루트에서 다음 명령을 실행한다.

```sh
cd loadshed && go test ./...
```

## RLS 빌드와 Valkey

[공식 Redis 모듈](https://github.com/envoyproxy/ratelimit/blob/a7a61514108a/src/redis/credentials_aws.go)은 ElastiCache IAM 인증을 지원하기 위해 AWS SDK를 가져온다. 이 버전에는 IAM을 제외하는 빌드 태그가 없다. Compose는 [빌드 스크립트](../loadshed/build.sh)에서 고정 버전의 모듈을 임시로 복사해 IAM 구현만 교체한다. 원본 모듈 캐시와 `go.mod`는 유지한다. 이 이미지에서 `REDIS_AWS_IAM_AUTH` 또는 `REDIS_PERSECOND_AWS_IAM_AUTH`를 활성화하면 시작에 실패한다.

로컬에서도 AWS SDK를 다운로드하지 않고 빌드하려면 `cd loadshed && sh build.sh /tmp/rls`를 실행한다. 이 명령은 단위 테스트도 실행한다. 일반 `go test ./...`와 `go build`는 원본 모듈을 사용한다.

## 컨테이너와 시작 순서

| 서비스 | 역할 |
| --- | --- |
| `toolbox` | [초기화 스크립트](../bootstrap/__main__.py)가 Gateway TLS 인증서, OIDC 클라이언트 Secret, 테스트 JWT 서명 키와 JWKS를 준비한다. [kcp 초기화](../bootstrap/kcp.sh) 후에도 kubectl, jq, yq, rg, socat 등을 사용할 수 있다. |
| `kcp` | [kcp v0.34.1](https://docs.kcp.io/kcp/main/)이 Kubernetes API를 제공한다. 데이터와 관리자 kubeconfig는 `kcp-state`에 보관한다. |
| `mock-metrics` | kcp가 위임한 PodMetrics 목록 요청에 모의 CPU 사용량을 반환한다. |
| `extension` | [Go Extension Server](gateway-errors.md#gatewayerrorpolicy와-extension-server)가 오류 응답 ConfigMap을 감시하고 EG의 리스너를 수정한다. |
| `aspire` | [Aspire 대시보드](#aspire-대시보드)가 Envoy의 OTLP 데이터를 수신한다. |
| `gateway` | [Envoy Gateway](../gateway/config.yaml)가 Kubernetes provider로 kcp의 변경을 감시한다. Host provider가 Envoy를 자식 프로세스로 실행한다. |
| `tests` | `test` 프로필에 속하며 `compose run`으로 따로 실행한다. Toolbox 이미지를 재사용하고 [테스트 코드](../tests/)를 읽기 전용으로 마운트한다. Uvicorn 백엔드를 띄우고 Unix 소켓으로 적응형 정책을 제어한다. |
| `keycloak` | [world realm](../keycloak/mounts/realms/world/realm.yaml)에서 사용자 인증과 클라이언트 접근을 관리한다. [AD·PostgreSQL·Grouper 구동 순서](setup.md) |
| `ad`, `postgres` | Samba AD가 계정과 조직을 관리하고 PostgreSQL은 서비스별 데이터베이스를 제공한다. |
| `grouper-web`, `grouper-worker` | 각각 UI·Backstage용 API와 LDAP 로더·SCIM 등 예약 작업을 실행한다. |
| `backstage`, `mail`, `relay` | [권한 신청과 결재](workflows.md)를 처리하고 Mailpit에 알림을 보낸다. Slack을 연결하면 그곳에도 알림을 보낸다. |
| `scim`, `scim-ui` | [SCIM 워크스페이스](scim.md) 두 곳으로 동기화된 사용자와 그룹을 보여 준다. |
| `headlamp` | [로그인한 사용자 권한](oidc.md#headlamp에서-kcp-보기)으로 kcp 리소스를 표시한다. |
| `mock-idp` | [계정 선택 화면](../mock-idp/mounts/accounts.html)과 데모 로그인 전용 [설정](../mock-idp/mounts/config.json)을 사용한다. Keycloak만 이 공급자와 인증 코드를 교환한다. |
| `rls`, `valkey` | 공식 RLS `a7a61514`와 [공유 IP 정책](oidc.md#공유-ip-한도), [정적 경로의 대역별 한도](oidc.md#공개-정적-경로), 적응형 정책을 한 Go 프로세스에서 처리한다. 공식 RLS와 공유 IP 정책은 같은 Valkey 9.2.2를 사용한다. |
| `httpbun` | [HTTPbun의 /get](https://httpbun.poc.localhost:8443/get)은 로그인 없이 요청 헤더를 보여 준다. 앱의 `/ingest`와 `/profile`은 각각 같은 컨테이너의 `/status/200`과 `/headers`로 연결된다. |

모든 컨테이너의 루트 파일시스템은 읽기 전용이다. `/tmp`, `/run`과 Gateway의 Wasm 캐시 경로 `/var/lib/eg`에는 tmpfs를 쓴다. 여러 컨테이너가 공유하는 키와 kcp 데이터는 named volume에 둔다.

kcp는 새 볼륨을 쓸 수 있을 때까지 기다린다. toolbox의 초기화 스크립트가 볼륨 소유권을 맞추고 UID 10001로 전환한다. [Wait4X](https://github.com/wait4x/wait4x)가 `kubectl`로 Workspace API를 조회할 수 있을 때까지 최대 60초 기다린다. 초기화 스크립트는 `root:gateway`에 CRD와 [권한](../config/kcp/access.yaml), 매니페스트를 모두 등록한 뒤 `poc_state` 볼륨에 `/var/lib/poc/kube/kubeconfig`를 저장한다.

kcp의 로컬 관리자 인증 정보는 재시작 때 바뀐다. 초기화에만 이 정보를 사용하고 대화형 kubeconfig에는 `root:gateway`에서 관리자 권한을 가진 `poc/toolbox` 서비스 계정을 등록한다. 서비스 계정 토큰은 720시간 동안 유효하며 `./init-local.sh`로 갱신할 수 있다.

`./init-local.sh`는 Gateway 이미지로 일회성 컨테이너를 띄워 `envoy-gateway certgen`을 실행한다. Toolbox의 워크스페이스 kubeconfig는 이 프로세스의 표준 입력으로만 전달한다. 기존 Secret은 유지하고 [인증서 배포 스크립트](../bootstrap/certs.sh)가 Gateway와 RLS 볼륨에 인증서와 키를 복사한다. 상시 실행하는 Gateway는 자체 서비스 계정을 사용한다.

기본 서비스의 extension은 전용 서비스 계정으로 kcp의 ConfigMap을 동기화한 뒤 Unix 소켓을 연다. 소켓이 준비되면 Gateway가 시작된다. HTTPbun은 독립적으로 실행된다. `limits`를 선택하면 Envoy의 `/ready`와 Valkey의 `PING`이 모두 성공한 뒤 RLS가 시작된다. Envoy는 RLS 주소를 1초마다 다시 조회한다. mock IdP는 `sso` 묶음에서 Keycloak과 함께 시작한다.

Grouper와 SCIM UI는 시작할 때 Keycloak의 OIDC 설정을 읽는다. Keycloak 컨테이너는 Gateway를 통해 `world`의 발급자 URL을 확인한 뒤 준비 상태가 된다. Compose는 Keycloak이 이 검사를 통과하면 두 서비스를 시작한다. 처음 실행할 때는 `start.sh`가 `master` 응답을 기다려 `world`를 구성한다. 초기화한 컨테이너를 모두 껐다 켤 때는 [전체 재기동 검사](testing.md#재시작-후-복구)로 순서를 확인할 수 있다.

Compose는 `gateway/config.yaml`을 gateway에, `config/`를 Toolbox에 읽기 전용으로 마운트한다. Gateway 이미지의 PID 1은 Tini v0.19.0이다. Host provider는 `dataHome`인 `/usr/local/share/envoy-gateway` 아래에서 `envoyVersion`에 맞는 `envoy-versions/1.40.2/bin/envoy`를 실행한다. 이미지 빌드 시 이 경로에 바이너리를 설치한다.

## 인증서와 키 갱신

Gateway의 `https` 리스너는 `*.poc.localhost` 인증서를 사용한다. 이 인증서는 `app`, `sso`, `grouper`, `httpbun`, `load`, `aspire`처럼 `poc.localhost` 바로 아래에 있는 호스트 이름에 유효하다.

bootstrap은 `gateway-keys`에 HTTPS 인증서와 공개 CA를 저장한다. CA 개인 키는 저장하지 않는다. Aspire와 테스트는 `volume.subpath`로 이 볼륨의 `public` 디렉터리만 `/run/gateway-ca`에 읽기 전용으로 마운트한다. Compose 제공자가 `volume.subpath`를 지원해야 한다. Toolbox는 서비스별 볼륨에 Gateway 공개 CA와 필요한 클라이언트 자격 증명을 배포한다. RLS에는 `rls-keys`를 읽기 전용으로 마운트한다. 이 볼륨에는 mTLS 키와 Pod CPU 조회용 `cpu-reader` 토큰, kcp CA가 들어 있다.

초기화 스크립트는 키 볼륨, `extension-socket`과 `kcp-state`의 최상위 디렉터리의 소유권을 UID·GID 10001로 맞춘다. 먼저 마운트한 컨테이너나 기존 볼륨 소유자에 따라 쓰기에 실패할 수 있기 때문이다. `init-local.sh`는 `setpriv`로 초기화 프로세스의 권한을 `CHOWN`, `SETGID`, `SETUID`로 제한한다. 인증서와 키를 읽거나 만들기 전에 보조 그룹을 비우고 UID·GID 10001로 전환한다. 디렉터리 권한은 `0750`이다.

`extension-keys`에는 kcp의 CA와 `poc/gateway-errors` 서비스 계정의 토큰을 저장한다. bootstrap은 EG와 extension의 토큰을 요청할 때 유효기간을 각각 720시간으로 지정한다. 두 서비스의 인증 정보는 서로 다른 볼륨에 보관한다.

`docker compose down` 후에도 키와 Valkey 데이터가 남는다. 인증서 유효기간은 30일이다. `docker compose --profile test down -v`는 **인증서, kcp, AD, PostgreSQL, Toolbox와 Valkey의 데이터를 모두 삭제**한다. 초기화한 뒤에는 브라우저의 테스트용 CA도 새로 가져온다.

인증서를 갱신하려면 toolbox에서 초기화 명령을 한 번만 실행한 뒤 전체 서비스를 시작한다. 기존 로그인 세션은 만료된다. 브라우저에 새 CA를 등록한다.
갱신 도중 중단되어 CA와 서버 인증서 또는 개인 키가 서로 맞지 않으면 다음 초기화에서 새 CA와 서버 인증서, 개인 키를 만든다. 복구 후에는 kcp를 재시작하고 새 CA를 등록한다.

```sh
docker compose down
docker compose up -d --build --wait toolbox
docker compose up -d kcp
docker compose exec -T -e RENEW_POC_KEYS=1 toolbox python -m bootstrap
docker compose stop kcp
./start.sh all
mkdir -p local
docker compose cp gateway:/resources/ca.pem local/ca.pem
```

## 네트워크와 설정 파일

모든 서비스가 내부망 `default` 하나를 공유한다. 같은 프로젝트의 컨테이너는 서로의 포트에 직접 접근할 수 있으므로 신뢰할 수 있는 로컬 실험 환경에서만 사용한다. Gateway와 kcp에는 호스트 포트를 공개하고 기본 경로를 쓰도록 `admin` 브리지를 추가한다. relay에는 Slack으로 알림을 보낼 수 있도록 `notifications` 브리지를 연결한다.

Gateway와 앱, IdP의 라우트·정책·인증서 리소스는 `poc` 네임스페이스에 둔다. Compose 내부에서 서비스끼리 연결할 때는 `<서비스명>.poc.svc.cluster.local` 별칭을 쓴다. RLS는 `gateway.poc.svc.cluster.local:18001`에 연결하고 인증서의 서버 이름은 `envoy-gateway`로 검증한다. EG가 생성한 RLS 클러스터도 그대로 쓸 수 있도록 RLS에 `envoy-ratelimit.envoy-gateway-system.svc.cluster.local` 별칭을 추가했다. RLS의 `NO_PROXY`와 `no_proxy`는 모두 `*.cluster.local`, `.poc.localhost` 등 내부 주소를 포함한다.

컨테이너 안에서 Envoy는 HTTP 요청을 TCP 80, HTTPS 요청을 TCP 443, HTTP/3 요청을 UDP 443으로 받는다. Compose가 Gateway의 네트워크 네임스페이스에 `net.ipv4.ip_unprivileged_port_start=80`을 설정하므로 UID 10001로 실행하는 Envoy가 추가 권한 없이 바인딩한다. [EG의 Host provider](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/listener.go#L1463-L1469)는 리스너 포트를 그대로 사용한다. [Gateway와 EnvoyPatchPolicy](../config/resource/example-gateway.yml)에서 `http-80`, `tcp-80`, `tcp-443`, `udp-443`을 직접 지정한다. HTTPS RouteConfiguration은 `poc/example/https`처럼 리스너 이름을 사용한다.

Compose는 `bootstrap/`, `gateway/config.yaml`, `config/`, `mock-idp/mounts/`, `valkey/valkey.conf`를 읽기 전용으로 마운트하고 SELinux 공유 레이블(`z`)을 적용한다. UID 10001이 `bootstrap/`과 `config/`의 하위 디렉터리를 탐색하고 `bootstrap/kcp.sh`, `system.yml` 등 파일을 읽을 수 있어야 한다.

bootstrap이 [config/resource](../config/resource/)의 Gateway, HTTPRoute, 정책과 직접 발급한 TLS Secret을 kcp에 등록한다. 기존 CTP와 HTTPbun BTP, [게이트웨이 오류 응답 정책](gateway-errors.md), HTTP·HTTPS의 `*` 가상 호스트를 함께 사용한다. 미등록 Host의 `/robots.txt`는 200, 나머지 경로는 404를 반환한다. 부하 테스트는 Compose 내부에서만 실행한다.

## HTTPS 리스너와 HTTP/2

앱, IdP, HTTPbun, Aspire와 부하 테스트 호스트(`load.poc.localhost`)의 HTTPS 라우트를 모두 `https` 리스너에 등록한다. [ClientTrafficPolicy](../config/resource/example-gateway.yml)의 ALPN에는 `h2`와 `http/1.1`을 지정한다. 브라우저가 앱에 접속할 때 열어 둔 HTTP/2 연결로 IdP 로그인 페이지를 요청해도 같은 라우팅 테이블에서 호스트에 맞는 라우트를 찾는다.

발급자 주소는 브라우저와 Compose 내부 모두 `https://sso.poc.localhost:8443/realms/world`다. 호스트의 8443은 Envoy의 443으로 연결된다. 컨테이너는 Compose DNS를 통해 Envoy의 내부 전용 8443 리스너로 접속한다. [Keycloak 라우트](../config/resource/keycloak.yaml)는 mock IdP의 토큰·JWKS 경로를 내부에만 둔다. [SCIM API](../config/resource/grouper.yaml)도 내부 리스너를 이용한다.

## HTTP/3와 QUIC

Docker와 Podman 모두 호스트의 `127.0.0.1:8443`에 들어오는 TCP와 UDP를 컨테이너의 443으로 전달한다. 브라우저가 HTTP/2 응답을 받은 뒤 QUIC으로 연결할 수 있도록 [ClientTrafficPolicy](../config/resource/example-gateway.yml)의 `http3.advertisedPort`를 8443으로 지정한다. 응답에는 `Alt-Svc: h3=":8443"; ma=86400`이 포함된다.

이미 실행 중이면 [설정 파일을 갱신](#리소스-변경)한 뒤 Gateway 컨테이너를 다시 만들어 UDP 포트를 공개한다. 이미지 재빌드는 필요 없다.

```sh
podman compose exec toolbox kubectl apply --server-side -f /run/configmaps/resource/example-gateway.yml
podman compose up -d --no-deps --force-recreate gateway
podman compose port --protocol udp gateway 443
```

호스트에서 `curl -V`의 Features에 `HTTP3`가 있는지 확인한다. 다음 명령은 TCP로 전환하지 않고 QUIC 연결을 검증한다. 정상 응답의 첫 줄은 `HTTP/3 200`이다.

```sh
curl --http3-only --noproxy '*' --cacert local/ca.pem -i \
  --resolve httpbun.poc.localhost:8443:127.0.0.1 https://httpbun.poc.localhost:8443/robots.txt
```

## 컨테이너 메모리

Compose의 `mem_reservation`은 메모리가 부족할 때 적용하는 소프트 한도이며 최소 메모리를 보장하지 않는다. `mem_limit`은 컨테이너의 상한이다. 두 설정을 적용하려면 컨테이너 런타임이 메모리 cgroup을 지원해야 한다.

| 서비스 | 예약량(MiB) | 상한(MiB) |
| --- | ---: | ---: |
| `toolbox` | 96 | 384 |
| `kcp` | 768 | 1536 |
| `mock-metrics` | 미지정 | 64 |
| `gateway` (Envoy 포함) | 320 | 640 |
| `extension` | 미지정 | 128 |
| `aspire` | 미지정 | 1024 |
| `tests` | 192 | 384 |
| `mock-idp` | 256 | 384 |
| `httpbun` | 16 | 64 |
| `valkey` | 16 | 64 |
| `rls` | 48 | 128 |

mock IdP는 `-Xms64m -Xmx96m -XX:+AlwaysPreTouch`로 시작한다. JVM이 시작할 때 초기 힙 페이지를 미리 할당한다. 컨테이너 한도에는 힙 외에도 메타스페이스, 스레드 스택과 직접 버퍼를 위한 여유를 뒀다.

## Valkey 영속화

공유 네트워크에서는 비밀번호 없이 `PING`으로 Valkey의 응답을 확인할 수 있다. 기본 계정에는 `PING`만 허용한다. 상태 검사는 카운터를 읽거나 쓰지 않는다.

bootstrap은 처음 실행할 때 계정마다 비밀번호를 만들고 이후에는 같은 볼륨에서 다시 읽는다. 공식 RLS는 `rls-keys` 볼륨의 `redis-auth` 파일로 인증하고 `poc:rls:*` 키를 사용한다. 공유 IP 한도는 같은 볼륨의 `quota` 파일로 인증하고 `poc:quota:*` 키만 읽고 쓴다. 두 계정은 같은 RLS 프로세스에서 사용한다. `valkey-keys` 볼륨에는 비밀번호 해시를 담은 ACL 파일과 장애 실험용 `fault` 계정의 비밀번호를 둔다. 이 계정에는 `CLIENT PAUSE`만 허용한다.

[Valkey 설정](../valkey/valkey.conf)에 따라 `redis` 볼륨을 마운트한 `/data`에 AOF와 RDB를 저장한다. AOF는 매초 디스크에 동기화한다. 마지막 저장 후 60초가 지나고 키가 하나 이상 변경됐으면 RDB 스냅샷을 만든다. 컨테이너를 다시 만들어도 카운터의 기존 만료 시각은 유지된다.

`forkless-infrastructure-enabled yes`와 `forkless-policy prefer-forkless`를 함께 사용한다. 백그라운드 저장과 전체 복제 동기화에서는 [Valkey 9.2의 forkless 모드](https://valkey.io/topics/forkless/)를 우선 쓴다. 이 모드를 지원하지 않는 조건이나 AOF 재작성에서는 `fork()`를 쓸 수 있다.

`maxmemory 32mb`로 64MiB 상한 내에서 AOF 버퍼, 메모리 단편화 등에 쓸 여유를 둔다. `maxmemory`는 프로세스 전체 메모리를 제한하지 않는다. `maxmemory-policy noeviction`으로 만료 전 카운터가 밀려나는 것을 막는다. 메모리가 부족해 Valkey가 카운터 증가를 거절하면 이 구성의 공식 RLS는 오류를 반환한다. 이때 Envoy는 `failClosed: true`와 `status_on_error` 설정에 따라 503으로 응답한다. 정상적으로 요청 한도를 초과했을 때는 429를 반환한다.

수동 점검에는 Toolbox의 `poc-runtime valkey-admin`을 쓴다. 인수를 생략하면 대화형 셸이 열린다. `admin`은 모든 키와 명령에 접근할 수 있다. 비밀번호는 Toolbox 전용 볼륨의 `/var/lib/poc/kube/valkey-admin`에만 저장한다.

```sh
docker compose exec valkey valkey-cli PING
docker compose exec toolbox poc-runtime valkey-admin
docker compose exec toolbox poc-runtime valkey-admin CONFIG GET 'forkless-*' save appendonly appendfsync dir log-format log-timestamp-format
docker compose exec toolbox poc-runtime valkey-admin CONFIG GET maxmemory maxmemory-policy
docker compose exec toolbox poc-runtime valkey-admin INFO persistence
sh test/valkey-acl.sh
docker compose logs --no-log-prefix valkey | jq .
```

## HTTPbun 접속

[HTTPbun 라우트](../config/resource/example-httpbun.yml)는 `httpbun.poc.localhost` 요청을 받는다. Gateway가 TLS를 종료하고 Compose 내부의 `httpbun.poc.svc.cluster.local:80`으로 요청을 전달한다. HTTPbun이 받은 `Host`는 `httpbun.poc.localhost`다.

```sh
mkdir -p local
docker compose cp gateway:/resources/ca.pem local/ca.pem
curl --noproxy '*' --cacert local/ca.pem https://httpbun.poc.localhost:8443/get
```

Gateway는 기존 `X-Forwarded-For`와 함께 [RFC 7239 `Forwarded`](https://www.rfc-editor.org/rfc/rfc7239)를 보낸다. [ClientTrafficPolicy](../config/resource/example-gateway.yml)의 `earlyRequestHeaders.set`이 클라이언트가 보낸 `Forwarded`를 덮어쓴다. `for`는 Envoy에 직접 연결한 피어의 IP, `proto`는 TLS 연결 여부, `host`는 라우트에서 변경하기 전의 호스트와 포트다. 컨테이너 포트 포워딩을 거치면 `for`에 VM이나 프록시의 주소가 보일 수 있다.

예를 들어 클라이언트 IP가 `192.0.2.10`이면 HTTPbun의 `/get` 응답에서 `Forwarded: for="192.0.2.10";proto=https;host="httpbun.poc.localhost:8443"`을 확인할 수 있다. IPv6 주소는 `for="[2001:db8::10]"`처럼 대괄호로 감싼다.

### HTTPbun 동시 요청 제한

**HTTPbun의 동시 요청 제한은 [Bulkhead](https://system-pattern-atlas.turastory.com/patterns/bulkhead) 설계 패턴에 해당한다.** Envoy Gateway는 [Envoy의 `circuit_breakers`](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)를 `BackendTrafficPolicy.spec.circuitBreaker`로 제공한다. 이 중 `maxParallelRequests`는 Envoy 인스턴스마다 업스트림 클러스터별로 처리 중인 요청 수를 제한한다.

[`mergeBackends: {}`](../config/resource/system.yml)를 사용하면 `httpbun.poc.localhost`와 앱의 `/ingest`, `/profile`, `/quota`, 정적 경로가 `service/poc/httpbun/80/http` 클러스터 하나를 사용한다. **모든 경로를 합쳐 동시 요청 64개**까지 처리한다. 따라서 직접 호출로 한도를 채우면 인증에 성공한 앱 요청도 503을 받는다.

EG 1.10.1은 [HTTPRoute에 DNS나 연결 설정을 지정하면 병합 대상에서 제외한다](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/backendtrafficpolicy.go#L88-L144). DNS, 연결 설정과 Bulkhead는 `Service/httpbun`에 적용한다. 라우트별 정책에는 `mergeType: StrategicMerge`를 지정한다. 직접 호출의 [재시도](../config/resource/example-httpbun.yml)와 앱의 [테넌트별 요청 제한](../config/resource/kubernetes-fixed-quota.yaml)은 분리한다.

| 패턴 | 언제 요청을 거절하나? | 언제 다시 허용하나? |
| --- | --- | --- |
| Bulkhead | 처리 중인 요청이 한도에 도달했을 때 | 진행 중인 요청이 끝나 자리가 생기는 즉시 |
| [Circuit Breaker](https://system-pattern-atlas.turastory.com/patterns/circuit-breaker) | 연속 실패 횟수나 실패율이 임계값을 넘어 회로가 열렸을 때 | 대기 후 일부 요청으로 복구를 확인하고 정상 호출을 재개 |

[HTTPbun 설정](../config/resource/example-httpbun.yml)에서 동시 요청은 64개, 동시 재시도는 2개까지 허용한다. `maxPendingRequests`가 정한 64개 한도는 업스트림 연결을 기다리는 요청에만 적용된다. 동시 요청 한도가 차면 HTTPbun이 정상이어도 Envoy가 초과 요청을 거절할 수 있다. [k6 부하 테스트 결과](robots.md)에서 동시 요청 수에 따른 성공 처리량과 503 비율을 확인할 수 있다.

[로그인 통합 테스트](../tests/verify_login.py)는 직접 호출로 클러스터의 `upstream_rq_active`가 64에 도달하면 로그인한 세션으로 `/ingest`와 `/profile`을 호출한다. 두 경로에서 모두 503(`UO`)을 확인하고 지연 요청이 끝난 뒤 같은 세션으로 다시 200을 확인한다.

아래 명령은 직접 호출만으로 차단과 복구를 확인한다. 작업자별 처리 시점에 따라 차단 건수는 달라질 수 있다.

```sh
seq 96 | xargs -P 96 -n 1 sh -c 'curl -sS --noproxy "*" --cacert local/ca.pem -o /dev/null -w "%{http_code}\n" https://httpbun.poc.localhost:8443/delay/1' | sort | uniq -c
curl -sS --noproxy '*' --cacert local/ca.pem -o /dev/null -w '%{http_code}\n' https://httpbun.poc.localhost:8443/get
```

## 브라우저 로그인

[OIDC 인증 데모](oidc.md)에서 로그인 절차와 HTTPbun에 전달되는 헤더, 세션 쿠키, 라우트별 한도를 확인한다.

## Aspire 대시보드

[Aspire Dashboard](https://aspire.dev/dashboard/standalone/)는 [게이트웨이의 HTTPS 주소](https://aspire.poc.localhost:8443/)로 연다. Keycloak에서 Alice로 로그인하면 대시보드로 돌아온다. Aspire는 OIDC 클라이언트 `aspire-dashboard`로 인증 코드를 교환한 뒤 자체 세션 쿠키를 발급한다. [앱 로그인](oidc.md)과 Keycloak SSO 세션을 공유하며 각 앱의 세션 쿠키는 별도로 관리한다.

1. [HTTPbun](https://httpbun.poc.localhost:8443/robots.txt)을 호출한다.
2. 대시보드에서 `envoy`를 선택한다. Structured logs에서 `GET /robots.txt`, Traces에서 요청과 업스트림 호출, Metrics에서 다음 전송 주기 이후의 카운터를 확인한다.

`ASPIRE_DASHBOARD_TELEMETRY_OPTOUT=true`로 [Aspire 자체 사용 통계와 오류 보고](https://github.com/microsoft/aspire/blob/v17.0.1/src/Aspire.Dashboard/Telemetry/DashboardTelemetryConfiguration.cs)를 껐다. Envoy가 보내는 OTLP 로그, 트레이스, 메트릭은 계속 수신한다.

Envoy는 작업자별로 [접근 로그](../config/resource/example-gateway.yml)를 64 KiB까지, [트레이스](../config/resource/system.yml)를 64개 스팬까지 모아 OTLP/gRPC로 전송한다. 두 버퍼 모두 1초마다 남은 데이터를 전송한다. 트레이스 샘플링은 100%다. 전송이 밀리면 [부하 테스트](robots.md)에서처럼 일부 데이터가 누락될 수 있다.

Structured logs에서 접근 로그 한 건을 열면 본문과 함께 [HTTP](https://opentelemetry.io/docs/specs/semconv/http/http-spans/)와 [네트워크](https://opentelemetry.io/docs/specs/semconv/general/attributes/) 속성을 볼 수 있다. `https://httpbun.poc.localhost:8443/robots.txt`의 경우 `server.port`에는 요청 주소의 8443을, `network.local.port`에는 Envoy가 연결을 받은 443을 기록한다. `url.path`에는 쿼리 문자열을 넣지 않는다.

로그 본문 끝의 요청 ID는 `envoy.request.id`로도 검색할 수 있다. 이 사용자 정의 속성에는 Envoy가 요청에 사용한 `X-Request-ID`가 들어간다. 응답에 같은 이름의 헤더가 없어도 기록된다.

[공통 EnvoyPatchPolicy](../config/resource/example-gateway.yml)의 OTLP `custom_tags`는 값이 없거나 빈 문자열인 속성을 생략한다. 다음 헤더를 별도 속성으로 기록한다.

| 속성 접두사 | 헤더 이름 |
| --- | --- |
| `http.request.header.` | `x-client-request-id`, `content-type`, `accept`, `accept-language`, `sec-fetch-mode`, `sec-fetch-user`, `sec-fetch-site`, `origin` |
| `http.request.header.` | `idempotency-key`, `cache-control`, `via`, `upgrade`, `range`, `repr-digest`, `content-digest`, `forwarded`, `x-forwarded-for` |
| `http.request.header.` | `if-match`, `if-none-match`, `if-modified-since`, `if-unmodified-since` |
| `http.response.header.` | `x-request-id`, `content-type`, `location`, `content-location`, `cache-control`, `etag`, `via`, `upgrade`, `www-authenticate`, `content-disposition`, `content-range`, `server-timing` |

`Forwarded`와 `X-Forwarded-For`는 Envoy가 헤더를 변경하기 전에 클라이언트가 보낸 값을 기록한다. 클라이언트가 임의로 지정할 수 있으므로 인증이나 IP 판정에 사용하지 않는다. 공개 리스너와 OIDC 백채널 모두 `earlyRequestHeaders`에서 클라이언트의 `Proxy-Private-*` 헤더를 먼저 제거한다. 이후 `Proxy-Private-Original-Forwarded`와 `Proxy-Private-Original-X-Forwarded-For`에 원본을 복사한다. `header_to_metadata`가 값을 요청 메타데이터에 저장한 뒤 임시 헤더를 제거한다. Envoy 1.40.2에서 각 값이 8 KiB 이상이면 해당 속성은 생략된다.

`Location`과 `Content-Location` 값에서 첫 번째 `?` 또는 `#`부터 끝까지 제거한다. 예를 들어 `/callback?code=abc#section`은 `/callback`으로 기록한다. 남는 값이 없으면 속성도 생략한다. 이 처리는 로그에만 적용하며 클라이언트에 보내는 응답 헤더는 유지한다.

HTTP 4xx·5xx 접근 로그에만 `error.type`을 추가한다. 값은 Envoy의 [응답 코드 상세 사유](https://www.envoyproxy.io/docs/envoy/latest/configuration/http/http_conn_man/response_code_details)다. 라우트 미매칭은 `route_not_found`, 요청 제한은 `request_rate_limited`로 표시된다. 업스트림이 반환한 오류는 `via_upstream`으로 표시되므로 `http.response.status_code`를 함께 확인한다.

문자열 속성에는 `%CEL(...)%`을 사용한다. EG의 `format.type`을 생략하면 `text`는 OTLP 본문, `json`은 개별 로그 속성으로 전달된다. `%TYPED_CEL(...)%`로 계산한 상태 코드, 본문 크기, 포트도 [Envoy 1.40.2의 OTLP 접근 로그 포매터](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/extensions/access_loggers/open_telemetry/substitution_formatter.cc#L85-L99)가 문자열로 전송한다. 수치 집계 시 해당 속성을 정수로 변환해야 한다.

[Aspire 리소스](../config/resource/aspire.yaml)는 `observability` 네임스페이스에 둔다. `poc/example`의 HTTPS 리스너가 UI 요청을 내부 8080 포트로 전달한다. [EnvoyProxy](../config/resource/system.yml)는 `ReferenceGrant`로 허용한 `observability/aspire`에 OTLP/gRPC로 세 신호를 보낸다. UI와 OTLP 포트(4317, 4318)는 호스트에 직접 공개하지 않는다.

접근 로그는 쿼리 문자열을 제외하고 Aspire에만 보낸다. EG와 Envoy의 실행 로그는 그대로 남는다. Aspire UI를 포함한 모든 라우트의 트레이스 샘플링 비율은 100%다. 트레이스의 요청 URL에는 Blazor 연결 토큰 등 민감한 쿼리 값이 포함될 수 있다.

기존 환경에 처음 반영하려면 `docker compose down`을 실행한다. 이어 `./start.sh dashboards`로 공개 CA와 매니페스트를 다시 적용하고 Envoy를 재시작한다. Envoy는 시작할 때 메트릭 전송 설정을 읽는다. Aspire 데이터는 메모리에만 저장되며 컨테이너가 재시작되면 사라진다.

## 호스트에서 관리 화면 보기

제어면은 [Envoy Gateway 콘솔](http://127.0.0.1:19000/), 데이터면은 [Envoy admin](http://127.0.0.1:19001/)에서 확인한다. Compose는 두 포트를 호스트 루프백에 게시한다.

Envoy 공식 예제처럼 `/config_dump?resource=...`로 적용된 리소스를 골라 조회한다. 다음 명령은 HTTP·HTTPS 라우트 구성에 각각 `*` 가상 호스트가 있으면 `true`와 종료 코드 0을 반환한다. 배포 전에 EG의 `egctl x translate --from gateway-api --to xds`로 Gateway API 매니페스트가 어떻게 변환되는지 확인할 수 있다. [Envoy admin 예제](https://github.com/envoyproxy/envoy/blob/v1.40.2/docs/root/start/quick-start/admin.rst#L95-L112) · [EG 변환 예제](https://github.com/envoyproxy/gateway/blob/v1.10.1/site/content/en/v1.10/tasks/extensibility/envoy-patch-policy.md#L630-L637)

```sh
curl -fsS 'http://127.0.0.1:19001/config_dump?resource=dynamic_route_configs' |
  jq -e '[.configs[].route_config | select(any(.virtual_hosts[].domains[]; . == "*")) | .name]
         | contains(["http-80", "poc/example/https"])'
```

라우팅 규칙만 따로 테스트할 때는 Envoy의 `router_check_tool`에 `RouteConfiguration`과 테스트 YAML을 전달할 수 있다. 공식 예제에서는 `authority`, `path`, `method`를 입력한 뒤 어떤 이름의 클러스터를 선택하는지 확인한다. 이 PoC에서는 실행 중인 Envoy에서 필터 순서와 BTP 값을 읽고 실제 요청으로 라우팅과 부하 차단을 검증한다. [공식 라우트 테스트 예제](https://github.com/envoyproxy/envoy/blob/v1.40.2/docs/root/configuration/operations/tools/router_check.rst#L33-L46)
