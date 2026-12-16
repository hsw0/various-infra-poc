# Grouper 권한 신청·결재 PoC

Alice가 VPN 권한을 신청하고 Bob이 승인하면 Grouper가 Alice를 `access:VPN`에 추가한다. Samba AD가 사용자 원장이며 Grouper는 신청서·결재 이력·멤버십을
PostgreSQL 17에 저장한다.

## 처음 실행하기

- **macOS** — Podman과 `podman-compose` 또는 `docker-compose`
- **Linux** — Docker와 Docker Compose, 또는 Podman과 `podman-compose` 또는 `docker-compose`

Podman을 `podman` 명령으로 실행하는 환경에서는 먼저 `export CONTAINER_ENGINE=podman`을 설정한다.

```sh
./start.sh backstage
```

`Ready`가 표시되면 Toolbox의 [공개 인증서를 테스트 브라우저에서 신뢰](setup.md#로컬-계정과-tls)하고 아래 주소를 연다.
Alice와 Bob의 로그인 정보는 `.local/demo-accounts`에서 확인한다. 직원 20명도 같은 암호로 로그인한다.
비밀번호 없이 시험하려면 로그인 화면에서 **데모 계정으로 로그인**을 누르고 Alice, Bob, 외주 인력 윤서진 중 한 명을 선택한다.

## 테스트 URL

| 주소 | 용도 |
| --- | --- |
| [Backstage](https://backstage.poc.localhost:8443/) | Catalog, APIs, Search, Settings와 [Grouper 권한 메뉴][portal] |
| [Grouper](https://grouper.poc.localhost:8443/) | `/grouper/`로 이동해 신청·결재 |
| [Keycloak world](https://sso.poc.localhost:8443/realms/world/.well-known/openid-configuration) | OIDC 공급자 메타데이터 |
| [Keycloak 사용자 계정](https://sso.poc.localhost:8443/) | Account Console의 **Applications**에서 Grouper와 SCIM 관리 UI 열기 |
| [Keycloak 관리 콘솔](https://sso-admin.poc.localhost:8443/) | `master` 로그인. 최초 관리 계정은 `.local/keycloak-admin`에 저장 |
| [world 관리 콘솔](https://sso-admin.poc.localhost:8443/admin/world/console/) | AD의 `admin@example.org`로 로그인 |
| [Mailpit](https://mail.poc.localhost:8443/) | 로컬 공유 메일함. Grouper 결재 메일과 Keycloak 계정 메일 확인 |
| [SCIM API][scim-groups] | [Bearer 토큰으로 그룹 조회](scim.md) |
| [SCIM 관리 UI](https://scim.poc.localhost:8443/) | `admin@example.org`로 IAM Identity Center와 WorkOS 워크스페이스의 사용자·그룹·요청 로그 확인 |

[scim-groups]: https://scim.poc.localhost:8443/ws/c3c2b806-418b-4e41-8643-02427334327c/scim/v2/Groups
[portal]: https://backstage.poc.localhost:8443/grouper

이 PoC에서는 Grouper 관리자가 모든 IPv4·IPv6 주소에서 **Configuration UI**를 열 수 있다. 접속 대역을 제한하려면 `grouper/mounts/connections/grouper-ui.properties`의 `grouperUi.configurationEditor.sourceIpAddresses`에 허용할 CIDR을 쉼표로 구분해 지정한다.

[실행 환경과 설정](setup.md) · [신청·결재 예제](workflows.md) · [AD 도메인 가입](domain-join.md) ·
[AlmaLinux Toolbox SSH 접속](toolbox.md) · [통합 테스트](testing.md)
