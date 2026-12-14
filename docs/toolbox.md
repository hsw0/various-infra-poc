# AlmaLinux 10 Toolbox

`./start.sh toolbox`는 다른 서비스나 초기화 작업 없이 Toolbox만 실행한다. 로컬 일반 계정 `tester`로 셸에 접속할 수 있다.
[s6-overlay](poc-infra.md#toolbox)가 `sshd -D`를 관리한다. 도메인에 가입하면 SSSD가 키탭을 읽고 AD 계정을 조회한다. systemd와 cgroup 위임은 필요 없다.
가입 명령은 호스트 자격 증명을 표준 입력으로 받아 실행한다. 키탭, SSH 호스트 키, 홈 디렉터리는 볼륨에 보관한다.
SSSD 캐시는 `/var/lib/sss`의 tmpfs에 있다. 재시작 후 첫 사용자 조회에는 AD 연결이 필요하다.
초기화 명령은 호스트의 [bootstrap/bin](../bootstrap/bin/)에서 읽는다. 스크립트를 수정하면 이미지를 다시 빌드하지 않고 다음 실행부터 반영할 수 있다.

```sh
./start.sh toolbox
docker compose exec --user tester --workdir /home/tester toolbox bash
```

Toolbox에는 PostgreSQL 17 클라이언트(`psql`, `pg_dump` 등)와 `kubectl`이 있다. PostgreSQL 서버는 별도 컨테이너에서 실행한다. 이미지 빌드 시 시스템 패키지를 먼저 설치하고, PGDG와 Kubernetes 공식 DNF 저장소는 각 패키지를 설치하는 단계에서만 사용한다.

`./start.sh limits`로 Valkey를 시작한 뒤 호스트에서 `docker compose exec toolbox poc-runtime valkey-admin`을 실행하면 관리자 셸이 열린다. 일반 계정 `tester`에는 관리자 비밀번호를 읽을 권한이 없다. [Valkey 설정과 점검 명령](poc-infra.md#valkey-영속화)

AD 초기화가 끝나면 저장소 루트에서 도메인에 가입하고 사용자로 로그인한다.

```sh
./start.sh ad
awk '{print $2}' .local/samba-admin | docker compose exec -T toolbox join-domain -U admin
docker compose exec --user nobody toolbox toolbox-ssh alice
```

마지막 명령은 터미널에서 Alice의 AD 암호를 받아 티켓을 발급하고 SSH 셸을 연다. 암호는 `.local/demo-accounts`에 있다.
다른 데모 계정도 짧은 AD 로그인 이름을 지정하면 된다. 셸에서 `id`와 `pwd`로 계정과 홈을 확인하고 `exit`로 돌아온다.
이 방식은 호스트 포트를 추가로 열지 않는다.

가입 후 `awk '$1 == "alice@example.org" {print $2}' .local/demo-accounts | bash test/toolbox-ssh.sh`로
티켓이 없는 접속의 거부와 Alice의 원격 사용자·홈 디렉터리를 검사할 수 있다.

## macOS 또는 Linux의 SSH 클라이언트로 접속

호스트의 OpenSSH와 Kerberos 클라이언트를 직접 쓰려면 아래 명령으로 로컬 접속을 켠다.
이 구성은 루프백의 2222번을 SSH로, 1088번을 AD KDC로 전달한다.
AD 포트 설정이 바뀌므로 Compose가 DC를 재생성할 수 있다. 이후 Compose 명령에도 같은 두 파일을 사용한다.

```sh
export COMPOSE_FILE=compose.yaml:toolbox/host-access.yaml
./start.sh ad
export KRB5_CONFIG="$PWD/toolbox/host-krb5.conf"
export KRB5CCNAME="FILE:$PWD/.local/toolbox-ticket"
kinit alice@DIRECTORY.POC.TEST
docker compose exec -T toolbox cat /var/lib/poc/toolbox/ssh_host_ed25519_key.pub |
  awk '{print "toolbox.directory.poc.test", $1, $2}' >.local/toolbox-known-hosts
ssh -o 'ProxyCommand=nc 127.0.0.1 2222' -o HostKeyAlias=toolbox.directory.poc.test \
  -o UserKnownHostsFile=.local/toolbox-known-hosts -o StrictHostKeyChecking=yes \
  -o GSSAPIAuthentication=yes -o GSSAPIDelegateCredentials=no alice@toolbox.directory.poc.test
kdestroy
```
