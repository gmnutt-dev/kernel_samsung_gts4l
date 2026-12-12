#!/usr/bin/env bash
set -euo pipefail
dest="$(realpath "$1")"
report="$dest/summary"
mkdir -p "$report" "$dest/package"
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
src="$ram/stability-v45/src"
out="$ram/stability-v45/out"
prior="$ARTIFACT_ROOT/incremental-49022771783-1/summary"
cache="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream"
repo="$cache/reconciled-releases.git"
candidate=b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b
tree=b7ac6c9d2a80a0d9059176285bef3efb0934ded2
baseline=a406e24bc2db97c56c20b01b05a94916175f70f4
ref=refs/heads/integrated/v4.5-s45c
akcommit=41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1
exec 9>"$ram/merge.lock"
flock 9
test "$(git -C "$src" rev-parse HEAD)" = "$candidate"
test "$(git -C "$src" rev-parse HEAD^{tree})" = "$tree"
test "$(git -C "$src" rev-parse HEAD^)" = "$baseline"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-b45i)" = "$baseline"
grep -qx "candidate=$candidate" "$prior/manifest.txt"
grep -qx "candidate_tree=$tree" "$prior/manifest.txt"
for item in config_unchanged=1 compile_exit=0 image_validation=passed pointer_warning_gate=passed logic_warning_gate=passed last_phase=complete exit_code=0; do
    grep -qx "$item" "$prior/result.txt"
done
(
    cd "$out"
    sha256sum -c <<'HASHES'
cf1e3fbdcaf0ac8e3b5b7567d360572781ab247ccea0b33c49f7478cb860f23b  arch/arm64/boot/Image.gz
456a93c3939f65239b4202a85e357ac9d45a37ccc2df0d723101c724127cecb3  arch/arm64/boot/Image.gz-dtb
HASHES
) | tee "$report/build-verification.txt"
# vmlinux is not used by this installer. Record its independent discrepancy
# rather than accepting it as a verified build artifact or discarding the
# two already authenticated flash payloads.
expected_elf=6e4f4c5a62ab7a2588ec48ff434afa82f31d4103104846c63bf0a2e686f0f009
actual_elf=missing
if [[ -f "$out/vmlinux" ]]; then
    actual_elf="$(sha256sum "$out/vmlinux" | cut -d' ' -f1)"
fi
elf_status=mismatch
if [[ "$actual_elf" = "$expected_elf" ]]; then elf_status=match; fi
printf 'vmlinux_expected=%s\nvmlinux_actual=%s\nvmlinux_status=%s\nvmlinux_packaged=no\n' \
    "$expected_elf" "$actual_elf" "$elf_status" | tee "$report/vmlinux-discrepancy.txt"
cmp "$out/.config" "$prior/kernel.config"
gzip -t "$out/arch/arm64/boot/Image.gz"
# Persist the successful exact tree without changing the B45i baseline.
case "$(findmnt -n -o FSTYPE -T "$repo")" in
    ""|tmpfs|ramfs|devtmpfs) exit 1;;
esac
if git -C "$repo" show-ref --verify --quiet "$ref"; then
    test "$(git -C "$repo" rev-parse "$ref")" = "$candidate"
else
    git -C "$repo" fetch --no-tags "$src" "$candidate"
    test "$(git -C "$repo" rev-parse "$candidate^{tree}")" = "$tree"
    git -C "$repo" fsck --connectivity-only --no-dangling "$candidate"
    git -C "$repo" update-ref "$ref" "$candidate" ""
fi
test "$(git -C "$repo" rev-parse "$ref^{tree}")" = "$tree"
git -C "$repo" fsck --connectivity-only --no-dangling "$candidate"
# Use a fresh copy of the same pinned AK3 release as the working Stage8 package.
ak="$(mktemp -d "$dest/ak3.XXXXXXXX")"
git init -q "$ak"
git -C "$ak" fetch --depth=1 https://github.com/osm0sis/AnyKernel3.git "$akcommit"
git -C "$ak" checkout --detach FETCH_HEAD
test "$(git -C "$ak" rev-parse HEAD)" = "$akcommit"
rm -rf "$ak/.git" "$ak/.github" "$ak/ramdisk" "$ak/patch" "$ak/modules"
cp "$GITHUB_WORKSPACE/migration/incremental/anykernel-d45a.sh" "$ak/anykernel.sh"
cp "$out/arch/arm64/boot/Image.gz" "$ak/Image.gz"
# D45a deliberately carries only the verified bare kernel, no DTBs.
(cd "$ak" && sha256sum Image.gz > kernel.sha256 && sha256sum -c kernel.sha256)
test ! -e "$ak/candidate.kernel_dtb"
# Ensure no competing kernel payload or separate DTB partition image exists.
for f in Image Image.gz-dtb Image-dtb zImage zImage-dtb dt dt.img dtb dtb.img dtbo.img vendor_boot.img; do
    test ! -e "$ak/$f"
done
test -s "$ak/tools/ak3-core.sh"
test -s "$ak/META-INF/com/google/android/update-binary"
sh -n "$ak/anykernel.sh"
printf 'EXPERIMENTAL SM-T830 ONLY. Back up boot off-device and confirm recovery/Download Mode before flash. No runtime validation. No modules included.\nsource=%s\ntree=%s\nAK3=%s\nBare kernel hash matched Run 125. Original installed DTBs retained. vmlinux is not packaged.\n' "$candidate" "$tree" "$akcommit" > "$ak/BUILD-INFO.txt"
zipfile="$dest/package/TabS4-Linux4.5-D45a-OriginalDTB-SM-T830-AK3.zip"
(cd "$ak" && zip -qr "$zipfile" .)
unzip -t "$zipfile" > "$report/zip-validation.txt"
unzip -Z1 "$zipfile" | grep -qx anykernel.sh
unzip -Z1 "$zipfile" | grep -qx Image.gz
if unzip -Z1 "$zipfile" | grep -Eq '(^|/)(candidate\.kernel_dtb|kernel_dtb|Image\.gz-dtb|dtb\.img|dtbo\.img)
(cd "$dest/package" && sha256sum "$(basename "$zipfile")") > "$report/package-sha256.txt"
cp "$ak/kernel.sha256" "$report/"
cp "$ak/BUILD-INFO.txt" "$report/"
printf 'source_checkpoint=%s\nsource_verified=1\ndtb_policy=retain_existing\nak3_validation=passed\n' "$ref" | tee "$report/result.txt"
cat "$report/package-sha256.txt"
; then
    echo 'Unexpected DTB payload in kernel-only diagnostic ZIP' >&2
    exit 1
fi
(cd "$dest/package" && sha256sum "$(basename "$zipfile")") > "$report/package-sha256.txt"
cp "$ak/kernel.sha256" "$report/"
cp "$ak/BUILD-INFO.txt" "$report/"
printf 'source_checkpoint=%s\nsource_verified=1\ndtb_validation=passed\nak3_validation=passed\n' "$ref" | tee "$report/result.txt"
cat "$report/package-sha256.txt"
