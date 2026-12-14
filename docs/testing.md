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

## 디렉터리와 관리자 권한

`python3 test/keycloak-world.py`는 임시 사용자로 미정의 속성 쓰기와 관리자 이벤트 본문을 검사한 뒤 사용자를 삭제한다.
이메일은 AD에서만 관리하므로 `minji.kim` 계정에 확인 메일을 보내고 Mailpit에 새 메시지가 도착했는지 확인한다.

`python3 test/keycloak-reconcile.py`는 world 이벤트 보존 기간을 변경하고 YAML을 재적용해 원래 설정이 복원되는지, 로컬 그룹과 realm ID가 유지되는지
확인한다.

`docker compose exec -T ad python3 - < test/gmsa.py`로 gMSA 준비 상태를 확인한다. 테스트가 임시 gMSA와 사용자 두 명을
만든다. 인증서를 검증하는 LDAPS 연결로 지정된 사용자만 관리 암호를 읽을 수 있는지 검사한다. 테스트가 끝나면 임시 계정을 모두 삭제한다.

PostgreSQL 초기화 SQL은 `./test/postgres-init.sh`로 검증한다. 실행 중인 PostgreSQL 컨테이너에 별도 소켓을 쓰는 임시 클러스터를 만들고
DB와 스키마의 소유자, 인코딩, 문자 분류, 정렬을 대조하고 DB와 역할에 `search_path` 설정이 없는지 확인한다.

## 브라우저

Node.js, Playwright와 Chromium을 사용한다. 아래 명령은 테스트 의존성을 임시 디렉터리에 설치한다. Chromium 경로가 다르면 `CHROMIUM`을 설정한다.

```sh
test_deps=$(mktemp -d)
npm install --prefix "$test_deps" playwright@1.62.1
export NODE_PATH="$test_deps/node_modules"
export CHROMIUM=/usr/bin/chromium

node test/world-admin.cjs
node test/master-admin.cjs
node test/mail.cjs
node test/scim-ui.cjs
```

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
