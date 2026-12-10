#!/usr/bin/env bash
# M0: reproducible Samsung hardware graft onto the OnePlus CAF 4.14 kernel.
# Never flash this integration trial: compiling is not proof of board compatibility.
set -euo pipefail
dest="$(realpath "$1")"
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/gts4l-414.XXXXXX")"
trap 'rc=$?; printf "exit_code=%s\n" "$rc" > "$dest/result.txt"; rm -rf -- "$work"; exit "$rc"' EXIT
donor="$work/donor"
samsung="$work/samsung"
out="$work/out"
donor_rev=3719013ea210a7a84848027c71ed4146e1f56b7a
samsung_rev=a6ddd116ae518389c81811fdde7e134a448c2548
checkout() {
    local url="$1" rev="$2" dir="$3"
    git init -q "$dir"
    git -C "$dir" fetch --depth=1 --no-tags "$url" "$rev"
    git -C "$dir" checkout --detach FETCH_HEAD
    test "$(git -C "$dir" rev-parse HEAD)" = "$rev"
}
checkout https://github.com/OnePlus-5-T/4.14-kernel-oneplus-msm8998.git "$donor_rev" "$donor"
checkout https://github.com/Inkypen79/kernel_samsung_gts4l.git "$samsung_rev" "$samsung"
mkdir -p "$out"
{
    printf 'donor_commit=%s\nsamsung_commit=%s\n' "$donor_rev" "$samsung_rev"
    printf 'migration_commit=%s\n' "${GITHUB_SHA:-unknown}"
    printf 'device=SM-T830\nstatus=compile-only integration trial, NOT FLASHABLE\n'
} > "$dest/manifest.txt"
# Import only missing Samsung files. Never replace shared 4.14 drivers/headers.
# Preserve and report existing-path differences for subsequent manual reconciliation.
import() {
    local p
    while IFS= read -r -d '' p; do
        if [[ -e "$donor/$p" || -L "$donor/$p" ]]; then
            if ! cmp -s "$samsung/$p" "$donor/$p"; then
                printf '%s\n' "$p" >> "$dest/colliding-paths.txt"
            fi
        else
            mkdir -p "$donor/$(dirname "$p")"
            cp -a -- "$samsung/$p" "$donor/$p"
            printf '%s\n' "$p" >> "$dest/imported-paths.txt"
        fi
    done < <(git -C "$samsung" ls-files -z -- "$@")
}
add_line() {
    local file="$1" line="$2"
    test -f "$donor/$file"
    if ! grep -Fxq -- "$line" "$donor/$file"; then
        printf '\n%s\n' "$line" >> "$donor/$file"
    fi
}
link_kconfig() {
    test -f "$donor/$2/Kconfig"
    add_line "$1" "source \"$2/Kconfig\""
}
: > "$dest/imported-paths.txt"
: > "$dest/colliding-paths.txt"
import drivers/input/touchscreen/stm_fts1ba90a \
       drivers/input/touchscreen/synaptics_dsx2 \
       drivers/input/wacom drivers/staging/samsung \
       drivers/battery_v2 drivers/muic drivers/ccic \
       drivers/usb/notify drivers/usb/manager \
       drivers/video/fbdev/msm/samsung \
       'drivers/mfd/s2mu004*' drivers/input/sec_tsp_log.c \
       'include/linux/sec*' 'include/linux/qcom/sec*' \
       'include/linux/battery*' 'include/linux/muic*' \
       'include/linux/ccic*' 'include/linux/mfd/s2mu004*' \
       'include/linux/usb/manager/*' 'include/linux/usb/notify*' \
       'include/linux/usb/usblog*' 'include/linux/input/tui*' \
       'include/linux/input/sec*' 'include/linux/input/wacom*' \
       include/linux/t-base-tui.h
# Explicit board identity; do not import old ARM64 core Kconfig.
cat > "$donor/arch/arm64/Kconfig.gts4l" <<'KCONFIG'
config SEC_GTS4LWIFI_PROJECT
    bool "Samsung Galaxy Tab S4 Wi-Fi"
    depends on ARCH_MSM8998

config MACH_GTS4LWIFI_XX
    bool "SM-T830 open market"
    depends on SEC_GTS4LWIFI_PROJECT

config DRV_SAMSUNG
    bool "Samsung device driver support"
    depends on SEC_GTS4LWIFI_PROJECT

config SAMSUNG_PRODUCT_SHIP
    bool "Samsung production configuration"
    depends on DRV_SAMSUNG
