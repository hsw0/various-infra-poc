# RabbitMQ

`./start.sh rabbitmq`는 [RabbitMQ Cluster Operator](https://www.rabbitmq.com/kubernetes/operator/operator-overview)와 [Messaging Topology Operator](https://www.rabbitmq.com/kubernetes/operator/using-topology-operator)를 설치합니다. 기본 StorageClass에 1 GiB PVC를 요청하고 RabbitMQ 노드 하나를 실행합니다.

```sh
./poc kubectl -n rabbitmq get rabbitmqcluster/rabbitmq
./poc kubectl -n rabbitmq get pods,pvc
```

AMQP 주소는 `rabbitmq.rabbitmq.svc.cluster.local:5672`입니다. 클러스터를 다시 시작하면 RabbitMQ가 기존 PVC를 사용합니다.

[RabbitMQ 관리 화면](https://rabbitmq.poc.localhost:8443/)에서는 [Keycloak](https://www.rabbitmq.com/docs/oauth2-examples-keycloak)으로 로그인합니다. 화면의 사용자 이름에는 Keycloak의 `preferred_username`을 표시하며, 이 값이 없으면 이메일을 사용합니다. `admin@example.org`에는 접근 권한이 부여되어 있습니다. 직원은 `./start.sh all` 실행 후 [업무 도구](https://backstage.poc.localhost:8443/grouper)에서 **RabbitMQ 관리 화면**을 신청하고 관리자의 승인을 받습니다. 이 권한으로 노드와 큐 상태를 조회할 수 있습니다.

[Grouper 이벤트 실습](../knative/README.md)은 이 브로커에 전용 발행 계정과 Knative Eventing 구독을 추가합니다.
