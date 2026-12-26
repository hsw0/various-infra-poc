# AD 식별자 쓰기 위임과 변경 감사

[Grouper의 식별자 초기화 작업](ad-identity.md)은 [직원과 조직](domain.md)의 영구 식별자 `mS-DS-ConsistencyGuid`가 비어 있을 때만 값을 씁니다. `objectGUID`의 16바이트를 LDAP `ADD`로 복사합니다. 이미 값이 있으면 두 GUID가 달라도 기존 값을 그대로 둡니다. 이전 포리스트에서 옮겨 온 값일 수 있습니다.

**쓰기 권한이 있는 계정은 기존 값도 바꾸거나 삭제할 수 있습니다.** 일반적인 AD 접근 제어 목록(ACL)에는 값이 비어 있을 때만 쓰기를 허용하는 조건을 넣을 수 없습니다. 같은 도메인 컨트롤러(DC)에 `ADD` 요청이 동시에 들어와도 이 속성에는 값이 하나만 들어가므로 기존 값을 덮어쓰지 않습니다. DC 간에 복제가 지연될 수 있으므로 쓰기 가능한 DC 하나를 지정해 초기화와 재조회에 모두 사용하세요.

[Samba 권한 확인](#samba-ad-dc에서-확인하기) · [Windows 위임](#windows-server-2022-이상에서-위임하기) · [운영 통제](#기존-값을-지키는-운영-절차) · [이벤트 5136](#windows에서-변경과-삭제-감시하기)

## 위임 범위

위임 대상은 `OU=World` 아래의 두 OU에 직접 속한 개체입니다. `OU=Users`에서는 사용자만, `OU=Groups`에서는 그룹만 해당합니다. 서비스 계정, 컴퓨터, gMSA와 도메인 관리용 그룹은 이 두 OU 밖에 둡니다. `svc_grouper`와 `svc_keycloak`에는 필요한 OU와 개체를 검색할 권한도 필요합니다. 프로필과 그룹 구성원 정보에 대한 권한은 [서비스 계정별 권한표](domain.md#서비스-계정이-읽고-쓰는-정보)를 따릅니다.

| LDAP 속성 | 스키마 GUID | `svc_grouper` | `svc_keycloak` |
| --- | --- | --- | --- |
| [`objectGUID`](https://learn.microsoft.com/en-us/windows/win32/adschema/a-objectguid) | `bf9679e7-0de6-11d0-a285-00aa003049e2` | 읽기 | 읽기 |
| `mS-DS-ConsistencyGuid` | `23773dc2-b63a-11d2-90e1-00c04fd91ab1` | 읽기·쓰기 | 읽기 |
| [`userAccountControl`](https://learn.microsoft.com/en-us/windows/win32/adschema/a-useraccountcontrol) | `bf967a68-0de6-11d0-a285-00aa003049e2` | 추가 위임 없음 | 사용자만 읽기 |

[Microsoft 스키마](https://learn.microsoft.com/en-us/windows/win32/adschema/a-ms-ds-consistencyguid)와 Samba 4.23.14에서 확인한 `mS-DS-ConsistencyGuid`의 OID는 `1.2.840.113556.1.4.1360`입니다. 이 속성에는 값을 하나만 저장할 수 있고 `systemOnly`는 `FALSE`입니다. 표의 GUID는 ACL에서 속성 자체를 가리킵니다. 이 스키마 GUID를 직원이나 그룹의 식별자로 저장하지 마세요.

### Samba AD DC에서 확인하기

`./start.sh ad`는 계정을 만든 뒤 [위임 스크립트](../ad/mounts/service-access.sh)를 실행합니다. 스크립트는 두 계정의 실제 SID를 찾아 `samba-tool dsacl set`으로 빠진 허용 항목만 추가합니다. 아래 명령으로 서비스별 SID와 OU의 허용 항목을 대조합니다.

```sh
base='OU=World,DC=directory,DC=poc,DC=test'
for account in svc_grouper svc_keycloak; do
  ./poc exec ad samba-tool user show "$account" --attributes=objectSid
done
for ou in Users Groups; do
  ./poc exec ad samba-tool dsacl get --objectdn="OU=$ou,$base"
done
```

새로 추가한 권한 항목에 `CINPIO`가 있으면 해당 OU 바로 아래의 개체만 이 권한을 상속합니다. 두 서비스 모두 `objectGUID`에 `RP`(읽기) 권한이 있어야 합니다. `mS-DS-ConsistencyGuid`에는 Keycloak이 `RP`, Grouper가 `RPWP`(읽기·쓰기) 권한을 갖습니다. 기존에 상속받은 권한과 다른 보안 그룹을 통해 받은 권한도 확인합니다.

기본 실습 환경에서는 `./start.sh grouper`로 서비스를 시작합니다. 예약 작업이 끝나면 `./test/directory.sh`를 실행합니다. [검사 코드](../test/machine-account.py)는 두 서비스 계정으로 김민지와 `Employee` 그룹의 식별자를 읽습니다. 그런 다음 [allowedAttributesEffective](https://learn.microsoft.com/en-us/windows/win32/adschema/a-allowedattributeseffective)로 각 계정이 실제로 쓸 수 있는 속성을 비교합니다. 운영 중인 식별자를 수정해 권한을 시험하지 마세요.

### Windows Server 2022 이상에서 위임하기

**이 예시는 Windows AD DS에서 직접 검증하지 않았습니다.** RSAT의 Active Directory 모듈과 대상 OU의 권한을 변경할 수 있는 계정이 필요합니다. 먼저 시험용 OU에서 확인하세요. 운영 환경에서는 이름과 경로를 실제 배치에 맞추고 작업 중 다른 관리자가 같은 ACL을 바꾸지 않도록 조율합니다.

아래 PowerShell 스크립트는 기존 ACL에 [속성별 허용 항목](https://learn.microsoft.com/en-us/dotnet/api/system.directoryservices.activedirectoryaccessrule.-ctor)을 추가합니다. [Children](https://learn.microsoft.com/en-us/dotnet/api/system.directoryservices.activedirectorysecurityinheritance)으로 상속을 한 단계로 제한합니다. 처음에는 `-WhatIf`를 유지합니다. 대상 경로와 권한을 확인한 후에만 해당 옵션을 빼고 다시 실행합니다.

```powershell
Import-Module ActiveDirectory
$ErrorActionPreference = 'Stop'
$base = 'OU=World,DC=directory,DC=poc,DC=test'
$grouper = (Get-ADUser svc_grouper).SID
$keycloak = (Get-ADUser svc_keycloak).SID
$objectGuid = [guid]'bf9679e7-0de6-11d0-a285-00aa003049e2'
$consistency = [guid]'23773dc2-b63a-11d2-90e1-00c04fd91ab1'
$classes = @{
  Users  = [guid]'bf967aba-0de6-11d0-a285-00aa003049e2'
  Groups = [guid]'bf967a9c-0de6-11d0-a285-00aa003049e2'
}
foreach ($ou in $classes.Keys) {
  $path = "AD:\OU=$ou,$base"
  $acl = Get-Acl -LiteralPath $path
  foreach ($sid in $grouper, $keycloak) {
    foreach ($attribute in $objectGuid, $consistency) {
      $rights = 'ReadProperty'
      if ($sid -eq $grouper -and $attribute -eq $consistency) {
        $rights = 'ReadProperty, WriteProperty'
      }
      $ace = [System.DirectoryServices.ActiveDirectoryAccessRule]::new(
        $sid, [System.DirectoryServices.ActiveDirectoryRights]$rights, 'Allow',
        $attribute, 'Children', $classes[$ou])
      $acl.AddAccessRule($ace)
      $ace | Format-Table IdentityReference, ActiveDirectoryRights, ObjectType, InheritanceType
    }
  }
  Set-Acl -LiteralPath $path -AclObject $acl -WhatIf
}
```

기존 도메인에서 프로필이나 소속이 누락되면 각 서비스 계정으로 같은 사용자와 그룹을 조회합니다. 아래 [dsacls](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-server-2012-r2-and-2012/cc771151(v=ws.11)) 예시는 **누락된 읽기 권한에만** 적용합니다. `/I:S`를 지정하면 해당 종류의 하위 개체가 권한을 상속합니다. 하위 OU가 있다면 상속 범위를 먼저 검토합니다.

```powershell
dsacls.exe "OU=Users,$base" /I:S /G 'POC\svc_grouper:RP;memberOf;user'
dsacls.exe "OU=Users,$base" /I:S /G 'POC\svc_grouper:RP;businessCategory;user'
dsacls.exe "OU=Users,$base" /I:S /G 'POC\svc_keycloak:RP;userAccountControl;user'
dsacls.exe "OU=Groups,$base" /I:S /G 'POC\svc_keycloak:RP;member;group'
```

**정적 LDIF로 권한을 일괄 교체하면 기존 위임을 잃을 수 있습니다.** AD의 [nTSecurityDescriptor](https://learn.microsoft.com/en-us/windows/win32/adschema/a-ntsecuritydescriptor)는 단일 값입니다. [SD Flags 컨트롤](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-adts/3888c2b7-35b9-45b7-afeb-b772aa932dd0)로 접근 권한 목록(DACL)만 지정해도 목록 전체가 갱신됩니다. LDAP로 자동화할 때는 현재 DACL을 읽고 해당 도메인의 계정 SID로 필요한 항목을 병합한 뒤 결과를 다시 조회합니다. 사용자와 그룹의 **보안 → 고급 → 유효 액세스**에서 두 서비스의 실제 권한을 대조하세요.

## 기존 값을 지키는 운영 절차

1. **쓰기 주체를 한 곳으로 정합니다.** Microsoft Entra Connect도 [사용자 식별자를 초기화](https://learn.microsoft.com/en-us/entra/identity/hybrid/connect/plan-connect-design-concepts#using-ms-ds-consistencyguid-as-sourceanchor)할 수 있습니다. [그룹 이관](https://learn.microsoft.com/en-us/entra/identity/hybrid/connect/how-to-connect-migrate-groups)은 사용자와 동작이 다릅니다. 연동 중인 시스템을 점검하고 기존 값을 먼저 이관한 뒤 새 개체를 동기화합니다.
2. **일반 계정의 위임을 점검합니다.** 본인(`SELF`), 부서 관리자, 그룹 소유자가 상속이나 그룹 가입으로 모든 속성을 쓰거나 권한 또는 소유권을 변경할 수 있는지 확인합니다. 구성원만 관리하는 담당자에게는 해당 그룹의 `member` 쓰기 권한만 줍니다. 배치의 검색 범위를 좁혀도 ACL에서 허용한 쓰기 권한은 그대로입니다.
3. **특권 계정은 분리합니다.** 실습용 `admin`은 일상 계정과 도메인 관리자 역할을 겸합니다. Windows AD DS에서는 SDProp이 AdminSDHolder의 권한을 적용하므로 [보호 계정과 그룹](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/plan/security-best-practices/appendix-c--protected-accounts-and-groups-in-active-directory)이 OU에 위임한 권한을 상속받지 않을 수 있습니다. 새 계정은 특권 그룹에 가입하기 전에 식별자를 초기화하고 검증합니다. 기존 보호 계정의 연동이 필요하면 담당 관리자가 별도 절차로 식별자 값이 맞는지, 다른 개체와 중복되지 않는지 확인합니다. 이 작업을 위해 AdminSDHolder의 권한을 넓히지 않습니다.

**쓰기 권한이 필요한 기간을 줄이려면** 대기 OU에서 식별자를 초기화한 뒤 개체를 운영 OU로 옮기는 방식을 검토할 수 있습니다. 기본 설정에는 대기 OU가 따로 없습니다. 이 구성을 도입할 때는 배치의 검색 범위와 쓰기 대상을 분리해야 합니다. 쓰기 권한은 대기 OU에만 위임하고 운영 OU까지 검색해 중복을 검사합니다. 개체를 옮긴 뒤에는 기존 쓰기 권한이 사라졌는지 확인하고 [로그인 연동](../keycloak/immutable-id.md)을 설정합니다.

## Windows에서 변경과 삭제 감시하기

1. 쓰기 가능한 모든 DC에서 고급 감사 정책의 [Audit Directory Service Changes](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/security/threat-protection/auditing/audit-directory-service-changes) 성공 감사를 켭니다. 대상 OU의 **보안 → 고급 → 감사**에서 사용자와 그룹이 상속할 감사 항목(SACL)을 추가합니다. 감사 주체에는 서비스 계정을 비롯해 값을 변경할 수 있는 모든 계정을 포함합니다. `mS-DS-ConsistencyGuid` 속성에 값을 쓰는 작업이 성공했을 때 기록을 남기도록 설정합니다. 보호 개체는 상속 여부를 따로 확인합니다.
2. DC 보안 로그의 [이벤트 5136](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/security/threat-protection/auditing/event-5136)에서 `AttributeLDAPDisplayName`이 `mS-DS-ConsistencyGuid`인 항목을 수집합니다. `SubjectUserSid`, `ObjectGUID`, `ObjectDN`, `OpCorrelationID`, `OperationType`을 함께 보관합니다.
3. 값이 삭제되면(`Value Deleted`) 알림이 오도록 설정합니다. 초기화 권한을 위임하지 않은 계정이 값을 추가할 때도 알림을 받도록 설정합니다. 값을 교체하면 같은 `OpCorrelationID`로 삭제와 추가(`Value Added`)가 연달아 기록될 수 있습니다. 이상이 발견되면 배치를 중지하고 이관 원본과 계정 연결을 대조합니다.

Windows 시험용 DC에서 관리자 권한으로 PowerShell을 열고 아래 명령으로 최근 기록을 찾습니다. 시험용 개체의 식별자를 처음 부여할 때 이벤트가 수집되는지 확인합니다. Samba의 감사 로그는 별도로 검증해야 합니다.

```powershell
$filter = "*[System[EventID=5136] and EventData[Data[@Name='AttributeLDAPDisplayName']='mS-DS-ConsistencyGuid']]"
Get-WinEvent -LogName Security -FilterXPath $filter -MaxEvents 20 |
  Select-Object TimeCreated, MachineName, RecordId, Message
```
