# 직원 포털을 다른 Kubernetes 클러스터로 옮길 때

로컬 PC에서 시작하려면 [설치 안내](setup.md)를 따르세요. 이 문서는 [로컬 매니페스트와 Helm values](../k8s/README.md)를 바탕으로 다른 클러스터에 배포할 때 무엇을 바꿔야 하는지 설명합니다.

`gateway/config/`에는 로컬 DNS와 포트 설정, 테스트용 정책이 들어 있습니다. 디렉터리 전체를 운영 클러스터에 적용하면 안 됩니다.

외부 디렉터리나 SaaS로 교체할 때는 [서비스별 API와 실습용 DB 접근 범위](integrations.md)를 확인하세요.

## 로컬 클러스터에서 확인할 항목

로컬 PC에서 `./start.sh`는 현재 저장소에 연결된 [kind 클러스터](../k8s/kind.yaml)를 사용합니다. 현재 kubectl 컨텍스트는 바꾸지 않습니다. 별도 Kubernetes 클러스터에 배포할 때는 아래 항목을 먼저 확인하세요.

- `ClusterTrustBundle` API를 지원하고 공개 인증서를 Pod의 볼륨에 투영할 수 있는지 확인합니다. [인증 설정](../k8s/config/authentication.yaml)에 지정한 Keycloak 발급자 주소와 CA를 API 서버에 등록하고 Keycloak에서 ServiceAccount 토큰 발급자의 JWKS에 접근할 수 있도록 설정해야 합니다.
- 로컬에서는 Flux가 컴포넌트별 `kustomization.yaml`에서 공개 설정을 ConfigMap으로 만듭니다. 앱별 `postBuild`에서 [GHCR 다이제스트](../k8s/images.lock.json) 또는 [로컬 빌드 태그](../k8s/images.toml)와 이미지 ID를 치환합니다. 앱별 Secret은 [External Secrets Operator(ESO)와 Flux](../flux/README.md#자격-증명과-초기화)가 준비합니다.
- 실습과 같은 키 발급 과정을 쓰려면 [External Secrets Operator의 CRD 세 개와 컨트롤러](../k8s/README.md#공유-키와-인증-정보)를 먼저 설치합니다. 실습용 ESO는 `kube-system`을 포함한 모든 네임스페이스의 Secret을 읽고 쓸 수 있습니다. 공유 클러스터에서는 감시 대상과 권한을 제한하세요. 기존 비밀 관리 시스템이 있다면 각 앱이 참조하는 Secret을 해당 앱의 네임스페이스에 만듭니다.
- `kubectl get storageclass`로 기본 StorageClass를 확인합니다. [앱별 PVC 목록](../k8s/README.md#영속-데이터)을 보고 용량과 보존 정책을 정합니다. Samba용 볼륨은 POSIX ACL을 지원해야 합니다.
- [노드 경로](../k8s/README.md#노드에-남은-경로)는 확장 소켓과 메트릭 실험의 실시간 공유 파일에만 씁니다. 노드가 여러 대라면 그 경로를 공유하는 Pod를 한 노드에 배치하세요.
- [진입점 Service](../gateway/config/infrastructure/services.yml)의 HTTPS NodePort는 TCP와 UDP를 함께 사용합니다. kind의 `extraPortMappings`를 쓴다면 TCP와 UDP 모두 노드의 30443번 포트와 호스트의 `127.0.0.1:8443`을 연결합니다.

아래 `kubectl` 명령은 **현재 컨텍스트가 가리키는 클러스터**에 접속합니다. 첫 줄에서 대상이 맞는지 확인하세요. 마지막 명령은 서버에서 네임스페이스 정의를 검사하고 저장하지 않습니다.

```sh
kubectl config current-context
kubectl api-resources --api-group=certificates.k8s.io
kubectl explain pod.spec.hostnameOverride
kubectl get storageclass
for manifest in */config/000-namespace.yaml; do
  kubectl apply --server-side --dry-run=server -f "$manifest"
done
```

## 먼저 정할 세 가지

| 검토 항목 | 로컬 구성 | 배포 전에 결정할 내용 |
| --- | --- | --- |
| 누가 로그인하나요 | Samba AD 명단과 데모 계정 선택 화면을 사용합니다. | 회사 디렉터리와 인증 제공자, 직원·외주·관리자별 접근 범위, 퇴사자의 권한 회수 절차를 정합니다. |
| 무엇을 승인하나요 | Backstage의 **업무 도구**에서 신청하고 Grouper가 결재와 멤버십을 관리합니다. | 도구별 담당자, 본인 승인 제한, 비용 한도와 좌석 반납 권한을 실제 조직에 맞춥니다. |
| 어디까지 반영하나요 | ChatGPT Enterprise, Figma, AWS IAM Identity Center와 Slack의 계정·그룹은 로컬 SCIM 디렉터리에서 확인합니다. Figma 좌석과 ChatGPT 월 예산은 사내 원장에서 관리합니다. | 실제 서비스의 계약과 지원 API, 그룹 매핑, 라이선스 과금 시점, 실패 시 처리 방법을 확인합니다. |

로컬에서 신청을 승인해도 실제 ChatGPT Enterprise·Figma 좌석이나 AWS 권한이 생기지는 않습니다. 운영 환경으로 옮기기 전에 **승인 기록**, **대상 그룹에 반영된 내역**, **최종 서비스에서 사용할 수 있는 권한**을 각각 어떻게 확인할지 정하세요.

## 카탈로그와 권한 정책을 옮길 때

1. [Component](../portal/config/crds/components.yaml), [AccessPolicy](../portal/config/crds/accesspolicies.yaml), [ScimConnection](../portal/config/crds/scimconnections.yaml) CRD를 설치합니다. [앱 목록](../portal/config/components.yaml), [신청 정책](../portal/config/permissions.yaml), [SCIM 연결](../portal/config/scim-connections.yaml)은 모두 `portal`에 둡니다. 네임스페이스 이름을 바꿀 때는 [조회 범위](../bootstrap/sync_access.py)와 [카탈로그 참조](../bootstrap/permissions.py)도 수정합니다. [앱 라우트](../portal/config/tool-routes.yaml)와 Gateway가 쓰는 OIDC 클라이언트 Secret은 `poc-gateway`에 둡니다.
2. [설정 출처](poc-infra.md#리소스-변경)를 정합니다. `PORTAL_CATALOG_SOURCE=cluster`를 지정하면 이미 저장된 리소스를 읽습니다. 이 옵션은 로컬 실행기가 접속할 Kubernetes 클러스터를 바꾸지 않습니다.
3. [설정 생성](../bootstrap/sync_access.py)을 배포 과정에 넣고 라우트와 앱별 로그인 설정이 함께 반영되는지 확인합니다. 이 코드는 시작할 때 한 번만 실행되므로 정책을 편집한 뒤 누가 언제 다시 적용할지 정합니다.

권한 정책을 바꾸면 승인자와 신청 대상도 바뀝니다. 포털에서 신청을 처리하는 사람과 클러스터에서 정책을 편집하는 사람을 구분해 권한을 부여합니다.

## 이미지와 배포 방식 선택

| 구성 요소 | 권장하는 전환 방법 |
| --- | --- |
| [Gateway](../gateway/config/infrastructure/system.yml) | 컨트롤러와 프록시에는 공식 이미지를 사용합니다. 외부에 공개할 때 Service 타입, 관리 포트 접근 범위와 [확장 소켓](../gateway/config/controller/values.yml)의 공유 방식을 결정합니다. |
| [Keycloak](../keycloak/image/Dockerfile) | 현재 앱별 로그인 정책을 유지하려면 이미지에 `keycloak-restrict-client-auth` 제공자를 포함하고 `signin` 역할을 검사하도록 설정합니다. 환경별 realm과 클라이언트 설정은 배포 단계에서 적용합니다. |
| [Grouper](../grouper/image/Dockerfile) | 웹(`ui-ws`)과 워커(`daemon`)에 같은 버전의 이미지를 사용합니다. 초기화 스크립트는 별도 Job으로 관리합니다. |
| [Backstage](../backstage/image/Dockerfile) | 화면과 플러그인을 함께 빌드합니다. 카탈로그와 사용자 데이터, 백엔드 설정은 배포할 환경에 맞게 설정합니다. |
| PostgreSQL | 관리형 DB를 쓰거나 표준 이미지에 영속 스토리지를 연결하는 방안을 검토합니다. 서비스별 역할과 스키마를 미리 만듭니다. |
| [RLS](../loadshed/)와 Valkey | 요청 제한이 필요한 경로에만 연결합니다. 표준 Valkey 이미지, Operator 또는 Helm 차트를 검토하고 환경에 맞는 TLS와 인증을 설정합니다. |
| [Toolbox](toolbox.md) | 필요할 때만 실행하는 점검용 Pod와 초기화 Job으로 역할을 나눕니다. SSH가 필요하면 호스트 키와 도메인 가입 정보를 인스턴스별로 보관합니다. |

## 배포 순서와 확인 기준

아래 표는 다른 클러스터에서 단계별로 확인할 기준입니다. 로컬에서는 [시작 스크립트](../start.sh)와 [Flux](../flux/README.md)가 준비된 작업부터 병렬로 실행합니다. 초기화 Job이 중간에 멈췄을 때 어느 단계부터 다시 실행할 수 있는지 확인하세요. 앱이 재시작될 때마다 예제 데이터가 다시 들어가지 않도록 합니다.

| 순서 | 준비할 작업 | 다음 단계로 넘어갈 기준 |
| --- | --- | --- |
| 1. 클러스터와 네트워크 | Gateway API와 Envoy Gateway CRD, [포털 CRD](#카탈로그와-권한-정책을-옮길-때), 컨트롤러, ServiceAccount와 RBAC를 준비합니다. | Gateway가 주소를 받고 테스트 호스트의 HTTPS 요청을 전달합니다. 카탈로그와 정책을 적용하고 다시 읽을 수 있습니다. |
| 2. 데이터와 디렉터리 | [Toolbox DB 계정](../postgres/mounts/init-toolbox.sql)과 [앱별 DB 초기화](setup.md#postgresql과-연결-풀)를 환경에 맞춰 준비하고 AD·메일 서버의 접속 정보와 CA를 배포합니다. | 서비스별 DB 연결, LDAPS 사용자 조회와 메일 발송이 각각 성공합니다. |
| 3. 로그인 | Keycloak의 [초기화 Job](../keycloak/config/init-realm.yaml)이 `world`를 만들고 [디렉터리와 클라이언트 설정](../keycloak/README.md)이 반영됐는지 확인합니다. | 브라우저와 Pod에서 확인한 `issuer`가 같습니다. 외주 인력도 Keycloak 개인 계정 화면에 로그인할 수 있습니다. |
| 4. 신청과 승인 | 초기 스키마와 [조직 로더](../grouper/mounts/scripts/bootstrap.gsh), 업무 정책을 준비하고 워커의 예약 작업을 확인합니다. 워커가 준비된 뒤 Grouper 웹을 시작합니다. | 직원은 Grouper에 접속할 수 있고 외주 인력은 403을 받습니다. 조직에 맞게 구성한 항목을 직원이 신청하고 다른 담당자가 승인하면 두 기록이 모두 남습니다. |
| 5. 직원 포털 | [Backstage DB 권한](../backstage/mounts/postgres/init.sql), 인증 클라이언트와 Grouper API 주소를 설정합니다. | 직원 계정으로 **업무 도구**를 열어 [재시작 직후 첫 조회](poc-infra.md#업무-도구-목록이-늦게-열릴-때)까지 확인합니다. 목록 조회 제한 시간은 75초입니다. 앞단 프록시의 제한 시간이 이보다 짧으면 조회가 도중에 끊길 수 있습니다. |
| 6. 외부 연동 | [SCIM](scim.md)과 [라이선스](licenses.md)의 대상을 전용 테스트 조직으로 한정해 추가·변경·회수를 검증합니다. | 같은 변경을 다시 처리해도 좌석이 중복 배정되지 않고 반납 결과가 실제 대상에 반영됩니다. |
| 7. 포털 알림 | [RabbitMQ](../rabbitmq/README.md)와 [Knative Eventing](../knative/README.md#포털-신청승인반려-알림), 중계기의 DB 접근 권한을 확인합니다. | 새 신청은 승인자에게, 승인·반려 결과는 신청자에게 도착합니다. 전송이 실패한 메시지는 실패 큐에서 찾을 수 있습니다. |

[직원 명단 등록 코드](../bootstrap/directory.py)와 [예제 데이터](../grouper/mounts/scripts/seed.gsh)는 실습 전용입니다. 별도 실습 클러스터에서 재현할 때는 다음 순서를 따릅니다.

1. [카탈로그 초기화 Job](../toolbox/config/init-catalog.yaml)과 Toolbox가 `/var/lib/poc`을 공유합니다. 여기에 명단 변경 이력과 앱별 AD 그룹을 조회할 때 쓰는 `kube/permissions.json`을 보관합니다.
2. 도메인 컨트롤러(DC)가 준비되면 [디렉터리 초기화 Job](../ad/config/init-directory.yaml)이 계정과 그룹을 만듭니다. [시작 스크립트](../start.sh)처럼 `poc-runtime application-groups`의 출력을 `PORTAL_GROUPS`로 DC에 전달합니다. 이어서 [그룹 권한 위임과 keytab 내보내기](../ad/mounts/service-access.sh)를 실행하고 [서비스 계정별 권한](domain.md#서비스-계정이-읽고-쓰는-정보)을 확인합니다.
3. [Grouper 초기화 Job](../scripts/k8s/plan.py)은 웹과 같은 이미지에서 GSH를 실행합니다. 기존 신청이 있거나 승인자가 바뀐 환경에서는 [정책 인계 절차](workflows.md)를 먼저 확인합니다.

## 라우팅과 이름 해석

- [HTTPRoute](../gateway/config/)의 호스트, 경로, 로그인 콜백과 헤더 정책을 새 도메인에 맞춥니다. 클러스터 내부 주소는 `<서비스>.<네임스페이스>.svc.cluster.local`입니다. 다른 네임스페이스의 Service를 연결할 때는 `backendRefs`의 이름, 네임스페이스와 포트를 지정하고 Service가 있는 네임스페이스에 [ReferenceGrant](../backstage/config/reference-grant.yaml)를 둡니다.
- [사내 앱별 라우트](poc-infra.md#사내-앱의-라우트와-로그인-정책)는 로컬에서 로그인 결과만 표시합니다. 실제 보고서 앱을 연결하려면 [공통 템플릿](../portal/config/tool-routes.yaml)의 응답용 Lua를 검토하고 앱의 요청 경로와 백엔드를 지정합니다. 콜백과 로그아웃도 새 주소로 검증합니다.
- [로컬의 두 HTTPS 리스너](poc-infra.md#https-리스너와-http2)를 쓰는 환경에서는 같은 Keycloak 발급자 URL을 씁니다. 호스트 이름을 조회하면 클러스터 안팎에서 서로 다른 IP가 나옵니다. 클러스터에서는 DNS, Service, TLS 인증서 SAN, OIDC 리다이렉트 URI를 함께 설정합니다.
- [Keycloak](../keycloak/config/deployment.yaml)은 시작할 때 [헤드리스 Service `gateway-pods`](../gateway/config/infrastructure/services.yml)의 주소를 조회해 Envoy의 전달 헤더를 신뢰합니다. Envoy만 교체해 Pod IP가 바뀌면 Keycloak도 재시작하세요. Keycloak은 `KC_PROXY_TRUSTED_ADDRESSES`에 호스트 이름을 쓰는 방식을 폐기할 예정이므로 운영 환경에서는 프록시 전용 IP나 CIDR을 지정하세요.
- [EnvoyPatchPolicy](../gateway/config/limits/rls-patch.yml)는 로컬 리스너와 클러스터 이름에 의존할 수 있습니다. 변환된 xDS에서 실제 이름을 확인하세요. [오류 처리 확장](gateway-errors.md)은 같은 Pod에서 Unix 소켓을 공유하거나 인증된 gRPC 서비스로 분리합니다.
- [부하 차단 실험](load-shedding.md)에서는 `mock-metrics`가 미리 설정한 값을 실험용 Pod의 CPU 사용량으로 반환합니다. 배포할 때는 실제 Pod의 메트릭을 수집하고 EndpointSlice로 트래픽을 받는 Pod를 확인합니다. 메트릭 수집 주기와 누락 시 처리 방식, 복구 시점을 다시 검증합니다.

## 외부에 열기 전 확인할 항목

- [ ] 데모 IdP와 예제 사용자, [데모 사용자 역할](../headlamp/config/access.yaml)과 [Toolbox 역할](../toolbox/config/access.yaml), 실습용 인증서와 모의 메트릭 API를 배포 대상에서 제외했습니다.
- [ ] 프록시가 전달하는 사용자 정보를 신뢰하는 서비스는 NetworkPolicy로 수신 경로를 제한했습니다. 메일과 알림 중계기처럼 외부 연결이 필요한 서비스는 송신 범위를 별도로 정했습니다.
- [ ] 공개 설정은 ConfigMap에 두고 CA 인증서는 신뢰할 수 있는 경로로 배포했습니다. 암호와 개인 키는 Secret 또는 조직의 비밀 관리 시스템에 분리해 저장했습니다. 서비스마다 필요한 파일만 마운트하고 인증서를 교체할 때 사용할 신뢰 저장소와 서비스 재시작 순서를 확인했습니다.
- [ ] 영속 데이터의 저장 위치를 정하고 AD, PostgreSQL과 관련 설정을 함께 복구해 봤습니다. [연결 풀 크기](setup.md#postgresql과-연결-풀)에 웹·워커 복제 수와 초기화 Job을 반영했습니다.
- [ ] 결재 도중 앱을 재시작하거나 동기화가 지연됐을 때 신청 내역을 다시 조회할 수 있습니다. [재시작과 복구 실험](testing.md)을 참고해 중복 신청과 중복 반영이 없는지 검증했습니다.
