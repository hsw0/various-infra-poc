# RabbitMQ를 거치는 Grouper 이벤트

알림만 점검한다면 `./start.sh grouper`로 시작하세요. `grouper`, `backstage`, `vaultwarden`, `openbao`, `rabbitmq` 묶음은 Grouper의 Slack 알림에 필요한 RabbitMQ와 Knative Eventing을 실행합니다. 포털에서 신청과 승인까지 해 보려면 `./start.sh backstage`를 실행하세요.

아래 멤버십 수신 예제에는 Knative Serving도 필요합니다. `./start.sh knative`나 `./start.sh all`로 Serving과 Eventing을 함께 띄우세요.

[Knative Operator 공식 Helm 차트](https://knative.dev/docs/install/operator/knative-with-operators/)로 운영자를 설치합니다. 운영자가 Serving과 Eventing의 버전과 준비 상태를 관리합니다. Serving의 Gateway API 연동은 기존 Envoy Gateway를 사용합니다. Eventing에서는 `RabbitmqSource`를 사용합니다. RabbitMQ 노드와 큐는 [RabbitMQ Operator](../rabbitmq/README.md)가 관리합니다.

[Serving과 Eventing 설정](config/components.yaml)은 공식 매니페스트의 CPU 요청량을 총 600m 줄여 단일 노드에서 새 Pod를 배치할 여유를 확보합니다. CPU 제한과 메모리 요청은 업스트림 값을 사용합니다.

Knative Serving은 `secure-pod-defaults`를 사용합니다. 이벤트 처리 컨테이너에는 비루트 실행, 권한 상승 금지, 모든 Linux capability 제거와 `RuntimeDefault` seccomp 프로필을 명시합니다.

## 멤버십 이벤트를 받는 서비스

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

## Slack 가입·탈퇴 알림

기존 Grouper `slack` 변경 로그 소비자는 처리 위치를 이어받아 `grouper-slack` 전용 큐로 서명된 이벤트를 발행합니다. `RabbitmqSource/grouper-slack`이 CloudEvent로 중계기에 전달합니다. 중계기는 앱별 알림 정책과 서명을 확인하고, PostgreSQL에 성공한 `sequenceNumber`를 기록합니다. 재시도 한도를 소진한 이벤트는 `grouper-slack-failed` 큐에 보관합니다. Slack이 메시지를 수락한 직후 연결이나 DB 기록이 실패하면 재전달로 같은 메시지가 갈 수 있습니다.

```sh
./poc kubectl -n rabbitmq get rabbitmqsource/grouper-slack queues.rabbitmq.com
./poc kubectl -n relay logs deploy/relay --tail=50
```
