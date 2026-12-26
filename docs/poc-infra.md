# Kubernetes 실습 환경 운영

[시작과 로그인](setup.md) · [매니페스트와 Helm values](../k8s/README.md) · [게이트웨이 검증](gateway.md) · [복구 테스트](testing.md#재시작-후-복구)

| 증상이나 작업 | 먼저 볼 곳 |
| --- | --- |
| 여러 앱이 함께 열리지 않음 | [Gateway 준비 상태](#gateway-준비-상태) · [호스트 포트](#네트워크와-설정-파일) |
| 로그인 후 목록이 늦게 뜨거나 502가 발생함 | [Backstage와 Grouper 로그](#업무-도구-목록이-늦게-열릴-때) |
| 요청이 429나 503으로 끝남 | [HTTPbun 동시 요청 수](#httpbun-동시-요청-제한) · [RLS와 Valkey](#valkey-영속화) · [Aspire에서 요청 찾기](#aspire-대시보드) |
| 실습 환경을 옮기거나 키를 교체함 | [중지와 백업](#중지하고-백업하기) · [인증서와 키 갱신](#인증서와-키-갱신) |

## 로컬 kind 클러스터

저장소 루트에서 `./start.sh`로 시작합니다. 포털은 `backstage`, 게이트웨이 검사는 `gateway-tests`, 전체 환경은 `all`을 선택하세요. [실행기](../scripts/kind.sh)는 현재 저장소 경로에 해당하는 노드에만 연결합니다. 아래 명령도 같은 노드에 연결해 리소스와 로그를 조회합니다.

```sh
./poc kubectl get nodes
./poc kubectl get deployments,statefulsets,services -A
./poc kubectl get httproutes -A
./poc kubectl -n envoygateway-system logs deployment/envoy-gateway --tail=60
```

### 설정을 바꿨을 때

[공개 설정 내보내기](../scripts/export_config.py)는 컴포넌트별 `kustomization.yaml`의 `configMapGenerator`에 등록된 파일과 라우트 등 지정된 입력을 모읍니다. 설정만 바꿨다면 같은 서비스 묶음으로 다시 시작하세요. 포털만 쓰고 있었다면 `./start.sh backstage`를 실행합니다. Flux는 바뀐 ConfigMap을 배포하고 새 설정이 필요한 Pod를 교체합니다.

### 빌드가 느리거나 공간이 부족할 때

`./poc storage`로 노드의 디스크 여유 공간과 PVC, containerd의 이미지 목록을 확인하세요. `./stop.sh`로 중지하면 노드에 이미지와 앱 데이터가 남습니다. [로컬 이미지 빌드](../k8s/README.md#프로젝트-이미지-갱신)를 선택했다면 `docker buildx du`로 호스트의 빌드 캐시도 확인하세요.

## Gateway 준비 상태

`core` 또는 `core`를 포함한 서비스 묶음을 시작한 뒤 아래 명령을 순서대로 실행하세요. 첫 번째 명령으로 Envoy가 요청을 받을 준비가 됐는지 확인하고 두 번째 명령으로 클러스터에 등록된 설정을 조회합니다. 마지막 명령은 실행기가 준비한 CA 인증서로 실제 HTTPS 경로를 검사합니다.

```sh
curl --noproxy '*' -fsS http://127.0.0.1:19001/ready
./poc exec toolbox kubectl -n poc-gateway get gateway,httproute
curl --noproxy '*' --cacert .local/kind/ca.pem --resolve httpbun.poc.localhost:8443:127.0.0.1 \
  -fsS https://httpbun.poc.localhost:8443/get
```

`/ready`에서 `LIVE`가 나오고 HTTPbun이 요청 헤더를 담은 JSON을 반환하면 HTTPS 경로가 정상입니다. `Gateway/example`의 `Programmed=True`와 주소도 확인하세요. Envoy Gateway는 `poc-gateway`에 `envoy` Service와 Deployment를 생성합니다. Gateway에 표시되는 주소는 이 Service의 ClusterIP입니다. 호스트의 `127.0.0.1:8443`은 `gateway-host` NodePort로 연결됩니다.

- `LIVE`가 나오지 않으면 `./poc kubectl -n poc-gateway logs --tail=60 deploy/envoy -c envoy`로 프록시 시작 로그를 확인합니다. 프록시가 생성되지 않으면 `./poc kubectl -n envoygateway-system logs deploy/envoy-gateway --tail=60`과 `./poc kubectl -n envoygateway-system logs deploy/custom-extension --tail=60`으로 컨트롤러와 오류 처리 확장이 연결됐는지 점검합니다.
- `LIVE`가 나오는데 HTTPS만 실패하면 [인증서 유효기간](#인증서와-키-갱신), [포트와 DNS](#네트워크와-설정-파일)를 확인합니다.
- HTTPbun은 열리지만 포털 자체가 열리지 않으면 [Backstage 점검](setup.md#backstage가-열리지-않을-때)으로 넘어갑니다.

### 업무 도구 목록이 늦게 열릴 때

직원은 [업무 도구](https://backstage.poc.localhost:8443/grouper)를 열고 첫 조회가 끝날 때까지 기다립니다. 조회에 실패하면 잠시 뒤 페이지를 새로 고칩니다. 신청이나 반납을 요청한 직후 오류가 났다면 **내 신청**에서 처리 결과를 먼저 확인하세요.

운영자는 브라우저 개발자 도구의 네트워크 탭에서 `GET /api/groups`의 상태 코드와 소요 시간을 확인합니다. 요청 헤더에는 인증 정보가, 응답 본문에는 계정 정보가 들어 있으므로 둘 다 공유하지 마세요.

| 확인할 시점 | 응답과 다음 조치 |
| --- | --- |
| `./start.sh backstage`의 마지막 줄이 `Ready:`로 시작하고 `(backstage)`로 끝날 때 | [기동 검사](../bootstrap/bin/poc-runtime)는 준비 상태 조회에서 200, 로그인 전 목록 조회에서 401을 기대합니다. 직원으로 로그인한 뒤에는 `GET /api/groups`가 200을 반환하는지 확인하세요. |
| Grouper 재시작 후 첫 조회 | [Backstage 플러그인](../backstage/image/src/plugins/grouper-backend/src/index.ts)은 토큰 교환에 최대 10초를 허용합니다. 두 GSH 양식은 병렬로 조회하며 양식마다 최대 60초를 기다립니다. 첫 조회에는 양식 컴파일 시간도 듭니다. [Gateway](../gateway/config/routes/grouper.yml)의 요청 제한 시간은 `GET /api/groups`에 75초, 나머지 Backstage 요청에 45초입니다. |
| 로그인한 뒤에도 502 또는 504가 반복될 때 | `./poc kubectl -n portal logs --tail=80 deploy/backstage`와 `./poc kubectl -n grouper logs deploy/grouper-web --tail=80`으로 로그를 조회해 토큰 교환과 Grouper 호출 중 어디서 오류가 났는지 살펴봅니다. [게이트웨이 오류](gateway-errors.md)와 대조해 어느 쪽이 먼저 응답을 중단했는지 확인합니다. |

## 네트워크와 설정 파일

호스트의 루프백 주소와 노드의 NodePort를 연결합니다. 브라우저는 이 주소에 접근할 수 있는 실습 PC에서 여세요. 관리 포트에는 민감한 정보가 있으므로 외부에 공개하지 마세요.

| 호스트 | 노드 | 용도 |
| --- | --- | --- |
| `127.0.0.1:8443` TCP·UDP | 30443 → 443 | HTTPS와 QUIC |
| `127.0.0.1:19000` TCP | 31000 → 19000 | Envoy Gateway 관리 |
| `127.0.0.1:19001` TCP | 31001 → 19000 | Envoy 관리 |

Pod 간에는 Service DNS를 사용합니다. 발급자와 앱의 호스트 이름은 브라우저와 Pod에서 같습니다. Pod에서는 이 이름들이 Gateway Service의 IP를 가리키도록 `hostAliases`를 설정합니다. [초기화 스크립트](../scripts/k8s/issuer.sh)는 노드 자체에서 발급자를 조회하도록 설정합니다.

### HTTPS 리스너와 HTTP/2

외부 8443번 포트는 Gateway의 443번 포트에 연결합니다. 내부 8443번 포트로 들어오는 요청은 [전용 리스너](../gateway/config/routes/example-gateway.yml)가 처리합니다. [브라우저용 호스트와 데모 로그인 경로](oidc.md)를 확인하세요.

### HTTP/3와 QUIC

```sh
curl --noproxy '*' --http3-only --cacert .local/kind/ca.pem \
  --resolve httpbun.poc.localhost:8443:127.0.0.1 -fsS -o /dev/null \
  -w '%{http_version} %{http_code}\n' https://httpbun.poc.localhost:8443/get
```

정상이면 `3 200`이 출력됩니다. TCP 연결을 확인하려면 위 명령에서 `--http3-only`를 `--http2`로 바꿉니다. `curl -V` 출력에 `HTTP2`와 `HTTP3`가 모두 표시되는 클라이언트를 사용하세요.

## Toolbox

[Toolbox](toolbox.md)에서 포털 정책을 검사하고 실습 계정을 조회할 수 있습니다. **Toolbox의 서비스 계정에는 [클러스터 관리자 권한](../toolbox/config/access.yaml)이 있습니다.** 앱의 ServiceAccount와 로그인한 사용자에게는 권한을 따로 부여합니다. [Headlamp](oidc.md#headlamp에서-라우트-보기)에서는 Alice와 Bob이 클러스터 전반의 워크로드와 Pod 로그를 조회할 수 있습니다. 두 사람의 역할에는 Secret 조회 권한이 없습니다.

## Kubernetes API

[Flux](../flux/README.md)가 [RBAC](../k8s/README.md#접근-권한), [포털 CRD](../portal/config/crds/), [오류 정책 CRD](../gateway/config/crds/)와 [인프라 설정](../gateway/config/infrastructure/)을 적용합니다. [정책 검증](../bootstrap/sync_access.py)은 Toolbox에서 실행합니다. [앱의 인증 정보](../k8s/README.md#공유-키와-인증-정보)는 External Secrets Operator(ESO)와 Flux가 준비합니다. Kubernetes는 각 Pod에 필요한 서비스 계정 토큰을 마운트하고 갱신합니다. 테스트 Pod에는 컨트롤러 토큰을 마운트하지 않습니다.

```sh
./poc exec toolbox kubectl -n poc-gateway get gateway,httproute
./poc kubectl -n httpbun get endpointslice -l kubernetes.io/service-name=httpbun
./poc kubectl auth can-i create customresourcedefinitions --as=system:serviceaccount:toolbox:toolbox
```

실습용 Toolbox의 권한이 제대로 설정됐다면 마지막 명령이 `yes`를 출력합니다. `./poc kubectl`은 노드 관리 권한으로 실행하므로 앱 계정의 접근 범위를 검사할 때는 `--as`를 함께 지정합니다.

### 사내 앱의 라우트와 로그인 정책

경영 지표 앱의 이름과 표시 정보는 [Component](../portal/config/components.yaml) `reporting`에 정의합니다. [AccessPolicy](../portal/config/permissions.yaml) `reporting-signin`은 이 앱을 가리킵니다. [초기화 코드](../bootstrap/sync_access.py)는 클러스터에서 두 리소스를 읽어 [Keycloak 클라이언트](../bootstrap/tool_clients.py)와 [Gateway 설정](../bootstrap/tool_routes.py)을 함께 만듭니다.

```sh
./poc exec toolbox kubectl -n portal get \
  components.portal.syscall.io/reporting accesspolicies.portal.syscall.io/reporting-signin
./poc exec toolbox kubectl -n poc-gateway get \
  httproute/tool-reporting httproute/signed-out-reporting \
  securitypolicies.gateway.envoyproxy.io/tool-reporting \
  envoyextensionpolicies.gateway.envoyproxy.io/tool-pages
```

- 첫 번째 명령의 출력에 두 리소스가 보이지 않으면 [설정 출처](#리소스-변경)를 확인합니다.
- 두 번째 명령으로 조회한 `tool-reporting` 라우트의 호스트는 `reporting.poc.localhost`입니다. 라우트와 이름이 같은 SecurityPolicy는 경영 지표 앱의 OIDC 클라이언트 `reporting`을 사용합니다. VPN과 데이터 연구 앱에도 각각 별도의 라우트와 정책이 있습니다.
- `signed-out-reporting`은 같은 호스트의 `/signed-out`만 처리합니다. 로그아웃 직후 다시 인증을 요청하지 않도록 이 라우트에는 OIDC 정책을 연결하지 않습니다. HTTPRoute 하나에는 호스트를 16개까지만 등록할 수 있습니다. 로그아웃 라우트를 앱별로 나누면 앱이 늘어도 이 한도에 걸리지 않습니다.
- [공통 템플릿](../portal/config/tool-routes.yaml)의 `tool-pages`가 로그인 결과와 로그아웃 완료 화면을 표시합니다. 이 실습 화면에는 별도 앱 서버가 없습니다. 라우트가 있는데 접근이 거절되면 [도구별 로그인](oidc.md#업무-도구별-로그인-확인)을 점검합니다.

### 리소스 변경

**앱이나 신청 정책을 바꿀 때**는 [변경할 항목](workflows.md#어디를-바꿀까)과 설정 출처를 먼저 정합니다. 포털과 로그인 설정은 [초기화 스크립트](../init-local.sh)를 실행할 때 다시 만듭니다. 클러스터에서 서비스 목록이나 접근 정책, SCIM 연결을 편집해도 실행 중인 앱에 즉시 반영되지는 않습니다.

| 원본 | 로컬에서 포털에 반영하는 명령 | 반영 범위 |
| --- | --- | --- |
| 저장소 파일(기본) | `./start.sh backstage` | [서비스 목록](../portal/config/components.yaml), [권한 정책](../portal/config/permissions.yaml), [SCIM 연결](../portal/config/scim-connections.yaml)을 적용한 뒤 세 파일에 선언한 리소스만 클러스터에서 다시 읽습니다. |
| 클러스터 리소스 | `PORTAL_CATALOG_SOURCE=cluster ./start.sh backstage` | 파일 적용을 건너뛰고 `portal`의 `Component`, `AccessPolicy`, `ScimConnection`을 모두 읽습니다. 처음 시작할 때는 기본 방식으로 필요한 리소스를 먼저 등록하세요. |

파일에서 지운 리소스가 클러스터에는 남아 있을 수 있습니다. `cluster`로 전환하기 전에 아래 명령으로 목록을 조회해 파일과 대조하세요. 다음 실행에서도 클러스터의 리소스를 원본으로 쓰려면 `PORTAL_CATALOG_SOURCE=cluster`를 다시 지정합니다.

```sh
./poc exec toolbox kubectl -n portal get components.portal.syscall.io,accesspolicies.portal.syscall.io,scimconnections.portal.syscall.io
```

**정적 [Gateway 매니페스트](../gateway/config/)만 수정했다면** 사용 중인 서비스 묶음을 다시 실행합니다. 아래는 기본 게이트웨이의 라우트와 재시도 정책을 반영하는 예입니다.

```sh
./start.sh core
./poc kubectl -n poc-gateway get kustomizations gateway tool-routes
./poc exec toolbox kubectl -n poc-gateway get httproute
```

Flux는 `gateway`에서 정적 리소스를 관리하고 `tool-routes`에서는 승인한 앱의 라우트와 정책을 관리합니다. 이 두 묶음에서 뺀 리소스는 다음 동기화 때 삭제합니다.

[오류 페이지](gateway-errors.md)용 ConfigMap은 `gateway/mounts/errors.lua`에서 따로 만듭니다. 이 파일을 바꾸면 시작 스크립트로 다시 적용하거나 [재시작 없이 Lua를 갱신](gateway-errors.md#재시작-없이-lua-변경하기)할 수 있습니다. 매니페스트와 [현재 Envoy 설정](#호스트에서-관리-화면-보기)을 비교한 뒤 실제 URL도 호출해 보세요.

### PodMetrics

`limits`, `gateway-tests`와 `all`은 `origin-a`와 `origin-b`를 별도 Deployment로 배포합니다. 복제본은 각각 하나입니다. 모의 메트릭 서버는 시작할 때 집계 프록시의 CA와 허용 이름을 읽습니다. 표본을 요청받을 때마다 라벨로 현재 Pod의 이름과 UID를 조회하므로 Pod가 교체돼도 `./start.sh`를 다시 실행할 필요가 없습니다. 두 Deployment와 서버가 준비되면 Flux가 `APIService`를 등록합니다. [CPU 수집기](../loadshed/image/metrics.go)는 EndpointSlice, Pod와 PodMetrics를 대조합니다. 표본의 CPU 값은 [실험용](load-shedding.md#kubernetes-pod-cpu로-차단하기)입니다.

```sh
./poc kubectl get apiservice v1beta1.metrics.k8s.io
./poc kubectl -n mock-metrics get endpointslice -l kubernetes.io/service-name=shedding-origin
./poc exec toolbox kubectl get --raw /apis/metrics.k8s.io/v1beta1/namespaces/mock-metrics/pods
```

## 백업과 별도 프로젝트 복원

### 중지하고 백업하기

1. [복구 기준](adr/0010-recovery.md)에 따라 변경 작업을 중지합니다. 전체 구성이 정상일 때 저장소 커밋, 수정한 설정, 정책 원본을 기록합니다. `umask 077`을 적용합니다.
2. `./poc run bash scripts/portal-state.sh file > .local/before`로 디렉터리, 정책과 SCIM 연결 설정, 신청, 배정, SCIM 사용자와 그룹 상태를 항목별 해시로 기록합니다. 클러스터를 원본으로 썼다면 `file` 대신 `cluster`를 지정합니다.
3. `./stop.sh`로 노드를 중지합니다. 노드 컨테이너, 컨테이너에 연결된 Docker 또는 Podman 볼륨, 작업 디렉터리를 같은 시점으로 백업합니다. 가상 머신에서 실습한다면 머신 전체의 오프라인 스냅샷을 사용할 수 있습니다. kind의 PVC 파일이나 데이터베이스 덤프만 복사하면 클러스터의 인증 정보와 Secret이 빠집니다. 백업은 비밀 자료로 취급하세요.

### 새 프로젝트에서 검증하기

kind는 [저장소의 절대 경로로 노드 이름을 정합니다](../scripts/kind.sh). 원본과 네트워크가 분리된 환경에 전체 스냅샷을 복원하고 저장소 경로도 그대로 유지하세요. 다른 경로에서 실행하면 새 노드가 생깁니다. 백업 당시와 같은 설정으로 실행하되 외부 알림은 꺼 둡니다.

정책 원본이 `file`이면 아래 명령으로 상태를 비교합니다. `cluster`로 백업했다면 복원 환경을 시작할 때도 `PORTAL_CATALOG_SOURCE=cluster`를 지정하고 `portal-state.sh` 명령의 `file`을 `cluster`로 바꿉니다.

```sh
umask 077
./poc run bash scripts/portal-state.sh file > .local/after
diff -u .local/before .local/after
```

차이가 있으면 원본을 보존하고 해당 항목부터 확인합니다. 해시가 같아도 로그인과 조회가 되는지, 기존 신청 이력이 남았는지 직접 확인하세요. 마지막으로 [복구 시험](testing.md#재시작-후-복구)을 실행해 서비스가 재시작 후에도 응답하는지 점검합니다.

## 인증서와 키 갱신

[cert-manager](../cert-manager/config/values.yaml)의 SelfSigned Issuer가 용도별로 10년짜리 CA를 만듭니다. 두 CA의 개인 키는 `cert-manager` 네임스페이스에만 둡니다.

- [`poc-ca`](../cert-manager/config/ca.yaml)는 `*.poc.localhost`, 모의 메트릭 서버, [Mailpit SMTP 서버](../mailpit/config/certificate.yaml)에 90일짜리 인증서를 발급하고 만료 15일 전에 갱신합니다. 메트릭 API의 `caBundle`은 [CA 주입기](../mock-metrics/config/api.yaml)가 채웁니다.
- [Valkey](../valkey/config/certificate.yaml), [RabbitMQ](../rabbitmq/config/certificate.yaml), [OpenBao](../vault/config/certificate.yaml)의 서버 인증서도 `poc-ca`가 발급합니다. 이 세 인증서는 cert-manager의 기본 갱신 일정을 따릅니다. 다음 갱신 시각은 각 Certificate의 `status.renewalTime`에서 확인하세요.
- [Mailpit](../mailpit/config/deployment.yaml)은 시작할 때 `mailpit-tls` Secret에서 인증서와 개인 키를 읽습니다. 실행 중에 인증서가 갱신되면 `./poc kubectl -n mailpit rollout restart deployment/mailpit`으로 새 인증서를 적용하세요. 받은편지함은 Pod의 `/tmp`에 있으므로 재시작하면 비워집니다. SMTP 계정은 별도 Secret인 `smtp`에 남습니다.
- AD를 기동하면 [`ad-dc`](../ad/config/issuer.yaml)가 [`dc.directory.poc.test`](../ad/config/certificate.yaml)에 1년짜리 인증서를 발급하고 만료 30일 전에 갱신합니다. [Samba](../ad/mounts/dc-policy.conf)는 `ad/ad-dc-tls`에 있는 서버 인증서와 개인 키만 `/run/secrets/ldaps`에서 읽습니다. 서버 인증서가 갱신되면 `./poc kubectl -n ad rollout restart statefulset/ad`로 다시 읽게 하세요. LDAPS 636과 글로벌 카탈로그 3269에서 같은 인증서를 사용합니다.

```sh
./poc kubectl get clusterissuer poc-ca
./poc kubectl get certificates -A
./poc kubectl get clustertrustbundles
./poc kubectl -n poc-gateway get certificate gateway-https -o jsonpath='{.status.renewalTime}'
./poc exec toolbox poc-runtime gateway-cert | openssl x509 -noout -dates
```

[실행기](../scripts/k8s/engine.py)는 기동할 때 두 CA의 공개 인증서만 읽습니다. Flux가 `gateway`와 `ad-dc`라는 이름으로 `ClusterTrustBundle`을 게시합니다. 각 Pod는 `ca-trust` 볼륨으로 `/run/configmaps/trust/` 아래에 `gateway.pem`과 `ad-dc.pem` 중 필요한 파일만 마운트합니다. [SCIM UI](../scimsandbox/config/deployment-ui.yaml)의 초기화 컨테이너는 `gateway.pem`을 메모리 볼륨의 PKCS#12 신뢰 저장소로 변환합니다.

**CA를 교체할 때는** 해당 CA가 발급한 서버 인증서도 새로 발급하세요. `./stop.sh`에 이어 `./start.sh all`을 실행하면 실행기가 새 CA 번들을 게시합니다. Pod를 시작할 때 SCIM UI의 초기화 컨테이너가 새 CA 인증서로 PKCS#12 신뢰 저장소를 다시 만듭니다. 다른 앱도 이때 새 CA를 읽습니다. 새 클러스터에서 시작하거나 `poc-ca` 자체를 교체했을 때는 브라우저에도 [공개 CA를 다시 등록](setup.md#로컬-계정과-tls)하세요. 같은 CA로 서버 인증서만 갱신했다면 브라우저 설정은 그대로 둡니다.

EG 내부 인증서와 OIDC 쿠키용 HMAC 키는 [공식 차트의 certgen Job](../gateway/config/controller/values.yml)이 관리합니다. GatewayNamespace 모드의 Envoy는 EG의 서버 인증서를 검증하고 전용 ServiceAccount 토큰으로 xDS에 인증합니다. RLS와 EG 간 연결에는 mTLS를 사용합니다.

Gateway가 사용할 OIDC 클라이언트 비밀값과 테스트용 JWT 서명 키를 교체하려면 먼저 백업하고 다음 명령을 한 번만 실행하세요. [실행기](../scripts/k8s/engine.py)가 앱별 ExternalSecret에 갱신을 요청합니다. 새 값이 발급되면 Flux가 Gateway와 Vaultwarden에 각각 새 비밀값을 배포하고 Keycloak에도 클라이언트별로 같은 값을 배포합니다. OpenBao는 초기화 때 저장한 비밀값을 유지합니다. [공유 키](../k8s/README.md#공유-키와-인증-정보), TLS 인증서, AD와 PostgreSQL의 관리자 암호는 그대로 유지합니다.

```sh
./stop.sh
RENEW_POC_KEYS=1 ./start.sh all
```

## HTTPbun 접속

[HTTPbun 라우트](../gateway/config/routes/example-httpbun.yml)에서는 로그인하지 않아도 전달된 요청을 그대로 볼 수 있습니다. [Gateway 준비 상태](#gateway-준비-상태)를 확인한 뒤 `https://httpbun.poc.localhost:8443/get`의 JSON 응답에서 아래 헤더를 찾으세요.

| 헤더 | 기대하는 값 |
| --- | --- |
| `Host` | `httpbun.poc.localhost` |
| [`Forwarded`](https://www.rfc-editor.org/rfc/rfc7239) | `for`는 Envoy에 직접 연결한 피어의 IP, `proto`는 TLS 사용 여부, `host`는 라우트에서 변경하기 전의 호스트와 포트입니다. |
| `X-Forwarded-For` | 요청을 전달하는 과정에서 기록된 IP 목록입니다. VM이나 포트 포워딩을 거치면 사용자 기기의 실제 IP 대신 중간 주소가 나타날 수 있습니다. |

[ClientTrafficPolicy](../gateway/config/routes/example-gateway.yml)가 요청자가 보낸 `Forwarded`를 덮어씁니다. 예를 들어 IPv4 피어의 경우 헤더 값은 `for="192.0.2.10";proto=https;host="httpbun.poc.localhost:8443"`입니다. IPv6 피어의 주소는 `for="[2001:db8::10]"`처럼 대괄호로 감쌉니다. 로그인 후 전달되는 사용자·테넌트 헤더는 [OIDC 실험](oidc.md)에서 따로 확인합니다.

### HTTPbun 동시 요청 제한

**같은 Envoy 인스턴스에서 HTTPbun을 쓰는 모든 경로가 동시 요청 한도 64개를 공유합니다.** [`mergeBackends: {}`](../gateway/config/infrastructure/system.yml)가 직접 호출과 앱의 `/ingest`, `/profile`, `/quota`, 정적 경로를 `service/httpbun/httpbun/80/http` 클러스터 하나로 묶습니다. 직접 호출 64개를 동시에 처리하고 있으면 로그인에 성공한 앱 요청도 503을 받을 수 있습니다.

[HTTPbun에 적용한 BackendTrafficPolicy](../httpbun/config/traffic-policy.yaml)의 `circuitBreaker`에는 처리 중인 요청과 대기 중인 요청, 재시도에 각각 상한이 있습니다.

| 설정 | 상한 | 의미 |
| --- | ---: | --- |
| `maxParallelRequests` | 64 | 업스트림에서 처리 중인 요청 |
| `maxPendingRequests` | 64 | 업스트림 연결을 기다리는 요청 |
| `maxParallelRetries` | 2 | 동시에 진행하는 재시도 |

동시에 처리할 수 있는 작업 수를 제한하는 [Bulkhead](https://system-pattern-atlas.turastory.com/patterns/bulkhead) 방식입니다. 요청 하나가 끝나면 바로 다음 요청을 받을 수 있습니다. [Circuit Breaker](https://system-pattern-atlas.turastory.com/patterns/circuit-breaker)는 차단을 해제하는 조건이 다릅니다. 실패율이 임계값을 넘으면 일정 시간이 지난 뒤 복구 여부를 확인합니다. [Envoy의 세부 설정](https://www.envoyproxy.io/docs/envoy/latest/intro/arch_overview/upstream/circuit_breaking)을 참고하세요.

Envoy Gateway 1.10.1은 [라우트에 DNS나 연결 설정이 있으면 병합 대상에서 제외](https://github.com/envoyproxy/gateway/blob/v1.10.1/internal/gatewayapi/backendtrafficpolicy.go#L88-L144)합니다. `Service`를 가리키는 `targetRefs`에는 네임스페이스를 지정할 수 없습니다. 공유 연결 풀과 동시 요청 한도를 설정하는 정책 하나를 `Service/httpbun`과 같은 `httpbun` 네임스페이스에 둡니다. 라우트별 정책은 `mergeType: StrategicMerge`로 설정해 [직접 호출의 재시도](../gateway/config/routes/example-httpbun.yml)와 [앱의 테넌트별 한도](../gateway/config/limits/kubernetes-fixed-quota.yml)를 구분합니다.

아래 실험은 **전용 로컬 환경에서만** 실행하세요. `/delay/1`을 동시에 호출해 한도를 채우므로 실험 중 같은 HTTPbun을 쓰는 요청이 잠시 실패할 수 있습니다. 요청이 얼마나 겹치는지에 따라 503 응답 건수는 달라집니다. 마지막 `/get` 요청이 200으로 돌아오는지 확인하세요.

```sh
seq 96 | xargs -P 96 -n 1 sh -c '
  curl -sS --noproxy "*" --cacert .local/kind/ca.pem -o /dev/null -w "%{http_code}\n" \
    https://httpbun.poc.localhost:8443/delay/1
' | sort | uniq -c
curl -sS --noproxy '*' --cacert .local/kind/ca.pem -o /dev/null -w '%{http_code}\n' \
  https://httpbun.poc.localhost:8443/get
```

[로그인 통합 테스트](../tests/verify_login.py)는 `upstream_rq_active`가 64에 도달할 때까지 기다립니다. 이때 같은 세션으로 `/ingest`와 `/profile`에 요청을 보내 두 응답이 모두 503(`UO`)인지 검사합니다. 지연 요청이 끝난 뒤에는 두 경로가 다시 200으로 응답하는지 확인합니다. [k6 실험 결과](robots.md)에서 동시 요청 수에 따른 처리량과 503 비율을 볼 수 있습니다.

## Valkey 영속화

`./start.sh limits`를 실행하면 Valkey와 모의 메트릭 서버, 요청 제한 서비스(RLS)가 시작됩니다. Envoy Gateway가 [설정 파일](../gateway/config/controller/values-limits.yml)과 `rateLimitDeployment` 설정에 따라 RLS의 Deployment와 Service를 관리합니다.

| 응답 | 해석 |
| --- | --- |
| 429 | RLS가 요청을 정상적으로 검사한 뒤 한도를 초과했다고 판정했습니다. [공유 IP 한도](oidc.md#공유-ip-한도)와 [정적 경로 한도](oidc.md#공개-정적-경로)를 확인하세요. |
| 503 | RLS에 연결할 수 없거나 Valkey가 카운터 증가를 거절하면 `failClosed: true`와 `status_on_error` 설정에 따라 이 응답이 나올 수 있습니다. HTTPbun의 동시 요청 한도를 초과해도 503이 반환되므로 [로그의 상세 사유](gateway-errors.md)를 대조하세요. |

[Valkey 9.2.2](../valkey/config/values.yaml)는 [`valkey-data` PVC](../valkey/config/storage.yaml)를 `/data`에 마운트해 AOF와 RDB를 저장합니다. AOF는 매초 디스크에 동기화합니다. 마지막 저장 후 60초가 지나고 그동안 키가 하나 이상 바뀌었으면 RDB 스냅샷을 만듭니다. 컨테이너를 다시 만들어도 저장된 카운터의 원래 만료 시각은 유지됩니다.

백그라운드 저장과 전체 복제 동기화에는 [forkless 모드](https://valkey.io/topics/forkless/)를 우선 사용합니다. 실행 환경이 forkless 모드를 지원하지 않거나 AOF를 재작성할 때는 `fork()`를 쓸 수 있습니다. Valkey의 `maxmemory`는 32 MiB입니다. AOF 버퍼와 메모리 단편화 때문에 실제 메모리 사용량은 설정값보다 클 수 있습니다. `noeviction`을 설정했으므로 공간이 부족해도 만료 전 카운터를 밀어내지 않습니다.

```sh
./poc exec toolbox poc-runtime valkey-default PING
./poc exec toolbox poc-runtime valkey-admin CONFIG GET maxmemory maxmemory-policy
./poc exec toolbox poc-runtime valkey-admin CONFIG GET 'forkless-*' save appendonly appendfsync dir
./poc exec toolbox poc-runtime valkey-admin INFO persistence
sh test/valkey-acl.sh
```

[공식 차트의 `auth.aclUsers`](../valkey/config/values.yaml)에 명령과 키 범위를 지정합니다. [ESO](../external-secrets/config/generators.yaml)가 계정별 암호를 발급하면 Flux가 [`poc-gateway/valkey-users`](../valkey/config/credentials.yaml)에 넣습니다. 차트는 `auth.usersExistingSecret`으로 이 Secret을 참조합니다. 초기화 컨테이너는 메모리 볼륨에 ACL을 만들고 암호 해시를 기록합니다.

인증 없이 `PING`을 보내면 Valkey가 `NOAUTH`를 반환합니다. 차트는 상태 검사에 `PING`만 허용한 `default` 계정을 사용합니다. [RLS용 Secret](../gateway/config/credentials.yaml)에는 `poc:rls:*`를 쓰는 `rls`와 `poc:quota:*`를 쓰는 `quota`의 암호만 전달합니다. 장애 실험용 `fault`는 `CLIENT PAUSE`만 실행할 수 있고 `admin`은 모든 명령을 쓸 수 있습니다. [ACL 테스트](../test/valkey-acl.sh)로 권한을 확인하세요.

RLS는 `envoy-gateway.envoygateway-system.svc.cluster.local:18001`에서 mTLS로 설정을 받으며 서버 이름을 `envoy-gateway`로 검증합니다. Envoy는 `envoy-ratelimit` Service의 EndpointSlice를 통해 RLS의 gRPC 포트 8081로 접속합니다. [진단용 `rls` Service](../loadshed/config/service.yaml)는 80번 포트로 받은 요청을 컨테이너의 6070번 포트에 전달합니다. RLS는 Valkey의 서버 인증서를 검증하고 계정별 암호로 로그인합니다.

## Aspire 대시보드

기본 포털에는 Aspire가 포함되지 않습니다. 요청을 보내기 전에 `./start.sh dashboards`로 대시보드를 시작하세요. 포털과 함께 시작할 때는 `./start.sh all`을 실행합니다.

[Aspire](https://aspire.poc.localhost:8443/)를 열고 Keycloak에서 Alice로 로그인합니다. 그러면 Aspire가 `aspire-dashboard` 클라이언트로 인증 코드를 교환하고 자체 세션 쿠키를 발급합니다. Aspire와 [앱 로그인](oidc.md)은 Keycloak의 SSO 세션을 공유합니다.

1. [HTTPbun의 robots.txt](https://httpbun.poc.localhost:8443/robots.txt)를 한 번 엽니다.
2. 대시보드에서 `envoy`를 선택하고 **Structured logs**에서 `GET /robots.txt`를 찾습니다.
3. **Traces**에서 요청과 업스트림 호출을 펼칩니다. 다음 전송 주기가 지나면 **Metrics**에서 카운터를 확인하세요.

**Aspire 데이터는 메모리에만 저장되므로 컨테이너를 재시작하면 사라집니다.** 접근 로그에는 쿼리 문자열이 남지 않지만 트레이스에는 Blazor 연결 토큰 등 민감한 값이 들어갈 수 있습니다. 조회한 URL과 화면을 공유할 때 주의하세요.

### 한 요청의 로그 읽기

| 필드 | 읽는 방법 |
| --- | --- |
| `envoy.request.id` | 접근 로그 본문 끝에 있는 요청 ID와 같은 값입니다. 응답에 `X-Request-ID` 헤더가 없어도 요청 ID로 로그를 검색할 수 있습니다. |
| `server.port` · `network.local.port` | 예시에서는 URL에 8443번 포트를 지정했지만 Envoy는 실제로 443번 포트에서 연결을 받았습니다. |
| `url.path` | 쿼리를 제외한 경로입니다. `Location`과 `Content-Location`도 로그에 기록할 때는 첫 `?`나 `#` 뒤의 내용을 제거합니다. 실제 응답 헤더는 그대로입니다. |
| `error.type` | 4xx·5xx 응답에만 기록됩니다. 라우트가 없으면 `route_not_found`, 한도를 초과하면 `request_rate_limited`입니다. 값이 `via_upstream`이면 `http.response.status_code`도 확인하세요. |

[EnvoyPatchPolicy](../gateway/config/routes/example-gateway.yml)의 `custom_tags`에서는 값이 빈 속성을 생략합니다. 원래 요청의 `Forwarded`와 `X-Forwarded-For`도 기록하지만 사용자가 값을 지정할 수 있으므로 신원 확인에는 쓰지 않습니다. 먼저 `earlyRequestHeaders`에서 기존 임시 헤더를 지우고 원본 값을 임시 헤더에 복사합니다. 이어서 `header_to_metadata`가 복사한 값을 메타데이터에 저장하고 임시 헤더를 제거합니다. Envoy 1.40.2는 8 KiB 이상의 값을 생략합니다.

| 접두사 | 기록하는 헤더 |
| --- | --- |
| `http.request.header.` | `x-client-request-id`, `content-type`, `accept`, `accept-language`, `sec-fetch-mode`, `sec-fetch-user`, `sec-fetch-site`, `origin` |
| `http.request.header.` | `idempotency-key`, `cache-control`, `via`, `upgrade`, `range`, `repr-digest`, `content-digest`, `forwarded`, `x-forwarded-for` |
| `http.request.header.` | `if-match`, `if-none-match`, `if-modified-since`, `if-unmodified-since` |
| `http.response.header.` | `x-request-id`, `content-type`, `location`, `content-location`, `cache-control`, `etag`, `via`, `upgrade`, `www-authenticate`, `content-disposition`, `content-range`, `server-timing` |

[EnvoyProxy](../gateway/config/infrastructure/system.yml)에서는 `format.type`을 생략해 `text`는 OTLP 본문으로, `json`은 로그 속성으로 전송합니다. 상태 코드와 본문 크기, 포트를 `%TYPED_CEL(...)%`로 계산해도 [Envoy의 OTLP 포매터](https://github.com/envoyproxy/envoy/blob/v1.40.2/source/extensions/access_loggers/open_telemetry/substitution_formatter.cc#L85-L99)는 수치를 문자열로 전송합니다. 수치를 집계하기 전에 정수로 변환하세요.

### 로그나 메트릭이 보이지 않을 때

[Aspire UI 경로](../gateway/config/observability/aspire.yml)는 `observability` 네임스페이스의 `aspire` Service의 80번 포트로 연결됩니다. Envoy는 [OTLP Backend](../aspire/config/otlp.yaml)를 통해 로그·트레이스·메트릭을 Collector로 보냅니다. Knative Serving과 Eventing은 메트릭과 트레이스를 같은 Collector로 보냅니다.

[`otel-collector` Helm 릴리스](../otel-collector/config/values.yaml)는 Deployment 모드에서 gRPC 4317번과 HTTP 4318번으로 OTLP를 수신합니다. [`k8s_attributes` 프로세서](../otel-collector/config/values.yaml)는 연결의 출발지 IP를 Kubernetes API의 Pod IP와 대조하여 Pod 이름·UID, 네임스페이스, 노드와 워크로드 정보를 붙입니다. Collector는 세 신호를 배치로 묶어 `aspire-otlp.observability.svc.cluster.local:4317`로 내보냅니다.

Envoy의 `GET`·`HEAD` 중 CSS, 자바스크립트, 이미지, 글꼴 등 [필터에 등록한 확장자](../otel-collector/config/values.yaml)로 끝나는 경로가 200이나 304를 반환하면 Collector가 접근 로그를 버립니다. 실패한 요청의 로그와 트레이스, 메트릭은 이 필터의 영향을 받지 않습니다. 위의 `/robots.txt`는 필터를 통과합니다.

[관측용 NetworkPolicy](../otel-collector/config/network-policy.yaml)는 송신 워크로드에서 Collector로, Collector에서 Aspire로 가는 접속을 허용합니다. 네트워크 정책을 적용하는 CNI가 이 제한을 강제합니다.

- 앱의 컨테이너 로그는 `./poc kubectl logs`로 확인합니다. 프록시 프로세스는 `./poc kubectl -n poc-gateway logs deploy/envoy -c envoy`로, 컨트롤러는 `./poc kubectl -n envoygateway-system logs deploy/envoy-gateway`로 조회합니다. Aspire의 자체 사용 통계는 `ASPIRE_DASHBOARD_TELEMETRY_OPTOUT=true`로 끕니다.
- Envoy의 각 워커는 접근 로그를 최대 64 KiB까지, 트레이스를 최대 64개 스팬까지 모아서 보냅니다. 남은 데이터는 1초마다 전송합니다. 트레이스 샘플링 비율은 100%입니다. 전송이 밀리면 [부하 실험](robots.md)에서처럼 일부 데이터가 누락될 수 있습니다.
- Envoy는 시작할 때 메트릭 전송 설정을 읽습니다. 이 설정을 바꿨다면 리소스를 다시 적용하고 `./poc kubectl -n poc-gateway rollout restart deploy/envoy`를 실행한 뒤 준비 상태를 확인합니다.

## 호스트에서 관리 화면 보기

[Envoy Gateway](http://127.0.0.1:19000/)에서는 설정을 처리하는 컨트롤러의 상태를, [Envoy admin](http://127.0.0.1:19001/)에서는 실제 프록시에 적용된 설정을 볼 수 있습니다. 호스트에 `jq`가 있다면 아래 명령으로 HTTP·HTTPS 라우트에 각각 `*` 가상 호스트가 있는지 확인하세요. 둘 다 있으면 `true`가 출력되고 종료 코드는 0입니다.

```sh
curl --noproxy '*' -fsS 'http://127.0.0.1:19001/config_dump?resource=dynamic_route_configs' |
  jq -e '[.configs[].route_config | select(any(.virtual_hosts[].domains[]; . == "*")) | .name]
         | contains(["http-80", "poc-gateway/example/https"])'
```

[EnvoyProxy](../gateway/config/infrastructure/system.yml)의 `useListenerPortAsContainerPort`로 리스너와 컨테이너의 포트를 맞춥니다. [EnvoyPatchPolicy](../gateway/config/routes/example-gateway.yml)는 `http-80`, `tcp-80`, `tcp-443`, `udp-443` 같은 이름에 의존합니다. 프록시 버전이나 배포 방식을 바꾸면 이 이름과 패치 적용 여부를 다시 확인하세요.

배포 전에 [`egctl x translate`로 xDS 변환 결과](https://github.com/envoyproxy/gateway/blob/v1.10.1/site/content/en/v1.10/tasks/extensibility/envoy-patch-policy.md#L630-L637)를 볼 수 있습니다. 라우팅만 따로 시험하려면 [`router_check_tool`](https://github.com/envoyproxy/envoy/blob/v1.40.2/docs/root/configuration/operations/tools/router_check.rst#L33-L46)에 `RouteConfiguration`과 경로·메서드·호스트를 담은 테스트 YAML을 전달합니다. 실행 후에는 [관리 API](https://github.com/envoyproxy/envoy/blob/v1.40.2/docs/root/start/quick-start/admin.rst#L95-L112)로 조회한 설정과 실제 요청 결과를 대조하세요.

## 컨테이너 메모리

`docker stats --no-stream` 또는 `podman stats --no-stream`으로 kind 노드의 메모리 사용량을 확인합니다. `./poc kubectl get pods -A`에서 재시작이 잦은 Pod는 `kubectl describe`의 `Last State`와 `OOMKilled` 여부를 확인하세요. 부하 실험용 PodMetrics는 실제 메모리 사용량을 보여 주지 않습니다.

## 게이트웨이 통합 테스트

`./start.sh gateway-tests` 또는 `./start.sh all`이 끝나면 `./poc test`를 실행합니다. [검사 항목](gateway.md#자동-검증과-종료)에 따라 호스트와 `tests` Pod, Toolbox에서 테스트를 나눠 실행합니다.
