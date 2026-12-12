#!/usr/bin/env bash
# Compare cumulative upstream release deltas from the same Samsung baseline.
# Audit only: no compilation, no auto-resolution, no source commits or push.
set -euo pipefail
dest="$(realpath "$1")"
trap 'rc=$?; printf "exit_code=%s\n" "$rc" > "$dest/result.txt"; exit "$rc"' EXIT
base=a6ddd116ae518389c81811fdde7e134a448c2548
branch=experiment/incremental-upstream-4.7
tags=(v4.4 v4.5 v4.6 v4.7)
revs=(afd2ff9b7e1b367172f18ba7f693dfb62bdcb2dc b562e44f507e863c6792946e4e1b1449fbbac85d 2dcd0af568b0cf583645c8a317dd12e344b1c72a 523d939ef98fd712632d93a5a2b588e477a7565e)
# Reuse the exact existing persistent Samsung snapshot; never re-download it.
samsung_root="$HOME/.cache/kernel_samsung_gts4l/migration414-sources"
samsung_cache="$samsung_root/samsung-$base.git"
test "$(findmnt -n -o FSTYPE -T "$samsung_root")" != tmpfs
test "$(git -C "$samsung_cache" rev-parse --is-bare-repository)" = true
test "$(git -C "$samsung_cache" rev-parse refs/heads/pinned)" = "$base"
git -C "$samsung_cache" cat-file -e "$base^{commit}"
echo "PERSISTENT CACHE HIT: Samsung $base (no network fetch)"
cache_root="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream"
mkdir -p "$cache_root"
case "$(findmnt -n -o FSTYPE -T "$cache_root")" in
    ""|tmpfs|ramfs|devtmpfs) echo "Persistent cache required" >&2; exit 1;;
esac
exec 8>"$cache_root/cache.lock"
flock 8
cache="$cache_root/upstream-releases.git"
if [[ ! -e "$cache" ]]; then git init --bare "$cache"; fi
test "$(git -C "$cache" rev-parse --is-bare-repository)" = true
missing=()
for i in "${!tags[@]}"; do
    if ! git -C "$cache" cat-file -e "${revs[$i]}^{commit}" 2>/dev/null; then
        missing+=("${revs[$i]}")
    fi
