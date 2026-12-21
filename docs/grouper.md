# Grouper에서 직원 계정 확인하기

“개발 환경 관리 권한을 반납했는데 AWS 사용자 ID가 아직 보여요.” 이런 문의가 오면 먼저 [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 **AWS → 개발 환경 관리**의 상태를 확인하세요. 마지막 권한까지 반납해도 서비스 계정은 남습니다. 나중에 다시 신청하면 같은 계정을 쓸 수 있습니다.

- 본인 계정과 업무 권한은 Backstage의 [개인 설정 → 일반 → 내 프로필](https://backstage.poc.localhost:8443/settings)에서 확인합니다.
- 재직 중인 동료는 [Backstage의 서비스 목록](portal.md#동료의-소속과-계정-찾기)에서 찾을 수 있습니다. 외주 인력까지 확인하려면 [Grouper](https://grouper.poc.localhost:8443/)에서 사내 아이디나 메일 주소로 검색합니다.
- 승인 후 접근이 안 되거나 반납이 끝나지 않으면 [작업별 확인 순서](grouper-configuration.md)를 따릅니다.

## 프로필에서 확인하는 식별자

[실습 환경을 시작](setup.md)한 뒤 Alice로 로그인하세요. Backstage에서 **내 프로필 → AD 계정 식별자**를 펼치면 아래 세 값을 복사할 수 있습니다. 같은 브라우저에서 [Grouper의 Alice 프로필][alice]을 여세요. **사내 아이디**가 `alice`인지 확인하고 세 식별자를 Backstage에서 복사한 값과 대조해 보세요.

| Grouper 표시 | AD 속성 | 언제 확인하나요? |
| --- | --- | --- |
| AD SID | `objectSid` | Windows 파일이나 폴더의 접근 권한에 남아 있는 `S-1-…` 값이 누구를 가리키는지 확인합니다. |
| AD Object GUID | `objectGUID` | 로그인 이름이나 조직이 바뀐 뒤에도 같은 AD 개체인지 확인합니다. |
| AD Consistency GUID | `mS-DS-ConsistencyGuid` | 같은 사람을 기준으로 Grouper의 멤버십, 신청 이력, 좌석 원장과 Keycloak의 로그인 기록을 대조합니다. |

사람을 찾을 때는 이름이나 사내 아이디(`sAMAccountName`)로 검색하면 편리합니다. **같은 사람의 이력을 대조할 때는 Consistency GUID를 복사하세요.** Grouper는 AD 사용자의 `subjectId`로 이 값을 쓰고 Keycloak은 직원용 앱에 보내는 토큰의 `sub`에 이 값을 넣습니다. 처음에는 Consistency GUID와 Object GUID가 같은 경우가 많습니다. AD를 옮길 때 이전 Consistency GUID를 유지했다면 두 값이 다릅니다. [두 GUID가 달라지는 경우와 초기화 절차](ad-identity.md)를 참고하세요.

Bob으로 로그인해 [Alice의 프로필][alice]을 열어 보세요. Grouper에서는 동료의 사내 아이디, 이름, 메일, 부서와 직책, AD 식별자 세 개와 서비스별 사용자 ID를 확인할 수 있습니다. 사번(`employeeID`)은 프로필에 표시하지 않습니다. 프로필 조회 권한과 승인 권한은 별개입니다. [승인할 수 있는 사람](workflows.md)은 신청 항목마다 다릅니다.

## 서비스 계정이 보이는 시점

Backstage의 **내 서비스 계정**에서는 서비스별로 본인의 로그인 이름, 사용자 ID, 활성 상태와 서비스가 보내 준 프로필 항목을 볼 수 있습니다. 동료가 Backstage나 Grouper에서 확인할 수 있는 서비스 계정 정보는 서비스 이름과 사용자 ID뿐입니다. 두 화면에 나오는 정보는 Grouper가 [로컬 SCIM 디렉터리](scim.md)에서 마지막으로 받아 둔 값입니다. 이 실습에서는 실제 서비스에 가입하거나 비용을 청구하지 않습니다.

아래는 Alice가 [Grouper에서 김민지의 프로필][minji]을 연 화면입니다. 같은 실습 환경에서 [Backstage의 김민지 프로필](https://backstage.poc.localhost:8443/catalog/default/user/minji.kim)을 열고 서비스별 사용자 ID를 대조해 보세요. [김민지 본인이 확인한 ID](scim.md#반납-뒤에도-계정이-활성으로-보일-때)와도 일치해야 합니다. 설치할 때마다 ID는 달라집니다.

![김민지의 사내 아이디, 이름, 이메일, 부서, 직책, 직무, AD SID와 두 GUID 아래에 AWS·ChatGPT Enterprise·Figma·Slack 사용자 ID가 표시된 Grouper 프로필](images/grouper-profile.png)

이 화면을 열었을 때 김민지는 이미 AWS 권한을 모두 반납한 상태였습니다. **사용자 ID가 보여도 해당 서비스를 쓸 수 있는지는 따로 확인해야 합니다.** 아래 표에서 서비스별로 확인할 곳을 찾으세요.

| 서비스 | 첫 계정이 생기는 시점 | 권한을 확인할 곳 |
| --- | --- | --- |
| Slack | 직원 그룹에 가입하면 자동으로 동기화합니다. | 따로 신청할 필요가 없습니다. 변경한 이름이나 부서는 전체 동기화 후 확인하세요. |
| AWS IAM Identity Center | 개발 환경 관리, 운영 환경 조회, 비용 분석 중 한 가지 권한을 처음 반영할 때 계정을 만듭니다. | 각 권한을 따로 확인합니다. |
| Figma | 제품 디자인이나 브랜드 디자인 팀에 처음 참여할 때 계정을 만듭니다. | 팀 참여 여부와 [View·Collab·Dev·Full 좌석](licenses.md) 배정 여부는 따로 확인합니다. |
| ChatGPT Enterprise | 좌석을 승인받아 회사 워크스페이스에 처음 가입할 때 계정을 만듭니다. | WorkOS를 모사한 디렉터리에서 가입 상태를 확인하고 [사내 월 예산](licenses.md)은 따로 확인합니다. |

**`—`와 조회 오류를 구분하세요.** 기본 명단에 있는 [외주 인력 윤서진의 프로필][contractor]을 보면 AD 식별자는 표시되지만 서비스 계정은 `—`로 나옵니다. 윤서진은 직원용 Slack 자동 등록 대상에서 제외되며 다른 서비스 계정도 없습니다. **일시적으로 조회할 수 없습니다**라는 메시지가 뜨면 조회에 실패한 것입니다. 서비스가 계정 상태를 보내지 않으면 **활성 여부 미확인**으로 표시됩니다.

신규 가입 직후라면 [동기화 주기](grouper-configuration.md#작업-주기)를 확인하세요. 다음 전체 동기화 후에도 값이 다르면 [Grouper에 저장된 응답](grouper-configuration.md#서비스-계정-조회)과 대상 디렉터리를 비교합니다.

## 웹 서비스에서 같은 사람 찾기

Backstage는 로그인한 직원의 토큰을 [Grouper용 토큰으로 교환](grouper-configuration.md#신청서와-결재)한 뒤 클러스터 내부 서비스 주소로 요청을 보냅니다. [외부 게이트웨이](../gateway/config/routes/grouper.yml)는 `/grouper/servicesRest` 경로를 공개하지 않습니다.

Alice의 사내 아이디로 조회하려면 `POST http://grouper-web.grouper.svc.cluster.local:8080/grouper/servicesRest/v7_10_001/subjects?grouperOidcConfigId=world`에 아래 JSON을 보냅니다. 요청 헤더는 `Content-Type: application/json`과 `Authorization: Bearer <교환한 토큰>`입니다.

```json
{
  "WsRestGetSubjectsRequest": {
    "wsSubjectLookups": [{"subjectSourceId": "ad", "subjectIdentifier": "alice"}],
    "subjectAttributeNames": [
      "sAMAccountName", "mail", "objectSid", "objectGUID",
      "mS-DS-ConsistencyGuid", "serviceAccounts"
    ]
  }
}
```

1. `subjectIdentifier`에는 사내 아이디, 메일 주소 또는 AD의 전체 경로(DN)를 넣습니다. Consistency GUID를 안다면 이 키를 `subjectId`로 바꾸고 소문자 UUID를 넣습니다.
2. 응답의 `WsGetSubjectsResults.wsSubjects[]`에서 `sourceId`가 `ad`인 항목을 찾아 `id`를 확인합니다. 같은 사람이라면 어느 방식으로 조회해도 같은 Consistency GUID가 나옵니다.
3. `subjectAttributeNames`와 각 사용자의 `attributeValues`를 배열에서 같은 위치에 있는 값끼리 짝지어 읽습니다. `serviceAccounts`에 값이 여러 개면 [조회 코드](../test/profile-ws-client.ts)처럼 쉼표와 공백으로 먼저 나눈 뒤 `U+002C`를 쉼표로, `U+0055`를 `U`로 복원합니다.

## 기본 명단으로 대조하기

저장소 루트에서 `./start.sh backstage`를 실행하고 [브라우저 테스트 환경](testing.md)을 준비하세요. 아래 첫 번째 명령은 Grouper 화면을 검사하고 두 번째 명령은 토큰의 `sub`와 웹 서비스 응답을 확인합니다. 두 검사 모두 AD 원본 바이트에서 직접 읽은 SID·GUID와 로컬 SCIM 디렉터리의 사용자 ID를 기준으로 삼습니다.

```sh
node test/ad-profile.ts
node test/ad-profile-ws.ts
```

[alice]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Subject.viewSubject&sourceId=ad&subjectIdentifier=alice
[minji]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Subject.viewSubject&sourceId=ad&subjectIdentifier=minji.kim
[contractor]: https://grouper.poc.localhost:8443/grouper/grouperUi/app/UiV2Main.index?operation=UiV2Subject.viewSubject&sourceId=ad&subjectIdentifier=seojin.yun
