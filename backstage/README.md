# Backstage 직원 포털 설치와 개발

직원이 도구를 신청하는 화면과 담당자가 승인하는 화면은 [직원 포털 사용법](../docs/portal.md)에서 확인할 수 있습니다.
여기서는 포털을 처음 실행하는 절차와 화면·플러그인·이미지를 수정할 때 확인할 파일을 소개합니다.
로그인과 권한은 [Backstage 설정과 운영](../docs/backstage-configuration.md), 서비스별 신청 규칙은 [권한 신청과 승인](../docs/workflows.md)에서 확인합니다.

## 포털을 시작합니다

저장소 루트에서 아래 명령을 실행합니다. 처음 실행하면 [시작 스크립트](../start.sh)가 AD, Keycloak, PostgreSQL, Grouper와 실습용 SCIM을 함께 준비합니다.
누구나 실습 계정으로 로그인할 수 있으므로 개인용 환경에서만 실행하세요.

```sh
./start.sh backstage
```

Codex Cloud에서 위 명령은 `bash scripts/codex-cloud.sh up backstage`를 호출합니다. 실행 조건과 인증서 설치는 [첫 실행](../docs/setup.md#첫-실행)을 참고합니다.
`Ready: backstage`가 표시되고 명령이 끝나면 [로컬 계정과 TLS](../docs/setup.md#로컬-계정과-tls)를 확인하고 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 엽니다.
시작 도중 멈추면 어느 단계에서 오류가 났는지 확인합니다. 이미지 준비가 끝났는데도 포털이 열리지 않으면 [Backstage 로그와 서버 응답](../docs/setup.md#backstage가-열리지-않을-때)을 확인하세요.

## 수정할 곳을 찾습니다

| 바꾸려는 내용 | 먼저 볼 파일 |
| --- | --- |
| 도구 이름, 설명, 검색어, 사내 앱 정보 | [서비스 정의](../portal/config/components.yaml)와 [카탈로그 생성 과정](../docs/backstage-configuration.md#권한-원장과-카탈로그) |
| 신청 자격, 승인 담당자, 좌석별 월 예산 | [권한 원장](../portal/config/permissions.yaml)과 [Grouper 설정](../docs/grouper-configuration.md) |
| 도구 카드, 권한 선택, 신청서 | [서비스 목록](image/src/plugins/grouper/src/catalog.jsx)과 [신청·승인 대화 상자](image/src/plugins/grouper/src/requests.jsx) |
| 내 신청, 승인함, 좌석 배정 | [업무 화면](image/src/plugins/grouper/src/activity.jsx)과 [사용 중·반영 중 등 상태 판정](image/src/plugins/grouper/src/services.mjs) |
| 개인 설정의 내 프로필과 서비스 목록의 동료 프로필 | [앱 확장](image/src/packages/app/src/modules/profiles.tsx), [공통 프로필 카드](image/src/plugins/grouper/src/profile.jsx), [동료 조회 API](image/src/plugins/grouper-backend/src/profile.ts)와 [화면별 조회 범위](../docs/backstage-configuration.md#본인과-동료의-프로필-조회) |
| 첫 화면, 메뉴, 검색·알림 번역 | [앱 등록](image/src/packages/app/src/App.tsx)과 [화면 구성](../docs/backstage-configuration.md#화면과-메뉴를-바꾸려면) |
| 사용자 인증과 신청 API | [로그인 모듈](image/src/plugins/app-module-keycloak/src/index.tsx), [그룹 백엔드](image/src/plugins/grouper-backend/src/index.ts), [OpenAPI 명세](image/src/examples/api/grouper.yaml) |
| 카탈로그의 API 명세와 시험 요청 | [API 목록](mounts/examples/catalog.yaml)과 [Scalar 연동](../docs/backstage-configuration.md#api-문서와-요청-시험) |

[설정 변경 후 반영 절차](../docs/setup.md#설정을-바꾼-뒤-반영하기)에 따라 다시 시작해 서비스 정의와 권한 원장을 한 번에 반영합니다.
포털 화면과 공통 설정은 이미지에 포함됩니다. 마운트한 설정 파일을 수정할 때는 [읽는 순서와 경로](../docs/backstage-configuration.md#어디를-바꾸면-되나요)를 확인합니다.

## 이미지 빌드와 캐시

`./poc build backstage`로 포털과 포털 실행에 필요한 서비스의 이미지를 빌드합니다. 노드에서 직접 빌드한 이미지를 적용하려면 `POC_PREBUILT=1 ./start.sh backstage`를 실행합니다.
[Dockerfile](image/Dockerfile)에서는 빌드를 여러 단계로 나눴습니다. 의존성은 그대로 두고 화면만 수정하면 전체 패키지를 다시 설치하지 않습니다.

| 단계 | 작업과 캐시가 바뀌는 조건 |
| --- | --- |
| `runtime` · `tools` | AlmaLinux 10 minimal에 Node.js 24를 설치합니다. 압축 해제 도구와 아키텍처별 pnpm은 빌드에만 사용합니다. |
| `dependencies` | 각 워크스페이스의 `package.json`과 [pnpm 설정](image/src/pnpm-workspace.yaml), [잠금 파일](image/src/pnpm-lock.yaml)을 사용해 개발 의존성까지 설치합니다. 패키지 저장소 캐시는 CPU 아키텍처별로 나눕니다. |
| `template` · `catalog` | 공식 앱의 시작 파일과 로고를 비롯해 브라우저용 Scalar 파일과 API 명세를 따로 준비합니다. 외부 파일을 갱신할 때는 버전과 SHA-256을 함께 바꿉니다. |
| `check` · `build` | 앱과 백엔드의 타입을 확인하고 프런트엔드를 번들로 만듭니다. 백엔드 소스만 수정하면 프런트엔드 빌드 결과를 재사용할 수 있습니다. |
| `server` · `assets` | `--prod`와 `node-linker=isolated`로 서버용 패키지만 설치합니다. 별도 단계에서 정적 파일과 서버 소스를 모아 `COPY --link` 한 번으로 복사합니다. 이렇게 하면 `node_modules` 위에 쌓이는 레이어 수가 줄어듭니다. |

Codex Cloud에서 Linux/amd64와 `fuse-overlayfs`를 사용했을 때 Backstage 이미지 크기는 **1.86GB에서 455MB로 약 76% 감소**했습니다. 현재 노드의 디스크 사용량은 [빌드와 저장소](../docs/codex-cloud-k3s.md#이미지-저장소)에서 확인하세요.

디버깅에 쓰는 소스맵은 `build` 단계에 남기고 포털이 공개하는 파일에서는 제외했습니다. 같은 번들을 기준으로 배포용 파일 레이어의 크기가 69.2MB에서 23.4MB로 줄었습니다. 이미지 레이어를 저장하는 데 첫 번째 측정에서는 49초, 두 번째 측정에서는 26초가 걸렸습니다. 실행 중인 서비스와 디스크 상태에 따라 시간은 달라집니다.

**무엇을 바꿨을 때 얼마나 걸리나요?** Codex Cloud에서 조건별로 한 번씩 이미지를 다시 빌드해 시간을 쟀습니다. 처음 설치할 때는 패키지를 내려받고 설치하는 시간도 필요합니다. 아래 표에는 포털 기동과 로그인 준비 시간을 포함하지 않았습니다.

| 다시 빌드한 조건 | 소요 시간 | 빌드 로그에서 확인한 내용 |
| --- | ---: | --- |
| 변경 없이 같은 명령을 다시 실행 | 3.03초 | 39단계에 `CACHED`가 표시됐습니다. |
| 업무 도구 화면의 CSS 색상 한 줄 변경 | 105.2초 | 타입 검사와 프런트엔드 번들 생성은 병렬로 실행됐고 각각 22.4초와 44.1초가 걸렸습니다. 이미지 레이어 저장에는 23.5초가 걸렸습니다. |
| 알림 백엔드의 로그 문구 한 줄 변경 | 95.0초 | 프런트엔드 번들과 서버 의존성 설치 결과를 재사용했습니다. 타입 검사에 16.0초, 이미지 레이어 저장에 37.2초가 걸렸습니다. |

로컬에서는 `time ./poc build backstage`로 시간을 재세요. 예상보다 느리면 먼저 `dependencies`와 `build` 단계에 `CACHED`가 표시됐는지 확인한 뒤 마지막 `exporting layers`에 걸린 시간을 따로 살펴보세요.

## 버전과 점검 순서

[앱](image/src/package.json)과 [테스트](../test/package.json)는 모두 pnpm 12.30.1을 사용하고 잠금 파일은 따로 관리합니다.
앱과 테스트에 같은 버전의 Node.js를 쓴다면 24.x 중 24.15.0 이상을 사용합니다.
의존성을 바꿀 때는 해당 디렉터리에서 잠금 파일을 갱신한 뒤 `pnpm install --frozen-lockfile`로 다시 확인합니다.
이미지를 빌드할 때는 패키지 설치 스크립트를 실행하지 않습니다.

1. [앱 타입과 설정 검사](../docs/backstage-configuration.md#변경-후-다시-확인하기)를 실행합니다. 앱의 TypeScript 6.0.3과 브라우저 테스트의 TypeScript 7.1.2는 서로 다른 설정을 사용합니다.
2. [테스트 패키지를 준비](../docs/testing.md#서비스-기동-없이-실행하는-회귀-테스트)하고 `test` 디렉터리에서 `pnpm test`로 테스트 코드의 타입과 포털 상태·알림 처리를 확인합니다.
3. 저장소 루트로 돌아와 포털을 시작하고 [브라우저를 준비](../docs/testing.md#브라우저)한 뒤 `node test/backstage-smoke.ts alice`로 로그인, 내 프로필, 서비스 목록과 API 조회를 확인합니다. [API 문서](../docs/backstage-configuration.md#api-문서와-요청-시험)에서 본인과 동료의 프로필을 비교하고 관리자 권한을 바꿨다면 Keycloak 조회 결과도 대조합니다.
4. 신청이나 배정까지 변경했다면 [별도 실습 환경에서 승인과 반납](../docs/testing.md#브라우저에서-신청과-운영자-화면-확인하기)을 확인합니다. 이 검사를 실행하면 실습 이력이 실제로 남습니다.
