#!/bin/sh
# Build the Compose image without ElastiCache IAM. Go forbids overlays in
# GOMODCACHE, so replace only the pinned module in a disposable module file.
set -eu
out=${1:?output binary required}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
module=github.com/envoyproxy/ratelimit
go mod download "$module"
src=$(go list -m -f '{{.Dir}}' "$module")
test -f "$src/src/redis/credentials_aws.go"
cp -R "$src" "$tmp/ratelimit"
chmod -R u+w "$tmp/ratelimit"
cp noaws/credentials_aws.go.in "$tmp/ratelimit/src/redis/credentials_aws.go"
cp go.mod "$tmp/build.mod"
cp go.sum "$tmp/build.sum"
chmod u+w "$tmp/build.mod" "$tmp/build.sum"
go mod edit -modfile="$tmp/build.mod" -replace="$module=$tmp/ratelimit"
go test -modfile="$tmp/build.mod" -trimpath ./...
go build -modfile="$tmp/build.mod" -trimpath -ldflags="-s -w" -o "$out" .
go version -m "$out" > "$tmp/modules"
if grep -q 'github.com/aws/aws-sdk-go' "$tmp/modules"; then
    echo "unexpected AWS SDK dependency in RLS" >&2
    exit 1
fi
