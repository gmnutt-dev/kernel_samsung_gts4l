#!/usr/bin/env bash
# B45b: compile the exact verified R45cz checkpoint, without replaying
# the migration, tuning memory, changing source, or making a flashable image.
set -euo pipefail
dest="$(realpath "$1")"
report="$dest/summary"
mkdir -p "$report"
printf 'UNVALIDATED BUILD DIAGNOSTIC. DO NOT FLASH.\n' > "$report/DO-NOT-FLASH.txt"
phase=preflight
finish() {
    local rc=$?
    set +e
    if [[ -f "$report/compile.log" ]]; then
        grep -nE 'fatal error:|error:|undefined reference|multiple definition|No rule to make target|Error [0-9]+|internal compiler error|Error:|Killed|Cannot use CONFIG_' "$report/compile.log" > "$report/compiler-errors.txt" || true
    fi
    printf 'last_phase=%s\nexit_code=%s\n' "$phase" "$rc" >> "$report/result.txt"
    cat "$report/result.txt"
}
trap finish EXIT
base=a6ddd116ae518389c81811fdde7e134a448c2548
upstream=b562e44f507e863c6792946e4e1b1449fbbac85d
checkpoint=4ae9dadbca42b3803a178ce44a3bdf205c2452a9
tree=05d9ad8b52b0cf736099151cfadc86a08fcf85bc
ref=refs/heads/reconciled/v4.5-r45cz
defconfig=gts4lwifi_defconfig
cache_root="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream"
checkpoint_repo="$cache_root/reconciled-releases.git"
test "$(git -C "$checkpoint_repo" rev-parse --is-bare-repository)" = true
case "$(findmnt -n -o FSTYPE -T "$checkpoint_repo")" in
    ""|tmpfs|ramfs|devtmpfs) echo "Persistent checkpoint required" >&2; exit 1;;
esac
test "$(git -C "$checkpoint_repo" rev-parse "$ref")" = "$checkpoint"
test "$(git -C "$checkpoint_repo" rev-parse "$ref^{tree}")" = "$tree"
test "$(git -C "$checkpoint_repo" rev-parse "$ref^1")" = "$base"
test "$(git -C "$checkpoint_repo" rev-parse "$ref^2")" = "$upstream"
git -C "$checkpoint_repo" fsck --connectivity-only --no-dangling "$checkpoint"
test "$(findmnt -n -o FSTYPE -T "$dest")" = tmpfs
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
mkdir -p "$ram"
test "$(findmnt -n -o FSTYPE -T "$ram")" = tmpfs
exec 9>"$ram/merge.lock"
flock 9
work="$ram/compile-v45"
src="$work/src"
out="$work/out"
baseline_out="$work/baseline-config"
mkdir -p "$src"
if [[ ! -d "$src/.git" ]]; then git init -q "$src"; fi
git -C "$src" config --local core.autocrlf false
git -C "$src" config --local core.filemode true
if ! git -C "$src" cat-file -e "$checkpoint^{commit}" 2>/dev/null; then
    git -C "$src" fetch --no-tags --update-shallow "$checkpoint_repo" "$ref"
fi
git -C "$src" update-ref "$ref" "$checkpoint"
test "$(git -C "$src" rev-parse "$ref^{tree}")" = "$tree"
test "$(git -C "$src" rev-parse "$ref^1")" = "$base"
test "$(git -C "$src" rev-parse "$ref^2")" = "$upstream"
git -C "$src" merge-base --is-ancestor "$upstream" "$checkpoint"
git -C "$src" checkout --detach --force "$checkpoint"
git -C "$src" clean -fdx
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" write-tree)" = "$tree"
test "$(git -C "$src" rev-parse "$checkpoint:arch/arm64/configs/$defconfig")" = a16c0e22b54f048f97ba8f63bab88e1fc8370e05
test "$(git -C "$src" rev-parse "$base:arch/arm64/configs/$defconfig")" = a16c0e22b54f048f97ba8f63bab88e1fc8370e05
cross="$TOOLCHAIN/bin/aarch64-linux-gnu-"
test -x "$TOOLCHAIN/bin/aarch64-linux-gnu-gcc"
"$TOOLCHAIN/bin/aarch64-linux-gnu-gcc" --version > "$report/toolchain.txt"
grep -q '6\.5\.0' "$report/toolchain.txt"
export PATH="$TOOLCHAIN/bin:$PATH"
export ARCH=arm64 CROSS_COMPILE="$cross"
# Preserve the historical compiler; document the identical LTO adjustment.
jobs="$(nproc)"
if (( jobs > 24 )); then jobs=24; fi
printf 'checkpoint=%s\ntree=%s\nvendor_parent=%s\nupstream_parent=%s\ndefconfig=%s\njobs=%s\nworkflow_head=%s\n' "$checkpoint" "$tree" "$base" "$upstream" "$defconfig" "$jobs" "$GITHUB_SHA" > "$report/manifest.txt"
printf 'checkpoint_verified=1\n' > "$report/result.txt"
head -n 6 "$src/Makefile" > "$report/source-version.txt"

