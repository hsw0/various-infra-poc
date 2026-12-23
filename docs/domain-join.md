# Windows와 EL10 컴퓨터의 도메인 가입과 복구

아래 표에서 목적에 맞는 환경을 고르세요. PC에서 도메인 계정으로 로그인하려면 해당 PC가 Samba AD의 DNS와 도메인 컨트롤러(DC)에 직접 연결돼야 합니다.

| 목적 | 준비할 환경 |
| --- | --- |
| 회사 계정으로 포털 로그인과 권한 신청 확인 | [직원 포털](setup.md#첫-실행)만 시작하면 됩니다. |
| 별도 PC 없이 도메인 로그인 확인 | [Toolbox에서 Alice로 SSH 접속](toolbox.md#alice로-ssh-접속하기) 절차를 따릅니다. |
| 실제 PC 또는 VM의 도메인 가입 | 아래 실습망을 준비한 뒤 [Windows](#windows-11-pro-24h2-이상)나 [EL10](#el10의-sssd-도메인-가입) 절차를 따릅니다. |
| 이미 가입한 장비의 인증 실패 | [원인 확인](#가입이-되지-않을-때) 후 [보안 채널이나 머신 키를 복구](#가입한-컴퓨터의-연결-복구)합니다. |

## 가입 전에 확인할 사항

실습 호스트에서 저장소 루트로 이동해 DC를 준비합니다. 포털이 이미 실행 중이면 두 번째 명령으로 상태만 확인합니다.

```sh
./start.sh ad
./poc kubectl -n ad get pods -l app.kubernetes.io/name=ad
```

`READY`가 `1/1`이면 DC 내부에서 LDAPS 응답을 확인한 상태입니다. **기본 설정에서는 AD 포트를 호스트에 공개하지 않습니다.** 대상 PC나 VM과 DC가 서로 통신할 수 있는 격리된 실습망을 먼저 준비하세요. 브라우저용 `localhost:8443`은 AD 가입에 사용할 수 없습니다.

- **DNS와 시각**을 확인합니다. PC의 DNS 서버로 DC를 지정합니다. 도메인은 `directory.poc.test`, DC는 `dc.directory.poc.test`입니다. PC와 DC의 시각을 동기화합니다.
- **통신 요건**을 확인합니다. DNS, Kerberos, LDAP, SMB와 RPC 통신을 허용해야 합니다. RPC 통신에는 동적 포트도 필요합니다. [Microsoft의 통신 요건](https://learn.microsoft.com/en-us/troubleshoot/windows-server/active-directory/active-directory-domain-join-troubleshooting-guidance#port-requirements)과 [DC 설정](../ad/mounts/dc-policy.conf)을 대조합니다. Kerberos 영역은 `DIRECTORY.POC.TEST`이고 DC는 AES128·AES256과 서명된 SMB 3.1.1 이상을 사용합니다.
- **고유한 컴퓨터 이름과 가입 계정**을 준비합니다. PC의 로컬 관리자 권한과 AD의 [컴퓨터 계정 생성 권한](domain.md#컴퓨터-계정-생성과-위임)이 필요합니다. 일반 직원이 기본 권한으로 만들 수 있는 컴퓨터 계정은 0개입니다. 실습에서는 `POC\admin`과 [계정 파일](setup.md#로컬-계정과-tls)의 `admin@example.org` 암호를 사용합니다. 운영에서는 가입 권한을 위임한 계정과 전용 컴퓨터 OU를 지정하세요.

컴퓨터와 gMSA는 [직원·그룹 영구 식별자 작업](ad-identity.md) 대상에서 제외합니다. 컴퓨터를 `OU=Users,OU=World`에 넣거나 가입 담당자에게 직원 식별자 쓰기 권한을 줄 필요가 없습니다.

## Windows 11 Pro 24H2 이상

아래는 Microsoft의 [Add-Computer](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/add-computer?view=powershell-5.1)와 [Test-ComputerSecureChannel](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/test-computersecurechannel?view=powershell-5.1) 문서를 따른 예시입니다. **실제 Windows에서 가입·복구를 검증하지 않았습니다.**

가입할 PC에서 관리자 권한으로 Windows PowerShell을 엽니다. 첫 번째 명령의 결과에는 DC 이름이, 두 번째 명령의 결과에는 PC에서 접속할 수 있는 실습망 주소가 나와야 합니다.

```powershell
Resolve-DnsName -Type SRV _ldap._tcp.dc._msdcs.directory.poc.test
Resolve-DnsName dc.directory.poc.test
```

**다음 명령은 가입 후 PC를 다시 시작합니다.** 먼저 작업을 저장하세요. 특정 OU에 가입 권한을 위임받았다면 가입 계정을 바꾸고 `-OUPath`에 실제 OU의 전체 경로(DN)를 지정하세요. 명령을 실행한 뒤 프롬프트에 가입 계정 암호를 입력합니다.

```powershell
Add-Computer -DomainName directory.poc.test -Credential (Get-Credential 'POC\admin') -Restart
```

재부팅 후 `POC\alice`로 로그인합니다. Alice의 암호는 `.local/demo-accounts`의 `alice@example.org` 행에서 확인합니다. 터미널에서 `whoami`를 실행해 `poc\alice`가 표시되는지 확인합니다. 관리자 권한으로 PowerShell을 열고 다음 명령을 실행합니다. 결과가 `True`이면 컴퓨터와 도메인 사이의 보안 채널도 정상입니다.

```powershell
Test-ComputerSecureChannel
```

## EL10의 SSSD 도메인 가입

일반 EL10 호스트에서 아래 명령을 실행합니다. `hostname -f`가 `workstation01.directory.poc.test`처럼 이 PC의 전체 이름을 표시하는지, `realm discover`가 `directory.poc.test`를 찾는지 확인합니다.

```sh
sudo dnf install realmd adcli sssd-ad krb5-workstation oddjob oddjob-mkhomedir samba-common-tools
hostname -f
realm discover directory.poc.test
```

[realmd](https://www.freedesktop.org/software/realmd/docs/realm.html)가 [adcli](https://www.freedesktop.org/software/realmd/adcli/adcli.html)로 컴퓨터를 도메인에 가입시키고 SSSD를 설정합니다. 프롬프트가 나타나면 가입 계정의 암호를 입력합니다. 특정 OU에 권한을 위임받았다면 `--user`를 해당 계정으로 바꾸고 `--computer-ou`에 OU의 전체 경로를 지정합니다.

```sh
sudo realm join --client-software=sssd --membership-software=adcli --user=admin directory.poc.test
realm list
sudo adcli testjoin --domain=directory.poc.test
id alice@directory.poc.test
```

`realm list`에 도메인이 나오고 `adcli testjoin`이 성공하면 머신 계정이 유효합니다. `id`가 Alice의 UID와 그룹을 표시하면 SSSD의 사용자 조회도 정상입니다. [Toolbox](toolbox.md#alice로-ssh-접속하기)는 짧은 이름을 쓰도록 설정돼 있어 `id alice`로 조회합니다.

### 위임받은 계정으로 시험하기

[EL10 위임 가입 검사](testing.md#el10-위임-가입)는 별도 실습 컨테이너와 임시 OU를 사용합니다. [검사 코드](../test/el10-join.sh)는 도메인 가입 직후와 머신 암호를 바꾼 뒤에 호스트 서비스 티켓을 각각 검증합니다. 암호를 바꾼 뒤 키 버전이 올랐는지도 확인합니다. `adcli join`을 직접 호출할 때는 OU를 `--domain-ou`로 지정합니다. `--os-name=AlmaLinux`를 쓰려면 [위임 항목](../test/el10-join-ou.py)에 `operatingSystem` 쓰기 권한도 포함합니다.

## 가입이 되지 않을 때

| 증상 | 먼저 확인할 곳 |
| --- | --- |
| DC를 찾지 못하거나 `realm discover`가 실패합니다. | PC의 DNS와 서비스 레코드를 확인합니다. 레코드가 가리키는 주소에 실습망에서 연결할 수 있어야 합니다. |
| DC는 보이지만 가입이 거절됩니다. | 가입 계정에 대상 OU의 가입 권한이 있는지, 같은 이름의 컴퓨터가 이미 있는지 확인합니다. [신규 생성과 기존 계정 재사용 조건](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/active-directory-domain-join-permissions)이 다릅니다. |
| Kerberos 인증에 실패합니다. | 시각, 도메인 이름, AES 지원 여부를 확인합니다. 필요하면 별도 환경에서 [KDC 암호화 유형 검사](testing.md#kdc-암호화-유형)를 실행합니다. |
| EL10의 `testjoin`은 성공하지만 `id`가 실패합니다. | `realm list`의 로그인 형식과 `sudo systemctl status sssd`를 확인합니다. `sudo journalctl -u sssd -n 50 --no-pager`로 사용자 조회 오류를 찾습니다. |

**실습 호스트**에서 DC 로그와 컴퓨터 목록, 정책을 조회합니다. 기존 컴퓨터 이름이 다른 장비에 속한다면 새 이름으로 가입합니다.

```sh
./poc kubectl -n ad logs --tail=60 statefulset/ad
./poc exec ad samba-tool computer list
./poc exec ad ldbsearch -H /var/lib/samba/private/sam.ldb \
  -b DC=directory,DC=poc,DC=test -s base ms-DS-MachineAccountQuota
./poc exec ad samba-tool forest directory_service show
```

기본값은 `ms-DS-MachineAccountQuota: 0`이고 `dSHeuristics`의 3·28·29번째 문자는 모두 `1`입니다. [도메인 설계](domain.md#컴퓨터-계정-생성과-위임)와 대조하세요.

## 가입한 컴퓨터의 연결 복구

로컬 관리자 계정으로 로그인해 DNS와 시각을 확인합니다. 네트워크를 복구한 뒤에도 머신 인증에 실패할 때만 아래 절차를 따릅니다. 먼저 AD에 등록된 컴퓨터 이름이 실제 장비 이름과 일치하는지, 가입 계정에 해당 컴퓨터의 암호를 재설정할 권한이 있는지 확인하세요.

### Windows 보안 채널 복구

가입 이력은 `C:\Windows\Debug\NetSetup.log`에서 확인합니다. 도메인에 가입한 PC에서 `Test-ComputerSecureChannel`의 결과가 `False`이면 관리자 권한으로 PowerShell을 엽니다. 첫 번째 명령으로 보안 채널을 복구한 뒤 두 번째 명령이 `True`를 반환하는지 확인합니다.

```powershell
Test-ComputerSecureChannel -Repair -Credential (Get-Credential 'POC\admin')
Test-ComputerSecureChannel -Verbose
```

### EL10 머신 키 복구

SSSD 설정은 정상인데 머신 keytab을 다시 맞춰야 한다면 `realm join --help`에서 [기존 설정을 유지하는 옵션](https://manpages.debian.org/testing/realmd/realm.8.en.html#JOIN) `--do-not-touch-config`를 지원하는지 확인합니다. 다음 명령으로 AD 컴퓨터 계정과 로컬 Kerberos 키를 다시 맞춥니다. 위임받은 권한으로 가입했다면 처음 사용한 계정과 OU를 지정합니다.

```sh
sudo realm join --do-not-touch-config --user=admin directory.poc.test
sudo adcli testjoin --domain=directory.poc.test
id alice@directory.poc.test
```

옵션을 지원하지 않거나 복구가 실패하면 기존 SSSD 설정과 가입 오류 로그를 보관하고 컴퓨터 계정의 재사용 권한을 확인합니다. Toolbox는 전용 keytab과 가입 스크립트를 사용하므로 [Toolbox 진단 절차](toolbox.md#사용자를-찾지-못할-때)를 따릅니다.
