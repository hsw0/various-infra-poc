# Toolbox에서 계정과 서비스 점검하기

Toolbox는 관리 도구를 모아 둔 AlmaLinux 10.3 컨테이너입니다. 호스트에 `kubectl`이나 PostgreSQL 클라이언트를 설치하지 않고도 서비스를 점검할 수 있습니다. 포털을 시작하면 Toolbox도 함께 실행됩니다. **AD 계정으로 SSH에 접속할 때만 Toolbox를 도메인에 가입시킵니다.**

| 하려는 일 | 필요한 시작 명령 | 접속 방식 |
| --- | --- | --- |
| 리눅스 셸만 사용 | `./start.sh toolbox` | [로컬 계정 tester](#일반-계정으로-셸-열기) |
| 로그인과 홈 디렉터리 확인 | `./start.sh ad` | [Alice의 Kerberos 티켓으로 SSH](#alice로-ssh-접속하기) |
| 호스트에서 SSH 접속 확인 | `./start.sh ad`와 추가 포트 설정 | [macOS 또는 Linux의 SSH 클라이언트](#macos-또는-linux의-ssh-클라이언트로-접속) |
| 라우트와 인증서 확인 | `./start.sh core` | [관리자 점검 명령](#서비스-점검) |
| 요청 한도 확인 | `./start.sh limits` | [Valkey 점검](poc-infra.md#valkey-영속화) |
| 업무 도구와 로그인 확인 | `./start.sh backstage` | [Backstage와 Keycloak 점검](#서비스-점검) |

아래 명령은 저장소 루트에서 실행합니다. Podman을 쓸 때는 [설치 안내](setup.md#첫-실행)에 따라 `CONTAINER_ENGINE`을 설정하고 `podman compose`를 사용합니다. [Codex Cloud](poc-infra.md#codex-cloud)에서는 `./start.sh` 대신 `bash scripts/codex-cloud.sh up`, `docker compose` 대신 `bash scripts/codex-cloud.sh compose`를 씁니다.

## 일반 계정으로 셸 열기

```sh
./start.sh toolbox
docker compose exec --user tester --workdir /home/tester -e HOME=/home/tester toolbox bash
```

`id`와 `pwd`를 차례로 실행해 사용자 이름이 `tester`인지, 현재 디렉터리가 `/home/tester`인지 확인한 뒤 `exit`로 호스트 셸에 돌아옵니다. 이때는 Compose로 셸에 접속합니다. Toolbox만 실행하면 SSH 서버는 준비되지만 AD, kcp와 포털은 시작되지 않습니다.

## Alice로 SSH 접속하기

별도 [실습용 PC](domain-join.md)가 없어도 Toolbox 안에서 SSH 클라이언트와 서버를 함께 실행할 수 있습니다. 호스트에 포트를 열 필요가 없습니다. 이미 `backstage`를 실행했다면 첫 줄은 생략합니다.

```sh
./start.sh ad
awk '$1 == "admin" {print $2}' .local/samba-admin | docker compose exec -T toolbox join-domain -U admin
docker compose exec -T toolbox id alice
```

[가입 스크립트](../toolbox/image/join-domain)는 먼저 `adcli testjoin`으로 도메인 가입 상태를 확인합니다. 가입이 필요할 때만 표준 입력으로 받은 관리자 암호를 사용해 가입합니다. 이어서 SSSD를 재시작합니다. 첫 조회에 실패하면 잠시 뒤 호스트에서 `docker compose exec -T toolbox id alice`를 다시 실행합니다. Alice의 UID와 그룹이 보이면 로그인합니다.

```sh
docker compose exec --user nobody toolbox toolbox-ssh alice
```

[로그인 스크립트](../toolbox/image/login)가 `kinit` 프롬프트를 열면 `.local/demo-accounts`에서 `alice@example.org`의 암호를 확인해 입력합니다. [SSH 서버](../toolbox/image/sshd.conf)는 Kerberos 티켓으로만 인증합니다. 셸에서 `id -un`을 실행하면 `alice`가, `pwd`를 실행하면 `/home/alice`가 나와야 합니다. `exit`로 셸을 종료하면 임시 티켓도 사라집니다.

로컬 Docker에서 결과를 자동으로 검사하려면 도메인 가입 후 아래 명령을 실행합니다. [검사 스크립트](../test/toolbox-ssh.sh)는 티켓 없이 접속하면 거절되는지 확인합니다. 로그인 후에는 사용자 이름과 홈 디렉터리를 확인합니다.

```sh
awk '$1 == "alice@example.org" {print $2}' .local/demo-accounts | bash test/toolbox-ssh.sh
```

### 사용자를 찾지 못할 때

```sh
docker compose ps ad toolbox
docker compose logs --tail 40 toolbox
docker compose exec -T toolbox /command/s6-rc -b -a list
docker compose exec -T toolbox adcli testjoin -D directory.poc.test -S dc.directory.poc.test \
  -K /var/lib/poc/toolbox/krb5.keytab
docker compose exec -T toolbox id alice
```

| 결과 | 다음 조치 |
| --- | --- |
| Toolbox가 `healthy`인데도 `testjoin`에 실패합니다. | 상태 검사는 `sshd` 프로세스만 확인합니다. AD가 준비됐는지 확인하고 위의 `join-domain` 명령을 다시 실행합니다. [SSSD](../toolbox/image/sssd.run)는 머신 keytab이 생길 때까지 기다립니다. |
| `testjoin`은 성공하지만 `id`가 실패합니다. | [SSSD 설정](../toolbox/image/sssd.conf)에 따라 짧은 이름 `alice`로 조회합니다. 재시작 직후에는 SSSD가 AD에 연결될 때까지 기다렸다가 다시 조회합니다. |
| `id`는 성공하지만 SSH 로그인이 거절됩니다. | 위의 `toolbox-ssh alice`로 새 티켓을 받습니다. `kinit`에 실패하면 [실습 계정](setup.md#로컬-계정과-tls)의 암호와 도메인 컨트롤러(DC)의 시각을 확인합니다. |

SSH 호스트 키와 머신 keytab은 `poc_state`에, 홈 디렉터리는 `toolbox_home`에 남습니다. SSSD 캐시는 `/var/lib/sss`의 tmpfs에 있어 Toolbox를 재시작하면 비워집니다.

## 서비스 점검

아래 `exec` 명령은 Toolbox의 기본 사용자로 실행합니다. 이 사용자는 `root:gateway` 워크스페이스의 관리자이며 서비스 키 볼륨에도 접근할 수 있습니다. **신뢰하는 로컬 환경에서만 실행하세요. 콘솔 출력에 인증 정보가 포함돼 있으면 공유하지 마세요.**

`core` 이상에서는 [kcp 워크스페이스](poc-infra.md#kcp-워크스페이스)의 기본 네임스페이스 `poc`에서 리소스를 확인합니다. [호스트용 kubeconfig](poc-infra.md#호스트에서-kcp-kubeconfig-꺼내기)를 복사하지 않고도 [사내 앱과 로그인 정책](poc-infra.md#사내-앱의-라우트와-로그인-정책) 목록을 볼 수 있습니다.

```sh
docker compose exec -T toolbox kubectl get components.portal.syscall.io,accesspolicies.portal.syscall.io -o name
docker compose exec -T toolbox kubectl get gateway,httproute,service,endpointslice
docker compose exec -T toolbox egctl x status httproute -n poc
docker compose exec -T toolbox sh -c 'kubectl get gateway example -o yaml | yq ".spec.listeners[].port"'
docker compose exec -T toolbox poc-runtime gateway-cert | openssl x509 -noout -dates
```

`backstage`를 시작한 뒤 아래 명령을 차례로 실행합니다. 첫 번째 명령은 Keycloak의 두 realm(`master`, `world`)에서 발급자 주소를 확인하고 두 번째는 Grouper가 로그인 화면으로 리다이렉트하는지 확인합니다.

```sh
docker compose exec -T toolbox poc-runtime verify-issuers
docker compose exec -T toolbox poc-runtime wait-grouper
docker compose exec -T toolbox poc-runtime wait-backstage
```

마지막 명령은 Backstage가 준비 상태 확인 요청에 HTTP 200을, 로그인하지 않은 사용자의 `/api/groups` 요청에 HTTP 401을 반환할 때까지 기다립니다. 두 응답 모두 정상입니다. 로그인한 직원의 신청 내역은 브라우저에서 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 열어 확인합니다.

[Toolbox 이미지](../toolbox/image/Dockerfile)에는 PostgreSQL 17 클라이언트, `egctl`, `kubectl`, `jq`, `yq`, `valkey-cli` 등이 들어 있습니다. [점검 스크립트](../bootstrap/bin/poc-runtime)는 실행 시 읽기 전용으로 마운트합니다. PostgreSQL 서버는 별도 서비스인 `postgres`에서 실행합니다.

## macOS 또는 Linux의 SSH 클라이언트로 접속

호스트의 OpenSSH와 Kerberos 클라이언트를 검증할 때만 [추가 포트 설정](../toolbox/host-access.yaml)을 사용합니다. 로컬에 `kinit`, `kdestroy`, `nc`와 GSSAPI를 지원하는 OpenSSH가 필요합니다. 먼저 위 절차에 따라 Toolbox를 도메인에 가입시킵니다.

두 포트 모두 루프백에만 열립니다. SSH는 TCP 2222, KDC는 TCP·UDP 1088을 사용합니다. 포트 설정이 바뀌면 Compose가 Toolbox와 DC를 다시 만들 수 있으므로 열려 있는 연결을 먼저 종료합니다. 같은 셸에서 이후에 실행하는 Compose 명령도 같은 설정 파일을 사용합니다.

```sh
export COMPOSE_FILE=compose.yaml:toolbox/host-access.yaml
./start.sh ad
(
  export KRB5_CONFIG="$PWD/toolbox/host-krb5.conf"
  export KRB5CCNAME="FILE:$PWD/.local/toolbox-ticket"
  kinit alice@DIRECTORY.POC.TEST || exit 1
  trap 'kdestroy' EXIT
  docker compose exec -T toolbox cat /var/lib/poc/toolbox/ssh_host_ed25519_key.pub |
    awk '{print "toolbox.directory.poc.test", $1, $2}' >.local/toolbox-known-hosts
  ssh -o 'ProxyCommand=nc 127.0.0.1 2222' -o HostKeyAlias=toolbox.directory.poc.test \
    -o UserKnownHostsFile=.local/toolbox-known-hosts -o StrictHostKeyChecking=yes \
    -o GSSAPIAuthentication=yes -o GSSAPIDelegateCredentials=no alice@toolbox.directory.poc.test
)
```

괄호 안의 명령은 실습 전용 티켓과 [KDC 주소](../toolbox/host-krb5.conf)를 사용합니다. SSH 접속을 끝내면 실습 티켓을 폐기합니다. 추가 포트를 닫고 기존 포털 구성으로 돌아가려면 `unset COMPOSE_FILE`을 실행한 뒤 `./start.sh backstage`를 다시 실행합니다. 파일 설정을 해제한 뒤 컨테이너를 다시 만들어야 포트가 닫힙니다.
