# Envoy Gateway PoC 실행 예제

일반 Docker Compose에서 s6 Toolbox와 Gateway를 시작하는 예제다. Codex Cloud에서는 [중첩 Docker 절차](../../SKILL.md)를 따른다.

저장소 루트에서 작업한다. [실행 안내](../../../../../docs/poc-infra.md)에는 s6 Toolbox와 macOS에서 Podman Machine을 사용하는 방법이 있다.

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

Docker 데몬 계정이 작업 디렉터리를 읽지 못하면 아래처럼 공개 설정만 복사한다.
생성된 키나 kubeconfig는 복사하지 않는다. 설정 변경 후에는 새 디렉터리로 다시 복사한다.

```bash
export POC_CONFIG_ROOT="$(mktemp -d /tmp/eg-config.XXXXXXXX)"
tar cf - bootstrap/*.py bootstrap/*.sh gateway/config.yaml config \
  mock-idp valkey/valkey.conf tests/*.py bootstrap/bin/poc-init bootstrap/bin/poc-runtime ad grouper/mounts grouper/templates mail keycloak/mounts postgres backstage/mounts | tar xf - -C "$POC_CONFIG_ROOT"
chmod -R a+rX "$POC_CONFIG_ROOT"
```

```bash
./start.sh gateway-tests
"${dc[@]}" exec -T toolbox kubectl get gateway,httproute -n poc
"${dc[@]}" run --rm --no-deps -T tests
```

- s6 상태는 `docker compose exec -T toolbox /command/s6-rc -b -a list`로 확인한다.
  초기화 실패 시 `"${dc[@]}" logs --tail 80 toolbox kcp`를 확인하고 비밀 값은 출력에서 제외한다.
- Host provider의 알려진 `AddressNotAssigned`만으로 실패를 판정하지 않는다. 실제 경로 응답과
  tests 종료 코드, JWT 과부하 차단·복구, RLS 장애, OIDC 테넌트 분리 결과를 확인한다.
- rootless Docker에서 cgroup 드라이버가 `none`이면 Compose 메모리 설정이 실제로 적용되는지
  `/sys/fs/cgroup/memory.max`와 비교한다. sudo나 KVM 가용 여부도 세션마다 확인한다.
- 새로 만든 실험을 종료할 때는 `"${dc[@]}" --profile test down`을 사용한다.
  `down -v`는 키·kcp·Valkey 상태도 삭제한다. 공유 환경에서는 다른 세션의 컨테이너와 빌드 캐시를 보존한다.

## 결과 보고

커밋, 런타임과 버전, 변경한 파일을 기록한다. 이미지 빌드·로딩·서비스 준비·테스트에 걸린 시간은 단계별로 적는다.
검증에 사용한 경로와 확인을 마친 서비스 범위를 밝힌다.
전체 Compose 통과는 해당 구성에서 tests를 실제 실행해 종료 코드를 확인한 경우에만 보고한다.
