# RabbitMQ

`./start.sh rabbitmq`는 [RabbitMQ Cluster Operator](https://www.rabbitmq.com/kubernetes/operator/operator-overview)와 [Messaging Topology Operator](https://www.rabbitmq.com/kubernetes/operator/using-topology-operator)를 설치합니다. 브로커에는 4 GiB PVC를 요청합니다. `local-path`를 쓰면 RabbitMQ는 노드 파일시스템에 실제로 남은 공간을 기준으로 디스크 알람을 울리고 발행을 제한합니다.

4 vCPU 단일 노드에서도 Pod를 교체할 여유를 남기도록 Flux가 [Kustomization 패치](../flux/sync/rabbitmq-operators.yaml)로 두 Operator의 CPU 요청을 각각 50m로 설정합니다. CPU 상한과 메모리 설정은 공식 배포본을 따릅니다. 브로커의 자원 설정은 [RabbitmqCluster](config/cluster.yaml)에서 별도로 관리합니다.

```sh
./poc kubectl -n rabbitmq get rabbitmqcluster/rabbitmq
./poc kubectl -n rabbitmq get pods,pvc
```

## 브로커에 접속하기

AMQP 클라이언트는 `rabbitmq.rabbitmq.svc.cluster.local:5671`에서 서버 인증서를 검증하고 브로커 계정으로 가상 호스트 `world`에 접속합니다. 클라이언트 인증서는 필요하지 않습니다. 관리 화면과 Topology Operator는 클러스터 안에서 HTTP 80번 포트를 사용하고 브라우저와 Gateway 사이는 HTTPS로 연결합니다.

접속할 때는 `world`를 명시하세요. 관리 API에서 `/` 가상 호스트를 가리키는 `%2F`가 디코딩되면 경로에 `//`가 생기고 Envoy의 `merge_slashes`가 이를 `/`로 합칩니다. [브로커 설정](config/cluster.yaml)에서 이름을 `world`로 정한 이유입니다. 가상 호스트마다 큐와 교환기가 분리되므로 `world`에서는 다른 가상 호스트의 메시지를 받지 않습니다.

## 큐와 구독

Flux는 [알림 큐와 실패 큐](config/notification-queue.yaml), [큐별 소비자 권한](config/consumer.yaml)을 함께 배포합니다. [Knative 구독](../knative/config/notification-source.yaml)은 따로 관리합니다. 예를 들어 `./stop.sh backstage`는 포털 구독을 중지하고 큐와 대기 메시지는 유지합니다.

[Slack](../flux/sync/slack-notifications.yaml), [포털](../flux/sync/portal-notifications.yaml), [멤버십 이벤트](../flux/sync/event-display.yaml)의 Flux 설정 파일에는 각각 큐와 구독을 따로 선언합니다. 큐는 [공통 발행 권한](../flux/sync/rabbitmq-topology.yaml)이 준비된 뒤 생성됩니다. 구독은 해당 큐와 Knative Eventing이 준비될 때까지 기다립니다.

[Grouper 이벤트 실습](../knative/README.md)은 전용 발행 계정과 Knative Eventing 구독을 추가합니다. 멤버십 기록, 포털, Slack 수신기는 각각 별도 계정으로 자신의 큐만 읽습니다. [Slack과 포털의 실패 큐](config/failed-queues-policy.yaml)는 메시지를 최대 7일 동안 보관합니다. 용량은 큐당 64 MiB로 제한합니다. 관측 도구를 함께 실행하면 [PodMonitor](config/pod-monitor.yaml)로 브로커 메트릭을 수집합니다.

## 관리 화면에서 확인할 권한

[RabbitMQ 관리 화면](https://rabbitmq.poc.localhost:8443/)에서는 [Keycloak](https://www.rabbitmq.com/docs/oauth2-examples-keycloak)으로 로그인합니다. 사용자 이름은 Keycloak의 `preferred_username`입니다. 이 값이 없으면 이메일을 표시합니다. `admin@example.org`는 AD의 `RabbitMQ Administrators` 그룹을 통해 모든 가상 호스트의 큐와 교환기를 관리하고 메시지를 발행·조회할 수 있습니다.

직원 계정으로 확인하려면 `./start.sh backstage`로 포털도 시작하세요. [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 **RabbitMQ 관리 화면**을 신청합니다. `admin@example.org`가 승인하면 직원은 노드와 큐 상태를 조회할 수 있습니다.

관리 UI는 액세스 토큰이 만료되기 60초 전에 갱신합니다. [토큰 수명](../keycloak/mounts/realms/world/application-rabbitmq.yaml)이 300초이므로 관리 화면을 열어 두면 약 4분마다 갱신을 요청합니다. 큐 통계는 별도 주기로 새로 고칩니다.
