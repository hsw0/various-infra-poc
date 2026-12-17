# Grouper 7.10.1 이미지와 Java 확장

[한 이미지](Dockerfile)로 웹과 워커를 실행합니다. `grouper-web`은 [Grouper 화면](https://grouper.poc.localhost:8443/)과 Backstage가 호출하는 Web Services를 제공합니다. `grouper-worker`는 AD 식별자를 초기화하고 조직도를 가져오며 권한을 반영합니다. [Compose 설정](../compose.yaml)에서 두 서비스는 같은 이미지와 스크립트를 사용합니다. 워커에 마운트하는 로더 설정 파일은 기동 단계에 따라 달라집니다.

## 빌드하고 확인하기

저장소 루트에서 아래 명령을 실행합니다. [Dockerfile](Dockerfile)의 빌드 단계에 JDK가 포함돼 있어 호스트에 따로 설치할 필요가 없습니다.

```sh
./start.sh grouper
docker compose exec -T grouper-web tee /tmp/grouper-java.gsh <test/grouper-java.gsh >/dev/null
docker compose exec -T grouper-web /opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh /tmp/grouper-java.gsh
```

[출처 검사](../test/grouper-java.gsh)는 실행 중인 컨테이너의 Grouper Shell(GSH)에서 각 클래스를 어디서 불러왔는지 확인합니다. 검사에 성공하면 `Verified Grouper extension JAR and class overrides`가 출력됩니다. 이미지만 빌드하려면 `docker compose build grouper-web`을 실행합니다.

## Java 코드가 들어가는 위치

Docker는 공식 배포 이미지의 `WEB-INF/lib`를 읽기 전용으로 마운트합니다. [빌드 스크립트](src/build-java.sh)는 클래스 경로에서 추가 라이브러리를 배포본 라이브러리 앞에 둡니다. 네트워크를 끈 빌드 단계에서 `javac --release 21 -encoding UTF-8 -proc:none -implicit:none`을 두 번 실행합니다.

**첫 번째 컴파일에서는 프로젝트 확장을 만듭니다.** `io.syscall.identity.grouper` 패키지 아래의 코드를 컴파일한 뒤 항목 순서와 시각을 고정해 `WEB-INF/lib/syscall-grouper-extensions.jar` 하나로 묶습니다.

**두 번째 컴파일에서는 원본 수정이 필요한 클래스만 교체합니다.** Docker가 Maven Central에서 [Grouper 7.10.1 소스 JAR](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper/7.10.1/grouper-7.10.1-sources.jar)을 내려받고 `ADD --checksum`으로 SHA-256을 검증합니다. 빌드 스크립트는 지정한 파일만 꺼내 줄바꿈을 LF로 통일한 뒤 `patch --batch --forward --fuzz=0`으로 패치를 적용합니다. 컴파일할 때는 첫 단계에서 만든 확장 JAR도 클래스 경로에 넣습니다.

- [GrouperLoaderDb 패치](src/patches/loader-datasource.patch)는 기본 DB 로더가 Hibernate와 같은 풀을 쓰도록 `DatabaseConfigType.grouper` 연결만 HikariCP로 보냅니다. 포털이 로컬 SCIM 디렉터리를 조회하는 `db.portalScim`은 별도 c3p0 풀을 유지합니다.
- [GrouperScim2ApiCommands 패치](src/patches/scim-provider-compatibility.patch)는 IAM Identity Center에서 커서로 다음 페이지를 찾고 AWS가 지원하는 형식으로 그룹 구성원을 제거합니다. 한글 이름을 보낼 때는 SCIM 요청 본문을 UTF-8로 인코딩합니다. 멤버십은 [공통 설정](templates/scim-provisioner.properties)의 `replaceMemberships = false`로 변경분만 전송하고 [AWS 설정](templates/scim-targets.properties)의 `scimMembershipBatchSize = 100`으로 나눠 보냅니다. [프로토콜 테스트](../test/scim-protocol.gsh)는 101명분의 변경이 100건과 1건으로 나뉘는지 확인합니다.
- [PrivilegeHelper 패치](src/patches/wheel-cache.patch)는 관리자 권한 캐시를 처음 등록하는 작업을 직렬화합니다. Grouper 재기동 직후 포털이 신청 내역과 좌석을 동시에 읽을 때 한쪽 요청이 `Cache name already in use` 오류로 실패하던 문제를 막습니다.

클래스를 로드할 때는 배포본 JAR보다 `WEB-INF/classes`를 먼저 확인합니다. 빌드할 때 이 경로에 위 세 클래스와 그 내부 클래스만 생성됐는지 검사합니다. 수정하지 않은 `Group` 클래스는 계속 배포본 JAR에서 읽어야 합니다.

## 이미지 레이어와 버전 변경

[Dockerfile](Dockerfile)은 원본 배포본에 HikariCP 6.3.3을 추가하고 Java 21 클래스 파일을 읽을 수 있도록 Byte Buddy 1.12.18을 1.14.15로 교체합니다. Tomcat 설정까지 끝낸 `/opt`를 최종 이미지에 먼저 복사합니다. 이어서 Java 빌드 결과, 기본 설정, [실행 스크립트](src/rootfs/usr/local/bin/start-tomcat)를 각각 추가합니다. 설정만 수정하면 대용량 복사 단계와 Java 컴파일 캐시를 재사용할 수 있습니다.

### Maven으로 관리하려면

여러 프로젝트가 확장 코드를 공유하게 되면 확장 JAR부터 독립 Maven 모듈로 분리할 수 있습니다. 배포본에 포함된 라이브러리는 `provided` 범위로 선언하고 Java 21 및 Grouper 버전을 이미지와 맞춥니다. 모듈을 분리한 뒤에도 패치한 세 클래스가 배포본 JAR의 원본보다 먼저 로드되는지 검증합니다.

JSP나 `web.xml`까지 한 웹 애플리케이션으로 배포해야 한다면 [Maven WAR Plugin의 overlay](https://maven.apache.org/plugins/maven-war-plugin/overlays.html)를 검토합니다. 이 방식에는 기준으로 쓸 웹 앱 묶음이 필요합니다. 웹 앱 버전은 배포본에 맞추고 파일이 중복될 때의 적용 순서도 정합니다.

Maven Central에서 7.10.1의 [API](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper/7.10.1/), [UI](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper-ui/7.10.1/), [WS](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper-ws/7.10.1/)는 JAR로 배포됩니다. [grouper-ui-webapp 버전 목록](https://repo.maven.apache.org/maven2/edu/internet2/middleware/grouper/grouper-ui-webapp/maven-metadata.xml)은 5.7.1까지입니다. 7.10.1을 유지하면서 WAR overlay를 쓰려면 같은 버전의 기준 WAR를 별도로 확보하거나 빌드해야 합니다. 현재 구성은 공식 이미지에 준비된 웹 앱을 재사용합니다.
