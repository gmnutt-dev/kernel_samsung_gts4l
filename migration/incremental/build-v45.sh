#!/usr/bin/env bash
# B45i: reproduce prior repairs and retain shared vendor Unix SCM implementation.
# No replay, memory tuning, persistent checkpoint change or flashable image.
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
# Capture exact three-way source evidence before modifying the candidate.
phase=source-evidence
evidence="$report/source-evidence"
mkdir -p "$evidence"
paths=(
  include/linux/dma-mapping.h arch/arm64/include/asm/dma-mapping.h
  include/asm-generic/dma-mapping-common.h include/asm-generic/dma-mapping-broken.h
  arch/arm64/mm/dma-mapping.c include/linux/devpts_fs.h fs/devpts/inode.c
  drivers/tty/pty.c drivers/tty/tty_io.c include/linux/tty.h
  kernel/events/core.c include/linux/perf_event.h
  net/unix/af_unix.c include/net/af_unix.h net/sched/sch_api.c
  fs/erofs/inode.c include/linux/fs.h fs/f2fs/f2fs.h
  fs/f2fs/checkpoint.c fs/f2fs/super.c include/trace/events/f2fs.h include/linux/wait.h
  include/linux/interrupt.h kernel/softirq.c drivers/firmware/psci.c
  net/ipv4/inet_fragment.c include/net/inet_frag.h
  drivers/gpio/gpiolib.c drivers/gpio/qpnp-pin.c drivers/gpio/gpio-msm-smp2p.c
  drivers/pinctrl/qcom/pinctrl-wcd.c include/linux/gpio/driver.h
  include/media/media-entity.h include/uapi/linux/media.h
  drivers/media/platform/msm/camera_v2/sensor/ir_led/msm_ir_led.c
  drivers/media/platform/msm/camera_v2/sensor/ois/msm_ois.c
  drivers/media/platform/msm/camera_v2/sensor/msm_sensor_init.c
  drivers/media/platform/msm/camera_v2/sensor/msm_sensor_driver.c
  sound/soc/msm/msm-cpe-lsm.c include/sound/soc.h
  drivers/net/wireguard/socket.c include/net/ipv6.h include/net/addrconf.h
  drivers/staging/android/ion/ion_cma_heap.c
  drivers/usb/gadget/configfs.c drivers/usb/gadget/udc/core.c
  include/linux/usb/gadget.h drivers/usb/dwc3/Makefile drivers/usb/dwc3/Kconfig
  drivers/usb/dwc3/dwc3-qcom.c drivers/usb/dwc3/dwc3-msm.c
  include/linux/arm-smccc.h net/unix/scm.h drivers/base/dma-mapping.c
  net/unix/scm.c net/unix/Makefile net/unix/Kconfig
  drivers/iommu/dma-mapping-fast.c net/core/skbuff.c include/linux/skbuff.h
  drivers/acpi/acpi_apd.c include/linux/clk-provider.h
  net/bluetooth/l2cap_core.c include/net/bluetooth/hci_core.h
  arch/arm64/kernel/probes/decode-insn.c include/linux/module.h
  mm/mremap.c mm/mmap.c include/linux/mm.h drivers/irqchip/irq-gic.c
  drivers/mmc/host/sdhci.c drivers/mmc/core/mmc.c drivers/mmc/core/sd.c
  include/linux/mmc/host.h drivers/net/phy/phy.c include/linux/phy.h
  include/media/videobuf2-core.h include/media/videobuf2-v4l2.h
  include/uapi/linux/videodev2.h drivers/media/platform/msm/vidc/msm_vidc_common.c
  drivers/media/platform/msm/vidc/msm_vdec.c drivers/media/platform/msm/vidc/msm_venc.c
  net/bluetooth/hci_conn.c drivers/usb/gadget/udc-core.c
  drivers/media/media-entity.c drivers/media/media-device.c
  drivers/media/v4l2-core/videobuf2-core.c drivers/media/v4l2-core/videobuf2-v4l2.c
  drivers/media/v4l2-core/v4l2-dev.c include/media/v4l2-dev.h
  drivers/media/platform/msm/camera_v2/camera/camera.c
  drivers/media/platform/msm/camera_v2/ispif/msm_ispif.c
  drivers/media/platform/msm/camera_v2/msm_buf_mgr/msm_generic_buf_mgr.c
  drivers/media/platform/msm/camera_v2/msm_vb2/msm_vb2.c
  drivers/media/platform/msm/camera_v2/isp/msm_isp.c
  drivers/media/platform/msm/camera_v2/pproc/cpp/msm_cpp.c
  drivers/media/platform/msm/camera_v2/sensor/actuator/msm_actuator.c
  drivers/media/platform/msm/camera_v2/msm.c
  drivers/media/platform/msm/camera_v2/sensor/csid/msm_csid.c
  drivers/media/platform/msm/camera_v2/sensor/csiphy/msm_csiphy.c
  drivers/media/platform/msm/camera_v2/sensor/eeprom/msm_eeprom.c
  drivers/media/platform/msm/camera_v2/sensor/flash/msm_flash.c
  drivers/media/platform/msm/camera_v2/sensor/external/msm_companion3.c
  drivers/media/platform/msm/camera_v2/sensor/ir_cut/msm_ir_cut.c
  drivers/media/platform/msm/vidc/msm_vidc_common.h drivers/media/platform/msm/vidc/msm_vidc_debug.c
)
printf 'version\tpath\tblob\n' > "$evidence/index.tsv"
for label in vendor upstream reconciled; do
    case "$label" in vendor) rev="$base";; upstream) rev="$upstream";; reconciled) rev="$checkpoint";; esac
    for path in "${paths[@]}"; do
        if blob=$(git -C "$src" rev-parse --verify "$rev:$path" 2>/dev/null); then
            mkdir -p "$evidence/$label/$(dirname "$path")"
            git -C "$src" show "$rev:$path" > "$evidence/$label/$path"
            printf '%s\t%s\t%s\n' "$label" "$path" "$blob" >> "$evidence/index.tsv"
        else
            printf '%s\t%s\tabsent\n' "$label" "$path" >> "$evidence/index.tsv"
        fi
    done
