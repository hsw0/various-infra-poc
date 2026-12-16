# PoC 통합 테스트

셸 스크립트는 저장소 루트에서 아래 명령으로 검사한다.

```sh
git ls-files -z '*.sh' | xargs -0 shellcheck
git ls-files -z '*.sh' | xargs -0 shfmt -d
editorconfig-checker -ignore-defaults
./test/start-progress.sh
bash test/config-export.sh
```

저장소 루트에서 `./start.sh all`을 실행한 뒤 같은 Compose 프로젝트로 테스트한다. 별도 프로젝트 이름을 썼다면 `COMPOSE_PROJECT_NAME`을 같은 값으로 설정한다.
Codex Cloud에서 `bash scripts/codex-cloud.sh up all`을 사용했다면 호스트 테스트도 같은 Docker 엔진을 지정한다.

```sh
export DOCKER_HOST="unix://$PWD/local/codex-cloud/socket/docker.sock"
export COMPOSE_FILE=compose.yaml:compose.build-ca.yaml:compose.cloud.yaml
export POC_CONFIG_ROOT="$(cat local/codex-cloud/config-root)"
```

테스트 계정은 `.local/`에서 읽는다. TLS 공개 인증서는 실행 중인 Toolbox에서 가져온다.

[게이트웨이 테스트](gateway.md)는 HTTPRoute와 OIDC 로그인, kcp 권한, 부하 차단과 복구를 확인한다. [Toolbox SSH 테스트](toolbox.md)는 AD 도메인에 가입한 다음 실행한다.

## 재시작 후 복구

`./start.sh all`이 끝난 다음 전용 테스트 환경에서 `python3 test/recovery.py`를 실행한다. 서비스가 모두 준비됐는지 확인한 뒤 전체 서비스를 무작위 순서로 하나씩 대기 시간 0초로 재시작한다. DB도 재시작하므로 진행 중인 다른 작업이 없어야 한다.
같은 재시작 순서를 쓰려면 `--seed` 뒤에 출력된 숫자를 넣는다. 각 서비스의 상태와 주요 경로가 복구될 때까지 기다린다. 테스트는 초기화 명령을 호출하지 않는다.
한 서비스만 다시 보려면 `python3 test/recovery.py --only postgres`처럼 실행한다. 실행 전후에 전체 서비스를 확인한다. PostgreSQL을 재시작할 때는 DB 준비 검사 후 Aspire가 Keycloak에 로그인 요청을 등록하고 로그인 화면으로 리다이렉트하는지 2초 간격으로 세 번 연속 확인한다. Keycloak의 발급자 정보 조회는 기존 DB 연결이 끊어진 상태에서도 성공할 수 있다.

초기화가 끝난 전용 환경에서 전체 서비스를 함께 껐다 켜려면 `python3 test/recovery.py --stack`을 실행한다. Compose로 전체를 정지한 뒤 기존 컨테이너를 그대로 시작한다. 실행 전후에 같은 컨테이너 ID로 응답을 확인한다. Grouper와 SCIM UI, Backstage가 Keycloak의 `world` 로그인으로 리다이렉트하는지도 검사한다.

### 의존 서비스가 늦게 시작하는 경우

Compose의 시작 순서는 실행 편의를 위한 설정이다. 빈 볼륨에 인증서, 키탭, DB 역할과 스키마를 만드는 최초 초기화와 이미 초기화한 서비스의 재연결을 구분한다.

- `python3 test/recovery.py --late-keycloak`은 Keycloak을 중지하고 Backstage만 다시 시작한다. 준비 상태가 200일 때도 로그인 요청이 실패하는지 확인한다. Keycloak을 다시 켠 뒤에는 로그인 리다이렉트 복구와 Backstage 시작 시각을 함께 검사한다. 시작 시각은 이전과 같아야 한다. 이어서 `node test/backstage-smoke.cjs alice`로 로그인과 인증된 조회를 확인한다.
- kcp 연결이 끊기면 Envoy가 기존 설정으로 계속 응답할 수 있다. kcp를 15초 이상 중지했다가 다시 켜고 HTTPRoute 조회가 돌아오면 `docker compose exec -T toolbox /poc/.venv/bin/python - < tests/verify_reload.py`로 **새 설정 반영과 복원**을 확인한다.
- Valkey가 늦을 때는 RLS가 시작한 후 Valkey를 켜고 `/quota` 응답과 RLS 시작 시각을 확인한다. 이 검사는 별도 quota 연결을 여는 짧은 순간에 Valkey가 다시 끊기는 경우까지 보장하지 않는다.
- PostgreSQL을 재시작하면 `node test/scim-ui.cjs`와 Backstage 조회 검사를 다시 실행한다. SCIM 서버의 상태 응답은 DB 쿼리를 실행하지 않는다. Grouper의 DB·LDAP 연결은 `./test/directory.sh`로 확인한다.

