#!/usr/bin/env bash
# P45a: preserve the exact successful B45i source and outputs, then collect warning evidence.
set -euo pipefail
dest="$(realpath "$1")"
report="$dest/summary"
mkdir -p "$report"
phase=preflight
finish() {
    local rc=$?
    set +e
    printf 'last_phase=%s\nexit_code=%s\n' "$phase" "$rc" >> "$report/result.txt"
    cat "$report/result.txt"
}
trap finish EXIT
candidate=a406e24bc2db97c56c20b01b05a94916175f70f4
tree=93ed1d7bee94c9bbe589551aa93f964041538469
original=4ae9dadbca42b3803a178ce44a3bdf205c2452a9
vendor=a6ddd116ae518389c81811fdde7e134a448c2548
upstream=b562e44f507e863c6792946e4e1b1449fbbac85d
original_ref=refs/heads/reconciled/v4.5-r45cz
new_ref=refs/heads/integrated/v4.5-b45i
cache="$HOME/.cache/kernel_samsung_gts4l/incremental-upstream"
repo="$cache/reconciled-releases.git"
ram="$(dirname "$ARTIFACT_ROOT")/incremental-cache"
src="$ram/compile-v45/src"
out="$ram/compile-v45/out"
prior="$ARTIFACT_ROOT/incremental-49020277074-1/summary"
test "$(git -C "$repo" rev-parse --is-bare-repository)" = true
case "$(findmnt -n -o FSTYPE -T "$repo")" in
    ""|tmpfs|ramfs|devtmpfs) echo 'Persistent storage required' >&2; exit 1;;
esac
test "$(findmnt -n -o FSTYPE -T "$dest")" = tmpfs
exec 9>"$ram/merge.lock"
flock 9
test "$(git -C "$repo" rev-parse "$original_ref")" = "$original"
test "$(git -C "$repo" rev-parse "$original_ref^1")" = "$vendor"
test "$(git -C "$repo" rev-parse "$original_ref^2")" = "$upstream"
test "$(git -C "$src" rev-parse HEAD)" = "$candidate"
test "$(git -C "$src" rev-parse HEAD^{tree})" = "$tree"
test "$(git -C "$src" rev-parse HEAD^^^^^^)" = "$original"
test -z "$(git -C "$src" status --porcelain)"
grep -qx 'workflow_head=13f97014c4396efb15d8a947fe9bc60ad337a33e' "$prior/manifest.txt"
grep -qx "semantic_i_candidate=$candidate" "$prior/manifest.txt"
grep -qx "semantic_i_tree=$tree" "$prior/manifest.txt"
for entry in compile_exit=0 image_validation=passed integration_build_gate=passed critical_config_changes=0 last_phase=complete exit_code=0; do
    grep -qx "$entry" "$prior/result.txt"
done
printf 'source_identity_verified=1\n' > "$report/result.txt"

phase=verify-successful-output
# Verify the exact files against the independently retrieved Run 121 manifest.
(
    cd "$out"
    sha256sum -c <<'HASHES'
d187974d926497863d539b51cfab8d270961d5425d8c88e13313e4e549e87e58  arch/arm64/boot/Image.gz
ca783d9c8a6b05d0d491bc33638b482521a806db96e59f0dc40585c369978196  arch/arm64/boot/Image.gz-dtb
dbd9b2cde0c9c4b7b9c7a885a742be32ff10e2a2ae5e53b50d70502ab34f1276  vmlinux
HASHES
) | tee "$report/verified-image-hashes.txt"
cmp "$out/.config" "$prior/kernel.config"
gzip -t "$out/arch/arm64/boot/Image.gz"
printf 'original_output_verified=1\n' >> "$report/result.txt"

phase=persist-source
# Fetch into the bare repo first, then create an immutable named ref.
# Never move the existing R45cz ref or overwrite a conflicting new ref.
if git -C "$repo" show-ref --verify --quiet "$new_ref"; then
    test "$(git -C "$repo" rev-parse "$new_ref")" = "$candidate"
else
    git -C "$repo" fetch --no-tags "$src" "$candidate"
    test "$(git -C "$repo" rev-parse "$candidate^{tree}")" = "$tree"
    git -C "$repo" fsck --connectivity-only --no-dangling "$candidate"
    git -C "$repo" update-ref "$new_ref" "$candidate" ""
fi
test "$(git -C "$repo" rev-parse "$new_ref")" = "$candidate"
test "$(git -C "$repo" rev-parse "$new_ref^{tree}")" = "$tree"
test "$(git -C "$repo" rev-parse "$new_ref^^^^^^")" = "$original"
test "$(git -C "$repo" rev-parse "$original_ref")" = "$original"
git -C "$repo" fsck --connectivity-only --no-dangling "$candidate"
printf 'persistent_source_ref=%s\npersistent_source_commit=%s\npersistent_source_tree=%s\n' "$new_ref" "$candidate" "$tree" | tee "$report/checkpoint.txt"
printf 'persistent_source_verified=1\n' >> "$report/result.txt"

phase=persist-build
# Keep the exact successful binaries and evidence, not a flashable boot image.
archive="$cache/integrated-builds/v4.5-b45i"
mkdir -p "$(dirname "$archive")"
case "$(findmnt -n -o FSTYPE -T "$(dirname "$archive")")" in
    ""|tmpfs|ramfs|devtmpfs) echo 'Persistent archive storage required' >&2; exit 1;;