done
pattern='get_dma_ops\(|pts_sb_from_inode|devpts_add_ref|orphans_remove|perf_wq|EVENT_OWNER_KERNEL|unix_detach_fds|unix_destruct_scm|unix_attach_fds|follow_link|put_link|wq_has_sleeper|f2fs_sync_dirty_inodes|BLOCK_IOPOLL_SOFTIRQ|__invoke_psci_fn_|skb_free|media_entity_init|MEDIA_ENT_T_V4L2_SUBDEV|ipv6_dst_lookup|tty_paranoia_check|dma_alloc_nonconsistent|dma_mmap_nonconsistent|usb_udc_attach_driver|dwc3-qcom'
for label in vendor upstream reconciled; do
    printf '\n=== B45d SOURCE EVIDENCE %s ===\n' "$label"
    if [[ -d "$evidence/$label" ]]; then
        grep -rnE -C 2 "$pattern" "$evidence/$label" || test "$?" -eq 1
    fi
done > "$report/source-symbol-contexts.txt"
cat "$report/source-symbol-contexts.txt"
phase=dma-const-repair
# Refuse to patch if the observed 16 declarations are not present verbatim.
python3 - "$src" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
p = root / 'include/linux/dma-mapping.h'
arch = (root / 'arch/arm64/include/asm/dma-mapping.h').read_text()
if not re.search(r'\bconst\s+struct\s+dma_map_ops\s*\*\s*get_dma_ops\s*\(', arch):
    raise SystemExit('ARM64 get_dma_ops const contract not found')
old = p.read_bytes()
pattern = rb'(?m)^([ \t]*)struct dma_map_ops \*ops = get_dma_ops\(dev\);([ \t]*)$'
matches = list(re.finditer(pattern, old))
lines = [old.count(b'\n', 0, m.start()) + 1 for m in matches]
expected = [130,149,165,183,195,209,221,233,273,285,328,345,363,385,447,460]
if lines != expected:
    raise SystemExit('Unexpected DMA declaration sites: ' + str(lines))
