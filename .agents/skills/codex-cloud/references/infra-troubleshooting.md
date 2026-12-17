# 스타터킷의 중첩 Docker 점검

저장소 루트에서 명령을 실행한다. 앱 컨테이너의 상태는 `bash scripts/codex-cloud.sh compose ps -a`로 본다. 엔진이 시작되지 않았거나 설정 파일을 아직 준비하지 못했을 때는 아래처럼 바깥 Docker부터 확인한다.

```bash
engine="envoygateway-cloud-$(printf '%s' "$PWD" | sha256sum | cut -c1-12)"
outer() { docker --host unix:///var/run/docker.sock "$@"; }
inner() { docker --host "unix://$PWD/local/codex-cloud/socket/docker.sock" "$@"; }
outer inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$engine"
outer logs --tail 40 "$engine"
inner info --format 'storage={{.Driver}} cgroup={{.CgroupDriver}}'
```

## 엔진과 파일 마운트

- `Cannot connect`가 나오면 경로와 Docker 소켓을 확인한다. `prepare`가 만든 `local/codex-cloud/socket/docker.sock`은 이 체크아웃에서만 쓴다. 다른 경로에서 만든 소켓이나 kubeconfig를 복사하지 않는다.
- `Unsupported Codex Cloud ID map`이 나오면 실행 환경의 UID/GID 매핑이 [엔진 초기화](../../../../scripts/codex-cloud-init.sh)에서 예상한 값과 다르다. 호스트의 subuid 개수만 보고 판단하지 않는다. 권한 검사나 TLS 검증을 끄지 않는다.
- `address already in use`이면 probe에 나온 소유자와 현재 체크아웃 해시를 대조한다. `Existing engine uses ...`가 나오면 기존 엔진의 볼륨 이름과 `CODEX_CLOUD_DATA_VOLUME`이 다르다. 처음 사용한 값을 복원한다. 기본값은 `$engine-data`다. 하나의 데이터 볼륨을 두 엔진에 동시에 연결하지 않는다.
- `Cannot read ...`이나 오래된 설정이 보이면 호스트의 원본과 `local/codex-cloud/config-root`가 가리키는 디렉터리를 확인한다. [공개 설정 내보내기](../../../../scripts/export-config.sh)에서 허용한 파일만 복사한다. 실행기는 사본을 해시별 디렉터리에 두고 두 엔진의 같은 절대 경로에 마운트한다. 설정, realm, HTTPRoute, 초기화 파일을 바꿨으면 해당 `up`을 다시 실행한다. `init`은 저장된 설정 사본을 쓴다. `test`는 현재 테스트 소스만 별도 사본으로 준비한다.

## 이미지와 인증서

- Docker Hub에서 엔진 이미지를 가져오지 못하면 바깥 Docker의 네트워크와 인증을 확인한다. 안쪽 Docker에서 이미지를 pull하거나 Dockerfile의 HTTPS ADD를 실행할 때 인증서 오류가 나면 엔진의 신뢰 저장소를 확인한다. `CODEX_PROXY_CERT`는 엔진 컨테이너를 만들 때 읽는 공개 프록시 CA 파일이다.
- 빌드 중 RPM, pnpm, uv 등에서 인증서 오류가 나면 `CODEX_BUILD_CA`를 확인한다. 기본값은 `/etc/ssl/certs/ca-certificates.crt`다. 시스템 루트와 프록시 CA를 함께 담은 PEM 파일이어야 한다. [빌드용 설정](../../../../compose.build-ca.yaml)의 `build_ca`는 공개 CA를 빌드 중에만 전달하는 BuildKit 마운트다. 개인 키를 넣지 않는다.
- HTTPS 데모를 확인할 때는 앞의 두 CA와 별개로 `up`이 복사한 `local/codex-cloud/ca.pem`을 신뢰하도록 설정한다. Cloud 셸에서 보낸 요청이 프록시와 외부 DNS를 거치지 않게 한다.

```bash
curl --http3-only --noproxy '*' --cacert local/codex-cloud/ca.pem \
  --resolve httpbun.poc.localhost:8443:127.0.0.1 --max-time 15 \
  -fsS -o /dev/null -w 'HTTP/%{http_version} %{http_code}\n' https://httpbun.poc.localhost:8443/get
```

## 느린 빌드와 기동 오류