DB가 처음부터 없으면 Backstage 플러그인의 마이그레이션, SCIM UI의 스키마 검사, Grouper 웹앱 초기화가 실패할 수 있다. SCIM UI는 시작할 때 Keycloak 발급자 정보도 읽는다. 이 경로는 실행 중인 연결 풀이 끊겼다가 복구되는 경우와 다르다. 배포 환경에서는 초기화 실패 시 프로세스가 종료되는지, 웹 서버만 살아 있는지 먼저 확인한다.

| 의존 관계 | 준비 상태만으로 판단하기 어려운 부분 | 복구 확인 방법 |
| --- | --- | --- |
| Backstage → PostgreSQL | DB 없이 시작하면 플러그인 초기화가 실패하고 HTTP 서버만 남을 수 있다. OIDC 재시도는 DB 초기화를 대신하지 않는다. | 준비 상태와 인증 후 Catalog, 그룹 조회를 모두 확인한다. |
| Backstage → Grouper WS | 조회는 다음 요청에서 다시 연결한다. 가입과 결재는 응답이 유실돼도 반영됐을 수 있다. | 목록을 다시 읽고 신청 이력을 확인한다. 쓰기 요청은 자동 재전송하지 않는다. |
| Gateway → extension | 소켓이 복구돼도 실패한 설정 변환이 자동으로 반복된다는 보장은 없다. | 중단 중 변경한 오류 페이지가 복구 직후 반영되는지 먼저 확인하고 새 설정 변경도 검사한다. |
| Keycloak → AD, mock-idp | 발급자 조회만으로 LDAP 바인드와 데모 로그인을 확인할 수 없다. | `node test/oidc.cjs`로 두 로그인 방식을 검사한다. |
| Headlamp → kcp, Aspire → Keycloak | 웹 화면이 열려도 API 권한 검사나 인증 요청 등록이 실패할 수 있다. | Gateway 테스트에서 사용자별 HTTPRoute 조회와 Aspire 로그인 요청을 검사한다. |
| Mailpit, relay | 웹 화면이나 TCP 포트가 열려도 전달이 끝난 것은 아니다. | `python3 test/smtp.py`로 두 발신자를 확인한다. relay의 재전송과 중복 가능성은 [워크플로](workflows.md)를 참고한다. |

복구 후 [게이트웨이 테스트](gateway.md), `./test/directory.sh`와 `node test/oidc.cjs`로 로그인과 권한이 유지되는지 확인한다.

## 지연이 사라진 뒤에도 장애가 이어지는지 확인하기

`./start.sh all`이 끝난 전용 로컬 환경에서 다른 부하 테스트를 멈추고 실행한다. [지연 복구 테스트](../test/metastability.py)는 요청 한도를 쓰는 경로와 SCIM 조회에 의도적으로 지연을 준다.

```sh
uv run --frozen --package tests python test/metastability.py
```

같은 부하를 유지한 채 일시적인 장애가 끝난 뒤에도 오류나 긴 대기열이 남는지 살핀다. `httpx2`로 400ms마다 익명 `/quota`, SCIM 사용자 한 명 조회, 대조군 HTTPbun `/get`을 병렬 호출한다. 응답 지연과 관계없이 다음 요청은 예정된 시각에 시작한다.

- Valkey의 `fault` 계정으로 명령 처리를 8초 동안 일시 정지한다. 이때 SCIM과 HTTPbun은 정상이어야 한다.
- PostgreSQL의 `scim_users` 테이블에 8초간 배타 잠금을 걸고 트랜잭션을 롤백한다. SCIM 연결의 잠금 대기가 실제로 발생하는지 관찰한다. 이때 `/quota`와 HTTPbun은 정상이어야 한다.

두 상황을 번갈아 두 번씩 재현한다. 지연이 풀린 직후 4초의 상태 코드와 이어지는 8초간의 응답을 따로 기록한다. 마지막 20회가 모두 200이고 각 경로의 p95가 초기 p95의 3배와 250ms 중 큰 값 이내여야 한다. SCIM DB 연결이 5개 이하로 돌아오고 잠금 대기도 없어야 한다. 이 기준은 로컬 실험용이며 임계 부하나 장기 안정성을 보장하지 않는다.

