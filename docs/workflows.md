# 신청과 결재

1. Grouper에서 대상 그룹을 이름으로 검색해 열고 **Group actions → Join group**으로 사유를 제출한다.
    즉시 가입을 허용하는 그룹은 **My groups → Groups I can join**에서도 찾을 수 있다.
2. 다른 브라우저 프로필에서 승인자 `bob@example.org`로 로그인한다. **Miscellaneous → Forms → Forms waiting for my approval**에서
    **Actions → View form**을 열어 승인하거나 반려한다.
3. 승인 후 해당 그룹의 **Members**에서 신청자를 확인한다. 워크플로 데몬은 15초마다 상태를 처리한다. 신청 전에 Bob의 대기 목록을 열어 뒀다면 Grouper의 최대 5분
    캐시가 만료된 뒤 새로고침한다.

부서와 관계없이 같은 계정으로 네 가지 권한을 각각 신청할 수 있다.

| 신청 그룹 | 승인 후 받는 권한 |
| --- | --- |
| `access:VPN` | VPN 사용자 그룹 가입 |
| `access:Reporting` | 보고서 사용자 그룹 가입 |
| `access:RoomAAccess` | `RoomABookers` 역할을 통한 회의실 A 예약 |
| `access:ExpenseAccess` | `ExpenseApprovers` 역할을 통한 건당 500,000원 이하 운영비 결재 |

## 내 가입 그룹

**My groups → My memberships**에서 가입한 그룹을 확인하고 그룹이나 폴더 이름으로 검색한다.
승인형 그룹은 구성원에게 자기 그룹의 `READ` 권한을 준다. 예를 들어 VPN 가입이 승인되면 이 목록에 VPN이 나타난다.
그룹을 열면 다른 VPN 가입자도 볼 수 있다.
승인 대기 중인 신청은 **Miscellaneous → Forms → My forms**에서 확인한다.

## 운영비 한 건 신청하기

1. 결재를 맡을 직원(예: 권지원)이 `ExpenseAccess`를 신청하고 Bob이 승인한다.
2. Alice가 **운영비 신청** 양식에서 금액 `120000`, 용도 `회식비`, 사유 `팀 저녁 식사`를 제출하고 신청 번호를 확인한다.
3. 권지원이 **운영비 결재** 양식에서 **조회**를 실행한다. 본인 한도로 결재할 수 있는 대기 건이 나온다. 금액·용도·사유를 확인한 뒤
   **승인** 또는 **반려**를 선택하고 신청 번호를 입력해 실행한다.
4. Alice가 **내 운영비 신청 내역** 양식에서 처리 상태와 결재자를 확인한다. 결재자는 본인 건을 처리할 수 없다.
    500,000원을 넘는 신청도 접수한다. 현재 예제 역할로는 결재할 수 없는 금액이어서 대기 상태로 남는다.

## 그룹별 가입 정책

| 설정하려는 정책 | Grouper 설정 |
| --- | --- |
| 누가 그룹을 발견할 수 있는가 | 사용자나 그룹에 `VIEW` 부여. 제한하려면 전체 사용자에게 부여한 권한과 상위 권한도 확인한다. |
| 누가 신청할 수 있는가 | 승인 워크플로의 `initiate.allowedGroupId`에 신청 자격 그룹을 지정한다. 현재 네 예제는 모든 직원에게 열려 있다. |
| 본인이 즉시 가입할 수 있는가 | 허용할 사용자나 그룹에 `OPTIN` 부여. 승인 필수 그룹에서는 부여하지 않는다. |
| 관리자만 멤버를 추가할 수 있는가 | 신청 워크플로와 `OPTIN`을 끄고 담당자에게 `UPDATE`를 위임한다. |
| 조건을 충족하면 자동으로 가입하는가 | LDAP 로더나 하위 그룹 멤버십을 사용한다. 부서 그룹과 `RoomABookers` 역할이 각각의 예다. |

| 예제 | 누가 볼 수 있나 | 가입 | 셀프 탈퇴 |
| --- | --- | --- | --- |
| `access:examples:Community` | 전체 | 즉시 가입 | 가능 |
| `access:examples:DataLab` | 데이터 부서와 Bob | 데이터 부서만 즉시 가입 | 불가 |
| `access:DataResearch` | 데이터 부서와 Bob | 데이터 부서 신청, Bob 승인 | 불가 |
| `access:examples:Equipment` | 전체 | Bob이 직접 지정 | 불가 |
| `access:examples:IncidentReview` | Bob과 시스템 관리자 | Bob이 직접 지정 | 불가 |
| `access:org:department-Data` | 조직 그룹 정책에 따름 | AD 로더가 부서 변경을 반영 | AD에서 관리 |

