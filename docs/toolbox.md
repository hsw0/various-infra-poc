# AlmaLinux 10 Toolbox

`./start.sh toolbox`는 다른 서비스나 초기화 작업 없이 Toolbox만 실행한다. 로컬 일반 계정 `tester`로 셸에 접속할 수 있다.
[s6-overlay](poc-infra.md#toolbox)가 `sshd -D`를 관리한다. 도메인에 가입하면 SSSD가 키탭을 읽고 AD 계정을 조회한다. systemd와 cgroup 위임은 필요 없다.
가입 명령은 호스트 자격 증명을 표준 입력으로 받아 실행한다. 키탭, SSH 호스트 키, 홈 디렉터리는 볼륨에 보관한다.
SSSD 캐시는 `/var/lib/sss`의 tmpfs에 있다. 재시작 후 첫 사용자 조회에는 AD 연결이 필요하다.

```sh
./start.sh toolbox
docker compose exec --user tester --workdir /home/tester toolbox bash
```

Toolbox에는 PostgreSQL 17 클라이언트(`psql`, `pg_dump` 등)와 `kubectl`이 있다. PostgreSQL 서버는 별도 컨테이너에서 실행한다. 이미지 빌드 시 시스템 패키지를 먼저 설치하고, PGDG와 Kubernetes 공식 DNF 저장소는 각 패키지를 설치하는 단계에서만 사용한다.
