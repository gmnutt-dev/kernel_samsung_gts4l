#!/usr/bin/env bash
set -Eeuo pipefail
trap 'rc=$?; printf "ERROR: packaging line %s (exit %s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2; exit "$rc"' ERR
dest="$(realpath "$1")"
report="$dest/summary"
mkdir -p "$report" "$dest/package"
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
src="$ram/stability-v45-s45d/src"
out="$ram/stability-v45-s45d/out"
prior="$ARTIFACT_ROOT/incremental-49029316233-1/summary"
repo="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream/reconciled-releases.git"
candidate=239c7714ec338d4293f6c5e1bbd6f5dc47c8b393
parent=b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b
baseline=a406e24bc2db97c56c20b01b05a94916175f70f4
ref=refs/heads/integrated/v4.5-s45d-49029316233-1
akcommit=41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1
exec 9>"$ram/merge.lock"
flock 9
printf "Run 130 manifest and result preflight:\n"
for file in manifest.txt result.txt image-sha256.txt; do
    test -s "$prior/$file"
    printf "\n--- %s ---\n" "$file"
    cat "$prior/$file"
    cp "$prior/$file" "$report/build-$file"
done
printf "\nPersistent refs and working tree:\n"
for check in "$ref" refs/heads/integrated/v4.5-b45i refs/heads/integrated/v4.5-s45c; do
    printf "%s " "$check"
    git -C "$repo" rev-parse "$check"
done
git -C "$src" rev-parse HEAD HEAD^{tree}
tree="$(git -C "$repo" rev-parse "$ref^{tree}")"
python3 - "$prior" "$tree" <<'PY'
import pathlib,sys
prior=pathlib.Path(sys.argv[1])
def read_fields(name):
    fields={}
    for line in (prior/name).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        key,sep,value=line.partition("=")
        if not sep or key in fields:
            raise SystemExit(f"Malformed or duplicate field in {name}: {line!r}")
        fields[key]=value.strip(" \t")
    return fields
expected={"baseline":"a406e24bc2db97c56c20b01b05a94916175f70f4","parent":"b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b","candidate":"239c7714ec338d4293f6c5e1bbd6f5dc47c8b393","candidate_tree":"3dbaafb4995f7aa4bd14507fa172002e19137d33","workflow_head":"4e3089b859ebf5e4400df49f58e3ce3c0cb56f69"}
actual=read_fields("manifest.txt")
for key,value in expected.items():
    if actual.get(key)!=value:
        raise SystemExit(f"Manifest {key}: expected {value!r}, got {actual.get(key)!r}")
    print(f"Manifest {key}: verified")
if sys.argv[2]!=expected["candidate_tree"]:
    raise SystemExit("Persistent candidate tree differs from verified manifest")
gates={"baseline_verified":"1","s45c_tree_verified":"1","repair_files":"2","config_unchanged":"1","compile_exit":"0","image_validation":"passed","pointer_warning_gate":"passed","logic_warning_gate":"passed","checkpoint_verified":"1","last_phase":"complete","exit_code":"0","source_checkpoint":"refs/heads/integrated/v4.5-s45d-49029316233-1"}
actual=read_fields("result.txt")
for key,value in gates.items():
    if actual.get(key)!=value:
        raise SystemExit(f"Result {key}: expected {value!r}, got {actual.get(key)!r}")
print("Run 130 build result gates verified")
PY
test "$(git -C "$repo" rev-parse "$ref")" = "$candidate"
test "$(git -C "$repo" rev-parse "$candidate^")" = "$parent"
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-b45i)" = "$baseline"
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-s45c)" = "$parent"
git -C "$repo" fsck --connectivity-only --no-dangling "$candidate"
test "$(git -C "$src" rev-parse HEAD)" = "$candidate"
test "$(git -C "$src" rev-parse HEAD^{tree})" = "$tree"
test -z "$(git -C "$src" status --porcelain)"
for name in arch/arm64/boot/Image.gz arch/arm64/boot/Image.gz-dtb; do
    hash="$(awk -v f="$name" -v a="$out/$name" '$2==f || $2==a {print $1}' "$prior/image-sha256.txt")"
    [[ "$hash" =~ ^[a-f0-9]{64}$ ]]
    printf '%s  %s\n' "$hash" "$name"
