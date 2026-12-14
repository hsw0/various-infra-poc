# Kubernetes로 옮길 때

Codex Cloud에서는 Compose가 컨테이너를 실행하고 kcp는 Kubernetes API와 워크스페이스를 제공한다. kcp에는 kubelet이 없으므로 Pod를 등록해도 프로세스가 실행되지 않는다. 이 문서는 실제 Kubernetes로 옮길 때 유지할 부분과 교체할 부분을 구분한다. 현재 실행과 테스트 대상은 Compose다.

## 이미지 선택

| 구성 요소 | Kubernetes로 옮길 때 |
| --- | --- |
| [Gateway](../gateway/Dockerfile) | 로컬에서는 Host infrastructure provider가 Envoy를 직접 실행하도록 한 이미지에 묶었다. 클러스터에서는 Envoy Gateway의 Kubernetes infrastructure provider와 공식 Envoy 이미지를 사용한다. 로컬 Gateway 이미지는 배포하지 않는다. |
| kcp | Kubernetes API 서버가 있으므로 kcp와 워크스페이스 준비 단계는 제외한다. |
| [Keycloak](../keycloak/Dockerfile) | 확장 설치와 `kc.sh build` 최적화가 필요하면 커스텀 이미지를 유지한다. realm과 클라이언트 설정은 별도로 적용한다. |
| [Grouper](../grouper/Dockerfile) | UI와 WS용 최적화 이미지를 빌드한다. 조직·권한·워크플로 초기화 코드는 이미지 릴리스와 독립적으로 바꿀 수 있게 Job에 마운트한다. |
| [Backstage](../backstage/Dockerfile) | 플러그인과 프런트엔드를 함께 빌드하는 커스텀 이미지를 사용할 수 있다. 실행 환경별 설정과 데모 사용자는 배포할 때 주입한다. |
| Valkey | 표준 이미지를 쓰고 Operator 또는 Helm 차트로 관리한다. RLS의 주소와 연결 설정은 배포 환경에 맞춘다. |
| PostgreSQL | 표준 이미지를 사용한다. 서비스별 역할·DB 준비 SQL은 별도 작업으로 실행한다. |

## 라우팅과 이름 해석

- [HTTPRoute](../config/resource/)의 호스트, 경로, 로그인 콜백과 헤더 정책을 유지한다. Envoy Gateway와 Gateway API의 버전 및 실험용 CRD는 [공통 실행 환경](poc-infra.md#kcp-워크스페이스)을 참고한다.
- Compose의 `<서비스>.poc.svc.cluster.local` 별칭은 `poc` 네임스페이스의 Service에 해당한다. 워크로드를 옮긴 뒤에는 주소를 직접 지정한 Backend와 ExternalName을 가능한 한 Service의 `backendRefs`와 포트로 바꾼다. Pod IP를 매니페스트에 기록하지 않는다.
- 브라우저와 클러스터 내부의 Keycloak 발급자 주소는 같아야 한다. 현재는 호스트의 8443을 공개 리스너 443에 연결하고 내부 DNS에서는 동일한 호스트의 8443을 별도 내부 리스너에 연결한다. 실제 클러스터에서는 외부 DNS와 내부 DNS, Service, 인증서 SAN 및 리다이렉트 URI를 함께 설정한다. Mock IdP의 토큰 교환과 JWKS 경로는 Keycloak에서만 접근하도록 내부 리스너와 NetworkPolicy로 제한한다.
- Envoy Gateway의 Kubernetes 배포에서는 Host provider, 로컬 바이너리 경로, 리스너 이름에 의존하는 [EnvoyPatchPolicy](../config/resource/rls-patch.yaml)를 다시 검토한다. [오류 처리 확장](gateway-errors.md)의 Unix 소켓은 같은 Pod에서 공유하거나 별도 서비스의 인증된 gRPC 연결로 대체한다.
- kcp의 `root:gateway`용 OIDC와 RBAC는 해당 워크스페이스 전용이다. 클러스터 인증과 권한은 별도로 설정한다. 공개 데모 로그인과 Alice의 관리자 권한은 운영 클러스터에 배포하지 않는다.

## 워크로드와 초기화

Compose에서는 모든 서비스가 하나의 내부망에서 서비스 이름으로 통신한다. Kubernetes에서는 기본 Pod 간 통신과 Service DNS를 가정한다. 현재 공유하는 내부망 자체에는 워크로드별 접근 제한이 없다. 서비스가 프록시에서 인증한 사용자 정보를 신뢰한다면 이식할 때 NetworkPolicy로 수신 경로를 제한한다. 외부 통신이 필요한 relay와 테스트 환경의 관리 포트 공개는 클러스터의 egress 정책과 포트 포워딩 등으로 따로 설정한다.

| 현재 구성 | 옮길 대상과 확인 사항 |
| --- | --- |
| [Toolbox](toolbox.md) | 대화형 도구용 Pod. SSH 호스트 키와 도메인 가입 정보는 인스턴스별로 보관한다. 초기화 성공 여부로 SSH 준비 상태를 판정하지 않는다. |
| [kcp 초기화](../bootstrap/kcp.sh) | 클러스터에 설치된 CRD와 컨트롤러를 먼저 확인하고 매니페스트를 적용한다. kcp 생성, 로컬 관리자 kubeconfig 복사, 고정 토큰 발급은 클러스터의 ServiceAccount와 RBAC로 교체한다. |
| [디렉터리 초기화](../bootstrap/directory.py) | Toolbox 이미지에 코드와 명단을 읽기 전용으로 마운트한 Job에서 `python -m bootstrap.directory`를 실행한다. DC가 LDAPS로 응답하고 CA가 준비된 뒤 실행한다. DC 내부 키 자료가 필요한 [keytab 내보내기](../ad/mounts/service-access.sh)는 DC 쪽에 남긴다. |
| [Keycloak](../keycloak/mounts/reconcile.sh) | DB와 AD, 메일 서비스가 준비되면 Keycloak을 시작한다. 관리 API가 준비된 뒤 별도 Job에서 realm 설정을 적용한다. |
| [Grouper](../grouper/mounts/scripts/bootstrap.gsh)와 [예제 데이터](../grouper/mounts/scripts/seed.gsh) | DB와 디렉터리가 준비된 뒤 같은 버전의 Grouper 이미지로 GSH를 순서대로 실행한다. 동시 실행을 막고 실패한 Job을 다시 실행한다. |
| [RLS](../loadshed/)와 Valkey | 요청 제한이 필요한 구성에서만 시작한다. 실제 Pod의 메트릭과 EndpointSlice를 사용하면 테스트용 mock-metrics와 고정 Pod 정보는 제거한다. |

[시작 스크립트](../start.sh)는 로컬에서 이 순서를 조정한다. 클러스터에서는 각 Job이 필요한 서비스의 준비 상태를 확인한다. Pod가 재시작될 때마다 사용자나 결재 데이터를 다시 등록하지 않는다.

서비스별 설정과 작은 스크립트는 ConfigMap, 암호와 개인 키는 Secret, AD·DB 등 지속 데이터는 PVC에 둔다. 공개 CA 번들은 ConfigMap으로 배포할 수 있다. 여러 서비스가 같은 Compose 볼륨을 공유하는 경로는 필요한 파일만 서비스별로 나눠 마운트한다. 키와 인증서를 갱신할 때는 발급자와 신뢰 저장소가 일치하도록 소비자의 재시작 순서를 정한다.