데이터 부서 직원은 `access:custom` 폴더에 `CREATE` 권한이 있어 커스텀 그룹을 만들 수 있다.


## 리소스별 권한과 결재 한도

예를 들어 김민지로 회의실과 운영비 권한을 모두 신청하고 Bob으로 두 건을 승인한다. Bob은 회의실 관리 역할도 갖는다.
운영비 신청 그룹을 결재 역할에 연결한 멤버십에는 위임 근거 `DelegationReference=FIN-001`가 기록된다.
사용자 속성 예제로 권지원에게는 `CostCenter=FIN-OPS`가 지정되어 있다.

Grouper의 **My resource permissions** 양식에서 금액을 입력하면 로그인한 사람의 회의실 예약·관리 권한과 해당 금액의 결재 가능 여부를 확인할 수 있다. 승인 후 신청자로
500,000원과 500,001원을 차례로 입력하면 경계값을 확인할 수 있다. 이 조회용 GSH 템플릿은 시스템 권한으로 실행해 보호된 권한 정의를 읽는다. 조회 대상은 로그인한 사용자로
고정한다. 예약 시간표와 예산 잔액은 외부 업무 시스템의 데이터다.

`./start.sh grouper`는 [디렉터리 초기화](../grouper/mounts/scripts/bootstrap.gsh)를 먼저 실행한 뒤 [예제 데이터](../grouper/mounts/scripts/seed.gsh)를 등록한다. AD 프로필과 조직
멤버십은 LDAP에서 읽는다. 비용 센터·위임 근거·금액 한도는 Grouper에 저장한다.

## 알림

Grouper 결재 메일과 Keycloak 계정 메일은 Mailpit에서 확인한다.
Grouper의 ESB 소비자는 AD 사용자가 위 네 신청 그룹의 유효 멤버가 되거나
멤버십을 잃으면 relay로 직접 POST한다. 수동으로 멤버십을 바꿔도 같은 알림이 발생한다. `docker compose logs relay`에서
Change Log 순번, 그룹명, 사용자 ID를 확인할 수 있다.

Slack 전송을 사용하려면 `chat:write` 권한으로 앱을 워크스페이스에 설치하고 대상 채널에 봇을 초대한다.
Git에서 제외된 `.env`에 두 값을 넣고 `docker compose up -d relay`를 실행한다.

```dotenv
SLACK_BOT_TOKEN=xoxb-...
SLACK_CHANNEL_ID=C0123456789
```

relay는 `chat.postMessage`가 성공하면 Grouper에 HTTP 200을 반환한다. 두 값을 모두 비워 두면 로그만 기록한다.
실패한 이벤트는 Grouper가 재시도한다. relay는 실행 중에 마지막 성공 순번을 기억한다. 재시작이나 Slack 응답 유실 시 중복 알림이 생길 수 있다.

## Backstage에서 신청하고 승인하기

