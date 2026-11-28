#!/usr/bin/env bash
set -euo pipefail
name=gcc-linaro-6.5.0-2018.12-x86_64_aarch64-linux-gnu
dest="$RUNNER_TEMP/linaro"
mkdir -p "$dest"
url="https://releases.linaro.org/components/toolchain/binaries/6.5-2018.12/aarch64-linux-gnu/$name.tar.xz"
curl --fail --location --retry 3 --connect-timeout 30 "$url" -o "$dest/$name.tar.xz"
sha256sum "$dest/$name.tar.xz" | tee "$dest/toolchain.sha256"
tar -xJf "$dest/$name.tar.xz" -C "$dest"
prefix="$dest/$name/bin/aarch64-linux-gnu-"
"$prefix"gcc --version
test "$("$prefix"gcc -dumpversion)" = 6.5.0
printf 'CROSS_COMPILE=%s\n' "$prefix" >> "$GITHUB_ENV"
printf 'TOOLCHAIN_DIGEST_FILE=%s\n' "$dest/toolchain.sha256" >> "$GITHUB_ENV"
