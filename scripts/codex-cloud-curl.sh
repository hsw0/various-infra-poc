#!/usr/bin/env bash
# Optional HTTP/3 client for Codex Cloud listener checks. No system install.
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
dest="$PWD/.local/codex-cloud/http3/bin"
mkdir -p "$dest"
build_dir=$(mktemp -d "$PWD/.local/codex-cloud/.curl.XXXXXXXX")
trap 'rm -rf -- "$build_dir"' EXIT
cd "$build_dir"
prefix="$build_dir/prefix"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig" CFLAGS="-O2 -g0"

build() (
    name=$1 url=$2 checksum=$3
    shift 3
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 -o "$name.tar.xz" "$url/$name.tar.xz"
    printf '%s  %s\n' "$checksum" "$name.tar.xz" | sha256sum -c -
    tar -xf "$name.tar.xz"
    cd "$name"
    ./configure --prefix="$prefix" --disable-shared --enable-static "$@"
    make -j3
    make install
)

# SHA-256 digests of the upstream release archives. Link the QUIC libraries statically.
build nghttp3-1.20.0 https://github.com/ngtcp2/nghttp3/releases/download/v1.20.0 \
    f1a1e398cf4351e9f9949165cb8e5051888762e1c69dc0b0d47deb348d1d7864 --enable-lib-only
build ngtcp2-1.27.0 https://github.com/ngtcp2/ngtcp2/releases/download/v1.27.0 \
    47a45831928b84f6829834326820b25ecc5728a4971dd1b0cbd7dd4aed99c4d7 --enable-lib-only --with-openssl
build curl-8.24.0 https://github.com/curl/curl/releases/download/curl-8_24_0 \
    fc2186817a3966cc99567da5d7284bcd5ed0538d654a634f666ebeeeebe4b174 \
    --disable-docs --with-openssl --with-ngtcp2="$prefix" --with-nghttp3="$prefix" --with-nghttp2 \
    --disable-ldap --disable-ldaps --without-libssh2 --without-librtmp

"$prefix/bin/curl" -V | grep -E '^Features:.*HTTP2.*HTTP3'
install -m 755 "$prefix/bin/curl" "$dest/curl"
"$dest/curl" -V
