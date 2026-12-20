"""Send through both applications and check that Mailpit requires TLS and authentication."""

import json
import os
import subprocess
import time
import uuid
from urllib.parse import urlencode

from keycloak_admin import admin_token, opener, world_request
from poc_runtime import runtime

pod_exec = [os.environ.get("CONTAINER_ENGINE", "./scripts/k8s/engine.py"), "exec", "-T"]
probe = """
import smtplib, ssl, sys
with smtplib.SMTP_SSL("mailpit.mailpit.svc.cluster.local", 1025, context=ssl.create_default_context(cadata=sys.stdin.read()), timeout=10) as smtp:
  smtp.ehlo()
  assert smtp.has_extn("auth")
  try:
    smtp.sendmail("test@example.org", "alice@example.org", "Subject: unauthenticated\\r\\n\\r\\n")
  except smtplib.SMTPResponseException as error:
    assert error.smtp_code == 530, error.smtp_code
  else:
    raise AssertionError("Mailpit accepted unauthenticated mail")
"""
subprocess.run(pod_exec + ["toolbox", "/poc/.venv/bin/python", "-c", probe], input=runtime("mailpit-ca"), check=True)


def inbox(sender, recipient):
  query = urlencode({"query": f"from:{sender} to:{recipient}"})
  with opener.open("https://mail.poc.localhost:8443/api/v1/search?" + query) as response:
    return {m["ID"] for m in json.load(response)["messages"]}


token = admin_token()
with world_request(token, "/users?username=alice&exact=true") as response:
  (alice,) = json.load(response)
before = inbox("keycloak@example.org", alice["email"])
with world_request(token, f'/users/{alice["id"]}/execute-actions-email', "PUT", ["VERIFY_EMAIL"]) as response:
  assert response.status == 204

recipient = f"smtp-{uuid.uuid4().hex}@example.org"
gsh = "/opt/grouper/grouperWebapp/WEB-INF/bin/gsh.sh"
script = f"""import edu.internet2.middleware.grouper.util.GrouperEmail
new GrouperEmail().setTo("{recipient}").setSubject("SMTP test").setBody("Grouper").send()
"""
subprocess.run(pod_exec + ["grouper-web", gsh], input=script.encode(), stdout=subprocess.DEVNULL, check=True)
for _ in range(20):
  if inbox("keycloak@example.org", alice["email"]) - before and inbox("grouper@example.org", recipient):
    break
  time.sleep(1)
else:
  raise AssertionError("Expected authenticated mail from both applications")
print("Verified SMTP TLS, anonymous rejection and mail from Keycloak and Grouper")
