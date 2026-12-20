# 로컬 게이트웨이 운영과 장애 진단

직원 포털을 처음 실행한다면 [설치와 운영](setup.md)을 먼저 읽으세요. 포털이나 테스트 앱이 열리지 않을 때는 아래 표에서 증상에 맞는 절을 찾아 요청이 어디까지 도착했는지 확인하고 Gateway 설정과 실험 결과를 검토하세요.

| 증상 또는 목적 | 먼저 확인할 곳 |
| --- | --- |
| Cloud에서 Docker의 저장 드라이버가 `vfs`로 표시됨 | [중첩 엔진과 fuse-overlayfs](#codex-cloud) |
| 컨테이너가 호스트의 설정 파일을 찾지 못함 | [Podman 공유 경로](#macos에서-podman-machine을-쓰는-경우) |
| 게이트웨이가 `AddressNotAssigned`로 표시됨 | [리스너와 실제 응답](#gateway-준비-상태) |
| 포털은 열리지만 권한이나 좌석이 보이지 않음 | [로그인 전후의 API 응답과 시간 제한](#업무-도구-목록이-늦게-열릴-때) |
| 사내 앱을 등록했는데 접속할 수 없음 | [카탈로그에서 생성한 라우트와 로그인 정책](#사내-앱의-라우트와-로그인-정책) |
| 다른 프로젝트에서 원장과 직원 신청 내역 복구 | [백업과 별도 프로젝트 복원](#백업과-별도-프로젝트-복원) |
| 인증서 오류 또는 30일이 지난 환경 | [인증서와 키 갱신](#인증서와-키-갱신) |
| 라우트 변경이 적용되지 않음 | [kcp 리소스 적용](#리소스-변경) · [Envoy에 반영된 설정](#호스트에서-관리-화면-보기) |
| 429와 503의 원인 구분 | [요청 로그](#aspire-대시보드) · [한도 카운터](#valkey-영속화) · [HTTPbun 동시 요청 제한](#httpbun-동시-요청-제한) |

## Docker Compose

저장소 루트에서 아래 명령을 실행하세요. 이 저장소의 [Compose 설정](../compose.yaml)을 쓰려면 설치한 Compose 도구가 `up --wait`와 `volume.subpath`를 지원해야 합니다. `./start.sh`가 서비스별 자격 증명을 준비하고 필요한 컨테이너를 순서대로 시작합니다.

| 목적 | 로컬 명령 |
| --- | --- |
| 업무 도구 신청·승인 | `./start.sh backstage` |
| Gateway와 HTTPbun만 점검 | `./start.sh core` |
| 로그인, 대시보드, 요청 한도와 부하 차단 실험 | `./start.sh gateway-tests` |

이미 실행 중인 환경에도 필요한 [서비스 묶음](setup.md#서비스-묶음)을 추가할 수 있습니다. 이 문서의 명령은 로컬 Docker 기준입니다. Podman과 Cloud에서는 [환경별 명령](setup.md#첫-실행)을 따르세요.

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

처음에는 `podman machine init`으로 VM을 만들고 `podman machine start`로 시작합니다. 이미 VM이 있다면 생성 단계는 건너뜁니다. 저장소 루트에서 아래 명령을 실행하세요.

```sh
export CONTAINER_ENGINE=podman
./start.sh backstage
```

Podman Machine은 VM에서 호스트 파일을 읽습니다. 저장소가 [macOS용 Podman 6.2.1의 기본 공유 경로](https://github.com/containers/podman/blob/v6.2.1/vendor/go.podman.io/common/pkg/config/default_darwin.go#L15-L22) 밖에 있다면 VM에 빈 디렉터리가 보일 수 있습니다. 호스트에 파일이 있는데도 `Cannot read`나 `No such file or directory`가 나오면 공개 설정만 공유 경로로 복사해 보세요.

```sh
config_root=$(mktemp -d /private/tmp/infra.XXXXXX)
bash scripts/export-config.sh "$config_root"
export POC_CONFIG_ROOT="$config_root"
export CONTAINER_ENGINE=podman
./start.sh backstage
```

설정을 변경할 때마다 새 디렉터리로 설정을 다시 내보내세요. `unset POC_CONFIG_ROOT`를 실행하고 서비스를 다시 만들면 원본 설정을 마운트합니다. 원본을 직접 쓰려면 컨테이너에서 `bootstrap/`, `config/` 등의 디렉터리를 탐색하고 그 안의 파일을 읽을 수 있어야 합니다.

## Gateway 준비 상태

`core` 또는 `core`를 포함한 서비스 묶음을 시작한 뒤 아래 명령을 순서대로 실행하세요. 첫 번째 명령으로 Envoy가 요청을 받을 준비가 됐는지 확인하고 두 번째 명령으로 kcp에 등록된 설정을 조회합니다. 마지막 요청은 세 번째 명령으로 저장한 CA 인증서를 사용해 실제 HTTPS 경로를 검사합니다.

```sh
curl --noproxy '*' -fsS http://127.0.0.1:19001/ready
docker compose exec -T toolbox kubectl -n poc get gateway,httproute
docker compose exec -T toolbox poc-runtime gateway-ca > .local/ca.pem
curl --noproxy '*' --cacert .local/ca.pem --resolve httpbun.poc.localhost:8443:127.0.0.1 \
  -fsS https://httpbun.poc.localhost:8443/get
```

`/ready`에서 `LIVE`가 나오고 HTTPbun이 요청 헤더를 담은 JSON을 반환하면 HTTPS 경로가 정상입니다. 이때도 Gateway에 `Accepted=True`와 함께 **`Programmed=False (AddressNotAssigned)`**가 표시될 수 있습니다. 로컬 Host provider가 Envoy를 직접 실행하므로 Gateway 상태에 기록할 Kubernetes Service 주소가 없기 때문입니다.

- `LIVE`가 나오지 않으면 `docker compose logs --tail 60 gateway extension`으로 오류 처리 확장의 소켓과 Envoy 시작 로그를 봅니다.
- `LIVE`가 나오는데 HTTPS만 실패하면 [인증서 유효기간](#인증서와-키-갱신), [포트와 DNS](#네트워크와-설정-파일)를 확인합니다.
- HTTPbun은 열리지만 포털 자체가 열리지 않으면 [Backstage 점검](setup.md#backstage가-열리지-않을-때)으로 넘어갑니다.

### 업무 도구 목록이 늦게 열릴 때

직원은 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 열고 첫 조회가 끝날 때까지 기다립니다. 조회에 실패하면 잠시 뒤 페이지를 새로 고칩니다. 신청이나 반납을 요청한 직후 오류가 났다면 **내 신청**에서 처리 결과를 먼저 확인하세요.

운영자는 브라우저 개발자 도구의 네트워크 탭에서 `GET /api/groups`의 상태 코드와 소요 시간을 확인합니다. 요청 헤더에는 인증 정보가, 응답 본문에는 계정 정보가 들어 있으므로 둘 다 공유하지 마세요.

| 확인할 시점 | 응답과 다음 조치 |
| --- | --- |
| 시작 스크립트가 `Ready: backstage`를 출력했을 때 | [기동 검사](../bootstrap/bin/poc-runtime)에서 준비 상태 조회에 200, 로그인 전 목록 조회에 401이 반환되는지 확인합니다. 직원으로 로그인한 뒤에는 목록을 조회했을 때 200이 나오는지 직접 확인하세요. |
| Grouper 재시작 후 첫 조회 | [Backstage 플러그인](../backstage/image/src/plugins/grouper-backend/src/index.ts)은 토큰 교환에 최대 10초를 허용합니다. 두 GSH 양식은 병렬로 조회하며 양식마다 최대 60초를 기다립니다. 첫 조회에는 양식 컴파일 시간도 듭니다. [Gateway](../gateway/config/routes/grouper.yml)의 요청 제한 시간은 `GET /api/groups`에 75초, 나머지 Backstage 요청에 45초입니다. |
| 로그인한 뒤에도 502 또는 504가 반복될 때 | `docker compose logs --tail 80 backstage grouper-web`에서 토큰 교환과 Grouper 호출 오류를 봅니다. [게이트웨이 오류](gateway-errors.md)와 대조해 어느 쪽이 먼저 응답을 중단했는지 확인합니다. |

## 네트워크와 설정 파일

[Compose](../compose.yaml)는 기본적으로 아래 포트를 호스트에 공개합니다. 데모 로그인과 관리 권한이 있으므로 모든 포트를 루프백에만 바인딩하세요.

| 호스트 | 컨테이너 | 용도 |
| --- | --- | --- |
| `127.0.0.1:8443` TCP·UDP | `gateway:443` | HTTPS, HTTP/2와 HTTP/3 |
| `127.0.0.1:6443` TCP | `kcp:443` | Kubernetes API |
| `127.0.0.1:19000` TCP | `gateway:19000` | Envoy Gateway 관리 화면 |
| `127.0.0.1:19001` TCP | `gateway:19001` | Envoy 관리 화면, 준비 상태와 적용된 설정 |

서비스는 내부망 `default`를 공유합니다. Gateway와 kcp에는 `admin` 브리지도 연결합니다. 외부 알림을 설정하면 `relay`가 `notifications` 브리지를 사용합니다. 같은 내부망의 컨테이너는 서로의 포트에 직접 접속할 수 있습니다. 운영 환경으로 옮길 때는 [워크로드별 접근 범위](kubernetes.md)를 따로 정하세요.

### HTTPS 리스너와 HTTP/2

[Gateway](../gateway/config/routes/example-gateway.yml)의 `http` 리스너는 TCP 80, `https` 리스너는 TCP·UDP 443, `internal` 리스너는 TCP 8443에서 요청을 받습니다. `net.ipv4.ip_unprivileged_port_start=80` 설정 덕분에 UID 10001로 실행되는 Envoy가 컨테이너 안에서 이 포트들을 열 수 있습니다.

브라우저와 내부 OIDC 클라이언트는 같은 주소인 `https://sso.poc.localhost:8443/realms/world`를 사용합니다. 브라우저에서 8443으로 보낸 요청은 호스트를 거쳐 `https` 리스너에 도착합니다. 컨테이너에서 8443으로 보낸 요청은 Compose DNS를 통해 `internal` 리스너에 도착합니다. [데모 로그인 제공자](../gateway/config/identity/keycloak.yml)의 토큰 교환과 서명 키 조회에는 내부 경로만 사용합니다. [SCIM 라우트](../gateway/config/routes/grouper.yml)에도 내부 클라이언트용 경로가 따로 있습니다.

공개 HTTPS 주소는 모두 `https` 리스너를 공유합니다. 이 리스너는 ALPN으로 `h2`와 `http/1.1`을 지원합니다. 브라우저가 기존 HTTP/2 연결을 재사용해 다른 호스트로 요청해도 같은 라우팅 테이블에서 처리합니다. 등록하지 않은 호스트로 요청하면 `/robots.txt`에는 200, 그 밖의 경로에는 404를 반환합니다. [오류 응답 규칙](gateway-errors.md)에서 예외를 확인할 수 있습니다.

### HTTP/3와 QUIC

`ClientTrafficPolicy`의 `http3.advertisedPort`가 8443이므로 브라우저는 HTTP/2 응답의 `Alt-Svc`를 보고 UDP 8443으로 전환할 수 있습니다. `curl -V` 출력의 Features에 `HTTP3`가 있으면 아래 명령으로 QUIC 연결을 직접 확인하세요. 이때 앞에서 저장한 `.local/ca.pem`을 사용합니다.

```sh
docker compose port --protocol udp gateway 443
curl --http3-only --noproxy '*' --cacert .local/ca.pem -i \
  --resolve httpbun.poc.localhost:8443:127.0.0.1 https://httpbun.poc.localhost:8443/robots.txt
```

정상이면 응답 첫 줄에 `HTTP/3 200`이 표시됩니다. HTTP/2만 성공하면 UDP 포트 매핑을 확인하세요. Compose의 포트 설정을 바꿨다면 시작 스크립트로 Gateway를 다시 만들어야 합니다.

## Toolbox

[Toolbox](toolbox.md)에서 `kubectl`을 실행하면 기본적으로 `root:gateway` 워크스페이스의 `poc` 네임스페이스를 사용합니다. `poc/toolbox` 서비스 계정에는 워크스페이스 관리자 권한이 있습니다. 직원별 권한은 [Headlamp](oidc.md#headlamp에서-kcp-보기)에서 비교하세요. **Bob은 관리자이고 Alice는 일반 직원**입니다. Alice도 로그인할 수 있지만 HTTPRoute 목록은 볼 수 없습니다.

[s6-overlay](https://github.com/just-containers/s6-overlay)가 `sshd`와 SSSD를 관리합니다. PID 1로 실행되는 프로세스는 `s6-svscan`입니다. 시작 스크립트를 실행할 수 있도록 `/run`에 `exec` 옵션으로 tmpfs를 마운트합니다. 컨테이너의 루트 파일시스템은 읽기 전용입니다. systemd와 cgroup 위임은 필요 없습니다.

`./start.sh toolbox`만 실행하면 kcp는 구성되지 않습니다. `./init-local.sh`가 [초기화 코드](../bootstrap/)를 실행해 인증서, OIDC 클라이언트 암호, 테스트용 JWT 서명 키와 공개 키 목록을 준비합니다. 보통은 `./start.sh core` 이상을 실행하면 이 초기화 단계까지 끝납니다.

## kcp 워크스페이스

[kcp v0.34.1](https://docs.kcp.io/kcp/main/)은 Kubernetes API와 워크스페이스를 제공합니다. **Pod를 등록해도 컨테이너가 실행되지 않습니다.** 실제 프로세스는 Compose가 시작합니다. kcp에 리소스를 등록했는데도 앱이 응답하지 않으면 `docker compose ps -a`로 컨테이너 상태도 확인하세요.

| 순서 | 단계별 작업 |
| --- | --- |
| 1. 초기화 | Gateway 이미지 빌드를 마치고 kcp를 시작합니다. 새 볼륨에서는 kcp가 Toolbox의 소유권 설정과 Gateway 공개 CA 준비를 최대 60초 기다립니다. 이어서 [Wait4X](https://github.com/wait4x)가 Workspace API의 응답을 최대 60초 기다립니다. |
| 2. 워크스페이스 | [kcp 초기화](../bootstrap/kcp.sh)가 `root:gateway`에 [Gateway API v1.6.3 Experimental](https://github.com/kubernetes-sigs/gateway-api/releases/tag/v1.6.3), [Envoy Gateway v1.10.1](https://github.com/envoyproxy/gateway/releases/tag/v1.10.1), [포털 리소스의 CRD](../portal/config/crds/)와 [계정별 권한](../config/kcp/access.yaml)을 등록합니다. [앱별 라우트](#사내-앱의-라우트와-로그인-정책)도 이 단계에서 생성합니다. |
| 3. 내부 인증서 | [초기화 명령](../init-local.sh)이 일회성 Gateway 컨테이너에서 `envoy-gateway certgen`을 실행합니다. [배포 스크립트](../bootstrap/certs.sh)가 Envoy, Gateway와 RLS의 키와 인증서를 각 서비스의 볼륨에 복사합니다. |
| 4. 라우트 반영 | [오류 처리 확장](gateway-errors.md#gatewayerrorpolicy와-extension-server)이 ConfigMap을 읽고 Unix 소켓을 엽니다. [Gateway](../gateway/config.yaml)는 kcp의 설정을 감시하고 [Host provider](../config/resource/system.yml)로 Envoy v1.40.2를 실행합니다. |

kcp의 [Service와 EndpointSlice](../config/kcp/crds/network.yaml)는 Kubernetes v1.37.3 OpenAPI v3의 필드와 타입을 옮긴 CRD입니다. kcp는 ClusterIP를 할당하거나 EndpointSlice를 자동으로 만들지 않습니다. 예를 들어 [HTTPbun](../config/resource/example-httpbun.yml)을 설정할 때는 selector가 없는 Service와 `httpbun.poc.svc.cluster.local:80`을 가리키는 EndpointSlice를 함께 등록합니다. Gateway는 [감시용 리소스](../config/kcp/crds/watch.yaml)의 변경 사항을 받아 처리합니다.

[로컬 설정](../gateway/config.yaml)에서는 Gateway가 하나이므로 리더 선출을 끕니다. 이전 실험에서 kcp를 17초 중지하자 Lease 갱신에 실패했습니다. 이때 Envoy는 계속 응답했지만 오류 페이지 변경은 반영되지 않았습니다. 여러 컨트롤러를 운영할 때는 리더 선출과 Lease 권한을 함께 검토하세요.

### 사내 앱의 라우트와 로그인 정책

경영 지표 앱의 이름과 표시 정보는 [Component](../portal/config/components.yaml) `reporting`에 정의합니다. [AccessPolicy](../portal/config/permissions.yaml) `reporting-signin`은 이 앱을 가리킵니다. [초기화 코드](../bootstrap/sync_access.py)는 kcp에서 두 리소스를 읽어 [Keycloak 클라이언트](../bootstrap/tool_clients.py)와 [Gateway 설정](../bootstrap/tool_routes.py)을 함께 만듭니다.

```sh
docker compose exec -T toolbox kubectl -n poc get \
  components.portal.syscall.io/reporting accesspolicies.portal.syscall.io/reporting-signin
docker compose exec -T toolbox kubectl -n poc get \
  httproute/tool-reporting httproute/signed-out-reporting \
  securitypolicies.gateway.envoyproxy.io/tool-reporting \
  envoyextensionpolicies.gateway.envoyproxy.io/tool-pages
```

- 첫 번째 명령에서 두 리소스가 보이지 않으면 [설정 출처](#리소스-변경)를 확인합니다.
- 두 번째 명령으로 조회한 `tool-reporting` 라우트의 호스트는 `reporting.poc.localhost`입니다. 라우트와 이름이 같은 SecurityPolicy는 이 앱의 OIDC 클라이언트 `reporting`을 사용합니다. VPN과 데이터 연구 앱에도 각각 별도의 라우트와 정책이 있습니다.
- `signed-out-reporting`은 같은 호스트의 `/signed-out`만 처리합니다. 로그아웃 직후 다시 인증을 요청하지 않도록 이 라우트에는 OIDC 정책을 연결하지 않습니다. HTTPRoute 하나에는 호스트를 16개까지만 등록할 수 있습니다. 로그아웃 라우트를 앱별로 나누면 앱이 늘어도 이 한도에 걸리지 않습니다.
- [공통 템플릿](../portal/config/tool-routes.yaml)의 `tool-pages`가 로그인 결과와 로그아웃 완료 화면을 표시합니다. 이 실습 화면에는 별도 앱 서버가 없습니다. 라우트가 있는데 접근이 거절되면 [도구별 로그인](oidc.md#업무-도구별-로그인-확인)을 점검합니다.

### 리소스 변경

**앱이나 신청 정책을 바꿀 때**는 [변경할 항목](workflows.md#어디를-바꿀까)과 설정 출처를 먼저 정합니다. [초기화 스크립트](../init-local.sh)를 실행할 때 포털과 로그인 설정을 다시 만들기 때문에 kcp의 Component나 AccessPolicy를 편집해도 실행 중인 앱에 즉시 반영되지는 않습니다.

| 원본 | 로컬에서 포털에 반영하는 명령 | 반영 범위 |
| --- | --- | --- |
| 저장소 파일(기본) | `./start.sh backstage` | `portal/config/components.yaml`과 `portal/config/permissions.yaml`을 kcp에 적용한 뒤 두 파일에 선언한 리소스만 kcp에서 다시 읽습니다. |
| 기존 kcp 워크스페이스 | `PORTAL_CATALOG_SOURCE=cluster ./start.sh backstage` | 파일 적용을 건너뛰고 `poc`의 Component와 AccessPolicy를 모두 읽습니다. 처음 시작할 때는 기본 방식으로 필요한 리소스를 먼저 등록하세요. |

파일에서 지운 Component나 AccessPolicy가 kcp에는 남아 있을 수 있습니다. `cluster`로 전환하기 전에 아래 명령으로 조회한 목록을 파일과 대조하세요. 다음에 시작할 때도 워크스페이스를 원본으로 쓰려면 같은 환경 변수를 다시 지정합니다.

```sh
docker compose exec -T toolbox kubectl -n poc get components.portal.syscall.io,accesspolicies.portal.syscall.io
```

**정적 [라우트와 정책](../gateway/config/) 또는 [공용 설정](../config/resource/)만 바꿀 때**는 아래 명령으로 적용합니다. 이 명령으로는 자동 생성한 사내 앱 라우트가 바뀌지 않습니다. Cloud와 Podman에서 설정 사본을 쓸 때는 해당 묶음의 시작 명령으로 마운트를 갱신합니다.

```sh
docker compose exec -T toolbox kubectl apply --server-side -f /run/configmaps/resource/ -R -f /run/configmaps/gateway/
docker compose exec -T toolbox kubectl -n poc get httproute
```

`kubectl apply`만으로는 파일에서 지운 리소스가 kcp에서 삭제되지 않습니다. [시작 시 정리하는 목록](../bootstrap/kcp.sh)에는 `poc`의 HTTPRoute, Backend, BackendTrafficPolicy, EnvoyExtensionPolicy, 이름이 `tool-`로 시작하는 SecurityPolicy와 사용자 대상 ClusterRoleBinding이 포함됩니다. 시작 스크립트는 직전 목록과 현재 목록을 비교해 빠진 항목을 정리합니다.

[오류 페이지](gateway-errors.md)용 ConfigMap은 `gateway/mounts/errors.lua`에서 따로 만듭니다. 이 파일을 바꾸면 시작 스크립트로 다시 적용하거나 [재시작 없이 Lua를 갱신](gateway-errors.md#재시작-없이-lua-변경하기)할 수 있습니다. 매니페스트와 [현재 Envoy 설정](#호스트에서-관리-화면-보기)을 비교한 뒤 실제 URL도 호출해 보세요.

### PodMetrics 가상 리소스

[적응형 부하 차단](load-shedding.md)을 실험하려면 `./start.sh limits`를 실행하세요. `gateway-tests`와 `all`에도 이 실험에 필요한 서비스가 포함됩니다. 나머지 서비스 묶음은 아래 리소스를 만들거나 준비 상태를 기다리지 않습니다. `./stop.sh limits`를 실행한 뒤에도 이전 실험의 APIBinding이 남아 있을 수 있으므로 첫 번째 명령으로 등록 상태를, 두 번째 명령으로 실제 응답을 확인하세요.

```sh
docker compose exec -T toolbox kubectl get apibinding mock-metrics
docker compose exec -T toolbox kubectl get --raw /apis/metrics.k8s.io/v1beta1/namespaces/poc/pods
```

1. kcp의 `CacheAPIs` 기능을 켜고 `root`의 [APIExport](../config/kcp/metrics-export.yaml)에서 `pods.metrics.k8s.io`의 저장 방식을 `virtual`로 지정합니다. `root:gateway`의 [APIBinding](../config/kcp/metrics.yaml)은 이 APIExport가 공개한 API를 가져옵니다.
2. [메트릭 초기화](../bootstrap/metrics.sh)가 `origin-a`, `origin-b`와 EndpointSlice를 등록하고 논리 클러스터 ID와 Pod UID를 `metrics-data` 볼륨에 기록합니다.
3. kcp는 요청의 인증과 권한을 확인한 뒤 목록 조회를 [mock-metrics](../mock-metrics/image/main.go)에 위임합니다. 모의 서버는 전달받은 Pod UID를 사용해 응답합니다. `cpu-reader` 계정에는 Pod, EndpointSlice와 PodMetrics 목록을 읽는 권한만 있습니다.

클라이언트는 HTTPS로 kcp에 연결합니다. kcp는 내부망의 `http://mock-metrics.poc.svc.cluster.local:19081`로 요청을 보냅니다. 요청에 인증 헤더가 포함될 수 있으므로 모의 서버는 요청 헤더를 기록하지 않습니다. Compose는 이 포트를 호스트에 공개하지 않습니다.

### 호스트에서 kcp kubeconfig 꺼내기

호스트의 `kubectl`로 워크스페이스 자체를 관리해야 할 때만 kubeconfig를 복사하세요. **관리자 자격 증명이 들어 있는 파일을 커밋하거나 공유하지 마세요.** 아래 명령은 복사본에서만 컨테이너 주소를 인증서에 포함된 `localhost`로 바꿉니다. `KUBECONFIG`는 괄호 안의 명령에만 적용되므로 기존 클러스터 설정은 그대로 유지됩니다.

```sh
(
  set -e
  umask 077
  mkdir -p local
  docker compose cp kcp:/var/lib/kcp/admin.kubeconfig local/kcp-admin.kubeconfig
  chmod 600 local/kcp-admin.kubeconfig
  export KUBECONFIG="$PWD/local/kcp-admin.kubeconfig"
  kubectl config set-cluster base --server=https://localhost:6443
  kubectl config set-cluster system:admin --server=https://localhost:6443/clusters/system:admin
  kubectl config set-cluster root --server=https://localhost:6443/clusters/root
  kubectl get workspace gateway
  kubectl --server=https://localhost:6443/clusters/root:gateway get crd
)
```

kcp는 컨테이너를 재시작할 때 로컬 관리자 인증 정보를 바꿉니다. 복사본이 더 이상 유효하지 않으면 다시 가져오세요. Toolbox의 대화형 컨텍스트는 `poc/toolbox` 서비스 계정으로 연결하며 `poc_state`에 보관됩니다.

### Gateway 서비스 계정으로 조회하기

Gateway가 실제로 조회할 수 있는 리소스를 비교하려면 `envoy-gateway-system/gateway` 서비스 계정의 kubeconfig 복사본을 사용합니다. 이 계정은 Secret을 읽고 정책도 갱신할 수 있으므로 복사본은 비공개로 보관하세요.

```sh
(
  set -e
  umask 077
  mkdir -p local
  docker compose cp gateway:/resources/eg.kubeconfig local/kcp.kubeconfig
  chmod 600 local/kcp.kubeconfig
  export KUBECONFIG="$PWD/local/kcp.kubeconfig"
  kubectl config set-cluster root --server=https://localhost:6443/clusters/root:gateway
  kubectl -n poc get gateway,httproute,service,endpointslice
)
```

[kcp 초기화](../bootstrap/kcp.sh) 단계에서 Gateway, Toolbox와 오류 처리 확장에 서로 다른 서비스 계정 토큰을 발급합니다. 각 토큰의 유효기간은 720시간으로 요청합니다. 토큰만 재발급하려면 `docker compose down`을 실행한 뒤 시작 스크립트로 기존 서비스 묶음을 다시 실행하세요. 호스트에서 쓰는 사본도 갱신합니다.

## 백업과 별도 프로젝트 복원

아래 절차는 **로컬 Linux의 표준 Docker Compose 구성**을 기준으로 합니다. Bash, Git, `jq`, `sha256sum`이 필요하며 백업하는 동안 실습 환경을 잠시 중지합니다. 백업에는 계정·신청 기록과 개인 키가 들어 있으므로 저장소 밖의 암호화된 디스크에 보관하세요.

| 보존할 상태 | 복원할 원본 |
| --- | --- |
| 파일 원장 | [설정 사본](../scripts/export-config.sh)의 `portal/config/components.yaml`과 `portal/config/permissions.yaml`을 `file`로 적용합니다. |
| 클러스터 원장 | `kcp-state`에 기록된 Component와 AccessPolicy를 `cluster` 모드로 읽습니다. 빈 볼륨에서 `cluster`로 시작하면 필수 앱이 없습니다. `file`로 시작하면 파일의 설정값이 적용됩니다. |
| 직원 계정과 그룹 | `ad_config`, `ad_data`, `keytabs`와 `poc_state`를 함께 복원해 SID와 소속 기록, 서비스 암호를 유지합니다. |
| 신청·결재, 좌석과 서비스 계정 | PostgreSQL의 `registry`에 Grouper, Keycloak, Backstage와 SCIM 데이터가 있습니다. 복원하려면 `poc_state`와 같은 시점에 백업한 사본이 필요합니다. |

### 중지하고 백업하기

서비스를 시작할 때 사용한 커밋과 설정 파일을 준비하고 정책 수정과 신청을 잠시 중단하세요. 동기화가 끝나면 원래 프로젝트의 저장소 루트에서 아래 명령을 실행합니다. 실행 전에 `file`을 실제 사용한 [설정 출처](#리소스-변경)로 바꾸세요. 이 예시는 `POC_CONFIG_ROOT`를 따로 지정하지 않고 이 체크아웃을 마운트한 경우입니다.

```bash
(
  set -euo pipefail
  umask 077
  source_mode=file
  backup=$(mktemp -d "$PWD/../portal-backup.XXXXXXXX")
  printf 'Backup directory: %s\n' "$backup"
  mkdir "$backup/volumes"
  project=$(docker compose config --format json | jq -er '.name')
  image=$(docker compose config --format json | jq -er '.services.toolbox.image')
  git rev-parse HEAD >"$backup/revision"
  printf '%s\n' "$source_mode" >"$backup/source"
  bash scripts/export-config.sh >"$backup/config.tar"
  docker compose ps --status running --services >"$backup/running"
  docker compose stop --timeout 120 backstage grouper-worker grouper-web
  bash scripts/portal-state.sh "$source_mode" >"$backup/before"
  docker compose stop --timeout 120
  test -z "$(docker compose ps -q)"
  docker volume ls -q --filter "label=com.docker.compose.project=$project" |
    while read -r volume; do
      key=${volume#"${project}_"}
      case "$key" in extension-socket|metrics-data) continue ;; esac
      test -z "$(docker ps -q --filter "volume=$volume")"
      docker run --rm --network none --mount "type=volume,src=$volume,dst=/data,readonly,volume-nocopy" \
        --entrypoint tar "$image" --numeric-owner --acls --xattrs --sparse -C /data -cf - . >"$backup/volumes/$key.tar"
    done
  cd "$backup"
  for key in ad_config ad_data keytabs registry poc_state kcp-state gateway-keys; do
    test -s "volumes/$key.tar"
  done
  sha256sum revision source config.tar running before volumes/*.tar >SHA256SUMS.tmp
  mv SHA256SUMS.tmp SHA256SUMS
  sha256sum -c SHA256SUMS
)
```

백업 스크립트는 임시 소켓과 모의 부하 표본을 저장하는 볼륨을 제외한 나머지 프로젝트 볼륨을 읽습니다. Aspire와 Mailpit이 메모리에 보관하는 기록은 백업에 포함되지 않습니다. 오류가 나면 불완전한 사본을 사용하지 마세요. 백업 후에도 원래 서비스는 중지된 상태로 남습니다.

### 새 프로젝트에서 검증하기

두 프로젝트가 같은 호스트 포트를 사용하므로 원래 프로젝트를 중지한 상태로 복원하거나 별도 머신을 쓰세요. 백업한 커밋이 있는 저장소 루트에서 아래 명령을 실행하되 `backup`에는 앞서 출력된 경로를 지정합니다. 기존 볼륨과 `.local/`을 보존하기 위해 새 디렉터리와 프로젝트에 복원합니다. 복원한 프로젝트에서는 외부 Slack 알림을 끕니다.

```bash
(
  set -euo pipefail
  backup=/absolute/path/to/portal-backup.XXXXXXXX
  (cd "$backup" && sha256sum -c SHA256SUMS)
  restore=$(mktemp -d "$PWD/../portal-restore.XXXXXXXX")
  export COMPOSE_PROJECT_NAME="portal-restore-$(date +%s)"
  printf 'Restore directory: %s\nProject: %s\n' "$restore" "$COMPOSE_PROJECT_NAME"
  test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
  test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
  git archive "$(cat "$backup/revision")" | tar -xf - -C "$restore"
  cd "$restore"
  export POC_CONFIG_ROOT="$restore/mounts"
  mkdir "$POC_CONFIG_ROOT"
  tar -xf "$backup/config.tar" -C "$POC_CONFIG_ROOT"
  chmod -R a+rX "$POC_CONFIG_ROOT"
  read -r PORTAL_CATALOG_SOURCE <"$backup/source"
  export PORTAL_CATALOG_SOURCE SLACK_BOT_TOKEN='' SLACK_CHANNEL_ID=''
  image=$(docker compose config --format json | jq -er '.services.toolbox.image')
  docker image inspect "$image" >/dev/null 2>&1 || docker compose build toolbox
  for archive in "$backup"/volumes/*.tar; do
    key=$(basename "$archive" .tar)
    volume="${COMPOSE_PROJECT_NAME}_$key"
    if docker volume inspect "$volume" >/dev/null 2>&1; then
      echo "Volume already exists: $volume" >&2
      exit 1
    fi
    docker volume create --label "com.docker.compose.project=$COMPOSE_PROJECT_NAME" \
      --label "com.docker.compose.volume=$key" "$volume"
    docker run --rm -i --network none --mount "type=volume,src=$volume,dst=/data,volume-nocopy" \
      --entrypoint tar "$image" --numeric-owner --acls --xattrs -C /data -xpf - <"$archive"
  done
  ./start.sh backstage
  docker compose exec -T toolbox poc-runtime gateway-ca >.local/ca.pem
  bash scripts/portal-state.sh "$PORTAL_CATALOG_SOURCE" >.local/after
  diff -u "$backup/before" .local/after
)
```

`Ready: backstage`가 표시된 뒤 `diff` 출력이 없으면 [검사 도구](../scripts/portal-state.sh)가 읽은 다섯 항목이 백업 전과 일치합니다. 비교 대상은 원장, AD 사용자와 그룹의 식별자, 신청과 결재, 그룹과 좌석, SCIM 계정과 그룹입니다. AD에서는 두 OU의 로그인 이름, SID, Object GUID, Consistency GUID를 대조합니다. 원장의 경우 `file` 모드에서는 두 YAML 파일의 내용을, `cluster` 모드에서는 리소스의 종류·이름·명세를 비교합니다. 차이가 나면 원본은 그대로 두고 해당 항목의 동기화가 끝났는지 확인하세요.

별도 브라우저 프로필에 복원 디렉터리의 `.local/ca.pem`을 등록한 뒤 [로그인](setup.md#로컬-계정과-tls)하세요. 기존 신청 한 건을 열어 상태와 담당자가 복원 전과 일치하는지 확인합니다. 시험을 마치면 위에서 출력된 복원 디렉터리에서 `docker compose -p 출력된프로젝트명 stop`을 실행합니다.

시험 도중 오류가 나더라도 먼저 복원 프로젝트에서 `docker compose ps -a`로 상태를 확인하고 실행 중인 서비스를 멈춰 공유 포트를 비우세요. 원래 디렉터리와 프로젝트로 돌아가 `xargs docker compose start < /백업경로/running`을 실행하면 이전에 켜 둔 서비스만 다시 시작합니다. [재시작 검사](../test/recovery.py)는 같은 볼륨을 다시 쓰므로 이 복원 검증과 별도로 진행합니다.

## 인증서와 키 갱신

Gateway가 브라우저에 제시하는 인증서와 CA의 유효기간은 30일입니다. 이 인증서는 `*.poc.localhost` 패턴과 일치하는 호스트에 쓸 수 있습니다. 아래 명령으로 서비스 중단 없이 인증서 상태를 확인할 수 있습니다.

```sh
docker compose exec -T toolbox poc-runtime gateway-cert | openssl x509 -noout -subject -dates
```

[초기화 코드](../bootstrap/__main__.py)는 CA와 서버 인증서·키가 서로 맞으면 재사용합니다. 만료된 인증서는 직접 갱신해야 합니다. CA 개인 키는 보관하지 않습니다. **갱신 중에는 모든 앱이 중단되며 다시 로그인해야 할 수 있습니다.**

아래는 로컬에서 인증서를 갱신하고 포털을 다시 시작하는 예시입니다. 갱신 과정에서도 카탈로그와 정책을 다시 읽습니다. [kcp를 원본으로 쓰는 환경](#리소스-변경)에서는 두 번의 초기화에 같은 설정을 쓰도록 먼저 `export PORTAL_CATALOG_SOURCE=cluster`를 실행하세요. 전체 서비스를 쓰던 환경이라면 마지막 `backstage`를 `all`로 바꿉니다.

```sh
docker compose down
docker compose up -d --build --wait toolbox
docker compose up -d kcp
docker compose exec -T -e RENEW_POC_KEYS=1 -e "PORTAL_CATALOG_SOURCE=${PORTAL_CATALOG_SOURCE:-file}" toolbox \
  /usr/bin/setpriv --bounding-set=-all,+chown,+setgid,+setuid /poc/.venv/bin/python -m bootstrap
docker compose stop kcp
./start.sh backstage
docker compose exec -T toolbox poc-runtime gateway-ca > .local/ca.pem
```

Cloud에서는 위 명령의 `docker compose`를 `bash scripts/codex-cloud.sh compose`로 바꿉니다. 첫 줄은 앱 컨테이너만 내리므로 안쪽 엔진은 계속 실행됩니다. 마지막 두 줄은 `bash scripts/codex-cloud.sh up backstage` 한 줄로 바꿉니다. 공개 CA는 `local/codex-cloud/ca.pem`에 저장됩니다.

[초기화](../init-local.sh) 때 새 CA를 읽도록 위 절차에서 kcp를 한 번 멈춥니다. `RENEW_POC_KEYS=1`은 한 번만 지정합니다. 갱신하면 Gateway의 OIDC 클라이언트 암호와 테스트용 JWT 서명 키도 바뀝니다. 브라우저에서 이전 CA를 제거하고 [새 CA를 등록](setup.md#로컬-계정과-tls)하세요. 갱신 도중 작업이 중단돼 인증서가 서로 맞지 않으면 다음 초기화 때 새 쌍을 생성합니다.

`gateway-keys`에는 서버 키도 있으므로 Aspire와 테스트에는 `public` 하위 디렉터리만 읽기 전용으로 마운트합니다. RLS는 `rls-keys`에서 mTLS 키, `cpu-reader` 토큰과 kcp CA를 읽습니다. 오류 처리 확장은 `extension-keys`에서 자체 인증 정보를 읽습니다. 일반적인 `docker compose down`은 이 볼륨들을 보존합니다.

## HTTPbun 접속

[HTTPbun 라우트](../config/resource/example-httpbun.yml)에서는 로그인하지 않아도 전달된 요청을 그대로 볼 수 있습니다. [Gateway 준비 상태](#gateway-준비-상태)를 확인한 뒤 `https://httpbun.poc.localhost:8443/get`의 JSON 응답에서 아래 헤더를 찾으세요.

| 헤더 | 기대하는 값 |
| --- | --- |
| `Host` | `httpbun.poc.localhost` |
| [`Forwarded`](https://www.rfc-editor.org/rfc/rfc7239) | `for`는 Envoy에 직접 연결한 피어의 IP, `proto`는 TLS 사용 여부, `host`는 라우트에서 변경하기 전의 호스트와 포트입니다. |
| `X-Forwarded-For` | 요청을 전달하는 과정에서 기록된 IP 목록입니다. VM이나 포트 포워딩을 거치면 사용자 기기의 실제 IP 대신 중간 주소가 나타날 수 있습니다. |

[ClientTrafficPolicy](../gateway/config/routes/example-gateway.yml)가 요청자가 보낸 `Forwarded`를 덮어씁니다. 예를 들어 IPv4 피어는 `for="192.0.2.10";proto=https;host="httpbun.poc.localhost:8443"`로, IPv6 피어의 주소는 `for="[2001:db8::10]"`처럼 대괄호로 표시됩니다. 로그인 후 전달되는 사용자·테넌트 헤더는 [OIDC 실험](oidc.md)에서 따로 확인합니다.

### HTTPbun 동시 요청 제한

**같은 Envoy 인스턴스에서 HTTPbun을 쓰는 모든 경로가 동시 요청 한도 64개를 공유합니다.** [`mergeBackends: {}`](../config/resource/system.yml)가 직접 호출과 앱의 `/ingest`, `/profile`, `/quota`, 정적 경로를 `service/poc/httpbun/80/http` 클러스터 하나로 묶습니다. 직접 호출 64개를 동시에 처리하고 있으면 로그인에 성공한 앱 요청도 503을 받을 수 있습니다.

[BackendTrafficPolicy](../config/resource/example-httpbun.yml)의 `circuitBreaker`에는 처리 중인 요청과 대기 중인 요청, 재시도에 각각 상한이 있습니다.

| 설정 | 상한 | 의미 |
| --- | ---: | --- |
| `maxParallelRequests` | 64 | 업스트림에서 처리 중인 요청 |
| `maxPendingRequests` | 64 | 업스트림 연결을 기다리는 요청 |
| `maxParallelRetries` | 2 | 동시에 진행하는 재시도 |

동시에 처리할 수 있는 작업 수를 제한하는 [Bulkhead](https://system-pattern-atlas.turastory.com/patterns/bulkhead) 방식입니다. 요청 하나가 끝나면 바로 다음 요청을 받을 수 있습니다. [Circuit Breaker](https://system-pattern-atlas.turastory.com/patterns/circuit-breaker)는 차단을 해제하는 조건이 다릅니다. 실패율이 임계값을 넘으면 일정 시간이 지난 뒤 복구 여부를 확인합니다. 자세한 내용은 [Envoy의 세부 설정](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)을 참고하세요.

Envoy Gateway 1.10.1은 [라우트에 DNS나 연결 설정이 있으면 병합 대상에서 제외](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/backendtrafficpolicy.go#L88-L144)합니다. 공통 DNS, 연결, 동시 요청 한도는 `Service/httpbun`에 둡니다. 라우트별 정책은 `mergeType: StrategicMerge`로 설정해 [직접 호출의 재시도](../config/resource/example-httpbun.yml)와 [앱의 테넌트별 한도](../gateway/config/limits/kubernetes-fixed-quota.yml)를 구분합니다.

아래 실험은 **전용 로컬 환경에서만** 실행하세요. `/delay/1`을 동시에 호출해 한도를 채우므로 실험 중 같은 HTTPbun을 쓰는 요청이 잠시 실패할 수 있습니다. 요청이 얼마나 겹치는지에 따라 503 응답 건수는 달라집니다. 마지막 `/get` 요청이 200으로 돌아오는지 확인하세요.

```sh
seq 96 | xargs -P 96 -n 1 sh -c '
  curl -sS --noproxy "*" --cacert .local/ca.pem -o /dev/null -w "%{http_code}\n" \
    https://httpbun.poc.localhost:8443/delay/1
' | sort | uniq -c
curl -sS --noproxy '*' --cacert .local/ca.pem -o /dev/null -w '%{http_code}\n' \
  https://httpbun.poc.localhost:8443/get
```

[로그인 통합 테스트](../tests/verify_login.py)는 `upstream_rq_active`가 64에 도달했을 때 같은 세션의 `/ingest`와 `/profile` 요청이 모두 503(`UO`)을 받는지 검사합니다. 지연 요청이 끝난 뒤에는 두 경로가 다시 200으로 응답하는지 확인합니다. [k6 실험 결과](robots.md)에서 동시 요청 수에 따른 처리량과 503 비율을 볼 수 있습니다.

## Valkey 영속화

`./start.sh limits`를 실행하면 Valkey와 모의 메트릭 서버, 요청 제한 서비스(RLS)가 시작됩니다. RLS는 Envoy의 `/ready`와 Valkey의 `PING`이 모두 성공한 뒤에 시작합니다. Gateway는 [설정 파일](../gateway/config.yaml)에 지정한 대로 1초마다 RLS 주소를 다시 조회합니다.

| 응답 | 해석 |
| --- | --- |
| 429 | RLS가 요청을 정상적으로 검사한 뒤 한도를 초과했다고 판정했습니다. [공유 IP 한도](oidc.md#공유-ip-한도)와 [정적 경로 한도](oidc.md#공개-정적-경로)를 확인하세요. |
| 503 | RLS에 연결할 수 없거나 Valkey가 카운터 증가를 거절하면 `failClosed: true`와 `status_on_error` 설정에 따라 이 응답이 나올 수 있습니다. HTTPbun의 동시 요청 한도를 초과해도 503이 반환되므로 [로그의 상세 사유](gateway-errors.md)를 대조하세요. |

[Valkey 9.2.2](../valkey/valkey.conf)는 `redis` 볼륨의 `/data`에 AOF와 RDB를 저장합니다. AOF는 매초 디스크에 동기화합니다. 마지막 저장 후 60초가 지나고 그동안 키가 하나 이상 바뀌었으면 RDB 스냅샷을 만듭니다. 컨테이너를 다시 만들어도 저장된 카운터의 원래 만료 시각은 유지됩니다.

백그라운드 저장과 전체 복제 동기화에는 [forkless 모드](https://valkey.io/topics/forkless/)를 우선 사용합니다. 이 모드를 지원하지 않는 환경이거나 AOF를 재작성할 때는 `fork()`를 쓸 수 있습니다. 컨테이너의 메모리 상한은 64 MiB이고 `maxmemory`는 32 MiB입니다. 두 값의 차이만큼 AOF 버퍼와 메모리 단편화 등에 대비한 여유 공간을 둡니다. `noeviction`을 설정했으므로 공간이 부족해도 만료 전 카운터를 밀어내지 않습니다.

```sh
docker compose exec -T valkey valkey-cli PING
docker compose exec -T toolbox poc-runtime valkey-admin CONFIG GET maxmemory maxmemory-policy
docker compose exec -T toolbox poc-runtime valkey-admin CONFIG GET 'forkless-*' save appendonly appendfsync dir
docker compose exec -T toolbox poc-runtime valkey-admin INFO persistence
sh test/valkey-acl.sh
```

기본 계정에는 `PING`만 허용하므로 첫 번째 명령으로는 쓰기 권한을 검증할 수 없습니다. [초기화](../bootstrap/__main__.py) 코드는 첫 실행 때 계정별 암호를 만들고 이후에는 같은 볼륨에서 읽습니다. 공식 RLS는 `poc:rls:*` 키를, 공유 IP 정책은 `poc:quota:*` 키를 사용합니다. [ACL 테스트](../test/valkey-acl.sh)로 권한이 분리됐는지 확인하세요. 관리 도구인 `poc-runtime valkey-admin`으로는 모든 명령을 실행할 수 있습니다. 인자를 생략하면 대화형 셸이 열립니다.

RLS는 `gateway.poc.svc.cluster.local:18001`에서 mTLS로 설정을 받으며 서버 이름을 `envoy-gateway`로 검증합니다. Compose DNS의 `envoy-ratelimit.envoy-gateway-system.svc.cluster.local`도 같은 RLS를 가리킵니다. RLS에서 프록시를 쓴다면 `NO_PROXY`와 `no_proxy` 양쪽에 내부 주소가 있는지 확인합니다.

## Aspire 대시보드

기본 포털에는 Aspire가 포함되지 않습니다. 요청을 보내기 전에 `./start.sh dashboards`로 대시보드를 시작하세요. 포털과 함께 시작할 때는 `./start.sh backstage dashboards`를 실행합니다. [Aspire](https://aspire.poc.localhost:8443/)를 열고 Keycloak에서 Alice로 로그인하면 Aspire가 `aspire-dashboard` 클라이언트로 인증 코드를 교환하고 자체 세션 쿠키를 발급합니다. Aspire와 [앱 로그인](oidc.md)은 Keycloak의 SSO 세션을 공유합니다.

1. [HTTPbun의 robots.txt](https://httpbun.poc.localhost:8443/robots.txt)를 한 번 엽니다.
2. 대시보드에서 `envoy`를 선택하고 **Structured logs**에서 `GET /robots.txt`를 찾습니다.
3. **Traces**에서 요청과 업스트림 호출을 펼칩니다. 다음 전송 주기가 지나면 **Metrics**에서 카운터를 확인하세요.

**Aspire 데이터는 메모리에만 저장되므로 컨테이너를 재시작하면 사라집니다.** 접근 로그에는 쿼리 문자열이 남지 않지만 트레이스에는 Blazor 연결 토큰 등 민감한 값이 들어갈 수 있습니다. 조회한 URL과 화면을 공유할 때 주의하세요.

### 한 요청의 로그 읽기

| 필드 | 읽는 방법 |
| --- | --- |
| `envoy.request.id` | 접근 로그 본문 끝에 있는 요청 ID와 같은 값입니다. 응답에 `X-Request-ID` 헤더가 없어도 이 값으로 로그를 검색할 수 있습니다. |
| `server.port` · `network.local.port` | 예시에서 URL에 지정한 포트는 8443이고 Envoy가 실제로 연결을 받은 포트는 443입니다. |
| `url.path` | 쿼리를 제외한 경로입니다. `Location`과 `Content-Location`도 로그에 기록할 때는 첫 `?`나 `#` 뒤의 내용을 제거합니다. 실제 응답 헤더는 그대로입니다. |
| `error.type` | 4xx·5xx 응답에만 기록됩니다. 라우트가 없으면 `route_not_found`, 한도를 초과하면 `request_rate_limited`입니다. 값이 `via_upstream`이면 `http.response.status_code`도 확인하세요. |

[EnvoyPatchPolicy](../gateway/config/routes/example-gateway.yml)의 `custom_tags`에서는 값이 빈 속성을 생략합니다. 원래 요청의 `Forwarded`와 `X-Forwarded-For`도 기록하지만 사용자가 값을 지정할 수 있으므로 신원 확인에는 쓰지 않습니다. 먼저 `earlyRequestHeaders`에서 기존 임시 헤더를 지우고 원본 값을 임시 헤더에 복사합니다. 이어서 `header_to_metadata`가 이 값을 메타데이터에 저장하고 임시 헤더를 제거합니다. Envoy 1.40.2에서는 8 KiB 이상의 값이 생략됩니다.

| 접두사 | 기록하는 헤더 |
| --- | --- |
| `http.request.header.` | `x-client-request-id`, `content-type`, `accept`, `accept-language`, `sec-fetch-mode`, `sec-fetch-user`, `sec-fetch-site`, `origin` |
| `http.request.header.` | `idempotency-key`, `cache-control`, `via`, `upgrade`, `range`, `repr-digest`, `content-digest`, `forwarded`, `x-forwarded-for` |
| `http.request.header.` | `if-match`, `if-none-match`, `if-modified-since`, `if-unmodified-since` |
| `http.response.header.` | `x-request-id`, `content-type`, `location`, `content-location`, `cache-control`, `etag`, `via`, `upgrade`, `www-authenticate`, `content-disposition`, `content-range`, `server-timing` |

[EnvoyProxy](../config/resource/system.yml)에서는 `format.type`을 생략해 `text`는 OTLP 본문으로, `json`은 로그 속성으로 전송합니다. `%TYPED_CEL(...)%`로 계산한 상태 코드와 본문 크기, 포트도 [Envoy의 OTLP 포매터](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/extensions/access_loggers/open_telemetry/substitution_formatter.cc#L85-L99)가 문자열로 전송합니다. 수치를 집계하기 전에 정수로 변환하세요.

### 로그나 메트릭이 보이지 않을 때

[대시보드 리소스](../config/resource/aspire.yaml)는 `observability` 네임스페이스에 있습니다. `poc/example`의 HTTPS 리스너가 UI 요청을 내부 포트 8080으로 전달합니다. `ReferenceGrant`는 EnvoyProxy의 OTLP/gRPC 전송을 허용합니다. UI 포트와 OTLP 포트 4317·4318은 호스트에 직접 공개하지 않습니다.

- 접근 로그는 Aspire에만 보냅니다. `docker compose logs gateway`에는 Gateway와 Envoy 실행 로그가 남습니다. `ASPIRE_DASHBOARD_TELEMETRY_OPTOUT=true`는 [Aspire 자체 사용 통계](https://github.com/microsoft/aspire/blob/v17.0.1/src/Aspire.Dashboard/Telemetry/DashboardTelemetryConfiguration.cs)만 끕니다.
- Envoy의 각 워커는 접근 로그를 최대 64 KiB까지, 트레이스를 최대 64개 스팬까지 모아서 보냅니다. 남은 데이터는 1초마다 전송합니다. 트레이스 샘플링 비율은 100%입니다. 전송이 밀리면 [부하 실험](robots.md)에서처럼 일부 데이터가 누락될 수 있습니다.
- Envoy는 시작할 때 메트릭 전송 설정을 읽습니다. 이 설정을 바꿨다면 리소스를 다시 적용하고 `docker compose restart gateway`를 실행한 뒤 준비 상태를 확인합니다.

## 호스트에서 관리 화면 보기

[Envoy Gateway](http://127.0.0.1:19000/)에서는 설정을 처리하는 컨트롤러의 상태를, [Envoy admin](http://127.0.0.1:19001/)에서는 실제 프록시에 적용된 설정을 볼 수 있습니다. 호스트에 `jq`가 있다면 아래 명령으로 HTTP·HTTPS 라우트에 각각 `*` 가상 호스트가 있는지 확인하세요. 둘 다 있으면 `true`가 출력되고 종료 코드는 0입니다.

```sh
curl --noproxy '*' -fsS 'http://127.0.0.1:19001/config_dump?resource=dynamic_route_configs' |
  jq -e '[.configs[].route_config | select(any(.virtual_hosts[].domains[]; . == "*")) | .name]
         | contains(["http-80", "poc/example/https"])'
```

[Host provider](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/listener.go#L1463-L1469)는 리스너 포트를 그대로 사용합니다. [EnvoyPatchPolicy](../gateway/config/routes/example-gateway.yml)는 `http-80`, `tcp-80`, `tcp-443`, `udp-443` 같은 이름에 의존합니다. 프록시 버전이나 배포 방식을 바꾸면 이 이름과 패치 적용 여부를 다시 확인하세요.

배포 전에 [`egctl x translate`로 xDS 변환 결과](https://github.com/envoyproxy/gateway/blob/v1.10.1/site/content/en/v1.10/tasks/extensibility/envoy-patch-policy.md#L630-L637)를 볼 수 있습니다. 라우팅만 따로 시험하려면 [`router_check_tool`](https://github.com/envoyproxy/envoy/blob/v1.40.2/docs/root/configuration/operations/tools/router_check.rst#L33-L46)에 `RouteConfiguration`과 경로·메서드·호스트를 담은 테스트 YAML을 전달합니다. 실행 후에는 [관리 API](https://github.com/envoyproxy/envoy/blob/v1.40.2/docs/root/start/quick-start/admin.rst#L95-L112)로 조회한 설정과 실제 요청 결과를 대조하세요.

## 컨테이너 메모리

`mem_reservation`은 메모리가 부족할 때 적용하는 소프트 한도입니다. 최소 메모리를 보장하지는 않습니다. `mem_limit`은 컨테이너의 메모리 상한입니다. 두 설정을 쓰려면 런타임의 메모리 cgroup 지원이 필요합니다. 아래 표에는 [Compose](../compose.yaml)에서 상한을 지정한 서비스만 나열했습니다. Backstage를 빌드할 때 필요한 메모리는 따로 고려합니다.

| 서비스 | 예약량(MiB) | 상한(MiB) |
| --- | ---: | ---: |
| `toolbox` | 96 | 384 |
| `kcp` | 768 | 1536 |
| `gateway` (Envoy 포함) | 320 | 640 |
| `extension` | 미지정 | 128 |
| `httpbun` | 16 | 64 |
| `mock-idp` | 256 | 384 |
| `headlamp` | 미지정 | 384 |
| `aspire` | 미지정 | 1024 |
| `mock-metrics` | 미지정 | 64 |
| `valkey` | 16 | 64 |
| `rls` | 48 | 128 |
| `tests` | 192 | 384 |

데모 로그인 제공자의 JVM은 `-Xms64m -Xmx96m -XX:+AlwaysPreTouch`로 시작합니다. 초기 힙 페이지를 미리 할당하고 메타스페이스, 스레드 스택과 직접 버퍼를 위한 여유를 남깁니다.

## 테스트 이미지와 RLS 빌드

[Python 워크스페이스](../pyproject.toml)의 `tool.uv.constraint-dependencies`에서 버전 범위를 지정합니다. 모든 패키지가 하나의 `uv.lock`을 공유합니다. [Toolbox 이미지](../toolbox/image/Dockerfile)를 빌드할 때는 AlmaLinux 10.3의 Python 3.14 환경에 잠금 파일에 명시된 의존성을 설치합니다. `bootstrap/`과 `tests/` 코드는 각 서비스에 읽기 전용으로 마운트합니다. `tests` 서비스는 `test` 프로필로 실행하며 [게이트웨이 검사](gateway.md#빠른-실행)에서 사용합니다.

Go가 설치된 호스트에서 RLS의 정책만 검사하려면 저장소 루트에서 `(cd loadshed/image && go test ./...)`를 실행합니다. Compose와 같은 조건으로 테스트하고 빌드하려면 `(cd loadshed/image && sh build.sh /tmp/rls)`를 사용합니다.

[공식 RLS Redis 모듈](https://github.com/envoyproxy/ratelimit/blob/a7a61514108a/src/redis/credentials_aws.go)은 ElastiCache IAM 인증을 위해 AWS SDK를 가져옵니다. [로컬 빌드 스크립트](../loadshed/image/build.sh)는 모듈의 임시 사본에서 이 인증 구현만 교체해 AWS SDK를 제외합니다. 원본 모듈 캐시와 `go.mod`는 그대로 둡니다. 이 이미지에서 `REDIS_AWS_IAM_AUTH` 또는 `REDIS_PERSECOND_AWS_IAM_AUTH`를 켜면 RLS를 시작할 수 없습니다. 이 설정은 직원 포털의 AWS IAM Identity Center 권한 신청과는 별개입니다.
