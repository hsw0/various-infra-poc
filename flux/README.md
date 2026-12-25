# 로컬 저장소와 Flux

`./poc install flux`는 노드를 준비한 직후 [공식 배포본](../k8s/upstream.yaml)의 source-controller, source-watcher, kustomize-controller, helm-controller와 [읽기 전용 Git 서버](config/git.yaml)를 설치합니다. 로컬 Git의 네임스페이스 정의를 배포하고 동기화할 때까지 기다립니다.

- 배포 저장소의 `cluster` 브랜치는 kind에서 `.local/kind/assets/infra.git`, Cloud에서 `.local/codex-cloud/k3s/infra.git`에 있습니다. 소스 저장소의 브랜치와 스테이징 영역은 그대로 유지합니다. 배포 커밋 메시지에는 어느 소스 커밋에서 작업했는지 기록합니다.
- 클러스터 안에서는 source-controller만 Git 서버로 연결할 수 있도록 NetworkPolicy를 선언합니다. 이 정책의 적용 여부는 클러스터의 네트워크 플러그인에 달려 있습니다. 서버에는 배포 저장소만 읽기 전용으로 마운트합니다. 사용자 Git 이력, kubeconfig 자격 증명, `.local/demo-accounts`, 생성한 Secret은 공개하지 않습니다.

## 컴포넌트별 동기화

### 배포용 Git 커밋이 앱에 반영되는 순서

1. 초기 설치 후 `flux-system`의 `Kustomization/flux-system`이 Flux 컨트롤러와 CRD를 같은 배포본으로 계속 관리합니다. Git 서버와 동기화 원본은 실행기가 준비합니다. `gitops`의 `GitRepository/workspace`가 노드 안의 Git 서버에서 배포 커밋을 읽습니다. 시작할 때 바로 동기화를 요청하고 이후에는 1분마다 확인합니다.
2. `gitops`의 `ArtifactGenerator/workspace`가 `resources/{namespace}/{component}`마다 해당 네임스페이스에 `ExternalArtifact`를 만듭니다. 해당 디렉터리의 내용이 바뀔 때만 아티팩트의 리비전이 달라집니다.
3. `gitops`의 `Kustomization/workspace`가 `sync/`의 자식 Kustomization을 적용합니다. 각 자식은 같은 네임스페이스의 아티팩트를 읽습니다. HelmRelease는 해당 서비스 네임스페이스에 두고 `gitops/workspace`의 `charts/`를 참조합니다.