esac
if [[ ! -e "$archive" ]]; then
    stage="$(mktemp -d "$(dirname "$archive")/.b45i.XXXXXXXX")"
    mkdir -p "$stage/arch/arm64/boot" "$stage/diagnostics"
    cp -a "$out/arch/arm64/boot/Image.gz" "$out/arch/arm64/boot/Image.gz-dtb" "$stage/arch/arm64/boot/"
    cp -a "$out/vmlinux" "$out/System.map" "$stage/"
    cp -a "$out/.config" "$stage/kernel.config"
    cp -a "$prior/." "$stage/diagnostics/"
    for rev in r02 r04 r06; do
        dtb="msm8998-sec-gts4lwifi-$rev.dtb"
        cp -a "$out/arch/arm64/boot/dts/samsung/$dtb" "$stage/arch/arm64/boot/"
    done
    printf 'Successful integration build, NOT a flashable boot image. Runtime warning audit outstanding.\n' > "$stage/DO-NOT-FLASH.txt"
    (
        cd "$stage"
        sha256sum arch/arm64/boot/Image.gz arch/arm64/boot/Image.gz-dtb vmlinux System.map kernel.config arch/arm64/boot/*.dtb > SHA256SUMS
        sha256sum -c SHA256SUMS
    )
    mv -T --no-clobber "$stage" "$archive"
    test ! -e "$stage"
fi
(
    cd "$archive"
    sha256sum -c SHA256SUMS
    test "$(sha256sum arch/arm64/boot/Image.gz | cut -d' ' -f1)" = d187974d926497863d539b51cfab8d270961d5425d8c88e13313e4e549e87e58
    test "$(sha256sum arch/arm64/boot/Image.gz-dtb | cut -d' ' -f1)" = ca783d9c8a6b05d0d491bc33638b482521a806db96e59f0dc40585c369978196
    test "$(sha256sum vmlinux | cut -d' ' -f1)" = dbd9b2cde0c9c4b7b9c7a885a742be32ff10e2a2ae5e53b50d70502ab34f1276
    cmp kernel.config "$prior/kernel.config"
) | tee "$report/persistent-archive-verification.txt"
cp "$archive/SHA256SUMS" "$report/archive-SHA256SUMS"
printf 'persistent_archive=%s\n' "$archive" | tee -a "$report/checkpoint.txt"
printf 'persistent_build_verified=1\n' >> "$report/result.txt"

phase=warning-audit
grep -n 'warning:' "$prior/compile.log" > "$report/warnings.txt"
grep -n -A 5 -B 2 'warning: .*incompatible pointer type' "$prior/compile.log" > "$report/pointer-warning-context.txt"
git -C "$repo" diff --stat "$original" "$candidate" > "$report/integration-diff-stat.txt"
git -C "$repo" diff --name-status "$original" "$candidate" > "$report/integration-files.tsv"
paths=(
    include/linux/devfreq.h drivers/devfreq/devfreq.c drivers/devfreq/governor_cpufreq.c
    drivers/gpu/msm/kgsl_pwrscale.c drivers/gpu/msm/kgsl_pwrscale.h drivers/gpu/msm/kgsl.h
    drivers/mmc/core/core.c include/linux/mmc/host.h
    include/media/videobuf2-core.h include/media/videobuf2-v4l2.h
    drivers/media/v4l2-core/videobuf2-core.c drivers/media/v4l2-core/videobuf2-v4l2.c
    drivers/media/platform/msm/camera_v2/fd/msm_fd_dev.c
    drivers/media/platform/msm/camera_v2/jpeg_dma/msm_jpeg_dma_dev.c
    drivers/media/platform/msm/camera_v2/msm_vb2/msm_vb2.c
    drivers/media/platform/msm/sde/rotator/sde_rotator_dev.c
    drivers/media/platform/msm/vidc/msm_vdec.c drivers/media/platform/msm/vidc/msm_venc.c
    sound/soc/codecs/dbmdx/dbmdx.c sound/soc/msm/qdsp6v2/msm-pcm-routing-v2.c
    include/sound/soc.h include/sound/control.h sound/core/control.c sound/soc/soc-ops.c
    fs/erofs/xattr.c include/linux/xattr.h fs/xattr.c
    drivers/video/fbdev/msm/mdss_dsi_status.c
    sound/soc/msm/qdsp6v2/msm-pcm-voice-v2.c
    include/trace/bpf_probe.h include/trace/events/mac80211.h
    net/unix/af_unix.c kernel/events/core.c
)
evidence="$report/warning-source"
mkdir -p "$evidence"
printf 'version\tpath\tblob\n' > "$evidence/index.tsv"
for label in vendor upstream integrated; do
    case "$label" in vendor) rev="$vendor";; upstream) rev="$upstream";; integrated) rev="$candidate";; esac
    for path in "${paths[@]}"; do
        if hash=$(git -C "$repo" rev-parse --verify "$rev:$path" 2>/dev/null); then
            mkdir -p "$evidence/$label/$(dirname "$path")"
            git -C "$repo" show "$rev:$path" > "$evidence/$label/$path"
            printf '%s\t%s\t%s\n' "$label" "$path" "$hash" >> "$evidence/index.tsv"
        else
            printf '%s\t%s\tabsent\n' "$label" "$path" >> "$evidence/index.tsv"
        fi
    done
done
grep -rnE -C 4 'queue_setup\(|freq_table|dbmdx_external_amodel_put|msm_routing_be_dai_name_table_tlv_get|erofs_xattr_generic_list|struct xattr_handler|struct devfreq_dev_profile' "$evidence/integrated" > "$report/warning-symbol-contexts.txt" || test "$?" -eq 1
printf 'warning_lines=%s\n' "$(wc -l < "$report/warnings.txt")" >> "$report/result.txt"
printf 'warning_evidence_collected=1\n' >> "$report/result.txt"
phase=complete