new = re.sub(pattern, rb'\1const struct dma_map_ops *ops = get_dma_ops(dev);\2', old)
p.write_bytes(new)
print('B45d: corrected 16 DMA const declaration sites:', lines)
PY
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only)" = include/linux/dma-mapping.h
git -C "$src" diff --binary > "$report/B45d-dma-const.patch"
git -C "$src" add -- include/linux/dma-mapping.h
candidate_tree=$(git -C "$src" write-tree)
candidate=$(printf 'B45d: preserve ARM64 DMA operations const qualification\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$candidate_tree" -p "$checkpoint")
git -C "$src" checkout --detach --force "$candidate"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD^)" = "$checkpoint"
printf 'candidate=%s\ncandidate_tree=%s\ndma_const_sites=16\n' "$candidate" "$candidate_tree" >> "$report/manifest.txt"
printf 'dma_const_repair=applied\n' >> "$report/result.txt"

phase=semantic-repair
python3 - "$src" <<'PY'
import pathlib, re, sys, hashlib
root = pathlib.Path(sys.argv[1])
changes = {
 'fs/f2fs/f2fs.h': ('c3fb0498af89c348dbd6e4f1e0783d1597c1571f', [(191,211,'')]),
 'include/trace/events/f2fs.h': ('b2975657b7bbbf834280fccb5c4ef1b561e9d7df', [(1807,1844,'')]),
 'net/unix/af_unix.c': ('d3f05823cb83405f2400c4d1522dee6654fa802f', [(1570,1570,'static '),(1581,1581,'static '),(1612,1612,'static ')]),
 'drivers/tty/tty_io.c': ('577ff04f6dfd9119f08de3861dd61e0e52f33a17', [(266,266,'static ')]),
 'include/linux/interrupt.h': ('3aa59d758d5feb8db6d5a0756f8f4cb41a9d7b90', [(433,433,'BLOCK_IOPOLL_SOFTIRQ|IRQ_POLL_SOFTIRQ')]),
 'drivers/gpio/gpiolib.c': ('d4ec88cd5e08d2b04f38098832b2d045cda52584', [(374,374,'chip->dev|chip->parent'),(401,402,'chip->dev|chip->parent')]),
 'drivers/gpio/qpnp-pin.c': ('609889961d3f498d432d95cb01e647184629f856', [(n,n,'gpio_chip->dev|gpio_chip->parent') for n in (792,825,917,962,979,1002)]+[(1806,1806,'gpio_chip.dev|gpio_chip.parent')]),
 'drivers/gpio/gpio-msm-smp2p.c': ('36a375d65719340c6a7661a07423d6b339bfaf13', [(656,656,'gpio.dev|gpio.parent')]),
 'drivers/pinctrl/qcom/pinctrl-wcd.c': ('08d87f7452ebb367a7984c0967aee65c449904bc', [(363,363,'chip.dev|chip.parent')]),
}
def git_hash(b):
    return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
helper = re.compile(rb'static inline bool wq_has_sleeper\(wait_queue_head_t \*wq\)\n\{.*?\n\}', re.S)
a = helper.findall((root/'fs/f2fs/f2fs.h').read_bytes())
b = helper.findall((root/'include/linux/wait.h').read_bytes())
assert len(a)==len(b)==1 and a==b
trace=(root/'include/trace/events/f2fs.h').read_bytes()
assert trace.count(b'DECLARE_EVENT_CLASS(f2fs_sync_dirty_inodes,')==2
assert b'TP_PROTO(struct super_block *sb, int type, s64 count)' in trace
assert b'static inline s64 get_pages(' in (root/'fs/f2fs/f2fs.h').read_bytes()
updates={}
for name,(expected,edits) in changes.items():
    p=root/name
    raw=p.read_bytes()
    assert git_hash(raw)==expected, name
    lines=raw.decode().splitlines(keepends=True)
    for lo,hi,operation in sorted(edits,reverse=True):
        if not operation:
            del lines[lo-1:hi]
        elif operation=='static ':
            assert lo==hi and lines[lo-1].startswith(operation), name
            lines[lo-1]=lines[lo-1][len(operation):]
        else:
            src,dst=operation.split('|')
            for k in range(lo-1,hi):
                assert lines[k].count(src)==1, (name,k+1)
                lines[k]=lines[k].replace(src,dst)
    updates[p]=''.join(lines).encode()
