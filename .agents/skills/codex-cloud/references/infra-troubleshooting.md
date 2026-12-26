# 실습 노드의 기동 문제 해결

## 실행 환경

- [점검 스크립트](../scripts/probe.sh)로 UID, 아키텍처, FUSE, 디스크, 메모리와 사용 중인 포트를 확인한다. 다른 체크아웃의 노드나 볼륨을 임의로 중지하거나 지우지 않는다.
- `./poc kubectl get nodes`에 실패하면 노드 컨테이너의 상태를 확인한다. 로그에 인증 정보가 남을 수 있으므로 필요한 오류만 살핀다. 노드 IP가 바뀌면 kube-proxy가 종료될 수 있다. 컨테이너가 멈추고 로그에 `NodeIPs changed for the node`가 남으면 실행기가 컨테이너를 한 번 다시 시작한다.
- 노드가 멈춘 상태에서는 `./poc down` 후 필요한 묶음을 기동한다. 기본 기동은 다이제스트가 같은 이미지를 재사용한다. `POC_PREBUILT=1`은 노드에서 직접 빌드한 이미지가 있을 때만 사용한다.

## FUSE

Codex Cloud 셸과 노드 컨테이너는 서로 다른 `/dev`를 볼 수 있다. `probe.sh`는 현재 셸에서 장치를 확인한다. 이 체크아웃의 노드가 실행 중이면 노드 안의 장치와 `fuse-overlayfs` 상태도 표시한다.

1. 현재 셸에서 장치가 보이지 않고 샌드박스 밖 실행을 요청할 수 있는 환경이면 아래 인자로 `exec_command`를 호출해 호스트에 장치가 있는지 확인한다.

   ```json
   {
     "cmd": "test -c /dev/fuse && ls -l /dev/fuse",
     "sandbox_permissions": "require_escalated",
     "justification": "셸 샌드박스 밖에서 호스트의 FUSE 장치를 확인합니다."
   }
   ```

2. 호스트에 장치가 있으면 `POC_PROVIDER=codex-cloud`를 붙인 원래 기동 명령을 같은 실행 옵션으로 재시도한다. 실행기가 Docker를 호출하기 전에 현재 셸의 장치를 검사한다. 이전에 기동한 노드가 있으면 같은 노드와 볼륨을 재사용한다.
3. 기동 뒤 `POC_PROVIDER=codex-cloud ./poc kubectl get nodes`에서 `Ready`를 확인한다. 필요하면 `probe.sh`에서 노드의 `/dev/fuse`와 `fuse-overlayfs` 상태를 대조한다. rootless Docker의 `CgroupDriver=none`과 kind의 `Delegate=yes` 오류는 각각 기록하고 Cloud용 k3s 경로를 먼저 확인한다.
4. 호스트에서도 장치가 보이지 않거나 실행 승인이 막히면 실제로 관찰한 오류를 알린다. 실행 중인 노드의 Kubernetes 조회와 상태 검증은 계속할 수 있다. 기존 노드와 데이터 볼륨은 유지한다.

## 이미지와 설정

- 여러 레이어를 포함한 빌드 단계 전체를 `RUN --mount=type=bind,from=...`으로 마운트하면 FUSE 스냅샷을 쓰더라도 BuildKit이 커널에 `overlay` 마운트를 요청할 수 있다. `mount overlay ... No such device` 오류가 나면 [Grouper 예제](../../../../grouper/image/Dockerfile)처럼 필요한 파일만 `COPY --from`으로 가져오거나 마운트할 하위 경로를 지정한다.
- `./poc storage`에서 containerd의 콘텐츠, 스냅샷과 앱 데이터를 구분한다. `ErrImageNeverPull`이면 로컬 이미지의 태그를 확인하고 해당 이미지를 다시 빌드한다. 외부 이미지는 다이제스트로 고정한다.
- 빌드에서 인증서 오류가 발생하면 [CA와 프록시 설정](../../../../docs/codex-cloud-k3s.md#회사-프록시-뒤에서-이미지-빌드)을 확인한다. CA 번들에는 공개 인증서만 넣는다.
- 설정을 바꿨다면 [내보내기 목록](../../../../scripts/export-config.sh)을 확인하고 같은 서비스 묶음을 다시 기동한다. 이전 설정 사본이나 실행 중인 Pod를 직접 수정해도 다음 기동에 반영되지 않는다.
- `./poc kubectl get events -A --sort-by=.lastTimestamp`에서 마운트와 readiness 오류를 확인한다. [시작 단계별 진단](../../../../docs/setup.md#시작-로그로-원인-찾기)에 따라 원인을 바로잡는다.

## API와 응답

- `./poc kubectl -n envoygateway-system get deploy,envoyproxy`에서 컨트롤러와 프록시 설정을 확인한다. `./poc kubectl -n poc-gateway get gateway,deploy`에서 Gateway와 Envoy를 확인한다.
- 외부 HTTPS, 모의 메트릭, Mailpit SMTP와 AD LDAPS의 인증서 상태는 `./poc kubectl get certificates -A`로 확인한다. Mailpit과 Samba는 [인증서 갱신 후 재시작](../../../../docs/poc-infra.md#인증서와-키-갱신)해야 새 인증서를 읽는다. EG 내부 인증서는 공식 차트의 certgen이 관리한다.
- Toolbox에서 `Forbidden` 오류가 나면 [서비스 계정과 `cluster-admin` 바인딩](../../../../toolbox/config/access.yaml)을 확인한다.
- OIDC 요청이 401로 실패하면 발급자, 공개 CA와 대상 클라이언트를 점검한다. 403이면 [사용자별 권한](../../../../docs/oidc.md#kubernetes-로그인-확인)을 먼저 확인한다.
- `./poc test`는 한 번에 하나만 실행한다. CPU 부하를 높이는 검사와 빌드를 함께 실행하면 RLS가 시간 안에 응답하지 못할 수 있다. HTTP/3에서 408이 반복되면 [비교용 curl](../../../../docs/codex-cloud-k3s.md#http3-응답-확인)로 같은 요청을 확인한다.
