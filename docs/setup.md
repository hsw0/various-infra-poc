# 실행 환경과 설정

플랫폼별 실행 환경과 첫 구동 절차는 [프로젝트 README](../README.md#빠른-실행)에 있다. `*.localhost`가 루프백으로 해석되지 않으면 hosts 파일에
다음 주소를 추가한다.

```text
127.0.0.1 idp.poc.localhost
127.0.0.1 headlamp.poc.localhost aspire.poc.localhost
127.0.0.1 httpbun.poc.localhost load.poc.localhost app.poc.localhost
```

macOS에서 처음에는 `podman machine init`으로 Podman 머신을 만들고 `podman machine start`로 기동한다.
스크립트는 기본으로 `docker` 실행 파일을 호출한다. `podman` 명령을 쓰려면 `export CONTAINER_ENGINE=podman`을 설정한다.
이 경우 아래 문서의 `docker compose` 명령도 `podman compose`로 실행한다.

## 서비스 묶음

`./start.sh`는 기본 서비스만 시작한다. 이미 실행 중인 서비스는 그대로 두고 필요한 묶음을 추가한다. 예를 들어 `./start.sh sso limits`는 로그인과 요청 한도 실험에 필요한 서비스를 함께 띄운다.

| 명령 | 실행 범위 |
| --- | --- |
| `./start.sh toolbox` | Toolbox 단독 실행. SSH만 준비하며 kcp나 AD가 없어도 된다. |
| `./start.sh` 또는 `./start.sh core` | Toolbox, kcp, extension, Envoy Gateway, HTTPbun |
| `./start.sh ad` | 기본 서비스와 Samba AD, 사용자와 그룹 등록 |
| `./start.sh limits` | 기본 서비스와 Valkey, RLS, mock-metrics |
| `./start.sh sso` | 로컬 로그인용 mock IdP |
| `./start.sh dashboards` | SSO와 Headlamp, Aspire |
| `./start.sh gateway-tests` | `dashboards`와 `limits`를 함께 실행해 게이트웨이 테스트 준비 |
| `./start.sh all` | 모든 데모. 별도 테스트 컨테이너는 테스트할 때만 실행 |

`./stop.sh`는 기본 서비스만 남긴다. `docker compose down`으로 전체 서비스를 종료한다.
`./stop.sh limits`는 Valkey, RLS, mock-metrics만 종료한다. 요청 한도를 적용하는 앱과 부하 테스트 경로는 RLS가 없으면 503을 반환한다. HTTPbun과 SSO에는 RLS가 필요 없다.

## 초기화와 재실행

[초기화 명령](../init-local.sh)은 Toolbox와 kcp를 시작하고 인증서와 자격 증명을 준비한 뒤 kcp 리소스를 다시 적용한다. Toolbox만 재시작하면 이 작업을 실행하지 않는다.

[도메인 초기화](../ad/mounts/ad.sh)는 보안 정책, UPN 접미사와 OU를 구성한다. LDAPS가 준비되면 Toolbox가 DC의 공개 CA를 받아 [디렉터리 초기화](../bootstrap/directory.py)를 실행한다. 사용자와 서비스 계정은 첫 등록 시에만 암호를 설정한다. 기존 계정의 프로필과 소속은 명단을 다시 읽어 반영한다. [서비스 접근 설정](../ad/mounts/service-access.sh)은 DC에서 Grouper의 읽기 권한을 설정하고 Keycloak용 keytab을 내보낸다.

Toolbox는 명단에 따라 등록한 조직 그룹 멤버십을 `poc_state` 볼륨에 기록한다. 직원이 팀을 옮기면 기록에 있는 이전 멤버십을 회수한다. 마지막 직원이 옮겨도 그룹을 보존하고 수동으로 등록한 멤버십도 유지한다. 기존 설치를 처음 갱신할 때는 현재 명단과 일치하는 멤버십부터 관리한다. 그 전에 명단에서 빠진 멤버십은 관리자가 확인해 정리한다.

## 이미지를 다시 빌드해야 하는 경우

실행 바이너리, Python 의존성과 s6 서비스 정의는 이미지에 넣는다.

초기화 코드와 HTTPRoute는 실행할 때 읽기 전용으로 마운트한다.
변경 후 필요한 묶음을 다시 시작하면 기존 이미지를 재사용한다. 테스트 코드는 마운트하거나 호스트에서 컨테이너에 전달한다.
Codex Cloud에서는 [전용 실행 스크립트](poc-infra.md#codex-cloud)가 이 파일들을 새 디렉터리에 복사한다.

## 회사 프록시 뒤에서 이미지 빌드

HTTPS를 검사하는 회사 프록시에서 빌드할 때는 시스템 CA와 회사 CA가 모두 들어 있는 PEM 번들을 준비한다.
시스템 번들에 회사 CA가 이미 있다면 그 파일을 `ca-bundle.pem`으로 사용한다. 별도 인증서를 받았다면 아래처럼 합친다.

```sh
export BUILD_CA_DIR="$(mktemp -d)"
{
  cat /absolute/path/to/system-ca-bundle.pem
  printf '\n'
  cat /absolute/path/to/company-root-ca.pem
} >"$BUILD_CA_DIR/ca-bundle.pem"
export CODEX_BUILD_CA="$BUILD_CA_DIR/ca-bundle.pem"
export COMPOSE_FILE=compose.yaml:compose.build-ca.yaml
./start.sh all
```

공개 CA 인증서 번들에는 개인 키를 넣지 않는다. BuildKit은 빌드할 때만 `build_ca` secret을 마운트한다. 이 파일은 RPM·npm 등 패키지 설치에만 쓰고 최종 이미지에는 기본 CA 번들이 남는다. CA 파일만 바꾸면 빌드 캐시가 자동으로 갱신되지 않는다. 필요한 서비스에 `docker compose build --no-cache 서비스명`을 실행한다.
기본 이미지 pull이나 Dockerfile의 HTTPS `ADD`도 프록시를 거친다면 Docker·BuildKit 또는 Podman 머신의 신뢰 저장소에도 회사 CA를 등록한다.
