#!/usr/bin/env bash
# S45f: diagnostic-only S45c boot trace and truthful embedded config.
set -euo pipefail
dest="$(realpath "$1")"
report="$dest/summary"
mkdir -p "$report"
printf 'UNVALIDATED STABILITY CANDIDATE. DO NOT FLASH.\n' > "$report/DO-NOT-FLASH.txt"
phase=preflight
finish() {
    local rc=$?
    set +e
    if [[ -f "$report/compile.log" ]]; then
        grep -n 'warning:' "$report/compile.log" > "$report/warnings.txt"
        grep -n -A5 -B2 'warning: .*incompatible pointer type' "$report/compile.log" > "$report/pointer-warning-context.txt"
        grep -nE 'fatal error:|error:|undefined reference|multiple definition|No rule to make target' "$report/compile.log" > "$report/compiler-errors.txt"
    fi
    printf 'last_phase=%s\nexit_code=%s\n' "$phase" "$rc" >> "$report/result.txt"
    cat "$report/result.txt"
}
trap finish EXIT
baseline=a406e24bc2db97c56c20b01b05a94916175f70f4
parent=b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b
parent_tree=b7ac6c9d2a80a0d9059176285bef3efb0934ded2
cache="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream"
repo="$cache/reconciled-releases.git"
archive="$cache/integrated-builds/v4.5-b45i"
ref=refs/heads/integrated/v4.5-b45i
parent_ref=refs/heads/integrated/v4.5-s45c
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
test "$(findmnt -n -o FSTYPE -T "$dest")" = tmpfs
exec 9>"$ram/merge.lock"
flock 9
test "$(git -C "$repo" rev-parse "$ref")" = "$baseline"
test "$(git -C "$repo" rev-parse "$ref^{tree}")" = 93ed1d7bee94c9bbe589551aa93f964041538469
(cd "$archive" && sha256sum -c SHA256SUMS) > "$report/baseline-integrity.txt"
# Preserve S45c before creating a separate scratch checkout.
if ! git -C "$repo" cat-file -e "$parent^{commit}" 2>/dev/null; then
    git -C "$repo" fetch --no-tags "$ram/stability-v45/src" "$parent"
fi
test "$(git -C "$repo" rev-parse "$parent^{tree}")" = "$parent_tree"
test "$(git -C "$repo" rev-parse "$parent^")" = "$baseline"
git -C "$repo" fsck --connectivity-only --no-dangling "$parent"
case "$(findmnt -n -o FSTYPE -T "$repo")" in ""|tmpfs|ramfs|devtmpfs) exit 1;; esac
if git -C "$repo" show-ref --verify --quiet "$parent_ref"; then
    test "$(git -C "$repo" rev-parse "$parent_ref")" = "$parent"
else
    git -C "$repo" update-ref "$parent_ref" "$parent" ""
fi
printf 'baseline_verified=1\ns45c_tree_verified=1\n' > "$report/result.txt"
work="$ram/stability-v45-s45f"
src="$work/src"
out="$work/out"
mkdir -p "$src"
test "$(findmnt -n -o FSTYPE -T "$work")" = tmpfs
if [[ ! -d "$src/.git" ]]; then git init -q "$src"; fi
git -C "$src" config --local core.autocrlf false
git -C "$src" config --local core.filemode true
if ! git -C "$src" cat-file -e "$parent^{commit}" 2>/dev/null; then
    git -C "$src" fetch --no-tags "$repo" "$parent_ref"
fi
git -C "$src" checkout --detach --force "$parent"
git -C "$src" clean -fdx
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" write-tree)" = "$parent_tree"
phase=repair
python3 "$GITHUB_WORKSPACE/migration/incremental/repair-s45f.py" "$src" | tee "$report/repair.log"
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only)" = "$(printf 'init/main.c\nkernel/Makefile\nsecurity/pfe/pfk.c')"
test "$(git -C "$src" rev-parse HEAD:kernel/sched/psi.c)" = 72f9b8ab233301f7e9df35f8db100b92c535f8be
git -C "$src" diff --binary > "$report/S45f.patch"
git -C "$src" add -u
candidate_tree=$(git -C "$src" write-tree)
candidate=$(printf 'S45f: instrument original S45c boot and PFK metadata without changing decisions\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$candidate_tree" -p "$parent")
git -C "$src" checkout --detach --force "$candidate"
test "$(git -C "$src" rev-parse HEAD^)" = "$parent"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD:kernel/sched/psi.c)" = 72f9b8ab233301f7e9df35f8db100b92c535f8be
printf 'baseline=%s\nparent=%s\ncandidate=%s\ncandidate_tree=%s\nworkflow_head=%s\n' "$baseline" "$parent" "$candidate" "$candidate_tree" "$GITHUB_SHA" > "$report/manifest.txt"
printf 'repair_files=3\n' >> "$report/result.txt"
phase=config
rm -rf -- "$out"
mkdir -p "$out"
export ARCH=arm64 CROSS_COMPILE="$TOOLCHAIN/bin/aarch64-linux-gnu-"
export PATH="$TOOLCHAIN/bin:$PATH"
"$TOOLCHAIN/bin/aarch64-linux-gnu-gcc" --version > "$report/toolchain.txt"
grep -q '6\.5\.0' "$report/toolchain.txt"
cp "$archive/kernel.config" "$out/.config"
make -C "$src" O="$out" olddefconfig 2>&1 | tee "$report/config.log"
python3 "$src/scripts/diffconfig" "$archive/kernel.config" "$out/.config" > "$report/config-diff.txt"
test ! -s "$report/config-diff.txt"
cp "$out/.config" "$report/kernel.config"
python3 - "$out/.config" <<'PY'
import pathlib,sys
cfg=pathlib.Path(sys.argv[1]).read_text().splitlines()
vals=dict(line.split("=",1) for line in cfg if line.startswith("CONFIG_") and "=" in line)
for key in ("CONFIG_ILLEGAL_POINTER_VALUE","CONFIG_ARM64","CONFIG_CPU_BIG_ENDIAN","CONFIG_SLUB","CONFIG_TRANSPARENT_HUGEPAGE"):
    print(f"{key}={vals.get(key, 'not set')}")
