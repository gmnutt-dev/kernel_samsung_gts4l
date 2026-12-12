#!/usr/bin/env bash
# S45c: reproduce verified S45b tree and repair inherited display and voice logic.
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
tree=93ed1d7bee94c9bbe589551aa93f964041538469
original=4ae9dadbca42b3803a178ce44a3bdf205c2452a9
cache="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream"
repo="$cache/reconciled-releases.git"
archive="$cache/integrated-builds/v4.5-b45i"
ref=refs/heads/integrated/v4.5-b45i
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
test "$(findmnt -n -o FSTYPE -T "$dest")" = tmpfs
test "$(git -C "$repo" rev-parse "$ref")" = "$baseline"
test "$(git -C "$repo" rev-parse "$ref^{tree}")" = "$tree"
test "$(git -C "$repo" rev-parse refs/heads/reconciled/v4.5-r45cz)" = "$original"
git -C "$repo" fsck --connectivity-only --no-dangling "$baseline"
(cd "$archive" && sha256sum -c SHA256SUMS) > "$report/baseline-integrity.txt"
printf 'baseline_verified=1\n' > "$report/result.txt"
exec 9>"$ram/merge.lock"
flock 9
work="$ram/stability-v45"
src="$work/src"
out="$work/out"
mkdir -p "$work" "$src"
test "$(findmnt -n -o FSTYPE -T "$work")" = tmpfs
if [[ ! -d "$src/.git" ]]; then git init -q "$src"; fi
git -C "$src" config --local core.autocrlf false
git -C "$src" config --local core.filemode true
if ! git -C "$src" cat-file -e "$baseline^{commit}" 2>/dev/null; then
    git -C "$src" fetch --no-tags "$repo" "$ref"
fi
git -C "$src" checkout --detach --force "$baseline"
git -C "$src" clean -fdx
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" write-tree)" = "$tree"
phase=repair
git -C "$src" grep -n -E '(clk_scaling(\.|->)freq_table|pwrscale(\.|->)freq_table)' -- drivers include > "$report/frequency-table-references.txt" || test "$?" -eq 1
python3 "$GITHUB_WORKSPACE/migration/incremental/repair-s45a.py" "$src"
# Reproduce the exact S45a successful source tree before applying S45b.
git -C "$src" add -u
test "$(git -C "$src" write-tree)" = ff8319acd91e07b0475b00c7132f1b33cf3bfb10
git -C "$src" reset --mixed HEAD
printf 's45a_tree_verified=1\n' >> "$report/result.txt"
python3 "$GITHUB_WORKSPACE/migration/incremental/repair-s45b.py" "$src"
# Reproduce the successful Run 124 tree before adding semantic repairs.
git -C "$src" add -u
test "$(git -C "$src" write-tree)" = e8f5e3dc1f8f7f4e2115c2fb6c8fbc4b7b5a720c
git -C "$src" reset --mixed HEAD
printf 's45b_tree_verified=1\n' >> "$report/result.txt"
python3 "$GITHUB_WORKSPACE/migration/incremental/repair-s45c.py" "$src"
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only | wc -l)" -eq 15
git -C "$src" diff --binary > "$report/S45c-cumulative.patch"
git -C "$src" add -u
candidate_tree=$(git -C "$src" write-tree)
candidate=$(printf 'S45c: cumulative stability repairs and display/voice logical conditions\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$candidate_tree" -p "$baseline")
git -C "$src" checkout --detach --force "$candidate"
test "$(git -C "$src" rev-parse HEAD^)" = "$baseline"
test -z "$(git -C "$src" status --porcelain)"
printf 'baseline=%s\ncandidate=%s\ncandidate_tree=%s\nworkflow_head=%s\n' "$baseline" "$candidate" "$candidate_tree" "$GITHUB_SHA" > "$report/manifest.txt"
printf 'repair_files=15\n' >> "$report/result.txt"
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
# Keep exact source evidence for the remaining annotation and trace diagnostics.
evidence="$report/residual-warning-source"
for path in lib/zstd/common/compiler.h net/wireless/trace.h include/trace/bpf_probe.h kernel/events/core.c net/unix/af_unix.c; do
    mkdir -p "$evidence/$(dirname "$path")"
    git -C "$src" show "HEAD:$path" > "$evidence/$path"
    printf '%s\t%s\n' "$path" "$(git -C "$src" rev-parse "HEAD:$path")" >> "$evidence/index.tsv"
done

# Preserve immutable B45i even if this candidate fails. No automatic promotion or packaging.
test "$(git -C "$repo" rev-parse "$ref")" = "$baseline"
phase=complete
