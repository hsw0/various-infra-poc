# OpenBao

`./start.sh openbao`로 OpenBao를 설치합니다. Kubernetes 네임스페이스와 Helm 릴리스 이름은 모두 `vault`입니다. 직원도 접근을 신청할 수 있도록 `./start.sh backstage`로 포털을 함께 실행하세요. 직원은 [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 **OpenBao**를 선택합니다. `admin@example.org`가 승인합니다.

## Keycloak으로 로그인하기

[OpenBao UI](https://openbao.poc.localhost:8443/ui/)에서 **OIDC**를 선택합니다. OIDC 인증은 OpenBao의 루트 네임스페이스에 설정했으므로 로그인할 때 네임스페이스를 비워 두세요. 인증 후 개인 데이터를 저장하는 OpenBao 네임스페이스는 `world`입니다.

| 역할 | 사용 범위 | 토큰 최대 수명 |
| --- | --- | --- |
| `user` (기본값) | `world`의 `kv/private/<본인 entity_id>/` 아래에서 개인 키와 값을 관리합니다. | 1시간 |
| `admin` | `admin@example.org`로 로그인할 때 역할에 `admin`을 입력합니다. 관리 작업 중 `sys/seal`은 허용하지 않습니다. | 30분 |

`entity_id`는 OpenBao가 부여한 ID입니다. 이메일 주소와 로그인 화면에 표시된 이름은 이 경로에 쓰지 않습니다. `bao` CLI에서 본인 토큰으로 `bao token lookup -field=entity_id`를 실행하면 확인할 수 있습니다.

## 설치 구성

공식 차트 `0.30.9`와 서버 `2.7.4`를 사용합니다. 서버는 단일 Raft 노드로 실행합니다. Gateway와 서버 사이에서도 TLS 인증서를 검증합니다. [초기 설정](config/server.hcl)은 Keycloak 로그인, `world`의 KV v2와 Transit, 표준 출력 감사 로그를 초기화합니다. AWS·GCP 인증 및 시크릿 플러그인과 Consul 시크릿 플러그인은 [버전과 다이제스트](config/values.yaml)를 고정해 읽기 전용으로 등록합니다. 실제 클라우드 자격 증명은 필요한 마운트에 별도로 설정합니다.

공식 이미지에 들어 있는 플러그인 파일의 권한은 `0644`입니다. Kubernetes 이미지 볼륨은 읽기 전용이므로 초기화 컨테이너가 이 파일들을 `emptyDir`로 복사해 `0555`로 바꿉니다. 서버는 이 디렉터리를 읽기 전용으로 마운트합니다.

## 봉인 키와 Raft 데이터

[ESO](config/external-secrets.yaml)가 `external-secrets/vault-seal`에 32바이트 봉인 키를 생성합니다. [Flux](../flux/sync/application-secrets.yaml)가 이 키를 [`vault/vault-seal`](config/credentials.yaml)에 전달합니다. 두 Secret은 모두 변경할 수 없습니다. Flux는 기존 키를 덮어쓰지 않습니다. 전달용 Secret만 지워지면 원본에서 다시 만듭니다. 키는 Git에 넣지 않습니다.

Raft 데이터는 `data-vault-0` PVC에 있습니다. 복구하려면 볼륨과 원래 봉인 키가 모두 필요합니다. ESO 원본을 삭제하면 새 값이 생성될 수 있습니다. 이때는 `vault/vault-seal`을 보존하고 같은 키로 원본을 복원하세요. 두 사본과 백업을 모두 잃으면 새 키로 이전 데이터를 열 수 없습니다. 시작할 때 PVC가 있는지는 따로 확인하지 않습니다.

OpenBao는 선언적 초기화를 한 번만 실행하고 초기 root 토큰을 폐기합니다. OpenBao의 OIDC 클라이언트 비밀은 `RENEW_POC_KEYS` 일괄 갱신에서 제외합니다. 이 비밀을 바꿀 때는 관리자 세션에서 Keycloak과 OpenBao의 OIDC 설정을 함께 갱신합니다.

```sh
./poc kubectl -n vault exec vault-0 -- bao status
./poc kubectl -n vault logs vault-0 --tail=50
```

## 첫 초기화가 중단된 경우

OpenBao는 `auth/oidc/config`를 처음 설정할 때 Keycloak의 OIDC 검색 문서를 읽습니다. Flux는 [Keycloak 초기화 Job](../keycloak/config/init-realm.yaml)이 `world`의 발급자를 확인하고 서버가 준비된 뒤에 `vault` HelmRelease를 적용합니다.

`self-initialization failed: refusing to unseal`은 [초기화 중에 기록한 표시](https://github.com/openbao/openbao/blob/v2.7.4/internal/vault/self_init.go)가 Raft에 남아 있다는 뜻입니다. 봉인 키를 교체하거나 Pod만 재시작해도 이 표시는 유지됩니다. 최초 실패 로그에 `request.[keycloak (9)]`와 `error checking oidc discovery URL`이 있으면 발급자와 Gateway의 TLS 연결부터 확인합니다. 여러 번 재시작했다면 `--previous`로도 최초 오류를 확인하지 못할 수 있습니다.

```sh
./poc kubectl -n vault logs vault-0 -c openbao --previous | grep -F 'failed to initialize'
./poc kubectl -n keycloak get kustomizations,jobs
```

**보존할 데이터가 있거나 불확실하면 PVC를 삭제하지 마세요.** Raft 데이터와 원래의 `vault-seal`을 함께 보존하고 정상 시점의 백업에서 복원합니다.

**처음 설치에 실패했고 빈 금고를 폐기해도 되는 경우에만** 다음 절차로 [자체 초기화](https://openbao.org/docs/configuration/self-init/)를 다시 실행합니다. 해당 PVC의 내용은 모두 사라집니다. 먼저 최초 오류를 해결하고 `./start.sh sso`로 Keycloak의 `world` 발급자가 준비됐는지 확인하세요.

```sh
./stop.sh openbao &&
  ./poc kubectl -n vault delete pvc/data-vault-0 &&
  ./start.sh openbao
```

## 감사 로그

요청의 `Accept`, `Content-Type`과 `world/transit`의 `hash_algorithm`, `signature_algorithm`, `key_version`, `prehashed`는 원문으로 기록합니다. KV 데이터나 Transit의 입력·컨텍스트·서명에 들어 있는 문자열에는 기본 HMAC 처리를 유지합니다. 인증 헤더와 쿠키는 감사 헤더 허용 목록에서 제외합니다.

새로 만든 금고는 초기화 과정에서 위 설정을 적용합니다. 기존 금고에 반영할 때만 `BAO_ADDR`와 `BAO_CACERT`를 설정하고 `bao` CLI의 OIDC 관리자 세션에서 아래 명령을 실행하세요.

```sh
bao write sys/config/auditing/request-headers/accept hmac=false
bao write sys/config/auditing/request-headers/content-type hmac=false
bao write world/sys/mounts/transit/tune \
  audit_non_hmac_request_keys=hash_algorithm,signature_algorithm,key_version,prehashed
```

Keycloak의 `OpenBao Administrators` 그룹이 반영된 다음 같은 세션에서 기존 관리자 역할의 조건과 수명을 갱신합니다. 이후 로그인에서 새 조건이 적용됩니다.

```sh
bao read -format=json auth/oidc/role/admin |
  jq '.data | .bound_claims = {openbao_roles: ["administrator"]} | .token_explicit_max_ttl = 1800' |
  bao write auth/oidc/role/admin -
```