KCONFIG
add_line arch/arm64/Kconfig 'source "arch/arm64/Kconfig.gts4l"'
link_kconfig drivers/input/touchscreen/Kconfig drivers/input/touchscreen/stm_fts1ba90a
link_kconfig drivers/input/touchscreen/Kconfig drivers/input/touchscreen/synaptics_dsx2
link_kconfig drivers/input/Kconfig drivers/input/wacom
add_line drivers/input/touchscreen/Makefile 'obj-$(CONFIG_TOUCHSCREEN_FTS1BA90A) += stm_fts1ba90a/'
add_line drivers/input/touchscreen/Makefile 'obj-$(CONFIG_TOUCHSCREEN_SYNAPTICS_I2C_DSX2) += synaptics_dsx2/'
add_line drivers/input/Makefile 'obj-$(CONFIG_INPUT_WACOM) += wacom/'
link_kconfig drivers/staging/Kconfig drivers/staging/samsung
add_line drivers/staging/Makefile 'obj-$(CONFIG_SEC_EXT) += samsung/'
link_kconfig drivers/Kconfig drivers/staging/samsung/sec_notifier
add_line drivers/Makefile 'obj-$(CONFIG_VBUS_NOTIFIER) += staging/samsung/sec_notifier/'
link_kconfig drivers/Kconfig drivers/battery_v2
link_kconfig drivers/Kconfig drivers/muic
link_kconfig drivers/Kconfig drivers/ccic
add_line drivers/Makefile 'obj-$(CONFIG_BATTERY_SAMSUNG_V2) += battery_v2/'
add_line drivers/Makefile 'obj-$(CONFIG_USE_MUIC) += muic/'
add_line drivers/Makefile 'obj-$(CONFIG_CCIC_NOTIFIER) += ccic/'
link_kconfig drivers/usb/Kconfig drivers/usb/notify
link_kconfig drivers/usb/Kconfig drivers/usb/manager
add_line drivers/usb/Makefile 'obj-$(CONFIG_USB_NOTIFY_LAYER) += notify/'
add_line drivers/usb/Makefile 'obj-$(CONFIG_USB_TYPEC_MANAGER_NOTIFIER) += manager/'
# Carry the S2MU004 PMIC registration, not a replacement power_supply core.
cat >> "$donor/drivers/mfd/Kconfig" <<'KCONFIG'

config MFD_S2MU004
    bool "Samsung S2MU004 interface PMIC"
    depends on I2C=y
    select MFD_CORE
KCONFIG
add_line drivers/mfd/Makefile 'obj-$(CONFIG_MFD_S2MU004) += s2mu004_core.o s2mu004_irq.o'
# Samsung panel compilation trial. The 4.14 MDSS implementation remains intact.
# Its Samsung callback/structure integration still requires explicit porting.
link_kconfig drivers/video/fbdev/msm/Kconfig drivers/video/fbdev/msm/samsung
add_line drivers/video/fbdev/msm/Makefile 'obj-$(CONFIG_FB_MSM_MDSS_SAMSUNG) += samsung/'
# Device trees are flattened and self-contained. Build only Wi-Fi DTBs.
mkdir -p "$donor/arch/arm64/boot/dts/samsung"
for rev in 02 04 06; do
    name="msm8998-sec-gts4lwifi-r$rev"
    cp "$samsung/arch/arm64/boot/dts/samsung/$name.dts" "$donor/arch/arm64/boot/dts/samsung/"
    dtc -I dts -O dtb -o "$dest/$name.dtb" "$donor/arch/arm64/boot/dts/samsung/$name.dts" \
        2> "$dest/$name.dtc.log"
    fdtget -t s "$dest/$name.dtb" / model
    fdtget -t x "$dest/$name.dtb" / qcom,msm-id
    fdtget -t x "$dest/$name.dtb" / qcom,board-id
done
add_line arch/arm64/boot/dts/Makefile 'dts-dirs += samsung'
# The existing dts Makefile calculates subdir-y before its last line.
# Insert the Samsung directory before that assignment instead.
sed -i '/^dts-dirs += samsung$/d; /^subdir-y[[:space:]]*:=/i dts-dirs += samsung' \
    "$donor/arch/arm64/boot/dts/Makefile"
cat > "$donor/arch/arm64/boot/dts/samsung/Makefile" <<'MAKE'
dtb-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += msm8998-sec-gts4lwifi-r02.dtb \
    msm8998-sec-gts4lwifi-r04.dtb msm8998-sec-gts4lwifi-r06.dtb
