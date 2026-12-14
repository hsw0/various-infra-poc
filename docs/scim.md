# SCIM 멤버십 동기화

## 결과 조회

[SCIM 관리 UI](https://scim.poc.localhost:8443/)에서 AD의 `admin@example.org`로 로그인한다.
암호는 `.local/samba-admin`에 있다. **IAM Identity Center**와 **WorkOS** 워크스페이스에서 각각 그룹과 멤버, 사용자, SCIM 요청 로그를 확인할 수 있다.
Keycloak은 AD에서 동기화한 `/ldap/KC Realm Admin` 그룹에만 `scim-ui`의 `restricted-access` 역할을 부여한다.
이 그룹의 구성원만 관리 UI에 로그인할 수 있다. 워크스페이스 소유자는 `admin@example.org`다.
관리 UI는 Keycloak `world`에서 S256 PKCE로 로그인한다. UI는 `svc_scim_ui` 계정으로 SCIM API와 같은 DB를 읽고 쓴다.

```sh
base=https://scim.poc.localhost:8443/ws/164c630f-4f2a-45e3-914f-e2b77be139a5/scim/v2
printf 'Authorization: Bearer %s\n' "$(docker compose exec -T toolbox poc-runtime scim-workos-token)" |
  curl --fail --silent --show-error --header @- \
    --cacert <(docker compose exec -T toolbox poc-runtime gateway-ca) \
    --get --data-urlencode 'filter=displayName eq "access:VPN"' "$base/Groups"
```

IAM Identity Center를 조회할 때는 경로의 워크스페이스 ID를 `c3c2b806-418b-4e41-8643-02427334327c`로, Toolbox 명령의 토큰 이름을 `scim-token`으로 바꾼다.

## 구성

수신 서버는 [scim-server-impl-go](https://github.com/scimsandbox/scim-server-impl-go) 0.2.4다.
PostgreSQL의 전용 `scim` 데이터베이스에 워크스페이스 두 개를 만들고 각 토큰의 SHA-256 해시를 저장한다.
