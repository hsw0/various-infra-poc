# PoC 통합 테스트

셸 스크립트는 저장소 루트에서 아래 명령으로 검사한다.

```sh
git ls-files -z '*.sh' | xargs -0 shellcheck
git ls-files -z '*.sh' | xargs -0 shfmt -d
editorconfig-checker -ignore-defaults
./test/start-progress.sh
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

## 브라우저

`node test/backstage-smoke.cjs alice`는 Keycloak 로그인, 계정 설정, Grouper의 SSO, Catalog·Search 조회,
Scalar 명세 5개 표시와 테스트 요청을 확인한다. 같은 계정으로 여러 번 실행할 수 있다.

`node test/backstage.cjs alice access:VPN`은 실제 Grouper 가입 신청을 만든다. 본인 승인 거부, Bob의 승인과 멤버십 반영,
신청자와 승인자의 알림을 검사한다. 마지막 인자로 `reject`를 주면 반려 이력과 알림을 확인한다.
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