p=root/'include/linux/dma-mapping.h'
raw=p.read_bytes()
assert raw.count(b'const struct dma_map_ops *ops = get_dma_ops(dev);')==20
old=b'void dma_common_free_remap(void *cpu_addr, size_t size, unsigned long vm_flags);'
new=b'void dma_common_free_remap(void *cpu_addr, size_t size, unsigned long vm_flags,\n\t\t\t\tbool no_warn);'
assert raw.count(old)==1
updates[p]=raw.replace(old,new)
expected_outputs = {
 'fs/f2fs/f2fs.h':'b40205c76d87a449c17dd2f6b972f35f3978181b',
 'include/trace/events/f2fs.h':'6db4e6183e328d91bb0212bf1549d32da3f9b18b',
 'net/unix/af_unix.c':'53704958459f36235713746b453c96682d383780',
 'drivers/tty/tty_io.c':'ba8e4db23d80a7d0377e7a49accbe5ed47e60577',
 'include/linux/interrupt.h':'802bed8b82c08149c3cc58cd26d294f323858eb5',
 'drivers/gpio/gpiolib.c':'b5a340ece4e90d9a4273a645c1b19aaf88a99cb6',
 'drivers/gpio/qpnp-pin.c':'36e2ac40bc3fd4daefa42cdb80513be100b53578',
 'drivers/gpio/gpio-msm-smp2p.c':'62ecfaeff4298bb851d5ebec511ed667f2481a38',
 'drivers/pinctrl/qcom/pinctrl-wcd.c':'4185acbfaac9cbaca16c9997227337826f49b5d4',
 'include/linux/dma-mapping.h':'eaa262128193233ab44ad2ab58bb004078cf3607',
}
assert len(updates)==len(expected_outputs)
for p,data in updates.items():
    assert git_hash(data)==expected_outputs[str(p.relative_to(root))], p
for p,data in updates.items():
    p.write_bytes(data)
    print('B45e repaired',p.relative_to(root),git_hash(data))
PY
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only | wc -l)" -eq 10
git -C "$src" diff --binary > "$report/B45e-semantic.patch"
git -C "$src" add -u
semantic_tree=$(git -C "$src" write-tree)
semantic=$(printf 'B45e: reconcile F2FS, GPIO, DMA and vendor linkage interfaces\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$semantic_tree" -p "$candidate")
git -C "$src" checkout --detach --force "$semantic"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD^^)" = "$checkpoint"
printf 'semantic_candidate=%s\nsemantic_tree=%s\n' "$semantic" "$semantic_tree" >> "$report/manifest.txt"
printf 'semantic_repair_files=10\n' >> "$report/result.txt"

