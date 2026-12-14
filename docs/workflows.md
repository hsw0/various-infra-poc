# 신청과 결재

1. Grouper에서 대상 그룹을 이름으로 검색해 열고 **Group actions → Join group**으로 사유를 제출한다.
    즉시 가입을 허용하는 그룹은 **My groups → Groups I can join**에서도 찾을 수 있다.
2. 다른 브라우저 프로필에서 승인자 `bob@example.org`로 로그인한다. **Miscellaneous → Forms → Forms waiting for my approval**에서
    **Actions → View form**을 열어 승인하거나 반려한다.
3. 승인 후 해당 그룹의 **Members**에서 신청자를 확인한다. 워크플로 데몬은 15초마다 상태를 처리한다. 신청 전에 Bob의 대기 목록을 열어 뒀다면 Grouper의 최대 5분
    캐시가 만료된 뒤 새로고침한다.

부서와 관계없이 같은 계정으로 두 가지 권한을 각각 신청할 수 있다.

| 신청 그룹 | 승인 후 받는 권한 |
| --- | --- |
| `access:VPN` | VPN 사용자 그룹 가입 |
| `access:Reporting` | 보고서 사용자 그룹 가입 |

## 내 가입 그룹

**My groups → My memberships**에서 가입한 그룹을 확인하고 그룹이나 폴더 이름으로 검색한다.
승인형 그룹은 구성원에게 자기 그룹의 `READ` 권한을 준다. 예를 들어 VPN 가입이 승인되면 이 목록에 VPN이 나타난다.
그룹을 열면 다른 VPN 가입자도 볼 수 있다.
승인 대기 중인 신청은 **Miscellaneous → Forms → My forms**에서 확인한다.

## 그룹별 가입 정책

| 설정하려는 정책 | Grouper 설정 |
| --- | --- |
| 누가 그룹을 발견할 수 있는가 | 사용자나 그룹에 `VIEW` 부여. 제한하려면 전체 사용자에게 부여한 권한과 상위 권한도 확인한다. |
| 누가 신청할 수 있는가 | 승인 워크플로의 `initiate.allowedGroupId`에 신청 자격 그룹을 지정한다. 현재 두 예제는 모든 직원에게 열려 있다. |
| 본인이 즉시 가입할 수 있는가 | 허용할 사용자나 그룹에 `OPTIN` 부여. 승인 필수 그룹에서는 부여하지 않는다. |
| 관리자만 멤버를 추가할 수 있는가 | 신청 워크플로와 `OPTIN`을 끄고 담당자에게 `UPDATE`를 위임한다. |
| 조건을 충족하면 자동으로 가입하는가 | LDAP 로더나 하위 그룹 멤버십을 사용한다. |

| 예제 | 누가 볼 수 있나 | 가입 | 셀프 탈퇴 |
| --- | --- | --- | --- |
| `access:examples:Community` | 전체 | 즉시 가입 | 가능 |
| `access:examples:DataLab` | 데이터 부서와 Bob | 데이터 부서만 즉시 가입 | 불가 |
| `access:DataResearch` | 데이터 부서와 Bob | 데이터 부서 신청, Bob 승인 | 불가 |
| `access:examples:Equipment` | 전체 | Bob이 직접 지정 | 불가 |
| `access:examples:IncidentReview` | Bob과 시스템 관리자 | Bob이 직접 지정 | 불가 |
| `access:org:department-Data` | 조직 그룹 정책에 따름 | AD 로더가 부서 변경을 반영 | AD에서 관리 |

데이터 부서 직원은 `access:custom` 폴더에 `CREATE` 권한이 있어 커스텀 그룹을 만들 수 있다.

`./start.sh grouper`는 [디렉터리 초기화](../grouper/mounts/scripts/bootstrap.gsh)를 먼저 실행한 뒤 [예제 데이터](../grouper/mounts/scripts/seed.gsh)를 등록한다. AD 프로필과 조직
멤버십은 LDAP에서 읽는다.

## 알림

Grouper 결재 메일과 Keycloak 계정 메일은 Mailpit에서 확인한다.
Grouper의 ESB 소비자는 AD 사용자가 위 두 신청 그룹의 유효 멤버가 되거나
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
