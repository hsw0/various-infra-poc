# Envoy Gateway PoC 실행 예제

저장소 루트에서 작업한다. 먼저 `git status -sb`, `toolbox/Dockerfile`의 CMD와 STOPSIGNAL,
`compose.yaml`, [실행 안내](../../../../../docs/poc-infra.md)를 읽는다. 브랜치 이름만으로 초기화 방식을 판단하지 않는다.
기존 작업 트리와 macOS·Fedora의 Podman 설정을 보존한다.

| 확인한 구성 | 실행 경로 |
| --- | --- |
| `toolbox/bootstrap.up`, CMD `/init` | s6-overlay. 아래 기본 Compose 절차를 쓴다. |
| `toolbox/bootstrap.service`, CMD `/sbin/init` | systemd 자체를 검증할 때 [혼합 런타임 실험](systemd.md)을 따른다. |
| systemd 리비전에서 애플리케이션 E2E만 필요 | 해당 리비전에 `compose.docker.yaml`이 있으면 Docker에서 두 파일을 순서대로 지정한다. 이 경로는 Tini를 쓴다. |

## 기본 Compose

```bash
docker info --format '{{.CgroupDriver}} {{.CgroupVersion}} {{.SecurityOptions}} {{.Warnings}}'
docker compose version
df -h .
unset COMPOSE_FILE
dc=(docker compose -f compose.yaml)
# 과거 systemd 리비전에서 Docker로 Tini를 쓸 때만 두 번째 파일을 추가한다.
if test -f toolbox/bootstrap.service && test -f compose.docker.yaml; then
  dc+=(-f compose.docker.yaml)
fi
"${dc[@]}" --profile test config -q
"${dc[@]}" ps -a
```

다른 세션이 같은 프로젝트나 포트를 쓰는지 확인한다. 가능하면 기존 환경을 그대로 쓴다.
다른 실험용 컨테이너가 실행 중이면 측정에 어떤 영향을 미치는지 적는다. 프로젝트 이름만 바꿔서는 호스트 포트 충돌을 피할 수 없다.

Docker 데몬 계정이 작업 디렉터리를 읽지 못하면 아래처럼 공개 설정만 복사한다.
생성된 키나 kubeconfig는 복사하지 않는다. 설정 변경 후에는 새 디렉터리로 다시 복사한다.

```bash
export POC_CONFIG_ROOT="$(mktemp -d /tmp/eg-config.XXXXXXXX)"
tar cf - bootstrap/__main__.py bootstrap/*.sh gateway/config.yaml gateway/errors.lua config/resource config/kcp \
  mockidp/config.json valkey/valkey.conf tests/*.py | tar xf - -C "$POC_CONFIG_ROOT"
chmod -R a+rX "$POC_CONFIG_ROOT"
```

```bash
"${dc[@]}" up -d --build --wait --wait-timeout 180
"${dc[@]}" exec -T toolbox kubectl get gateway,httproute -n poc
"${dc[@]}" run --rm --no-deps -T tests
```

- s6 상태는 `docker compose exec -T toolbox /command/s6-rc -b -a list`로 확인한다.
  초기화 실패 시 `"${dc[@]}" logs --tail 80 toolbox kcp`를 확인하고 비밀 값은 출력에서 제외한다.
- Host provider의 알려진 `AddressNotAssigned`만으로 실패를 판정하지 않는다. 실제 경로 응답과
  tests 종료 코드, JWT 과부하 차단·복구, RLS 장애, OIDC 테넌트 분리 결과를 확인한다.
- rootless Docker에서 cgroup 드라이버가 `none`이면 Compose 메모리 설정이 실제로 적용되는지
  `/sys/fs/cgroup/memory.max`와 비교한다. sudo나 KVM 가용 여부도 세션마다 확인한다.
  Podman에서 PID 1과 메모리 한도를 따로 확인하려면
  [QEMU 게스트에서 toolbox만 실행한 기록](../../references/alternatives.md#qemu-게스트의-podman으로-toolbox만-검증하기)을 참고한다.
- 새로 만든 실험을 종료할 때는 `"${dc[@]}" --profile test down`을 사용한다.
  `down -v`는 키·kcp·Valkey 상태도 삭제한다. 공유 환경에서는 다른 세션의 컨테이너와 빌드 캐시를 보존한다.

## 결과 보고

커밋, 런타임과 버전, 변경한 파일을 기록한다. 이미지 빌드·로딩·서비스 준비·테스트에 걸린 시간은 단계별로 적는다.
어떤 경로에서 어떤 서비스까지 검증했는지 밝힌다. 혼합 실험의 성공 범위는 kcp·toolbox·볼륨 소비자까지다.
전체 Compose 통과는 해당 구성에서 tests를 실제 실행해 종료 코드를 확인한 경우에만 보고한다.
