# Toolbox에서 계정과 서비스 점검하기

Toolbox는 관리 도구를 모아 둔 AlmaLinux 10.3 컨테이너입니다. **실습 클러스터의 [관리자 권한](#서비스-점검)이 있으므로 셸 접근을 제한하세요.** 호스트에 `kubectl`이나 PostgreSQL 클라이언트를 설치하지 않고도 서비스를 점검할 수 있습니다. 포털을 시작하면 Toolbox도 함께 실행됩니다. **AD 계정으로 SSH에 접속할 때만 Toolbox를 도메인에 가입시킵니다.**

| 하려는 일 | 필요한 시작 명령 | 접속 방식 |
| --- | --- | --- |
| 리눅스 셸만 사용 | `./start.sh toolbox` | [로컬 계정 tester](#일반-계정으로-셸-열기) |
| 로그인과 홈 디렉터리 확인 | `./start.sh ad` | [Alice의 Kerberos 티켓으로 SSH](#alice로-ssh-접속하기) |
| 라우트와 인증서 확인 | `./start.sh core` | [관리자 점검 명령](#서비스-점검) |
| 요청 한도 확인 | `./start.sh limits` | [Valkey 점검](poc-infra.md#valkey-영속화) |
| 업무 도구와 로그인 확인 | `./start.sh backstage` | [Backstage와 Keycloak 점검](#서비스-점검) |

명령은 저장소 루트에서 실행합니다. SSH와 KDC 포트는 호스트에 공개하지 않습니다.

## 일반 계정으로 셸 열기

```sh
./start.sh toolbox
./poc exec toolbox su - tester
```

위 명령은 Kubernetes의 `exec`로 Toolbox 안에 셸을 엽니다. `id`로 사용자 이름이 `tester`인지, `pwd`로 현재 디렉터리가 `/home/tester`인지 확인하세요. `exit`를 입력하면 호스트 셸로 돌아옵니다. `toolbox`만 실행하면 SSH 서버는 준비되지만 AD와 포털은 시작되지 않습니다.

## Alice로 SSH 접속하기

별도 [실습용 PC](domain-join.md)가 없어도 Toolbox 안에서 SSH 클라이언트와 서버를 함께 실행할 수 있습니다. 호스트에 포트를 열 필요가 없습니다. 이미 `backstage`를 실행했다면 첫 줄은 생략합니다.

```sh
./start.sh ad
awk '$1 == "admin@example.org" {print $2}' .local/demo-accounts | ./poc exec toolbox join-domain -U admin
./poc exec toolbox id alice
```

[Toolbox Pod](../toolbox/config/deployment.yaml)의 `hostnameOverride`는 `toolbox.directory.poc.test`입니다. [가입 스크립트](../toolbox/image/join-domain)는 `hostname -f`로 이 이름을 읽고 AD에 등록합니다. SSH 클라이언트도 같은 호스트 이름으로 Kerberos 서비스 티켓을 요청합니다.

`adcli testjoin`이 성공하면 기존 가입 정보를 그대로 씁니다. 표준 입력으로 받은 관리자 암호는 가입할 때만 사용합니다. 가입 스크립트가 SSSD를 재시작하므로 첫 조회에 실패하면 잠시 뒤 호스트에서 `./poc exec toolbox id alice`를 다시 실행합니다. Alice의 UID와 그룹이 보이면 로그인합니다.

```sh
./poc exec --user nobody toolbox toolbox-ssh alice
```

[로그인 스크립트](../toolbox/image/login)가 `kinit` 프롬프트를 열면 `.local/demo-accounts`에서 `alice@example.org`의 암호를 확인해 입력합니다. [SSH 서버](../toolbox/image/sshd.conf)는 Kerberos 티켓으로만 인증합니다. 셸에서 `id -un`을 실행하면 `alice`가, `pwd`를 실행하면 `/home/alice`가 나와야 합니다. `exit`로 셸을 종료하면 임시 티켓도 사라집니다.

도메인에 가입한 뒤 아래 명령으로 실습 노드의 접속을 자동으로 검사할 수 있습니다. [검사 스크립트](../test/toolbox-ssh.sh)는 티켓 없이 접속하면 거절되는지 확인합니다. 로그인 후에는 사용자 이름과 홈 디렉터리를 확인합니다.

```sh
awk '$1 == "alice@example.org" {print $2}' .local/demo-accounts | bash test/toolbox-ssh.sh
```

### 사용자를 찾지 못할 때

```sh
./poc kubectl get pods -A -l 'app.kubernetes.io/name in (ad,toolbox)'
./poc kubectl -n toolbox logs --tail=40 deploy/toolbox
./poc exec toolbox /command/s6-rc -b -a list
./poc exec toolbox adcli testjoin -D directory.poc.test -S dc.directory.poc.test \
  -K /var/lib/poc/toolbox/krb5.keytab
./poc exec toolbox id alice
```

| 결과 | 다음 조치 |
| --- | --- |
| Toolbox가 `Ready`인데도 `testjoin`에 실패합니다. | 상태 검사는 `sshd` 프로세스만 확인합니다. AD가 준비됐는지 확인하고 위의 `join-domain` 명령을 다시 실행합니다. [SSSD](../toolbox/image/sssd.run)는 머신 keytab이 생길 때까지 기다립니다. |
| `testjoin`은 성공하지만 `id`가 실패합니다. | [SSSD 설정](../toolbox/image/sssd.conf)에 따라 짧은 이름 `alice`로 조회합니다. 재시작 직후에는 SSSD가 AD에 연결될 때까지 기다렸다가 다시 조회합니다. |
| `id`는 성공하지만 SSH 로그인이 거절됩니다. | 위의 `toolbox-ssh alice`로 새 티켓을 받습니다. `kinit`에 실패하면 [실습 계정](setup.md#로컬-계정과-tls)의 암호와 도메인 컨트롤러(DC)의 시각을 확인합니다. |

SSH 호스트 키와 머신 keytab은 [`toolbox-state` PVC](../toolbox/config/storage.yaml)에, 홈 디렉터리는 `toolbox-home` PVC에 남습니다. SSSD 캐시는 `/var/lib/sss`의 tmpfs에 있어 Toolbox를 재시작하면 비워집니다.

## 앱 DB 확인

`./start.sh sso`나 `./start.sh backstage`처럼 PostgreSQL이 포함된 묶음을 시작하세요. `toolbox` 네임스페이스에서 [DB 초기화 Job](../k8s/README.md#db-초기화)이 선택한 앱의 SQL을 실행합니다. `poc-runtime psql`은 `svc_toolbox`로 PostgreSQL에 접속합니다. 기본 DB는 `postgres`입니다. SQL 오류가 나면 실행을 중단합니다. 다음 명령으로 접속 계정과 각 DB의 소유자를 확인합니다.

```sh
./poc exec toolbox poc-runtime psql -c 'SELECT current_user, current_database()'
./poc exec toolbox poc-runtime psql -c 'SELECT datname, pg_get_userbyid(datdba) AS owner FROM pg_database WHERE NOT datistemplate ORDER BY 1'
```

`svc_toolbox`는 새 DB와 역할을 만들 수 있습니다. 앱에서는 각자 할당된 역할로 접속하세요.

## 서비스 점검

`./start.sh core`로 게이트웨이를 준비하세요. Toolbox [서비스 계정](../toolbox/config/access.yaml)에 `cluster-admin`을 부여했습니다. Toolbox 안에서 `kubectl`의 기본 네임스페이스는 `poc-gateway`입니다. 다른 네임스페이스를 조회하려면 `-n`으로 이름을 지정합니다. 셸과 명령 출력에 토큰이나 개인 키를 노출하지 마세요. 공용 클러스터에는 이 바인딩을 설치하지 않습니다.

```sh
./poc exec toolbox kubectl -n portal get components.portal.syscall.io,accesspolicies.portal.syscall.io,scimconnections.portal.syscall.io -o name
./poc kubectl -n poc-gateway get gateway,httproute,service,endpointslice
./poc exec toolbox kubectl get httproute -n poc-gateway
./poc exec toolbox sh -c 'kubectl get gateway example -o yaml | yq ".spec.listeners[].port"'
./poc exec toolbox poc-runtime gateway-cert | openssl x509 -noout -dates
```

`backstage`를 시작한 뒤 아래 명령을 차례로 실행합니다. 첫 번째 명령은 Keycloak의 두 realm(`master`, `world`)에서 발급자 주소를 확인합니다. 두 번째 명령은 Grouper가 로그인 화면으로 리다이렉트하는지 검사합니다.

```sh
./poc exec toolbox poc-runtime verify-issuers
./poc exec toolbox poc-runtime wait-grouper
./poc exec toolbox poc-runtime wait-backstage
```

마지막 명령은 Backstage가 준비 상태 확인 요청에 HTTP 200을, 로그인하지 않은 사용자의 `/api/groups` 요청에 HTTP 401을 반환할 때까지 기다립니다. 두 응답 모두 정상입니다. 로그인한 직원의 신청 이력은 [내 신청](https://backstage.poc.localhost:8443/my-requests)에서 확인합니다.

[Toolbox 이미지](../toolbox/image/Dockerfile)에는 PostgreSQL 17 클라이언트, `egctl`, `kubectl`, `jq`, `yq`, `valkey-cli` 등이 들어 있습니다. [점검 스크립트](../bootstrap/bin/poc-runtime)는 실행 시 읽기 전용으로 마운트합니다. PostgreSQL 서버는 별도 서비스인 `postgres`에서 실행합니다.
