#!/usr/bin/env bash
# Compile against the pinned distribution. Docker verifies the upstream source JAR before this step.
set -euo pipefail
shopt -s globstar
export LC_ALL=C TZ=UTC
umask 022

if (( $# != 4 )); then
  echo "Usage: $0 WEB-INF/lib extra-jars upstream-sources new-output-directory" >&2
  exit 2
fi
src=$(cd "$(dirname "$0")" && pwd)
classpath="$2/*:$1/*"
upstream=$3
mkdir "$4"
output=$(cd "$4" && pwd)
mkdir "$output/lib" "$output/classes"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
compiler=(javac --release 21 -encoding UTF-8 -proc:none -implicit:none)

# Keep project classes in a reproducible JAR. The sorted shell glob controls entry order.
extensions="$output/lib/syscall-grouper-extensions.jar"
"${compiler[@]}" -cp "$classpath" -d "$work/extensions" "$src"/java/**/*.java
(
  cd "$work/extensions"
  for file in **/*.class; do
    [[ $file == io/syscall/identity/grouper/*.class ]] || { echo "Unexpected extension: $file" >&2; exit 1; }
  done
  jar --create --file "$extensions" --date=2000-01-01T00:00:00Z --no-manifest --no-compress ./**/*.class
)

# One allowlist maps upstream classes to their local patches. The source JAR
# contains both CRLF and LF files, so normalize only the temporary copies.
base=edu/internet2/middleware/grouper
declare -A patches=(
  [app/loader/db/GrouperLoaderDb]=loader-datasource
  [app/scim2Provisioning/GrouperScim2ApiCommands]=scim-provider-compatibility
  [privs/PrivilegeHelper]=wheel-cache
)
for class in "${!patches[@]}"; do
  path="$base/$class.java"
  (cd "$work" && jar xf "$upstream/grouper-sources.jar" "$path")
  tr -d '\r' <"$work/$path" >"$work/source.lf"
  patch --batch --forward --fuzz=0 -o "$work/${class##*/}.java" \
    "$work/source.lf" "$src/patches/${patches[$class]}.patch"
done
"${compiler[@]}" -cp "$extensions:$classpath" -d "$output/classes" "$work"/*.java

# Only the selected classes and their nested classes may shadow the distribution JAR.
cd "$output/classes"
for class in "${!patches[@]}"; do
  test -s "$base/$class.class"
done
for file in **/*.class; do
  class=${file%.class}
  class=${class%%\$*}
  if [[ $class != "$base/"* || ! -v patches[${class#"$base/"}] ]]; then
    echo "Unexpected Grouper override: $file" >&2
    exit 1
  fi
done