always := $(dtb-y)
MAKE
cp "$samsung/arch/arm64/configs/gts4lwifi_defconfig" "$donor/arch/arm64/configs/gts4lwifi_migration_defconfig"
# Use the donor's native 4.14 memory, scheduler, KGSL and ION implementations.
# Try its explicit pre-4.14 userspace compatibility settings.
cd "$donor"
export ARCH=arm64
export CROSS_COMPILE="$TOOLCHAIN/bin/aarch64-linux-gnu-"
test -x "${CROSS_COMPILE}gcc"
"${CROSS_COMPILE}gcc" --version | tee -a "$dest/manifest.txt"
# Preserve the imported source changes for reproducible review, without copying the kernel tree.
git add -A
git diff --cached --stat > "$dest/source-diff-stat.txt"
git diff --cached --name-status > "$dest/source-diff-files.txt"
make O="$out" HOSTCC="gcc -fcommon" gts4lwifi_migration_defconfig
scripts/config --file "$out/.config" \
    --enable ARCH_QCOM --enable ARCH_MSM8998 \
    --enable SEC_GTS4LWIFI_PROJECT --enable MACH_GTS4LWIFI_XX --enable DRV_SAMSUNG \
    --enable SEC_EXT --enable SEC_SYSFS --enable MFD_S2MU004 \
    --enable QCOM_KGSL --disable QCOM_KGSL_LEGACY --enable QCOM_KGSL_OLD_BINARIES_COMPAT \
    --enable ION --enable ION_LEGACY --enable ION_SYSTEM_HEAP \
    --enable FB_MSM --enable FB_MSM_MDSS --enable FB_MSM_MDSS_SAMSUNG \
    --enable PANEL_ANA38401_AMSA05RB01_WQXGA \
    --enable TOUCHSCREEN_FTS1BA90A --enable TOUCHSCREEN_SYNAPTICS_I2C_DSX2 \
    --enable INPUT_WACOM --enable EPEN_WACOM_W9019 \
    --enable IKCONFIG --enable IKCONFIG_PROC --enable ZRAM \
    --disable ZSWAP --disable VNSWAP \
    --disable ARCH_ONEPLUS_CHEESEBURGER --disable ARCH_ONEPLUS_DUMPLING \
    --disable BUILD_QCOM_REFERENCE_PLATFORMS --disable BUILD_ARM64_APPENDED_DTB_IMAGE \
    --disable LOCALVERSION_AUTO --set-str LOCALVERSION "-gts4l-m0"
# Aarch32 vDSO is optional for this compile-only test if no cross compiler is installed.
if command -v arm-linux-gnueabi-gcc >/dev/null; then
    export CROSS_COMPILE_ARM32=arm-linux-gnueabi-
elif command -v arm-linux-gnueabihf-gcc >/dev/null; then
    export CROSS_COMPILE_ARM32=arm-linux-gnueabihf-
else
    scripts/config --file "$out/.config" --disable COMPAT_VDSO
    echo 'compat_vdso=disabled for this trial: ARM32 toolchain unavailable' >> "$dest/manifest.txt"
fi
make O="$out" HOSTCC="gcc -fcommon" olddefconfig
cp "$out/.config" "$dest/kernel.config"
# Record every original enabled setting that was not preserved.
# This includes legitimate removals/renames and unported drivers.
grep -E '^CONFIG_[A-Za-z0-9_]+=(y|m)$' "$samsung/arch/arm64/configs/gts4lwifi_defconfig" | sort > "$dest/samsung-enabled.txt"
grep -E '^CONFIG_[A-Za-z0-9_]+=(y|m)$' "$out/.config" | sort > "$dest/migration-enabled.txt"
comm -23 "$dest/samsung-enabled.txt" "$dest/migration-enabled.txt" > "$dest/config-not-preserved.txt"
for opt in ARCH_MSM8998 SEC_GTS4LWIFI_PROJECT QCOM_KGSL QCOM_KGSL_OLD_BINARIES_COMPAT ION ION_LEGACY FB_MSM_MDSS FB_MSM_MDSS_SAMSUNG PANEL_ANA38401_AMSA05RB01_WQXGA TOUCHSCREEN_FTS1BA90A INPUT_WACOM EPEN_WACOM_W9019 BATTERY_SAMSUNG BATTERY_SAMSUNG_V2 MFD_S2MU004 SCSI_UFS_QCOM ANDROID_BINDER_IPC ZRAM MEMCG PSI; do
    if grep -Fxq "CONFIG_$opt=y" "$out/.config"; then
        printf '%s=enabled\n' "$opt"
    else
        printf '%s=MISSING_OR_NOT_BUILT_IN\n' "$opt"
    fi
done | tee "$dest/critical-config.txt"
# Keep compiling independent objects after an error to expose integration blockers.
jobs="$(nproc)"
if (( jobs > 24 )); then jobs=24; fi
make O="$out" HOSTCC="gcc -fcommon" -k -j"$jobs" Image.gz
cp "$out/arch/arm64/boot/Image.gz" "$dest/Image.gz"
cat "$dest/Image.gz" "$dest/msm8998-sec-gts4lwifi-r02.dtb" "$dest/msm8998-sec-gts4lwifi-r04.dtb" "$dest/msm8998-sec-gts4lwifi-r06.dtb" > "$dest/Image.gz-dtb"
# Even successful linking does not establish panel, power or vendor ABI compatibility.
# No AK3 installer or boot image is produced at M0.
(cd "$dest"; sha256sum Image.gz Image.gz-dtb *.dtb kernel.config > SHA256SUMS)
