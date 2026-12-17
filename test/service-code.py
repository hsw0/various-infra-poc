"""Verify the ownership and permissions recorded in each running container."""

import os
import subprocess
import tarfile

engine = os.environ.get("CONTAINER_ENGINE", "docker")
paths = {
  "ad": ["/usr/sbin/samba", "/entrypoint.sh"],
  "backstage": ["/usr/bin/node-24", "/app/packages/backend/src/index.ts", "/app/packages/app/dist",
                "/app/packages/backend/node_modules/@backstage/backend-defaults/dist"],
  "grouper-web": ["/usr/local/bin/start-tomcat", "/opt/tomcat/bin/catalina.sh", "/opt/tomcat/lib/catalina.jar",
              "/opt/grouper/grouperWebapp/WEB-INF/lib", "/opt/grouper/grouperWebapp/WEB-INF/classes"],
  "keycloak": ["/usr/lib/jvm/java-25-openjdk/bin/java", "/opt/keycloak/bin", "/opt/keycloak/lib",
               "/opt/keycloak/providers"],
  "mail": ["/mailpit"],
  "mock-idp": ["/app/libs", "/app/classes"],
  "gateway": ["/usr/local/bin/envoy-gateway", "/usr/local/bin/envoy"],
  "postgres": ["/usr/lib/postgresql/17/bin/postgres"],
  "relay": ["/usr/local/bin/relay"],
  "scim": ["/server"],
  "scim-ui": ["/app/app.jar"],
  "toolbox": ["/usr/sbin/sshd", "/usr/sbin/sssd"],
}

paths["grouper-worker"] = paths["grouper-web"]

for service, files in paths.items():
  container = subprocess.check_output([engine, "compose", "ps", "-q", service], text=True).strip()
  for path in files:
    with subprocess.Popen([engine, "cp", "-a", "-L", f"{container}:{path}", "-"], stdout=subprocess.PIPE) as proc:
      with tarfile.open(fileobj=proc.stdout, mode="r|*") as archive:
        for member in archive:
          if member.uid or member.gid or (not member.issym() and member.mode & 0o022):
            raise AssertionError(f"{service}: {member.name} {member.uid}:{member.gid} {member.mode:o}")
      proc.stdout.read()
      if proc.wait():
        raise RuntimeError(f"Could not inspect {service}:{path}")
  print(f"{service}: verified service code")
