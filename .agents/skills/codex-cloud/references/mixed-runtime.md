# Rootless Podman에서 일부 서비스만 runsc로 실행하기

일반 컨테이너는 crun에 두고 systemd가 필요한 컨테이너만 gVisor에서 실행한다.
앱 소스에 의존하는 부분은 [실제 예제](../examples/envoy-gateway/systemd.md)에 분리했다.

## 적용 전 확인

- Podman은 로컬 Linux 엔진을 쓴다. `podman-remote`만 설치하면 별도 엔진이 필요하다.
  실험 조합은 Linux amd64, Podman 6.2.1, runsc 20261207.4, systemd 257이다.
- `runsc flags`에서 `in-sandbox-cgroup`을 확인한다. runsc가 설치된 위치와 같은 배포판의
  `gvisor-bin/`을 함께 유지한다. Podman이 OCI create/start를 호출하므로 runsc의 별도
  `--rootless` 플래그는 넘기지 않는다. Podman 자체는 비특권 계정에서 실행한다.
- UID 매핑이 한 개라면 전용 저장소에서만 `--storage-driver=vfs --storage-opt ignore_chown_errors=true`를
  검토한다. 이 옵션은 **이미지 전체의 파일 소유권을 단일 ID로 합칠 수 있다**. 보안 경계를 테스트하거나
  다중 UID가 필수인 이미지에 그대로 적용하지 않는다. 기존 사용자의 Podman 저장소와 분리한다.

## 컨테이너와 네트워크

DNS를 지원하는 Podman bridge 하나에 일반 컨테이너와 샌드박스를 함께 연결한다.
서비스별로 `--network-alias`를 지정하고 프록시 환경변수가 내부 요청까지 가로채지 않도록 확인한다.

```bash
podman --runtime="$RUNSC" --runtime-flag=platform=systrap \
  --runtime-flag=ignore-cgroups --runtime-flag=in-sandbox-cgroup=v2 \
  --runtime-flag=network=sandbox run --network="$NET" --systemd=always \
  --read-only --tmpfs /tmp --tmpfs /run --tmpfs /var/log \
  --annotation dev.gvisor.spec.rootfs.type=erofs \
  --annotation "dev.gvisor.spec.rootfs.source=$EROFS" \
  --annotation dev.gvisor.spec.rootfs.overlay=memory \
  -v "$VOLUME:/run/exchange/out:bind,nodev,nosuid,noexec" "$IMAGE"
```

위 예시는 기존에 준비한 네트워크, 이미지, 절대 경로와 이름 있는 볼륨을 사용한다.
외부 cgroup 관리를 생략하는 것과 샌드박스 안에서 cgroup v2를 제공하는 것은 별개다.
게스트에서 `grep cgroup /proc/mounts`로 `cgroup2 rw`를 확인한다.
DNS 단축 이름, 실제 서비스 FQDN, IP를 따로 검사하고 반대 방향도 테스트한다.
내부 bridge에는 기본 경로가 없을 수 있다. 기본 경로를 검사하는 앱에는 예제처럼 별도 내부망을 연결할 수 있다.

## 파일시스템과 볼륨

1. 일반 rootfs를 붙일 때 gofer가 mount 속성을 설정하지 못하면 **동일한 이미지**에서 파일 트리를 내보내
   EROFS를 만든다. 빌드할 때 읽기 전용 루트에 필요한 마운트 지점을 빈 디렉터리로 추가한다.
   기존 파일을 가리거나 이미지에 비밀 값을 포함하지 않는다.
2. 하위 마운트가 없는 전용 공유 디렉터리에는 `-v 이름:/대상:bind,nosuid,nodev,noexec`를 쓴다.
   읽기 전용 입력은 `:ro,bind`를 쓴다. Podman의 `--mount type=bind,bind-nonrecursive=true`도 경로에 쓸 수 있다.
   이름 있는 볼륨의 `--mount type=volume`에는 이 옵션을 적용할 수 없다.
   [gofer의 비재귀 처리 경로](https://github.com/google/gvisor/blob/release-20261207.4/runsc/cmd/sandboxsetup/gofer_mount.go#L493-L550)를 참고한다.
   Compose 제공자가 옵션을 걸러내면 먼저 Podman CLI로 검증한다.
3. 두 컨테이너에서 같은 파일을 각각 쓰고 다시 연다. `stat -c '%u:%g %a'`와 실제 소비자 계정으로
   읽기를 확인한다. 단일 매핑에서는 chown 성공 코드와 실제 소유자가 다를 수 있다.
4. 초기화 프로세스가 UID를 전환한다면 작업 경로는 게스트 tmpfs에 두고 공유 경로는 전용 하위 디렉터리에
   마운트한다. 별도 유닛이 입력만 가져오고 초기화 성공 후 필요한 출력만 내보낸다. 이 방식은 파일별 복사이며
   실시간 동기화가 아니다. DB·소켓·파일 잠금 공유에는 쓰지 않는다. 상태 저장소는 원래 서비스가 직접 소유한다.
5. 개인 키는 전용 볼륨에 두고 소비자는 읽기 전용으로 연결한다. `0600` 단일 소유자 파일은 다른 UID로
   실행하는 서비스가 직접 읽지 못한다. 필요하면 해당 소비자의 tmpfs로 전달한다. 자동 배포 전 키 갱신,
   실패 중간 상태, 재생성 후 복원, 종료 코드를 확인한다.