phase=source-audit
# Record whitespace diagnostics and all marker-like lines. Documentation
# can legitimately contain examples, so only known merge labels block the build.
rc=0
git -C "$src" diff --check "$upstream" "$checkpoint" -- > "$report/diff-check.txt" || rc=$?
printf 'diff_check_exit=%s\n' "$rc" >> "$report/result.txt"
rc=0
git -C "$src" grep -n -I -E '^(<<<<<<< |[|]{7} |>>>>>>> )' "$checkpoint" -- > "$report/marker-candidates.txt" || rc=$?
test "$rc" -le 1
if grep -E ':([0-9]+:)?(<<<<<<< HEAD|[|]{7} parent of [0-9a-f]+|>>>>>>> [0-9a-f]+ \(Cumulative upstream release delta)' "$report/marker-candidates.txt" > "$report/actual-merge-markers.txt"; then
    echo 'Unresolved replay markers found' >&2
    exit 1
fi
printf 'source_marker_gate=passed\n' >> "$report/result.txt"
git -C "$src" diff --name-status --no-renames "$upstream" "$checkpoint" -- > "$report/upstream-differences.tsv"

# A clean output directory for each attempt; only these dedicated build
# directories are removed. Persistent caches and the replay tree are untouched.
rm -rf -- "$out" "$baseline_out"
mkdir -p "$out" "$baseline_out"
# Apply identical GCC compatibility settings to both generated configs.
configure_gcc() {
    local config_out="$1" label="$2"
    cp "$config_out/.config" "$report/$label-raw.config"
    bash "$src/scripts/config" --file "$config_out/.config" \
        --disable LTO_CLANG --disable THINLTO --enable LTO_NONE
    make -C "$src" O="$config_out" olddefconfig 2>&1 | tee "$report/$label-gcc-config.log"
    grep -qx 'CONFIG_LTO_NONE=y' "$config_out/.config"
    if grep -Eq '^CONFIG_(LTO|LTO_CLANG|THINLTO)=y$' "$config_out/.config"; then
        echo "Unexpected LTO option enabled in GCC build: $label" >&2
        return 1
    fi
    python3 "$src/scripts/diffconfig" "$report/$label-raw.config" "$config_out/.config" > "$report/$label-toolchain-adjustments.txt"
}
printf 'toolchain_config_policy=GCC-LTO_NONE\n' >> "$report/result.txt"
phase=baseline-config
git -C "$src" checkout --detach --force "$base"
git -C "$src" clean -fdx
make -C "$src" O="$baseline_out" "$defconfig" 2>&1 | tee "$report/baseline-config.log"
configure_gcc "$baseline_out" vendor
cp "$baseline_out/.config" "$report/vendor-generated.config"
git -C "$src" checkout --detach --force "$checkpoint"
git -C "$src" clean -fdx
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" write-tree)" = "$tree"
phase=merged-config
make -C "$src" O="$out" "$defconfig" 2>&1 | tee "$report/config.log"
configure_gcc "$out" merged
cp "$out/.config" "$report/kernel.config"
make -s -C "$src" O="$out" kernelrelease > "$report/kernelrelease.txt" 2> "$report/kernelrelease.stderr"
python3 "$src/scripts/diffconfig" "$report/vendor-generated.config" "$report/kernel.config" > "$report/config-diff.txt"
python3 - "$report" <<'PY'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
def read(path):
    result = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r'(CONFIG_[A-Za-z0-9_]+)=(.*)', line)
        if m:
            result[m[1]] = m[2]
        else:
            m = re.fullmatch(r'# (CONFIG_[A-Za-z0-9_]+) is not set', line)
            if m:
                result[m[1]] = 'n'
    return result
