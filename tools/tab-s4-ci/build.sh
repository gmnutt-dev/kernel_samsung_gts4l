#!/usr/bin/env bash
set -euo pipefail
: "${CROSS_COMPILE:?}"
export ARCH=arm64
out="$PWD/out-ci"
mkdir -p "$out" dist
make O="$out" ARCH=arm64 CROSS_COMPILE="$CROSS_COMPILE" "${DEFCONFIG:-gts4lwifi_defconfig}"
for setting in 'CONFIG_ZRAM=y' 'CONFIG_ZRAM_DEFAULT_COMP_ALGORITHM="zstd"' '# CONFIG_ZSWAP is not set' 'CONFIG_EXFAT_FS=y' 'CONFIG_TAB_S4_STAGE7A=y' 'CONFIG_IKCONFIG=y' 'CONFIG_QCOM_KGSL=y' 'CONFIG_MSM_VIDC_V4L2=y' 'CONFIG_FB_MSM_MDSS=y'; do
  grep -Fxq "$setting" "$out/.config" || { echo "Missing expected setting: $setting"; exit 1; }
done
make -j"$(nproc)" O="$out" ARCH=arm64 CROSS_COMPILE="$CROSS_COMPILE" HOSTCFLAGS="-O2 -fcommon" Image.gz
test -s "$out/arch/arm64/boot/Image.gz"
gzip -t "$out/arch/arm64/boot/Image.gz"
scripts/extract-ikconfig "$out/arch/arm64/boot/Image.gz" > dist/embedded.config
cmp "$out/.config" dist/embedded.config
cp "$out/.config" dist/build.config
cp "$TOOLCHAIN_DIGEST_FILE" dist/toolchain.sha256
{ git rev-parse HEAD; "$CROSS_COMPILE"gcc --version; make -s O="$out" ARCH=arm64 CROSS_COMPILE="$CROSS_COMPILE" kernelrelease; } > dist/build-manifest.txt
