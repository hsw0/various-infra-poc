# Codex Cloud에서 단일 노드 구성을 선택한 이유

## 저장소

Codex Cloud 호스트에서 vfs를 써서 이미지를 여러 단계로 빌드하면 레이어가 바뀔 때마다 파일을 복사하는 데 시간이 든다. 노드 안의 containerd가 `fuse-overlayfs` 스냅샷을 제공하므로 [BuildKit](../../../../scripts/k3s/buildkitd.toml)도 같은 소켓과 `k8s.io` 네임스페이스를 사용한다. [저장소 사용량을 확인할 때](../../../../docs/codex-cloud-k3s.md#이미지-저장소)는 실제 디스크 사용량과 캐시가 얼마나 오래 남는지 함께 살핀다.

## 실행 환경 비교

| 후보 | Codex Cloud에서 확인한 제약 |
| --- | --- |
| QEMU 소프트웨어 에뮬레이션 | KVM이 없는 환경에서는 큰 이미지의 전송과 압축 해제, 부팅 시간이 늘어난다. |
| User Mode Linux | 커널 선택, 파일 공유와 메모리 매핑 문제를 별도로 관리해야 한다. |
| systemd 기반 노드 이미지 | 호스트가 cgroup 하위 트리를 위임하지 않는 환경에서는 서비스 관리자부터 조정해야 한다. |
| 단일 k3s 노드 | k3s가 제공하는 containerd와 CoreDNS를 사용한다. crun은 cgroup 관리 없이 실행하고 실습 트래픽은 노드 안에 둔다. |

호스트의 가상화 지원이나 cgroup 위임 조건이 달라지면 워크로드와 빌드 캐시 상태를 같게 맞추고 동일한 기준으로 준비 시간을 다시 비교한다. [아키텍처 결정 기록](../../../../docs/adr/0011-k3s.md)에 현재 제약을 정리했다.

## k0s 단일 노드 실험

Codex Cloud에서는 k3s를 유지한다. k0s는 스냅샷 서비스와 스토리지 프로비저너를 따로 설치해야 했고, 노드를 처음 띄울 때 시간이 더 걸렸다. 두 환경 모두 Pod에서 `kubernetes.default.svc.cluster.local`을 조회할 수 있었다. PVC에 파일을 쓴 뒤 Pod를 교체하고 같은 파일을 읽는 시험도 통과했다.

| 배포판 | DNS와 스토리지가 준비되기까지 | 준비 직후 디스크 사용량 |
| --- | ---: | ---: |
| k3s v1.37.4+k3s1 | 48초 | 407 MiB |
| k0s v1.37.4+k0s.0 | 101초 | 795 MiB |

같은 rootless Docker 호스트에서 빈 볼륨으로 한 번씩 실행했다. 노드 컨테이너를 시작한 시점부터 CoreDNS와 Local Path Provisioner v0.0.38이 모두 준비될 때까지 시간을 쟀다. 시스템 이미지를 내려받는 시간도 포함돼 있어 네트워크 상태에 따라 결과가 달라진다.

디스크 사용량은 `du -sk`로 확인했다. k3s는 `/var/lib/poc`의 사용량을 기록했고, k0s는 `/var/lib/k0s`와 `/opt/cni`의 사용량을 더했다. 호스트에 내려받은 실행 파일과 실습 앱은 제외했다.

k0s를 다시 시험할 때는 다음 조건을 확인한다.

- `k0s controller --single`의 사전 검사에서 임시 cgroup을 만들 수 없었다. 이 실험에서만 `--ignore-pre-flight-checks`로 검사를 건너뛰고, k3s와 마찬가지로 kubelet의 사용자 네임스페이스 지원을 켜고 crun의 cgroup 관리를 껐다.
- [containerd 설정](https://github.com/k0sproject/k0s/blob/v1.37.4%2Bk0s.0/docs/runtime.md)에 [fuse-overlayfs 플러그인 v2.1.7](https://github.com/containerd/fuse-overlayfs-snapshotter/releases/tag/v2.1.7)을 연결했다. `restrict_oom_score_adj = true`를 설정해야 Pod를 만들 때 `/proc/self/oom_score_adj` 쓰기 권한 오류가 나지 않았다.
- `--iptables-mode=legacy`를 사용하고 kube-proxy의 `conntrack-max-per-core`를 `0`으로, kube-router의 `run-firewall`을 `false`로 설정했다. 기본 StorageClass는 [Local Path Provisioner](https://github.com/rancher/local-path-provisioner/tree/v0.0.38)로 만들었다.
- 기존 실습 노드와 함께 실행했을 때는 inotify 인스턴스 한도(사용자당 128개)에 가까워지면서 kube-proxy가 `fsnotify watcher init: too many open files` 오류로 재시작했다. 두 노드를 따로 실행하니 오류가 사라졌다.
