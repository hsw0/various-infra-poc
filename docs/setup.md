# 직원 포털 설치와 운영

직원이 Backstage에서 업무 도구를 신청하고 담당자가 승인할 수 있도록 포털을 설치합니다. 로그인한 뒤 [첫 신청 실습](../README.md#경영-지표-열람을-신청하고-승인해-보세요)과 [직원 포털 사용법](portal.md)을 따라 하세요. 대시보드와 PC의 도메인 가입은 나중에 추가할 수 있습니다.

**개인 실습 환경에서만 실행하세요.** 데모 로그인 화면에서 직원을 고르면 암호 없이 신청자나 승인자로 로그인할 수 있습니다. 관리 콘솔과 공유 메일함도 있으므로 포트를 외부에 공개하지 마세요. ChatGPT Enterprise, Figma, AWS 권한은 로컬에서 시험하므로 실제 서비스 계정이나 결제 정보가 필요 없습니다.

## 첫 실행

아래에서 환경에 맞는 방법을 **한 가지** 골라 저장소 루트에서 실행하세요. 로컬에서 실행하려면 Bash와 함께 Compose를 지원하는 Docker 또는 Podman이 필요합니다. 이미지와 패키지를 처음 받을 때는 인터넷에 연결돼 있어야 합니다.

| 환경 | 실행 방법 |
| --- | --- |
| [Docker Compose](poc-infra.md#docker-compose) | `./start.sh backstage` |
| [macOS의 Podman Machine](poc-infra.md#macos에서-podman-machine을-쓰는-경우) 또는 Linux의 Podman | `export CONTAINER_ENGINE=podman`을 실행한 뒤 같은 셸에서 `./start.sh backstage` 실행 |
| [Codex Cloud](poc-infra.md#codex-cloud) | `bash scripts/codex-cloud.sh up backstage` |

`Ready: backstage`가 보이면 아래 순서로 로그인하세요. 대괄호로 표시된 단계에서 실행이 멈췄다면 [시작 로그로 원인 찾기](#시작-로그로-원인-찾기)를 먼저 읽으세요.

이 문서의 명령 예시는 로컬 Docker 기준입니다. Podman에서는 `docker compose`를 `podman compose`로 바꿉니다. Cloud에서는 `docker compose` 대신 `bash scripts/codex-cloud.sh compose`를 실행합니다. `./start.sh`와 `./stop.sh`는 각각 같은 실행기의 `up`과 `stop`으로 바꿉니다. Cloud 환경 전체를 종료할 때는 `bash scripts/codex-cloud.sh down`을 실행하세요.

### 기존 실습 데이터를 보존하고 새 프로젝트로 시작하기

이 버전을 처음 실행할 때는 **새 볼륨**을 사용하세요. [AD 사용자·그룹의 동기화 키](ad-identity.md)와 포털 DB 스키마가 바뀌어 이전 버전의 볼륨과 호환되지 않습니다. 같은 버전으로 만든 환경은 원래 프로젝트에서 같은 시작 명령을 다시 실행하면 됩니다.

기존 환경을 보존하려면 먼저 해당 프로젝트에서 `docker compose down`으로 서비스를 내립니다. 두 프로젝트가 같은 호스트 포트를 사용하므로 동시에 실행할 수 없습니다. 아래 예시의 `startup-lab`은 `docker compose ls -a` 출력과 기존 볼륨 목록에 모두 없는 새 이름으로 바꾸세요.

```sh
export COMPOSE_PROJECT_NAME=startup-lab
./start.sh backstage
```

이후 실행과 종료, 테스트에도 같은 프로젝트 이름을 사용하세요. 새 셸을 열 때마다 설정하기 번거롭다면 저장소의 로컬 `.env`에 `COMPOSE_PROJECT_NAME=startup-lab`을 지정하세요. **프로젝트가 달라지면 암호와 인증서도 달라집니다.** 시작 스크립트가 `.local/`의 계정 파일을 갱신합니다. 새 프로젝트의 CA도 다시 받으세요. 이전 환경으로 돌아갈 때는 새 환경을 내리고 기존 프로젝트 이름과 당시 코드로 시작합니다.

## 로컬 계정과 TLS

1. 로컬에서는 아래 명령으로 Gateway의 공개 CA 인증서를 저장하세요. Cloud에서는 실행기가 `local/codex-cloud/ca.pem`을 준비하므로 이 단계를 건너뜁니다.

   ```sh
   docker compose exec -T toolbox poc-runtime gateway-ca > .local/ca.pem
   ```

2. **테스트용 브라우저 프로필**에서만 위 파일을 신뢰할 인증 기관으로 등록한 뒤 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 엽니다.
3. Keycloak에서 **데모 계정으로 로그인 → Alice · 신청자**를 선택합니다. 승인까지 실습하려면 쿠키를 공유하지 않는 별도 브라우저 프로필에도 같은 CA를 등록하세요. 두 번째 프로필에서 같은 페이지를 열고 **Bob · 승인자**를 선택합니다.
4. [신청과 승인](workflows.md)을 마친 뒤 [라이선스 내역](licenses.md)이나 [SCIM 동기화 결과](scim.md)를 확인합니다. 유료 서비스의 실제 좌석이나 AWS 계정은 바뀌지 않습니다.

직원 계정으로 직접 로그인하려면 Keycloak의 첫 화면에 로그인 이름이나 이메일을, 다음 화면에 AD 암호를 입력하세요. 다른 사람으로 로그인하려는데 이전 화면으로 바로 돌아오면 기존 SSO 세션이 남아 있는지 확인합니다.

| 계정 파일 | 사용자 | 용도 |
| --- | --- | --- |
| `.local/demo-accounts` | Alice, Bob, 직원과 외주 인력 | 각 줄에 이메일과 공유 실습 암호가 있습니다. 외주 계정인 윤서진으로 [개인 계정](https://sso.poc.localhost:8443/)에 로그인할 수 있지만 Grouper에 접속하면 403을 받습니다. |
| `.local/samba-admin` | AD의 `admin` | `admin@example.org`로 Grouper, [SCIM 관리 화면](https://scim.poc.localhost:8443/), [world 관리 콘솔](https://sso-admin.poc.localhost:8443/admin/world/console/)에 로그인합니다. |
| `.local/keycloak-admin` | Keycloak의 `poc-admin` | [master 관리 콘솔](https://sso-admin.poc.localhost:8443/)에서 realm을 관리합니다. |

`.local/`에는 실습용 암호가 있습니다. 폴더 전체나 터미널 출력을 공유하지 마세요. 일반적인 신청과 승인에는 관리자 암호가 필요 없습니다.

## 서비스 묶음

[시작 스크립트](../start.sh)는 요청한 묶음에 필요한 서비스를 함께 시작합니다. 이미 실행 중인 다른 묶음은 유지합니다. 예를 들어 포털을 켜 둔 상태에서 `./start.sh dashboards`로 대시보드를 추가할 수 있습니다.

| 명령 | 포함하는 서비스 |
| --- | --- |
| `./start.sh backstage` | `grouper`와 Backstage 직원 포털 |
| `./start.sh grouper` | `sso`와 Grouper 웹·워커, SCIM 서버·관리 화면, 알림 중계기 |
| `./start.sh sso` | `ad`와 PostgreSQL, Mailpit, [AD 식별자를 채우는 Grouper 워커](ad-identity.md), Keycloak, 데모 로그인 제공자 |
| `./start.sh ad` | `core`와 [Samba AD 계정·그룹](domain.md) |
| `./start.sh` 또는 `./start.sh core` | Toolbox, kcp, 오류 처리 확장, Envoy Gateway, HTTPbun |
| `./start.sh toolbox` | [Toolbox](toolbox.md)만 시작합니다. 다른 묶음과 함께 지정할 수 없습니다. |
| `./start.sh dashboards` | `sso`와 Headlamp, Aspire |
| `./start.sh limits` | `core`와 Valkey, 요청 제한 서비스(RLS), 모의 메트릭 서버 |
| `./start.sh gateway-tests` | [게이트웨이 테스트](gateway.md)에 필요한 `dashboards`와 `limits`를 함께 실행합니다. |
| `./start.sh all` | 위 서비스를 모두 시작합니다. [통합 테스트](testing.md)는 별도로 실행합니다. |

### 종료와 재시작

이미지를 바꾼 뒤 포털을 다시 시작할 때는 **`./start.sh backstage`**를 사용하세요. 시작 스크립트가 Toolbox에 저장된 접속 정보를 읽어 컨테이너에 전달합니다. `docker compose up -d grouper-web`으로 웹 컨테이너를 따로 만들면 DB 암호가 빈 값으로 설정돼 로그에 `the password is an empty string`이 표시될 수 있습니다. 이때는 기존 프로젝트와 볼륨을 그대로 두고 `./start.sh backstage`를 다시 실행하세요.

- 포털만 잠시 멈추려면 `./stop.sh backstage`를 실행합니다. `./stop.sh grouper`를 실행하면 포털과 Grouper 워커도 함께 멈춥니다. 기존 계정으로는 계속 로그인할 수 있습니다. 새 사용자와 그룹의 AD 식별자를 계속 채우려면 `./start.sh sso`로 워커를 다시 시작하세요.
- `./stop.sh sso`는 로그인에 의존하는 서비스와 DB를 함께 내리고 AD는 남깁니다. `./stop.sh ad`는 AD까지 내립니다.
- `./stop.sh dashboards`와 `./stop.sh limits`는 각각 실험용 묶음만 멈춥니다. RLS가 꺼지면 요청 한도를 적용하는 경로는 503을 반환합니다. 포털과 일반 HTTPbun 호출은 계속 쓸 수 있습니다.
- `./stop.sh`를 실행하면 `core`만 남습니다. **전체를 종료**하려면 `docker compose down`을 실행하세요. 이름이 있는 볼륨은 유지되므로 다음에 `./start.sh backstage`를 실행하면 저장된 데이터를 다시 사용합니다.

### 업데이트 전 백업

**`docker compose down -v`는 볼륨도 삭제합니다.** 장애가 났다면 원래 프로젝트 이름과 [설정 출처](poc-infra.md#리소스-변경)를 먼저 확인하세요. 다른 이름으로 시작하면 이전 신청 기록이 없는 새 환경이 열립니다.

버전을 바꾸기 전에는 [백업과 별도 프로젝트 복원](poc-infra.md#백업과-별도-프로젝트-복원) 절차를 따르세요. 파일 원장을 쓰면 두 YAML 파일을, 클러스터 원장을 쓰면 `kcp-state`와 `PORTAL_CATALOG_SOURCE=cluster` 설정을 보존합니다. 어느 쪽이든 AD, PostgreSQL의 신청·승인 내역과 Toolbox의 서비스 암호를 같은 시점에 백업해야 합니다. 복원한 환경에서 기존 신청과 권한을 확인한 뒤 업데이트를 시험합니다.

## 시작 로그로 원인 찾기

`Startup stopped at [단계]` 바로 앞에서 첫 오류를 찾은 뒤 `docker compose ps -a`로 해당 컨테이너의 상태를 확인하세요. 아래 표의 단계명은 [시작 스크립트](../start.sh)가 출력하는 이름과 같습니다.

| 멈춘 단계 | 점검 방법 |
| --- | --- |
| `[init]` | `docker compose logs --tail 60 toolbox kcp`로 [kcp 준비 상태](poc-infra.md#kcp-워크스페이스)를 살펴보세요. `Cannot read`가 보이면 바인드 마운트의 경로와 읽기 권한을 점검합니다. |
| `[core]` | `docker compose logs --tail 60 extension gateway`로 로그를 조회합니다. `curl --noproxy '*' -fsS http://127.0.0.1:19001/ready`의 정상 응답은 `LIVE`입니다. 선택한 서비스 묶음에 따라 AD와 PostgreSQL도 이 단계에서 시작됩니다. |
| `[ad]` | `docker compose logs --tail 60 ad`로 도메인 컨트롤러(DC)가 LDAPS로 응답하는지 확인하세요. 사용자 등록 오류가 나면 [직원 명단](../ad/mounts/staff.psv)에서 해당 사용자의 로그인 이름과 직속 상사 ID를 찾습니다. |
| `[database]` | [마운트 확인](#설정-파일을-찾지-못할-때) 절차에 따라 PostgreSQL이 `/opt/poc/init-db.sql`을 읽을 수 있는지 점검합니다. |
| `[identity]` | [최근 AD 식별자 배치 결과](ad-identity.md#실행-결과와-조치)를 확인하고 `docker compose logs --tail 60 grouper-worker`로 워커 로그를 조회합니다. 첫 주기를 기다리는 데 최대 1분이 걸립니다. |
| `[sso]` | `docker compose logs --tail 60 keycloak postgres ad`로 세 서비스의 로그를 조회합니다. 첫 실행 때는 `world` 설정이 끝날 때까지 Keycloak 상태가 `starting`으로 표시될 수 있습니다. |
| `[grouper]` · `[seed]` | `docker compose logs --tail 60 grouper-web grouper-worker scim scim-ui`의 출력과 터미널의 GSH 오류를 함께 봅니다. 워커가 실행 중이어도 예약 작업의 성공 여부는 Grouper의 **All daemon jobs**에서 따로 확인하세요. |
| `[publish]` | Grouper가 정책을 승인한 뒤 경로나 로그인 설정을 바꾸는 단계입니다. 오류가 난 리소스를 확인하고 같은 원장으로 다시 시작하세요. 그런 다음 기존 직원의 로그인과 신규 신청을 확인합니다. |
| `[employment]` · `[accounts]` | [인사 처리 결과](grouper-configuration.md#휴직과-퇴사-처리-확인)에서 직원별 정리 내역과 [서비스별 계정 상태](scim.md#휴직과-퇴사-처리-확인)를 대조합니다. `[employment]` 오류로 워커가 중지됐다면 원인을 수정하고 같은 명단으로 다시 실행합니다. |
| `[backstage]` | [이미지 빌드와 앱 시작을 구분](#backstage가-열리지-않을-때)해 어느 단계에서 오류가 났는지 찾습니다. |
| `[limits]` · `[dashboards]` | [Valkey](poc-infra.md#valkey-영속화)의 `PING`과 [대시보드](poc-infra.md#aspire-대시보드)의 로그인 경로를 점검합니다. |

원인을 바로잡은 뒤 같은 시작 명령을 다시 실행하세요. [초기화 스크립트](../init-local.sh)는 Toolbox와 kcp, 키와 설정을 준비합니다. [시작 스크립트](../start.sh)는 초기화 스크립트에서 받은 접속 정보를 서비스에 전달하고 AD 사용자, DB와 결재 절차를 순서대로 구성합니다. 컨테이너만 재시작하면 이 절차는 실행되지 않습니다.

### Backstage가 열리지 않을 때

로컬의 `[backstage]` 단계에서는 DB를 설정하고 이미지를 빌드한 뒤 앱을 시작해 HTTP 응답을 검사합니다. Cloud에서는 `[init]` 전에 Backstage 이미지를 먼저 빌드합니다. 이미지를 만드는 중에 `ERROR`가 나오면 실행이 끝난 뒤 환경에 맞는 명령으로 해당 이미지만 다시 빌드해 오류를 확인하세요.

| 환경 | Backstage 이미지 다시 빌드 |
| --- | --- |
| 로컬 Docker | `docker compose build backstage` |
| Podman | `podman compose build backstage` |
| Codex Cloud | `bash scripts/codex-cloud.sh compose build backstage` |

- 패키지를 받을 때 인증서 오류가 나면 [빌드용 CA](#회사-프록시-뒤에서-이미지-빌드)를 점검하세요. `no space left on device`가 나오면 `df -h .`로 남은 용량을, `df -i .`로 사용 가능한 inode를 확인합니다. 중첩 엔진의 공간을 확인하는 절차는 [Cloud의 빌드 진단](poc-infra.md#codex-cloud)에 있습니다.
- `check` 단계에서 `tsc` 오류가 나면 [Backstage 앱의 타입 검사](backstage-configuration.md#변경-후-다시-확인하기)를 따로 실행합니다. [브라우저 테스트](testing.md#브라우저)는 TypeScript 버전과 의존성 파일이 다릅니다.
- 이미지 빌드가 끝나고 앱이 시작됐다면 `docker compose logs --tail 80 backstage postgres`로 DB 연결과 플러그인 초기화 오류를 찾습니다. `docker compose exec -T toolbox poc-runtime wait-backstage`는 준비 상태 조회에 HTTP 200이 반환되고 인증 전 `/api/groups` 요청에 401이 반환되면 성공합니다.
- 준비 상태는 정상이지만 로그인에 실패하면 `docker compose exec -T toolbox poc-runtime verify-issuers`로 Keycloak 발급자 주소를 점검하세요. [브라우저 테스트](testing.md)로 로그인 후 포털이 열리는지도 확인합니다.

### 설정 파일을 찾지 못할 때

호스트와 컨테이너 양쪽에서 같은 파일이 보이는지 확인하세요. 예를 들어 PostgreSQL이 초기화 파일을 찾지 못하면 첫 번째 명령으로 호스트의 파일을, 두 번째 명령으로 컨테이너의 파일을 조회해 비교합니다.

```sh
ls -l "${POC_CONFIG_ROOT:-.}/postgres/mounts/init-db.sql"
docker compose exec -T postgres ls -l /opt/poc/init-db.sql
```

호스트에서만 파일이 보이면 [Podman Machine의 공유 디렉터리](poc-infra.md#macos에서-podman-machine을-쓰는-경우) 또는 [Cloud의 설정 사본](poc-infra.md#codex-cloud)을 확인하세요. 호스트의 `postgres/mounts/`가 컨테이너의 `/opt/poc`에 연결돼야 합니다.

### 브라우저가 주소를 찾지 못할 때

`*.localhost`가 루프백으로 해석되지 않으면 브라우저가 실행 중인 컴퓨터의 hosts 파일에 필요한 이름을 추가하세요. `127.0.0.1`은 그 컴퓨터를 가리킵니다. Cloud에서 실행 중인 서비스를 확인할 때는 같은 Cloud 환경에서 접속합니다.

```text
127.0.0.1 backstage.poc.localhost grouper.poc.localhost sso.poc.localhost sso-admin.poc.localhost
127.0.0.1 vpn.poc.localhost reporting.poc.localhost data-research.poc.localhost
127.0.0.1 scim.poc.localhost mail.poc.localhost headlamp.poc.localhost aspire.poc.localhost
127.0.0.1 httpbun.poc.localhost load.poc.localhost app.poc.localhost
```

TLS 경고가 보이면 해당 환경의 최신 공개 CA를 가져왔는지 확인하세요. 30일이 지났다면 [Gateway 인증서 갱신](poc-infra.md#인증서와-키-갱신) 절차를 따릅니다.

## 설정을 바꾼 뒤 반영하기

변경한 파일이 이미지에 포함되는지, 호스트에서 마운트되는지 먼저 확인하세요. 시작 스크립트가 빌드 캐시를 활용하므로 보통은 `./start.sh backstage`를 다시 실행하면 됩니다. 프로세스가 시작할 때 한 번만 읽는 파일을 바꿨다면 해당 프로세스를 재시작해야 합니다.

| 변경할 내용 | 파일 | 반영 방법 |
| --- | --- | --- |
| 조직과 계정 | [직원 명단](../ad/mounts/staff.psv) · [외주 명단](../ad/mounts/contractors.psv) | 시작 스크립트로 [계정과 소속](domain.md#직원-한-명이-포털에-나타나기까지)을 반영합니다. |
| 서비스 소개, 신청 자격과 승인자 | [서비스 목록](../config/components.yaml) · [권한 원장](../config/permissions.yaml) | [승인자 인계와 기존 신청 처리](workflows.md#승인자-인계하기)를 확인한 뒤 [정책 반영 절차](grouper-configuration.md#설정이-적용되는-순서)를 따릅니다. |
| 서비스 계정과 프로필 | [SCIM 연결과 매핑](../grouper/templates/) · [표시 항목](../config/components.yaml) | `grouper-worker`와 `grouper-web`을 멈춘 뒤 `./start.sh backstage`로 설정을 다시 만들고 [서비스별 동기화 결과](scim.md)를 대조합니다. |
| Keycloak 로그인과 접근 정책 | [realm](../keycloak/mounts/realms/world/) · [클라이언트](../keycloak/mounts/realms/world/clients/) | 아래 [로그인 설정](#keycloak-로그인과-접근-정책) 절차로 다시 적용합니다. |
| Grouper 조직 로더와 신청서 | [접속 설정](../grouper/mounts/connections/) · [초기화와 양식](../grouper/mounts/scripts/) | 접속 설정까지 변경했다면 먼저 `docker compose stop grouper-worker grouper-web`으로 두 프로세스를 멈춥니다. `./start.sh grouper`로 로더와 신청서를 다시 등록합니다. |
| Backstage 백엔드 | [설정 파일](../backstage/mounts/) | 로컬에서는 `docker compose restart backstage`를 실행해 시작 설정을 다시 읽습니다. 앱 목록이 바뀌었다면 [카탈로그 반영 절차](backstage-configuration.md)를 확인하세요. |
| Gateway 라우트와 정책 | [리소스](../config/resource/) | [kcp에 변경 내용 적용](poc-infra.md#리소스-변경) 절차를 따릅니다. |
| 포털 화면과 플러그인, Grouper Java 코드, 알림 중계기 | [Backstage](../backstage/src/) · [Grouper](../grouper/src/) · [relay](../relay/src/) | 각 서비스의 이미지에 코드가 포함되므로 `./start.sh backstage`로 변경된 이미지를 다시 빌드합니다. |

Cloud를 쓰거나 `POC_CONFIG_ROOT`를 따로 지정했다면 마운트할 설정의 사본을 먼저 갱신하세요. 새 파일을 추가했다면 [공개 설정 내보내기 목록](../scripts/export-config.sh)에도 등록하세요. 비밀번호나 개인 키를 이 목록에 넣지 마세요.

### 회사 프록시 뒤에서 이미지 빌드

HTTPS 트래픽을 검사하는 회사 프록시를 쓴다면 시스템 CA와 회사 CA가 모두 들어 있는 PEM 번들을 준비하세요. 아래 예시의 두 경로를 실제 파일 경로로 바꿉니다. 시스템 번들에 회사 CA가 이미 들어 있다면 `CODEX_BUILD_CA`에 그 파일의 절대 경로를 지정해도 됩니다.

```sh
export BUILD_CA_DIR="$(mktemp -d)"
{
  cat /absolute/path/to/system-ca-bundle.pem
  printf '\n'
  cat /absolute/path/to/company-root-ca.pem
} >"$BUILD_CA_DIR/ca-bundle.pem"
export CODEX_BUILD_CA="$BUILD_CA_DIR/ca-bundle.pem"
export COMPOSE_FILE=compose.yaml:compose.build-ca.yaml
./start.sh backstage
```

[BuildKit 설정](../compose.build-ca.yaml)에 따라 빌드 중 패키지를 설치하는 단계에만 `build_ca`를 마운트합니다. 번들에는 공개 CA만 넣으세요. CA 파일만 바꾸면 빌드 캐시는 무효화되지 않습니다. 필요하면 `docker compose build --no-cache backstage`처럼 대상 이미지만 다시 빌드하세요.

기본 이미지를 가져오거나 Dockerfile의 HTTPS `ADD` 단계에서 실패하면 Docker·BuildKit 또는 Podman 머신의 신뢰 저장소를 확인합니다. Cloud 실행기는 `COMPOSE_FILE`을 직접 설정합니다. Cloud에서는 [엔진용 CA와 빌드용 CA](../.agents/skills/codex-cloud/references/infra-troubleshooting.md#이미지와-인증서)를 구분하세요.

## Keycloak 로그인과 접근 정책

[Keycloak 라우트](../config/resource/keycloak.yaml)는 직원용 호스트 `sso.poc.localhost`와 관리자용 호스트 `sso-admin.poc.localhost`를 구분합니다. 직원이 사용하는 `world`의 발급자 주소는 브라우저와 컨테이너에서 모두 `https://sso.poc.localhost:8443/realms/world`입니다. `master` 로그인과 `/admin`은 관리자 호스트로 연결합니다.

- **데모 로그인**은 [계정 선택 화면](../mock-idp/mounts/accounts.html)에서 시작합니다. [데모 IdP](../keycloak/mounts/realms/world/idp-demo.yaml)는 첫 로그인 때 `trusted-idp-first-login` 흐름으로 AD 계정을 연결합니다. 이후에는 같은 공급자의 `sub`로 해당 계정을 찾습니다. 토큰 교환과 서명 키 조회 경로는 내부 리스너에 있습니다.
- **암호 로그인**은 [읽기 전용 AD 연결](../keycloak/mounts/realms/world/federation.yaml)을 사용합니다. Keycloak은 서버 인증서를 검증한 뒤 LDAPS로 사용자를 조회합니다. 암호는 Samba KDC에서 검증합니다. 사용자의 이메일 접미사와 Kerberos realm이 다르므로 `sAMAccountName@DIRECTORY.POC.TEST`를 사용합니다. AD 설정을 두 번 적용하는 이유와 클라이언트별 권한은 [Keycloak 설정 안내](../keycloak/README.md)에서 확인할 수 있습니다.
- **앱별 권한**은 [`/ldap` 아래의 그룹과 역할](../keycloak/mounts/realms/world/groups.yaml)로 정합니다. Grouper는 Keycloak UserInfo의 [`sub`](../keycloak/immutable-id.md)로 AD 사용자를 찾습니다. Backstage는 AD에서 확인한 이메일 주소로 카탈로그의 사용자와 로그인한 계정을 연결합니다. 로컬에서만 관리할 Keycloak 그룹은 `/ldap` 바깥에 만드세요.
- **이벤트와 메일**은 [master](../keycloak/mounts/realms/master/realm.yaml)와 [world](../keycloak/mounts/realms/world/realm.yaml)의 정책을 따릅니다. 사용자·관리자 이벤트는 30일간 보존합니다. 변경 내용은 **Events → Admin events**에서, 계정 메일과 결재 메일은 [Mailpit](https://mail.poc.localhost:8443/)에서 확인하세요.

시작할 때마다 `keycloak-config-cli`가 두 realm에 YAML 설정을 적용합니다. 콘솔에서 관리 대상 값을 바꿔도 다음 실행 때 되돌아갈 수 있습니다. 로컬에서 실행 중인 Keycloak에 이미 마운트한 설정을 바로 적용하려면 아래 명령을 실행하세요.

```sh
docker compose exec -T keycloak bash /run/configmaps/keycloak/reconcile.sh
docker compose exec -T toolbox poc-runtime verify-issuers
```

Toolbox는 Grouper용 OIDC 클라이언트 암호를 한 번 만들어 Keycloak의 파일 Vault와 Grouper의 `/run/secrets/grouper-oidc`에 같은 값을 배포합니다. Mailpit은 `mail:1025`에 연결하는 시점부터 TLS와 발신자 인증을 요구합니다. 발신자는 `svc_keycloak`과 `svc_grouper`입니다. 로컬 SMTP 인증서의 유효기간은 1,825일입니다. 초기화 시점에 유효기간이 90일 이하로 남아 있으면 인증서와 키만 교체합니다. 교체 후에는 관련 서비스를 재시작해 새 신뢰 설정을 적용합니다.

## Grouper 접속 설정

`grouper-web`은 `ui-ws`로 화면과 REST API를 제공하고 `grouper-worker`는 `daemon`으로 예약 작업을 실행합니다. 두 서비스는 [하나의 이미지](../grouper/Dockerfile)와 [배포별 설정](../grouper/mounts/connections/)을 공유합니다. 같은 키를 여러 곳에 정의했다면 설정의 우선순위는 Grouper DB, 마운트한 설정, [이미지 기본값](../grouper/src/rootfs/opt/grouper/grouperWebapp/WEB-INF/classes/) 순입니다.

| 바꾸려는 값 | 함께 확인할 설정 |
| --- | --- |
| UI 주소와 발급자 | `GROUPER_UI_URL`과 `OIDC_ISSUER`의 끝에는 슬래시를 붙이지 않습니다. Keycloak의 [리다이렉트 URI](../keycloak/mounts/realms/world/clients/grouper.yaml)와 [HTTPRoute](../config/resource/grouper.yaml)도 이에 맞춥니다. |
| API 접근 | `OIDC_CLIENT_ID`는 로그인 클라이언트 ID입니다. API에서도 이 값으로 audience를 검사합니다. 허용할 호출자는 [grouper.properties](../grouper/mounts/connections/grouper.properties)의 `wsAccessTokenAllowedClientIds`에서 정합니다. |
| AD 서버와 계정 | `POC_GROUPER_LDAP_URL` 기본값은 `ldaps://dc.directory.poc.test:636`입니다. 인증서에 포함된 호스트명과 `POC_GROUPER_LDAP_BIND_USER`의 전체 UPN 또는 DN을 확인합니다. |
| 사용자·그룹 검색 | `AD_DOMAIN`은 Samba의 `REALM`과 같은 값입니다. [사용자 OU](../grouper/mounts/connections/subject.properties)와 [그룹 OU](../grouper/mounts/connections/ad.properties)는 `$$deployment.ad.baseDn$$`과 LDAP 연결 `ad`를 공유합니다. 검색 범위를 바꾸면 [Keycloak의 LDAP 설정](../keycloak/mounts/realms/world/federation.yaml)과 [속성 위임](ad-delegation.md)도 함께 확인합니다. |

## PostgreSQL과 연결 풀

PostgreSQL 17 인스턴스 하나에 서비스별 DB와 역할을 만듭니다. 새 DB는 UTF-8 인코딩, `LC_CTYPE=C.UTF-8`, `LC_COLLATE=C`를 사용합니다. 기존 DB는 생성할 때 지정한 로캘을 유지합니다.

- [기본 SQL](../postgres/mounts/init-db.sql)이 Keycloak, Grouper, SCIM용 DB와 역할을 준비합니다. [SCIM 초기화](../postgres/mounts/scim/init.sql)는 새 스키마에 필요한 마이그레이션을 하나의 트랜잭션으로 실행합니다. 클라이언트별 스키마는 JDBC의 `currentSchema`, pgx의 `search_path`로 정합니다.
- [Backstage SQL](../postgres/mounts/backstage.sql)이 별도 DB와 `svc_backstage`를 준비합니다. [백엔드 설정](../backstage/mounts/app-config.backend.yaml)은 플러그인별로 스키마를 나누고 `groups` 플러그인은 `grouper` DB에 연결합니다.
- DB에 연결할 때는 최대 2초까지 기다립니다. 유휴 연결을 정리하는 기준은 55초지만 실제 정리 시점은 풀마다 다릅니다. Keycloak은 55초마다 검사합니다. SCIM 서버 0.2.4는 자체 풀의 유휴 시간이 30분으로 고정돼 있어 URL에 `idle_session_timeout=55s`를 지정합니다.

Grouper 웹과 워커는 JVM마다 연결 풀을 따로 만듭니다. 기본 설정에서 두 프로세스가 아래 세 풀을 모두 쓰면 PostgreSQL에 최대 **76개**까지 연결합니다. 별도로 실행한 GSH와 Keycloak, Backstage 등 다른 서비스의 연결은 따로 계산하세요.

| 용도 | 연결 풀 | JVM당 최대 연결 수 |
| --- | --- | ---: |
| Hibernate와 기본 DB 로더 | HikariCP 공유 · [`GROUPER_DATABASE_CONNECTION_POOL_SIZE`](../compose.yaml) | 32 |
| 예산·좌석 원장 쓰기 | [`svc_license` 전용 HikariCP](../grouper/src/java/io/syscall/identity/grouper/GrouperDataSource.java) | 2 |
| 로컬 SCIM 디렉터리 조회 | [`db.portalScim` 전용 c3p0](../grouper/mounts/connections/grouper-loader.properties) | 4 |

Grouper 7.10.1의 기본 로더는 c3p0에서 풀을 찾습니다. [로더 패치](../grouper/src/patches/loader-datasource.patch)를 적용하면 기본 로더가 Hibernate와 같은 풀을 씁니다. 패치를 빼면 기본 로더의 별도 풀도 연결 수에 포함해야 합니다.

이미지에서는 Java 21 클래스 파일을 읽을 수 있도록 Byte Buddy 1.12.18을 1.18.17로 교체합니다. 버전을 바꾼 뒤에는 웹이 실행 중일 때 아래 명령으로 로더가 Hibernate의 풀에서 연결을 빌리고 반납하는지 확인하세요.

```sh
docker compose exec -T grouper-web tee /tmp/grouper-pool.gsh <test/grouper-pool.gsh >/dev/null
docker compose exec -T grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/grouper-pool.gsh
```

성공하면 `Verified shared Grouper HikariCP pool`이 출력됩니다. [통합 테스트](testing.md)와 [Kubernetes 전환 검토](kubernetes.md)에서 재시작과 배포 순서를 더 살펴볼 수 있습니다.
