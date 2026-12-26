# RabbitMQ를 거치는 Grouper 이벤트

알림만 점검한다면 `./start.sh grouper`로 시작하세요. `grouper`, `backstage`, `vaultwarden`, `openbao`, `rabbitmq` 묶음은 Grouper의 Slack 알림에 필요한 RabbitMQ와 Knative Eventing을 실행합니다. 포털에서 신청과 승인까지 해 보려면 `./start.sh backstage`를 실행하세요.

아래 멤버십 수신 예제에는 Knative Serving도 필요합니다. `./start.sh knative`나 `./start.sh all`로 Serving과 Eventing을 함께 띄우세요.

[Knative Operator 공식 Helm 차트](https://knative.dev/docs/install/operator/knative-with-operators/)로 운영자를 설치합니다. 운영자가 Serving과 Eventing의 버전과 준비 상태를 관리합니다. Serving의 Gateway API 연동은 기존 Envoy Gateway를 사용합니다. Eventing에서는 `RabbitmqSource`를 사용합니다. RabbitMQ 노드와 큐는 [RabbitMQ Operator](../rabbitmq/README.md)가 관리합니다.

[Serving과 Eventing 설정](config/components.yaml)은 공식 매니페스트의 CPU 요청량을 총 600m 줄여 단일 노드에서 새 Pod를 배치할 여유를 확보합니다. CPU 제한과 메모리 요청은 업스트림 값을 사용합니다.

노드가 재시작되면 여러 앱이 동시에 뜨면서 컨트롤러가 1초 안에 응답하지 못할 수 있습니다. Serving과 Eventing, [Operator 웹훅](config/post-renderers.yaml)의 liveness 검사는 응답을 최대 5초까지 기다립니다.

`job-sink`, `imc-dispatcher`, `mt-broker-filter`, `mt-broker-ingress`는 상태 확인용 포트가 열리기 전에 검사에 세 번 연속 실패해 재시작되기도 합니다. 이 네 컨테이너는 시작 30초 뒤부터 liveness를 검사합니다. readiness와 검사 주기, 연속 실패 기준은 그대로 둡니다.

Knative Serving은 `secure-pod-defaults`를 사용합니다. 이벤트 처리 컨테이너에는 비루트 실행, 권한 상승 금지, 모든 Linux capability 제거와 `RuntimeDefault` seccomp 프로필을 명시합니다.

## 멤버십 이벤트를 받는 서비스

```mermaid
flowchart LR
    G["Grouper 변경 로그"] -->|"활성 앱 그룹 멤버십"| Q["RabbitMQ exchange · queue"]
    Q --> S["Knative RabbitmqSource"]
    S -->|"CloudEvent"| K["Knative Serving · grouper-event-display"]
```

Grouper는 사내 로그인 앱의 접근 그룹과 `app:` 아래 그룹에서 AD 사용자의 유효 멤버십을 추적합니다. 멤버십이 추가되거나 삭제되면 `grouper-memberships` exchange에 이벤트를 발행합니다. 발행 계정에는 해당 exchange의 쓰기 권한을 부여합니다. `RabbitmqSource`는 전용 `grouper-memberships-consumer` 계정으로 `grouper-memberships` 큐를 읽습니다. 메시지를 CloudEvent로 바꿔 보내면 [grouper-event-display](config/grouper-events.yaml)가 이벤트를 로그에 기록합니다. 이 예제에는 권한을 변경하거나 알림을 보내는 코드가 없습니다. 재전달을 처리하는 소비자는 Grouper 본문의 `sequenceNumber`로 중복 여부를 판단할 수 있습니다.

[Grouper에서 앱 그룹 멤버를 변경](../docs/grouper.md)한 뒤 아래 명령을 실행하세요. 포털까지 실행한 `all` 환경이라면 [보고서 앱 권한을 신청하고 승인](../README.md#경영-지표-열람을-신청하고-승인해-보세요)해도 됩니다.

`MEMBERSHIP_ADD` 또는 `MEMBERSHIP_DELETE`와 방금 바꾼 그룹 이름을 확인합니다. 처리 서비스는 클러스터 내부 주소를 사용하고 유휴 상태에서는 Pod가 0개까지 줄어듭니다. 처음에는 `No resources found`가 나올 수 있습니다. 요청을 받아 Pod가 생성되면 종료되기 전에 로그를 확인하세요.

```sh
./poc kubectl -n rabbitmq get rabbitmqsource,ksvc
./poc kubectl -n rabbitmq logs -l serving.knative.dev/service=grouper-event-display \
  -c user-container --tail=100
```

## Slack 가입·탈퇴 알림

Grouper의 `slack` 변경 로그 소비자는 `grouper-slack` 전용 큐로 서명된 이벤트를 발행합니다. `RabbitmqSource/grouper-slack`이 CloudEvent로 중계기에 전달합니다. 중계기는 앱별 알림 정책과 서명을 확인합니다. 발송에 성공하면 `sequenceNumber`를 PostgreSQL에 기록합니다. 재시도 한도를 소진한 이벤트는 `grouper-slack-failed` 큐에 보관합니다. Slack이 메시지를 수락한 직후 연결이나 DB 기록이 실패하면 재전달로 같은 메시지가 갈 수 있습니다.

```sh
./poc kubectl -n rabbitmq get rabbitmqsource/grouper-slack queues.rabbitmq.com
./poc kubectl -n portal logs deploy/relay --tail=50
```

## 포털 신청·승인·반려 알림

`backstage`와 `all`에서는 Knative `PingSource/portal-notifications`가 15초마다 포털 중계기를 호출합니다. 중계기는 PostgreSQL의 [`relay.portal_pending_notifications`](../slack-relay/image/src/publish.go)를 조회해 한 번에 최대 50건을 `grouper-portal` 큐에 전달합니다. `RabbitmqSource/grouper-portal`에서 CloudEvent를 받은 [중계기](../slack-relay/image/src/portal.go)는 현재 담당자와 발송 기록을 다시 확인한 뒤 Backstage 알림 API를 호출합니다. 포털 알림 기록은 PostgreSQL의 `relay` 스키마에 저장합니다. 재시도 한도에 도달한 메시지는 `grouper-portal-failed`에 보관합니다. 발행 후 15분 동안 발송 기록이 없는 유효한 알림은 PostgreSQL에서 다시 읽어 발행합니다.

RabbitMQ가 일부 메시지만 수락하면 중계기는 수락이 확인된 건까지 발행 시각을 저장합니다. 다음 조회는 거절된 건부터 다시 시도합니다. 응답이 끊기거나 DB 커밋이 실패한 경우에는 이미 보낸 메시지가 다시 도착할 수 있습니다. 중계기는 메시지를 받을 때마다 발송 기록을 확인합니다.