old, new = map(read, (p/'vendor-generated.config', p/'kernel.config'))
critical = '''ARM64 ARCH_MSM8998 SEC_GTS4LWIFI_PROJECT MACH_GTS4LWIFI_XX COMPAT ANDROID_BINDER_IPC ANDROID_BINDERFS IKCONFIG IKCONFIG_PROC SWAP ZRAM PSI CGROUPS MEMCG MEMCG_SWAP CGROUP_BPF SCHEDTUNE QCOM_KGSL ARM_SMMU MSM_SMEM MSM_SMP2P SCSI_UFSHCD SCSI_UFS_QCOM MMC_SDHCI_MSM CFG80211 WLAN USB_DWC3 USB_DWC3_QCOM EXT4_FS F2FS_FS EXFAT_FS BUILD_ARM64_APPENDED_DTB_IMAGE IMG_GZ_DTB RANDOMIZE_BASE RELOCATABLE MODULES MODVERSIONS ZSWAP DIRECT_RECLAIM_FILE_PAGES_ONLY LTO LTO_CLANG LTO_NONE THINLTO'''.split()
changes = []
rows = ['symbol\tvendor\tmerged\tstatus']
for name in critical:
    k = 'CONFIG_' + name
    a, b = old.get(k, 'absent'), new.get(k, 'absent')
    status = 'unchanged' if a == b else 'changed'
    if a != b:
        changes.append(k)
    rows.append(f'{k}\t{a}\t{b}\t{status}')
(p/'critical-config.tsv').write_text('\n'.join(rows)+'\n')
(p/'critical-config-changes.txt').write_text('\n'.join(changes)+('\n' if changes else ''))
with (p/'result.txt').open('a') as f:
    f.write(f'critical_config_changes={len(changes)}\n')
PY
# Continue even if configuration drift is detected, to collect compiler
# diagnostics. Such a result cannot pass the integration gate.
phase=compile
rc=0
make -C "$src" O="$out" -k -j"$jobs" Image.gz-dtb 2>&1 | tee "$report/compile.log" || rc=$?
printf 'compile_exit=%s\n' "$rc" >> "$report/result.txt"
cp "$out/.config" "$report/kernel.config"
if (( rc != 0 )); then exit "$rc"; fi
phase=output-validation
test -s "$out/arch/arm64/boot/Image.gz"
test -s "$out/arch/arm64/boot/Image.gz-dtb"
gzip -t "$out/arch/arm64/boot/Image.gz"
test "$(stat -c %s "$out/arch/arm64/boot/Image.gz-dtb")" -gt "$(stat -c %s "$out/arch/arm64/boot/Image.gz")"
cmp -n "$(stat -c %s "$out/arch/arm64/boot/Image.gz")" "$out/arch/arm64/boot/Image.gz" "$out/arch/arm64/boot/Image.gz-dtb"
test -s "$out/vmlinux"
"$TOOLCHAIN/bin/aarch64-linux-gnu-readelf" -h "$out/vmlinux" > "$report/vmlinux-header.txt"
grep -q 'AArch64' "$report/vmlinux-header.txt"
test -z "$(git -C "$src" status --porcelain --untracked-files=no)"
# Record hashes, but leave the binaries on the runner. This phase is not
# intended to produce flashable packages or to authorize a device test.
sha256sum "$out/arch/arm64/boot/Image.gz" "$out/arch/arm64/boot/Image.gz-dtb" "$out/vmlinux" > "$report/image-sha256.txt"
printf 'image_validation=passed\n' >> "$report/result.txt"
phase=config-gate
test ! -s "$report/critical-config-changes.txt"
printf 'integration_build_gate=passed\n' >> "$report/result.txt"
phase=complete