assert int(vals["CONFIG_ILLEGAL_POINTER_VALUE"], 0)==0xdead000000000000
assert vals.get("CONFIG_ARM64")=="y" and vals.get("CONFIG_CPU_BIG_ENDIAN")!="y"
PY
printf 'config_unchanged=1\n' >> "$report/result.txt"
phase=compile
jobs=$(nproc)
if (( jobs > 24 )); then jobs=24; fi
rc=0
make -C "$src" O="$out" -k -j"$jobs" Image.gz-dtb 2>&1 | tee "$report/compile.log" || rc=$?
printf 'compile_exit=%s\n' "$rc" >> "$report/result.txt"
if (( rc != 0 )); then exit "$rc"; fi
phase=output-validation
gzip -t "$out/arch/arm64/boot/Image.gz"
test -s "$out/arch/arm64/boot/Image.gz-dtb"
test -s "$out/vmlinux"
cmp -n "$(stat -c %s "$out/arch/arm64/boot/Image.gz")" "$out/arch/arm64/boot/Image.gz" "$out/arch/arm64/boot/Image.gz-dtb"
"$TOOLCHAIN/bin/aarch64-linux-gnu-readelf" -h "$out/vmlinux" > "$report/vmlinux-header.txt"
grep -q AArch64 "$report/vmlinux-header.txt"
for rev in r02 r04 r06; do
    test -s "$out/arch/arm64/boot/dts/samsung/msm8998-sec-gts4lwifi-$rev.dtb"
done
sha256sum "$out/arch/arm64/boot/Image.gz" "$out/arch/arm64/boot/Image.gz-dtb" "$out/vmlinux" > "$report/image-sha256.txt"
test -z "$(git -C "$src" status --porcelain)"
python3 "$src/scripts/diffconfig" "$archive/kernel.config" "$out/.config" > "$report/config-diff-final.txt"
test ! -s "$report/config-diff-final.txt"
python3 - "$out" "$report" <<'PY'
import gzip,pathlib,sys,zlib
out,report=map(pathlib.Path,sys.argv[1:])
raw=gzip.decompress((out/"arch/arm64/boot/Image.gz").read_bytes())
start=raw.index(b"IKCFG_ST")+8
d=zlib.decompressobj(31)
embedded=d.decompress(raw[start:])+d.flush()
assert d.eof and d.unused_data.startswith(b"IKCFG_ED"), "invalid embedded config boundary"
(report/"embedded.config").write_bytes(embedded)
assert embedded==(out/".config").read_bytes(), "embedded configuration does not match actual build"
for marker in (b"S45f: start_kernel",b"S45f: setup_arch complete",b"S45f: console_init complete",b"S45f: SMP complete",b"S45f: initcall level",b"S45f: do_basic_setup complete",b"S45f PFK: tail",b"S45f PFK: poison"):
    assert marker in raw, marker
print("Embedded configuration and diagnostic marker strings verified in compiled kernel")
PY
printf 'embedded_config_verified=1\ndiagnostic_markers_verified=1\n' >> "$report/result.txt"
printf 'image_validation=passed\n' >> "$report/result.txt"
phase=warning-audit
grep -n 'warning:' "$report/compile.log" > "$report/warnings.txt" || true
grep -n 'warning: .*incompatible pointer type' "$report/compile.log" > "$report/pointer-warnings.txt" || true
printf 'warning_lines=%s\npointer_warning_lines=%s\n' "$(wc -l < "$report/warnings.txt")" "$(wc -l < "$report/pointer-warnings.txt")" | tee -a "$report/result.txt"
cat "$report/pointer-warnings.txt"
# Fail the stability gate on remaining incompatible pointer diagnostics.
test ! -s "$report/pointer-warnings.txt"
printf 'pointer_warning_gate=passed\n' >> "$report/result.txt"
grep -nE 'warning: .*([[]-Wbool-compare[]]|[[]-Wlogical-not-parentheses[]])' "$report/compile.log" > "$report/logic-warnings.txt" || true
test ! -s "$report/logic-warnings.txt"
printf 'logic_warning_gate=passed\n' >> "$report/result.txt"
# Keep the exact tested source; no automatic packaging or promotion.
phase=checkpoint
test "$(git -C "$repo" rev-parse "$ref")" = "$baseline"
test "$(git -C "$repo" rev-parse "$parent_ref")" = "$parent"
git -C "$repo" fetch --no-tags "$src" "$candidate"
test "$(git -C "$repo" rev-parse "$candidate^{tree}")" = "$candidate_tree"
git -C "$repo" fsck --connectivity-only --no-dangling "$candidate"
# Unique per-run ref avoids overwriting a prior experimental checkpoint.
checkpoint="refs/heads/integrated/v4.5-s45f-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
git -C "$repo" update-ref "$checkpoint" "$candidate" ""
printf 'source_checkpoint=%s\ncheckpoint_verified=1\n' "$checkpoint" >> "$report/result.txt"
phase=complete
