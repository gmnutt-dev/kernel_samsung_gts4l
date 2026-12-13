#!/usr/bin/env bash
set -Eeuo pipefail
trap 'rc=$?; printf "ERROR: packaging line %s (exit %s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2; exit "$rc"' ERR
dest="$(realpath "$1")"
report="$dest/summary"
mkdir -p "$report" "$dest/package"
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
src="$ram/stability-v45-s45e/src"
out="$ram/stability-v45-s45e/out"
prior="$ARTIFACT_ROOT/incremental-49045641494-1/summary"
repo="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream/reconciled-releases.git"
parent=b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b
baseline=a406e24bc2db97c56c20b01b05a94916175f70f4
ref=refs/heads/integrated/v4.5-s45e-49045641494-1
akcommit=41f04bdb4ee30a44e429c2c1131d5e8bb32b15f1
exec 9>"$ram/merge.lock"
flock 9
candidate="$(git -C "$repo" rev-parse "$ref")"
printf "Run 136 manifest and result preflight:\n"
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
python3 - "$prior" "$tree" "$candidate" <<'PY'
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
expected={"baseline":"a406e24bc2db97c56c20b01b05a94916175f70f4","parent":"b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b","candidate":sys.argv[3],"candidate_tree":sys.argv[2],"workflow_head":"64fdaaae37202fb2d87e15904a116609481d6ebb"}
actual=read_fields("manifest.txt")
for key,value in expected.items():
    if actual.get(key)!=value:
        raise SystemExit(f"Manifest {key}: expected {value!r}, got {actual.get(key)!r}")
    print(f"Manifest {key}: verified")
gates={"baseline_verified":"1","s45c_tree_verified":"1","repair_files":"1","config_unchanged":"1","compile_exit":"0","image_validation":"passed","pointer_warning_gate":"passed","logic_warning_gate":"passed","checkpoint_verified":"1","last_phase":"complete","exit_code":"0","source_checkpoint":"refs/heads/integrated/v4.5-s45e-49045641494-1"}
actual=read_fields("result.txt")
for key,value in gates.items():
    if actual.get(key)!=value:
        raise SystemExit(f"Result {key}: expected {value!r}, got {actual.get(key)!r}")
print("Run 136 build result gates verified")
PY
test "$(git -C "$repo" rev-parse "$ref")" = "$candidate"
test "$(git -C "$repo" rev-parse "$candidate^")" = "$parent"
test "$(git -C "$repo" diff --name-only "$parent" "$candidate")" = security/pfe/pfk.c
test "$(git -C "$repo" rev-parse "$candidate:security/pfe/pfk.c")" = 05cfe883febbf9e789f50000f49f08e193589105
test "$(git -C "$repo" rev-parse "$candidate:kernel/sched/psi.c")" = 72f9b8ab233301f7e9df35f8db100b92c535f8be
test "$(git -C "$repo" rev-parse "$parent^{tree}")" = b7ac6c9d2a80a0d9059176285bef3efb0934ded2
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
cp "$GITHUB_WORKSPACE/migration/incremental/anykernel-s45e.sh" "$ak/anykernel.sh"
cp "$out/arch/arm64/boot/Image.gz" "$ak/Image.gz"
# Extract and validate each FDT against the individually compiled Samsung DTBs.
python3 - "$out" "$ak" "$report" <<'PY'
import pathlib,struct,sys,hashlib
out,ak,report=map(pathlib.Path,sys.argv[1:])
boot=out/'arch/arm64/boot'
gz=(boot/'Image.gz').read_bytes()
combined=(boot/'Image.gz-dtb').read_bytes()
assert combined.startswith(gz) and len(combined)>len(gz)
tail=combined[len(gz):]
expected={}
for rev in ('r02','r04','r06'):
    path=boot/'dts/samsung'/f'msm8998-sec-gts4lwifi-{rev}.dtb'
    data=path.read_bytes()
    assert data[:4]==b'\xd0\x0d\xfe\xed'
    assert struct.unpack_from('>I',data,4)[0]==len(data)
    expected[rev]=data
pos=0
seen=[]
rows=[]
while pos<len(tail):
    if tail[pos]==0:
        pos+=1
        continue
    assert tail[pos:pos+4]==b'\xd0\x0d\xfe\xed',pos
    length=struct.unpack_from('>I',tail,pos+4)[0]
    assert length>=40 and pos+length<=len(tail)
    data=tail[pos:pos+length]
    match=[rev for rev,v in expected.items() if v==data and rev not in seen]
    assert match,(pos,length)
    rev=match[0]
    seen.append(rev)
    rows.append(f'{rev}\t{length}\t{hashlib.sha256(data).hexdigest()}')
    pos+=length
assert sorted(seen)==sorted(expected),seen
(ak/'candidate.kernel_dtb').write_bytes(tail)
(report/'dtb-validation.tsv').write_text('revision\tbytes\tsha256\n'+'\n'.join(rows)+'\n')
PY
(cd "$ak" && sha256sum Image.gz candidate.kernel_dtb > kernel.sha256 && sha256sum -c kernel.sha256)
# Ensure no competing kernel payload or separate DTB partition image exists.
for f in Image Image.gz-dtb Image-dtb zImage zImage-dtb dt dt.img dtb dtb.img dtbo.img vendor_boot.img; do
    test ! -e "$ak/$f"
done
test -s "$ak/tools/ak3-core.sh"
test -s "$ak/META-INF/com/google/android/update-binary"
sh -n "$ak/anykernel.sh"
printf 'EXPERIMENTAL SM-T830 ONLY. Back up boot off-device and confirm recovery/Download Mode before flash. No runtime validation. No modules included.\nsource=%s\ntree=%s\nAK3=%s\nFlash payload hashes matched Run 136. vmlinux is not packaged.\n' "$candidate" "$tree" "$akcommit" > "$ak/BUILD-INFO.txt"
zipfile="$dest/package/TabS4-Linux4.5-S45e-SM-T830-AK3.zip"
(cd "$ak" && zip -qr "$zipfile" .)
unzip -t "$zipfile" > "$report/zip-validation.txt"
unzip -Z1 "$zipfile" > "$report/zip-entries.txt"
for entry in anykernel.sh Image.gz candidate.kernel_dtb; do
    grep -Fqx "$entry" "$report/zip-entries.txt"
done
(cd "$dest/package" && sha256sum "$(basename "$zipfile")") > "$report/package-sha256.txt"
unzip -p "$zipfile" Image.gz | sha256sum > "$report/zip-kernel-sha256.txt"
test "$(cut -d ' ' -f1 "$report/zip-kernel-sha256.txt")" = "$(awk '$2=="arch/arm64/boot/Image.gz" {print $1}' "$report/expected-flash-sha256.txt")"
unzip -p "$zipfile" candidate.kernel_dtb | sha256sum > "$report/zip-dtb-sha256.txt"
test "$(cut -d ' ' -f1 "$report/zip-dtb-sha256.txt")" = "$(awk '$2=="candidate.kernel_dtb" {print $1}' "$ak/kernel.sha256")"
cp "$ak/kernel.sha256" "$report/"
cp "$ak/BUILD-INFO.txt" "$report/"
printf 'source_checkpoint=%s\nsource_verified=1\ndtb_validation=passed\nak3_validation=passed\n' "$ref" | tee "$report/result.txt"
cat "$report/package-sha256.txt"