phase=semantic-repair-b45f
python3 - "$src" "$evidence" <<'PY'
import pathlib, hashlib, sys
root = pathlib.Path(sys.argv[1])
evidence = pathlib.Path(sys.argv[2])
plan = [["net/core/skbuff.c","6f9a8887c40e294ac6025d1d2f7e9dbc95d4f179","8499c6f2d14d965380aa3f34103249a74130089a",[[3472,3489,""]]],["arch/arm64/kernel/probes/decode-insn.c","050e0ba0b94846ce89edd445694cb7edf7d1995d","a70dda761eb1ca5106d419c5a82b4a56edf34767",[[156,156,"\t\t\tscan_end = (kprobe_opcode_t *)mod->init_layout.base;\n"],[159,159,"\t\t\tscan_end = (kprobe_opcode_t *)mod->core_layout.base;\n"]]],["mm/mremap.c","91bb58e73ed54ffb84041cffd06763308f8580d2","17c01469c2c538d40d4df67e2db29ea0983d7ac9",[[479,479,"\t\t!may_expand_vm(mm, vma->vm_flags, old_len >> PAGE_SHIFT)) {\n"]]],["drivers/firmware/psci.c","2d53796f936f96a54a164467ba80784a306fd8b2","a050f841b948d58b65a88ced38f17e04e2e21e46",[[130,149,""]]],["net/sched/sch_api.c","7aba0a7c23f1916a08e86c6036762db847746389","e5668224fc8fac9e6890c42c528b4e8807a876fc",[[1896,1896,""]]],["include/net/inet_frag.h","2ccd1b3548766d363c4ab797dd1aa7de2b4b151c","6260ec1461420d68945317d2ed1cf733d1967635",[[97,96,"\tvoid\t\t\t(*skb_free)(struct sk_buff *);\n"]]],["drivers/irqchip/irq-gic.c","008e7012e69583e4bc88c8e2207e8b46c16d480a","ba41df5a849e45e2a548019d09e6465bfc98b21a",[[252,252,"\tfor (i = 0; i < ARRAY_SIZE(gic_data); i++)\n"],[313,313,"\tfor (i = 0; i < ARRAY_SIZE(gic_data); i++)\n"]]],["include/linux/mmc/host.h","c04539193b7f9618638130f4de89ff164cade1ea","73d47deb4bf6f97057dcb2e0628bdd1f0466fecc",[[421,420,"#define MMC_CAP_RUNTIME_RESUME\t(1 << 20)\t/* Resume at runtime_resume. */\n"]]],["drivers/mmc/host/sdhci.c","1044db91a011e08e99d9df00bfa802e52fbcbd5e","db4d69952c9d944ee54c5aa475fc70078d20a6ba",[[1562,1567,""]]],["drivers/net/phy/phy.c","73a908155ea8cb27bc38a8591f9f132e81a670e9","30b8bfc55c655a61180b271c583ef2b8f0414a24",[[939,939,"\t\t\tdev_err(&phydev->mdio.dev, \"no link in PHY_RUNNING\\n\");\n"]]],["fs/erofs/inode.c","acb97bedee524b7dfd324d338cab4534399d93cf","f4d53431251557b04ea7d66b8ff76c4124431442",[[366,367,"\t.get_link = page_get_link,\n"],[375,375,"\t.get_link = simple_get_link,\n"]]],["sound/soc/msm/msm-cpe-lsm.c","7ea15a95ca776741f35dd2d5b59b9dace6e1439c","349cedd1e783265c82189a04f4e03360b214ccd0",[[3229,3229,""],[3240,3241,"\tlist_for_each_entry(rtd, &card->rtd_list, list) {\n"]]],["kernel/events/core.c","9b3c6381ad1f862941e41b93d1d99395300a7992","dfd3af3c87db4eebdab373188477b7bec936c593",[[1711,1732,""],[3624,3624,"\t\tif (!is_kernel_event(event) && perf_paranoid_cpu() &&\n"]]],["fs/devpts/inode.c","182a0f3a40f5d05118c132c0529e9bc28693b19d","81843fec87a7aab4e1880970249d90c141cd2ea3",[[514,533,""]]],["drivers/tty/pty.c","c1ad36673aca78eb67126f5dd3d6cd0ba5efb778","d49e48019634fec3e79b25c89780e9222fe92dd3",[[777,788,""]]],["drivers/acpi/acpi_apd.c","d507cf6deda050fde79d3b6237fdbf410407d5d3","9a8b9f50e47bbaeda993d61e99155553de91e578",[[60,60,"#ifdef CONFIG_COMMON_CLK\n\tstruct clk *clk = ERR_PTR(-ENODEV);\n"],[70,70,"#else\n\tif (dev_desc->fixed_clk_rate)\n\t\treturn -ENODEV;\n#endif\n\n"]]]]
def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
updates = {}
for name, before, after, edits in plan:
    p = root/name
    data = p.read_bytes()
    if blob(data) != before:
        raise SystemExit('B45f unexpected input blob: '+name)
    lines = data.decode().splitlines(keepends=True)
    for lo, hi, replacement in sorted(edits, reverse=True):
        lines[lo-1:hi] = [replacement] if replacement else []
    data = ''.join(lines).encode()
    if blob(data) != after:
        raise SystemExit('B45f unexpected output blob: '+name)
    updates[p] = data
