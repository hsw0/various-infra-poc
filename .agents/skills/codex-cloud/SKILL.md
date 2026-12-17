---
name: codex-cloud
description: Codex Cloud에서 IT 스타트업 인프라 스타터킷을 빌드하고 실행하거나 테스트할 때 사용한다. 중첩 rootless Docker와 fuse-overlayfs로 관리형 Docker의 vfs 디스크 사용량을 줄인다. 직원 포털과 게이트웨이 실행, 기존 상태 재사용, 단계별 실패 진단과 종료를 다룬다.
---

# Codex Cloud에서 IT 스타트업 인프라 스타터킷 실행하기

**Cloud 셸에서 [실행기](../../../scripts/codex-cloud.sh)를 호출한다.** 바깥 Docker는 엔진 컨테이너 하나만 실행한다. 그 컨테이너 안에서 별도의 Docker가 이미지를 빌드하고 앱 컨테이너를 실행한다. 바깥 Docker에서 `docker compose up`이나 `./start.sh`를 직접 실행하면 이미지 레이어를 vfs에 복사하다가 디스크가 찰 수 있다. 실행기를 쓰면 중첩 컨테이너에 들어가서 명령을 실행할 필요가 없다.

## 1. 작업 위치와 기존 상태 확인

사용자가 지정한 체크아웃 안에서 Bash로 실행한다. 각 명령 블록은 **저장소 루트** 기준이다. 셸을 새로 열면 작업 경로를 다시 지정한다.

```bash
cd "$(git rev-parse --show-toplevel)"
git status -sb
git rev-parse --short HEAD
env -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  DOCKER_HOST=unix:///var/run/docker.sock bash .agents/skills/codex-cloud/scripts/probe.sh
```

- `arch=x86_64`, `uid=1000`, `/dev/fuse` 문자 장치, Docker Compose의 `!override` 지원(2.24.4 이상), Python 3, curl의 `HTTP2`와 `HTTP3`를 확인한다. `storage=vfs`는 바깥 엔진의 값이다. `cgroup=none`과 구분한다. Podman, KVM, systemd, kubelet은 필요 없다.
- `df -h`와 `df -i`로 여유 공간과 남은 inode 수를 확인한다. 두 엔진은 같은 호스트 디스크를 쓴다. 메모리가 16GiB인 환경에서 Backstage를 빌드하는 동안에는 다른 대형 빌드나 별도 스택을 실행하지 않는다. **새 엔진은 아래 검증 명령으로 바로 시작한다.** 이미지를 미리 받거나 따로 빌드하면 실행기가 빈 엔진에서만 수행하는 공간 절약 절차를 건너뛴다.
- probe에는 다른 체크아웃의 엔진도 나온다. `Expected outer container`와 `data`에 표시된 이름으로 현재 체크아웃의 엔진과 데이터 볼륨을 찾는다. **현재 환경이 비어 있는지 판단할 때는 해시가 다른 `Exited` 엔진을 제외한다.** 현재 경로에 해당하는 엔진과 데이터 볼륨이 있으면 그대로 재사용한다. Git의 `HEAD (no branch)`는 특정 커밋을 체크아웃한 상태를 나타낸다. Docker에 데이터가 있는지는 별도로 확인한다.
- 다른 작업이 `127.0.0.1`의 TCP 6443·8443·19000·19001 또는 UDP 8443을 쓰면 시작 전에 소유자를 확인한다. 다른 프로젝트를 중지하거나 삭제하지 않는다. 프로젝트 이름을 바꿔도 포트는 같다.
- Cloud가 제공한 프록시와 CA 환경변수를 유지한다. 다른 프로젝트에서 설정한 `COMPOSE_PROJECT_NAME`, `COMPOSE_PROFILES`, `CODEX_CLOUD_DATA_VOLUME`은 사용 목적을 확인한다. 기존 프로젝트를 다시 열 때는 원래 값과 경로를 유지한다.

## 2. 목적에 맞는 명령 하나 실행

