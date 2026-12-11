#!/usr/bin/env bash
# Apply complete upstream release deltas with an explicit upstream baseline.
# No vendor-file overwrite policy, no conflict auto-resolution, no history rewrite.
set -euo pipefail
dest="$(realpath "$1")"
trap 'rc=$?; printf "exit_code=%s\n" "$rc" > "$dest/result.txt"; exit "$rc"' EXIT
base=a6ddd116ae518389c81811fdde7e134a448c2548
branch=experiment/incremental-upstream-4.7
tags=(v4.4 v4.5 v4.6 v4.7)
revs=(afd2ff9b7e1b367172f18ba7f693dfb62bdcb2dc b562e44f507e863c6792946e4e1b1449fbbac85d 2dcd0af568b0cf583645c8a317dd12e344b1c72a 523d939ef98fd712632d93a5a2b588e477a7565e)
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
work="$ram/work-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
mkdir "$work"
git init -q "$work"
git -C "$work" config user.name 'SM-T830 release integration'
git -C "$work" config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git -C "$work" fetch --depth=1 --no-tags --update-shallow "$GITHUB_WORKSPACE" "$GITHUB_SHA"
git -C "$work" checkout --detach "$GITHUB_SHA"
git -C "$work" fetch --depth=1 --no-tags --update-shallow "$cache" \
    '+refs/heads/v4.*:refs/remotes/upstream/v4.*'
cd "$work"
for i in "${!tags[@]}"; do
    test "$(git rev-parse "refs/remotes/upstream/${tags[$i]}")" = "${revs[$i]}"
done
printf 'samsung_base=%s\nworkflow_head=%s\nbranch=%s\n' "$base" "$GITHUB_SHA" "$branch" > "$dest/manifest.txt"
for i in "${!tags[@]}"; do
    printf '%s=%s\n' "${tags[$i]}" "${revs[$i]}" >> "$dest/manifest.txt"