name = 'drivers/usb/dwc3/dwc3-qcom.c'
p = root/name
data = (evidence/'vendor'/name).read_bytes()
assert not p.exists() and blob(data) == '088026048f49f827a8bf5d87d15705140cedf22c'
updates[p] = data
assert len(updates) == 17
for p,data in updates.items():
    p.write_bytes(data)
    print('B45f repaired', p.relative_to(root), blob(data))
PY
git -C "$src" add -N -- drivers/usb/dwc3/dwc3-qcom.c
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only | wc -l)" -eq 17
git -C "$src" diff --binary > "$report/B45f-semantic.patch"
git -C "$src" add -u
git -C "$src" add -- drivers/usb/dwc3/dwc3-qcom.c
semantic_f_tree=$(git -C "$src" write-tree)
semantic_f=$(printf 'B45f: reconcile core APIs and restore vendor USB source\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$semantic_f_tree" -p "$semantic")
git -C "$src" checkout --detach --force "$semantic_f"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD^^^)" = "$checkpoint"
printf 'semantic_f_candidate=%s\nsemantic_f_tree=%s\n' "$semantic_f" "$semantic_f_tree" >> "$report/manifest.txt"
printf 'semantic_f_repair_files=17\n' >> "$report/result.txt"

phase=semantic-repair-b45g
python3 "$GITHUB_WORKSPACE/migration/incremental/repair-b45g.py" "$src"
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only | wc -l)" -eq 29
git -C "$src" diff --binary > "$report/B45g-semantic.patch"
git -C "$src" add -u
semantic_g_tree=$(git -C "$src" write-tree)
semantic_g=$(printf 'B45g: migrate camera, video, Bluetooth, ION and USB gadget interfaces\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$semantic_g_tree" -p "$semantic_f")
git -C "$src" checkout --detach --force "$semantic_g"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD^^^^)" = "$checkpoint"
printf 'semantic_g_candidate=%s\nsemantic_g_tree=%s\n' "$semantic_g" "$semantic_g_tree" >> "$report/manifest.txt"
printf 'semantic_g_repair_files=29\n' >> "$report/result.txt"
# The preceding log named a different member than the displayed source line.
# Capture actual candidate and macro definitions rather than guessing a repair.
{
    git -C "$src" rev-parse HEAD:drivers/net/wireguard/socket.c
    git -C "$src" grep -n -E 'ipv6_dst_lookup(_flow)?' HEAD -- drivers/net/wireguard include/net/addrconf.h || true
    git -C "$src" ls-tree -r --name-only HEAD -- drivers/usb/gadget | grep -E 'udc|core' || true
} > "$report/wireguard-usb-context.txt"
cat "$report/wireguard-usb-context.txt"