### Codex Cloud에서 관찰한 결과

중첩 Docker와 `fuse-overlayfs`에서 21개 서비스를 실행하고 시드 `273141879`로 재시작했다. 첫 실행에서는 kcp가 재시작되자 Toolbox의 인증 정보가 만료되고 mock-metrics의 루프백 연결이 끊겼다. [워크스페이스 서비스 계정과 내부 서비스 DNS](poc-infra.md)로 바꾼 뒤 같은 순서로 다시 실행하니 초기화 없이 모두 복구됐다. kcp는 12.2초, 가장 오래 걸린 Grouper와 Grouper WS는 각각 25.9초가 걸렸다.

PostgreSQL 재시작 뒤 Keycloak이 이미 끊어진 연결을 사용해 Aspire 로그인 요청이 일시적으로 실패했다. DB만 다시 시작한 별도 실험에서 로그인 리다이렉트가 세 번 연속 성공할 때까지 11.7초가 걸렸다. 이 시간에는 응답 확인 간격도 포함된다.

| 8초 지연 조건 | 지연 중 관측 구간 16건 | 지연 직후 4초간 10건 | 이어지는 8초간 20건 |
| --- | --- | --- | --- |
| Valkey 명령 정지 | 두 번 모두 `/quota` 503 16건 | 첫 실험은 429 1건, 다음 실험은 429 2건. 나머지는 200 | 두 번 모두 200 20건 |
| SCIM 사용자 테이블 잠금 | 두 번 모두 SCIM 타임아웃 14건, 200 2건 | 두 번 모두 200 10건 | 두 번 모두 200 20건 |

잠금 중에는 SCIM 연결 5개 중 4개가 대기했고 복구 후에는 연결 4개, 대기 0개였다. 네 번의 복구 구간에서 세 경로의 총 240건이 모두 성공했다. 이 조건에서는 장애가 지속되지 않았다. Valkey가 응답을 재개한 직후에는 잠시 한도 초과가 관찰되므로 첫 응답 한 건으로 회복 여부를 판정하지 않는다.

## Slack 알림

`go test relay/src/main.go relay/src/main_test.go`는 모의 Slack API로 봇 인증 헤더와 채널 ID, 추가·제거 알림, 중복 수신,
Slack 오류 및 속도 제한 처리를 확인한다.

`test/esb-membership.gsh`는 지정한 Change Log 레코드를 Grouper ESB 소비자로 다시 처리한다. 봇 토큰이 없는 별도의
테스트 relay를 준비한 뒤 아래 두 환경 변수를 지정한다. `ESB_TEST_SEQUENCES`에는 실제 DB에서 선택한 순번을 오름차순으로 넣는다.
테스트 relay 로그에는 네 대상 그룹의 AD 멤버십 변경만 나타나야 한다.

```sh
docker compose exec -T grouper-web tee /tmp/esb-test.properties < grouper/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/grouper-loader.properties >/dev/null
docker compose exec -T grouper-web tee /tmp/esb-membership.gsh < test/esb-membership.gsh >/dev/null
docker compose exec -T -e ESB_TEST_URL -e ESB_TEST_SEQUENCES grouper-web \
  /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/esb-membership.gsh
```

## 디렉터리와 관리자 권한

`./test/container-filesystems.sh`는 각 서비스의 읽기 전용 루트 파일시스템과 tmpfs, 초기화 스크립트와 설정의 읽기 전용 마운트를 확인한다.

`python3 test/keycloak-world.py`는 임시 사용자로 미정의 속성 쓰기와 관리자 이벤트 본문을 검사한 뒤 사용자를 삭제한다.
이메일은 AD에서만 관리하므로 `minji.kim` 계정에 확인 메일을 보내고 Mailpit에 새 메시지가 도착했는지 확인한다.

`python3 test/keycloak-reconcile.py`는 world 이벤트 보존 기간을 변경하고 YAML을 재적용해 원래 설정이 복원되는지, 로컬 그룹과 realm ID가 유지되는지
확인한다.

`docker compose exec -T ad python3 - < test/gmsa.py`로 gMSA 준비 상태를 확인한다. 테스트가 임시 gMSA와 사용자 두 명을
만든다. 인증서를 검증하는 LDAPS 연결로 지정된 사용자만 관리 암호를 읽을 수 있는지 검사한다. 테스트가 끝나면 임시 계정을 모두 삭제한다.