- 로그가 `exporting layers`에서 멈춘 것 같으면 빌드 명령이 아직 실행 중인지 확인한다. 이미 끝났다면 종료 코드를 본다. 남은 디스크 용량은 `df -h .`로, 남은 inode 수는 `df -i .`로 확인한다.
- `fuse-overlayfs`에서 `inner system df`나 `inner buildx du`로 캐시 크기를 조회하면 안쪽 Docker가 여러 레이어의 파일을 훑는다. 캐시가 많으면 조회 명령을 중단한 뒤에도 엔진의 메모리 사용량이 계속 늘 수 있다. 빌드 중에는 두 명령을 실행하지 않는다. 조회가 꼭 필요하면 빌드가 끝난 뒤 `/sys/fs/cgroup/memory.current`와 `/sys/fs/cgroup/memory.max`를 비교해 메모리 여유를 먼저 확인한다.
- `no space left on device`가 나면 추가 빌드를 멈추고 어느 엔진에서 공간을 썼는지 확인한다. 안쪽 Docker의 이미지, 빌드 캐시, DB와 앱 볼륨은 바깥 Docker에서 모두 하나의 데이터 볼륨으로 보인다. 전역 prune이나 볼륨 삭제를 자동화하지 않는다.
- `memory.current`에는 파일 캐시도 포함된다. 메모리 사용량이 `memory.max`에 가까워지거나 `memory.events`의 `max` 횟수가 늘었다는 이유만으로 빌드를 중단하지 않는다. 종료 코드 137이나 `Killed`가 보이면 실행 전후의 `oom_kill` 증가량과 해당 컨테이너의 `State.OOMKilled`를 함께 본다. `cgroup=none`에서는 Compose의 `mem_limit`이 실제로 적용된다고 가정하지 않는다.
- `Startup stopped at [단계]`가 나오면 해당 단계에서 처음 발생한 오류를 찾아 `compose ps -a` 결과와 대조한다. `[sso]`에서 멈췄다면 `bash scripts/codex-cloud.sh compose logs --tail 60 keycloak postgres ad`로 로그를 확인한다. `[seed]`에서는 실행 로그의 GSH 출력과 Grouper 로그를 함께 본다. Gateway에 `AddressNotAssigned`가 표시돼도 이 메시지만으로 실패를 판정하지 않는다. 실제 리스너 상태와 통합 테스트 결과를 확인한다.
- Grouper나 SCIM UI가 Keycloak을 기다리면 `bash scripts/codex-cloud.sh compose exec -T toolbox poc-runtime verify-issuers`를 실행한다. 이 명령은 Gateway를 통해 두 발급자를 확인한다. 처음 부팅할 때 `world`를 설정하기 전에는 Keycloak이 `starting`으로 보일 수 있다. `[sso]` 단계가 끝날 때까지 기다린다. 초기화를 마친 전용 환경에서는 요청받았을 때만 [전체 재기동 검사](../../../../docs/testing.md#재시작-후-복구)를 실행한다.
- `up core`만 실행했다면 RLS와 SSO가 빠져 있다. 전체 Gateway 테스트에는 `up gateway-tests`가 필요하다. HTTP/2만 통과하면 curl에 HTTP3 기능이 있는지, UDP 8443이 공개돼 있는지, 프록시를 우회하는지 확인한다.

## 공간이 부족할 때

32GiB 바깥 디스크에 기존 스택을 보관하고 나니 16GiB가 남았다. 모든 빌드 캐시를 유지하면 `fuse-overlayfs`에서도 SCIM 이미지 압축을 풀 공간이 부족했다. 다음 절차에서는 현재 체크아웃의 안쪽 Docker만 사용한다.

- 여유 공간이 20GiB 미만이면 [실행기](../../../../scripts/codex-cloud.sh)의 `up backstage`와 `up all`은 기본 전용 엔진이 비어 있는지 확인한다. 이미지·컨테이너·볼륨과 BuildKit 캐시 마운트(`exec.cachemount`)가 모두 없을 때만 `compact=true`를 선택한다. 20GiB는 실행 경로를 고르는 기준이다. 가용 공간이 매우 적으면 이 절차로도 실패할 수 있다.
- `[build] Release package downloads, keep installed Backstage layers`와 `[build] Release remaining package downloads`에서 패키지 다운로드용 캐시 마운트만 정리한다. 설치된 의존성과 이미지 레이어는 보존한다. 도중에 다른 빌드를 병행하지 않는다.
- 몇 분 동안 캐시 ID와 크기만 보일 수 있다. `df -h .`와 `df -i .`로 여유 공간과 남은 inode 수가 늘어나는지 확인하면서 같은 세션에서 기다린다. `Total:`과 다음 `[build]` 또는 `[init]` 로그가 나오면 정리가 끝난 상태다.

`[init]`이 시작됐다면 포털은 이미지 7개, 전체 환경은 9개를 빌드한 상태다. **같은 체크아웃에서 코드와 빌드 입력을 바꾸지 않았고 이미지도 지우지 않은 경우에만** 중단된 대상에 맞춰 초기화를 재개한다.

| 중단된 대상 | 재개 명령 |
| --- | --- |
| 직원 포털 | `POC_PREBUILT=1 bash scripts/codex-cloud.sh up backstage` |
| 전체 기동과 게이트웨이 검사 | `POC_PREBUILT=1 bash .agents/skills/codex-cloud/scripts/verify.sh all` |

`POC_PREBUILT`를 셸에 영구 설정하지 않는다. 이미지가 누락됐거나 소스가 바뀌었다면 여유 공간을 확보한 뒤 일반 명령으로 빌드한다.

## 빈 환경 재현

다른 환경을 유지해야 한다면 별도 체크아웃을 준비한다. 체크아웃마다 같은 호스트 포트를 쓰므로 먼저 다른 스택이 포트를 점유하지 않는지 확인한다. 새 체크아웃에서 probe를 실행해 같은 이름의 엔진 컨테이너와 데이터 볼륨이 모두 없는지 살핀다. `CODEX_CLOUD_DATA_VOLUME`이 기존 볼륨을 가리키지 않는지도 확인한다. 검증 명령의 첫 `prepare`에서 안쪽 Docker의 이미지·컨테이너·볼륨 수가 모두 0인지 기록한다. 바깥 Docker의 `docker:29.10.2-dind-rootless` 이미지 캐시는 안쪽 Docker의 앱 이미지 캐시와 구분한다.
