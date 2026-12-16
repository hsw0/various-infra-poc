# Codex Cloud에서 채택하지 않은 실행 경로

2026-12-12에 x86-64 Cloud에서 진행한 실험이다. 전체 스택을 비교한 세션의 CPU 할당량은 4개,
메모리는 16 GiB였고 `/dev/kvm`은 없었다. 다른 세션에서 같은 제약이 있다고 가정하지 않는다.

## 비교 조건

Envoy Gateway PoC의 systemd 리비전에서 이미지 8개를 준비했다. 빌드와 다운로드는 측정에서 제외했다.
게스트는 EROFS에 담은 아카이브를 읽고 빈 tmpfs 위의 Podman overlay 저장소에 차례로 로드했다.
서비스별 네트워크 네임스페이스와 DNS를 따로 구성하고 컨테이너별 cgroup 제한을 껐다.
시작 시간은 호스트의 단조 시계로 기록했다. 아래 값은 배타 실행한 단일 표본이며 평균값이 아니다.

| 환경 | 이미지 8개 로드 | 관측 결과 |
| --- | ---: | --- |
| runsc systrap, 전체 스택이 한 샌드박스 안에 있음 | 82.08초 | 이후 38.50초에 7개 서비스 기동. JWT·RLS·OIDC 테스트 통과 |
| UML 7.3.4, 메모리 8 GiB, 단일 CPU | 171.17초 | kcp 종료 코드 139, bootstrap 실패 |
| QEMU 10.0.13 TCG, Linux 7.3.4, 메모리 8 GiB, 4 vCPU | 400.18초 | CRD 적용 도중 외부 대기 루프 종료. E2E 미확인 |

