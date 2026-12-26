#!/bin/bash
# Generate browser links with the public HTTPS authority.
# Tomcat expands the proxy properties in server.xml after this hook runs.
# shellcheck disable=SC2016
grouperScriptHooks_setupFilesPost() {
  local config=/opt/tomcat/conf/server.xml
  local listener='address="0.0.0.0" proxyName="${grouper.proxyHost}" proxyPort="${grouper.proxyPort}"'
  sed -i "/<Connector .*port=\"$GROUPER_TOMCAT_HTTP_PORT\"/s/address=\"0.0.0.0\"/$listener/" "$config"
  grep -Fq "$listener" "$config" || exit 1
}
export -f grouperScriptHooks_setupFilesPost
