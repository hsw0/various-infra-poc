# 스타터킷 테스트 가이드

직원 포털을 빠르게 점검하려면 [Backstage를 시작](setup.md#첫-실행)하고 [브라우저 준비](#브라우저)를 마친 뒤 `node test/backstage-smoke.ts alice`를 실행하세요. 로그인과 계정 메뉴, Grouper 통합 로그인, 카탈로그와 API 조회가 정상적으로 작동하는지 확인합니다. 이 검사에서는 좌석이나 권한을 신청하지 않습니다.

## 목적별 테스트 선택

| 확인할 내용 | 필요한 [서비스 묶음](setup.md#서비스-묶음) | 테스트가 환경에 미치는 영향 |
| --- | --- | --- |
| [설정, 입력값 검증, 알림 재시도](#서비스-기동-없이-실행하는-회귀-테스트) | 없음 | 모의 응답과 임시 파일 사용 |
| [로그인, AD SID·GUID 열람 범위](#브라우저) | 프로필 검사는 `grouper`, API 검사는 `backstage` | 로그인과 조회 기록 생성 |
| [ChatGPT 예산과 Figma 좌석 정책](#좌석-동기화와-승인) | `grouper` | **빈 실습 환경 전용**. 검사 후 임시 멤버십을 회수하고 변경 이력은 보존 |
| [좌석 배정과 AWS·Figma 팀 권한 승인](#브라우저에서-신청과-운영자-화면-확인하기) | `backstage` | **빈 실습 환경 전용**. 승인 후 좌석과 권한을 반납하고 신청 이력은 보존 |
| [업무 권한 신청과 승인](#신청과-결재) | `grouper` 또는 `backstage` | 반납 전까지 권한이 유지되고 반납 후에도 이력은 남음 |
| [AD 조직도와 관리자 권한](#디렉터리와-관리자-권한) | `grouper` | 일부 검사는 임시 계정을 만들거나 관리자 권한을 잠시 회수 |
| [SCIM과 메일·알림](#scim과-메일) | `grouper` | 임시 프로필과 멤버십 변경, Mailpit 메일 생성 |
| [이미지와 볼륨 점검](#이미지와-볼륨-점검) | 서비스별 또는 `all` | 파일 권한 검사와 임시 파일 생성·정리 |
| [게이트웨이 라우팅과 요청 한도](gateway.md) | `gateway-tests` | 일부 경로에서 일시적인 429·503 발생 |
| [재시작](#재시작-후-복구)과 [지연 복구](#지연이-사라진-뒤에도-장애가-이어지는지-확인하기) | `all` | **전용 환경에서만 실행**. DB와 로그인 중단, 조회 지연 발생 |
| [도메인 가입과 Kerberos](#kerberos-암호화-유형과-el10) | `ad` 또는 `sso` | 임시 OU와 클라이언트 생성·정리 |

신청과 결재를 테스트하면 로컬 Grouper와 PostgreSQL에 이력이 남습니다. 권한을 반납해도 SCIM 사용자 ID는 유지됩니다. 외부로 알림이 나가지 않도록 Slack 봇과 채널을 연결하지 않은 실습 환경을 사용하세요.

### 처음부터 끝까지 검사하는 순서

1. [새 프로젝트](setup.md#기존-실습-데이터를-보존하고-새-프로젝트로-시작하기)에서 `backstage`를 시작하고 [브라우저](#브라우저)를 준비합니다.
2. **아무도 신청하기 전에** `python3 -B test/scim-org.py --fresh`를 실행합니다. Slack에만 직원이 등록돼 있고 AWS, ChatGPT Enterprise, Figma에는 사용자가 없어야 합니다.
3. 이하나와 백노아 계정으로 [좌석 동기화](#grouper에서-좌석-동기화-실행하기)를 먼저 검사합니다. 이어서 `node test/portal-seats.ts minji.kim all --fresh`를 실행해 [포털 신청부터 반납](#브라우저에서-신청과-운영자-화면-확인하기)까지 마칩니다. 이 브라우저 검사에서 `--fresh`는 신청자인 김민지에게 기존 SCIM 계정이 없는지만 확인합니다.
4. [사내 앱 로그인](#로그인한-채로-권한-반납과-만료-확인하기)을 확인합니다. `python3 -B test/scim-org.py`와 [프로필 검사](#브라우저)를 다시 실행하면 반납한 뒤의 계정까지 대조할 수 있습니다.

신청이나 반납이 포함된 검사는 한 번에 하나씩 실행하세요. 다시 검사할 때는 `--fresh`를 뺍니다. 이미 배정된 좌석이나 권한이 있거나 처리 중인 신청이 있다면 해당 검사의 시작 조건을 먼저 확인하세요.

### 테스트 환경 준비

명령은 저장소 루트에서 실행합니다. 로컬에서는 `./start.sh backstage`, Cloud에서는 `bash scripts/codex-cloud.sh up backstage`로 시작하세요. 표에서 `grouper`가 필요한 검사도 `backstage` 환경에서 실행할 수 있습니다. 재시작이나 지연 실험을 할 때는 `all`로 서비스를 추가하세요.

- **빈 환경**은 초기화를 마친 뒤 아직 좌석이나 권한을 신청하지 않은 실습 환경입니다. `docker compose down`으로 종료한 뒤 다시 시작해도 이전 멤버십과 이력은 남습니다. 기존 볼륨을 삭제하지 말고 실습 환경을 따로 만드세요. 두 환경을 한 머신에서 동시에 실행하면 [호스트 포트](poc-infra.md#네트워크와-설정-파일)가 충돌합니다.
- 서비스를 시작할 때와 **같은 실행 환경**을 사용하세요. `COMPOSE_PROJECT_NAME`이나 `CONTAINER_ENGINE`을 따로 지정했다면 테스트 셸에서도 같은 값을 설정합니다. Podman에서는 아래의 `docker compose`를 `podman compose`로 바꿉니다.
- **계정과 인증서**는 [초기화](setup.md#로컬-계정과-tls)에서 준비합니다. 테스트 계정은 `.local/`에 있고 [브라우저 테스트](../test/browser.ts)는 Toolbox에서 현재 Gateway 인증서를 읽습니다. `*.poc.localhost`를 찾지 못하면 [이름 해석](setup.md#브라우저가-주소를-찾지-못할-때)을 확인하세요.
- **검사가 실패하면** 다음 단계로 넘어가기 전에 종료 코드와 첫 오류를 확인하세요. 신청이나 승인 직후 연결이 끊겼다면 이력과 멤버십부터 조회하세요. 응답이 도착하지 않아도 서버에는 변경 사항이 저장됐을 수 있습니다.

### Codex Cloud에서 호스트 테스트 실행하기

[Cloud 실행기](poc-infra.md#codex-cloud)로 서비스를 시작한 뒤 같은 실행기의 `run`으로 테스트를 실행하세요. 그러면 테스트에서 호출하는 Docker도 안쪽 엔진에 연결됩니다. 셸에 Docker 환경 변수를 따로 설정할 필요가 없습니다.

`./scripts/codex-cloud.sh test`에는 [CPU를 올려 차단과 복구를 확인하는 검사](load-shedding.md)가 포함됩니다. 이 검사를 마친 뒤 브라우저나 GSH 검사를 시작하세요. 여러 검사를 동시에 실행하면 정상 응답을 기대한 요청에도 503이 반환될 수 있습니다. 이때는 다른 작업을 멈추고 같은 조건에서 부하 검사만 다시 실행한 뒤 [오류 응답 플래그](gateway-errors.md#어떤-응답을-바꾸나)를 확인합니다.

```bash
./scripts/codex-cloud.sh compose ps -a
./scripts/codex-cloud.sh run node test/backstage-smoke.ts alice
```

여러 검사를 이어서 실행하려면 `./scripts/codex-cloud.sh run bash`로 셸을 열고 아래 명령을 그대로 실행하세요. `exit`를 입력하면 원래 셸로 돌아옵니다. 서비스를 다시 시작해 설정 사본이 바뀌면 새 셸을 여세요. Cloud에서 Gateway를 검사할 때는 `bash scripts/codex-cloud.sh up gateway-tests`를 먼저 실행한 뒤 `bash scripts/codex-cloud.sh test`를 실행합니다.

## 서비스 기동 없이 실행하는 회귀 테스트

[테스트 패키지](../test/package.json)는 Node.js 24와 pnpm 12.30.1을 사용합니다. 저장소 루트에서 아래 명령을 실행하면 [잠금 파일](../test/pnpm-lock.yaml)에 맞춰 의존성을 설치한 뒤 검사를 시작합니다. Chromium과 실행 중인 서비스는 필요 없습니다.

```sh
(
  cd test
  pnpm install --frozen-lockfile
  pnpm test
)
```

`test` 폴더에서 실행해야 Corepack이 [지정한 pnpm 버전](../test/package.json)을 찾을 수 있습니다. pnpm 명령이 없다면 Node.js 24에서 `corepack pnpm`을 사용하세요. `pnpm test`는 TypeScript 7.1.2로 [브라우저 테스트의 타입](../test/tsconfig.json)을 검사한 뒤 포털과 알림 단위 테스트를 실행합니다. 저장소 루트에서 타입만 검사하려면 `pnpm --dir test run typecheck`를, 단위 테스트만 실행하려면 `node --test test/*.test.ts`를 사용하세요. [Backstage 앱의 타입 검사](backstage-configuration.md#변경-후-다시-확인하기)는 별도로 실행합니다.

다른 구성 요소는 변경한 부분에 맞춰 아래 명령을 고릅니다. Python 워크스페이스는 `uv`와 Python 3.12~3.14를 사용합니다.

```sh
uv run --frozen --package bootstrap python -m unittest discover -s test -p 'test_*.py'
bash test/start-progress.sh
bash test/config-export.sh
bash test/smtp-renewal.sh
go test relay/image/src/main.go relay/image/src/main_test.go
(cd loadshed/image && go test ./...)
```

| 대상 | 통과 기준 |
| --- | --- |
| Python | 조직을 옮겨도 수동으로 부여한 멤버십이 유지되는지, Gateway 인증서 갱신이 중단돼도 복구되는지 검사합니다. Keycloak 설정 참조와 라이선스 일괄 저장·재조회도 확인합니다. |
| [포털의 업무 도구](../test/portal-services.test.ts) | 월 예산과 Figma 좌석의 유효 범위를 검사합니다. 신청 이력과 실제 배정 상태가 다를 때 표시할 내용도 확인합니다. |
| [Backstage 동료 프로필](../test/portal-profile.test.ts) | 사내 아이디 하나만 허용하고 [동료에게 표시할 항목](backstage-configuration.md#본인과-동료의-프로필-조회)만 반환합니다. 서비스 계정이 하나도 없는 경우와 조회 실패를 구분합니다. |
| Backstage 알림 | 알림을 보내거나 발송 기록을 저장하지 못해도 다른 수신자에게는 알림을 전달합니다. 실패한 작업은 다음 실행 때 다시 시도합니다. |
| 시작과 내보내기 | 모의 엔진에서 시작 순서와 오류가 난 단계를 확인합니다. 설정 내보내기 검사에서는 Compose CLI로 마운트를 점검하고 사본에서 비공개 파일이 제외되는지 확인합니다. |
| SMTP 인증서 | 임시 디렉터리에서 만료가 임박한 인증서만 교체하고 SMTP 계정을 유지합니다. OpenSSL과 `sha256sum`을 사용합니다. |
| Go | 모의 Slack API로 알림 중계기의 중복 처리와 전송 오류를 검사합니다. RLS의 검사 대상은 [부하 차단 정책](load-shedding.md)입니다. |

셸 파일이나 편집 규칙을 바꿨다면 각 도구를 설치한 환경에서 다음 검사도 실행합니다. `shfmt -d`는 변경이 필요한 부분을 출력합니다.

```sh
git ls-files -z '*.sh' | xargs -0 shellcheck
git ls-files -z '*.sh' | xargs -0 shfmt -d
editorconfig-checker -ignore-defaults
```

## 브라우저

먼저 [테스트 패키지 설치와 타입 검사](#서비스-기동-없이-실행하는-회귀-테스트)를 마칩니다. Node.js 24가 `.ts` 파일을 직접 실행합니다. [테스트 실행기](../test/browser.ts)는 현재 디렉터리의 `.local/`에서 계정을 읽고 Toolbox에서 인증서를 가져옵니다. **저장소 루트에서 실행하세요.** Cloud에서는 [안쪽 엔진을 사용하는 셸](#codex-cloud에서-호스트-테스트-실행하기)을 준비합니다.

Chromium의 기본 경로는 `/usr/bin/chromium`입니다. 다른 위치에 설치했다면 `CHROMIUM`에 실행 파일 경로를 지정하세요. 설치된 브라우저가 없으면 아래 명령으로 테스트 패키지에 맞는 Chromium을 받습니다.

```sh
pnpm --dir test exec playwright install chromium
export CHROMIUM="$(cd test && node -p "require('playwright').chromium.executablePath()")"
```

아래 검사는 기본 실습 데이터가 있는 환경에서 실행하며 신청서나 좌석 상태를 변경하지 않습니다. 포털의 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 직접 열어 결과를 대조할 수도 있습니다.

| 명령 | 확인할 결과 |
| --- | --- |
| `node test/backstage-smoke.ts alice` | `backstage`에서 로그인과 계정 메뉴, 서비스 목록과 검색을 검사합니다. **개인 설정 → 일반 → 내 프로필**의 AD 식별자와 서비스 계정은 Scalar API 문서에서 조회한 값과 같아야 합니다. 동료 프로필에는 업무 권한과 좌석 정보가 보이지 않습니다. Grouper에 로그인해 둔 채 포털의 두 메뉴에서 각각 로그아웃합니다. 다른 탭을 열거나 화면을 새로 고쳐도 로그아웃 상태가 유지되고 **다시 로그인**을 눌러야 포털이 열립니다. Keycloak 관리자 API를 호출하면 직원은 403, 관리자는 200을 받아야 합니다. |
| `node test/ad-profile.ts` | Grouper에서 직원이 본인과 동료, 외주 인력의 SID, Object GUID, Consistency GUID와 서비스 ID를 볼 수 있는지 검사합니다. 조회한 값을 Samba와 각 SCIM 디렉터리의 값과 대조합니다. |
| `node test/ad-profile-ws.ts` | `backstage` 환경에서 관리자, Alice, Bob, 이하나 계정으로 토큰을 교환합니다. Grouper에서 로그인 이름과 GUID로 동료 계정을 조회하고 포털에서 본인 계정을 조회합니다. 조회한 AD 식별자와 서비스별 사용자 ID가 원본과 일치하는지 대조합니다. |
| `node test/oidc.ts` | 암호 로그인과 데모 로그인에서 토큰 갱신 전후의 값을 비교합니다. ID 토큰, 액세스 토큰, UserInfo와 인트로스펙션 응답의 `sub`는 AD의 Consistency GUID와, `name`은 표시 이름과 대조합니다. 로그아웃 후 토큰 상태도 검사합니다. 외주 직원은 개인 계정에 로그인할 수 있지만 Grouper에 접속하면 403을 받습니다. |
| `node test/group-menus.ts` | 부서가 다른 Alice와 김민지의 즉시 가입 목록은 서로 다릅니다. Bob이 관리하는 그룹 목록에는 Community가 보여야 합니다. |
| `node test/scim-ui.ts` | 관리자가 네 워크스페이스의 그룹과 요청 로그를 볼 수 있는지 확인합니다. 일반 직원은 기존 로그인 세션이 있어도 관리 화면에 들어갈 수 없습니다. |
| `node test/master-admin.ts` · `node test/world-admin.ts` | 각각 초기 관리자와 AD 관리자로 Keycloak의 realm 설정을 엽니다. |
| `node test/mail.ts` | Mailpit 받은편지함과 메시지 조회 API가 모두 응답합니다. |

[프로필 검사](../test/ad-profile.ts)에서는 서비스 ID까지 표시돼야 하므로 Slack의 첫 동기화가 끝난 뒤 실행하세요. [디렉터리 검사](#디렉터리와-관리자-권한)에서는 전체 직원 명단과 잘못된 속성값의 처리 방식도 확인합니다. [Web Services 예제](licenses.md#web-services)의 `set` 명령은 멤버십을 바꾸므로 좌석 검사를 실행할 환경에서는 주의하세요.

## 좌석 동기화와 승인

**한 환경에서 좌석 동기화와 포털 승인을 모두 확인하려면 Grouper 셸(GSH) 검사를 먼저 끝내고 Backstage에서 신청하세요.** 사용자를 그룹에 직접 가입시키거나 CLI로 좌석을 지정하면 검사의 초기 조건이 달라집니다.

### 원장과 승인 규칙만 검증하기

`./test/postgres-init.sh`는 로컬에서 빌드한 Grouper 이미지와 Compose에 지정한 PostgreSQL 이미지를 사용합니다. 처음이라면 `docker compose build grouper-web`을 먼저 실행하세요. 호스트에는 `jq`와 `openssl`이 필요합니다. 검사는 임시 PostgreSQL 컨테이너의 루프백에서만 실행하며 종료할 때 데이터를 지웁니다. 실행 중인 실습 환경의 계정과 DB는 사용하지 않습니다.

- DB와 스키마의 소유자, UTF-8 인코딩, 문자 분류와 정렬을 확인합니다. 초기화 SQL을 다시 적용해도 SCIM 워크스페이스 네 개(IAM Identity Center, ChatGPT Enterprise, Figma, Slack)가 유지돼야 합니다.
- [스키마 검사](../test/licenses.sql)는 원장 계정의 쓰기 범위, 좌석 속성과 반납 한도를 검사합니다. 초기화한 스키마에 사용자 정의 함수·프로시저·트리거가 없고 Backstage가 결재 알림 뷰를 읽을 수 있어야 합니다.
- [원장 검사](../test/seat-ledger.groovy)는 Grouper 이미지에 포함된 Java 코드를 호출해 같은 직원에게 두 서비스의 예산을 배정합니다. 이어서 동시 승인, 외부 변경, 만료된 승인, 부분 실패와 재시도, 마지막 한 명의 반납을 검증합니다.

### Grouper에서 좌석 동기화 실행하기

`grouper`, `backstage`, `all` 중 하나로 시작한 전용 환경에서 실행하세요. `app:chatgpt:users`와 `app:figma:users`에는 **활성 여부와 관계없이 구성원이 한 명도 없어야** 하며 미반영 좌석과 대기 중인 신청도 없어야 합니다. [매출 예측 예시](scim.md#새-서비스-추가하기)를 추가했다면 `app:test-forecast:users`에도 같은 조건이 적용됩니다. Bob은 좌석 운영자입니다. 검사 중에 이하나(`hana.lee`)와 백노아(`noah.baek`)에게 임시로 좌석을 배정합니다. 반납 후에도 SCIM 계정과 처리 이력은 남을 수 있습니다.

```sh
docker compose exec -T grouper-web tee /tmp/license-sync.gsh < test/license-sync.gsh >/dev/null
docker compose exec -T grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/license-sync.gsh
```

[동기화 검사](../test/license-sync.gsh)는 Figma View의 월 예산이 0인지 확인한 뒤 Dev와 View 사이의 전환을 검증합니다. 이어서 Figma 예약 작업을 실행해 새 변경표가 만들어지고 이전 표가 만료되는지 검사합니다. ChatGPT Enterprise의 월 예산이 빠지면 상태는 `REVIEW`로 남습니다. 예산을 입력해도 읽기 전용 모드에서는 `PENDING`으로만 기록됩니다. 이 GSH 프로세스에서만 쓰기를 켠 뒤 월 예산을 6,000센트에서 7,500센트로 바꾸고 같은 동기화를 반복합니다.

마지막에는 임시 멤버십과 예산을 회수한 뒤 아래 문구를 출력합니다. 변경 이력은 남습니다.

```text
Verified Figma manual approval, ChatGPT read-only mode, budget updates, recovery and removal
```

원장에 반영한 직후 동기화가 중단된 상황도 재현합니다. 동기화를 다시 실행할 때 백노아의 예산을 중복 배정하지 않고 기존 금액을 유지해야 합니다. 매출 예측까지 설정했다면 같은 직원의 예산을 서비스별로 따로 관리하는지, 마지막 반납도 서비스별로 확인하는지 검사합니다.

`Run on empty license groups only` 또는 `Existing seats must be preserved`가 나오면 기존 데이터를 확인하세요. 이미 사용 중인 좌석을 삭제해 조건을 맞추지 마세요.

### 브라우저에서 신청과 운영자 화면 확인하기

[브라우저 준비](#브라우저)를 마칩니다. Grouper의 운영자 화면만 확인하려면 `grouper`가 포함된 환경에서 `node test/licenses.ts`를 실행하세요. Alice는 변경표를 열 수 없고 Bob과 한지수는 조회할 수 있어야 합니다. 잘못된 변경표 번호를 입력해도 실제 배정이 바뀌지 않는지 검사합니다.

[포털 검사](../test/portal-seats.ts)는 배포한 권한 원장에서 서비스별 승인자를 찾습니다. 기본 설정에서는 Maya Patel과 신엘라가 좌석을 승인하고 Bob이 Figma 배정을 확정합니다. AWS와 Figma 팀은 권한별로 결재 담당자가 다릅니다. 검사할 권한을 아직 받지 않았고 대기 중인 신청도 없는 직원을 신청자로 선택하세요.

```sh
node test/portal-seats.ts minji.kim all --fresh
```

처음 실행할 때는 김민지의 SCIM 계정이 언제 생성되는지도 확인합니다. 다시 실행하거나 서비스 하나만 검사할 때는 아래 명령을 사용하세요.

| 명령 | 확인할 결과 |
| --- | --- |
| `node test/portal-seats.ts minji.kim chatgpt` | 기본 월 예산을 30달러에서 41.75달러로 변경합니다. ChatGPT Enterprise 그룹에서 탈퇴한 뒤 다시 신청해도 같은 사용자 ID를 사용합니다. |
| `node test/portal-seats.ts minji.kim figma` | 빈 원장에서 김민지에게 Dev, 이하나에게 Full을 함께 배정합니다. 변경 반려와 반납 취소, Dev에서 View로 변경, 마지막 좌석 반납까지 검사합니다. |
| `node test/portal-seats.ts minji.kim figma-groups` | 제품 디자인과 브랜드 디자인 팀의 권한을 따로 승인하고 반납합니다. 한 팀에 다시 가입할 때 같은 ID를 쓰며 기존 좌석도 그대로 유지됩니다. |
| `node test/portal-seats.ts minji.kim aws` | 개발 환경 관리·운영 환경 조회·비용 분석을 각각 승인하고 반납합니다. 마지막 반납 뒤 재가입해도 IAM Identity Center ID가 같아야 합니다. |
| `node test/portal-seats.ts minji.kim test-forecast` | [매출 예측 예시](scim.md#새-서비스-추가하기)에서 좌석은 Maya Patel이, 실적 내보내기 권한은 이하나가 승인합니다. 권한만 반납하면 좌석은 유지됩니다. 모두 반납한 뒤 다시 신청해도 계정 ID는 같습니다. 다른 예산형 서비스도 해당 서비스 ID로 검사합니다. |

전체 검사가 끝나면 `Verified portal request through return all`이 표시됩니다. 검사 중에 받은 좌석과 권한은 반납되지만 이력은 남습니다. 검사가 중단됐다면 [실행 번호로 해당 신청만 찾아 정리](licenses.md#브라우저-검사와-재실행)한 뒤 중단된 서비스만 다시 검사하세요.

### 화면 오류와 재시도

`node test/portal-resilience.ts`는 Bob으로 로그인한 뒤 브라우저 안에서 포털 API 응답을 대체합니다. 승인 요청 전송과 결과 조회가 모두 실패했을 때 재시도가 어떻게 동작하는지 확인합니다. 동명이인 구분, 현재·예정 좌석, 마지막 반납 확인, 검색과 키보드 이동도 검사합니다. 실제 권한과 좌석은 바꾸지 않습니다.

## 신청과 결재

기본 정책과 대상 그룹은 [신청·승인 안내](workflows.md)를 참고하세요. 아래 검사에는 해당 그룹에 한 번도 가입한 적이 없는 계정을 사용합니다. 검사 시작 시점에 대기 중인 신청도 없는지 확인하세요. 승인 대기 목록이 갱신되는 데 최대 5분 걸릴 수 있습니다.

### 포털에서 VPN 신청과 반려 확인

`backstage`를 시작하고 [브라우저 준비](#브라우저)를 마친 뒤 아래 명령을 실행하세요. 첫 번째 명령은 Alice의 VPN 신청을 승인하고 두 번째 명령은 다른 직원의 VPN 신청을 반려합니다.

```sh
node test/backstage.ts alice access:VPN
node test/backstage.ts daniel.cho access:VPN reject
node test/backstage.ts bob vpn approve
node test/backstage.ts bob vpn return
node test/backstage.ts bob reporting reject
```

[포털 검사](../test/backstage.ts)는 요청 알림이 승인자에게, 처리 결과와 반려 사유가 신청자에게 도착하는지 확인합니다. Bob은 단독으로 담당하는 VPN을 직접 결재하고 반납합니다. 경영 지표 열람은 공동 담당자인 Maya Patel이 Bob의 신청을 반려합니다. 신청 직후와 결재 직후에는 목록 조회를 한 번씩 실패시켜 이전 처리 결과가 유지되는지 검사합니다. 승인한 신청만 실제 멤버십에 반영돼야 합니다.

검사에서 받은 Alice의 권한은 `node test/backstage.ts alice access:VPN return`으로 반납할 수 있습니다. 신청 전과 승인·반납 후에 도구별 로그인 결과까지 비교하려면 [김민지의 VPN 실습](workflows.md#브라우저로-전-과정-검사하기)을 따릅니다.

### 로그인한 채로 권한 반납과 만료 확인하기

**이 검사는 세 앱의 권한을 실제로 부여하고 반납합니다.** `backstage`에서 검사를 시작하기 전에 김민지에게 세 앱의 권한과 대기 중인 신청이 모두 없는지 확인하세요. 검사는 먼저 세 앱 모두에 접근할 수 없는지 확인합니다. 경영 지표 열람 신청을 한 번 반려한 다음 다시 신청한 건을 포함해 세 앱의 권한을 모두 승인합니다.

```sh
node test/tool-access.ts minji.kim before
node test/backstage.ts minji.kim access:Reporting reject
node test/backstage.ts minji.kim access:VPN approve
node test/backstage.ts minji.kim access:Reporting approve
node test/backstage.ts minji.kim access:DataResearch approve
node test/tool-access.ts minji.kim after --logout
node test/tool-access.ts minji.kim --return-active vpn,reporting,data-research
node test/tool-access.ts minji.kim returned
```

`after --logout`은 앱별 로그인 정보와 로그아웃을 확인합니다. `--return-active`를 지정하면 새로 로그인한 뒤 세 앱을 열어 둔 채 포털에서 권한을 반납합니다. Grouper와 AD에서 권한이 사라지고 [60초짜리 토큰이 만료](oidc.md#업무-도구별-로그인-확인)된 뒤에는 로그아웃하지 않고 같은 탭에서 다시 접속해도 접근이 거절돼야 합니다. VPN 하나만 시험할 때는 [한 가지 권한만 신청하는 예시](workflows.md#브라우저로-전-과정-검사하기)를 참고하세요.

### 기본 Grouper 화면에서 신청과 승인 분리하기

`grouper`를 시작한 뒤 첫 번째 명령으로 Alice가 VPN을 신청하고 두 번째 명령으로 Bob이 승인합니다. 두 명령 사이에 Bob의 승인 대기 목록을 직접 볼 수 있습니다. [검사 스크립트](../test/workflow.ts)는 승인 후 PostgreSQL에서 신청자의 그룹 멤버십까지 대조합니다.

```sh
node test/workflow.ts alice vpn
node test/workflow.ts bob vpn alice
```

Grouper는 승인자별 대기 목록을 최대 5분간 캐시합니다. 같은 직원이 반납 후 바로 재신청하면 이전 신청이 보일 수 있습니다. 두 번째 명령은 신청서 제목과 Alice의 AD 사용자 ID, 미결 신청 번호가 모두 일치하는 행을 찾습니다. 해당 행이 보일 때까지 약 6분간 재시도하므로 같은 건을 다시 신청할 필요가 없습니다.

`backstage`도 실행 중이라면 `node test/backstage.ts alice access:VPN return`으로 반납할 수 있습니다.

## 디렉터리와 관리자 권한

[AD 명단](domain.md)과 [Keycloak 설정](../keycloak/README.md)이 일치하는지 확인하려면 아래 표에서 필요한 검사를 선택하세요. 관리자 권한을 변경하거나 사용자를 등록하는 검사는 한 번에 하나씩 실행합니다.

| 명령 | 필요한 서비스 | 검사 내용과 영향 |
| --- | --- | --- |
| `python3 test/keycloak-directory.py` | `sso` | 직원과 외주 인력의 프로필, `Employee` 그룹과 AD에서 상속한 관리자 역할을 조회합니다. |
| `./test/directory.sh` | `grouper` | 앞의 Keycloak 검사도 실행합니다. 사용자와 그룹별로 AD 원본과 Keycloak의 ID를 대조하고 임시 컴퓨터 개체로 생성 권한을 검증합니다. Grouper에서는 SID와 두 GUID, 조직 멤버십과 신청 자격을 확인합니다. |
| `python3 test/immutable-directory.py --demo` | `sso` | **전용 실습 환경에서만** 임시 비활성 사용자와 그룹을 만듭니다. [독립 배치](ad-identity.md)가 두 번 실행되는 동안 다른 명단이나 그룹을 변경하지 마세요. GUID를 초기화하기 전에는 검색 결과에서 빠지는지, 기존 16바이트 값이 보존되는지 검사합니다. 로그인 이름과 그룹 이름을 바꾼 뒤에는 연결과 `sub`를 확인하고 다시 실행했을 때 변경이 0건인지 살펴봅니다. |
| `python3 test/keycloak-subject.py` | `sso` | 범위를 지정하지 않은 새 앱에서 AD 사용자의 `sub`가 Consistency GUID인지 확인합니다. 로컬 사용자·서비스 계정의 기본 ID, 경량 액세스 토큰과 SAML NameID도 대조합니다. 외부 SAML 서비스 로그인은 별도로 확인합니다. |
| `python3 test/keycloak-world.py` | `sso` | 임시 사용자로 속성 편집과 관리자 이벤트 기록을 확인한 뒤 해당 사용자를 삭제합니다. 김민지에게 보낸 확인 메일이 Mailpit에 남습니다. |
| `python3 test/keycloak-reconcile.py` | `sso` | 이벤트 보존 기간을 잠시 바꾸고 YAML을 다시 적용합니다. realm ID와 로컬 그룹이 유지되고 보존 기간이 복원돼야 합니다. 콘솔에서 따로 수정한 관리 대상 값도 덮어쓸 수 있습니다. |
| `docker compose exec -T ad python3 - < test/gmsa.py` | `ad` | 임시 gMSA와 사용자 두 명으로 계정별 조회 범위를 확인하고 임시 계정을 정리합니다. |

**관리자 권한 회수 실험은 전용 환경에서만 실행하세요.** `./test/ldap-group-list.sh`는 `Grouper Admin`의 유일한 멤버가 `admin`인지 확인한 뒤 임시 팀을 만들고 이 사용자를 관리자 그룹에서 잠시 뺍니다. 매분 실행되는 배치가 임시 팀에 GUID를 부여합니다. 30초 주기의 조직 동기화는 새 팀과 권한 회수를 반영합니다. 스크립트는 두 작업이 모두 끝날 때까지 기다립니다. 종료할 때 관리자 멤버십을 복원하고 임시 팀을 삭제합니다. `Verified directory loader phase revoked`와 `Verified directory loader phase restored`가 모두 출력돼야 합니다.

중간에 강제 종료했다면 `docker compose exec -T ad samba-tool group listmembers 'Grouper Admin'`으로 `admin`이 남아 있는지 확인하세요. 기본 실습 환경에서 관리자 그룹이 비었다면 `./start.sh grouper`를 다시 실행해 [관리자 멤버십](domain.md#계정-종류와-조회-범위)을 복원한 뒤 다른 검사를 진행하세요.

### 디렉터리 동기화 로직만 검사하기

실행 중인 `grouper-web`의 라이브러리를 사용해 [GUID 초기화](../test/ad-consistency-guid.groovy)와 [조직 동기화](../test/organization.groovy)를 따로 실행합니다. 두 검사 모두 모의 디렉터리에만 접근합니다. 잘못된 GUID와 중복 GUID를 처리하는 방법, 여러 작업이 동시에 GUID를 초기화하는 경우를 검사합니다. 한 직원의 정보를 조회하지 못했을 때 다른 직원의 정상적인 탈퇴가 반영되는지도 확인합니다.

```sh
for job in ad-consistency-guid organization; do
  docker compose exec -T grouper-web java -Xmx240m \
    -cp '/opt/grouper/grouperWebapp/WEB-INF/classes:/opt/grouper/grouperWebapp/WEB-INF/lib/*:/opt/tomcat/lib/servlet-api.jar' \
    groovy.ui.GroovyMain -e 'evaluate(System.in.getText("UTF-8"))' < "test/$job.groovy" || break
done
```

## SCIM과 메일

승인 메일 장애를 재현하려면 **다른 사람이 사용하지 않는 기본 실습 환경**에서 `bash test/workflow-retry.sh`를 실행하세요. 이하나에게 DataResearch 권한이나 미결 신청이 없어야 합니다. 스크립트는 워커를 잠시 멈추고 별도 GSH 프로세스에서만 메일 연결을 실패시킵니다. 가입 직후에는 반납이 보류되고 메일이 복구되면 반납이 완료되는지 검사합니다. 데몬이 다시 실행돼도 권한이 돌아오지 않는지 확인합니다. 워커는 검사 전 상태로 복구하지만 신청·결재 이력과 Mailpit 메일은 남습니다.

`grouper`가 포함된 환경에서 아래 검사를 하나씩 실행합니다. 첫 전체 동기화까지 최대 5분이 걸릴 수 있습니다.

- `python3 -B test/scim-org.py`는 Slack의 직원 명단과 프로필, 서비스별 그룹, 네 워크스페이스의 분리 상태와 계정 연결을 대조합니다. 멤버십은 변경하지 않습니다.
- `python3 -B test/slack-profile.py`는 서유나의 AD 직책을 잠시 바꿔 기존 Slack 사용자 ID에 변경 사항이 반영되는지 검사합니다. 종료할 때는 원래 직책을 복원하고 동기화를 기다립니다. 두 번의 변경이 모두 반영되기까지 약 10분이 걸릴 수 있습니다.
- [SCIM 추가·회수 검사](scim.md#추가회수-테스트)는 AWS·WorkOS·Slack의 요청 형식을 모의 서버와 대조합니다. 이어서 이하나에게 AWS, ChatGPT Enterprise와 Figma 팀 권한을 부여한 뒤 반납과 재가입을 시험합니다. 세 대상의 권한이 없는 전용 실습 계정이 필요합니다.
- `python3 -B test/smtp.py`는 Mailpit이 TLS와 발신자 인증을 요구하고 Keycloak과 Grouper가 보낸 메일을 받는지 확인합니다. 메일함에 테스트 메시지가 남습니다.

### Slack 알림

`go test relay/image/src/main.go relay/image/src/main_test.go`는 모의 Slack API로 전송 오류, 속도 제한과 중복 이벤트 처리를 검증합니다. [Grouper 필터 검사](../test/esb-membership.gsh)는 실제 로더의 필터와 중계기에 배포된 앱 목록을 비교합니다. 아래 명령을 실행해도 이벤트는 전송되지 않습니다.

```sh
gsh=/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh
docker compose exec -T grouper-web tee /tmp/esb-membership.gsh < test/esb-membership.gsh >/dev/null
docker compose exec -T grouper-web "$gsh" /tmp/esb-membership.gsh
```

검사에 성공하면 `Verified Grouper notification filter against relay policy`가 표시됩니다. 기본 정책에서는 VPN과 Reporting만 알림을 보냅니다. [앱 신청과 반납](#로그인한-채로-권한-반납과-만료-확인하기)을 마친 뒤 `docker compose logs --tail 50 relay`에서 두 앱의 가입·탈퇴 기록을 확인하세요.

과거 이벤트를 다시 보내야 한다면 실제 채널을 연결하지 않은 전용 실습 환경에서만 실행하세요. 위 마지막 명령의 `-T` 뒤에 `-e ESB_TEST_URL -e ESB_TEST_SEQUENCES`를 추가합니다. 첫 번째 변수에는 실습 중계기의 `/grouper` 주소를 지정합니다. 두 번째 변수에는 변경 이력 번호를 오름차순으로 나열하고 쉼표로 구분합니다. 두 환경 변수를 내보낸 뒤 명령을 실행하세요. 전송이 끝나면 `ESB replay complete`가 표시됩니다.

## 이미지와 볼륨 점검

| 명령 | 환경 | 기대 결과 |
| --- | --- | --- |
| `./test/container-filesystems.sh` | `all` | 각 서비스의 루트 파일시스템과 설정 마운트가 읽기 전용입니다. 임시 쓰기 경로와 서비스별 신뢰 저장소가 준비돼 있습니다. |
| `python3 test/service-code.py` | `backstage` | 검사 대상 실행 파일과 애플리케이션 코드의 소유자와 그룹은 `0:0`입니다. 그룹과 기타 사용자에게는 쓰기 권한이 없습니다. |
| [Grouper 연결 풀 검사](setup.md#postgresql과-연결-풀) | `grouper` | 기본 로더가 Hibernate의 HikariCP 풀을 재사용하고 원장 쓰기에는 `svc_license` 전용 풀을 쓰는지 확인합니다. |
| [Valkey ACL 검사](poc-infra.md#valkey-영속화) | `limits` | 한도 카운터에 접근하는 계정의 권한이 용도별로 분리됩니다. |

## 재시작 후 복구

**모든 서비스가 중단될 수 있습니다.** `./start.sh all` 또는 `bash scripts/codex-cloud.sh up all`로 초기화를 마친 별도 환경에서 실행하세요. 부하 실험과 승인 작업은 복구 검사를 시작하기 전에 끝내세요.

[복구 검사](../test/recovery.py)는 재시작 전후에 모든 서비스의 상태와 주요 URL의 응답을 검사합니다. 서비스 하나만 재시작하는 검사에도 전체 스택이 필요합니다. 아래 표에서 시험할 동작에 맞는 명령 하나를 고르세요.

| 명령 | 어떻게 복구를 확인하나요? |
| --- | --- |
| `python3 test/recovery.py --only postgres` | DB만 재시작합니다. Aspire가 Keycloak에 로그인 요청을 등록하고 리다이렉트하는지 2초 간격으로 세 번 연속 검사합니다. |
| `python3 test/recovery.py --late-keycloak` | Keycloak을 멈춘 상태에서 Backstage를 다시 시작합니다. 준비 상태 조회에 200이 반환돼도 로그인은 실패하는지 확인합니다. Keycloak이 다시 시작되면 Backstage를 재시작하지 않아도 로그인이 복구되는지 검사합니다. |
| `python3 test/recovery.py --stack` | 기존 컨테이너를 모두 중지한 뒤 Compose의 의존 관계에 따라 다시 시작합니다. 재시작 전의 컨테이너 ID를 기준으로 응답을 확인합니다. |
| `python3 test/recovery.py` | 종료 유예 시간을 0초로 설정하고 서비스를 무작위 순서로 하나씩 재시작합니다. 같은 순서로 재현하려면 출력된 숫자를 `--seed` 뒤에 붙이세요. |

초기화 스크립트를 다시 호출하지 않고 전체 검사를 통과하면 `All services recovered without running bootstrap`이 표시됩니다. 처음 만든 DB에 스키마가 없거나 애플리케이션의 최초 마이그레이션이 실패했다면 [시작 로그](setup.md#시작-로그로-원인-찾기)부터 확인하세요.

### 의존 서비스가 늦게 시작하는 경우

| 복구한 서비스 | 추가로 확인할 동작 |
| --- | --- |
| PostgreSQL | SCIM 서버는 상태를 조회할 때 DB 쿼리를 실행하지 않습니다. `node test/backstage-smoke.ts alice`와 `node test/scim-ui.ts`로 로그인 후 실제 데이터가 조회되는지 확인하세요. |
| Keycloak, AD와 데모 IdP | `node test/oidc.ts`로 암호 로그인과 데모 로그인을 모두 검사합니다. 이전 DB 연결이 끊어져 있어도 발급자 정보 조회는 성공할 수 있습니다. |
| Grouper 웹과 워커 | `./test/directory.sh`로 DB·LDAP 연결을 대조하고 Grouper **All daemon jobs**에서 예약 작업의 최근 결과를 확인합니다. 포털에서 승인 결과가 불분명하면 이력을 조회한 뒤 재처리 여부를 정합니다. |
| kcp와 오류 처리 확장 | 기존 라우트가 응답해도 설정 감시는 중단됐을 수 있습니다. 아래 명령으로 오류 정책 변경이 반영된 뒤 원래대로 돌아오는지 검사합니다. |
| Valkey와 RLS | [앱의 `/quota`](https://app.poc.localhost:8443/quota)의 응답을 확인합니다. 복구 전후의 RLS 시작 시각이 같으면 RLS는 재시작되지 않은 것입니다. |
| Headlamp와 Aspire | [Gateway 검사](gateway.md)로 사용자별 HTTPRoute 조회와 Aspire 로그인 요청을 점검합니다. |

아래 검사는 현재 설정을 잠시 변경합니다. 다른 라우트 변경이나 게이트웨이 테스트와 동시에 실행하지 마세요.

```sh
docker compose exec -T toolbox /poc/.venv/bin/python - < tests/verify_reload.py
```

## 지연이 사라진 뒤에도 장애가 이어지는지 확인하기

`all`을 실행한 전용 환경에서 다른 부하 테스트를 중단한 뒤 시작하세요. [지연 복구 검사](../test/metastability.py)는 Valkey의 명령 처리를 8초간 멈춥니다. PostgreSQL을 검사할 때는 `scim_users` 테이블에 8초간 배타 잠금을 건 뒤 롤백합니다. 두 상황을 번갈아 두 번씩 재현합니다.

```sh
uv run --frozen --package tests python test/metastability.py
```

`httpx2`로 400ms마다 익명 `/quota` 요청, SCIM 사용자 조회, 대조군인 HTTPbun `/get` 요청을 동시에 보냅니다. 앞선 요청의 응답을 기다리지 않고 다음 요청을 시작합니다.

1. 지연을 준 경로에서만 응답 오류나 지연이 나타나야 합니다. SCIM을 지연시킨 구간에서는 실제로 DB 잠금을 기다리는 연결이 있어야 합니다.
2. 지연이 풀린 직후 4초와 그다음 8초를 구분해 살펴봅니다. PostgreSQL을 검사할 때는 `ROLLBACK` 명령이 끝날 때까지 400ms 간격으로 계속 요청을 보냅니다. 명령이 끝난 뒤에 보낸 요청 10건을 첫 4초의 결과로 집계합니다. 이후 8초 동안에는 경로마다 응답 20건이 모두 200이어야 합니다. 각 경로의 p95는 지연을 주기 전 p95의 3배와 250ms 중 큰 값을 넘지 않아야 합니다.
3. SCIM의 DB 연결 수가 5개 이하로 돌아오고 잠금 대기가 없어지면 마지막에 `All repeated delays recovered without a restart`가 표시됩니다.

### Codex Cloud에서 관찰한 결과

아래는 중첩 Docker와 `fuse-overlayfs`를 사용한 **이전 실험 기록**입니다. 재시작 실험 당시 21개 서비스를 시드 `273141879`로 검사했습니다. 첫 실행에서는 kcp 재시작 후 Toolbox 인증 정보가 만료되고 모의 메트릭 서버의 루프백 연결이 끊겼습니다. [워크스페이스 서비스 계정과 내부 DNS](poc-infra.md#kcp-워크스페이스)로 바꾼 뒤 같은 순서로 다시 실행하자 초기화 없이 모든 서비스가 복구됐습니다. 복구에 걸린 시간은 kcp가 12.2초, 당시 Grouper와 Grouper WS가 각각 25.9초였습니다.

PostgreSQL 재시작 직후에는 Keycloak이 끊어진 DB 연결을 사용해 Aspire 로그인 요청이 잠시 실패했습니다. 별도의 DB 재시작 실험에서는 로그인 리다이렉트가 세 번 연속 성공할 때까지 응답 확인 간격을 포함해 11.7초가 걸렸습니다.

| 8초 지연 조건 | 지연 중 관측한 16건 | 직후 4초간 10건 | 이어지는 8초간 20건 |
| --- | --- | --- | --- |
| Valkey 명령 정지 | 두 번 모두 `/quota` 응답 16건이 전부 503 | 첫 실험에서 429가 1건, 다음 실험에서 429가 2건. 나머지는 200 | 두 번 모두 200이 20건 |
| SCIM 사용자 테이블 잠금 | 두 번 모두 타임아웃 14건, 200이 2건 | 두 번 모두 200이 10건 | 두 번 모두 200이 20건 |

잠금 중에는 SCIM 연결 5개 중 4개가 대기했습니다. 복구 후에는 연결 4개, 대기 0개였습니다. 네 번의 복구 구간에서 세 경로로 보낸 요청은 총 240건으로 모두 성공했습니다. Valkey 복구 직후에는 첫 요청에 429가 반환될 수 있어 여러 번 연속으로 확인해야 했습니다. 이 수치는 당시 부하와 환경에서 측정한 결과입니다.

## Kerberos 암호화 유형과 EL10

일반적인 가입 절차는 [도메인 가입](domain-join.md)을 참고하세요. 도메인에 가입한 Toolbox의 SSH 접속을 확인하는 방법은 [Toolbox 안내](toolbox.md#alice로-ssh-접속하기)에 있습니다. 아래 추가 검사는 별도의 로컬 Docker 실습 환경에서 실행합니다.

### EL10 위임 가입

`./start.sh ad`로 AD와 Toolbox를 준비합니다. [임시 OU](../test/el10-join-ou.py) 안에서만 컴퓨터를 만들 수 있는 계정을 사용하세요. [EL10 클라이언트](../test/el10-join.sh)는 머신 암호를 갱신하고 변경 전후의 키로 각각 서비스 티켓을 확인합니다. 가입 암호는 표준 입력으로 전달합니다.

```bash
(
  set -euo pipefail
  dc=$(docker compose ps -q ad)
  network=$(docker inspect -f '{{range $name, $net := .NetworkSettings.Networks}}{{$name}}{{end}}' "$dc")
  dns=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$dc")
  label=el10$(openssl rand -hex 4)
  image=$(docker inspect -f '{{.Image}}' "$(docker compose ps -q toolbox)")
  docker run -d --name "$label" --hostname "$label.directory.poc.test" \
    --network "$network" --dns "$dns" --entrypoint sleep "$image" infinity
  trap 'docker rm -f "$label" >/dev/null' EXIT
  docker cp test/el10-join.sh "$label:/tmp/el10-join.sh"
  docker cp test/sssd.conf "$label:/tmp/sssd.conf"
  docker exec "$label" install -d /var/lib/poc/toolbox /var/lib/sss /run/sssd
  docker exec "$label" cp -a /usr/share/sss-empty/. /var/lib/sss/
  docker exec "$label" install -d -m 0770 -o sssd -g sssd /var/log/sssd
  cleanup_join_test() {
    status=$?
    docker compose exec -T ad python3 - delete "$label" < test/el10-join-ou.py || status=1
    docker rm -f "$label" >/dev/null || status=1
    exit "$status"
  }
  trap cleanup_join_test EXIT
  docker compose exec -T ad python3 - create "$label" < test/el10-join-ou.py |
    docker exec -i "$label" bash /tmp/el10-join.sh "$label"
)
```

키 버전(KVNO)이 증가하고 `id alice@directory.poc.test`가 Alice의 정보를 반환해야 합니다. [테스트 SSSD 설정](../test/sssd.conf) 파일은 소유자를 root로, 권한을 `0600`으로 지정해 설치합니다. 실행이 끝나면 임시 컨테이너와 OU, 컴퓨터 및 가입 계정을 정리합니다.

### KDC 암호화 유형

Linux 호스트에서 `./start.sh sso`를 마친 뒤 MIT Kerberos 개발 헤더와 C 컴파일러로 검사 프로그램을 빌드합니다. 이 프로그램을 PostgreSQL 이미지의 일회성 컨테이너에서 실행하므로 호스트와 컨테이너의 CPU 아키텍처와 glibc ABI가 호환돼야 합니다.

```sh
(
  set -eu
  test_bin=$(mktemp)
  trap 'rm -f "$test_bin"' EXIT
  cc -Wall -Wextra test/kdc-enctypes.c -o "$test_bin" $(krb5-config --cflags --libs krb5)
  for enctype in aes128 aes256 rc4; do
    docker compose run --rm --no-deps -T --entrypoint /kdc-test \
      -v "$test_bin:/kdc-test:ro" -v "$PWD/test/krb5-test.conf:/krb5-test.conf:ro" \
      -e KRB5_CONFIG=/krb5-test.conf postgres "$enctype" < .local/samba-admin
  done
)
```

[검사 전용 설정](../test/krb5-test.conf)은 이 프로세스에서만 RC4를 요청할 수 있게 합니다. [검사 프로그램](../test/kdc-enctypes.c)이 AES128과 AES256 사용에 성공하고 KDC가 RC4를 거절해야 검사를 통과합니다. RC4 거절 메시지가 보이더라도 세 명령이 모두 종료 코드 0을 반환하는지 확인하세요.
