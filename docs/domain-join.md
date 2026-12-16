# Samba AD와 도메인 가입

## 컴퓨터 계정 생성과 위임

DC 초기화 시 도메인 루트의 `ms-DS-MachineAccountQuota`를 `0`으로 설정한다. 일반 사용자의 기본 머신 계정 생성 할당량은 0개다.
관리자는 가입할 수 있다. 특정 OU에서 컴퓨터 개체 생성 권한을 위임받은 계정도 해당 권한으로 가입할 수 있다. 이미 가입한 컴퓨터 계정은 유지된다.
적용값은 다음 명령으로 확인한다.

```sh
docker compose exec -T ad ldbsearch -H /var/lib/samba/private/sam.ldb \
  -b DC=directory,DC=poc,DC=test -s base ms-DS-MachineAccountQuota
```

### 포리스트의 dSHeuristics와 서비스 계정 가시성

`dSHeuristics`는 포리스트 전체에 적용되는 위치 기반 문자열이다. Samba 4.23.14에서는 값이 없으면
일반 익명 LDAP 작업이 기본 차단된다. 7번째 문자를 `2`로 설정하면 이 제한이 풀린다.
초기화 시 3번째 문자를 `1`로 설정해 List Object 모드를 켜고 `OU=Services,OU=World`의 기본 Authenticated Users 권한에서
List Children과 List Object를 제거한다. 일반 직원의 LDAP 검색에서 `svc_keycloak`과 `svc_grouper`가 숨겨지고 도메인 관리자는 둘 다 조회한다.
사람과 조직 그룹은 별도 OU에 두므로 두 서비스의 조회 범위가 유지된다. 이 정책의 범위는 LDAP 개체 가시성이다.

28·29번째 문자는 모두 `1`이다. 컴퓨터 개체를 LDAP로 생성할 때 속성별 쓰기 권한을 검사하고 일반 소유자가 컴퓨터 개체의
DACL을 변경할 때 암묵적으로 받는 권한을 제한한다. 가입 OU를 위임할 때는 위임 계정으로 Windows 가입과 EL10의
`adcli join`·머신 암호 갱신을 확인한다. [Microsoft 지침](https://support.microsoft.com/help/5008383) ·
[Samba 판정 코드][heuristics] · [ACL 적용 지점][acl]

`docker compose exec ad samba-tool forest directory_service show`로 현재 값을 확인한다.
초기화는 `forest directory_service dsheuristics`로 필요한 위치를 갱신하고 `dsacl set/delete`로 서비스 OU의 ACL을 조정한다.
UPN 접미사는 DC 데몬을 시작하기 전에 등록한다. 이 시점에는 `domain trust namespaces --add-upn-suffix`가 호출하는
Netlogon RPC를 사용할 수 없어 로컬 디렉터리에 기록한다.

[heuristics]: https://github.com/samba-team/samba/blob/samba-4.23.14/source4/dsdb/samdb/ldb_modules/util.c#L1443-L1544
[acl]: https://github.com/samba-team/samba/blob/samba-4.23.14/source4/dsdb/samdb/ldb_modules/acl.c

## Samba gMSA

Samba 4.23.14는 새 포리스트를 프로비저닝할 때 gMSA 암호를 생성할 KDS 루트 키와 `Managed Service Accounts` 컨테이너를 만든다.
`docker compose exec ad samba-tool domain kds root-key list`에서 키의 사용 시작 시각을 확인할 수 있다. 애플리케이션용 gMSA를
만들 때는 암호를 읽을 호스트나 보안 그룹을 해당 계정의 조회 권한에 지정한다. 현재 Keycloak과 Grouper는 각각 기존 LDAP 서비스 계정으로 바인드한다.

## Windows 11 Pro 24H2 이상 도메인 가입

AD 포리스트와 DNS 도메인은 `directory.poc.test`, DC는 `dc.directory.poc.test`다. 포리스트에 대체 UPN 접미사 `example.org`를 등록한다.
PoC가 만드는 사람 계정은 UPN과 메일 주소가 같으며 서비스 계정은 AD 도메인 접미사를 사용한다. DC는 Kerberos 티켓과 세션 키에 AES128·AES256만 허용한다. 암호화
유형 속성이 없는 서비스 계정에도 같은 기본값을 적용한다. SMB는 3.1.1 이상과 서명을 요구한다. LDAP는 기본 강한 인증 정책을 사용한다.
Samba 4.23의 [설정 문서][samba-security]에서 `kdc supported enctypes`와 `kdc default domain supported enctypes`를 참고한다.

[samba-security]: https://github.com/samba-team/samba/tree/samba-4.23.14/docs-xml/smbdotconf/security

실습망에서 Windows 클라이언트가 DC 주소로 직접 라우팅되는 경우 클라이언트의 DNS 서버를 해당 DC 주소로 지정한다.
`Resolve-DnsName -Type SRV _ldap._tcp.dc._msdcs.directory.poc.test`로 DC 검색을 확인한 뒤 관리자 PowerShell에서
`Add-Computer -DomainName directory.poc.test -Credential (Get-Credential 'POC\admin') -Restart`로 가입한다. DNS,
Kerberos, LDAP, SMB, RPC(동적 포트 포함)를 사용할 수 있어야 한다. 기본 Compose는 AD 포트를 호스트에 게시하지 않으므로 외부 Windows VM에는 별도의 실습망
연결이 필요하다.

새 볼륨을 프로비저닝할 때 Samba가 할당하는 Unix ID 범위를 10000–59999로 설정한다. 이 범위는 rootless Docker의 일반적인 65536개 ID 매핑 안에 들어가므로
도메인 그룹을 SMB 세션에 적용할 수 있다.

## EL10의 SSSD 도메인 가입

EL10 호스트도 같은 AD DNS와 DC로 연결하고 시간을 동기화한다. 일반적인 시스템에서는 아래 명령으로 SSSD를 구성한다. 가입 시 `POC\admin`의 비밀번호를 입력한다.

```sh
sudo dnf install realmd adcli sssd-ad krb5-workstation oddjob oddjob-mkhomedir samba-common-tools
realm discover directory.poc.test
sudo realm join --client-software=sssd --membership-software=adcli --user=admin directory.poc.test
sudo adcli testjoin --domain=directory.poc.test
id alice@directory.poc.test
```

AlmaLinux 10.3의 기본 암호화 정책으로 `adcli join` 및 `adcli testjoin`, SSSD AD 공급자의 사용자·그룹 조회를 검증했다. 머신 keytab에는
AES128·AES256 키가 생성됐고 머신 계정으로 받은 TGT와 서비스 티켓은 AES256이었다.

머신 계정 할당량은 0이었고 `dSHeuristics` 28·29번째는 켜져 있었다. 테스트 OU에서 컴퓨터 생성 권한을
위임받은 일반 계정은 이 상태에서도 최초 가입에 성공했다. `--os-name=AlmaLinux`로 가입하려면 해당 OU의 컴퓨터 개체에 `operatingSystem` 쓰기도 허용해야 했다.
가입 후 머신 계정 자격 증명으로 암호를 갱신하고 새 키 버전의 호스트 티켓을 keytab으로 복호화했다.
[위임 가입 재현 절차](testing.md#el10-위임-가입)
