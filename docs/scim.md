# SCIM 멤버십 동기화

Bob이 신청을 승인하면 Grouper의 SCIM 2.0 프로비저너가 두 워크스페이스에 사용자를 만들고 해당 그룹에 추가한다.
`awsIamIdC`와 `workOs`는 신청 그룹 `access:VPN`, `access:Reporting`, `access:RoomAAccess`, `access:ExpenseAccess`를 공통으로 동기화한다.
`access:org`에서는 이름이 `division-`, `department-`, `team-`으로 시작하는 그룹이 폴더의 설정을 상속한다.
AD에 새 팀을 만들면 30초 주기의 LDAP 로더가 Grouper에 반영한다. 팀과 멤버십은 SCIM으로도 전달된다. `Grouper-Admin`은 대상에서 제외한다.
사용자의 마지막 가입 경로가 사라지면 SCIM 그룹에서 빠진다. 대상 사용자 계정은 보존한다.
Change Log 작업은 15초마다 실행된다. 두 대상 모두 5분마다 전체 동기화를 실행한다. WorkOS 전체 동기화는 대상 그룹을 대조해 SCIM 쪽에서 빠진 멤버십도 복원한다.
초기화 스크립트가 대상 그룹을 등록하고 Grouper 데몬이 전송을 맡는다. 처음 기동하면 다음 동기화부터 SCIM에서 결과를 볼 수 있다.

## 결과 조회

