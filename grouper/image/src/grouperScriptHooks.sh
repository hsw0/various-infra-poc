#!/bin/bash
# Generate browser links with the public HTTPS authority.
# Tomcat expands the proxy properties in server.xml after this hook runs.
# shellcheck disable=SC2016
grouperScriptHooks_setupFilesPost() {
  local config=/opt/tomcat/conf/server.xml
  local listener='address="0.0.0.0" proxyName="${grouper.proxyHost}" proxyPort="${grouper.proxyPort}"'
  sed -i "/<Connector .*port=\"8080\"/s/address=\"0.0.0.0\"/$listener/" "$config"
  grep -q '<Connector .*proxyName="\${grouper.proxyHost}".*port="8080"' "$config" || exit 1
}
export -f grouperScriptHooks_setupFilesPost
