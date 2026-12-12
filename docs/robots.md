# k6로 HTTPbun 부하 측정하기

[로컬 환경](../README.md#빠른-실행)을 띄우고 호스트에서 [k6](https://grafana.com/docs/k6/latest/set-up/install-k6/)를 실행한다. [테스트](../tests/robots.js)는 `httpbun.poc.localhost:8443`을 127.0.0.1에 고정하고 로컬 인증서 검증을 생략한다. Envoy를 거쳐 HTTP/2로 받은 `/robots.txt`가 200이고 본문이 HTTPbun의 원문과 일치해야 성공이다. 앱 도메인의 정적 경로에 적용한 IP 한도는 이 경로에 적용되지 않는다.

```sh
export GOMAXPROCS=2 NO_PROXY=httpbun.poc.localhost,127.0.0.1
for n in 1 8 16 32 64 128 256 4; do
  k6 run -e CLIENTS="$n" -e WINDOW=8s tests/robots.js
done
k6 run -e CLIENTS=8 -e WINDOW=30s tests/robots.js
k6 run -e RATE=3000 -e CLIENTS=64 -e WINDOW=8s tests/robots.js
```

기본 모드에서는 가상 사용자 한 명이 응답을 받으면 다음 요청을 보낸다. `RATE`를 지정하면 초당 요청 시작 횟수를 고정한다. 이때 `dropped_iterations`는 k6가 시작하지 못한 횟수다. 서버의 실패율은 실제로 보낸 요청만 분모에 넣는다.

## 동시 사용자별 결과

각 구간을 8초씩 한 차례 실행했다. 성공 처리량은 `robots_ok`의 초당 건수이며 p95는 성공한 요청의 `robots_ok_ms` 기준이다. 기존 stdout 접근 로그 설정과 [Aspire](poc-infra.md#aspire-대시보드)에 세 신호를 보내는 설정을 비교했다.

| 가상 사용자 | 기존 성공/초 | Aspire 성공/초 | Aspire p95 (ms) | Aspire 503 비율 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 1,501 | 869 | 2.88 | 0% |
| 8 | 4,696 | 3,232 | 5.22 | 0% |
| 16 | 4,009 | 3,039 | 9.15 | 19.74% |
| 32 | 3,324 | 2,159 | 17.61 | 50.97% |
| 64 | 2,410 | 1,345 | 32.64 | 71.29% |
| 128 | 1,662 | 709 | 71.46 | 83.45% |
| 256 | 1,003 | 470 | 126.41 | 90.68% |
| 4 (부하 감소 후) | 3,470 | 2,299 | 4.24 | 0% |

[HTTPbun 회로 차단기](poc-infra.md#httpbun-회로-차단기)의 동시 요청 한도는 8이다. 각 구간에서 503 건수는 HTTPbun 클러스터의 `upstream_rq_active_overflow`와 `upstream_rq_pending_overflow` 증가량의 합과 일치했다. 업스트림 200 건수에는 k6의 사전 확인 요청 1건이 더 있다. 429와 기타 오류는 없었다.

Aspire를 켜고 8명으로 30초간 재측정했을 때 86,949건이 모두 성공했다. 초당 약 2,898건이고 p95는 5.79ms, p99는 9.16ms였다. 도착률을 초당 3,000건으로 고정하면 요청이 순간적으로 겹쳐 8초 동안 23,357건 중 4,768건이 503을 받았다. k6가 시작하지 못한 요청도 644건이었다. 동시 사용자 실험의 처리량을 무오류 보장치로 쓸 수 없는 이유다.

## 측정 환경과 한계

k6 v2.4.0과 Envoy 1.40.2, HTTPbun, Aspire가 같은 4 vCPU 환경을 공유했다. 디스크 제약으로 기존 kcp 상태의 사본과 동일 버전 바이너리를 마운트해 실행했고 toolbox와 mock IdP는 제외했다. 이 수치는 이 환경에서의 관찰값이며, 수집 비용과 CPU 경합의 영향을 분리하지 않았다.

고부하 실험 중 Envoy의 `access_logs.open_telemetry_access_log.logs_dropped`가 누적 36,937건에 이르렀고 트레이스 전송 클러스터에서도 동시 요청 한도를 초과했다. 대시보드만으로 요청 수를 집계하면 누락될 수 있다. 구간 전후에 아래 카운터의 차이를 k6 결과와 대조한다.

```sh
curl -sS 'http://127.0.0.1:19001/stats?filter=httpbun.*(overflow|upstream_rq_200)|logs_dropped|cluster.tracing.upstream_rq_active_overflow'
```
