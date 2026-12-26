# 서비스 간 연동과 Grouper 확장

## 다른 서비스의 데이터는 어디서 읽나요?

| 호출하는 곳 | 사용하는 인터페이스 | 운영 시 확인할 점 |
| --- | --- | --- |
| [Backstage 업무 도구](../backstage/image/src/plugins/grouper-backend/src/index.ts) | Keycloak의 토큰 교환과 Grouper Web Services의 [GSH 템플릿 실행][gsh] | 로그인한 직원의 권한으로 `portalWorkflow`와 `portalLicenses`를 실행합니다. 템플릿의 입력과 출력은 [포털 API 명세](../backstage/image/src/examples/api/grouper.yaml)와 함께 관리합니다. |
| [Grouper 워커](../grouper/mounts/scripts/notifications.gsh) | [Backstage 알림 API](backstage-configuration.md#저장-위치와-반영-시점) | 워커가 결재 대상과 전송 기록을 관리합니다. Backstage에는 Grouper DB 접속 권한이 없습니다. |
| [Grouper의 SCIM 연결](scim.md#연결과-조회) | 서비스별 SCIM 2.0 `Users`와 `Groups` | Grouper에는 SCIM DB 접속 권한이 없습니다. 직원 프로필에는 마지막 동기화 결과를 표시합니다. 반납과 복직은 대상 서비스에서 다시 확인합니다. |
| Grouper와 Keycloak | AD의 LDAPS, Kerberos | [계정 식별자](ad-identity.md)를 유지합니다. 이름이나 DN을 재사용해도 이전 직원의 권한이 새 직원에게 넘어가면 안 됩니다. |
| [Slack 중계기](../slack-relay/image/src/main.go) | Grouper ESB의 멤버십 변경과 Slack `chat.postMessage` | 채널과 토큰을 설정하지 않으면 로그만 남깁니다. 포털 결재와 실제 그룹 가입은 시점이 다릅니다. |
| [Headlamp](../headlamp/config/values.yaml)와 [부하 제어](../loadshed/image/metrics.go) | Kubernetes API와 `metrics.k8s.io` | 로그인한 직원과 부하 제어용 서비스 계정의 RBAC를 구분합니다. |
| [좌석 운영 도구](../scripts/license_ws.py) | Grouper Web Services | 예산과 좌석 원장은 이 프로젝트의 Grouper 확장입니다. 원장에 기록할 때만 전용 계정으로 같은 DB의 `license` 스키마에 연결합니다. |

### 실습용 서버와 운영 도구가 직접 읽는 데이터

- [SCIM 관리 UI](../scimsandbox/config/deployment-ui.yaml)는 [SCIM 모의 서버](../scimsandbox/config/deployment-server.yaml)와 DB를 공유합니다. 별도 계정 `svc_scim_ui`가 `scim` 스키마를 읽고 씁니다. [워크스페이스와 토큰 해시 등록](../scimsandbox/mounts/postgres/init.sql), [등록 충돌 검사](../scimsandbox/mounts/postgres/check.sql)는 Toolbox가 실행합니다. 외부 공급자에게는 해당 서버의 관리 화면과 등록 절차를 사용하세요.
- [초기화](../start.sh)는 Grouper 작업 로그와 테이블 생성 여부를 확인합니다. [Samba 초기화](../ad/mounts/ad.sh)는 로컬 LDB를 사용합니다. [복구 전후 대조](../scripts/portal-state.sh)와 [SCIM 테스트](../test/portal-scim.ts)는 실습 서버에 저장된 원본 데이터를 확인합니다. 이 도구를 외부 환경에 그대로 적용할 수는 없습니다.
- [Keycloak LDAP 패치](../keycloak/image/ldap/consistency-guid.patch)는 Keycloak의 내부 Java 구현에 의존합니다. [RLS 빌드](../loadshed/image/build.sh)는 고정한 Envoy ratelimit 소스에서 AWS 인증 코드를 교체합니다. 두 제품의 버전을 올릴 때는 수정한 부분이 새 버전에서도 필요한지 확인합니다.

## Grouper 7.10.1에서 직접 구현한 범위

[기본 설정과 등록 가능한 확장](grouper-configuration.md#플러그인과-설정-스키마-검토)을 먼저 확인합니다. 아래 표에서 Grouper의 기본 기능을 쓰는 부분과 서비스별로 추가한 처리를 확인할 수 있습니다.

| 코드 | 사용하는 기본 기능 | 별도로 처리하는 이유 |
| --- | --- | --- |
| [bootstrap](../grouper/mounts/scripts/bootstrap.gsh) · [seed](../grouper/mounts/scripts/seed.gsh) | 그룹·폴더 저장, 권한 부여, [워크플로 설정][workflow], 프로비저닝 대상 지정 | 정책을 바꾸기 전에 미결 신청, 남은 멤버십, 휴직 계정을 대조하고 승인자 인계와 신청서 변경을 한 번에 반영합니다. |
| [portal-workflow](../grouper/mounts/scripts/portal-workflow.gsh) | 신청과 결재는 [워크플로 서비스][approve]에 맡기고 가입은 [기본 데몬][daemon]이 처리합니다. | 포털에서는 현재 결재할 수 있는 직원이 한 명일 때만 본인 결재를 허용합니다. Grouper 기본 화면은 그룹·관리자 권한을 따릅니다. 이 제한이 조직 전체에 필요하면 기본 화면의 결재 경로도 통제해야 합니다. |
| [portal-licenses](../grouper/mounts/scripts/portal-licenses.gsh) · [licenseDesk](../grouper/mounts/scripts/forms/licenseDesk.gsh) | GSH 템플릿, 멤버십 속성, 값 검증 훅, SQL 프로비저너 | 좌석을 변경하거나 반납할 때는 신청 당시의 예산과 등급을 현재 배정 내역과 대조해야 합니다. [원장 확장](../grouper/README.md)은 Figma 수동 확정, 반납 한도와 항목별 재시도를 처리합니다. |
| [ad-consistency-guid](../grouper/mounts/scripts/ad-consistency-guid.gsh) · [AdSubjectSource](../grouper/image/src/java/io/syscall/identity/grouper/AdSubjectSource.java) · [AdIdentifiers](../grouper/image/src/java/io/syscall/identity/grouper/AdIdentifiers.java) | LDAP 검색과 변경, 사용자 소스 확장 | [기본 LDAP 프로비저너][ldap]가 별도로 처리하는 AD 이진 키는 objectGUID와 SID입니다. 사용자와 그룹 양쪽에서 `mS-DS-ConsistencyGuid` 중복을 검사하고 값이 없을 때만 채웁니다. |
| [organization](../grouper/mounts/scripts/organization.gsh) · [directory-groups](../grouper/mounts/scripts/directory-groups.gsh) | [예약 작업][job], LDAP 세션, 그룹·멤버십 API | [LDAP 로더][loader]의 대량 삭제 제한에 더해 `member`와 `memberOf`, GUID와 DN을 대조합니다. 조회 권한이 사라졌을 때 빈 응답을 일괄 탈퇴로 처리하지 않습니다. |
| [employment](../grouper/mounts/scripts/employment.gsh) · [scim-accounts](../grouper/mounts/scripts/scim-accounts.gsh) | 워크플로 종료, 회원 삭제, SCIM PATCH | [Grouper 규칙으로 탈퇴를 연동하는 사례][rules]가 있습니다. 여기서는 미결 신청을 먼저 닫고 휴직 때 직접 중지한 계정의 ID를 남깁니다. 복직할 때는 그 계정만 복구합니다. |
| [ScimAttributes](../grouper/image/src/java/io/syscall/identity/grouper/ScimAttributes.java) · [ScimDirectory](../grouper/image/src/java/io/syscall/identity/grouper/ScimDirectory.java) | 프로필용 내장 뷰, 등록된 Bearer 연결과 HTTP 클라이언트 | [동기화 기록][sync]만으로 외부 상태를 확정할 수 없습니다. [기본 단건 조회][scim]의 404 처리와 [누락된 active의 기본값][active]을 그대로 쓰면 장애와 계정 부재를 구분하기 어렵습니다. |
| [notifications](../grouper/mounts/scripts/notifications.gsh) | [OtherJobScript][job]와 Quartz | [ESB 이벤트 목록][esb]에는 별도 SQL 원장의 좌석 신청·반려가 없습니다. [기본 HTTP 발행기][publisher]는 ESB 메시지를 보내므로 수신자와 본문을 요구하는 Backstage API에 바로 연결할 수도 없습니다. |

### 제품 클래스를 교체하는 세 곳

1. [GrouperLoaderDb][pool]는 c3p0 레지스트리에서 기본 연결 풀을 찾습니다. 기본 c3p0을 쓰면 이 패치를 없앨 수 있습니다. 현재는 Hibernate와 로더가 같은 HikariCP 풀을 쓰도록 [기본 DB 연결만 변경](../grouper/image/src/patches/loader-datasource.patch)합니다.
2. [GrouperScim2ApiCommands 패치](../grouper/image/src/patches/scim-provider-compatibility.patch)는 [AWS의 커서 페이지 처리](https://docs.aws.amazon.com/singlesignon/latest/developerguide/listusers.html)와 [그룹 변경 형식](https://docs.aws.amazon.com/singlesignon/latest/developerguide/patchgroup.html) 등을 맞춥니다. [모의 서버 검사](../test/scim-protocol.gsh)에서 공급자별 요청을 비교합니다.
3. [PrivilegeHelper][wheel]에서 처음 관리자 캐시를 등록하는 작업을 [직렬화](../grouper/image/src/patches/wheel-cache.patch)합니다. 새 배포본에서 동시 초기화 문제가 해결되면 패치와 [클래스 출처 검사](../test/grouper-java.gsh)를 함께 정리합니다.

[gsh]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper-misc/grouper-docs/wikiMirror/spaces/Grouper/Grouper_Wiki_Home/Grouper_Administration_Guides/Tools_Topics_for_Ongoing_Administration/GrouperShell_gsh/GrouperShell_gsh_Gsh_template_execute_GshTemplateExec.md#L10-L23
[workflow]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper-misc/grouper-docs/wikiMirror/spaces/Grouper/Grouper_Wiki_Home/Grouper_Administration_Guides/Grouper_forms_workflow_and_approvals.md#L10-L32
[rules]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper-misc/grouper-docs/wikiMirror/spaces/Grouper/Grouper_Wiki_Home/Grouper_Administration_Guides/Access_Management/Grouper_rules/Grouper_rules_patterns/Grouper_rules_pattern_Remove_invalid_membership_due_to_group.md#L58-L116
[sync]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper-misc/grouper-docs/wikiMirror/spaces/Grouper/Grouper_Wiki_Home/Grouper_Administration_Guides/Provisioning_and_Integration/Grouper_provisioning_framework/Grouper_provisioning_features/Grouper_provisioning_sync_back.md#L43-L65
[approve]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/workflow/GrouperWorkflowInstanceService.java#L618-L637
[daemon]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/workflow/GrouperWorkflowDaemonJob.java#L139-L180
[loader]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/loader/ldap/LoaderLdapUtils.java#L590-L606
[ldap]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/ldapProvisioning/LdapProvisioningTargetDao.java#L763-L813
[job]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/loader/OtherJobScript.java
[scim]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/scim2Provisioning/GrouperScim2ApiCommands.java#L1322-L1412
[active]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/scim2Provisioning/GrouperScim2User.java#L217-L222
[esb]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/changeLog/esb/consumer/EsbEventType.java
[publisher]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/changeLog/esb/consumer/EsbHttpPublisher.java
[pool]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/app/loader/db/GrouperLoaderDb.java#L337-L456
[wheel]: https://github.com/Internet2/grouper/blob/d42091e940f433106ceb8621cce734b195e7468f/grouper/src/grouper/edu/internet2/middleware/grouper/privs/PrivilegeHelper.java#L1272-L1276