done
if (( ${#missing[@]} )); then
    printf 'Fetching %s missing upstream release snapshots\n' "${#missing[@]}"
    git -C "$cache" fetch --depth=1 --no-tags https://github.com/torvalds/linux.git "${missing[@]}"
else
    echo 'PERSISTENT CACHE HIT: upstream release snapshots'
fi
for i in "${!tags[@]}"; do
    git -C "$cache" update-ref "refs/heads/${tags[$i]}" "${revs[$i]}"
done
git -C "$cache" fsck --connectivity-only --no-dangling
flock -u 8
exec 8>&-
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
mkdir -p "$ram"
test "$(findmnt -n -o FSTYPE -T "$ram")" = tmpfs
exec 9>"$ram/merge.lock"
flock 9
work="$ram/work-$base"
mkdir -p "$work"
if [[ ! -d "$work/.git" ]]; then git init -q "$work"; fi
git -C "$work" config user.name 'SM-T830 release integration'
git -C "$work" config user.email '41898282+github-actions[bot]@users.noreply.github.com'
# Allow exhaustive rename detection for all cumulative comparisons.
# Local configuration only: do not modify runner-wide Git settings.
git -C "$work" config --local diff.renames true
git -C "$work" config --local merge.renames true
git -C "$work" config --local diff.renameLimit 20000
git -C "$work" config --local merge.renameLimit 20000
printf 'Rename detection limits: diff=%s merge=%s\n' "$(git -C "$work" config --local diff.renameLimit)" "$(git -C "$work" config --local merge.renameLimit)"
if ! git -C "$work" cat-file -e "$base^{commit}" 2>/dev/null; then
    echo 'RAM CACHE MISS: restore Samsung from existing persistent source'
    git -C "$work" fetch --depth=1 --no-tags --update-shallow "$samsung_cache" "$base"
else
    echo 'RAM CACHE HIT: Samsung'
fi
git -C "$work" update-ref refs/cache/samsung "$base"
# Independent audits of cumulative upstream changes against EXACT Samsung base.
# The workflow checkout is only tooling, never a source input.
# Keep full diagnostic data locally; upload only compact summaries.
publish="$dest/summary"
mkdir -p "$publish"
git -C "$work" cherry-pick --quit
git -C "$work" reset --hard "$base"
git -C "$work" checkout --detach "$base"
git -C "$work" clean -fdx
for i in "${!tags[@]}"; do
    if ! git -C "$work" cat-file -e "${revs[$i]}^{commit}" 2>/dev/null; then
        git -C "$work" fetch --depth=1 --no-tags --update-shallow "$cache" "${revs[$i]}"
    fi
    git -C "$work" update-ref "refs/remotes/upstream/${tags[$i]}" "${revs[$i]}"
done
cd "$work"
{
    printf 'samsung_base=%s\nworkflow_head=%s\nmode=R45cz-duplicate-reconciliation\n' "$base" "$GITHUB_SHA"
    for i in "${!tags[@]}"; do printf '%s=%s\n' "${tags[$i]}" "${revs[$i]}"; done
} > "$publish/manifest.txt"
# R45a: replay the exact cumulative v4.5 merge and stage only proven
# resolutions. Keep all clean upstream changes in the index.
new=v4.5
stage="$dest/$new"
report="$publish/$new"
mkdir -p "$stage" "$report"
test "$(git rev-parse HEAD)" = "$base"
test -z "$(git status --porcelain)"
delta="$(printf 'Cumulative upstream release delta v4.4 to v4.5\n' | git commit-tree "${revs[1]}^{tree}" -p "${revs[0]}")"
rc=0
git -c merge.conflictStyle=diff3 -c rerere.enabled=false cherry-pick --no-commit "$delta" > "$stage/merge.log" 2>&1 || rc=$?
git diff --name-only --diff-filter=U > "$report/conflicts-before.txt"
git ls-files -u > "$stage/unmerged-before.txt"
test -s "$report/conflicts-before.txt"
test "$rc" -ne 0
if grep -iE 'rename detection was skipped|renameLimit variable' "$stage/merge.log" > "$report/rename-warnings.txt"; then
    echo "Incomplete rename detection; refusing to stage resolutions"
    exit 3
fi
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45.py" "$base" "${revs[0]}" "${revs[1]}" "$stage" "$report"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-blocks.py" "$stage" "$report"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45c.py" "$stage" "$report"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45d.py" "$base" "${revs[0]}" "${revs[1]}" "$stage" "$report"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45e.py" "$base" "${revs[0]}" "${revs[1]}" "$stage" "$report"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45f.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45g.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45h.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45i.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45j.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45k.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45l.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45m.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45n.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45o.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45p.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45q.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45r.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45s.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45t.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45u.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45v.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45w.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45x.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45y.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45z.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45aa.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ab.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ac.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ad.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ae.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45af.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ag.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ah.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ai.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45aj.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ak.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45al.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45am.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45an.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ao.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ap.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45aq.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ar.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45as.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45at.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45au.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45av.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45aw.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ax.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ay.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45az.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ba.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bb.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bc.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bd.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45be.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bf.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bg.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bh.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bi.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bj.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bk.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bl.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bm.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bn.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bo.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bp.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bq.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45br.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bs.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bt.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bu.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bv.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bw.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bx.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45by.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45bz.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ca.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cb.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cc.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cd.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ce.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cf.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cg.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ch.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ci.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cj.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ck.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cl.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cm.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cn.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45co.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cp.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cq.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cr.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cs.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45ct.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cu.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cv.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cw.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cx.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cy.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/resolve-v45-R45cz.py" "$stage" "$report" "${revs[0]}" "$base" "${revs[1]}"
python3 "$GITHUB_WORKSPACE/migration/incremental/audit-duplicates.py" "$report" "$base"
git diff --name-only --diff-filter=U > "$report/conflicts-remaining.txt"
git ls-files -u > "$report/unmerged-index.txt"
git diff --cached --stat > "$stage/staged-stat.txt"
git diff --cached --binary --full-index > "$stage/staged-diff.patch"
git diff --cc > "$stage/conflict-diff.txt"
git status --porcelain=v1 > "$stage/status.txt"
printf 'remaining=%s\nfull_diagnostics=%s\n' "$(wc -l < "$report/conflicts-remaining.txt")" "$stage" >> "$report/result.txt"
# Preserve the staged resolution and unresolved merge on the runner. No
# compilation or push until the remaining conflicts have been reviewed.
echo "R45cz staged and partial resolutions retained in $work"
cat "$report/result.txt"
