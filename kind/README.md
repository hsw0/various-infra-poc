# kcp 없이 단일 노드 kind에서 실행하기

실험용 배포 초안이다. UML에서 Kubernetes 1.37.0 노드와 toolbox가 준비됐지만
이미지 로드 중 API 요청이 기본 제한 시간을 넘겼다. 전체 테스트 통과는 확인하지 못했다.
환경별 실험 기록은 [PR #3](https://github.com/hsw0/envoygateway-standalone-poc/pull/3)에 있다.

## 준비

Linux, Docker Compose v2, kind v0.33.0, kubectl v1.37, Python 3와 PyYAML, jq가 필요하다.
저장소 루트에서 Bash로 실행한다. 기본 클러스터 도메인 cluster.local을 가정한다.
같은 이름의 로컬 이미지 태그가 없는 일회용 환경에서 실행한다.

```bash
set -eo pipefail
docker compose --profile test build toolbox gateway tests
docker compose pull httpbun mock-idp rls valkey
python3 kind/render.py
kind create cluster --name eg-lab --image kindest/node:v1.37.0
docker compose --profile test config --format json |
  jq -r '.services | to_entries[] | select(.key != "kcp") | [.key,.value.image] | @tsv' |
  while read -r name image; do
    docker tag "$image" "lab/$name:v1"
    kind load docker-image --name eg-lab "lab/$name:v1"
  done
kubectl get --raw=/readyz
(cd local/kind && bash ../../kind/apply.sh)
```

위 명령은 일반 Docker 환경용이다. Codex의 UML에서는 호스트에서 준비한 이미지를
하나씩 노드의 containerd에 가져온 뒤 게스트에서 생성된 JSON 네 개와 apply.sh를 사용했다.
UML의 CPU 주파수 누락과 호스트 매핑 한도는 이 스크립트가 처리하지 않는다.

## 배포 범위와 검증

- 기존 Compose의 환경 변수와 Valkey 명령, 원본 설정 파일을 읽는다. 생성한 JSON은
  local/kind에만 둔다. 사용자 환경 변수나 로컬 Compose 설정을 포함할 수 있으므로 공유하지 않는다.
- config/kcp/access.yaml에서 네임스페이스와 Gateway 권한을 가져온다. 실제 API 서버에
  toolbox 이미지의 CRD를 등록한다. kcp Workspace와 모의 Kubernetes API는 사용하지 않는다.
- toolbox에서 인증서를 만들고 테스트용 키를 표준 출력으로 직접 kubectl에 전달한다.
  identity.py를 따로 실행하거나 출력을 로깅하지 않는다.
- Gateway와 tests가 한 Pod에서 루프백을 공유한다. HTTPbun은 셀렉터가 있는 헤드리스
  Service를 사용하고 httpbun 라우트는 기존 테스트가 검사하는 DNS 이름을 Backend로 지정한다.
- 마지막에 단위 테스트, tests.verify, tests.verify_login이 모두 통과해야 성공이다.
  실패하면 `kubectl get pods -A`와 `kubectl get events -A`로 먼저 확인한다.

Gateway의 ClusterRole에는 모든 네임스페이스의 Secret 조회 권한이 있다.
관리 포트와 테스트 키가 있는 격리된 실험 전용이며 운영용 배포가 아니다.
재실행할 때는 기존 Pod와 키를 재사용하지 않고 새 클러스터에서 시작한다.
위 실험 전용 클러스터는 `kind delete cluster --name eg-lab`으로 정리한다.