전체 gVisor 비교에서는 toolbox 권한과 네트워크, kcp TLS 이름, 테스트 init 설정을 실험용 사본에서 조정했다.
혼합 구성은 kcp·Toolbox·공유 볼륨 소비자까지 검증했다. 당시 설정과 실행 도구는 [systemd 실험 리비전](https://github.com/hsw0/envoygateway-standalone-poc/blob/f05b00dca9bb6506869d72f3d352b4358fe06044/.agents/skills/codex-cloud/examples/envoy-gateway/systemd.md)에 있다.

## User Mode Linux

- Debian UML 6.12.113의 initramfs에서 crun의 `pivot_root`가 EINVAL을 반환했다.
  tmpfs로 복사하고 `switch_root`를 호출하자 단일 컨테이너가 기동했다.
- 7.3.4에서는 `VFS: Finished mounting rootfs on nullfs`를 확인했다. 별도 루트 전환 없이 컨테이너를 실행했다.
  [Linux 7.0의 마운트 구현](https://github.com/torvalds/linux/blob/v7.0/fs/namespace.c)을 참고한다.
- 두 커널 모두 전체 스택에서 UML의 호스트 메모리 매핑 오류가 발생했다. 기존 gVisor 인스턴스를 끈 후
  7.3.4로 재측정해도 `syscall_stub_dump_error`와 ENOMEM이 재현됐다.
  한 호스트 `uml-userspace` 프로세스에서 최대 62,275개 매핑을 관측했고 `vm.max_map_count`는 65,530이었다.
  OOM kill 카운터는 증가하지 않았다. **매핑 수 한도가 유력한 원인이지만 한도 도달은 직접 관측하지 못했다.**
- 게스트 sysctl로 호스트 프로세스의 한도를 바꿀 수 없다. 재검증할 때는 호스트에서 해당 프로세스별
  `/proc/<pid>/maps` 행 수와 `memory.events`를 함께 기록한다. 이 환경에서는 한도 변경 권한이 없었다.

## QEMU 시스템 에뮬레이션

KVM 없이 `-machine pc,accel=tcg -cpu max -smp 4 -m 8192`를 사용했다.
커널 부팅은 약 7초였고 이미지 로딩이 대부분의 시간을 차지했다. 준비 검사 60회가 끝날 때도
kcp는 CRD를 적용 중이었다. QEMU가 이 앱을 실행할 수 없다는 결론은 내리지 않았다.

- Gateway 이미지 한 개의 로딩 시간은 기본 설정에서 약 60.5초, 단일 스레드 TCG·1 vCPU·256 MiB TB 캐시 조합에서 94.5초,
  `-cpu max,erms=off`에서 54.8초였다. 여러 옵션을 함께 바꾼 표본에서 단일 원인을 추정하지 않는다.
- virtio-blk에 연결한 XFS 디스크에서 같은 이미지가 약 59.2초 걸렸다. 전체 비교는 비용 대비 이득이 작아
  중단했다. XFS 전체 로드나 서비스 준비 시간은 측정하지 않았다. runsc 실험에서는 XFS와 루프 장치를 사용할 수 없었다.
- KVM이 제공되거나 미리 채운 별도 Podman 디스크를 스냅샷으로 재사용할 수 있을 때 재검토한다.
  [Podman 6.2.1 Linux amd64 공급자](https://github.com/containers/podman/blob/v6.2.1/pkg/machine/qemu/options_linux_amd64.go)는
  `-accel kvm -cpu host`를 설정한다. 이 버전의 `podman machine`은 TCG 자동 전환을 제공하지 않았다.

### QEMU 게스트의 Podman으로 toolbox만 검증하기

별도 세션에서는 호스트의 cgroup이 읽기 전용이라 메모리 한도와 PID 1 동작을 VM에서 확인했다.
kcp는 호스트의 Docker에 두고 Linux 6.12.117 게스트에서 Podman 6.2.1과 crun, conmon을
root로 직접 실행했다.

1. 호스트에서 `docker create`와 `docker export`로 toolbox의 루트 파일시스템을 tar로 준비했다.
   `qemu-system-x86_64`에 `-machine pc,accel=tcg -cpu max -smp 3 -m 4608`과
   `-drive file=toolbox.tar,if=virtio,format=raw,readonly=on`을 주고 커널과 initramfs를 부팅했다.
2. initramfs에서 crun의 `pivot_root`가 `EINVAL`로 실패해 루트를 tmpfs로 복사한 뒤
   BusyBox의 `switch_root`로 전환했다. cgroup v2를 `/sys/fs/cgroup`에 마운트하고
   `tar -xf /dev/vda -C /tool`로 아카이브를 풀었다.
3. 게스트에서 `kcp.poc.svc.cluster.local`을 `127.0.0.1`로 지정하고 socat으로
   `127.0.0.1:443`을 QEMU 사용자 네트워크의 호스트 주소 `10.0.2.2:6443`에 연결했다.
   실험용 kcp의 `admin.kubeconfig`만 게스트에 전달하고 실험 후 사본을 폐기한다.
4. `podman --storage-driver vfs run`에 `--network=host`(게스트 네트워크), `--read-only`,
   `--memory 384m --memory-reservation 96m`을 지정했다. tar에는 이미지 설정이 빠지므로
   Dockerfile과 Compose를 보고 환경 변수, 시작 명령, tmpfs와 볼륨을 직접 지정했다.
   s6 버전은 `S6_READ_ONLY_ROOT=1`, `--tmpfs /run:exec,mode=755`, `--rootfs /tool /init`을 사용했다.

systemd 버전은 bootstrap 유닛이 `active (exited)`에 도달했다. s6 버전은 PID 1이 `s6-svscan`이었고
`podman stop`으로 SIGTERM을 보낸 뒤 종료 코드는 0이었다. 두 버전 모두 `memory.max`가
`402653184`(384 MiB)였고 `kubectl`로 HTTPRoute 8개를 조회했다. Podman Compose와 전체 스택의
E2E는 이 실험에서 검증하지 않았다.

## 호스트 런타임과 systemd 우회 실험

- Docker Engine 29.9.2가 rootless, cgroup v2, 드라이버 `none`으로 실행됐다. `writable-cgroups=true`는 거부됐고
  `/sys/fs/cgroup`은 읽기 전용이었다. 등록된 runsc는 20260413.0이었다. Docker의 `--runtime`은 임의 절대 경로를
  거부했다. 별도 데몬은 설정 검증을 마쳤으나 agent에 subuid가 없어 RootlessKit 단계에서 실패했다.
- rootless Podman 6.2.1과 crun은 `--systemd=always`로 PID 1까지 실행했지만 `/init.scope` 생성에서 EACCES를 받았다.
  `--cgroups=disabled`도 해결하지 못했다. `ignore_chown_errors`는 이미지 로드에만 도움이 됐다.
- Tini 자식인 systemd 257 `--user`도 init.scope 쓰기가 필요했다. tmpfs에 빈 디렉터리와
  `cgroup.procs`를 만들어도 커널 cgroup 계층으로 인식되지 않았다. `SYSTEMD_SUPPORT_SCOPE=0`과
  `SYSTEMD_SUPPORT_SLICE=0`도 효과가 없었다. [v257 소스](https://github.com/systemd/systemd/blob/v257/src/core/cgroup.c#L4270-L4286)를 참고한다.
- 전체 스택을 runsc 안에 넣어 테스트는 통과했지만 네트워크와 스토리지 운영 부담이 컸다.
  호스트에서 미리 gzip을 풀면 게스트 로드가 45.22초까지 줄었다. 압축 해제 시간과 추가 디스크 사용량은 별도다.
- `SIGRTMIN+3`(37)을 전달했지만 toolbox가 유예 시간 8초와 45초 안에 종료되지 않아 SIGKILL이 필요했다.
  로그에서 runsc 호출은 확인했다. PID 1이 실제로 신호를 받았는지, 종료가 왜 늦어졌는지는 확인하지 못했다.

## 2026-12-12 추가 실험 — UML 매핑 회수와 kind v0.33.0

### 커널을 빌드하지 않고 UML 매핑 회수하기

Debian linux.uml 6.12.113에서 게스트 RAM 512 MiB, UBD 스왑 512 MiB를 사용했다.
게스트의 cgroup v2에서 memory 컨트롤러를 켜고 전용 하위 그룹으로 시험 프로세스를 옮겼다.
익명 메모리에서 8 KiB 간격으로 4 KiB 페이지 80,000개를 쓰고 같은 값을 다시 읽었다.
호스트의 vm.max_map_count는 65,530이었다. 호스트 프로세스별 /proc/PID/maps를 약 0.3초 간격으로 세었다.

| 게스트 설정 | 관측 최대 매핑 수 | 결과 |
| --- | ---: | --- |
| memory.high 기본값 | 63,187 | stub ENOMEM, 종료 139 |
| memory.high 96 MiB | 24,474 | 80,000개 검증, 종료 0 |

두 실행 모두 oom_kill은 0이었다. 별도 실험에서 24,576페이지를 쓴 뒤 해당 그룹의
`memory.reclaim`에 `64M`을 쓰자 같은 호스트 프로세스의 매핑이 24,627개에서 7,612개로 줄었다.
다시 읽으면 24,627개로 돌아왔고 값이 보존됐다. 스왑은 게스트 안에서 활성화했다.
memory.high는 바이트 기준의 회수·지연 장치다. 매핑 수 상한을 보장하지 않으며 96 MiB는 이 합성 시험에만 해당한다.
전체 스택에서 매핑이 많은 프로세스와 회수 비용을 따로 측정한다.

### kindest/node:v1.37.0 단일 노드

- 기본 rootless Docker 29.9.2는 cgroup 드라이버가 none이고 systemd 위임이 없어 kind가 중단됐다.
- QEMU 10.0.13 TCG, 4 vCPU, 8 GiB, Linux 6.12.117, Docker 27.5.1 overlay2와
  cgroupfs에서 노드 Ready, API /readyz ok, CoreDNS 두 개와 local-path-provisioner Running을 확인했다.
  호스트에서 저장한 노드 이미지를 virtio 블록 장치로 전달했다. 외부 통신과 앱 배포는 미검증이다.
- runsc 20261207.4 systrap 내부 cgroup v2와 EROFS 위에서 Docker vfs를 사용했다.
  node0 아래에 cpu0~3 링크와 단일 NUMA 노드의 meminfo를 보완하자 kubelet이 CPU 4개를 인식했다.
  실험용 FIFO로 /dev/kmsg를 대신하고 일부 sysctl 파일을 모의 구현했다. containerd native snapshotter,
  cgroupfs, MemoryQoS 및 cgroupsPerQOS 비활성화, enforceNodeAllocatable 빈 목록을 사용했다.
  실제 커널 로그나 자원 격리가 보장되지 않는다. 컨트롤 플레인 4개와 /readyz는 정상이었다.
  임시 ptp CNI 설정 후 Ready였지만 경로 추가가 거부됐고 kindnet과 kube-proxy는 iptables와
  conntrack 문제로 실패했다. 테스트에 CoreDNS와 일반 파드 통신이 필요하면 이 구성을 사용할 수 없다.

### UML에서 s6 기반 전체 스택 기동 실패

**판정 기준은 저장소의 기본 시간 제한이다.** UML 6.12.113에서 `bootstrap/kcp.sh`의
Workspace API 조회가 기본 60초 안에 성공하지 못해 toolbox가 종료됐다. 이 시점에 실패로 판정한다.
이미지 로드와 서비스 기동이 겹쳤으므로 기동 시간만 따로 측정한 결과로 보지 않는다.
Gateway와 RLS는 기동하지 못했고 JWT·부하 차단·복구·OIDC 통합 테스트는 실행하지 못했다.
kind에서는 kcp를 제외하고 kube-apiserver가 API를 제공한다. kubeadm과 API 서버의 기본 시간 제한,
일반 파드 통신은 별도로 검증한다.

#### 실험 환경

기준은 `2ad99c8`이다. 호스트 Docker에서 Compose의 고정 이미지 5개를 받고 gateway, toolbox, tests를
빌드했다. AlmaLinux 저장소에서 인증서 검증이 실패하면 Dockerfile이 받는
`--secret id=build_ca,src=/etc/ssl/certs/ca-certificates.crt`에 신뢰할 CA 번들을 지정한다.
이미지를 서비스별 로컬 태그로 저장했다. 게스트에서 이 태그를 가리키는 Compose 덮어쓰기 파일을
사용하고 `pull_policy: never`와 `--no-build`로 원격 다운로드를 막았다.

- Debian UML 6.12.113, 1 CPU, RAM 6 GiB, UBD에 ext4 7 GiB와 스왑 2 GiB를 준비했다.
  initramfs에서 Docker 27.5.1의 루트 파일시스템을 tmpfs에 풀고 switch_root로 전환했다.
  전용 hostfs 디렉터리를 읽기 전용으로 연결해 이미지와 공개 설정만 전달했다.
  UML 메모리 파일과 UBD 디스크를 같은 tmpfs에 놓으면 할당량을 공유하므로 여유 공간을 확인한다.
- 게스트에서 cgroup v2를 마운트하고 스왑을 켰다. Docker는 overlay2와 cgroupfs를 사용했다.
  nftables에서 NAT 테이블 생성이 거부되어 게스트의 iptables, ip6tables, save, restore 명령을
  legacy 버전으로 선택한 후 데몬을 시작했다. Compose는 v2.33.0이다.
- 게스트 cgroup 루트에서 memory 컨트롤러를 활성화하고 서비스별 상위 그룹을 만들어
  Compose의 `cgroup_parent`에 연결했다. kcp에는 210 MiB로 시작해 246 MiB까지 올렸다가
  호스트 매핑 수가 61,999개에 이르러 232 MiB로 낮췄다. mock-idp와 gateway에는 각각 210 MiB를 설정했다.
  스왑 사용량은 `memory.swap.current`, 재접근 비용은 `memory.stat`의 `pgmajfault`로 확인한다.
  배포판에 따라 호스트 프로세스 이름이 `linux.uml`일 수 있어 UML 부모 PID로 자식들을 구분한다.

#### 실패 후 진단 기록

- 게스트 사본에서만 대기를 300초, 요청 시간을 30초로 늘렸다. RBAC 초기화 중에는
  kcp-admin의 조회가 일시적으로 403을 반환했다. 이후 조회에 성공했지만 workspace.yaml 적용 중
  OpenAPI v2 다운로드가 32초를 넘겨 다시 실패했다.
- 진단용으로 서버 측 적용과 `--validate=false`를 시도했다. kcp 상위 그룹에서 `pgmajfault`가
  61만 회를 넘었다. 이후 게스트 콘솔과 mconsole이 응답하지 않았다. 매핑 한도 도달이나 OOM은
  관측하지 못했다. 지연과 응답 중단의 원인은 확정하지 못했다.
- Debian UML 7.3.4에서도 기존 디스크를 재사용해 별도로 진단했다. 게스트에서 NAT 테이블을
  만들 수 없어 Docker의 iptables와 IP 마스커레이드를 끄고 고정 IP와 extra_hosts를 사용했다.
  toolbox가 API를 기다리는 중에 종료했다. 이 실행은 기본 조건의 성공 여부를 판정하는 데 쓰지 않는다.
- 저장소의 Compose, 부트스트랩, 테스트 코드는 변경하지 않았다.

### 호스트 Docker의 runsc로 s6 기반 스택 검증

같은 `2ad99c8` 이미지에 Docker 29.9.2의 등록 런타임 runsc 20260413.0을 선택했다.
UML은 정지한 상태였다. 앱, 테스트 코드와 기본 시간 제한은 그대로 뒀다.

1. 모든 서비스에 `runtime: runsc`만 지정하면 toolbox의 60초 대기가 끝나고 종료 코드 1이 나왔다.
   Docker DNS 127.0.0.11이 질의를 거부했다. toolbox에서 kcp의 IP를 직접 지정한 /readyz는 HTTP 200이었다.
2. 새 프로젝트와 빈 볼륨에서 내부 브리지에 고정 IP와 extra_hosts를 지정했다.
   Gateway는 같은 브리지의 CoreDNS 1.14.6을 resolv.conf로 사용했다. hosts 플러그인에 서비스 이름과
   별칭을 등록했다. 이미지 빌드 없이 `compose up --wait`에 약 56초가 걸렸고 HTTPRoute 8개를 조회했다.
   그러나 tests의 `network_mode: service:gateway`로는 Gateway의 루프백에 닿지 않았다.
   Gateway 내부의 127.0.0.1:19001은 LIVE, tests 쪽은 연결 거부였다. 단위 테스트 4개가 통과한 뒤
   tests.verify의 40초 준비 검사가 실패했다.
3. 같은 프로젝트에서 Gateway와 RLS만 다시 만들었다. tests 이미지에서 꺼낸 /poc, Python 3.14 실행 파일과
   라이브러리, client-keys를 Gateway에 읽기 전용으로 마운트했다. Gateway 안에서 compose exec로
   tests의 세 명령을 차례로 실행했다. 단위 테스트 4개, JWT 검증, 과부하 429와 복구 200, RLS 중단 시
   503과 401, OIDC 테넌트·라우트별 한도를 확인했다. 테스트 실행은 36.5초, 종료 코드는 0이었다.

마지막 결과는 테스트 전용 샌드박스 구성에서 얻었다. Gateway가 테스트용 키에 접근할 수 있어
격리와 권한 검증에 쓰면 안 된다. 기본 Compose와 kind 네트워크는 여전히 실패로 판정한다.

### kcp를 제외한 UML 단일 노드 kind

runsc 스택을 내린 뒤 Debian UML 6.12.113을 RAM 3,550 MiB, ext4 6 GiB, 스왑 1,536 MiB로 부팅했다.
Docker 27.5.1, cgroupfs, overlay2, iptables-legacy를 사용했다. 노드 이미지를 로드한 뒤
`kind create cluster --name uml137 --image kindest/node:v1.37.0 --retain`을 실행했다.

- UML의 /proc/cpuinfo에 CPU 주파수가 없어 kubelet이 `could not detect clock speed`로 재시작했다.
  노드 안에서만 cpu MHz 행을 보완한 사본을 바인드 마운트했다. 값은 호스트에서 읽었으며
  게스트 성능 측정값으로 쓰지 않는다. kubelet을 다시 시작했고 kubeadm 제한 시간은 그대로 뒀다.
- kind 종료 코드 0, API /readyz ok, 노드 Ready를 확인했다. CoreDNS 두 개, kindnet, kube-proxy,
  local-path-provisioner가 모두 1/1 Running에 도달했다. 이 상태만으로 워크로드 성공을 판정하지 않는다.
- 이미지 로드와 첫 RBAC 적용이 겹쳤다. API 서버 컨테이너의 memory.high는 232 MiB,
  memory.swap.max는 0이었다. OpenAPI v2 조회가 기본 32초를 넘겼고 컨트롤러와 스케줄러가 재시작했다.
  이 배포는 실패다. 게스트에 스왑을 켜도 kubelet의 기본 정책에 따라 컨테이너 스왑이 금지될 수 있다.
- 이미지 로드 중 UML 타이머 인터럽트 카운터가 멈췄다. 해당 실험의 UML 커널 프로세스에만
  SIGALRM을 한 번 보낸 뒤 카운터와 로드가 다시 진행됐다. 무인으로 실행해도 안정적인지는 확인하지 못했다.

#### 이미지 로드 완료 후 단독 배포 재시도

API 서버 컨테이너의 memory.swap.max를 512 MiB, memory.high를 250 MiB로 조정하고
게스트 vm.page-cluster를 0으로 설정했다. 이미지 7개를 순서대로 가져온 뒤 같은 클러스터에서
/readyz 응답을 확인하고 [kind 배포 초안](https://github.com/hsw0/envoygateway-standalone-poc/pull/4)을
실행했다. 요청 시간 제한과 유효성 검사는 변경하지 않았다.

- 네임스페이스와 RBAC 적용, toolbox 1/1 Running을 확인했다. CRD 적용 중에도 노드는 Ready였다.
- toolbox의 CRD를 서버 측 적용하는 과정에서 API가 `Timeout: request did not complete within
  requested timeout - context deadline exceeded`를 반환했다. kubectl 종료 코드는 1이었다.
  /readyz는 이후에도 ok였지만 CRD 20개만 조회됐다. 원본에 들어 있는
  `envoyproxies.gateway.envoyproxy.io`는 개별 조회에서도 NotFound였다.
- 실패 직후 API 서버 cgroup의 pgmajfault는 누적 726,741회, oom_kill은 0이었다.
  호스트 프로세스의 매핑 수를 표본 조사했다. UML 자식 프로세스 하나에서 최대 63,801개를 관측했다.
  메모리 회수 비용이 컸지만 시간 초과의 단일 원인은 확인하지 못했다.

**kubeadm 초기화는 통과했지만 kcp 없이도 기본 API 요청이 시간 초과됐다.**
이 환경에서 UML kind 전체 스택은 실패다. 인증서 생성, Gateway와 RLS 기동, 통합 테스트에는 도달하지 못했다.
