#!/bin/sh
set -eu

version="0.1.3"
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/share/doc/mspeedtest"
install -m 0755 "$root/src/mspeedtest.py" "$stage/usr/bin/mspeedtest"
install -m 0644 "$root/README.md" "$stage/usr/share/doc/mspeedtest/README.md"

cat > "$stage/DEBIAN/control" <<EOF
Package: mspeedtest
Version: $version
Section: net
Priority: optional
Architecture: all
Depends: python3 (>= 3.10)
Maintainer: Janne Granstrom
Description: Unofficial command-line client for speedtest.net servers
 Discovers nearby speedtest.net servers and measures latency,
 download, and upload throughput with parallel HTTP streams.
 Uses only the Python standard library.
EOF

chmod 0755 "$stage" "$stage/DEBIAN" "$stage/usr" "$stage/usr/bin" \
    "$stage/usr/share" "$stage/usr/share/doc" "$stage/usr/share/doc/mspeedtest"
dpkg-deb --build --root-owner-group "$stage" "$root/mspeedtest_${version}_all.deb"