PostgreSQL 초기화 SQL은 `./test/postgres-init.sh`로 검증한다. 실행 중인 PostgreSQL 컨테이너에 별도 소켓을 쓰는 임시 클러스터를 만들고
DB와 스키마의 소유자, 인코딩, 문자 분류, 정렬을 대조하고 DB와 역할에 `search_path` 설정이 없는지 확인한다. 초기화를 두 번 실행해 SCIM 워크스페이스 수와 Backstage의 알림 뷰 조회 권한도 확인한다.

`./test/directory.sh`는 호스트의 Python 3, Docker Compose와 컨테이너의 GSH를 사용한다. AD 호환성 그룹에서 Authenticated Users가
제외됐는지 확인한다. Keycloak Admin API와 Grouper Subject API에서 직원 20명의 프로필과 멤버십을 받아 명단과 대조한다. AD 관리 그룹의 Keycloak 역할,
Grouper wheel 권한, 직원 전원의 네 가지 권한 신청 자격도 확인 대상이다.

`uv run --package bootstrap python -m unittest discover -s test -p test_directory_memberships.py`는 LDAP 모의 연결에서 마지막 팀원의 이동과 기존 설치 갱신을 재현한다. 수동 멤버십이 보존되는지, 연결이 끊겼을 때 재시도하는지 본다.

`./test/ldap-group-list.sh`는 데모 AD에 임시 팀을 만들고 `Grouper Admin`의 유일한 멤버인 `admin`을 잠시 뺀 뒤 30초 주기 예약 작업을 기다린다.
새 팀과 Alice의 멤버십, wheel 권한 회수를 확인한다. 관리자 멤버십을 복원한 뒤에는 Grouper에서도 임시 팀이 삭제되는지 살핀다.

## 서비스 기동 없이 실행하는 회귀 테스트

저장소 루트에서 다음 명령을 실행한다. SMTP 테스트는 임시 디렉터리에서만 인증서를 교체한다.

```sh
uv run --package bootstrap python -m unittest discover -s test -p 'test_*.py'
bash test/smtp-renewal.sh
bash test/config-export.sh
bash test/start-progress.sh
node --test test/workflow-notifications.mjs
(cd loadshed && go test ./...)
```

Python 테스트는 조직 이동과 Gateway 인증서 갱신 중단을 재현한다. Node.js 24 테스트는 알림 전송이나 이력 저장이 실패한 뒤에도 다음 수신자에게 전달되는지 확인한다. 설정 내보내기 검사에는 Docker Compose가 필요하다.

## 브라우저

`node test/backstage-smoke.cjs alice`는 Keycloak 로그인, 계정 설정, Grouper의 SSO, Catalog·Search 조회,
Scalar 명세 5개 표시와 테스트 요청을 확인한다. 같은 계정으로 여러 번 실행할 수 있다.

`node test/backstage.cjs alice access:VPN`은 실제 Grouper 가입 신청을 만든다. 본인 승인 거부, Bob의 승인과 멤버십 반영,
신청자와 승인자의 알림을 검사한다. 결재 직후 목록 조회를 한 번 실패시켜 처리 결과가 유지되는지도 확인한다.
마지막 인자로 `reject`를 주면 반려 이력과 알림을 확인한다.
아직 해당 그룹에 가입하거나 신청하지 않은 계정을 사용한다.

`python3 test/service-code.py`는 서비스별 실행 파일과 애플리케이션 코드의 소유자가 `0:0`이고 그룹과 기타 사용자의 쓰기 권한이 없는지 확인한다.

Node.js, Playwright와 Chromium을 사용한다. 아래 명령은 테스트 의존성을 임시 디렉터리에 설치한다. Chromium 경로가 다르면 `CHROMIUM`을 설정한다.

```sh
test_deps=$(mktemp -d)
npm install --prefix "$test_deps" playwright@1.62.1
export NODE_PATH="$test_deps/node_modules"
export CHROMIUM=/usr/bin/chromium

node test/world-admin.cjs
node test/master-admin.cjs
node test/oidc.cjs
node test/mail.cjs
python3 test/smtp.py
node test/scim-ui.cjs
node test/backstage-smoke.cjs alice
```

결재 테스트는 실제 신청서를 만들고 최종 멤버십을 확인한다. 새 설치에서 신청과 승인을 순서대로 실행한다. 승인 대기 목록 캐시가 갱신되는 데 최대 5분이 걸릴 수 있다.

