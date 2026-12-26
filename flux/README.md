# 로컬 저장소와 Flux

`./start.sh`는 kind나 k3s 노드를 준비한 직후 [공식 배포본](../k8s/upstream.yaml)의 source-controller, source-watcher, kustomize-controller, helm-controller와 [읽기 전용 Git 서버](config/git.yaml)를 설치합니다. `./poc install flux`로 여기까지만 실행할 수도 있습니다.

앱을 시작하면 [배포 계획](../scripts/k8s/plan.py)을 로컬 Git에 기록하고 [Flux](config/source.yaml)가 Kubernetes 리소스와 Helm 릴리스를 관리합니다. GitHub에 푸시하지 않고도 로컬에서 설정을 시험할 수 있습니다.

## 어떤 변경이 반영되나요?

- kind에서 `./start.sh`의 기본값은 `all`입니다. 자원이 제한된 Codex Cloud에서는 `POC_PROVIDER=codex-cloud ./start.sh`로 `core`를 시작합니다. 두 환경 모두 [서비스 묶음](../docs/setup.md#서비스-묶음)을 명시하면 해당 서비스와 의존성을 선택합니다.
- 매니페스트나 설정을 편집한 뒤 같은 명령을 다시 실행하세요. Git이 추적하는 파일은 커밋하지 않은 변경도 반영합니다. 새 파일은 먼저 `git add`로 등록하세요. 실행기는 [공개 설정](../scripts/export_config.py), 현재 노드의 Service IP, 이미지 다이제스트, 검증한 Helm 차트로 배포용 트리를 만듭니다. 앱 소스나 Dockerfile을 고쳤다면 [이미지를 다시 빌드](../k8s/README.md#프로젝트-이미지-갱신)해야 합니다.
- 실행할 때 선택한 리소스가 원본과 일치하는지도 확인합니다. 매니페스트나 동기화 정책이 바뀌면 Flux가 변경을 감지합니다. 바뀌지 않은 대상에도 `reconcile.fluxcd.io/requestedAt`으로 동기화를 요청해 `kubectl edit`으로 수정한 값을 바로 되돌립니다. 선택하지 않은 묶음은 원래 주기에 맞춰 동기화합니다.
- 배포 저장소의 `cluster` 브랜치는 kind에서 `.local/kind/assets/infra.git`, Cloud에서 `.local/codex-cloud/k3s/infra.git`에 있습니다. 소스 저장소의 브랜치와 스테이징 영역은 그대로 유지합니다. 배포 커밋 메시지에는 어느 소스 커밋에서 작업했는지 기록합니다.
- 클러스터 안에서는 source-controller만 Git 서버로 연결할 수 있도록 NetworkPolicy를 선언합니다. 이 정책의 적용 여부는 클러스터의 네트워크 플러그인에 달려 있습니다. 서버에는 배포 저장소만 읽기 전용으로 마운트합니다. 사용자 Git 이력, kubeconfig 자격 증명, `.local/demo-accounts`, 생성한 Secret은 공개하지 않습니다.

## 컴포넌트별 동기화

[인증서 묶음](resources/certificates.yaml)은 [cert-manager 설치가 끝난 뒤](sync/certificates.yaml) 적용합니다. 새 인증서를 추가하면 이 목록에도 등록하세요. [모의 메트릭 설정](sync/metrics.yaml)에는 `origin-a`와 `origin-b`의 CPU 예산과 집계 API를 시작할 조건을 지정합니다.

차트의 네임스페이스와 버전은 [배포본 목록](../k8s/upstream.yaml)에 둡니다. `values` 경로를 생략하면 `<릴리스 이름>/config/values.yaml`을 읽습니다. [Headlamp](resources/headlamp.yaml)처럼 부가 리소스가 있으면 같은 Kustomization의 `resources`에 HelmRelease와 매니페스트를 나란히 등록합니다. Flux가 두 리소스를 함께 동기화하고 Helm은 차트에서 나온 리소스만 관리합니다.

`limits`, `gateway-tests`, `all`에서는 Envoy Gateway가 [요청 제한 설정](../gateway/config/controller/values-limits.yml)을 담은 ConfigMap을 `valuesFrom`으로 읽습니다. 이 설정이나 RLS 이미지가 바뀌면 컨트롤러의 Pod도 교체합니다. 요청 제한이 없는 묶음으로 전환하면 해당 참조와 ConfigMap을 함께 제거합니다.

### 배포용 Git 커밋이 앱에 반영되는 순서

1. 초기 설치 후 `flux-system`의 `Kustomization/flux-system`이 Flux 컨트롤러와 CRD를 같은 배포본으로 계속 관리합니다. Git 서버와 동기화 원본은 실행기가 준비합니다. `gitops`의 `GitRepository/workspace`가 노드 안의 Git 서버에서 배포 커밋을 읽습니다. 시작할 때 바로 동기화를 요청하고 이후에는 1분마다 확인합니다.
2. `gitops`의 `ArtifactGenerator/workspace`가 `resources/{namespace}/{component}`마다 해당 네임스페이스에 `ExternalArtifact`를 만듭니다. 해당 디렉터리의 내용이 바뀔 때만 아티팩트의 리비전이 달라집니다.
3. `gitops`의 `Kustomization/workspace`가 `sync/`의 자식 Kustomization을 적용합니다. 각 자식은 같은 네임스페이스의 아티팩트를 읽습니다. HelmRelease는 해당 서비스 네임스페이스에 두고 `gitops/workspace`의 `charts/`를 참조합니다.
4. 네임스페이스와 Service, 서비스 계정, 접근 권한과 네트워크 정책은 공통으로 배포합니다. `core` 이상의 묶음은 앱별 Secret, 인증서와 공개 CA도 함께 준비합니다. `toolbox`만 시작할 때는 인증서와 Secret을 발급하는 컨트롤러를 설치하지 않습니다.
5. 선택한 서비스의 워크로드와 PVC만 새로 배포합니다. CRD, 웹훅, 집계 API처럼 먼저 준비할 리소스는 `dependsOn`과 상태 검사로 연결합니다. 카탈로그나 키탭이 필요한 앱은 처음 설치할 때 해당 설정을 준비한 뒤 그 버전에 맞춰 배포합니다. 더 작은 묶음을 시작하면 이미 배포한 다른 앱은 그대로 둡니다.

## 자격 증명과 초기화

[ESO 생성기](../external-secrets/config/generators.yaml)가 `external-secrets`에 암호와 키를 만듭니다. [application-secrets](sync/application-secrets.yaml)는 `postBuild.substituteFrom`으로 이를 읽고 각 서비스의 `config/credentials.yaml`에 있는 참조를 치환합니다. Git에는 참조만 들어갑니다. [카탈로그](../scripts/k8s/plan.py)에 승인된 앱의 OIDC 비밀값은 앱과 Keycloak에 함께 전달합니다.

Flux는 `toolbox` 네임스페이스에 [카탈로그](../toolbox/config/init-catalog.yaml), [DB](../postgres/config/init-database.yaml), [AD](../ad/config/init-directory.yaml) 초기화 Job을 배포합니다. 카탈로그가 이번 실행의 계정과 SCIM 설정을 기록하면 DB와 AD 초기화 Job을 같은 커밋에 넣습니다. `dependsOn`으로 DB Job은 PostgreSQL만, AD Job은 도메인 컨트롤러만 기다립니다.

실행기는 Keycloak과 Grouper를 포함한 각 초기화 Job의 이름과 이미지, 명령, 실행별 공개 설정을 같은 리소스 파일에 기록합니다. Flux가 동기화 정책과 리소스를 다른 순서로 받아도 새 이름으로 이전 명령이 실행되지 않습니다. 비밀번호는 Secret 참조로 남깁니다. 다음에 시작할 때는 이전 Job을 새 Job으로 교체합니다. 주기적으로 동기화할 때는 완료된 Job을 그대로 둡니다.

Grouper 웹을 처음 설치하거나 노드를 다시 시작할 때는 `grouper` 네임스페이스의 [초기화 Job](../grouper/mounts/scripts/initialize.gsh)이 스키마와 AD 식별자, 그룹, 신청서를 준비합니다. 승인용 뷰까지 준비하면 Flux에서 초기화 Job을 제거하고 워커를 시작합니다. SSO만 실행할 때는 DB Job이 끝나면 디렉터리 전용 워커가 스키마를 만듭니다. 웹은 워커가 기동한 뒤 배포합니다. 실행 중인 웹은 워커가 재시작돼도 유지됩니다.

Flux의 `keycloak` Kustomization은 서버와 [초기화 Job](../keycloak/config/init-realm.yaml)을 함께 배포합니다. Job은 서버가 응답하면 `world`를 설정하고 공개 OIDC 발급자를 확인합니다. 두 리소스가 모두 준비되면 `keycloak`이 Ready가 됩니다. 그 뒤에 SCIM 관리 UI 등 [로그인 연동 앱](../scripts/k8s/flux.py)이 배포됩니다. 발급자 확인에 필요한 Gateway와 AD 식별자를 준비하는 Grouper는 먼저 시작할 수 있습니다.

[기동 스크립트](../start.sh)는 초기화 Job이 끝나면 AD 권한을 위임하고 키탭을 전달합니다. 이어서 Keycloak의 LDAP·앱 연동과 Grouper 상태를 확인하고 카탈로그를 승인합니다. 첫 로그인에 필요한 앱 권한은 Grouper가 AD 그룹에 반영할 때까지 기다립니다.

[신뢰 설정](resources/trust.yaml)은 같은 공개 CA 파일로 Gateway와 OpenBao의 ConfigMap, RabbitMQ의 CA 전용 Secret을 만듭니다. 공개 ConfigMap과 라우트는 검증 후 Git을 거쳐 배포합니다. OpenBao의 [봉인 키](../vault/README.md)는 전용 ESO 생성기로 발급하며 Flux가 기존 키를 덮어쓰지 않습니다.

## 상태와 정리

직접 배포하는 워크로드는 이전 버전을 2개까지 유지합니다. Helm 릴리스는 `maxHistory: 2`를 사용하고 차트가 렌더링하는 워크로드에는 [공통 HelmRelease 설정](config/helm-release.yaml)의 패치를 적용합니다. Knative Serving은 트래픽을 받는 버전과 별도로 비활성 Revision을 2개까지 보관합니다. Operator가 내부적으로 생성하는 RabbitMQ StatefulSet과 Knative 컨트롤러는 각 Operator의 기본값을 따릅니다.

Git 서버의 CPU 요청량은 5m, Flux 컨트롤러 네 개는 각각 10m로 총 45m입니다. 기존 4 vCPU 노드에 처음 설치할 때는 [RabbitMQ 운영자](../rabbitmq/README.md)를 한 개씩 교체할 수 있도록 50m의 여유가 더 필요합니다. `Insufficient cpu`로 배치가 멈추면 `./stop.sh dashboards`로 관측 서비스를 잠시 중지한 후 필요한 묶음으로 `./start.sh`를 다시 실행하세요.

예를 들어 `./start.sh sso` 뒤에 Keycloak 설정이 적용되지 않는다면 아래 순서로 확인하세요. `GitRepository`의 리비전은 배포 커밋이고 `ExternalArtifact`의 리비전은 컴포넌트 디렉터리의 내용에 따라 달라집니다. 두 값은 서로 다를 수 있습니다.

```sh
./poc kubectl -n gitops get gitrepositories,artifactgenerators,kustomizations
./poc kubectl get kustomizations,helmreleases -A
./poc kubectl -n keycloak describe kustomization keycloak
./poc kubectl -n keycloak get externalartifact keycloak -o yaml
./poc kubectl -n external-secrets get externalsecrets
./poc kubectl -n toolbox get jobs
git --git-dir=.local/kind/assets/infra.git log -5 --oneline
```

위 `git` 명령은 kind 기준입니다. Cloud에서는 `--git-dir=.local/codex-cloud/k3s/infra.git`을 사용하세요.

자식 Kustomization의 `Ready`는 기본적으로 매니페스트를 적용했다는 뜻입니다. 기동 명령은 후처리가 끝난 뒤 선택한 워크로드의 롤아웃과 Helm 릴리스 상태까지 확인합니다. 수동 변경은 다음 동기화에서 되돌아갈 수 있습니다.

`./stop.sh dashboards`처럼 일부 서비스만 중지하면 해당 Kustomization에 [중지 패치](config/stop.yaml)를 기록합니다. 직접 배포한 워크로드의 복제본 수는 0으로 설정합니다. Helm 차트는 HelmRelease를 일시 중단한 뒤 워크로드를 축소합니다. 다시 시작하면 패치를 제거합니다. `./stop.sh`는 앱 Kustomization을 정리한 뒤 노드를 멈춥니다. 삭제 정책은 Flux 기본값인 `MirrorPrune`입니다. 앱은 `prune: true`로 정리하며 네임스페이스, PVC와 CRD를 담은 묶음은 `prune: false`로 보호합니다.
