import json
import ssl
import urllib.parse
import urllib.request
from poc_runtime import root, runtime

admin_url = "https://sso-admin.poc.localhost:8443"
opener = urllib.request.build_opener(
  urllib.request.ProxyHandler({}),
  urllib.request.HTTPSHandler(context=ssl.create_default_context(cadata=runtime("gateway-ca").decode())),
)


def admin_token():
  accounts = dict(line.split() for line in (root / ".local/demo-accounts").read_text().splitlines())
  username = "poc-admin"
  password = accounts[username]
  form = urllib.parse.urlencode(
    dict(client_id="admin-cli", grant_type="password", username=username, password=password)
  ).encode()
  with opener.open(admin_url + "/realms/master/protocol/openid-connect/token", form) as response:
    return json.load(response)["access_token"]


def world_request(token, path="", method="GET", data=None):
  return opener.open(
    urllib.request.Request(
      admin_url + "/admin/realms/world" + path,
      method=method,
      data=None if data is None else json.dumps(data).encode(),
      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
  )