```sh
node test/workflow.cjs minji.kim Reporting
node test/workflow.cjs bob Reporting
node test/workflow.cjs minji.kim VPN
node test/workflow.cjs bob VPN minji.kim
```

새 설치에서 회의실 예약 신청 전후의 권한을 다음 순서로 비교한다. GSH 검사는 예약 권한과 관리 권한을 각각 판정한다. 경비 결재의 경계 금액과 두 종류의 Grouper 속성도 확인한다.

```sh
docker compose exec -T grouper-web sh -c 'cat > /tmp/resource-permissions.gsh' < test/resource-permissions.gsh
gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
docker compose exec -T -e ROOM_PHASE=before grouper-web "$gsh" /tmp/resource-permissions.gsh
node test/workflow.cjs minji.kim RoomAAccess
node test/workflow.cjs bob RoomAAccess
node test/workflow.cjs minji.kim ExpenseAccess
node test/workflow.cjs bob ExpenseAccess minji.kim
docker compose exec -T -e ROOM_PHASE=after grouper-web "$gsh" /tmp/resource-permissions.gsh
node test/resource-form.cjs
```

Alice의 VPN 가입과 권지원의 ExpenseAccess 가입을 승인한 상태에서 `node test/expense.cjs`를 실행한다.
Alice의 멤버십 조회, 운영비 접수, 한도 경계, 본인 결재 거부, 승인·반려 및 중복 처리 거부를 브라우저에서 검사한다.

`node test/group-menus.cjs`는 Alice, 데이터 부서의 김민지, 그룹 관리자인 Bob으로 차례로 로그인해
기본 Grouper 화면의 부서별 즉시 가입 목록과 Bob이 관리하는 그룹을 확인한다.

## Kerberos 암호화 유형과 EL10

### EL10 위임 가입

실행 중인 PoC에서 아래 Bash 명령을 실행한다. Toolbox 이미지로 임시 클라이언트를 띄우고 DC를 DNS 서버로 지정한다.
가입 계정은 무작위 이름의 테스트 OU에서만 컴퓨터 생성 권한을 받는다. 비밀번호는 표준 입력으로 전달한다.

```bash
(
  set -eu -o pipefail
  dc=$(docker compose ps -q ad)
  network=$(docker inspect -f '{{range $name, $net := .NetworkSettings.Networks}}{{$name}}{{end}}' "$dc")
  dns=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$dc")
  label=el10$(openssl rand -hex 4)
  docker compose build toolbox
  docker compose create --no-recreate toolbox
  image=$(docker inspect -f '{{.Image}}' "$(docker compose ps -aq toolbox)")
  docker run -d --name "$label" --hostname "$label.directory.poc.test" --network "$network" --dns "$dns" \
    -v "$PWD/test:/test:ro,z" --entrypoint sleep "$image" infinity
  trap 'docker rm -f "$label" >/dev/null' EXIT
  trap 'docker compose exec -T ad python3 - delete "$label" <test/el10-join-ou.py; docker rm -f "$label"' EXIT
  docker compose exec -T ad python3 - create "$label" <test/el10-join-ou.py |
    docker exec -i "$label" bash /test/el10-join.sh "$label"
)
```

### KDC 암호화 유형

MIT Kerberos 개발 헤더와 C 컴파일러가 있는 Linux에서 아래와 같이 빌드한다. 실행 예시는 호스트와 PostgreSQL 컨테이너의 아키텍처 및 glibc ABI가 호환되는 경우다.
테스트 프로세스 전용 설정은 RC4를 요청할 수 있도록 허용한다. AES128과 AES256은 성공해야 하고 RC4는 KDC에서 거부해야 한다.

```sh
test_bin=$(mktemp)
cc -Wall -Wextra test/kdc-enctypes.c -o "$test_bin" $(krb5-config --cflags --libs krb5)
for enctype in aes128 aes256 rc4; do
  docker compose run --rm --no-deps -T --entrypoint /kdc-test \
    -v "$test_bin:/kdc-test:ro" -v "$PWD/test/krb5-test.conf:/krb5-test.conf:ro" \
    -e KRB5_CONFIG=/krb5-test.conf postgres "$enctype" < .local/samba-admin || exit 1
done
```

EL10의 AD 가입 절차는 [도메인 가입 문서](domain-join.md)에 있다. 가입을 검증할 때는 `test/sssd.conf`의 SSSD 설정을 사용했다. 클라이언트의
`/etc/sssd/sssd.conf`는 root 소유, 권한 `0600`으로 설정한다.