**직원 포털이나 Grouper 신청·승인**을 확인할 때는 아래 명령으로 시작한다. `Ready: backstage`가 표시되면 [호스트 테스트 셸](../../../docs/testing.md#codex-cloud에서-호스트-테스트-실행하기)을 설정한다. [브라우저 준비](../../../docs/testing.md#브라우저)에 따라 Node.js 24, pnpm 12.29.0과 Chromium을 준비하고 `node test/backstage-smoke.ts alice`로 로그인과 조회를 확인한다. [좌석과 AWS 검사](../../../docs/testing.md#좌석-동기화와-승인)는 신청과 반납이 실제로 저장되므로 빈 실습 환경에서만 실행한다.

```bash
bash scripts/codex-cloud.sh up backstage
```

**전체를 처음부터 검증**하려면 아래 명령을 실행한다. 초기화를 마치면 21개 서비스가 준비됐는지 확인하고 Gateway 통합 테스트를 실행한다. 빈 엔진에서 26분 넘게 걸린 사례가 있으므로 짧은 `timeout`을 붙이지 않는다.

```bash
bash .agents/skills/codex-cloud/scripts/verify.sh all
```

**게이트웨이 테스트만** 요청받았으면 아래 한 줄을 쓴다. 필수 서비스 15개를 확인한다. `all`에 같은 검사가 포함되므로 두 명령을 연달아 실행할 필요는 없다.

```bash
bash .agents/skills/codex-cloud/scripts/verify.sh gateway-tests
```

[검증 스크립트](scripts/verify.sh)는 다음 순서로 진행한다.

1. `prepare`가 전용 엔진과 공개 설정 디렉터리를 준비하고 Compose 구성을 검증한다. 출력에서 `inner storage=fuse-overlayfs`를 확인한다. 앱을 만들기 전 `images=0 containers=0`, `inner volumes=0`이면 안쪽 Docker에 앱 이미지나 저장된 앱 상태가 없다. 빌드 캐시까지 비어 있었는지 확인하려면 시작 전에 바깥 Docker의 데이터 볼륨도 없었는지 살핀다. 기존 엔진을 재사용할 때는 값이 0이 아니어도 정상이다.
2. `up all`은 이미지 9개, `up backstage`는 7개를 빌드한다. 두 경우 모두 Backstage부터 빌드하고 그다음에는 한 번에 최대 두 서비스씩 빌드한다. 새 엔진에서 공간이 부족해 `[build] Backstage (compact=true)`가 보이면 패키지 다운로드용 캐시 마운트만 정리하고 설치된 의존성 레이어는 유지한다. **`exporting layers` 단계에만 10분 이상 걸린 사례가 있다.** 셸에서 실행 중인 세션 ID를 받으면 해당 세션의 종료 코드가 나올 때까지 기다린다. 로그가 한동안 그대로여도 같은 명령을 다시 실행하지 않는다.
3. `up`이 Toolbox의 SSH를 준비하고 별도 초기화 작업으로 kcp, 인증서와 계정을 설정한다. 서비스 묶음에 따라 AD, PostgreSQL, Keycloak, Grouper, Backstage도 시작한다. `Ready: all`이 나오면 기동을 마친 상태다. 테스트 결과는 이어지는 단계에서 확인한다.
4. `test`는 Cloud 셸에서 HTTPS를 확인한 뒤 일회용 테스트 컨테이너와 Toolbox로 라우팅, 요청 한도, 부하 차단, 로그인, kcp 권한과 오류 정책 갱신·원복을 확인한다. 실행 중인 스택의 정책을 잠시 바꾸므로 다른 테스트와 겹치지 않게 한다.
5. **종료 코드 0**, `HTTP/2 200`, `HTTP/3 200`, `Ready: 21 required services` 또는 `Ready: 15 required services`, 마지막 `Verified: <대상>`을 확인한다. 브라우저에서 Backstage 결재를 확인하는 절차와 재시작 실험은 이 검사에 포함되지 않는다. [추가 테스트](../../../docs/testing.md)는 요청 범위에 맞춰 따로 실행한다.

## 3. 실행 상태 확인과 실패 복구

`verify.sh`로 실행한 경우 빌드와 초기화 출력은 첫 줄 `Log:`에 나온 파일에 남는다. 아래 명령은 **별도 셸**에서 현재 체크아웃의 최신 검증을 확인할 때 쓴다. 로그가 여럿이면 해당 실행의 경로를 사용한다. `up backstage`를 직접 실행했다면 첫 두 줄을 건너뛰고 실행 중인 셸에서 로그를 본다.

```bash
log=$(ls -t local/codex-cloud/verify.* | head -n 1)
grep -E '^\[|^Ready:|^HTTP/[23] |^Startup stopped|^#.*(Progress:|DONE|exporting layers|ERROR)' "$log" | tail -n 15
df -h .
df -i .
cat /sys/fs/cgroup/memory.current /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.events
bash scripts/codex-cloud.sh compose ps -a
```

- 실패한 단계와 로그 끝을 로컬에서 확인한다. 로그 전체, `.local/`, 컨테이너 환경변수, kubeconfig, 토큰과 개인 키를 채팅이나 Git에 남기지 않는다. [오류별 점검 방법](references/infra-troubleshooting.md)을 따른다.
- `prepare`나 빌드·기동이 실패하면 원인을 해결한 뒤 **같은 명령**을 한 번 더 실행한다. 빌드를 마치고 `[init]` 이후에 멈췄다면 [재빌드 없이 재개하는 조건](references/infra-troubleshooting.md#공간이-부족할-때)을 먼저 확인한다. 첫 부팅 중 DB나 AD의 프로세스를 강제 종료해도 항상 복구된다고 가정하지 않는다.
- 서비스가 준비됐고 `test`만 실패한 경우에는 `bash scripts/codex-cloud.sh test`로 재검사할 수 있다. 어디까지 성공했는지, 처음에 어떤 단계가 실패했는지, 재시도했는지 구분해 보고한다. `docker ps`에 엔진 컨테이너 하나만 보이면 `compose ps`로 안쪽 Docker의 서비스 상태를 확인한다.

## 필요한 서비스만 실행하거나 종료하기

테스트 없이 기동만 요청받았다면 아래에서 해당 명령만 선택한다. `up`은 이미 실행 중인 다른 묶음을 유지한다. [묶음별 의존성](../../../docs/setup.md#서비스-묶음)을 참고한다.

| 목적 | 저장소 루트에서 실행할 명령 |
| --- | --- |
| 엔진과 설정만 준비하기 | `bash scripts/codex-cloud.sh prepare` |
| SSH만 실행하기 | `bash scripts/codex-cloud.sh up toolbox` |
| 기본 5개 서비스 실행하기 | `bash scripts/codex-cloud.sh up core` |
| 직원 포털과 신청·승인 서비스 실행하기 | `bash scripts/codex-cloud.sh up backstage` |
| SSO와 요청 한도 실험 추가하기 | `bash scripts/codex-cloud.sh up sso limits` |
| 테스트 없이 전체 서비스 시작하기 | `bash scripts/codex-cloud.sh up all` |
| 현재 서비스와 라우트 확인하기 | `bash scripts/codex-cloud.sh compose ps -a` 및 `bash scripts/codex-cloud.sh compose exec -T toolbox kubectl -n poc get gateway,httproute` |
| 호스트에서 안쪽 Docker로 테스트 실행하기 | `bash scripts/codex-cloud.sh run node test/backstage-smoke.ts alice` 등. 명령을 여러 개 실행하려면 `bash scripts/codex-cloud.sh run bash`로 셸을 연다. |
| 기본 서비스만 남기기 | `bash scripts/codex-cloud.sh stop` |
| 종료 요청 시 엔진까지 내리기 | `bash scripts/codex-cloud.sh down` |

`down` 후에도 전용 데이터 볼륨에 이미지와 앱 상태가 남는다. 빈 환경을 만들기 위해 기존 볼륨을 삭제하지 않는다. 실행 요청을 완료한 뒤에는 별도 종료 요청이 없는 한 그대로 둔다. 브랜치와 커밋, 시작 시 캐시 유무, 실행한 명령, 성공 범위, 남은 문제를 보고한다.

일반 Compose 환경에는 [s6 실행 예제](examples/envoy-gateway/README.md)를 사용한다. 이전 런타임의 측정값과 재현 절차는 [실험 기록](references/alternatives.md)에 있다.