[Backstage](https://backstage.poc.localhost:8443/)를 열면 Keycloak으로 이동한다.
같은 브라우저에 유효한 `world` 세션이 있으면 바로 Catalog가 열린다. 사이드바에서 **Grouper**를 선택한다.
`world`의 `backstage` 클라이언트는
AD `Employee` 그룹에 열려 있다. 브라우저는 Authorization Code와 S256 PKCE로 로그인한다.

1. Alice로 로그인한다. **내 소속 그룹**에서 자신의 조직도 소속과 읽기 권한이 있는 PoC 그룹을 확인한다.
2. **가입 신청**에서 `access:VPN`을 선택하고 사유를 입력한다. 이미 가입했거나 신청이 진행 중이면 목록에서 빠진다.
3. 다른 브라우저 프로필에서 `bob@example.org`로 로그인하고 **Grouper → 승인 대기**를 연다.
   화면을 이미 열어 두었다면 **새로 고침**을 누른다. Alice의 신청 사유와 대상 그룹을 확인하고 **승인**을 누른다.
   대기 건수에는 로그인한 사용자가 현재 단계에서 승인할 수 있는 신청만 포함한다.
4. Grouper가 멤버십을 부여하면 Alice의 화면에서 **새로 고침**을 눌러 결과를 확인한다.

Backstage의 Grouper 플러그인은 VPN, Reporting, 회의실, 운영비 권한 및 DataResearch 가입 양식을 제공한다.
Backstage의 Node.js 백엔드가 Catalog, Search, Settings와 OIDC 세션을 제공한다. 카탈로그 항목은 설정 파일에서 등록한다.
Backstage는 [플러그인별 DB 설정](../backstage/mounts/app-config.backend.yaml)에 따라 `backstage` DB에 플러그인마다 별도 스키마를 만든다. 결재 플러그인은 `grouper` DB의 `groups` 스키마에 알림 처리 이력을 저장한다. 직원의 검증된 이메일로 Catalog 사용자를 찾는다.
Envoy Gateway의 [HTTPRoute](../config/resource/grouper.yaml)는 `/api/groups`를 포함한 Backstage 요청을 `backstage:8080`으로 전달한다.
Backstage 백엔드는 Keycloak에서 사용자 액세스 토큰을 `grouper` 대상 토큰으로 교환한다.
내부 Grouper WS는 토큰과 UserInfo의 이메일로 AD 사용자를 식별한다. 백엔드는
`getGroups`로 멤버십을 조회하고 `portalWorkflow` GSH 템플릿으로 신청과 결재를 처리한다.
신청과 승인은 Grouper 워크플로에 기록된다. DataResearch의 신청 자격과 각 단계의 승인자는 Grouper가 판정한다.
**내 조직도 그룹**에는 자신이 속한 부문·부서·팀이 표시된다. ADMIN 또는 UPDATE 권한이 있으면 **내가 관리하는 그룹**에 해당
PoC 그룹이 나타난다. **내 신청·결재 이력**에서는 내가 신청·승인·반려한 시각과 해당 신청의 현재 상태를 확인할 수 있다.

**Notifications → Grouper**에서 결재 알림을 확인할 수 있다. Backstage는 15초마다 Grouper 워크플로를
조회한다. 현재 승인 대기 중인 건은 해당 단계의 그룹 관리자에게 알리고 승인·반려 결과는 신청자에게 보낸다.
알림을 열면 Grouper 페이지로 이동한다. Grouper 기본 UI에서 처리한 건도 포함된다.
승인 단계가 시작되면 PostgreSQL이 수신자를 기록한다. Backstage 재기동 중에 처리된 요청도 이 기록을 바탕으로 전달된다.

### API 명세

[APIs](https://backstage.poc.localhost:8443/api-docs)에서 API를 열면 Scalar로 요청·응답 형식을 볼 수 있다.
Grouper 가입·결재 API는 이 PoC의 `/api/groups`를 설명한다. 별도 항목인 Grouper Web Services는
7.10.1 배포본의 Swagger 원본이다. 이 PoC에서는 WS 서버를 공개하지 않아 참조용으로 제공한다.
Keycloak Admin REST API는 26.8.2 배포 명세에 관리자 호스트와 Bearer 인증을 지정했다.
Scalar의 **Test Request**는 Backstage 백엔드를 통해 호출한다. Grouper 가입·결재와 Keycloak Admin은
**Bearer Token**을 비워 두면 로그인한 사용자의 Keycloak 액세스 토큰을 가져온다. 다른 권한으로 시험하려면
해당 API의 토큰을 직접 입력한다. SCIM은 워크스페이스에서 발급한 Bearer 토큰을 입력한다.
백엔드는 각 명세의 API 경로로 요청을 보내고 브라우저 쿠키는 전달하지 않는다.
대상 서비스는 `X-Forwarded-For`와 `Forwarded`에서 Envoy가 확인한 클라이언트 IP와 프록시 경로를 볼 수 있다.
프록시 대상은 `backstage/mounts/examples/catalog.yaml`의 API 엔티티에 선언한다. `test-server`는 외부 URL과
허용 경로, `test-upstream`은 내부 서비스 주소, `token-scopes`는 자동 인증에 사용할 Keycloak 스코프다.
OpenAPI 3.2의 `QUERY`도 요청 본문을 포함해 전달할 수 있다.

SCIM 2.0은 RFC 7643·7644에 기반한 API Commons의 OpenAPI 프로필(CC BY-NC-SA 4.0)을 사용한다.
원본의 경로와 스키마를 유지하고 서버 주소와 인증만 PoC 워크스페이스에 맞췄다. 서버가 지원하는 기능은
`ServiceProviderConfig`에서 확인할 수 있다. [SCIM 프로필 원본][scim-profile] · [RFC 7644][scim-rfc]

[scim-profile]: https://github.com/api-commons/identity/tree/3887bac66113926820d1352516fd90bb095fd0d0/standard/scim-2.0
[scim-rfc]: https://www.rfc-editor.org/rfc/rfc7644