done
state=migration/incremental/UPSTREAM-BASE
current=v4.4
if [[ -f "$state" ]]; then current="$(cat "$state")"; fi
case "$current" in v4.4|v4.5|v4.6|v4.7) ;; *) echo "Invalid release marker: $current"; exit 1;; esac
printf 'starting_release=%s\n' "$current" >> "$dest/manifest.txt"
export ARCH=arm64
export CROSS_COMPILE="$TOOLCHAIN/bin/aarch64-linux-gnu-"
test -x "${CROSS_COMPILE}gcc"
# Working unified LineageOS boot uses the LTE-named configuration and Rev06 DTB.
# Preserve that existing control, rather than changing board variants during migration.
cfg=gts4llte_defconfig
test -f "arch/arm64/configs/$cfg"
for i in 1 2 3; do
    old="${tags[$((i-1))]}"
    new="${tags[$i]}"
    [[ "$current" == "$old" ]] || continue
    stage="$dest/$new"
    mkdir "$stage"
    before="$(git rev-parse HEAD)"
    printf '%s -> %s\n' "$old" "$new"
    # A synthetic commit has the exact upstream new tree and exact previous
    # upstream tree as its parent. Cherry-pick therefore uses that explicit
    # base even if the vendor repository has shallow or rewritten ancestry.
    # This is a source-tree delta, not a claim of merging upstream history.
    delta="$(printf 'Upstream release delta %s to %s\n' "$old" "$new" |
        git commit-tree "${revs[$i]}^{tree}" -p "${revs[$((i-1))]}")"
    printf 'vendor_before=%s\nupstream_delta=%s\n' "$before" "$delta" > "$stage/manifest.txt"
    git diff --stat "${revs[$((i-1))]}" "${revs[$i]}" > "$stage/upstream-stat.txt"
    git diff --name-status "${revs[$((i-1))]}" "${revs[$i]}" > "$stage/upstream-files.tsv"
    if ! git -c merge.conflictStyle=diff3 -c rerere.enabled=false cherry-pick --no-commit "$delta" > "$stage/merge.log" 2>&1; then
        git status --porcelain=v1 > "$stage/status.txt"
        git diff --name-only --diff-filter=U > "$stage/conflicts.txt"
        git ls-files -u > "$stage/unmerged-index.txt"
        git diff --cc > "$stage/conflict-diff.txt"
        git diff --cached --stat > "$stage/staged-stat.txt"
        git diff --cached --binary --full-index > "$stage/staged-diff.patch"
        # Include exact base/ours/theirs text for every unresolved path.
        # Stage 1 = upstream old, stage 2 = Samsung, stage 3 = upstream new.
        mkdir "$stage/conflict-blobs"
        git ls-files -u -z | while IFS= read -r -d '' entry; do
            meta="${entry%%$'\t'*}"
            path="${entry#*$'\t'}"
            read -r mode oid slot <<< "$meta"
            file="$stage/conflict-blobs/$slot/$path"
            mkdir -p "$(dirname "$file")"
            git cat-file blob "$oid" > "$file"
        done
        printf 'release=%s\nstatus=merge-conflict-or-error\nconflicted_paths=%s\n' "$new" "$(wc -l < "$stage/conflicts.txt")" > "$stage/result.txt"
        cat "$stage/merge.log"
        echo "Stopped at $new: no unresolved source is committed or pushed."
        exit 2
    fi
    test -z "$(git ls-files -u)"
    git diff --cached --stat > "$stage/staged-stat.txt"
    git diff --cached --name-status > "$stage/staged-files.tsv"
    git diff --cached --binary --full-index > "$stage/staged-diff.patch"
    git diff --cached --check > "$stage/whitespace-check.txt" || true
    # Do not automatically resolve version metadata or missing backport
    # dependencies. The actual Kbuild release must match the intended stage.
    mkdir -p "$(dirname "$state")"
    printf '%s\n' "$new" > "$state"
    git add "$state"
    git commit -m "Integrate upstream Linux $new release delta into Samsung" \
        -m "Previous upstream snapshot: ${revs[$((i-1))]}" \
        -m "New upstream snapshot: ${revs[$i]}" \
        -m "Three-way source merge; compilation trial; physical boot unverified."
    candidate="$(git rev-parse HEAD)"
    printf 'candidate=%s\n' "$candidate" >> "$stage/manifest.txt"
    out="$ram/out-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-$new"
    mkdir "$out"
    if ! make O="$out" "$cfg" > "$stage/config.log" 2>&1; then
        cat "$stage/config.log"
        printf 'status=config-failed\n' > "$stage/result.txt"
        exit 3
    fi
    cp "$out/.config" "$stage/kernel.config"
    release="$(make -s O="$out" kernelrelease)"
    printf '%s\n' "$release" > "$stage/kernelrelease.txt"
    case "$release" in "${new#v}".*) ;; *) echo "Kernel release mismatch: $release"; exit 3;; esac
    if ! make -j"$(nproc)" O="$out" Image.gz-dtb > "$stage/compile.log" 2>&1; then
        tail -n 100 "$stage/compile.log"
        printf 'status=compile-failed\n' > "$stage/result.txt"
        exit 4
    fi
    test -s "$out/arch/arm64/boot/Image.gz-dtb"
    cp "$out/arch/arm64/boot/Image.gz-dtb" "$stage/"
    cp "$out/System.map" "$stage/"
    (cd "$stage" && sha256sum Image.gz-dtb System.map kernel.config > SHA256SUMS)
    # Use the checkout's credential helper, not a token in the command line.
    # A normal non-forced push fails if the branch moved during compilation.
    git -C "$GITHUB_WORKSPACE" fetch --no-tags --update-shallow "$work" "$candidate"
    git -C "$GITHUB_WORKSPACE" push origin "$candidate:refs/heads/$branch"
    printf 'status=compiled-and-pushed\ncommit=%s\n' "$candidate" > "$stage/result.txt"
    current="$new"
done
printf 'completed_release=%s\n' "$current" >> "$dest/manifest.txt"
echo "Release integration completed through $current. Physical boot remains unverified."
