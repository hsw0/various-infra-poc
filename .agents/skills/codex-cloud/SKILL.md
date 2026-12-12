---
name: codex-cloud
description: Codex Cloud의 제한된 Linux 환경에서 Docker Compose나 rootless Podman 워크로드를 실행·진단할 때 사용한다. systemd PID 1, cgroup v2 위임, gVisor runsc, 혼합 OCI 런타임, 공유 볼륨과 UID/GID 문제를 다룬다.
---

# Codex Cloud에서 컨테이너 실행하기

저장소의 기존 실행 절차를 먼저 검증한다. Cloud에만 필요한 조정은 별도 작업 디렉터리에 둔다.
앱의 동작과 특정 init 시스템이나 런타임의 동작은 따로 확인한다.

## 1. 실제 실행 조건 확인

- 저장소 루트에서 `git status -sb`와 실행 문서를 확인한다. 사용하는 Compose 파일, 프로필, 빌드 대상,
  이미지의 ENTRYPOINT·CMD·STOPSIGNAL, healthcheck와 테스트 명령을 찾는다. 이전 세션의 브랜치 이름만 믿지 않는다.
- 이 스킬의 디렉터리를 `SKILL_DIR`로 지정한 뒤 `bash "$SKILL_DIR/scripts/probe.sh"`를 실행한다.
  실제 컨테이너 명령과 동일한 실행 환경에서 확인한다. 명령 샌드박스와 Cloud 호스트가 보는 UID·마운트가 다를 수 있다.
- Docker 데몬과 셸 계정의 권한을 따로 확인한다. Full access 설정으로 sudo, KVM, 하위 UID 범위를 추정하지 않는다.
  `getsubids "$(id -un)"`과 `podman unshare cat /proc/self/uid_map`으로 로컬 파일 이외의 매핑도 확인한다.
- 다른 세션이 쓰는 프로젝트·포트·볼륨을 확인한다. 프로젝트 이름을 바꿔도 같은 호스트 포트로 고정해 두면 충돌한다.

## 2. 실행 경로 선택

1. 일반 앱 테스트는 저장소가 지원하는 기본 Compose 구성을 사용한다. `docker compose config -q`로
   검증하고 `docker compose up -d --build --wait` 후 저장소의 실제 통합 테스트를 실행한다.
   Podman이면 `podman compose version`으로 외부 Compose 제공자도 기록한다.
2. 서비스 초기화만 필요하고 저장소에 s6, Tini 또는 전용 초기화 작업이 있으면 그 경로를 사용한다.
   systemd 유닛 동작을 검증해야 한다면 PID 1과 `systemctl` 상태를 직접 검사한다.
3. systemd는 `/sbin/init`을 PID 1로 실행하고 앞에 별도 init을 넣지 않는다. Podman의 자동 감지 또는
   `--systemd=always`를 사용한다. 읽기 전용 이미지에는 필요한 경로에만 tmpfs를 붙인다.
   `/proc/1/comm`, `/proc/self/cgroup`, `/proc/mounts`, `systemctl --failed`와 대상 유닛 로그를 확인한다.
4. 호스트에서 쓰기 가능한 cgroup을 위임받지 못했으면 [혼합 런타임 절차](references/mixed-runtime.md)를 검토한다.
   다른 서비스는 일반 런타임에 두고 해당 컨테이너만 별도 runsc로 실행한다. 먼저 DNS·양방향 통신,
   공유 파일의 실제 소비자 UID·권한, 재생성 후 상태 복원을 소규모로 확인한다.

## 3. 결과 검증과 정리

- 데몬이 `Cgroup Driver: none`을 보고하면 구성에 적힌 메모리 한도와 실제 `memory.max`를 비교한다.
  컨테이너의 `running` 상태만 보고 초기화가 끝났는지, 자원 제한이 적용됐는지 판단하지 않는다.
- 단계별로 이미지 준비, 시작, 준비 완료, 테스트, 종료를 기록한다. 같은 커밋·이미지·리소스 조건을 사용하고
  다른 부하가 겹치거나 기존 캐시가 있으면 명시한다. 건강 검사 대기 시간이 지났는지, 프로세스가 실패했는지 구분한다.
- 새로 만든 자원만 정리한다. 기본 종료에는 볼륨 삭제나 전역 캐시 정리를 포함하지 않는다.
  로그와 보고서에서 토큰·개인 키·인증 설정을 제외한다. 마지막에 변경 파일과 검증하지 못한 범위를 알린다.

[저장소별 예제](examples/envoy-gateway/README.md)와 [채택하지 않은 경로의 실험 기록](references/alternatives.md)은 필요할 때만 읽는다.
