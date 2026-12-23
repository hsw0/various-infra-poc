# RabbitMQ

`./start.sh rabbitmq`는 [RabbitMQ Cluster Operator](https://www.rabbitmq.com/kubernetes/operator/operator-overview)와 [Messaging Topology Operator](https://www.rabbitmq.com/kubernetes/operator/using-topology-operator)를 설치합니다. 기본 StorageClass에 1 GiB PVC를 요청하고 RabbitMQ 노드 하나를 실행합니다. AMQP와 관리 API는 클러스터 내부에서 사용합니다.

```sh
./poc kubectl -n rabbitmq get rabbitmqcluster/rabbitmq
./poc kubectl -n rabbitmq get pods,pvc
```

AMQP 주소는 `rabbitmq.rabbitmq.svc.cluster.local:5672`입니다. 클러스터를 다시 시작하면 RabbitMQ가 기존 PVC를 사용합니다.