phase=semantic-repair-b45h
python3 - "$src" <<'PY'
import pathlib, hashlib, sys
root = pathlib.Path(sys.argv[1])
p = root/'drivers/net/wireguard/socket.c'
def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
raw = p.read_bytes()
assert blob(raw) == '0414d7a6ce74141cd2ca365bfd1da727691e27ec'
assert b'struct dst_entry *(*ipv6_dst_lookup_flow)(struct net *net,' in (root/'include/net/addrconf.h').read_bytes()
assert b'#define ipv6_dst_lookup_flow(a, b, c, d) ipv6_dst_lookup(a, b, &dst, c)' in (root/'drivers/net/wireguard/compat/compat.h').read_bytes()
old = b'\t\tdst = ipv6_stub->ipv6_dst_lookup_flow(sock_net(sock), sock, &fl,'
new = b'\t\t/* This vendor tree already has the backported native flow lookup. */\n\t\tdst = (ipv6_stub->ipv6_dst_lookup_flow)(sock_net(sock), sock, &fl,'
assert raw.count(old) == 1
fixed = raw.replace(old, new)
assert blob(fixed) == '1e639280e43930b8bd9101e72aeef1be26a530bd'
p.write_bytes(fixed)
print('B45h repaired WireGuard native IPv6 flow lookup:', blob(fixed))
PY
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only)" = drivers/net/wireguard/socket.c
git -C "$src" diff --binary > "$report/B45h-semantic.patch"
git -C "$src" add -- drivers/net/wireguard/socket.c
semantic_h_tree=$(git -C "$src" write-tree)
semantic_h=$(printf 'B45h: use native backported IPv6 flow lookup in WireGuard\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$semantic_h_tree" -p "$semantic_g")
git -C "$src" checkout --detach --force "$semantic_h"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD^^^^^)" = "$checkpoint"
printf 'semantic_h_candidate=%s\nsemantic_h_tree=%s\n' "$semantic_h" "$semantic_h_tree" >> "$report/manifest.txt"
printf 'semantic_h_repair_files=1\n' >> "$report/result.txt"

phase=semantic-repair-b45i
python3 - "$src" <<'PY'
import pathlib, hashlib, sys
root = pathlib.Path(sys.argv[1])
def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
p = root/'net/unix/af_unix.c'
raw = p.read_bytes()
assert blob(raw) == '53704958459f36235713746b453c96682d383780'
scm = (root/'net/unix/scm.c').read_bytes()
print('B45i SCM implementation blob:', blob(scm))
assert blob(scm) == 'cd6b8efc131d847beafcebc10f5c7a5553f4bcea', 'SCM implementation differs from inspected Samsung parent'
for symbol in (b'unix_detach_fds', b'unix_destruct_scm', b'unix_attach_fds'):
    assert b'EXPORT_SYMBOL('+symbol+b');' in scm
assert b'READ_ONCE(user->unix_inflight)' in scm
lines = raw.splitlines(keepends=True)
assert lines[1569].startswith(b'void unix_detach_fds(')
assert lines[1639].startswith(b'static int unix_scm_to_skb(')
fixed = b''.join(lines[:1569]+lines[1639:])
assert blob(fixed) == '0fd63e10a030c53139e95f4aaa38bc6f95dbc98c'
assert fixed.count(b'unix_attach_fds(')==1
assert fixed.count(b'unix_detach_fds(')==2
assert fixed.count(b'unix_destruct_scm')==1
assert b'too_many_unix_fds' not in fixed and b'MAX_RECURSION_LEVEL' not in fixed
p.write_bytes(fixed)
print('B45i removed redundant Unix SCM implementation:', blob(fixed))
PY
git -C "$src" diff --check
test "$(git -C "$src" diff --name-only)" = net/unix/af_unix.c
git -C "$src" diff --binary > "$report/B45i-semantic.patch"
git -C "$src" add -- net/unix/af_unix.c
semantic_i_tree=$(git -C "$src" write-tree)
semantic_i=$(printf 'B45i: retain shared vendor Unix SCM implementation\n' | git -C "$src" -c user.name='Kernel integration diagnostic' -c user.email='kernel-integration@localhost' commit-tree "$semantic_i_tree" -p "$semantic_h")
git -C "$src" checkout --detach --force "$semantic_i"
test -z "$(git -C "$src" status --porcelain)"
test "$(git -C "$src" rev-parse HEAD^^^^^^)" = "$checkpoint"
printf 'semantic_i_candidate=%s\nsemantic_i_tree=%s\n' "$semantic_i" "$semantic_i_tree" >> "$report/manifest.txt"
printf 'semantic_i_repair_files=1\n' >> "$report/result.txt"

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