done > "$report/expected-flash-sha256.txt"
(cd "$out" && sha256sum -c "$report/expected-flash-sha256.txt") | tee "$report/build-verification.txt"
expected_elf="$(awk -v f="$out/vmlinux" '$2==f || $2=="vmlinux" {print $1}' "$prior/image-sha256.txt")"
[[ "$expected_elf" =~ ^[a-f0-9]{64}$ ]]
actual_elf=missing
if [[ -f "$out/vmlinux" ]]; then actual_elf="$(sha256sum "$out/vmlinux" | cut -d' ' -f1)"; fi
elf_status=mismatch
if [[ "$actual_elf" = "$expected_elf" ]]; then elf_status=match; fi
printf 'vmlinux_expected=%s\nvmlinux_actual=%s\nvmlinux_status=%s\nvmlinux_packaged=no\n' "$expected_elf" "$actual_elf" "$elf_status" | tee "$report/vmlinux-status.txt"
cmp "$out/.config" "$prior/kernel.config"
gzip -t "$out/arch/arm64/boot/Image.gz"
cp "$prior/manifest.txt" "$report/build-manifest.txt"
cp "$prior/image-sha256.txt" "$report/build-image-sha256.txt"
cp "$prior/result.txt" "$report/build-result.txt"
# Use a fresh copy of the same pinned AK3 release as the working Stage8 package.
ak="$(mktemp -d "$dest/ak3.XXXXXXXX")"
git init -q "$ak"
git -C "$ak" fetch --depth=1 https://github.com/osm0sis/AnyKernel3.git "$akcommit"
git -C "$ak" checkout --detach FETCH_HEAD
test "$(git -C "$ak" rev-parse HEAD)" = "$akcommit"
rm -rf "$ak/.git" "$ak/.github" "$ak/ramdisk" "$ak/patch" "$ak/modules"
cp "$GITHUB_WORKSPACE/migration/incremental/anykernel-d45b.sh" "$ak/anykernel.sh"
cp "$out/arch/arm64/boot/Image.gz" "$ak/Image.gz"
# This diagnostic carries only the exact bare kernel from Run 130.
(cd "$ak" && sha256sum -c <<'HASHES'
0c2b296b2fb0448e0ba5133a43a10b9fc5bf4294838dc1a0897efe28bf9e8e58  Image.gz
HASHES
)
(cd "$ak" && sha256sum Image.gz > kernel.sha256)
for f in Image Image.gz-dtb Image-dtb zImage zImage-dtb dt dt.img dtb dtb.img dtbo.img vendor_boot.img candidate.kernel_dtb kernel_dtb; do
    test ! -e "$ak/$f"
done
test -s "$ak/tools/ak3-core.sh"
test -s "$ak/META-INF/com/google/android/update-binary"
sh -n "$ak/anykernel.sh"
printf 'EXPERIMENTAL SM-T830 ONLY. Restore known-working 4.4 boot before install. Back up boot off-device before reboot.\nsource=%s\ntree=%s\nAK3=%s\nBare kernel matches Run 130. Original 4.4 DTBs are retained as repack input. Standard AK3 Magisk handling remains enabled. No DTB payload, modules or runtime validation.\n' "$candidate" "$tree" "$akcommit" > "$ak/BUILD-INFO.txt"
zipfile="$dest/package/TabS4-Linux4.5-D45b-OriginalDTB-SM-T830-AK3.zip"
(cd "$ak" && zip -qr "$zipfile" .)
unzip -t "$zipfile" > "$report/zip-validation.txt"
unzip -Z1 "$zipfile" > "$report/zip-entries.txt"
for entry in anykernel.sh Image.gz kernel.sha256; do
    grep -Fqx "$entry" "$report/zip-entries.txt"
done
if grep -E '(^|/)(candidate\.kernel_dtb|kernel_dtb|Image\.gz-dtb|Image-dtb|dtb\.img|dtbo\.img|dt\.img|vendor_boot\.img)$' "$report/zip-entries.txt"; then
    echo "Unexpected DTB or secondary image in kernel-only diagnostic" >&2
    exit 1
fi
unzip -p "$zipfile" Image.gz | sha256sum > "$report/zip-kernel-sha256.txt"
test "$(cut -d' ' -f1 "$report/zip-kernel-sha256.txt")" = 0c2b296b2fb0448e0ba5133a43a10b9fc5bf4294838dc1a0897efe28bf9e8e58
(cd "$dest/package" && sha256sum "$(basename "$zipfile")") > "$report/package-sha256.txt"
cp "$ak/kernel.sha256" "$report/"
cp "$ak/BUILD-INFO.txt" "$report/"
printf 'source_checkpoint=%s\nsource_verified=1\ndtb_policy=retain_existing_input\nno_dtb_payload=1\nak3_validation=passed\n' "$ref" | tee "$report/result.txt"
cat "$report/package-sha256.txt"
