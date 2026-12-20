# 프로젝트 이미지 갱신

[워크플로](../.github/workflows/build-image.yml)가 `main`과 `codex/k3s-fuse-overlayfs`에 올라온 빌드 입력을 확인합니다. [빌드 대상 8종](../scripts/k8s/images.py) 중 입력이 바뀐 이미지만 AMD64와 ARM64 러너에서 각각 빌드합니다. 입력이 그대로인 이미지는 기존 다이제스트와 소스 커밋을 유지합니다. 수동 실행은 8종을 모두 다시 빌드합니다.

- 이미지와 OCI 인덱스를 게시하는 작업은 `GITHUB_TOKEN`과 `packages: write` 권한을 씁니다. 두 아키텍처의 이미지를 `ghcr.io/<소유자>/<저장소>/<서비스>:<소스 커밋>` 태그 하나로 묶습니다. 실행기는 인덱스 다이제스트로 노드에 맞는 이미지를 내려받습니다.
- [actions.lock](../.github/workflows/actions.lock)은 워크플로의 액션과 커밋을 고정합니다. 액션을 바꿀 때는 [공식 확장](https://gh.io/actions-lockfile)으로 `gh actions-lock`을 실행하고 `gh actions-lock --verify`로 확인합니다.
- `k8s-images` 산출물은 게시가 끝난 8개 이미지의 다이제스트, 소스 커밋과 입력 파일 해시를 담습니다.
