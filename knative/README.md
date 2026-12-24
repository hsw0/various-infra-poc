# RabbitMQ를 거치는 Grouper 이벤트

`./start.sh knative`는 Grouper, RabbitMQ, Knative Serving과 Eventing을 실행합니다. 포털에서 신청과 승인까지 실습하려면 `./start.sh all`을 사용합니다.

공식 [Knative Operator Helm 차트](https://knative.dev/docs/install/operator/knative-with-operators/)가 Serving과 Eventing 두 리소스의 버전과 준비 상태를 관리합니다. Serving의 Gateway API 연동은 기존 Envoy Gateway를 사용합니다. Eventing은 Operator에 포함된 RabbitMQSource를 설치합니다. RabbitMQ 노드와 큐는 [RabbitMQ의 Operator](../rabbitmq/README.md)가 관리합니다.

[Serving과 Eventing 설정](config/components.yaml)은 공식 매니페스트의 CPU 요청을 합계 600m 줄여 단일 노드에서 새 Pod를 배치할 여유를 확보합니다. CPU 제한과 메모리 요청은 업스트림 값을 사용합니다.

Knative Serving은 `secure-pod-defaults`를 사용합니다. 이벤트 처리 컨테이너에는 비루트 실행, 권한 상승 금지, 모든 Linux capability 제거와 `RuntimeDefault` seccomp 프로필을 명시합니다.

```mermaid
flowchart LR
    G["Grouper 변경 로그"] -->|"활성 앱 그룹 멤버십"| Q["RabbitMQ exchange · queue"]
    Q --> S["Knative RabbitmqSource"]
    S -->|"CloudEvent"| K["Knative Serving · grouper-event-display"]
```

Grouper는 사내 로그인 앱의 접근 그룹과 `app:` 아래 그룹에서 AD 사용자의 유효 멤버십이 추가되거나 삭제되면 `grouper-memberships` exchange에 발행합니다. 발행 계정에는 해당 exchange의 쓰기 권한을 부여합니다. `RabbitmqSource`가 메시지를 CloudEvent로 전달하면 처리 서비스가 이벤트를 로그에 기록합니다. 재전달을 처리하는 소비자는 Grouper 본문의 `sequenceNumber`로 중복 여부를 판단할 수 있습니다.

```sh
./poc kubectl -n rabbitmq get rabbitmqsource,ksvc
./poc kubectl -n rabbitmq logs -l serving.knative.dev/service=grouper-event-display \
  -c user-container --tail=100
```

[보고서 앱 권한을 신청하고 승인](../README.md#경영-지표-열람을-신청하고-승인해-보세요)하거나 [Grouper에서 앱 그룹 멤버를 변경](../docs/grouper.md)한 뒤 로그에서 `MEMBERSHIP_ADD` 또는 `MEMBERSHIP_DELETE`와 그룹 이름을 확인합니다. 처리 서비스는 클러스터 내부 주소를 사용하고, 유휴 상태에서는 Pod가 0개까지 줄어듭니다. 로그는 Pod가 내려가기 전에 조회하세요.
