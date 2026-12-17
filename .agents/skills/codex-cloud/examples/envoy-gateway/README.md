# Envoy Gateway PoC 실행 예제

일반 Docker Compose에서 s6 Toolbox와 Gateway를 시작하는 예제다. Codex Cloud에서는 [중첩 Docker 절차](../../SKILL.md)를 따른다.

저장소 루트에서 작업한다. s6 Toolbox 사용법과 macOS에서 Podman Machine을 쓰는 방법은 [실행 안내](../../../../../docs/poc-infra.md)를 참고한다.

## 기본 Compose

```bash
docker info --format '{{.CgroupDriver}} {{.CgroupVersion}} {{.SecurityOptions}} {{.Warnings}}'
docker compose version
df -h .
unset COMPOSE_FILE
dc=(docker compose -f compose.yaml)
"${dc[@]}" --profile test config -q
"${dc[@]}" ps -a
```

다른 세션이 같은 프로젝트나 포트를 쓰는지 확인한다. 가능하면 기존 환경을 그대로 쓴다.
다른 실험용 컨테이너가 실행 중이면 측정에 어떤 영향을 미치는지 적는다. 프로젝트 이름만 바꿔서는 호스트 포트 충돌을 피할 수 없다.

Docker 데몬이 작업 디렉터리를 읽을 수 없으면 [공개 설정 내보내기](../../../../../scripts/export-config.sh)를 사용한다. 설정 변경 후에는 새 디렉터리로 다시 내보낸다.

```bash
config_root=$(mktemp -d /tmp/eg-config.XXXXXXXX)
bash scripts/export-config.sh "$config_root"
export POC_CONFIG_ROOT="$config_root"
```

```bash
./start.sh gateway-tests
"${dc[@]}" exec -T toolbox kubectl get gateway,httproute -n poc
"${dc[@]}" run --rm --no-deps -T tests
```

- s6 상태는 `docker compose exec -T toolbox /command/s6-rc -b -a list`로 확인한다.
  초기화에 실패하면 `"${dc[@]}" logs --tail 80 toolbox kcp`로 로그를 확인한다. 출력에서 비밀 값은 제외한다.
- Host provider에서 `AddressNotAssigned`가 표시되는 현상은 이미 알려져 있다. 이 메시지만 보고 실패로 판정하지 않는다.
  실제 경로로 보낸 요청의 응답과 tests 종료 코드, JWT 과부하 차단·복구, RLS 장애, OIDC 테넌트 분리 결과를 확인한다.
- rootless Docker에서 cgroup 드라이버가 `none`이면 Compose의 메모리 설정값을
  `/sys/fs/cgroup/memory.max`와 비교해 설정이 실제로 적용됐는지 확인한다. sudo나 KVM의 사용 가능 여부도 세션마다 확인한다.
- 새로 만든 실험을 종료할 때는 `"${dc[@]}" --profile test down`을 사용한다.
  `down -v`는 키·kcp·Valkey 상태도 삭제한다. 공유 환경에서는 다른 세션의 컨테이너와 빌드 캐시를 보존한다.

## 결과 보고

커밋, 런타임과 버전, 변경한 파일을 기록한다. 이미지 빌드·로딩·서비스 준비·테스트에 걸린 시간은 단계별로 적는다.
어떤 경로로 검증했고 어떤 서비스까지 확인했는지 밝힌다.
해당 구성에서 tests를 직접 실행하고 종료 코드를 확인한 경우에만 전체 Compose 검증을 통과했다고 보고한다.
