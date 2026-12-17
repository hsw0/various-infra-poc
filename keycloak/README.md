# Keycloak 로그인 설정 관리

직원이 브라우저에서 여는 주소는 `https://sso.poc.localhost:8443`입니다. HTTPS를 써도 웹 서비스의 SPN은 `HTTP/sso.poc.localhost`입니다. [Kerberos KDC](mounts/krb5.conf)와 LDAP 서버에 연결할 때는 도메인 컨트롤러의 주소인 `dc.directory.poc.test`를 씁니다. Keycloak은 로그인 폼에서 받은 암호를 검증할 때 서비스 티켓과 키탭을 사용합니다. 브라우저가 Kerberos 티켓으로 자동 로그인하는 SPNEGO는 꺼져 있습니다.

로그인 호스트를 바꾸면 [AD의 `svc_keycloak`](../bootstrap/directory.py), [키탭 내보내기](../ad/mounts/service-access.sh), [Keycloak의 `serverPrincipal`](mounts/realms/world/federation.yaml) 세 곳에서 SPN을 맞추세요. 실습 환경에서 `./start.sh sso`를 실행하면 세 설정이 함께 적용됩니다. 초기화 스크립트는 계정의 기존 SPN 목록을 모두 교체하므로 Keycloak 전용 계정을 사용하세요.
