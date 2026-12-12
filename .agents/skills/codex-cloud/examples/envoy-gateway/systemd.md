# systemd toolbox와 kcp를 따로 재현하기

현재 s6 checkout은 그대로 둔다. 이 실험은 systemd를 사용했던 `0fa329c`의 초기화와 공유 볼륨을 검증한다.
실제 고객 데이터나 운영 키를 넣지 않는다. Docker daemon과 Podman 사용자 네임스페이스를 쓸 수 있는
Debian amd64 환경에서 저장소 루트로 이동한다. Bash, Python 3.11 이상, curl, tar, bzip2, dpkg-deb,
Docker BuildKit과 Compose가 필요하다. VFS와 내보내기 파일에 쓸 수십 GiB의 여유 공간을 확인한다.

## 준비

```bash
export SKILL_DIR="$PWD/.agents/skills/codex-cloud"
EX="$SKILL_DIR/examples/envoy-gateway"
export LAB="$(mktemp -d /tmp/codex-cloud.XXXXXXXX)"
bash "$SKILL_DIR/scripts/tools.sh"
REV=0fa329ce112e1e2d7e31ee8dba4338f919ad5885
git cat-file -e "$REV^{commit}" || git fetch --depth=1 origin "$REV"
mkdir "$LAB/src"
git archive "$REV" | tar xf - -C "$LAB/src"
```

강제 푸시 전 커밋을 서버에서 받을 수 없다면 보관한 systemd 리비전을 `$LAB/src`에 준비한다.
`toolbox/bootstrap.service`, `toolbox/Dockerfile`, `bootstrap/`, `config/`, `compose.yaml`을 함께 확인한다.
이 리비전은 `/sbin/init`, `STOPSIGNAL SIGRTMIN+3`, `systemd-sysctl.service` 마스킹을 포함한다.
도구 설치 스크립트는 [Podman 커뮤니티 정적 빌드](https://github.com/mgoltzsche/podman-static/releases/tag/v6.2.1),
[gVisor](https://github.com/google/gvisor/releases/tag/release-20261207.4), Debian erofs-utils의 체크섬을 확인한다.

```bash
# Cloud 빌드에서 별도 CA 번들이 필요할 때만 BUILD_CA에 신뢰할 수 있는 PEM 경로를 지정한다.
python3 "$EX/scripts/images.py"
lab() { bash "$EX/scripts/lab.sh" "$@"; }
lab prepare
lab start
lab status
```

`images.py`는 임시 태그로 toolbox를 빌드하고 단일 레이어로 내보낸다. kcp는 해당 리비전의 digest로 가져온다.
`prepare`는 아카이브와 설정 복사본으로 EROFS를 만들고 전용 Podman 저장소에 이미지를 로드한다.
`LAB`는 공백 없는 짧은 절대 경로, 소유자 전용 권한 0700을 사용한다. 스크립트 실행마다 같은 경로를 유지한다.

## 판정

`lab status`에서 세 유닛이 모두 active가 될 때까지 기다린다. 시작 직후에는 systemd 버스가 아직 없을 수 있다.
`lab check`는 PID 1, 원본 bootstrap의 kubeconfig, HTTPRoute 목록을 확인하고 키 파일이 일치하는지 검사한다.
별도 crun 컨테이너에서 OpenSSL 검사도 실행한다. 상태 조회와 검증은 서로 다른 명령이다.

- kcp는 capability를 모두 제거한 rootless crun의 UID 0에서 실행한다. 내부망 기본 경로를 위해
  `10.91.0.0/24`를 별도 bridge로 만든다. 주소가 겹치면 스크립트의 subnet과 gateway를 함께 조정한다.
- runsc toolbox는 `/run/exchange/kcp-state`에서 관리자 kubeconfig만 읽고 private tmpfs로 복사한다.
  원본 bootstrap은 UID 10001로 전환한다. 성공 후 gateway·IdP·client·RLS용 파일을 전용 볼륨 4개로 내보낸다.
  공유본은 단일 매핑의 UID 0, 모드 0600이다. 소비자 probe도 UID 0이다. 실제 비루트 소비자 전체는 미검증이다.
- [보조 유닛](units/)은 신뢰하는 실험 전용 볼륨을 가정한다. 파일별 교체만 제공하며 원본에서 삭제한 파일은
  자동으로 지우지 않는다. 키와 경로를 바꾸면 기존 상태를 확인한 뒤 새 LAB에서 재현한다.

```bash
lab check
lab stop
# 볼륨 복원까지 확인하려면 같은 LAB에서 다시 start, status, check를 실행한다.
```

`stop`은 컨테이너와 두 네트워크만 정리한다. 종료 신호에 응답하지 않으면 Podman이 강제 종료할 수 있다.
`$LAB`에 키·이미지·kcp 상태가 남으므로 Git에 넣지 말고 보존 요청을 확인한다.

체크섬을 확인하고 도구를 설치한 뒤 기존 이미지 아카이브로 prepare/start/status/check/stop을 실행했다.
별도 실험에서는 컨테이너를 다시 만든 뒤에도 JWT 키·IdP 키 저장소·CA의 해시가 일치했다.
새 빌드 도우미로 전체 빌드가 되는지는 검증하지 않았다. 혼합 런타임에서 7개 서비스를 대상으로 한 E2E도 검증하지 않았다.
