---
name: codex-cloud
description: Codex Cloud에서 IT 스타트업 인프라 스타터킷을 단일 노드 k3s로 빌드하고 실행하며 점검한다. BuildKit과 containerd가 fuse-overlayfs 저장소를 공유하는 방식, 직원 포털과 Gateway를 실행하는 절차, 실습 데이터를 보존하는 방법을 다룬다.
---

# Codex Cloud에서 스타터킷 실행하기

저장소 루트에서 [실행기](../../../poc)를 사용한다. 앱과 정책은 노드 하나에 함께 배포한다. 기본 설정에서는 [이미지 잠금 파일](../../../k8s/images.lock.json)에 기록된 다이제스트로 GHCR에서 이미지를 받는다. 호스트나 노드에서 앱을 빌드할 필요가 없다. 호스트의 rootless Docker는 노드 컨테이너와 루프백 포트를 관리한다.

## 시작 전 확인

기본 실행 환경은 로컬 PC용 kind다. Codex Cloud에서는 먼저 아래 환경 변수를 설정한다. 도구를 호출할 때마다 새 셸을 쓰면 각 명령 앞에 `POC_PROVIDER=codex-cloud`를 붙인다.

```bash
export POC_PROVIDER=codex-cloud
git status -sb
bash .agents/skills/codex-cloud/scripts/probe.sh
```

Linux x86-64, UID 1000, rootless Docker와 `/dev/fuse`가 필요하다. 호스트에 kubeconfig나 kubectl을 설치할 필요는 없다. 배포 전에 [Kubernetes 매니페스트와 Helm values](../../../k8s/README.md)를 확인한다. 처음 실행할 때 지정된 버전의 Helm과 공식 차트를 내려받는다.

**Cloud 노드를 시작하기 전에** `test -c /dev/fuse`로 현재 셸에서 장치가 보이는지 확인한다. 샌드박스에서 장치가 보이지 않을 때는 [FUSE 점검 절차](references/infra-troubleshooting.md#fuse)에 따라 호스트와 셸을 구분해 확인한다. kind에서만 발생한 cgroup 위임 오류는 k3s의 실행 조건과 별개다.

노드 이름과 데이터 볼륨은 체크아웃의 절대 경로에 따라 정해진다. 다른 세션이 포트를 사용 중인지 확인한다. 같은 경로에서 다시 실행하면 이름이 `-k3s-data-v5`로 끝나는 볼륨을 재사용한다. 로컬 프로비저너가 이 볼륨 안에 PVC 데이터를 보관한다. 이전 형식의 볼륨은 자동으로 옮기지 않으며 새 CA가 필요하다. 암호와 토큰, 관리자 설정, 전체 빌드 로그는 채팅이나 Git에 올리지 않는다.

## 기동과 검증

| 목적 | 명령 |
| --- | --- |
| 라우트와 오류 정책 | `./poc up core` |
| 알림 없이 Grouper와 SCIM 점검 | `./poc up scim` |
| 직원 포털 | `./poc up backstage` |
| 게이트웨이 로그인과 요청 한도 | `./poc up gateway-tests` |
| 통합 환경 전체 | `./poc up all` |
| 통합 검사 | `./poc test` |
| Actions 이미지 갱신 | `./poc images <실행-ID>` 후 `git diff -- k8s/images.lock.json` |
| 소스 수정 후 노드에서 직접 빌드 | `POC_IMAGES=local ./poc up all` |
| 로컬 빌드 결과 재사용 | `POC_PREBUILT=1 ./poc up all` |

자원이 부족하면 검사할 묶음만 시작한다. 먼저 `./poc up gateway-tests`와 `./poc test`로 Gateway를 확인한다. 이후 Grouper와 SCIM을 점검하려면 `./poc stop limits`와 `./poc stop dashboards`로 앞선 검사에만 쓰인 서비스를 멈추고 `./poc up scim`을 실행한다. 다른 묶음을 시작해도 기존 서비스가 자동으로 멈추지는 않는다.

`./poc test`를 실행하기 전에 `all` 또는 `gateway-tests`를 시작한다. [검증 스크립트](scripts/verify.sh)는 HTTP/2·HTTP/3 지원을 먼저 확인하고 기동과 통합 검사 로그를 로컬에 남긴다. 브라우저 검사는 [테스트 패키지](../../../docs/testing.md#브라우저)를 준비하고 `./poc run node test/backstage-smoke.ts alice`로 실행한다. 실습 계정은 외부에 노출하지 않는다.

```bash
./poc kubectl get pods -A
./poc kubectl get httproutes -A
./poc exec toolbox poc-runtime verify-issuers
./poc storage
```

실습 환경에서는 Toolbox의 서비스 계정에 `cluster-admin` 권한을 준다. 다른 클러스터에서 이 바인딩을 사용하지 않는다. `./poc kubectl`은 이 체크아웃의 노드에서 관리자 권한으로 명령을 실행한다. `./poc run`은 같은 체크아웃의 설정을 읽어 호스트에서 테스트를 실행한다.

## 공간과 상태

기본 설정에서는 BuildKit을 설치하지 않는다. 로컬에서 빌드하면 BuildKit이 중간 결과를 캐시에 남긴다. `./poc build eg-extension`과 같이 바뀐 이미지만 다시 빌드할 수 있다. `POC_COMPACT_BUILD=1`은 각 이미지 등록 후 해당 노드의 기존 BuildKit 캐시 전체를 정리한다. 다시 빌드하는 데 시간이 들므로 실습 환경을 새로 만들 때나 캐시 정리를 허용한 경우에만 사용한다.

`./poc stop extras`로 부가 앱을 멈춰도 이미 설치한 RabbitMQ와 Knative 컨트롤러는 계속 실행된다. 노드를 완전히 멈추려면 `./poc down`을 실행한다. 이때 PostgreSQL과 AD 데이터, 키, 노드 상태가 든 볼륨은 남는다. 디스크 공간을 확보하려고 이 볼륨을 삭제하지 않는다.

[실행 구조](../../../docs/codex-cloud-k3s.md) · [기동 문제 해결](references/infra-troubleshooting.md) · [실행 환경 비교](references/alternatives.md) · [Gateway 예제](examples/envoy-gateway/README.md)
