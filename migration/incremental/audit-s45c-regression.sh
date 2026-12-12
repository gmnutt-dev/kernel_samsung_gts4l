#!/usr/bin/env bash
set -Eeuo pipefail
trap 'rc=$?; printf "ERROR line %s (%s): %s\n" "$LINENO" "$rc" "$BASH_COMMAND" >&2; exit "$rc"' ERR
report="$(realpath "$1")"
mkdir -p "$report"
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
repo="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream/reconciled-releases.git"
base=a6ddd116ae518389c81811fdde7e134a448c2548
original="$HOME/.cache/kernel_samsung_gts4l/migration414-sources/samsung-$base.git"
b45i=a406e24bc2db97c56c20b01b05a94916175f70f4
s45c=b9a4ae8ac6786353c41c9dc7a94e6e881274eb9b
s45d=239c7714ec338d4293f6c5e1bbd6f5dc47c8b393
stage8=e85fe99ec018865f7a28ebcc26071a5913d956c5
stage8h=3ccfa35f5f8b6b68012cde582209dffd3def2085
exec 9>"$ram/merge.lock"
flock 9
test "$(git -C "$original" rev-parse refs/heads/pinned)" = "$base"
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-b45i)" = "$b45i"
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-s45c)" = "$s45c"
test "$(git -C "$repo" rev-parse refs/heads/integrated/v4.5-s45d-49029316233-1)" = "$s45d"
test "$(git -C "$repo" rev-parse "$s45c^{tree}")" = b7ac6c9d2a80a0d9059176285bef3efb0934ded2
test "$(git -C "$repo" rev-parse "$b45i^{tree}")" = 93ed1d7bee94c9bbe589551aa93f964041538469
test "$(git -C "$repo" rev-parse "$s45c^")" = "$b45i"
test "$(git -C "$repo" rev-parse "$s45d^")" = "$s45c"
printf 'original=%s\nb45i=%s\ns45c=%s\ns45d=%s\nstage8_reference=%s\nstage8h_reference=%s\n' "$base" "$b45i" "$s45c" "$s45d" "$stage8" "$stage8h" | tee "$report/checkpoints.txt"
paths=(
 security/pfe/pfk.c security/pfe/pfk_ext4.c security/pfe/pfk_ecryptfs.c
 drivers/crypto/msm/ice.c drivers/scsi/scsi_lib.c drivers/scsi/scsi_scan.c
 drivers/scsi/ufs/ufs-qcom-ice.c drivers/scsi/ufs/ufs-qcom.c drivers/scsi/ufs/ufshcd.c
 block/bio.c block/blk-map.c block/blk-core.c block/blk-exec.c block/blk-merge.c
 include/linux/bio.h include/linux/blk_types.h include/linux/blkdev.h
 include/linux/mm.h include/linux/mm_types.h include/linux/page-flags.h include/linux/poison.h
 mm/util.c mm/page_alloc.c mm/slub.c mm/slab.c mm/huge_memory.c
 fs/direct-io.c kernel/sched/psi.c kernel/sched/core.c kernel/kthread.c kernel/workqueue.c
 kernel/fork.c kernel/exit.c include/linux/sched.h include/linux/workqueue.h
)
printf 'path\toriginal_4.4\tB45i\tS45c\tS45d\tStage8_reference\tStage8H_reference\n' > "$report/blob-comparison.tsv"
# Export files directly from immutable commits; do not check out or mutate source.
for path in "${paths[@]}"; do
    hashes=()
    for label in original B45i S45c S45d Stage8 Stage8H; do
        file="$report/source/$label/$path"
        mkdir -p "$(dirname "$file")"
        case "$label" in
          original) root="$original"; rev="$base";;
          B45i) root="$repo"; rev="$b45i";;
          S45c) root="$repo"; rev="$s45c";;
          S45d) root="$repo"; rev="$s45d";;
          Stage8) rev="$stage8";;
          Stage8H) rev="$stage8h";;
        esac
        if [[ "$label" = Stage8 || "$label" = Stage8H ]]; then
            # Public GitHub content addressed by exact commit. Unavailable references are explicit.
            if curl -fsSL --connect-timeout 10 --max-time 60 --retry 1 "https://raw.githubusercontent.com/gmnutt-dev/kernel_samsung_gts4l/$rev/$path" -o "$file"; then
                hashes+=("$(git hash-object "$file")")
            else
                rm -f "$file"
                hashes+=(unavailable)
            fi
        elif git -C "$root" cat-file -e "$rev:$path" 2>/dev/null; then
            git -C "$root" show "$rev:$path" > "$file"
            hash="$(git -C "$root" rev-parse "$rev:$path")"
            test "$(git hash-object "$file")" = "$hash"
            hashes+=("$hash")
        else
            hashes+=(absent)
        fi
    done
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$path" "${hashes[@]}" >> "$report/blob-comparison.tsv"
done
cat "$report/blob-comparison.tsv"
for pair in original:B45i B45i:S45c S45c:S45d original:Stage8 original:Stage8H; do
    left="${pair%:*}"; right="${pair#*:}"
    file="$report/$left-to-$right.diff"
    : > "$file"
    for path in "${paths[@]}"; do
        a="$report/source/$left/$path"; b="$report/source/$right/$path"
        if [[ -f "$a" && -f "$b" ]]; then
            rc=0
            diff -u --label "$left/$path" --label "$right/$path" "$a" "$b" >> "$file" || rc=$?
            test "$rc" -le 1
        fi
    done
