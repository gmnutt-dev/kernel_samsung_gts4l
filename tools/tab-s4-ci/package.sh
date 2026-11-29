#!/usr/bin/env bash
set -euo pipefail
root="$PWD"
ak="$RUNNER_TEMP/anykernel3"
git init "$ak"
git -C "$ak" remote add origin https://github.com/osm0sis/AnyKernel3.git
git -C "$ak" fetch --depth=1 origin "$AK3_COMMIT"
git -C "$ak" checkout --detach FETCH_HEAD
test "$(git -C "$ak" rev-parse HEAD)" = "$AK3_COMMIT"
rm -rf "$ak/.git" "$ak/.github" "$ak/ramdisk" "$ak/patch" "$ak/modules"
cp tools/tab-s4-ci/anykernel.sh "$ak/anykernel.sh"
cp out-ci/arch/arm64/boot/Image.gz "$ak/Image.gz"
(cd "$ak" && sha256sum Image.gz > kernel.sha256)
cp "$ak/kernel.sha256" dist/kernel.sha256
cp tools/tab-s4-ci/README.md dist/INSTALL.md
printf 'AnyKernel3 %s\n' "$AK3_COMMIT" >> dist/build-manifest.txt
(cd "$ak" && zip -qr "$root/dist/TabS4-Stage8D-SM-T830.zip" .)
unzip -t dist/TabS4-Stage8D-SM-T830.zip
bash tools/tab-s4-ci/compat/package.sh "$root/dist"
cp tools/tab-s4-ci/STAGE8D.md dist/STAGE8D.md
(cd dist && sha256sum TabS4-Stage8D-SM-T830.zip TabS4-GraphicsCache-Compat.zip > SHA256SUMS)
