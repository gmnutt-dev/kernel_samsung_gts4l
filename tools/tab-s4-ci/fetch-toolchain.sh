#!/usr/bin/env bash
set -euo pipefail
name=gcc-linaro-6.5.0-2018.12-x86_64_aarch64-linux-gnu
dest="$RUNNER_TEMP/linaro"
mkdir -p "$dest"
url="https://developer.arm.com/-/cdn-downloads/permalink/legacy-linaro-gnu-toolchains/6.5-2018.12/$name.tar.xz"
archive="$dest/$name.tar.xz"
curl --fail --location --retry 3 --connect-timeout 30 --max-time 600 "$url" -o "$archive"
# An HTML redirect page can arrive with HTTP 200; never extract it.
if ! xz --test "$archive"; then
  file "$archive" >&2
  echo "Arm legacy toolchain download is not a valid XZ archive: $url" >&2
  exit 1
fi
sha256sum "$dest/$name.tar.xz" | tee "$dest/toolchain.sha256"
tar -xJf "$dest/$name.tar.xz" -C "$dest"
prefix="$dest/$name/bin/aarch64-linux-gnu-"
"$prefix"gcc --version
test "$("$prefix"gcc -dumpversion)" = 6.5.0
printf 'CROSS_COMPILE=%s\n' "$prefix" >> "$GITHUB_ENV"
printf 'TOOLCHAIN_DIGEST_FILE=%s\n' "$dest/toolchain.sha256" >> "$GITHUB_ENV"
