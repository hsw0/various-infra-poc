# 직원 포털 설치와 운영

포털을 설치하면 직원은 Backstage에서 업무 도구를 신청하고 담당자는 신청을 승인할 수 있습니다. 로그인한 뒤 [첫 신청 실습](../README.md#경영-지표-열람을-신청하고-승인해-보세요)을 따라 해 보세요. 다른 업무는 [직원 포털 사용법](portal.md)에서 확인할 수 있습니다. 대시보드와 PC 도메인 가입은 선택 사항입니다.

**개인 실습 환경에서만 실행하세요.** 데모 로그인 화면에서 직원을 고르면 암호 없이 신청자나 승인자로 로그인할 수 있습니다. Alice와 Bob은 Headlamp에서 클러스터의 Pod 로그와 ConfigMap을 읽을 수 있습니다. 실습 포트를 외부에 공개하거나 실제 서비스의 비밀값을 저장하지 마세요. ChatGPT Enterprise, Figma, AWS 권한은 로컬에서 시험하므로 실제 서비스 계정이나 결제 정보가 필요 없습니다.

## 첫 실행

Mac이나 Linux PC에서 [kind v0.33.0](https://kind.sigs.k8s.io/docs/user/quick-start/#installation), Git과 Python 3.11 이상을 준비하세요. kind 노드가 작업 디렉터리의 파일을 마운트하므로 Docker나 Podman을 같은 컴퓨터에서 실행하세요. kubectl과 Helm은 따로 설치할 필요가 없습니다.

- **Mac**에서는 [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/)이나 [Podman 머신](https://docs.podman.io/en/latest/markdown/podman-machine-start.1.html)을 시작하고 가상 머신에서 저장소 경로를 읽을 수 있는지 확인하세요. Homebrew를 쓴다면 `brew install kind python`으로 나머지 도구를 준비할 수 있습니다. Apple Silicon에서는 Linux ARM64 이미지를 그대로 실행하므로 Rosetta 설정이 필요 없습니다.
- **Linux**에서는 [Docker Engine](https://docs.docker.com/engine/install/)이나 Podman과 Bash, tar, curl, sha256sum을 사용합니다. AMD64와 ARM64를 지원합니다.

Podman만 설치했거나 `docker`가 Podman 호환 명령이면 실행기가 Podman을 선택합니다. 두 도구가 모두 설치된 환경에서 Podman을 쓰려면 같은 셸에서 `export KIND_EXPERIMENTAL_PROVIDER=podman`을 먼저 실행하세요. 중지할 때도 시작할 때와 같은 도구를 사용하세요.

저장소 루트에서 다음 명령을 실행하세요. 실행기는 현재 Python 환경과 저장소의 `.venv`에서 PyYAML을 찾습니다. 두 곳 모두에 PyYAML이 없으면 첫 실행 때 `.local/kind/venv`에 설치합니다. 이후에는 가상 환경을 직접 활성화할 필요가 없습니다. Debian이나 Ubuntu에서 가상 환경을 만들 수 없다는 메시지가 나오면 `python3-venv`를 설치하세요.

```sh
kind version
./start.sh backstage
```

명령이 끝날 때 마지막 줄이 `Ready:`로 시작하고 `(backstage)`로 끝나면 [실습용 CA를 등록하고 로그인](#로컬-계정과-tls)하세요. 그 전에 멈췄다면 [마지막으로 출력된 단계](#시작-로그로-원인-찾기)를 확인합니다.

처음 실행하면 [kind 설정](../k8s/kind.yaml)에 지정한 공식 노드 이미지로 Kubernetes v1.37.0 클러스터를 만들고 [Flux와 로컬 Git 서버](../flux/README.md)를 설치합니다. 앱 이미지는 [잠금 파일](../k8s/images.lock.json)에 적힌 다이제스트로 내려받습니다. GitHub 로그인이나 로컬 빌드는 필요 없습니다.

[실행기](../poc)는 이 실습의 클러스터 관리자 설정을 `.local/kind/kubeconfig`에 저장합니다. 기존 kind 클러스터와 사용자의 기본 kubeconfig, `KUBECONFIG`는 그대로 둡니다. `./poc kubectl get pods -A`를 실행하면 이 실습 클러스터의 모든 네임스페이스에서 Pod를 조회합니다. 다른 클러스터에서 운영할 계획이라면 [Kubernetes 환경별 점검 항목](kubernetes.md#로컬-클러스터에서-확인할-항목)을 참고하세요.

### 기존 실습 데이터를 보존하고 새 프로젝트로 시작하기

**이전 버전의 볼륨은 지원하지 않습니다.** 원래 디렉터리에서 이전 버전의 `./stop.sh`를 실행한 뒤 다른 디렉터리에 새 버전을 체크아웃하세요. 새 클러스터에서 만든 CA를 브라우저에 등록해야 합니다.

노드 이름은 저장소의 절대 경로로 정합니다. 같은 버전을 같은 경로에서 다시 시작하면 계정과 신청 이력이 유지됩니다. 디렉터리가 달라도 두 노드는 호스트의 같은 포트(8443/TCP·UDP, 19000/TCP, 19001/TCP)를 쓰므로 동시에 실행할 수 없습니다.

## 로컬 계정과 TLS

1. 시작 명령이 끝나면 CA 인증서 파일 `.local/kind/ca.pem`이 생겼는지 확인합니다. 서버 키와 계정 암호는 브라우저로 옮기지 마세요.
2. **테스트용 브라우저 프로필**에서만 CA 인증서를 신뢰할 인증 기관으로 등록한 뒤 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 엽니다.
3. Keycloak에서 **데모 계정으로 로그인 → Alice · 신청자**를 선택합니다. 승인까지 실습하려면 쿠키를 공유하지 않는 별도 브라우저 프로필에도 같은 CA를 등록하세요. 두 번째 프로필에서 같은 페이지를 열고 **Bob · 승인자**를 선택합니다.
4. [신청과 승인](workflows.md)을 마친 뒤 [라이선스 내역](licenses.md)이나 [SCIM 동기화 결과](scim.md)를 확인합니다. 유료 서비스의 실제 좌석이나 AWS 계정은 바뀌지 않습니다.

직원 계정으로 직접 로그인하려면 Keycloak 첫 화면에서 로그인 이름이나 이메일을 입력하세요. 다음 화면에서는 AD 암호를 입력합니다. 다른 사람으로 로그인하려는데 이전 화면으로 바로 돌아오면 기존 SSO 세션이 남아 있는지 확인합니다.

`.local/demo-accounts`에는 계정마다 로그인 이름과 실습 암호가 한 행에 적혀 있습니다.

| 로그인 이름 | 사용자 | 용도 |
| --- | --- | --- |
| 직원·외주 이메일 | Alice, Bob, 직원과 외주 인력 | 윤서진의 외주 계정으로 [개인 계정](https://sso.poc.localhost:8443/)에 로그인할 수 있지만 Grouper에 접속하면 403을 받습니다. |
| `admin@example.org` | AD·Kubernetes 관리자 | [Headlamp와 kubelogin](oidc.md#headlamp에서-라우트-보기)에서 `cluster-admin` 권한을 사용합니다. Grouper, [SCIM 관리 화면](https://scim.poc.localhost:8443/), [world 관리 콘솔](https://sso-admin.poc.localhost:8443/admin/world/console/)에도 로그인할 수 있습니다. |
| `poc-admin` | Keycloak 관리자 | [master 관리 콘솔](https://sso-admin.poc.localhost:8443/)에서 realm을 관리합니다. |

`admin@example.org`에는 실습 서비스의 기본 접근 권한과 라이선스 운영 권한이 있습니다. 사용자별 유료 좌석은 서비스의 좌석 배정 절차에 따라 관리합니다.

**`.local/`을 공유하지 마세요.** 이 폴더에는 실습용 암호와 클러스터 관리자 설정이 들어 있습니다. 일반적인 신청과 승인에는 관리자 암호가 필요 없습니다.

## 서비스 묶음

한 번에 한 묶음을 선택합니다. 실행기는 [묶음별 워크로드 목록](../scripts/k8s/runtime.py)을 보고 내려받을 이미지와 배포할 서비스를 정합니다. DB 초기화와 후처리 대상도 같은 목록에 따릅니다. 다른 묶음에서 이미 실행한 서비스는 그대로 둡니다. 기존 묶음 전체에 설정 변경을 적용하려면 같은 묶음 이름으로 다시 실행하세요.

인자를 생략하면 kind에서는 전체 묶음인 `all`을 시작합니다. 자원이 제한된 Codex Cloud에서는 `POC_PROVIDER=codex-cloud ./start.sh`의 기본값이 `core`입니다. Flux는 배포 후에도 수동 변경을 되돌립니다. `kubectl edit`으로 바꾼 값을 유지하려면 원본에 반영하고 같은 묶음을 다시 실행하세요.

| 명령 | 포함하는 서비스 |
| --- | --- |
| `./start.sh backstage` | `grouper`와 Backstage 직원 포털 |
| `./start.sh grouper` | `scim`과 RabbitMQ, Knative Eventing, 알림 중계기 |
| `./start.sh scim` | `sso`와 Grouper 웹, SCIM 서버·관리 화면 |
| `./start.sh sso` | `ad`와 PostgreSQL, Mailpit, [AD 식별자를 채우는 Grouper 워커](ad-identity.md), Keycloak, 데모 로그인 제공자 |
| `./start.sh ad` | `core`와 [Samba AD 계정·그룹](domain.md) |
| `./start.sh core` | Toolbox, 오류 처리 확장, Envoy Gateway, HTTPbun |
| `./start.sh toolbox` | [Toolbox](toolbox.md)만 시작합니다. 다른 묶음과 함께 지정할 수 없습니다. |
| `./start.sh dashboards` | `sso`와 Headlamp, OpenTelemetry Collector, Aspire |
| `./start.sh limits` | `core`와 Valkey, 요청 제한 서비스(RLS), 모의 메트릭 서버, 부하 실험용 `tests` Pod |
| `./start.sh gateway-tests` | [게이트웨이 테스트](gateway.md)에 필요한 `dashboards`와 `limits`를 함께 실행합니다. |
| `./start.sh vaultwarden` | `grouper`와 [Vaultwarden](../vaultwarden/README.md) |
| `./start.sh openbao` | `grouper`와 [OpenBao](../vault/README.md) |
| `./start.sh rabbitmq` | `grouper`와 같은 묶음입니다. [RabbitMQ 관리 화면](../rabbitmq/README.md)에서 알림 큐를 확인합니다. |
| `./start.sh knative` | `grouper`에 [Knative Serving과 멤버십 이벤트 실습](../knative/README.md), OpenTelemetry Collector, Aspire를 추가합니다. |
| `./start.sh all` | 위 서비스를 모두 시작합니다. [통합 테스트](testing.md)는 별도로 실행합니다. |

처음에는 Pod가 Secret이나 ConfigMap을 기다릴 수 있습니다. 카탈로그를 만든 뒤 PostgreSQL과 AD가 각각 준비되는 대로 Flux가 초기화 Job을 실행합니다. SCIM API와 관리 화면은 이번 실행에서 DB 계정을 만든 뒤 배포합니다. 관리 화면은 [Keycloak 초기화 Job](../keycloak/README.md#적용과-확인)이 `world`의 OIDC 발급자를 확인할 때까지 기다립니다.

한 묶음에서 다른 묶음으로 바꿔도 앞서 띄운 서비스는 계속 실행됩니다. 예를 들어 `gateway-tests`를 마치고 `scim`을 점검할 때는 다음 순서로 공통 서비스만 남겨 둘 수 있습니다.

```sh
./stop.sh limits
./stop.sh dashboards
./start.sh scim
```

### 종료와 재시작

- `./stop.sh`는 Flux에서 앱과 해당 Helm 릴리스를 정리한 뒤 kind 노드를 중지합니다. 노드 컨테이너와 CA, PVC를 유지하므로 `./start.sh backstage`로 기존 데이터를 다시 사용할 수 있습니다.
- `./start.sh backstage` 다음에 `./start.sh rabbitmq`를 실행해도 포털 알림은 계속 전달됩니다. `./stop.sh backstage`는 포털과 포털 알림용 Knative 소스를 중지하고 Slack 알림과 RabbitMQ 큐는 유지합니다.
- `./start.sh rabbitmq` 뒤에 `./start.sh sso`를 실행해도 Grouper 워커는 기존 Slack 구독에 이벤트를 계속 발행합니다. `knative`나 `all`에서 시작한 멤버십 구독도 유지됩니다. `./stop.sh grouper`는 워커와 릴레이, 세 구독을 함께 중지합니다.
- `./stop.sh dashboards`는 Headlamp, Aspire, OpenTelemetry Collector와 Target Allocator를 중지합니다. `./stop.sh limits`는 요청 제한 서비스를 중지하고 메트릭 API와 실험용 Pod를 정리합니다. `./stop.sh vaultwarden`과 `./stop.sh openbao`는 각 금고 서버를 중지합니다.
- `./stop.sh extras`는 기본 서비스 외의 앱과 알림 구독을 중지합니다. 이미 설치한 RabbitMQ 브로커와 큐, RabbitMQ·Knative 운영자와 컨트롤러는 그대로 남아 CPU와 메모리를 계속 사용합니다. 노드 자원까지 회수하려면 `./stop.sh`를 실행하세요.
- **`kind delete cluster`로 클러스터를 삭제하거나 중지된 노드 컨테이너를 정리하면 데이터가 사라집니다.** `docker system prune`을 실행할 때도 주의하세요.

### 업데이트 전 백업

업데이트 전에 [실습 상태 비교와 오프라인 백업](poc-infra.md#백업과-별도-프로젝트-복원)을 확인합니다. 노드에는 API 서버의 인증 정보와 실습 계정, 인증서가 들어 있습니다.

## 시작 로그로 원인 찾기

```sh
./poc kubectl get nodes
./poc kubectl get pods -A -o wide
./poc kubectl get events -A --sort-by=.lastTimestamp
```

| 멈춘 단계 | 확인할 곳 |
| --- | --- |
| `[node]` · `[pull]` · `[build]` | 시작 로그에서 `[kind] Using`을 찾은 뒤 `docker ps -a` 또는 `podman ps -a`로 노드 상태를 확인합니다. [이미지와 디스크 사용량](poc-infra.md#빌드가-느리거나-공간이-부족할-때)도 살펴보세요. |
| `[init]` | Toolbox 상태와 CRD 설치 결과, API 권한과 포털 정책을 확인합니다. `cluster` 모드로 처음 실행할 때는 미리 게시한 카탈로그가 필요합니다. |
| `[flux]` | `./poc kubectl get gitrepositories,artifactgenerators,kustomizations,helmreleases -A` 출력에서 대기 중인 컴포넌트와 의존성을 찾습니다. |
| `[data]` · `[ad]` | `./poc kubectl -n toolbox get jobs`로 `init-database-…`와 `init-directory-…`의 완료 여부를 확인합니다. 실패한 Job은 아래 명령으로 로그를 확인하세요. `[ad]`에서 멈추면 AD Pod의 로그와 Keycloak 키탭 생성 결과도 살펴보세요. |
| `[identity]` | [예약된 AD 식별자 작업](ad-identity.md#실행-결과와-조치)을 확인하고 `./poc kubectl -n grouper logs deploy/grouper-worker --tail=60`으로 워커 로그를 조회합니다. |
| `[sso]` | `./poc exec toolbox poc-runtime verify-issuers`로 두 호스트의 발급자 주소를 점검합니다. |
| `[grouper]` · `[seed]` · `[worker]` | `./poc kubectl -n grouper get jobs`에서 `init-grouper-…`를 찾습니다. 워커가 이미 실행 중이면 웹과 워커의 로그도 확인합니다. [권한 정책](workflows.md) 검증에 실패하면 기존 카탈로그가 유지됩니다. |
| `[access]` | `directoryGroups` 작업이 이번 실행에서 끝났는지 [Grouper 작업 기록](ad-identity.md#실행-결과와-조치)을 확인합니다. |
| `[backstage]` | [포털 로그와 그룹 API 응답](#backstage가-열리지-않을-때)을 확인합니다. |

실패한 Job의 네임스페이스와 전체 이름을 사용하세요. 예를 들어 `toolbox`에서 `init-database-…`가 실패했다면 다음 명령의 `JOB_NAME`을 `get jobs`에 나온 이름으로 바꿉니다.

```sh
./poc kubectl -n toolbox logs job/JOB_NAME --tail=80
```

### Podman에서 프로세스를 만들 수 없을 때

kind 노드 안의 모든 Pod와 스레드는 Podman의 PID 한도를 공유합니다. 기본 한도 2,048개에 도달하면 Samba의 `failure in tfork`, runc의 `Resource temporarily unavailable`, Go의 `newosproc` 오류가 발생할 수 있습니다. 기동할 때 이 프로젝트의 노드에만 [`podman update --pids-limit`](https://docs.podman.io/en/latest/markdown/podman-update.1.html)을 적용해 한도를 8,192개로 올립니다. 이미 더 큰 값이나 무제한으로 설정했다면 그대로 유지합니다.

```sh
node=$(./poc kubectl get node -o jsonpath='{.items[0].metadata.name}')
podman exec "$node" sh -c 'cd /sys/fs/cgroup && cat pids.current pids.max pids.events'
```

현재 사용량, 상한, 한도에 도달한 횟수가 차례로 출력됩니다. 상한을 높인 뒤에도 누계는 남으므로 오류가 날 때 `max` 값이 늘어나는지 확인하세요.

### Backstage가 열리지 않을 때

```sh
./poc kubectl -n portal logs deploy/backstage --tail=80
./poc exec toolbox poc-runtime wait-backstage
./poc exec toolbox poc-runtime wait-grouper
```

첫 명령으로 Backstage 로그를 열어 DB 연결이나 플러그인 초기화에 실패한 기록이 있는지 살펴봅니다. [업무 도구 목록](poc-infra.md#업무-도구-목록이-늦게-열릴-때)과 [로그인 경로](oidc.md)도 각각 확인합니다.

### 설정 파일을 찾지 못할 때

컴포넌트별 `kustomization.yaml`의 `configMapGenerator`에 해당 파일이 등록됐는지 확인한 뒤 같은 서비스 묶음을 다시 시작합니다. 파일을 마운트한 경로는 `./poc exec toolbox ls -l /run/configmaps/postgres/grouper/init.sql` 같은 명령으로 점검합니다. `.local/`이나 인증 정보를 내보내기 목록에 추가하지 마세요.

### 브라우저가 주소를 찾지 못할 때

`*.localhost`가 루프백으로 해석되지 않으면 브라우저를 실행한 컴퓨터에서 hosts 파일을 열고 필요한 이름을 추가하세요. `127.0.0.1`은 그 컴퓨터를 가리킵니다.

```text
127.0.0.1 backstage.poc.localhost grouper.poc.localhost sso.poc.localhost sso-admin.poc.localhost
127.0.0.1 vpn.poc.localhost reporting.poc.localhost data-research.poc.localhost
127.0.0.1 scim.poc.localhost mail.poc.localhost headlamp.poc.localhost aspire.poc.localhost
127.0.0.1 httpbun.poc.localhost load.poc.localhost app.poc.localhost
127.0.0.1 rabbitmq.poc.localhost openbao.poc.localhost vaultwarden.poc.localhost
```

TLS 경고가 보이면 해당 환경의 최신 공개 CA를 가져왔는지 확인하세요. cert-manager의 [발급 상태와 자동 갱신 시각](poc-infra.md#인증서와-키-갱신)도 확인합니다.

## 설정을 바꾼 뒤 반영하기

- [워크로드 정의](../k8s/README.md)나 [공개 설정](../scripts/export_config.py)을 바꿨다면 같은 묶음으로 `./start.sh`를 다시 실행하세요. 실행기가 로컬 Git에 새 설정을 게시하면 Flux가 배포합니다. 이미지 입력이 그대로면 기존 이미지를 다시 씁니다.
- [시스템 목록과 권한 정책](workflows.md)은 기본적으로 파일에서 읽습니다. 클러스터의 리소스를 직접 관리하면 `PORTAL_CATALOG_SOURCE=cluster ./start.sh backstage`를 사용하세요.
- 이미지에 포함된 소스를 바꿨다면 [프로젝트 이미지 갱신](../k8s/README.md#프로젝트-이미지-갱신)을 참고하세요. PC에서 직접 빌드하려면 Docker Buildx를 설치한 뒤 `POC_IMAGES=local ./start.sh backstage`를 실행합니다.
- 클러스터를 만들 때만 [kind 설정](../k8s/kind.yaml)에 지정한 노드 이미지, 마운트, 포트와 kubeadm 설정이 적용됩니다. 기존 환경을 보존하려면 해당 환경을 중지한 뒤 새 디렉터리에서 시작하세요.

## Keycloak 로그인과 접근 정책

[Keycloak 라우트](../gateway/config/identity/keycloak.yml)는 직원용 호스트 `sso.poc.localhost`와 관리자용 호스트 `sso-admin.poc.localhost`를 구분합니다. 직원이 사용하는 `world`의 발급자 주소는 브라우저와 컨테이너에서 모두 `https://sso.poc.localhost:8443/realms/world`입니다. `master` 로그인과 `/admin`은 관리자 호스트로 연결합니다.

- **데모 로그인**은 [계정 선택 화면](../mock-idp/mounts/accounts.html)에서 시작합니다. [데모 IdP](../keycloak/mounts/realms/world/identity-providers.yaml)는 첫 로그인 때 `trusted-idp-first-login` 흐름으로 AD 계정을 연결합니다. 이후에는 같은 공급자의 `sub`로 해당 계정을 찾습니다. 토큰 교환과 서명 키 조회 경로는 내부 리스너에 있습니다.
- **암호 로그인**은 [읽기 전용 AD 연결](../keycloak/mounts/realms/world/federation.yaml)을 사용합니다. Keycloak은 서버 인증서를 검증한 뒤 LDAPS로 사용자를 조회하고 Samba KDC는 암호를 검증합니다. 사용자의 이메일 접미사와 Kerberos realm이 다르므로 `sAMAccountName@DIRECTORY.POC.TEST`를 사용합니다. AD 설정을 두 번 적용하는 이유와 클라이언트별 권한은 [Keycloak 설정 안내](../keycloak/README.md)에서 확인할 수 있습니다.
- **앱별 권한**은 [`/ldap` 아래의 그룹과 역할](../keycloak/mounts/realms/world/groups.yaml)로 정합니다. Grouper는 Keycloak UserInfo의 [`sub`](../keycloak/immutable-id.md)로 AD 사용자를 찾습니다. Backstage는 로그인한 계정을 카탈로그의 사용자와 연결할 때 AD에서 확인한 이메일 주소를 사용합니다. Keycloak 그룹을 로컬에서만 관리하려면 `/ldap` 바깥에 만드세요.
- **이벤트와 메일**은 [master](../keycloak/mounts/realms/master/realm.yaml)와 [world](../keycloak/mounts/realms/world/realm.yaml)의 정책을 따릅니다. 사용자·관리자 이벤트는 30일간 보존합니다. 변경 내용은 **Events → Admin events**에서, 계정 메일과 결재 메일은 [Mailpit](https://mail.poc.localhost:8443/)에서 확인하세요.

시작할 때마다 `keycloak-config-cli`가 두 realm에 YAML 설정을 적용합니다. 콘솔에서 관리 대상 값을 바꿔도 다음 실행 때 되돌아갈 수 있습니다. 아래 명령은 현재 Pod에 마운트된 설정을 바로 적용할 때 사용합니다.

```sh
./poc exec keycloak bash /run/configmaps/keycloak/reconcile.sh
./poc exec toolbox poc-runtime verify-issuers
```

[External Secrets Operator](../external-secrets/config/generators.yaml)가 Grouper용 OIDC 클라이언트 암호를 발급합니다. Flux는 이 값을 [Keycloak의 파일 Vault](../keycloak/config/vault.yaml)와 [Grouper의 Secret](../grouper/config/credentials.yaml)에 넣습니다. Grouper는 `/run/secrets/grouper-oidc`에서 암호를 읽습니다.

Keycloak과 Grouper는 `mailpit.mailpit.svc.cluster.local:1025`에 TLS로 연결하고 각각 `svc_keycloak`과 `svc_grouper`로 인증합니다. 두 앱은 `gateway` 신뢰 번들로 [Mailpit의 SMTP 인증서](../mailpit/config/certificate.yaml)를 검증합니다. [서버 인증서가 갱신되면](poc-infra.md#인증서와-키-갱신) Mailpit만 재시작하면 됩니다.

## Grouper 접속 설정

`grouper-web`은 `ui-ws`로 화면과 REST API를 제공하고 `grouper-worker`는 `daemon`으로 예약 작업을 실행합니다. 두 서비스는 [하나의 이미지](../grouper/image/Dockerfile)와 [배포별 설정](../grouper/mounts/connections/)을 공유합니다. 같은 키를 여러 곳에 정의했다면 설정의 우선순위는 Grouper DB, 마운트한 설정, [이미지 기본값](../grouper/image/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/) 순입니다.

| 바꾸려는 값 | 함께 확인할 설정 |
| --- | --- |
| UI 주소와 발급자 | `GROUPER_UI_URL`과 [공통 설정의 `OIDC_ISSUER`](../k8s/config/endpoints.yaml) 끝에는 슬래시를 붙이지 않습니다. Keycloak의 [리다이렉트 URI](../keycloak/mounts/realms/world/clients/grouper.yaml)와 [HTTPRoute](../gateway/config/routes/grouper.yml)도 이에 맞춥니다. |
| API 접근 | 로그인 클라이언트 ID인 `OIDC_CLIENT_ID`는 API에서 audience를 검사할 때도 사용합니다. 허용할 호출자는 [grouper.properties](../grouper/mounts/connections/grouper.properties)의 `wsAccessTokenAllowedClientIds`에서 정합니다. |
| AD 서버와 계정 | `POC_GROUPER_LDAP_URL`의 기본값은 `ldaps://dc.directory.poc.test:636`입니다. 인증서에 포함된 호스트명을 확인하고 `POC_GROUPER_LDAP_BIND_USER`에 전체 UPN 또는 DN을 지정했는지 살핍니다. |
| 사용자·그룹 검색 | `AD_DOMAIN`은 Samba의 `REALM`과 같은 값입니다. [사용자 OU](../grouper/mounts/connections/subject.properties)와 [그룹 OU](../grouper/mounts/connections/ad.properties)는 `$$deployment.ad.baseDn$$`과 LDAP 연결 `ad`를 공유합니다. 검색 범위를 바꾸면 [Keycloak의 LDAP 설정](../keycloak/mounts/realms/world/federation.yaml)과 [속성 위임](ad-delegation.md)도 함께 확인합니다. |

## PostgreSQL과 연결 풀

PostgreSQL 17 인스턴스 하나에 서비스별 DB와 역할을 만듭니다. 새 DB는 UTF-8 인코딩, `LC_CTYPE=C.UTF-8`, `LC_COLLATE=C`를 사용합니다. 기존 DB는 생성할 때 지정한 로캘을 유지합니다.

- PostgreSQL 공식 이미지는 **데이터 디렉터리가 비어 있을 때만** [`init-toolbox.sql`](../postgres/mounts/init-toolbox.sql)을 실행합니다. `svc_toolbox`는 DB와 역할을 만들 수 있습니다. 직접 만든 역할의 권한을 상속받으며 해당 역할로 전환할 수도 있습니다. 슈퍼유저 권한은 없습니다.
- [DB 초기화 Job](../postgres/config/init-database.yaml)은 `toolbox` 네임스페이스에서 실행됩니다. `svc_toolbox`로 PostgreSQL에 접속해 `/sql/<서비스>/init.sql`을 실행하고 서비스별 역할과 DB, 스키마를 만듭니다. PostgreSQL Pod에는 `postgres`와 `svc_toolbox`의 암호만 전달합니다.
- SSO를 시작하면 [Grouper](../grouper/mounts/postgres/init.sql)와 [Keycloak](../keycloak/mounts/postgres/init.sql)의 DB를 만듭니다. Grouper 웹을 함께 실행하면 [SCIM 초기화](../scimsandbox/mounts/postgres/init.sql) 과정에서 새 스키마에 필요한 마이그레이션을 하나의 트랜잭션으로 실행합니다. 클라이언트별 스키마를 정할 때 JDBC는 `currentSchema`를, pgx는 `search_path`를 사용합니다.
- [Backstage SQL](../backstage/mounts/postgres/init.sql)이 별도 DB와 `svc_backstage`를 준비합니다. [백엔드 설정](../backstage/mounts/app-config.backend.yaml)은 플러그인별로 스키마를 나눕니다. [알림](backstage-configuration.md#저장-위치와-반영-시점)은 [알림 중계기](../knative/README.md)가 Backstage API로 보냅니다.
- Grouper, Keycloak, Backstage와 SCIM은 DB에 연결할 때 최대 2초까지 기다립니다. 초기화 Job의 `PGCONNECT_TIMEOUT`은 5초입니다. 유휴 연결은 55초를 기준으로 정리하지만 실제 정리 시점은 풀마다 다릅니다. Keycloak은 55초마다 유휴 연결을 검사합니다. SCIM 서버 0.2.4는 자체 풀의 유휴 시간이 30분으로 고정돼 있어 URL에 `idle_session_timeout=55s`를 지정합니다.

Grouper 웹과 워커는 JVM마다 연결 풀을 따로 만듭니다. 기본 설정에서 웹과 워커가 각각 아래 두 풀을 모두 쓰면 PostgreSQL 연결 수는 두 프로세스를 합쳐 최대 **68개**입니다. 별도로 실행한 GSH와 Keycloak, Backstage 등 다른 서비스의 연결은 따로 계산하세요.

| 용도 | 연결 풀 | JVM당 최대 연결 수 |
| --- | --- | ---: |
| Hibernate와 기본 DB 로더 | HikariCP 공유 · [`GROUPER_DATABASE_CONNECTION_POOL_SIZE`](../grouper/config/deployment-web.yaml) | 32 |
| 예산·좌석 원장 쓰기 | [`svc_license` 전용 HikariCP](../grouper/image/src/java/io/syscall/identity/grouper/GrouperDataSource.java) | 2 |

Grouper 7.10.1의 기본 로더는 c3p0에서 풀을 찾습니다. [로더 패치](../grouper/image/src/patches/loader-datasource.patch)를 적용하면 기본 로더가 Hibernate와 같은 풀을 씁니다. 패치를 빼면 기본 로더의 별도 풀도 연결 수에 포함해야 합니다.

이미지에서는 Java 21 클래스 파일을 읽을 수 있도록 Byte Buddy 1.12.18을 1.18.17로 교체합니다. 버전을 바꿨다면 Grouper 웹이 실행 중일 때 아래 명령을 실행하세요. 이 명령은 로더가 Hibernate의 풀에서 연결을 빌리고 반납하는지 확인합니다.

```sh
./poc exec grouper-web tee /tmp/grouper-pool.gsh <test/grouper-pool.gsh >/dev/null
./poc exec grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/grouper-pool.gsh
```

성공하면 `Verified shared Grouper HikariCP pool`이 출력됩니다. [통합 테스트](testing.md)와 [Kubernetes 전환 검토](kubernetes.md)에서 재시작과 배포 순서를 더 살펴볼 수 있습니다.