done
# Search exact preserved sources for the poison value, tail mapping initialization,
# compound mapcount layout and the SCSI mapping path that precedes the original Oops.
for label in original B45i S45c; do
    printf '\n--- %s: page ownership and poison ---\n' "$label"
    grep -nE 'TAIL_MAPPING|dead0000|PAGE_POISON|POISON_POINTER_DELTA|compound_mapcount|prep_compound_page|prep_compound_tail|page_deferred_list|compound_head\(' \
        "$report/source/$label/include/linux/poison.h" \
        "$report/source/$label/include/linux/mm_types.h" \
        "$report/source/$label/mm/page_alloc.c" \
        "$report/source/$label/mm/util.c" \
        "$report/source/$label/mm/huge_memory.c" \
        "$report/source/$label/mm/slub.c" \
        "$report/source/$label/include/linux/mm.h" \
        > "$report/$label-page-ownership.txt" || test "$?" -eq 1
    grep -E 'TAIL_MAPPING|dead0000|compound_mapcount|prep_compound_tail|prep_compound_page' "$report/$label-page-ownership.txt" | head -n 70 || true
done
# Print focused migration hunks without flooding the workflow log.
python3 - "$report" <<'PY'
import pathlib,re,sys
p=pathlib.Path(sys.argv[1])
rx=re.compile(r'TAIL_MAPPING|compound_mapcount|prep_compound|page_mapping|bio_map_kern|bio_copy_kern|blk_rq_map_kern|scsi_execute|scsi_probe_lun|scsi_probe_and_add_lun|wq_worker_last_func|vfork_done')
for n in ('original-to-B45i.diff','B45i-to-S45c.diff'):
    print('\n=== '+n+' focused hunks ===')
    txt=(p/n).read_text(errors='replace')
    chunks=re.split(r'(?=^--- |^@@ )',txt,flags=re.M)
    current=''
    count=0
    for c in chunks:
        if c.startswith('--- '):
            current=c.splitlines()[0]
        elif c.startswith('@@ ') and rx.search(c):
            print(current)
            print(c[:5000])
            count+=1
            if count>=35: break
PY
printf 'audit_complete=1\nsource_modified=0\nkernel_rebuilt=0\n' | tee "$report/result.txt"