[SCIM 관리 UI](https://scim.poc.localhost:8443/)에서 AD의 `admin@example.org`로 로그인한다.
암호는 `.local/samba-admin`에 있다. **IAM Identity Center**와 **WorkOS** 워크스페이스에서 각각 그룹과 멤버, 사용자, SCIM 요청 로그를 확인할 수 있다.
Keycloak은 AD에서 동기화한 `/ldap/KC Realm Admin` 그룹에만 `scim-ui`의 `restricted-access` 역할을 부여한다.
이 그룹의 구성원만 관리 UI에 로그인할 수 있다. 워크스페이스 소유자는 `admin@example.org`다.
관리 UI는 Keycloak `world`에서 S256 PKCE로 로그인한다. UI는 `svc_scim_ui` 계정으로 SCIM API와 같은 DB를 읽고 쓴다.

사용자 이름은 Grouper AD subject ID(예: `minji.kim`), 그룹 이름은 Grouper 전체 경로다. 그룹의 `members[].value`는
SCIM에서 발급한 사용자 ID다. 아래에서 `Groups` 대신 `Users`를 조회하면 두 값을 대조할 수 있다.

| 데이터 | SCIM 속성 | 원본 |
| --- | --- | --- |
| 사용자·그룹 외부 식별자 | `externalId` | 각각 Grouper 멤버 ID, Grouper 그룹 ID |
| 성과 이름 | `name.familyName`, `name.givenName` | Samba AD `sn`, `givenName` |
| 표시 이름 | `displayName` | Samba AD `displayName` |
| 기본 업무 이메일 | `emails`의 `type: work`, `primary: true` 항목 | Samba AD `mail` |
| 부서 | Enterprise User 확장의 `department` | Samba AD `department` |
| 직군 | `userType` | Samba AD `businessCategory` |
| 직무 | `title` | Samba AD `title` |

새 사용자는 `active: true`로 생성한다. 전체 동기화는 이미 생성한 사용자와 그룹에도 새 매핑을 반영한다.
Samba AD는 `svc_grouper`에 사용자 OU의 `businessCategory` 읽기 권한을 부여한다.

```sh
base=https://scim.poc.localhost:8443/ws/164c630f-4f2a-45e3-914f-e2b77be139a5/scim/v2
printf 'Authorization: Bearer %s\n' "$(docker compose exec -T toolbox poc-runtime scim-workos-token)" |
  curl --fail --silent --show-error --header @- \
    --cacert <(docker compose exec -T toolbox poc-runtime gateway-ca) \
    --get --data-urlencode 'filter=displayName eq "access:VPN"' "$base/Groups"
```

IAM Identity Center를 조회할 때는 경로의 워크스페이스 ID를 `c3c2b806-418b-4e41-8643-02427334327c`로, Toolbox 명령의 토큰 이름을 `scim-token`으로 바꾼다.
Backstage API 문서의 **SCIM 2.0**은 IAM Identity Center를, **SCIM 2.0 (WorkOS)**는 WorkOS 워크스페이스를 사용한다.

## 구성

수신 서버는 [scim-server-impl-go](https://github.com/scimsandbox/scim-server-impl-go) 0.2.4다.
PostgreSQL의 전용 `scim` 데이터베이스에 워크스페이스 두 개를 만들고 각 토큰의 SHA-256 해시를 저장한다.
기존 설치에서 `./start.sh grouper`를 실행하면 기존 워크스페이스를 IAM Identity Center 대상으로 계속 쓰고 WorkOS 워크스페이스를 추가한다.
대상 주소와 작업 주기는 `grouper/templates/scim-targets.properties`, 공통 속성 매핑은 `grouper/templates/scim-provisioner.properties`에 둔다.
`./init-local.sh`를 실행하면 Toolbox가 두 파일을 합친다. Compose는 이 설정을 `grouper-web`(UI·API)와 `grouper-worker`(LDAP 로더·SCIM·예약 작업)에 읽기 전용으로 마운트한다.
SCIM 설정이 바뀌면 `./init-local.sh`를 실행하고 두 서비스를 재시작하면 된다.
IAM Identity Center 프로비저너는 사용자·그룹 전체를 조회할 때 `cursor`를 사용하며 멤버십 변경은 요청당 최대 100개씩 보낸다.
AWS의 그룹 조회 응답에는 멤버 목록이 비어 있으므로 Grouper는 자체 동기화 기록으로 추가·제거를 계산한다. AWS 쪽에서만 변경한 멤버십은 이 방식으로 대조할 수 없다.
WorkOS 프로비저너는 `Accept`와 `Content-Type`에 `application/scim+json`을 보내며 요청 본문은 UTF-8로 인코딩한다.
두 설정 모두 기본 전송 대상은 로컬 mock이다. 실제 AWS·WorkOS 테넌트에서 사용자 생성과 그룹 변경을 별도로 확인한다.

- [Grouper의 AWS 가이드](https://grouper.atlassian.net/wiki/spaces/Grouper/pages/28564269/Grouper+provisioning+SCIM+for+AWS)에 따라 `scimType = AWS`와 증분 추가·제거를 사용한다. 그룹 생성에는 `active`를 보내지 않는다. 이 PoC의 AWS 패치는 멤버십 전체 교체를 허용하지 않는다.
- [ChatGPT 가이드](https://grouper.atlassian.net/wiki/spaces/Grouper/pages/28564317/Grouper+provisioning+SCIM+for+OpenAI+-+ChatGPT)는 사용자 프로비저닝 예제다. 실제 디렉터리 연결 전에는 발급받은 URL·토큰으로 테스트 계정의 이메일과 `userName` 매칭, 기존 계정의 조회 여부, 그룹·멤버십 지원을 확인한다. 관리자 역할은 별도로 점검한다.

AlmaLinux 빌드 단계에서 Grouper 7.10.1의 SCIM 클라이언트에 패치를 적용한 뒤 컴파일한다. 컴파일한 클래스는 Grouper 이미지에 넣고 대상별 설정은 Compose에서 마운트한다.
스키마와 라이선스는 [scim-server-db v0.2.1][schema]에서 가져왔다.
샌드박스가 SCIM 요청 본문과 응답을 기록하므로 예제 계정으로 테스트한다.

## 추가·회수 테스트

`python3 test/scim-org.py`는 두 워크스페이스에서 사용자 속성, 조직도 그룹과 멤버십, 관리자 그룹 제외, 토큰 격리를 확인한다.
이어서 임시 AD 팀을 만든다. WorkOS mock의 PATCH 응답에서 멤버 제거를 확인한 뒤 전체 동기화로 같은 그룹에 멤버가 복원되는지 검사한다. AD에서 멤버와 팀을 제거했을 때의 결과는 두 대상에서 대조한다.

`test/scim-protocol.gsh`는 컨테이너 내부 HTTP 서버로 AWS 커서 조회와 멤버십 요청, WorkOS 헤더와 한글 본문을 확인한다.

```sh
docker compose exec -T grouper-web sh -c 'tee /tmp/scim-protocol.gsh >/dev/null' <test/scim-protocol.gsh
docker compose exec -T grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/scim-protocol.gsh
```

새 설치에서 다음 명령을 실행한다. 테스트는 이하나를 VPN 그룹에 추가하고 회수한 뒤 SCIM API에서 두 결과를 확인한다.

```sh
docker compose exec -T grouper-web sh -c 'cat > /tmp/scim-membership.gsh' <test/scim-membership.gsh
docker compose exec -T grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/scim-membership.gsh
```

[schema]: https://github.com/scimsandbox/scim-server-db/tree/79e42dd903a740c633694c0f4f038c89dcbfd34a
