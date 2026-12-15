---
name: codex-cloud
description: Codex Cloud의 관리형 Docker가 vfs일 때 중첩 rootless Docker와 fuse-overlayfs로 Compose 스택을 빌드하고 검증한다. systemd, cgroup 위임과 혼합 런타임은 참조 문서를 사용한다.
---

# Codex Cloud에서 Compose 실행하기

Infra PoC를 일반적으로 빌드하고 구동할 때는 [중첩 rootless Docker 실행 스크립트](../../../scripts/codex-cloud.sh)와 [Cloud Compose 오버라이드](../../../compose.cloud.yaml)를 사용한다. 이 경로로 전체 이미지 빌드, Compose 서비스 준비, Cloud 셸의 HTTP/2와 HTTP/3, 로컬 통합 테스트를 검증했다.

저장소 루트에서 `git status -sb`를 확인한다. 관리형 Docker의 드라이버와 디스크 여유는 아래 명령으로 확인한다.

```sh
DOCKER_HOST=unix:///var/run/docker.sock bash .agents/skills/codex-cloud/scripts/probe.sh
bash scripts/codex-cloud.sh up gateway-tests
bash scripts/codex-cloud.sh test
bash scripts/codex-cloud.sh compose ps
```

- `up`은 [빌드용 Compose 설정](../../../compose.build-ca.yaml)으로 공개 CA 번들을 임시 마운트하고 `./start.sh`에 서비스 묶음을 넘긴다. `up`은 기본 서비스, `up all`은 전체 데모, `stop`은 추가 서비스 종료에 사용한다. 읽기 전용 설정과 테스트 소스는 `local/codex-cloud/`에 복사한다.
- `test`는 Toolbox 이미지를 별도 컨테이너로 실행하고 테스트 코드를 읽기 전용으로 마운트한다. Cloud 셸의 HTTP/2·HTTP/3, 통합 테스트, 오류 정책 갱신·원복을 확인한다.
- 포트 충돌이 있으면 기존 프로젝트와 리스너를 먼저 확인한다. 바깥쪽 Docker는 `6443`, `8443`(TCP·UDP), `19000`, `19001`을 루프백에 공개한다.
- `Cgroup Driver: none`이면 Compose의 메모리 상한과 실제 `memory.max`를 구분한다. Host provider의 `AddressNotAssigned`가 보이면 Gateway 응답과 테스트 종료 코드를 함께 확인한다.
- 종료 요청을 받으면 `bash scripts/codex-cloud.sh down`을 실행한다. 전용 데이터 볼륨에 이미지와 kcp·Valkey·AD·PostgreSQL 상태가 남는다.

일반 Compose 환경에는 [s6 실행 예제](examples/envoy-gateway/README.md)를 사용한다. 이전 런타임의 측정값과 재현 절차는 [실험 기록](references/alternatives.md)에 있다.
