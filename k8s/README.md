# Kubernetes 배포 원본

각 서비스의 `config/`에서 Kubernetes 매니페스트와 Helm values를 수정합니다. 예를 들어 [Backstage의 Service](../backstage/config/service.yaml)에서는 수신 포트를 바꾸고 [Deployment](../backstage/config/deployment.yaml)에서는 환경 변수와 마운트를 변경합니다. 서비스 이미지를 직접 만든다면 [Dockerfile과 빌드 소스](../backstage/image/)를 `image/`에 둡니다. 서비스가 실행 중에 읽는 [설정 파일](../backstage/mounts/)은 `mounts/`에 있습니다.

공통 설정과 버전은 이 디렉터리에 둡니다. 서비스를 선택하면 [배포 스크립트](../scripts/k8s/engine.py)가 해당 서비스의 파일을 읽어 [로컬 Git과 Flux](../flux/README.md)로 배포합니다. 매니페스트를 미리 생성할 필요가 없습니다. 운영 중에 배포가 멈췄다면 [Flux 상태 확인](../flux/README.md#상태와-정리)부터 살펴보세요.

## 설정 위치

| 변경할 내용 | 수정할 파일 |
| --- | --- |
| 로컬 kind 노드 이미지, 호스트 포트, API 서버 마운트 | [kind 설정](kind.yaml) |
| 네임스페이스 | 각 컴포넌트의 `config/000-namespace.yaml` |
| API 서버 인증 | [OIDC 설정](config/authentication.yaml) |
| 버전과 다이제스트 | [공식 차트와 CRD](upstream.yaml) · [프로젝트 이미지](images.lock.json) |
| 로컬 태그, 빌드 경로와 공유 이미지 | [빌드 목록](images.toml) |
| Envoy Gateway와 요청 제한 서버 | [컨트롤러 values](../gateway/config/controller/values.yml) · [RLS 추가 설정](../gateway/config/controller/values-limits.yml) |
| GatewayClass, EnvoyProxy와 진입점 | [기반 리소스](../gateway/config/infrastructure/system.yml) · [Service](../gateway/config/infrastructure/services.yml) · [Gateway](../gateway/config/routes/example-gateway.yml) |
| 라우팅과 정책 | [라우트](../gateway/config/routes/) · [로그인](../gateway/config/identity/) · [요청 제한](../gateway/config/limits/) · [관측](../gateway/config/observability/) |
| 오류 응답 | [GatewayErrorPolicy CRD](../gateway/config/crds/) · [정책](../gateway/config/errors/) · [Lua 필터](../gateway/mounts/errors.lua) |
| Headlamp | [Helm values](../headlamp/config/values.yaml) · [사용자별 권한](../headlamp/config/access.yaml) |
| Flux 배포와 초기화 순서 | [배포 절차](../flux/README.md) · [컴포넌트 의존성](../flux/sync/) · [공통 HelmRelease 설정](../flux/config/helm-release.yaml) |
| 관측 | [OpenTelemetry Collector](../otel-collector/config/values.yaml) · [Target Allocator](../otel-collector/config/target-allocator-values.yaml) · [Aspire](../aspire/config/service.yaml) |
| 인증서 | [cert-manager values](../cert-manager/config/values.yaml) · [실습용 CA](../cert-manager/config/ca.yaml) · [외부 HTTPS](../gateway/config/infrastructure/certificate.yml) · [모의 메트릭](../mock-metrics/config/certificate.yaml) · [Mailpit SMTP](../mailpit/config/certificate.yaml) · [AD CA](../ad/config/issuer.yaml)와 [LDAPS](../ad/config/certificate.yaml) |
| 공유 키와 OIDC 클라이언트 비밀값 | [External Secrets Operator values](../external-secrets/config/values.yaml) · [Password와 ExternalSecret](../external-secrets/config/generators.yaml) |
| 앱별 저장소 | [PVC 목록](#영속-데이터) · [AD](../ad/config/storage.yaml) · [PostgreSQL](../postgres/config/storage.yaml) · [Valkey](../valkey/config/storage.yaml) · [Toolbox](../toolbox/config/storage.yaml) |
| Valkey와 사용자별 ACL | [Valkey values](../valkey/config/values.yaml) |
| 포털의 앱 목록과 권한 | [CRD](../portal/config/crds/) · [Component](../portal/config/components.yaml) · [AccessPolicy](../portal/config/permissions.yaml) · [앱별 라우트 규칙](../portal/config/tool-routes.yaml) |
| 금고 | [Vaultwarden](../vaultwarden/README.md) · [OpenBao](../vault/README.md) |
| 알림과 이벤트 | [RabbitMQ](../rabbitmq/README.md) · [Knative](../knative/README.md) |
| 부하 실험 | [실험용 Deployment](../mock-metrics/config/origins.yaml) · [CPU 예산과 대기 조건](../flux/sync/metrics.yaml) · [집계 API](../mock-metrics/config/api.yaml) · [모의 메트릭 서버](../mock-metrics/config/deployment.yaml) |

## 접근 권한

**다음 두 `cluster-admin` 바인딩은 개인 실습용입니다.** 공유 클러스터에서는 두 바인딩을 제외하고 초기화 Job과 운영자의 권한을 따로 정하세요.

- [`poc-toolbox`](../toolbox/config/access.yaml)는 `toolbox` 네임스페이스의 `toolbox` 서비스 계정에 적용됩니다.
- [`poc-headlamp-admin`](../headlamp/config/access.yaml)은 `admin@example.org`로 로그인한 사용자(`idp:admin`)에게 적용됩니다. Headlamp의 서비스 계정에는 관리자 권한이 없습니다.

[공식 차트](#crd와-helm-릴리스)를 설치하면 Envoy Gateway에 기본 권한이 부여됩니다. [Gateway 추가 권한](../gateway/config/infrastructure/access.yml)은 오류 정책 CRD에만 사용합니다. 나머지 권한은 [오류 확장 서버](../eg-extension/config/access.yaml), [Toolbox](../toolbox/config/access.yaml), [Headlamp 사용자](../headlamp/config/access.yaml), [CPU 수집기](../mock-metrics/config/access.yaml)별로 확인할 수 있습니다.

## 서비스 선택과 포트

[HTTPRoute](../gateway/config/routes/)와 라우트 정책은 `poc-gateway`에 둡니다. 각 백엔드의 `config/reference-grant.yaml`에서 라우트가 참조할 수 있는 Service를 지정합니다. [HTTPbun의 공통 한도](../httpbun/config/traffic-policy.yaml)는 Service를 직접 가리키므로 `httpbun`에 둡니다. 이 정책을 라우트별로 나누면 여러 라우트의 동시 요청을 합쳐 총 64개로 제한할 수 없습니다.

- 앱은 `app.kubernetes.io/name`으로 선택합니다. Grouper는 [웹과 WS](../grouper/config/deployment-web.yaml)에 `app.kubernetes.io/component: ws`, [백그라운드 작업](../grouper/config/deployment-worker.yaml)에 `daemon`을 지정합니다. [Service](../grouper/config/service.yaml)는 `ws`만 선택합니다.
- 실행기가 직접 정리할 리소스에는 `app.kubernetes.io/part-of: infra-poc`를 붙입니다. Helm이나 Envoy Gateway가 리소스를 관리하면 각 도구가 지정한 레이블을 유지합니다.
- 웹 Service의 기본 포트는 HTTP가 TCP 80(`http`), HTTPS가 TCP 443(`https`)입니다. 일반 사용자가 Pod에서 낮은 번호의 포트를 직접 열어야 할 때는 `net.ipv4.ip_unprivileged_port_start`로 허용할 포트의 하한을 정합니다. 차트에서 내부 포트를 고정한 경우에는 Service의 `targetPort`로 해당 포트에 연결합니다.
- [Gateway](../gateway/config/infrastructure/services.yml)는 TCP 443을 `https`, UDP 443을 `quic`으로 구분합니다. [AD](../ad/config/service.yaml)는 CoreDNS처럼 UDP 53에 `dns`, TCP 53에 `dns-tcp`를 씁니다. 88번 포트는 UDP면 `kerberos-udp`, TCP면 `kerberos-tcp`입니다.

## Pod 교체 방식

기본값은 `RollingUpdate`입니다. 일반적으로 Service는 준비된 Pod에만 트래픽을 보냅니다. `publishNotReadyAddresses: true`를 지정한 Service는 준비가 끝나기 전에도 Pod 주소를 게시합니다.

아래 Deployment는 `Recreate`를 지정해 기존 Pod가 종료된 뒤 새 Pod를 띄웁니다.

| 대상 | 동시에 실행하지 않는 이유 |
| --- | --- |
| 오류 확장 서버, RLS | 각각 `/eg-extension/server.sock`, `/metrics/rls.sock`을 열기 전에 기존 소켓을 지웁니다. |
| Envoy Gateway 컨트롤러 | 리더 선출을 껐으므로 컨트롤러가 둘이면 같은 리소스를 동시에 갱신할 수 있습니다. |
| Keycloak | `KC_CACHE=local`이므로 로그인 도중 다른 Pod로 연결되면 진행 상태를 공유하지 못합니다. |
| Grouper 워커 | [디렉터리 초기화](../grouper/mounts/connections/directory-loader.properties)가 끝나면 모든 예약 작업을 실행하는 워커로 교체합니다. 이때 두 워커가 동시에 실행되지 않도록 합니다. |
| [Vaultwarden](../vaultwarden/config/deployment.yaml) | 한 인스턴스만 첨부 파일과 서버 서명 키가 든 `/data`에 씁니다. |
| [부하 실험용 서버](../mock-metrics/config/origins.yaml) | `origin-a`와 `origin-b`마다 Pod 하나를 기준으로 CPU 사용량을 계산합니다. |

Valkey는 공식 차트의 단일 노드 기본값을 따릅니다.

## 기동할 때 정해지는 값

- [실행기](../scripts/k8s/manifests.py)가 Service의 `poc.localhost/host-aliases`와 실제 ClusterIP로 Pod의 `hostAliases`를 설정합니다. 공통 [서비스 주소](config/endpoints.yaml)는 해당 주소를 참조하는 컴포넌트의 Flux `postBuild.substitute`에만 전달합니다. Secret 값은 클러스터 안에서 치환합니다.
- [컴포넌트별 `configMapGenerator`](../backstage/kustomization.yaml)로 공개 파일을 묶습니다. 예를 들어 [Backstage](../backstage/config/deployment.yaml)의 `backstage-config`는 저장소의 파일로 만들고 `backstage-catalog`는 승인된 카탈로그로 만듭니다. `backstage-oidc`는 Secret으로 마운트합니다. 참조하는 ConfigMap이나 Secret의 `resourceVersion`이 바뀌면 실행기가 Pod 템플릿에 새 버전을 기록합니다.
- `./start.sh`는 배포 전에 선택한 묶음의 앱 이미지를 노드의 `crictl`로 최대 4개씩 내려받습니다. 이미지 다이제스트가 이미 노드에 있으면 건너뜁니다. 여러 앱이 공유하는 이미지도 한 번만 받습니다. 차트와 오퍼레이터가 지정한 이미지는 [kind](kind.yaml)와 [K3s](../scripts/k3s/20-image-pulls.conf)의 kubelet이 받습니다.
- 워크로드를 배포하기 전에 각 컴포넌트의 `config/000-namespace.yaml`로 네임스페이스를 준비합니다. Backstage는 `portal`, PostgreSQL은 `poc-datastore`에 두고 Valkey는 Gateway와 함께 `poc-gateway`에 둡니다. 오류 확장 서버의 빌드 이름은 `eg-extension`이고 배포 이름은 `envoygateway-system`의 `custom-extension`입니다.
- Pod가 신뢰할 CA 인증서는 `ca-trust` 볼륨에서 읽습니다. Gateway에 접속하는 앱에는 실습용 Gateway CA를, AD에 LDAPS로 직접 접속하는 앱에는 AD CA도 제공합니다.
- `scimsandbox`의 `scim` Service는 `scim-server-impl-go`로, `scim-ui` Service는 `scim-server-ui-spring`으로 연결됩니다. [ReferenceGrant](../scimsandbox/config/reference-grant.yaml) 하나로 `poc-gateway`의 HTTPRoute가 두 Service를 참조할 수 있도록 허용합니다.
- `observability`의 [Collector](../otel-collector/config/values.yaml)는 공식 Helm 차트의 Deployment 모드로 실행됩니다. OTLP에 Pod 메타데이터를 붙이고 [`aspire-otlp`](../aspire/config/service.yaml)로 전송합니다. [Target Allocator](../otel-collector/config/target-allocator-values.yaml)가 `PodMonitor`에서 Prometheus 수집 대상을 할당합니다. Keycloak은 관측 프로필에서 트레이스와 `INFO` 이상 로그를 OTLP로 전송합니다. Envoy의 정적 리소스 `GET`·`HEAD` 성공 로그(`200`, `304`)는 Collector에서 제외합니다.
- Envoy Gateway가 Gateway와 EnvoyProxy를 읽어 프록시를 배포합니다. 요청 제한을 켜면 RLS도 배포합니다. cert-manager와 Envoy Gateway가 발급한 인증서와 개인 키는 클러스터의 Secret에 저장됩니다. Pod에는 [ClusterTrustBundle](../docs/poc-infra.md#인증서와-키-갱신)로 필요한 공개 CA를 배포합니다. 호스트에는 HTTPS 검증에 필요한 공개 CA 인증서만 복사합니다.
- 고정 HTTPRoute는 [Gateway 설정](../gateway/config/)에 있습니다. [포털 동기화](../bootstrap/sync_access.py)는 Gateway가 로그인을 처리하는 앱마다 로그인 경로와 로그아웃 후 안내 페이지를 등록합니다. [라우트 생성 코드](../bootstrap/tool_routes.py)는 SCIM 워크스페이스 경로를 하나의 HTTPRoute로 묶습니다. 생성한 라우트와 정책은 배포 전에 Kubernetes API로 검증합니다.

## Samba AD와 PostgreSQL

[Samba AD](../ad/config/statefulset.yaml)와 [PostgreSQL](../postgres/config/statefulset.yaml)은 각각 StatefulSet으로 실행합니다. Pod를 교체해도 `ad-0`은 `ad-config`, `ad-data`를, `postgres-0`은 `postgres-data`를 다시 마운트합니다. **두 StatefulSet 모두 복제본 수를 1로 유지하세요.** 복제본을 늘리거나 실행 중인 Pod를 강제로 삭제하면 두 Pod가 같은 데이터 파일을 열 수 있습니다.

헤드리스 Service인 `ad-pods`와 `postgres-pods`는 각 Pod에 DNS 이름을 부여합니다. 앱은 기존 `ad`와 `postgres` Service에 접속합니다. Samba가 도메인 컨트롤러를 계속 `DC`로 인식하도록 `hostnameOverride`를 `dc`로 설정해 컨테이너의 호스트 이름을 고정합니다.

이전 버전의 데이터를 보존하려면 [새 경로에 설치](../docs/setup.md#기존-실습-데이터를-보존하고-새-프로젝트로-시작하기)하세요. 기존 Deployment와 새 StatefulSet이 같은 데이터 볼륨을 열지 않도록 이전 환경을 먼저 중지합니다.

## 공유 키와 인증 정보

[External Secrets Operator](../external-secrets/config/values.yaml)는 `external-secrets`에 설치합니다. 컨트롤러는 모든 네임스페이스의 `ExternalSecret`을 감시합니다. `kube-system`을 포함한 모든 네임스페이스에서 Secret을 조회·생성·변경·삭제할 수 있습니다. ESO 3.0.0은 감시 범위에서 특정 네임스페이스만 제외하는 선택자를 지원하지 않습니다.

공유 키와 앱별 자격 증명의 생성기는 `external-secrets`에 둡니다. 컨트롤러를 설치하기 전에 [공식 CRD 묶음](upstream.yaml)에서 `ExternalSecret`, `Password`, `GeneratorState`를 설치합니다. AWS 계정이나 SecretStore는 필요하지 않습니다.

- [Password 생성기](../external-secrets/config/generators.yaml)는 12자 비밀번호와 별도의 32자 키를 생성합니다. `ExternalSecret/runtime-keys`는 `CreatedOnce`로 생성한 값을 유지합니다. AD·PostgreSQL 계정과 Grouper의 암호화 키가 이 값에 의존하므로 데이터와 함께 보존해야 합니다.
- [Flux](../flux/sync/application-secrets.yaml)가 앱별 `config/credentials.yaml`의 `Secret.data`에 필요한 항목만 채웁니다. ESO가 비밀번호를 Base64로 인코딩하므로 숫자로만 구성된 값도 문자열로 전달됩니다. Base64는 전송 형식이며 인코딩한 값도 비밀로 관리합니다.
- Keycloak과 Grouper에는 각자의 SMTP 암호를 주고 [Mailpit](../mailpit/config/credentials.yaml)에는 bcrypt 해시가 담긴 계정 파일만 전달합니다. Valkey는 [사용자별 암호와 권한](../docs/poc-infra.md#valkey-영속화)으로 ACL을 만듭니다.
- [승인한 클라이언트](../scripts/k8s/plan.py)마다 별도 ExternalSecret을 만듭니다. Gateway와 Vaultwarden의 OIDC 비밀값은 [명시적으로 갱신](../docs/poc-infra.md#인증서와-키-갱신)할 수 있습니다. OpenBao는 초기화 때 저장한 비밀값을 유지합니다. 공개 클라이언트인 RabbitMQ에는 비밀값을 발급하지 않습니다.
- [ScimConnection](../portal/config/scim-connections.yaml)에 지정한 [서비스별 토큰](../scimsandbox/config/external-secrets.yaml)은 [카탈로그 Job](../toolbox/config/init-catalog.yaml)이 읽습니다. Grouper에는 승인한 서비스의 토큰만 전달합니다. SCIM Sandbox에는 해시만 등록합니다.
- Gateway의 쿠키 HMAC 키와 내부 인증서는 Envoy Gateway가 관리합니다. Headlamp와 워크로드 인증에는 별도 클라이언트 비밀값을 두지 않습니다.

[실행기](../scripts/k8s/engine.py)는 배포할 때 Secret과 ConfigMap의 `resourceVersion`을 Pod 템플릿에 기록합니다. 환경 변수나 `subPath`로 읽는 값이 바뀌면 Pod를 교체합니다.

## DB 초기화

[PostgreSQL](../postgres/config/statefulset.yaml)은 빈 데이터 디렉터리를 초기화하면서 [Toolbox용 DB 계정](../postgres/mounts/init-toolbox.sql)을 만듭니다. Flux는 `toolbox` 네임스페이스에 [DB 초기화 Job](../postgres/config/init-database.yaml)을 배포합니다. 이 Job은 `svc_toolbox`로 접속해 선택한 앱의 SQL을 실행합니다. 앱 SQL만 변경하면 PostgreSQL Pod는 교체되지 않습니다.

| 원본 | Toolbox 네임스페이스의 ConfigMap |
| --- | --- |
| [Grouper와 좌석 원장](../grouper/mounts/postgres/) | `grouper-sql` |
| [Keycloak](../keycloak/mounts/postgres/) | `keycloak-sql` |
| [SCIM과 UI](../scimsandbox/mounts/postgres/) | `scim-sql` |
| [Backstage](../backstage/mounts/postgres/) | `backstage-sql` |
| [Vaultwarden](../vaultwarden/mounts/postgres/) | `vaultwarden-sql` |

## 영속 데이터

새 클러스터에서 `./poc kubectl get storageclass`로 기본 StorageClass와 동적 프로비저닝 지원 여부를 확인하세요. 아래 앱은 `ReadWriteOnce` PVC를 씁니다. 실행기는 선택한 앱의 `config/storage.yaml`에서 필요한 PVC를 읽습니다. OpenBao의 PVC는 공식 차트가, RabbitMQ의 PVC는 Cluster Operator가 구성한 StatefulSet을 통해 만듭니다.

| 네임스페이스 | PVC | 요청 크기 | 컨테이너 경로 |
| --- | --- | ---: | --- |
| `ad` | `ad-config` | 16 MiB | `/etc/samba` |
| `ad` | `ad-data` | 512 MiB | `/var/lib/samba` |
| `poc-datastore` | `postgres-data` | 2 GiB | `/var/lib/postgresql/data` |
| `poc-gateway` | `valkey-data` | 256 MiB | `/data` |
| `toolbox` | `toolbox-home` | 1 GiB | `/home` |
| `toolbox` | `toolbox-state` | 128 MiB | `/var/lib/poc` |
| `vaultwarden` | `vaultwarden-data` | 1 GiB | `/data` |
| `vault` | [`data-vault-0`](../vault/config/values.yaml) | 1 GiB | `/openbao/data` |
| `rabbitmq` | [`persistence-rabbitmq-server-0`](../rabbitmq/config/cluster.yaml) | 4 GiB | `/var/lib/rabbitmq/mnesia` |

Samba에는 POSIX ACL을 지원하는 스토리지가 필요합니다. PostgreSQL은 파일시스템 루트에 `lost+found`가 있어도 초기화할 수 있도록 `pgdata/`를 사용합니다. [Valkey](../valkey/config/values.yaml)는 `existingClaim`으로 기존 PVC를 마운트합니다. Helm 릴리스를 제거해도 이 PVC는 유지됩니다.

[Flux의 Git 서버](../flux/config/git.yaml)는 별도 PVC `flux-system/git`을 `/repo`에 읽기 전용으로 마운트합니다. `flux-git` PV는 노드의 `/opt/poc/infra.git`을 직접 참조합니다. `ReadOnlyMany`로 선언한 1 GiB는 동적 프로비저너에서 할당받는 공간이 아닙니다.

백업할 때는 PostgreSQL과 [Vaultwarden의 파일](../vaultwarden/README.md)을 함께 보관하세요. [OpenBao](../vault/README.md)의 Raft 데이터를 복구하려면 원래 봉인 키도 있어야 합니다.

## 노드에 남은 경로

앱은 아래 두 경로를 `hostPath`로 직접 마운트합니다. 소켓을 여는 확장 서버와 RLS는 각각 `initContainer`에서 디렉터리의 소유자를 `10001:10001`로, 권한을 `0750`으로 설정합니다. 파일만 전달할 때는 ConfigMap이나 Secret을 씁니다. 예를 들어 AD가 키탭을 메모리 볼륨에 내보내면 [시작 스크립트](../start.sh)가 키탭을 표준 입력으로 전달해 `keycloak/keycloak-keytab` Secret에 저장합니다.

| 용도 | 경로 | 사용하는 워크로드 |
| --- | --- | --- |
| 확장 서버 유닉스 소켓 | `/var/lib/poc/eg-extension-socket` | Envoy Gateway 컨트롤러, 확장 서버 |
| 부하 실험의 실시간 상태 | `/var/lib/poc/metrics-data` | 모의 메트릭 서버, RLS, tests |

## CRD와 Helm 릴리스

`./poc up`을 실행하면 Flux가 의존성에 맞춰 CRD와 HelmRelease를 설치합니다. 컨트롤러만 시험할 때는 각 단계를 따로 실행할 수 있습니다.

```sh
./poc install flux
./poc install gateway-api-crds
./poc install envoy-gateway-crds
./poc install envoy-gateway
./poc install cert-manager-crds
./poc install cert-manager
./poc install external-secrets-crds
./poc install external-secrets
./poc helm list
```

- [고정한 원본](upstream.yaml)에서 Gateway API v1.7.1의 실험 채널 CRD 14개와 검증 정책 2개를 적용합니다. Envoy Gateway v1.10.1에서는 CRD 8개를 적용합니다. 각 명령은 해당 묶음의 CRD가 모두 `Established` 상태가 될 때까지 기다립니다.
- [gateway-helm](../gateway/config/controller/values.yml)은 `crds.enabled: false`로 설정하고 HelmRelease의 설치와 업그레이드에 `crds: Skip`을 지정합니다. 실습을 시작하면 오류 확장을 연결합니다. 부하 시험이 포함된 묶음에는 [RLS 설정](../gateway/config/controller/values-limits.yml)도 적용합니다.
- `./poc install cert-manager-crds`는 공식 릴리스 v1.22.0의 CRD 6개를 설치합니다. `./poc install cert-manager`는 [공식 Helm 차트](../cert-manager/config/values.yaml)를 설치하고 웹훅이 준비되면 [실습용 CA](../cert-manager/config/ca.yaml)를 만듭니다. EG만 단독으로 설치할 때는 두 단계를 생략할 수 있습니다.
- `./poc install external-secrets-crds`는 ESO v3.0.0 배포본에서 Password 생성기에 필요한 CRD 3개를 설치합니다. [컨트롤러](../external-secrets/config/values.yaml)를 설치할 때는 `./poc install external-secrets`를 실행합니다.
- `./poc up dashboards`는 [Headlamp 공식 차트](https://headlamp.dev/docs/latest/installation/in-cluster/#using-helm) 0.46.0을 설치합니다. Headlamp가 클러스터 안에서 Keycloak 주소를 찾을 수 있도록 [차트 설정](../headlamp/config/values.yaml)에 Gateway의 IP를 추가합니다. [같은 Kustomization](../flux/resources/headlamp.yaml)이 HelmRelease와 [HTTPRoute](../gateway/config/observability/headlamp.yml)를 함께 관리합니다. HTTPRoute는 Service의 80번 포트를 거쳐 Pod의 4466번 포트로 연결됩니다. 차트 설정이나 이 경로를 수정했다면 `./poc install headlamp`로 다시 적용합니다.
- `./start.sh limits`는 `poc-gateway`의 `valkey-users` Secret과 `valkey-data` PVC를 준비하고 [Valkey 차트 1.1.1](../valkey/config/values.yaml)을 배포합니다. [접근 권한](../docs/poc-infra.md#valkey-영속화)은 차트의 `auth.aclUsers`에서 설정합니다. 두 리소스가 이미 있을 때는 `./poc install valkey`로 설정을 다시 적용할 수 있습니다.
- `./poc helm list`는 모든 네임스페이스의 릴리스를 표시합니다. 개별 릴리스는 목록의 이름과 네임스페이스로 조회하세요. 예를 들어 `./poc helm status envoy-gateway -n envoygateway-system`을 실행합니다.

아래 명령으로 컨트롤러 메트릭을 수동으로 조회할 수 있습니다. 컨트롤러, Envoy와 RLS의 Pod 템플릿은 `prometheus.io/*` 어노테이션 없이 메트릭을 제공합니다. cert-manager는 [HelmRelease 후처리 패치](../cert-manager/config/post-renderers.yaml)로 수집 어노테이션을 제거하고 리스너를 유지합니다. 호스트의 19001 포트는 Envoy 관리용입니다.

```sh
./poc kubectl get --raw /api/v1/namespaces/envoygateway-system/services/envoy-gateway:19001/proxy/metrics
./poc kubectl get --raw /api/v1/namespaces/cert-manager/services/cert-manager:9402/proxy/metrics
```

## 프로젝트 이미지 갱신

[이미지 빌드 워크플로](../.github/workflows/build-image.yml)는 [빌드 입력](images.toml)이 바뀐 서비스만 빌드합니다. 수동으로 실행하면 8종을 모두 빌드합니다. Linux AMD64와 ARM64 러너에서 각각 만든 이미지를 하나의 OCI 인덱스로 묶어 `ghcr.io/<소유자>/<저장소>/<서비스>:<커밋>`으로 게시합니다. 예를 들어 `ghcr.io/hsw0/various-infra-poc/envoygateway-extension`은 Gateway 오류 응답을 처리하는 확장 서버입니다. Grouper 웹과 워커는 `grouper`를, Toolbox와 테스트 Pod는 `toolbox`를 함께 사용합니다.

배포할 때는 [잠금 파일](images.lock.json)에 적힌 인덱스 다이제스트로 노드에 맞는 이미지를 내려받습니다. 게시 후에는 워크플로가 두 아키텍처의 새 러너에서 각각 로그인 없이 이미지를 받을 수 있는지 확인합니다. 포크에서 처음 게시하면 패키지별 공개 범위를 확인하세요.

```sh
gh run list --workflow build-image.yml --branch "$(git branch --show-current)" --json databaseId,conclusion
./poc images "$RUN_ID"
git diff -- k8s/images.lock.json
./start.sh all
```

빌드가 성공하고 `k8s-images` 산출물이 남아 있는 실행을 고르세요. 목록에서 `databaseId`를 복사해 `RUN_ID`에 넣습니다. `./poc images`는 먼저 워크플로 결과와 소스 커밋을 조회합니다. 이어 GitHub CLI로 산출물을 받아 현재 체크아웃의 빌드 입력과 대조한 뒤 잠금 파일을 교체합니다. ZIP을 직접 받았다면 `./poc images "$RUN_ID" --archive k8s-images.zip`을 실행하세요. 이 명령은 ZIP 파일의 해시를 GitHub가 기록한 SHA-256 값과 대조합니다. 잠금 파일의 변경 내용을 검토한 뒤 커밋하세요. 액션 버전을 수정했다면 [공식 확장](https://gh.io/actions-lockfile)으로 `gh actions-lock`과 `gh actions-lock --verify`를 실행합니다.

Docker Buildx로 직접 빌드하려면 `POC_IMAGES=local ./start.sh backstage`처럼 서비스 묶음을 지정합니다. [kind 빌드 스크립트](../scripts/kind/build.py)는 노드의 CPU 아키텍처에 맞춰 빌드한 뒤 Buildx 출력을 노드의 이미지 저장소로 전달합니다. 해당 묶음의 로컬 이미지가 이미 있다면 `./poc build eg-extension`으로 바꾼 이미지만 다시 빌드하고 `POC_PREBUILT=1 ./start.sh backstage`로 재사용할 수 있습니다. 환경 변수를 생략하면 잠금 파일에 지정된 이미지를 사용합니다.

## 배포 결과 확인

저장소 루트에서 [로컬 kind 환경](../docs/setup.md#첫-실행)을 준비하고 필요한 묶음을 시작하세요. 다음 명령은 `core`를 포함한 묶음에서 Flux 동기화 상태와 Envoy Gateway의 실제 설정을 확인하는 예입니다.

```sh
./poc helm list
./poc helm get values envoy-gateway -n envoygateway-system
./poc helm get manifest envoy-gateway -n envoygateway-system
./poc kubectl get kustomizations,helmreleases -A
./poc kubectl -n external-secrets get externalsecrets
./poc kubectl get gateway,httproute,envoyproxy -A
./poc kubectl get deploy,statefulset,certificate -A
./poc kubectl get clustertrustbundles
./poc kubectl get pvc -A
```
