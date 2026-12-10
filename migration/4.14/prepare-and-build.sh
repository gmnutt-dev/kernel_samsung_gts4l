#!/usr/bin/env bash
# M12b: restore Samsung GX/MX source-clock and PLL voting, activate full GFXCC trial. Samsung hardware graft onto the OnePlus CAF 4.14 kernel.
# Never flash this integration trial: compiling is not proof of board compatibility.
set -euo pipefail
dest="$(realpath "$1")"
# Keep pinned base repositories on persistent storage, independent of the
# volatile source worktrees, Kbuild output and artifacts on this runner.
donor_rev=3719013ea210a7a84848027c71ed4146e1f56b7a
samsung_rev=a6ddd116ae518389c81811fdde7e134a448c2548
cache_root="$(dirname "$(realpath "$ARTIFACT_ROOT")")/migration414-cache"
mkdir -p "$cache_root"
test "$(findmnt -n -o FSTYPE -T "$cache_root")" = tmpfs
exec 9>"$cache_root/build.lock"
flock 9
work="$cache_root/$donor_rev-$samsung_rev"
mkdir -p "$work"
trap 'rc=$?; printf "exit_code=%s\n" "$rc" > "$dest/result.txt"; exit "$rc"' EXIT
donor="$work/donor"
samsung="$work/samsung"
out="$work/out"

# Runner-owned storage; override if HOME is not on a persistent volume.
# Refuse known volatile filesystems rather than silently using RAM again.
source_root="${MIGRATION_SOURCE_CACHE_ROOT:-$HOME/.cache/kernel_samsung_gts4l/migration414-sources}"
mkdir -p "$source_root"
source_root="$(realpath "$source_root")"
source_fs="$(findmnt -n -o FSTYPE -T "$source_root")"
case "$source_fs" in
    ""|tmpfs|ramfs|devtmpfs)
        printf 'ERROR: source cache must be on persistent disk: %s (%s)\n' "$source_root" "$source_fs" >&2
        exit 1
        ;;
esac
printf 'Persistent source cache: %s (filesystem %s)\n' "$source_root" "$source_fs"
# Protect base population from other processes using the same persistent cache.
exec 8>"$source_root/source.lock"
flock 8
checkout() {
    local url="$1" rev="$2" dir="$3" name="$4"
    local base="$source_root/$name-$rev.git" stage
    if [[ -e "$base" ]]; then
        # An existing invalid cache is an error, not permission to delete it.
        test "$(git -C "$base" rev-parse --is-bare-repository)" = true
        git -C "$base" cat-file -e "$rev^{commit}"
        test "$(git -C "$base" rev-parse refs/heads/pinned)" = "$rev"
        printf 'PERSISTENT CACHE HIT: %s %s (no network fetch)\n' "$name" "$rev"
    else
        # Seed a bare repository from the existing downloaded RAM cache FIRST.
        # Fetch only the pinned commit/tree, not staged migration changes.
        # Populate a sibling temporary directory, then publish atomically.
        stage="$(mktemp -d "$source_root/.$name-$rev.XXXXXX")"
        git init -q --bare "$stage"
        if [[ -d "$dir/.git" ]] && git -C "$dir" cat-file -e "$rev^{commit}" 2>/dev/null; then
            printf 'PERSISTENT CACHE SEED FROM RAM: %s %s (no network fetch)\n' "$name" "$rev"
            git -C "$stage" fetch --depth=1 --no-tags --update-shallow "$dir" "$rev"
        else
            printf 'PERSISTENT CACHE MISS: fetching %s %s\n' "$url" "$rev"
            git -C "$stage" fetch --depth=1 --no-tags "$url" "$rev"
        fi
        git -C "$stage" update-ref refs/heads/pinned "$rev"
        git -C "$stage" symbolic-ref HEAD refs/heads/pinned
        git -C "$stage" fsck --connectivity-only --no-dangling
        test ! -e "$stage/objects/info/alternates"
        mv -T -- "$stage" "$base"
        printf 'PERSISTENT CACHE READY: %s\n' "$base"
    fi
    if [[ ! -d "$dir/.git" ]]; then
        git init -q "$dir"
    fi
    if ! git -C "$dir" cat-file -e "$rev^{commit}" 2>/dev/null; then
        printf 'RAM CACHE MISS: restoring %s %s from persistent disk (no network fetch)\n' "$name" "$rev"
        git -C "$dir" fetch --depth=1 --no-tags --update-shallow "$base" "$rev"
    else
        printf 'RAM CACHE HIT: %s %s (no network fetch)\n' "$name" "$rev"
    fi
    # Restore exact pinned base before reapplying the migration recipe.
    # Keep all source worktree objects on RAM disk, including local .git.
    git -C "$dir" reset --hard "$rev"
    git -C "$dir" clean -fdx
    test "$(git -C "$dir" rev-parse HEAD)" = "$rev"
}
checkout https://github.com/OnePlus-5-T/4.14-kernel-oneplus-msm8998.git "$donor_rev" "$donor" donor
checkout https://github.com/Inkypen79/kernel_samsung_gts4l.git "$samsung_rev" "$samsung" samsung
# Source stores are now complete; the RAM build lock remains held.
flock -u 8
exec 8>&-
# Preserve out-of-tree build output at a stable path; clean when toolchain
# or explicit clean-build request changes. Kbuild tracks source/config deps.
toolchain_id="$(sha256sum "$TOOLCHAIN/bin/aarch64-linux-gnu-gcc" | cut -d ' ' -f1):$(gcc -dumpfullversion -dumpversion)"
if [[ "${MIGRATION_CLEAN_BUILD:-0}" = 1 || ! -f "$work/toolchain-id" || "$(cat "$work/toolchain-id")" != "$toolchain_id" ]]; then
    rm -rf -- "$out"
    printf '%s\n' "$toolchain_id" > "$work/toolchain-id"
    echo 'Kbuild: clean output'
else
    echo 'Kbuild: reusing existing output'
fi
mkdir -p "$out"
{
    printf 'donor_commit=%s\nsamsung_commit=%s\n' "$donor_rev" "$samsung_rev"
    printf 'migration_commit=%s\n' "${GITHUB_SHA:-unknown}"
    printf 'persistent_source_root=%s\npersistent_source_fs=%s\nram_work_root=%s\n' "$source_root" "$source_fs" "$work"
    printf 'device=SM-T830\nstage=M18f\nstatus=Native relocatable ARM64 with runtime nokaslr diagnostic, NOT FLASHABLE\n'
} > "$dest/manifest.txt"
# Import only missing Samsung files. Never replace shared 4.14 drivers/headers.
# Preserve and report existing-path differences for subsequent manual reconciliation.
import() {
    local p
    while IFS= read -r -d '' p; do
        if [[ -e "$donor/$p" || -L "$donor/$p" ]]; then
            if ! cmp -s "$samsung/$p" "$donor/$p"; then
                printf '%s\n' "$p" >> "$dest/colliding-paths.txt"
            fi
        else
            mkdir -p "$donor/$(dirname "$p")"
            cp -a -- "$samsung/$p" "$donor/$p"
            printf '%s\n' "$p" >> "$dest/imported-paths.txt"
        fi
    done < <(git -C "$samsung" ls-files -z -- "$@")
}
add_line() {
    local file="$1" line="$2"
    test -f "$donor/$file"
    if ! grep -Fxq -- "$line" "$donor/$file"; then
        printf '\n%s\n' "$line" >> "$donor/$file"
    fi
}
link_kconfig() {
    test -f "$donor/$2/Kconfig"
    add_line "$1" "source \"$2/Kconfig\""
}
: > "$dest/imported-paths.txt"
: > "$dest/colliding-paths.txt"
import drivers/input/touchscreen/stm_fts1ba90a \
       drivers/input/touchscreen/synaptics_dsx2 \
       drivers/input/wacom drivers/staging/samsung \
       drivers/battery_v2 drivers/muic drivers/ccic \
       drivers/usb/notify drivers/usb/manager \
       drivers/video/fbdev/msm/samsung \
       'drivers/mfd/s2mu004*' drivers/input/sec_tsp_log.c \
       'include/linux/sec*' 'include/linux/qcom/sec*' \
       'include/linux/battery*' 'include/linux/muic*' \
       'include/linux/ccic*' 'include/linux/mfd/s2mu004*' \
       'include/linux/usb/manager/*' 'include/linux/usb/notify*' \
       'include/linux/usb/usblog*' 'include/linux/input/tui*' \
       'include/linux/input/sec*' 'include/linux/input/wacom*' \
       include/linux/t-base-tui.h include/linux/wakelock.h \
       include/linux/usb_notify.h include/linux/host_notify.h \
       include/linux/vbus_notifier.h 'include/linux/mfd/samsung/*' \
       include/linux/external_notify.h include/linux/usb_hw_param.h \
       include/linux/usblog_proc_notify.h \
       drivers/input/sec_cmd.c drivers/soc/samsung/sec_class.c \
       drivers/misc/sec_param.c drivers/motor/s2mu004_haptic.c \
       include/linux/s2mu004_haptic.h
# M1: use existing wakeup_source implementation; legacy header is a wrapper.
# Apply narrowly scoped edits against the pinned donor and Samsung files.
python3 - "$donor" <<'PY'
from pathlib import Path
import re, sys
root = Path(sys.argv[1])
def edit(path, old, new, count=1):
    p = root / path
    s = p.read_text()
    assert s.count(old) == count, (path, old, s.count(old))
    p.write_text(s.replace(old, new))
def regex(path, pattern, replacement, count=1):
    p = root / path
    s,n = re.subn(pattern, replacement, p.read_text(), flags=re.M)
    assert n == count, (path, pattern, n)
    p.write_text(s)
# Add numeric property before the string-property range; sysfs indexes
# its attribute array by the enum value. Keep both definitions in sync.
edit("include/linux/power_supply.h", "\tPOWER_SUPPLY_PROP_CHARGE_COUNTER_EXT,", "\tPOWER_SUPPLY_PROP_POWER_DESIGN,\n\tPOWER_SUPPLY_PROP_CHARGE_COUNTER_EXT,")
edit("drivers/power/supply/power_supply_sysfs.c", "\tPOWER_SUPPLY_ATTR(charge_counter_ext),", "\tPOWER_SUPPLY_ATTR(power_design),\n\tPOWER_SUPPLY_ATTR(charge_counter_ext),")
# Use the checked power_supply API rather than an unchecked callback.
edit("drivers/battery_v2/sec_battery_data.c", "psy->desc->set_property(psy, POWER_SUPPLY_PROP_POWER_DESIGN, &value);", "power_supply_set_property(psy, POWER_SUPPLY_PROP_POWER_DESIGN, &value);")
# Restore input logging via dev_*; no fake success for hardware functions.
# SECLOG is only a diagnostic prefix in this compatibility layer.
p = root / "include/linux/input.h"
s = p.read_text()
pos = s.rfind("#endif")
assert pos >= 0
p.write_text(s[:pos] + """
/* Samsung driver logging compatibility for the migration. */
#ifndef SECLOG
#define SECLOG "sec"
#endif
#ifndef input_err
#define input_err(mode, dev, fmt, ...) dev_err(dev, fmt, ##__VA_ARGS__)
#define input_info(mode, dev, fmt, ...) dev_info(dev, fmt, ##__VA_ARGS__)
#define input_dbg(mode, dev, fmt, ...) dev_dbg(dev, fmt, ##__VA_ARGS__)
#endif
""" + "\n" + s[pos:])
# Use the donor's native fence headers. The imported panel common header
# has no active declarations using legacy sync_fence/sw_sync types.
edit("drivers/video/fbdev/msm/samsung/ss_dsi_panel_common.h", "#include <linux/sync.h>\n#include <linux/sw_sync.h>", "#include <linux/dma-fence.h>\n#include <linux/sync_file.h>")
# DP AUX uses no legacy msm-clk API in this source.
edit("drivers/video/fbdev/msm/mdss_dp_aux.c", "#include <linux/clk/msm-clk.h>\n", "")
# The donor moved IRQ helpers into the non-WALT branch by mistake.
p = root / "kernel/sched/sched.h"
s = p.read_text()
start = s.index("#ifdef HAVE_SCHED_AVG_IRQ\nstatic inline unsigned long cpu_util_irq")
end = s.index("#endif", start) + len("#endif")
block = s[start:end]
s = s[:start] + s[end:]
anchor = "#endif\t/* CONFIG_SCHED_WALT */"
pos = s.index(anchor, start) + len(anchor)
s = s[:pos] + "\n\n" + block + s[pos:]
p.write_text(s)
# NTFS uses the raw version value, not the queried-bit encoding.
for file in ["fs/ntfs/inode.c", "fs/ntfs/mft.c"]:
    edit(file, "vi->i_version = 1;", "atomic64_set(&vi->i_version, 1);")
# Fix the malformed inline fallbacks, without changing enabled codec code.
p = root / "techpack/audio/asoc/codecs/wsa881x.h"
s = p.read_text()
a,b = s.split("#else",1)
b = b.replace("extern int wsa881x_set_channel_map(", "static inline int wsa881x_set_channel_map(")
b = b.replace("u8 *port_type);", "u8 *port_type)")
b = b.replace("extern int wsa881x_codec_info_create_codec_entry(", "static inline int wsa881x_codec_info_create_codec_entry(")
b = b.replace("void wsa881x_regmap_defaults(", "static inline void wsa881x_regmap_defaults(")
p.write_text(a+"#else"+b)
# ACPI must use the ACPI-aware initializer, not an OF-only node.
edit("drivers/irqchip/irq-gic-v3.c", "gicv2m_init_gicv3(&node->fwnode, gic_data.domain);", "gicv2m_init(domain_handle, gic_data.domain);")
# Matching enabled-config accessor, using the donor's actual state.
edit("drivers/power/reset/msm-poweroff.c", "static void enable_emergency_dload_mode(void)\n{\n\tint ret;", "static bool get_dload_mode(void)\n{\n\treturn dload_mode_enabled;\n}\n\nstatic void enable_emergency_dload_mode(void)\n{\n\tint ret;")
# M17a build fix: DLOAD sysfs helpers are used under QCOM_DLOAD_MODE,
# independently of KASLR. Leave the actual KASLR IMEM operations guarded.
edit("drivers/power/reset/msm-poweroff.c", "#ifdef CONFIG_RANDOMIZE_BASE\n\n/* interface for exporting attributes */", "#ifdef CONFIG_QCOM_DLOAD_MODE\n\n/* interface for exporting attributes */")
edit("drivers/power/reset/msm-poweroff.c", "#if defined(CONFIG_RANDOMIZE_BASE) && defined(CONFIG_QCOM_DLOAD_MODE)\nstatic ssize_t attr_show", "#ifdef CONFIG_QCOM_DLOAD_MODE\nstatic ssize_t attr_show")
edit("drivers/power/reset/msm-poweroff.c", "#endif /* CONFIG_RANDOMIZE_BASE */\n\nstatic int msm_reboot_call", "#endif /* CONFIG_QCOM_DLOAD_MODE */\n\nstatic int msm_reboot_call")
# M17d: restore the M17a entry code and test only the original Samsung
# non-PROCA image header convention. Do not add PROCA/TEE code.
edit("arch/arm64/kernel/head.S", "\t.quad\t0\t\t\t\t// reserved\n\t.quad\t0\t\t\t\t// reserved\n\t.quad\t0\t\t\t\t// reserved\n\t.ascii\t\"ARM\\x64\"", "\t.quad\t0\t\t\t\t// reserved\n\t.quad\t0xecefecef\t\t\t// Samsung non-PROCA image marker\n\t.quad\t0\t\t\t\t// reserved\n\t.ascii\t\"ARM\\x64\"")
# M18f: extend the early parser to honor a built-in nokaslr token when
# CMDLINE_EXTEND is selected, without dropping firmware boot arguments.
# Keep the donor's early FDT mapping, seed wiping and relocation machinery.
edit("arch/arm64/kernel/kaslr.c", "\tcmdline = kaslr_get_cmdline(fdt);\n\tstr = strstr(cmdline, \"nokaslr\");", "\tif (IS_ENABLED(CONFIG_CMDLINE_EXTEND)) {\n\t\tcmdline = CONFIG_CMDLINE;\n\t\tstr = strstr(cmdline, \"nokaslr\");\n\t\tif (str && (str == cmdline || *(str - 1) == ' ') &&\n\t\t    (!str[7] || str[7] == ' '))\n\t\t\treturn 0;\n\t}\n\n\tcmdline = kaslr_get_cmdline(fdt);\n\tstr = strstr(cmdline, \"nokaslr\");")
# QDSS gadget belongs to the existing endpoint owner.
edit("drivers/usb/gadget/function/u_qdss.c", "struct f_qdss *qdss = data_ep->driver_data;", "struct f_qdss *qdss = data_ep->driver_data;\n\tstruct usb_gadget *gadget = qdss->gadget;")
edit("drivers/usb/gadget/function/u_qdss.c", "struct f_qdss *qdss = ep->driver_data;\n\tint res = 0;", "struct f_qdss *qdss = ep->driver_data;\n\tstruct usb_gadget *gadget = qdss->gadget;\n\tint res = 0;")
edit("drivers/usb/gadget/function/u_qdss.c", "int uninit_data(struct usb_ep *ep)\n{\n\tint res = 0;", "int uninit_data(struct usb_ep *ep)\n{\n\tstruct f_qdss *qdss = ep->driver_data;\n\tstruct usb_gadget *gadget = qdss->gadget;\n\tint res = 0;")
# Normalize the bit mask to boolean (destination may be a 1-bit field).
edit("drivers/staging/qcacld-3.0/core/mac/src/pe/lim/lim_api.c", "ft_session->limRmfEnabled = parse_rsn.RSN_Cap[0] & 0x80;", "ft_session->limRmfEnabled = !!(parse_rsn.RSN_Cap[0] & 0x80);")
PY
# M2: restore Samsung interface extensions without replacing whole core files.
python3 - "$donor" "$samsung" <<'PY'
from pathlib import Path
import re, sys
root, oldroot = map(Path, sys.argv[1:])
def edit(path, old, new):
    p = root / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old, s.count(old))
    p.write_text(s.replace(old, new))
def before(path, anchor, text):
    edit(path, anchor, text + anchor)
def region(path, start, end):
    s = (oldroot / path).read_text()
    a = s.index(start)
    b = s.index(end, a)
    return s[a:b]
# Public declaration of donor's ACPI-aware GIC initializer.
before("include/linux/irqchip/arm-gic-common.h", "int gicv2m_init_gicv3(", "int gicv2m_init(struct fwnode_handle *parent_handle,\n\t\tstruct irq_domain *parent);\n\n")
# Restore Samsung's numeric input ABI, without overwriting donor key codes.
keys = ["KEY_WAKEUP_UNLOCK", "KEY_RECENT", "KEY_SIDE_GESTURE",
        "KEY_BLACK_UI_GESTURE", "KEY_SIDE_GESTURE_RIGHT", "KEY_SIDE_GESTURE_LEFT"]
p = root / "include/uapi/linux/input-event-codes.h"
src = (oldroot / p.relative_to(root)).read_text()
dst = p.read_text()
lines = []
for key in keys:
    match = re.search(r"^#define\s+" + key + r"\s+(0x[0-9a-fA-F]+|\d+)\b.*$", src, re.M)
    assert match, key
    value = int(match.group(1), 0)
    for name, number in re.findall(r"^#define\s+(KEY_\w+)\s+(0x[0-9a-fA-F]+|\d+)\b", dst, re.M):
        assert int(number, 0) != value or name == key, (key, name, value)
    if not re.search(r"^#define\s+" + key + r"\b", dst, re.M):
        lines.append(match.group(0))
before(str(p.relative_to(root)), "#define KEY_MAX", "\n".join(lines) + "\n\n")
before("drivers/input/wacom/wacom_i2c.c", "#include <linux/kernel.h>", "#include <linux/module.h>\n")
edit("include/linux/input.h", "#define input_dbg(mode, dev, fmt, ...) dev_dbg(dev, fmt, ##__VA_ARGS__)", "#define input_dbg(mode, dev, fmt, ...) dev_dbg(dev, fmt, ##__VA_ARGS__)\n#define input_raw_info(mode, dev, fmt, ...) dev_info(dev, fmt, ##__VA_ARGS__)\n/* Dedicated Samsung log buffer is not yet integrated. */\n#define input_log_fix() do { } while (0)")
# Port the actual Samsung input enable/disable lifecycle and sysfs attribute.
edit("include/linux/input.h", "\tunsigned int users;\n", "\tunsigned int users;\n\tunsigned int users_private;\n\tbool disabled;\n")
edit("drivers/input/input.c", "\tif (!dev->users++ && dev->open)\n\t\tretval = dev->open(dev);\n\n\tif (retval) {\n\t\tdev->users--;", "\tdev->users_private++;\n\tif (!dev->disabled && !dev->users++ && dev->open)\n\t\tretval = dev->open(dev);\n\n\tif (retval) {\n\t\tdev->users_private--;\n\t\tif (!dev->disabled)\n\t\t\tdev->users--;")
edit("drivers/input/input.c", "\tif (!--dev->users && dev->close)\n\t\tdev->close(dev);", "\t--dev->users_private;\n\tif (!dev->disabled && !--dev->users && dev->close)\n\t\tdev->close(dev);")
helpers = region("drivers/input/input.c", "static int input_enable_device(", "/*\n * Simulate keyup events")
before("drivers/input/input.c", "/*\n * Simulate keyup events", helpers)
attrs = region("drivers/input/input.c", "static ssize_t input_dev_show_enabled(", "static struct attribute *input_dev_attrs[]")
before("drivers/input/input.c", "static struct attribute *input_dev_attrs[]", attrs)
edit("drivers/input/input.c", "\t&dev_attr_properties.attr,", "\t&dev_attr_properties.attr,\n\t&dev_attr_enabled.attr,")
# Keep enum and sysfs property indexes aligned. Numeric properties must
# precede the string range in this driver.
edit("include/linux/power_supply.h", "\tPOWER_SUPPLY_PROP_POWER_DESIGN,", "\tPOWER_SUPPLY_PROP_CURRENT_FULL,\n\tPOWER_SUPPLY_PROP_POWER_DESIGN,")
edit("drivers/power/supply/power_supply_sysfs.c", "\tPOWER_SUPPLY_ATTR(power_design),", "\tPOWER_SUPPLY_ATTR(current_full),\n\tPOWER_SUPPLY_ATTR(power_design),")
edit("include/linux/power_supply.h", "\tPOWER_SUPPLY_PROP_BATTERY_TYPE,\n", "\tPOWER_SUPPLY_PROP_BATTERY_TYPE,\n\tPOWER_SUPPLY_PROP_MAX,\n\tPOWER_SUPPLY_EXT_PROP_MAX = POWER_SUPPLY_PROP_MAX + 256,\n")
edit("include/linux/power_supply.h", "\tPOWER_SUPPLY_HEALTH_HOT,", "\tPOWER_SUPPLY_HEALTH_HOT,\n\tPOWER_SUPPLY_HEALTH_UNDERVOLTAGE,\n\tPOWER_SUPPLY_HEALTH_OVERHEATLIMIT,\n\tPOWER_SUPPLY_HEALTH_MAX,")
# Guard text lookup for Samsung extended health values (not all have names).
p = root / "drivers/power/supply/power_supply_sysfs.c"
s = p.read_text()
a = s.index("static const char * const power_supply_health_text[]")
b = s.index("};", a)
s = s[:b] + '\t[POWER_SUPPLY_HEALTH_UNDERVOLTAGE] = "Under voltage",\n\t[POWER_SUPPLY_HEALTH_OVERHEATLIMIT] = "Overheat limit",\n' + s[b:]
p.write_text(s)
edit("drivers/power/supply/power_supply_sysfs.c", 'else if (off == POWER_SUPPLY_PROP_HEALTH)\n\t\treturn sprintf(buf, "%s\\n",\n\t\t\t       power_supply_health_text[value.intval]);', 'else if (off == POWER_SUPPLY_PROP_HEALTH) {\n\t\tif (value.intval < 0 || value.intval >= ARRAY_SIZE(power_supply_health_text) ||\n\t\t    !power_supply_health_text[value.intval])\n\t\t\treturn sprintf(buf, "%d\\n", value.intval);\n\t\treturn sprintf(buf, "%s\\n", power_supply_health_text[value.intval]);\n\t}')
# Native IIO port: preserve the original raw-vs-physical selection.
# DT consumer channel mappings and calibration still need hardware audit.
# Never return fabricated readings for a missing channel.
edit("drivers/battery_v2/include/sec_battery.h", "#include <linux/qpnp/qpnp-adc.h>", "#include <linux/iio/consumer.h>")
p = root / "drivers/battery_v2/sec_adc.c"
s = p.read_text()
a = s.index("static struct qpnp_vadc_chip *adc_client;")
b = s.index("static void sec_bat_adc_ap_exit", a)
s = s[:a] + """
static const char *const gts4l_adc_names[SEC_BAT_ADC_CHANNEL_NUM] = {
    [SEC_BAT_ADC_CHANNEL_TEMP] = "adc-temp",
    [SEC_BAT_ADC_CHANNEL_BAT_CHECK] = "adc-bat",
    [SEC_BAT_ADC_CHANNEL_USB_TEMP] = "adc-usb-temp",
    [SEC_BAT_ADC_CHANNEL_CHG_TEMP] = "adc-chg-temp",
    [SEC_BAT_ADC_CHANNEL_WPC_TEMP] = "adc-wpc-temp",
    [SEC_BAT_ADC_CHANNEL_INBAT_VOLTAGE] = "adc-in-bat",
    [SEC_BAT_ADC_CHANNEL_BLKT_TEMP] = "adc-blkt-temp",
    [SEC_BAT_ADC_CHANNEL_SLAVE_CHG_TEMP] = "adc-slave-chg-temp",
};

static void sec_bat_adc_ap_init(struct platform_device *pdev,
        struct sec_battery_info *battery)
{
    /* Channels are obtained per read; missing DT mappings fail explicitly. */
}

static int sec_bat_adc_ap_read(struct sec_battery_info *battery, int channel)
{
    struct iio_channel *adc;
    int data, ret, tries;
    if (channel == SEC_BAT_ADC_CHANNEL_TEMP_AMBIENT)
        return 33000; /* Original board's fixed ambient value. */
    if (channel < 0 || channel >= SEC_BAT_ADC_CHANNEL_NUM ||
        !gts4l_adc_names[channel])
        return -EINVAL;
    adc = iio_channel_get(battery->dev, gts4l_adc_names[channel]);
    if (IS_ERR(adc))
        return PTR_ERR(adc);
    for (tries = 0; tries < RETRY_CNT; tries++) {
        if (channel == SEC_BAT_ADC_CHANNEL_BAT_CHECK ||
            channel == SEC_BAT_ADC_CHANNEL_INBAT_VOLTAGE)
            ret = iio_read_channel_processed(adc, &data);
        else
            ret = iio_read_channel_raw(adc, &data);
        if (!ret)
            break;
    }
    iio_channel_release(adc);
    /* The VADC driver exposes processed voltage in millivolts. The
     * original battery-id consumer used microvolts; audit DT scaling. */
    if (ret)
        return ret;
    if (channel == SEC_BAT_ADC_CHANNEL_BAT_CHECK)
        return data * 1000;
    return data;
}

""" + s[b:]
p.write_text(s)
# Samsung-specific display data structures. Keep donor enum numbering for
# existing events, and allocate new Samsung event identifiers at the end.
panel = "drivers/video/fbdev/msm/mdss_panel.h"
before(panel, "struct mipi_panel_info {", "enum {\n\tMDSS_PANEL_BLANK_BLANK = 0,\n\tMDSS_PANEL_BLANK_UNBLANK,\n\tMDSS_PANEL_BLANK_LOW_POWER,\n\tMDSS_PANEL_BLANK_READY_TO_UNBLANK,\n};\n\n")
edit(panel, "\tMDSS_EVENT_MAX,", "\tMDSS_EVENT_MAX,\n\tMDSS_SAMSUNG_EVENT_START = MDSS_EVENT_MAX + 1,\n\tMDSS_SAMSUNG_EVENT_FRAME_UPDATE,\n\tMDSS_SAMSUNG_EVENT_FB_EVENT_CALLBACK,\n\tMDSS_SAMSUNG_EVENT_PANEL_RECOVERY,\n\tMDSS_SAMSUNG_EVENT_PANEL_ESD_RECOVERY,\n\tMDSS_SAMSUNG_EVENT_MULTI_RESOLUTION_START,\n\tMDSS_SAMSUNG_EVENT_MULTI_RESOLUTION_END,\n\tMDSS_SAMSUNG_EVENT_MAX,")
edit(panel, "\tchar wr_mem_start;", "\tchar wr_mem_start;\n\tchar wr_sidemem_continue;\n\tchar wr_sidemem_start;")
edit(panel, "\tint panel_power_state;", "\tint panel_power_state;\n\tint blank_state;\n\tint panel_state;")
edit(panel, "struct mdss_panel_data {\n", "struct mdss_panel_data {\n\tvoid *panel_private;\n")
dsi = "drivers/video/fbdev/msm/mdss_dsi.h"
edit(dsi, "\tint link_state;\n};", "\tint link_state;\n\tchar *read_size;\n\tchar *read_startoffset;\n\tchar *name;\n\tint exclusive_pass;\n};")
edit(dsi, "\tESD_MAX,", "\tESD_REG_IRQ,\n\tESD_MAX,")
edit(dsi, "struct mdss_dsi_ctrl_pdata {\n", "struct mdss_dsi_ctrl_pdata {\n\tint (*event_handler)(struct mdss_panel_data *pdata, int event, void *arg);\n")
before(dsi, "int mdss_dsi_panel_cmd_read(", "int mdss_samsung_parse_dcs_cmds(struct device_node *, struct dsi_panel_cmds *, char *, char *);\nint mdss_samsung_panel_cmd_read(struct mdss_dsi_ctrl_pdata *, struct dsi_panel_cmds *, int);\n")
edit("drivers/video/fbdev/msm/mdss_dsi_cmd.h", "#define CMD_REQ_DMA_TPG 0x0040", "#define CMD_REQ_DMA_TPG 0x0040\n#define CMD_REQ_BROADCAST 0x0080")
# Separate Samsung DT parser: Samsung read commands have two extra bytes.
# Do not change ordinary Qualcomm command parsing. Validate every length and
# release all temporary allocations on failure, including mixed read/write lists.
p = root / "drivers/video/fbdev/msm/mdss_dsi_panel.c"
with p.open("a") as f:
    f.write("""
#if IS_ENABLED(CONFIG_FB_MSM_MDSS_SAMSUNG)
static bool gts4l_dsi_read_cmd(u8 dtype)
{
    return dtype == DTYPE_GEN_READ || dtype == DTYPE_GEN_READ1 ||
           dtype == DTYPE_GEN_READ2 || dtype == DTYPE_DCS_READ;
}
int mdss_samsung_parse_dcs_cmds(struct device_node *np,
        struct dsi_panel_cmds *pcmds, char *cmd_key, char *link_key)
{
    const char *data;
    struct dsi_ctrl_hdr *hdr;
    char *buf, *bp, *name = NULL, *sizes = NULL, *offsets = NULL;
    struct dsi_cmd_desc *cmds = NULL;
    int len, blen, cnt = 0, i;
    bool read = false;
    data = of_get_property(np, cmd_key, &blen);
    if (!data || blen <= 0)
        return -EINVAL;
    buf = kmemdup(data, blen, GFP_KERNEL);
    if (!buf)
        return -ENOMEM;
    bp = buf; len = blen;
    while (len >= sizeof(*hdr)) {
        int extra;
        hdr = (struct dsi_ctrl_hdr *)bp;
        hdr->dlen = ntohs(hdr->dlen);
        extra = gts4l_dsi_read_cmd(hdr->dtype) ? 2 : 0;
        read |= extra != 0;
        if (hdr->dlen + extra > len - sizeof(*hdr))
            goto invalid;
        len -= sizeof(*hdr) + hdr->dlen + extra;
        bp += sizeof(*hdr) + hdr->dlen + extra;
        cnt++;
    }
    if (len || !cnt)
        goto invalid;
    cmds = kcalloc(cnt, sizeof(*cmds), GFP_KERNEL);
    name = kstrdup(cmd_key, GFP_KERNEL);
    if (read) {
        sizes = kcalloc(cnt, sizeof(*sizes), GFP_KERNEL);
        offsets = kcalloc(cnt, sizeof(*offsets), GFP_KERNEL);
    }
    if (!cmds || !name || (read && (!sizes || !offsets)))
        goto nomem;
    bp = buf;
    for (i = 0; i < cnt; i++) {
        hdr = (struct dsi_ctrl_hdr *)bp;
        cmds[i].dchdr = *hdr;
        bp += sizeof(*hdr);
        cmds[i].payload = bp;
        bp += hdr->dlen;
        if (gts4l_dsi_read_cmd(hdr->dtype)) {
            sizes[i] = *bp++;
            offsets[i] = *bp++;
        }
    }
    pcmds->buf = buf; pcmds->blen = blen;
    pcmds->cmds = cmds; pcmds->cmd_cnt = cnt;
    pcmds->name = name;
    pcmds->read_size = sizes; pcmds->read_startoffset = offsets;
    pcmds->link_state = DSI_HS_MODE;
    if (link_key) {
        data = of_get_property(np, link_key, NULL);
        if (!data || strcmp(data, "dsi_hs_mode"))
            pcmds->link_state = DSI_LP_MODE;
    }
    return 0;
nomem:
    kfree(name); kfree(cmds); kfree(sizes); kfree(offsets); kfree(buf);
    return -ENOMEM;
invalid:
    kfree(buf);
    return -EINVAL;
}
int mdss_samsung_panel_cmd_read(struct mdss_dsi_ctrl_pdata *ctrl,
        struct dsi_panel_cmds *pcmds, int read_size)
{
    struct dcs_cmd_req req = { 0 };
    int rc;
    if (!ctrl || !pcmds || !pcmds->cmds || !pcmds->cmd_cnt)
        return -EINVAL;
    if (ctrl->panel_data.panel_info.dcs_cmd_by_left &&
        ctrl->ndx != DSI_CTRL_LEFT)
        return -EINVAL;
    if (!read_size && pcmds->read_size)
        read_size = (u8)pcmds->read_size[0];
    if (read_size <= 0)
        return -EINVAL;
    req.cmds = pcmds->cmds;
    req.cmds_cnt = 1;
    req.flags = CMD_REQ_RX | CMD_REQ_COMMIT;
    req.rlen = read_size;
    req.rbuf = ctrl->rx_buf.data;
    rc = mdss_dsi_cmdlist_put(ctrl, &req);
    return rc < 0 ? rc : ctrl->rx_buf.len;
}
#endif
""")
# Samsung callback entry points, wired after native controller setup.
p = "drivers/video/fbdev/msm/mdss_dsi.c"
before(p, '#include "mdss_dsi.h"', '#if IS_ENABLED(CONFIG_FB_MSM_MDSS_SAMSUNG)\n#include "samsung/ss_dsi_panel_common.h"\n#endif\n')
before(p, '\tpr_debug("%s: Panel data initialized\\n", __func__);', '#if IS_ENABLED(CONFIG_FB_MSM_MDSS_SAMSUNG)\n\tmdss_samsung_panel_init(pan_node, ctrl_pdata);\n\tmdss_samsung_panel_parse_dt(pan_node, ctrl_pdata);\n#endif\n')
edit(p, '\tdefault:\n\t\tpr_debug("%s: unhandled event=%d\\n", __func__, event);', '\tdefault:\n#if IS_ENABLED(CONFIG_FB_MSM_MDSS_SAMSUNG)\n\t\tif (ctrl_pdata->event_handler && event >= MDSS_SAMSUNG_EVENT_START) {\n\t\t\trc = ctrl_pdata->event_handler(pdata, event, arg);\n\t\t\tbreak;\n\t\t}\n#endif\n\t\tpr_debug("%s: unhandled event=%d\\n", __func__, event);')
# Track actual donor panel-on/off transitions, not arbitrary defaults.
p = "drivers/video/fbdev/msm/mdss_dsi_panel.c"
edit(p, "\tctrl->is_panel_on = true;", "\tctrl->is_panel_on = true;\n\tpinfo->panel_state = true;\n\tpinfo->blank_state = MDSS_PANEL_BLANK_UNBLANK;")
edit(p, "\tctrl->is_panel_on = false;", "\tctrl->is_panel_on = false;\n\tpinfo->panel_state = false;\n\tpinfo->blank_state = MDSS_PANEL_BLANK_BLANK;")
# Legacy debug image dumping dereferences private ION internals and writes
# reserved splash memory. Exclude this optional diagnostic, not display I/O.
p = root / "drivers/video/fbdev/msm/samsung/ss_dsi_panel_debug.c"
s = p.read_text()
a = s.index('#include "../../../../staging/android/ion/ion_priv.h"')
b = s.index("static ssize_t mdss_samsung_dump_regs_debug", a)
s = s[:a] + """
void samsung_image_dump_worker(struct samsung_display_driver_data *vdd,
        struct work_struct *work)
{
    pr_warn_once("Samsung legacy ION image dump unavailable on 4.14\\n");
}
void samsung_mdss_image_dump(void)
{
    pr_warn_once("Samsung legacy ION image dump unavailable on 4.14\\n");
}

""" + s[b:]
p.write_text(s)
# Remaining POC/clock, broadcast handling, ESD, xlog and panel power/brightness
# hook reconciliation are intentionally NOT replaced by dummy callbacks.
PY
# M3: reconcile power-supply extensions and optional display diagnostics.
python3 - "$donor" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
def edit(path, old, new):
    p = root / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old, s.count(old))
    p.write_text(s.replace(old, new))
def replace_function(path, start, next_marker, body):
    p = root / path
    s = p.read_text()
    a = s.index(start)
    b = s.index(next_marker, a)
    brace = s.index("{", a, b)
    p.write_text(s[:brace] + "{\n" + body + "\n}\n\n" + s[b:])
h = "include/linux/power_supply.h"
sysfs = "drivers/power/supply/power_supply_sysfs.c"
# Add numeric properties before the string range, paired with attributes.
props = ["CHARGE_OTG_CONTROL", "CHARGE_UNO_CONTROL", "AFC_CHARGER_MODE",
         "FILTER_CFG", "CHARGE_POWERED_OTG_CONTROL"]
edit(h, "\tPOWER_SUPPLY_PROP_POWER_DESIGN,", "\tPOWER_SUPPLY_PROP_POWER_DESIGN,\n" +
     "\n".join("\tPOWER_SUPPLY_PROP_" + x + "," for x in props))
edit(sysfs, "\tPOWER_SUPPLY_ATTR(power_design),", "\tPOWER_SUPPLY_ATTR(power_design),\n" +
     "\n".join("\tPOWER_SUPPLY_ATTR(" + x.lower() + ")," for x in props))
# Fix M2's missing comma before designated health initializers.
edit(sysfs, '"Warm", "Cool", "Hot"\n', '"Warm", "Cool", "Hot",\n')
edit(h, "\tPOWER_SUPPLY_CHARGE_TYPE_TAPER,", "\tPOWER_SUPPLY_CHARGE_TYPE_TAPER,\n\tPOWER_SUPPLY_CHARGE_TYPE_SLOW,")
edit(sysfs, '"Unknown", "N/A", "Trickle", "Fast", "Taper"', '"Unknown", "N/A", "Trickle", "Fast", "Taper", "Slow"')
# Preserve Samsung's numeric cable IDs from the board DT; move donor-only
# DASH after the Samsung range. Donor driver references are symbolic;
# raw integer consumers still need review before any hardware testing.
edit(h, "\tPOWER_SUPPLY_TYPE_DASH,", "\tPOWER_SUPPLY_TYPE_POWER_SHARING,\n\tPOWER_SUPPLY_TYPE_OTG,\n\tPOWER_SUPPLY_TYPE_POGO,\n\tPOWER_SUPPLY_TYPE_DASH,\n\tPOWER_SUPPLY_TYPE_MAX,")
# Existing donor type string table is not in enum order. Use designated
# indices so Samsung and Qualcomm types cannot be silently mislabeled.
p = root / sysfs
s = p.read_text()
a = s.index("static const char * const power_supply_type_text[] = {")
b = s.index("};", a) + 2
types = [("UNKNOWN","Unknown"),("BATTERY","Battery"),("UPS","UPS"),("MAINS","Mains"),
         ("USB","USB"),("USB_DCP","USB_DCP"),("USB_CDP","USB_CDP"),("USB_ACA","USB_ACA"),
         ("USB_HVDCP","USB_HVDCP"),("USB_HVDCP_3","USB_HVDCP_3"),("USB_PD","USB_PD"),
         ("WIRELESS","Wireless"),("USB_FLOAT","USB_FLOAT"),("BMS","BMS"),
         ("PARALLEL","Parallel"),("MAIN","Main"),("WIPOWER","Wipower"),("TYPEC","USB_C"),
         ("UFP","USB_C_UFP"),("DFP","USB_C_DFP"),("POWER_SHARING","Power Sharing"),
         ("OTG","OTG"),("POGO","POGO"),("DASH","DASH")]
s = s[:a] + "static const char * const power_supply_type_text[] = {\n" + \
    "\n".join('\t[POWER_SUPPLY_TYPE_%s] = "%s",' % pair for pair in types) + "\n};" + s[b:]
p.write_text(s)
# Samsung private extended-property enum intentionally shares the numeric
# property namespace. Explicitly convert at its existing dispatch boundary.
edit("drivers/battery_v2/include/sec_charging_common.h",
     "psy->desc->function##_property(psy, (property), &(value));",
     "psy->desc->function##_property(psy, (enum power_supply_property)(property), &(value));")
edit("drivers/usb/notify/usblog_proc_notify.c", "#include <linux/time.h>",
     "#include <linux/time.h>\n#include <linux/sched/clock.h>")
# Optional display factory controls depend on the old bus/clock voting and
# power-cycle path. Do not perform an unbalanced vote or fake success.
sys = "drivers/video/fbdev/msm/samsung/ss_dsi_panel_sysfs.c"
replace_function(sys, "static ssize_t gct_store(", "static ssize_t mdss_samsung_irc_show(",
    '\t/* Factory GCT requires a verified POC performance-vote port. */\n\treturn -EOPNOTSUPP;')
replace_function(sys, "static ssize_t mdss_samsung_mipi_clk_store(", "static DEVICE_ATTR(lcd_type,",
    '\t/* Manual clock override requires donor PHY and panel reset reconciliation. */\n\treturn -EOPNOTSUPP;')
# Keep timeout diagnostics in RAM instead of writing a Samsung-specific
# debug partition whose layout and backend are not ported. The DPUI
# notifier can still consume the counters if enabled.
p = root / "drivers/video/fbdev/msm/samsung/ss_dsi_panel_debug.c"
s = p.read_text()
a = s.index("static bool ss_read_debug_partition(")
b = s.index("#ifdef CONFIG_DISPLAY_USE_INFO", a)
s = s[:a] + """
#define GTS4L_FTOUT_NAME 64
struct gts4l_lcd_debug {
    struct { u32 count; char name[GTS4L_FTOUT_NAME]; } ftout;
};
static DEFINE_SPINLOCK(gts4l_ftout_lock);
static struct gts4l_lcd_debug gts4l_ftout;
static bool __maybe_unused ss_read_debug_partition(struct gts4l_lcd_debug *value)
{
    unsigned long flags;
    spin_lock_irqsave(&gts4l_ftout_lock, flags);
    *value = gts4l_ftout;
    spin_unlock_irqrestore(&gts4l_ftout_lock, flags);
    return true;
}
static bool __maybe_unused ss_write_debug_partition(struct gts4l_lcd_debug *value)
{
    unsigned long flags;
    spin_lock_irqsave(&gts4l_ftout_lock, flags);
    gts4l_ftout = *value;
    spin_unlock_irqrestore(&gts4l_ftout_lock, flags);
    return true;
}
void ss_inc_ftout_debug(char *name)
{
    unsigned long flags;
    spin_lock_irqsave(&gts4l_ftout_lock, flags);
    gts4l_ftout.ftout.count++;
    strlcpy(gts4l_ftout.ftout.name, name ?: "unknown", GTS4L_FTOUT_NAME);
    spin_unlock_irqrestore(&gts4l_ftout_lock, flags);
}

""" + s[b:]
s = s.replace("struct lcd_debug_t", "struct gts4l_lcd_debug")
p.write_text(s)
# Donor xlog has private global state, not the old per-device logd member.
# Preserve the native diagnostic policy; do not silently disable its logging.
edit("drivers/video/fbdev/msm/samsung/ss_dsi_panel_common.c",
     "mdd->logd.xlog_enable = 0;",
     "/* M3: retain native 4.14 xlog policy; PBA underrun handling needs audit. */")
PY
# M4: link existing Samsung providers and native 4.14 support components.
# Do not fabricate unresolved hardware functions.
python3 - "$donor" "$samsung" <<'PY'
from pathlib import Path
import sys
root, oldroot = map(Path, sys.argv[1:])
def edit(path, old, new):
    p = root / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old, s.count(old))
    p.write_text(s.replace(old, new))
def append(path, text):
    with (root / path).open("a") as f:
        f.write("\n" + text + "\n")
# Samsung class used by legacy device_create() callers, not the separate
# sec_sysfs class. The original arch_initcall supplies the real class.
append("drivers/input/Makefile", "obj-$(CONFIG_INPUT_TOUCHSCREEN) += sec_cmd.o")
append("drivers/soc/Makefile", "obj-$(CONFIG_DRV_SAMSUNG) += samsung/")
(root / "drivers/soc/samsung/Makefile").write_text("obj-$(CONFIG_DRV_SAMSUNG) += sec_class.o\n")
append("drivers/misc/Makefile", "obj-$(CONFIG_DRV_SAMSUNG) += sec_param.o")
# Import only the actual S2MU004 haptic provider rather than unrelated motors.
append("drivers/Makefile", "obj-$(CONFIG_MOTOR_S2MU004) += motor/")
(root / "drivers/motor/Makefile").write_text("obj-$(CONFIG_MOTOR_S2MU004) += s2mu004_haptic.o\n")
append("drivers/Kconfig", 'config MOTOR_S2MU004\n\tbool "Samsung S2MU004 haptic controller"\n\tdepends on I2C && MFD_S2MU004\n')
# Original Samsung boot parameters, kept independent of donor init code.
p = root / "init/main.c"
src = (oldroot / "init/main.c").read_text()
a = src.index("unsigned int is_boot_recovery;")
b = src.index("static int lpm_check(", a)
part = src[a:b]
# Copy only the recovery parser and accessor, not unrelated SEC_DEBUG flags.
a = part.index("static int __init boot_recovery(")
append("init/main.c", "unsigned int is_boot_recovery;\nEXPORT_SYMBOL(is_boot_recovery);\n" + part[a:])
src = (oldroot / "arch/arm64/kernel/setup.c").read_text()
a = src.index("static int __init msm_hw_rev_setup(")
b = src.index('early_param("androidboot.revision", msm_hw_rev_setup);', a) + len('early_param("androidboot.revision", msm_hw_rev_setup);')
append("arch/arm64/kernel/setup.c", "unsigned int system_rev;\nEXPORT_SYMBOL(system_rev);\n" + src[a:b])
# Expose the actual 4.14 panel command sender to Samsung extensions.
edit("drivers/video/fbdev/msm/mdss_dsi_panel.c",
     "static void mdss_dsi_panel_cmds_send(", "void mdss_dsi_panel_cmds_send(")
edit("drivers/video/fbdev/msm/mdss_dsi.h", "int mdss_samsung_parse_dcs_cmds(",
     "void mdss_dsi_panel_cmds_send(struct mdss_dsi_ctrl_pdata *, struct dsi_panel_cmds *, u32);\nint mdss_samsung_parse_dcs_cmds(")
edit("drivers/video/fbdev/msm/mdss_mdp.c", "static char mdss_mdp_panel[MDSS_MAX_PANEL_LEN];",
     "char mdss_mdp_panel[MDSS_MAX_PANEL_LEN];")
# HDCP library is shared by DP and HDMI, not intrinsically HDMI-specific.
# Build it once even when DP alone is selected. Do not enable extra hardware.
p = root / "drivers/video/fbdev/msm/Makefile"
s = p.read_text()
for obj in ["mdss_hdcp_1x.o", "mdss_hdcp_2x.o"]:
    old = "obj-$(CONFIG_FB_MSM_MDSS_HDMI_PANEL) += " + obj
    assert s.count(old) == 1
    s = s.replace(old, "ifneq ($(filter y m,$(CONFIG_FB_MSM_MDSS_HDMI_PANEL) $(CONFIG_FB_MSM_MDSS_DP_PANEL)),)\nobj-y += " + obj + "\nendif")
p.write_text(s)
# Samsung's sales-code routine leaked an allocation and could dereference
# a missing boot parameter. Preserve its actual three-character comparison.
p = root / "drivers/misc/sec_param.c"
s = p.read_text()
a = s.index("bool sales_code_is(char* str)")
b = s.index("EXPORT_SYMBOL(sales_code_is);", a)
s = s[:a] + """bool sales_code_is(char *str)
{
    return str && salescode_from_cmdline &&
           !strncmp(salescode_from_cmdline, str, 3);
}
""" + s[b:]
p.write_text(s)
PY
# M5: use the original Samsung factory-command legacy class path.
# The source has two variants, but CONFIG_SEC_SYSFS selects names from a
# different Samsung class implementation that is not used by our 4.14 graft.
# Preserve /sys/class/sec/{tsp,sec_touchkey,sec_epen} and the original devt
# assignments rather than introducing another class or fake API.
python3 - "$donor" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1]) / "drivers/input/sec_cmd.c"
s = p.read_text()
old = '#include <linux/input/sec_cmd.h>'
assert s.count(old) == 1
s = s.replace(old, old + '\n#include <linux/sec_class.h>')
old = """#ifdef CONFIG_SEC_SYSFS
	data->fac_dev = sec_device_create(data, dev_name);
#else
	data->fac_dev = device_create(sec_class, NULL, devt, data, dev_name);
#endif"""
assert s.count(old) == 1
s = s.replace(old, """	if (IS_ERR_OR_NULL(sec_class)) {
		data->fac_dev = ERR_PTR(-ENODEV);
	} else {
		data->fac_dev = device_create(sec_class, NULL, devt, data, "%s", dev_name);
	}""")
old = """#ifdef CONFIG_SEC_SYSFS
	sec_device_destroy(data->fac_dev->devt);
#else
	device_destroy(sec_class, devt);
#endif"""
assert s.count(old) == 2
s = s.replace(old, "\tdevice_destroy(sec_class, devt);")
p.write_text(s)
PY
# M6: bridge Samsung USB notifications to the donor's native extcon state
# machine, and restore the remaining real hardware provider.
python3 - "$donor" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
def edit(path, old, new):
    p = root / path
    s = p.read_text()
    assert s.count(old) == 1, (path, old, s.count(old))
    p.write_text(s.replace(old, new))
# Samsung notifier supplies connector state, speed restriction and polarity
# via the same API used by the native Qualcomm DWC3 driver.
p = "drivers/usb/notify/usb_notifier_qcom.c"
edit(p, "#include <linux/usb_notify.h>", "#include <linux/usb_notify.h>\n#include <linux/extcon.h>\n#include <linux/mutex.h>")
edit(p, """extern int dwc_msm_vbus_event(bool enable);
extern int dwc_msm_id_event(bool enable);
extern void dwc3_max_speed_setting(int speed);

extern void set_ncm_ready(bool ready);""", """/* Samsung's terminal-mode NCM notification has no donor equivalent. */
static bool gts4l_usb_highspeed_only;
""")
edit(p, "\tint disable_control_en;\n};", "\tint disable_control_en;\n\tstruct extcon_dev *extcon;\n\tint polarity_gpio;\n};")
edit(p, "#ifdef CONFIG_OF\nstatic void of_get_usb_redriver_dt", """
static const unsigned int gts4l_usb_cables[] = {
    EXTCON_USB, EXTCON_USB_HOST, EXTCON_NONE,
};
static DEFINE_MUTEX(gts4l_connector_lock);

static int gts4l_set_connector(unsigned int id, bool enable)
{
    struct otg_notify *notify = get_otg_notify();
    struct usb_notifier_platform_data *pdata;
    union extcon_property_value val;
    unsigned int other = id == EXTCON_USB ? EXTCON_USB_HOST : EXTCON_USB;
    int rc = 0;
    if (!notify)
        return -ENODEV;
    mutex_lock(&gts4l_connector_lock);
    pdata = get_notify_data(notify);
    if (!pdata || !pdata->extcon) {
        rc = -ENODEV;
        goto out;
    }
    if (enable) {
        /* A role transition must detach the previous role first. */
        rc = extcon_set_state_sync(pdata->extcon, other, false);
        if (rc)
            goto out;
        val.intval = !READ_ONCE(gts4l_usb_highspeed_only);
        rc = extcon_set_property(pdata->extcon, id, EXTCON_PROP_USB_SS, val);
        if (rc)
            goto out;
        val.intval = gpio_get_value_cansleep(pdata->polarity_gpio);
        if (val.intval < 0) {
            rc = val.intval;
            goto out;
        }
        rc = extcon_set_property(pdata->extcon, id, EXTCON_PROP_USB_TYPEC_POLARITY, val);
        if (rc)
            goto out;
    }
    rc = extcon_set_state_sync(pdata->extcon, id, enable);
out:
    mutex_unlock(&gts4l_connector_lock);
    return rc;
}

#ifdef CONFIG_OF
static void of_get_usb_redriver_dt""")
pfile = root / p
s = pfile.read_text()
assert s.count("dwc3_max_speed_setting(usb_status.sub3);") == 2
s = s.replace("dwc3_max_speed_setting(usb_status.sub3);",
              "WRITE_ONCE(gts4l_usb_highspeed_only, usb_status.sub3 == 1);")
pfile.write_text(s)
edit(p, """	dwc_msm_vbus_event(enable);

	if(!enable)
		set_ncm_ready(false);

	return 0;""", "\treturn gts4l_set_connector(EXTCON_USB, enable);")
edit(p, """	dwc_msm_id_event(enable);
	return 0;""", "\treturn gts4l_set_connector(EXTCON_USB_HOST, enable);")
edit(p, "\tsec_otg_notify.redriver_en_gpio = pdata->gpio_redriver_en;", """
    if (!pdata)
        return -EINVAL;
    pdata->polarity_gpio = of_get_named_gpio(pdev->dev.of_node,
                                             "samsung,polarity-gpio", 0);
    if (!gpio_is_valid(pdata->polarity_gpio))
        return pdata->polarity_gpio < 0 ? pdata->polarity_gpio : -EINVAL;
    /* GPIO is already owned/configured by the Samsung board's pin control.
     * Only sample its level, as in the original 4.4 controller. */
    pdata->extcon = devm_extcon_dev_allocate(&pdev->dev, gts4l_usb_cables);
    if (IS_ERR(pdata->extcon))
        return PTR_ERR(pdata->extcon);
    ret = devm_extcon_dev_register(&pdev->dev, pdata->extcon);
    if (ret)
        return ret;
    ret = extcon_set_property_capability(pdata->extcon, EXTCON_USB,
                                         EXTCON_PROP_USB_SS);
    ret |= extcon_set_property_capability(pdata->extcon, EXTCON_USB_HOST,
                                          EXTCON_PROP_USB_SS);
    ret |= extcon_set_property_capability(pdata->extcon, EXTCON_USB,
                                          EXTCON_PROP_USB_TYPEC_POLARITY);
    ret |= extcon_set_property_capability(pdata->extcon, EXTCON_USB_HOST,
                                          EXTCON_PROP_USB_TYPEC_POLARITY);
    if (ret)
        return -EINVAL;
	sec_otg_notify.redriver_en_gpio = pdata->gpio_redriver_en;""")
# Withdraw provider before devres releases it. Existing notifier unregisters
# are kept; outstanding OTG callbacks are serialized against withdrawal.
edit(p, "#endif\n\treturn 0;\n}\n\n#ifdef CONFIG_OF\nstatic const struct of_device_id usb_notifier_dt_ids[]", """#endif
    mutex_lock(&gts4l_connector_lock);
    if (pdata) {
        extcon_set_state_sync(pdata->extcon, EXTCON_USB, false);
        extcon_set_state_sync(pdata->extcon, EXTCON_USB_HOST, false);
        pdata->extcon = NULL;
    }
    set_notify_data(&sec_otg_notify, NULL);
    mutex_unlock(&gts4l_connector_lock);
\treturn 0;
}

#ifdef CONFIG_OF
static const struct of_device_id usb_notifier_dt_ids[]""")
# Expose the actual controller state for Samsung CCIC queries. The pointer
# is published only after successful probe, cleared before remove. Query
# under a spinlock so an early CCIC event cannot race a freed controller.
p = "drivers/usb/dwc3/dwc3-msm.c"
edit(p, "static int dwc3_msm_probe(struct platform_device *pdev)", """
static DEFINE_SPINLOCK(gts4l_dwc_lock);
static struct dwc3_msm *gts4l_dwc;
int dwc3_msm_is_suspended(void)
{
    unsigned long flags;
    int suspended = 1;
    spin_lock_irqsave(&gts4l_dwc_lock, flags);
    if (gts4l_dwc)
        suspended = pm_runtime_suspended(gts4l_dwc->dev);
    spin_unlock_irqrestore(&gts4l_dwc_lock, flags);
    return suspended;
}
EXPORT_SYMBOL(dwc3_msm_is_suspended);
int dwc3_msm_is_host_highspeed(void)
{
    unsigned long flags;
    int highspeed = 0;
    spin_lock_irqsave(&gts4l_dwc_lock, flags);
    if (gts4l_dwc) {
        struct dwc3 *dwc = platform_get_drvdata(gts4l_dwc->dwc3);
        if (dwc)
            highspeed = READ_ONCE(dwc->maximum_speed) == USB_SPEED_HIGH;
    }
    spin_unlock_irqrestore(&gts4l_dwc_lock, flags);
    return highspeed;
}
EXPORT_SYMBOL(dwc3_msm_is_host_highspeed);

static int dwc3_msm_probe(struct platform_device *pdev)""")
edit(p, "\tdevice_create_file(&pdev->dev, &dev_attr_bus_vote);\n\n\treturn 0;", """	device_create_file(&pdev->dev, &dev_attr_bus_vote);
    spin_lock_irq(&gts4l_dwc_lock);
    gts4l_dwc = mdwc;
    spin_unlock_irq(&gts4l_dwc_lock);
	return 0;""")
edit(p, "\tint ret_pm;\n\n\tdevice_remove_file(&pdev->dev, &dev_attr_mode);", """	int ret_pm;
    spin_lock_irq(&gts4l_dwc_lock);
    if (gts4l_dwc == mdwc)
        gts4l_dwc = NULL;
    spin_unlock_irq(&gts4l_dwc_lock);

	device_remove_file(&pdev->dev, &dev_attr_mode);""")
# Remove the OnePlus-only PMIC registration, not the common power-on code.
p = "drivers/input/misc/qpnp-power-on.c"
edit(p, """        if (to_spmi_device(pon->dev->parent)->usid >= 0 &&
                to_spmi_device(pon->dev->parent)->usid < PMIC_SID_NUM) {
                //g_pon[to_spmi_device(pon->dev->parent)->usid] = pon;
                //g_is_cold_boot[to_spmi_device(pon->dev->parent)->usid] =
                //        cold_boot;
                if (!to_spmi_device(pon->dev->parent)->usid)
                        op_pm8998_regmap_register(pon);
        }""", "        /* OnePlus-only regmap registration is not used on SM-T830. */")
# Retain battery samples in normal diagnostics rather than importing
# Samsung's legacy reserved-memory DCVS telemetry.
edit("drivers/battery_v2/sec_battery.c",
     "battery_last_dcvs(battery->capacity, battery->voltage_avg, battery->temperature, battery->current_avg);",
     'pr_debug("battery DCVS: capacity=%d voltage=%d temperature=%d current=%d\\n", battery->capacity, battery->voltage_avg, battery->temperature, battery->current_avg);')
# The S2MU004 driver does not use timed_output, despite its obsolete include.
# Its registration was disabled by that nonexistent Kconfig dependency.
p = "drivers/motor/s2mu004_haptic.c"
edit(p, '#include "../staging/android/timed_output.h"', '#include <linux/mutex.h>')
edit(p, "struct s2mu004_haptic_data *s2mu004_g_hap_data;", "struct s2mu004_haptic_data *s2mu004_g_hap_data;\nstatic DEFINE_MUTEX(gts4l_haptic_lock);")
edit(p, "        s2mu004_g_hap_data = haptic;", "        /* Publish only after probe has successfully initialized the chip. */")
edit(p, "\treturn error;\n}\n\nstatic int s2mu004_haptic_remove", """    if (!error) {
        mutex_lock(&gts4l_haptic_lock);
        s2mu004_g_hap_data = haptic;
        mutex_unlock(&gts4l_haptic_lock);
    }
	return error;
}

static int s2mu004_haptic_remove""")
edit(p, "\ts2mu004_haptic_i2c(haptic, false);\n\tkfree(haptic);\n\treturn 0;\n}", """    mutex_lock(&gts4l_haptic_lock);
    if (s2mu004_g_hap_data == haptic)
        s2mu004_g_hap_data = NULL;
	s2mu004_haptic_i2c(haptic, false);
    mutex_unlock(&gts4l_haptic_lock);
    i2c_set_clientdata(client, NULL);
	kfree(haptic);
	return 0;
}""")
# Shutdown quiesces hardware; only remove owns the final free.
edit(p, "\ts2mu004_haptic_i2c(haptic, false);\n\tkfree(haptic);\n}", """    mutex_lock(&gts4l_haptic_lock);
    if (s2mu004_g_hap_data == haptic)
        s2mu004_g_hap_data = NULL;
    if (haptic)
        s2mu004_haptic_i2c(haptic, false);
    mutex_unlock(&gts4l_haptic_lock);
}""")
edit(p, """	u8 temp = 0;

	s2mu004_read_reg(s2mu004_g_hap_data->i2c, 0x9F, &temp);
	temp |= 0x3;
	s2mu004_write_reg(s2mu004_g_hap_data->i2c, 0x9F, temp);

	return 0;""", """    int ret = -ENODEV;
    mutex_lock(&gts4l_haptic_lock);
    if (s2mu004_g_hap_data)
        ret = s2mu004_update_reg(s2mu004_g_hap_data->i2c, 0x9F, 0x3, 0x3);
    mutex_unlock(&gts4l_haptic_lock);
    return ret;""")
PY
# M8: generate provider-scoped mappings from the two pinned source trees.
# These are candidate correspondences, NOT a validated register/voltage port.
# The board DTs remain unchanged; the translator is explicitly opt-in and
# unknown IDs fail closed. Do not alias old provider compatibles yet.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import re,sys,csv,collections
root,old,dest=map(Path,sys.argv[1:])
def stripped(s):
    return re.sub(r'/\*.*?\*/|//[^\n]*','',s,flags=re.S)
def defines(p):
    return {k:int(v,0) for k,v in re.findall(r"^#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)\b",p.read_text(),re.M)}
def table(s,name):
    m=re.search(r'\b'+re.escape(name)+r'\s*\[\s*\]\s*=\s*\{(.*?)^\s*\};',s,re.M|re.S)
    assert m,name
    return m.group(1)
legacy=defines(old/"include/dt-bindings/clock/msm-clocks-8998.h")
providers=[
 ("gcc","clock-gcc-8998.c","msm_clocks_gcc_8998","gcc-msm8998.c","gcc_msm8998_clocks","qcom,gcc-msm8998.h",["qcom,gcc-msm8998","qcom,gcc-msm8998-v2"]),
 ("mmcc","clock-mmss-8998.c","msm_clocks_mmss_8998","mmcc-msm8998.c","mmcc_msm8998_clocks","qcom,mmcc-msm8998.h",["qcom,mmcc-msm8998","qcom,mmcc-msm8998-v2"]),
 ("gpu_early","clock-gpu-8998.c","msm_clocks_gpucc_8998","gpucc-msm8998.c","gpucc_msm8998_early_clocks","qcom,gpucc-msm8998.h",["qcom,gpucc-early-msm8998"]),
 ("gfx","clock-gpu-8998.c","msm_clocks_gfxcc_8998","gpucc-msm8998.c","gpucc_msm8998_clocks","qcom,gpucc-msm8998.h",["qcom,gpucc-msm8998"]),
]
maps={}; rows=[]; dispatch=[]
for name,oldfile,oldtable,newfile,newtable,header,compat in providers:
    a=stripped((old/"drivers/clk/msm"/oldfile).read_text())
    b=stripped((root/"drivers/clk/qcom"/newfile).read_text())
    h=defines(root/"include/dt-bindings/clock"/header)
    oldnames=re.findall(r'\bCLK_LIST\(\s*(\w+)\s*\)',table(a,oldtable))
    by_field=collections.defaultdict(list)
    for sym,field in re.findall(r'\[(\w+)\]\s*=\s*&(\w+)\.clkr\b',table(b,newtable)):
        if sym in h: by_field[field].append((sym,h[sym]))
    # Only exact variable identity in the actual provider tables. No fuzzy
    # names, commented-out entries, guesses across providers, or debug aliases.
    entries={}
    for field in oldnames:
        key="clk_"+field
        if key not in legacy: continue
        ident=legacy[key]
        candidates=by_field[field]
        if len(candidates)==1:
            sym,index=candidates[0]
            assert ident not in entries or entries[ident]==index,(name,ident)
            entries[ident]=index
            rows.append((name,hex(ident),key,sym,index,"exact provider/table symbol; semantics pending"))
        else:
            rows.append((name,hex(ident),key,"","","no unique registered native object"))
    assert entries,name
    maps[name]=entries
    dispatch.append((name,compat))
    print("M8 clock table",name,":",len(entries),"exact candidates from",len(oldnames),"legacy entries")
# Header used only by qcom_cc's opt-in callback; native numeric lookups
# remain unchanged on all ordinary DTs. An opted-in provider must use only
# the legacy namespace; do not pass unknown IDs through as native indices.
hdr=["/* Generated from pinned Samsung and Qualcomm provider tables. */",
     "struct gts4l_clk_id { u32 old_id; unsigned int index; };"]
for name,entries in maps.items():
    hdr.append("static const struct gts4l_clk_id gts4l_"+name+"[] = {")
    hdr.extend("\t{ 0x%08xU, %u },"%(k,v) for k,v in sorted(entries.items()))
    hdr.append("};")
hdr += ["static int gts4l_translate_clock(struct device_node *np, u32 id, unsigned int *idx)",
        "{","    const struct gts4l_clk_id *map = NULL;","    size_t n = 0, i;"]
for name,cs in dispatch:
    test=" || ".join('of_device_is_compatible(np, "%s")'%x for x in cs)
    hdr += ["    if (%s) {"%test,"        map = gts4l_%s; n = ARRAY_SIZE(gts4l_%s);"%(name,name),"    }"]
hdr += ["    for (i = 0; i < n; i++) {","        if (map[i].old_id == id) {",
        "            *idx = map[i].index;","            return 0;","        }","    }",
        "    return -ENOENT;","}"]
(root/"drivers/clk/qcom/gts4l-clock-ids.h").write_text("\n".join(hdr)+"\n")
with (dest/"m8-provider-clock-map.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["provider","legacy_id","legacy_symbol","native_symbol","native_index","status"])
    w.writerows(rows)
p=root/"drivers/clk/qcom/common.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit('#include "gdsc.h"','#include "gdsc.h"\n#ifdef CONFIG_SEC_GTS4LWIFI_PROJECT\n#include "gts4l-clock-ids.h"\n#endif')
edit("unsigned int idx = clkspec->args[0];\n\n\tif (idx >= cc->num_rclks + cc->num_hwclks)", """unsigned int idx;
    if (clkspec->args_count != 1)
        return ERR_PTR(-EINVAL);
    idx = clkspec->args[0];
#ifdef CONFIG_SEC_GTS4LWIFI_PROJECT
    if (of_property_read_bool(clkspec->np, "samsung,legacy-clock-ids")) {
        int rc = gts4l_translate_clock(clkspec->np, idx, &idx);
        if (rc) {
            pr_err_ratelimited("%pOF: unmapped Samsung clock 0x%x\\n",
                               clkspec->np, clkspec->args[0]);
            return ERR_PTR(rc);
        }
    }
#endif

\tif (idx >= cc->num_rclks && idx >= cc->num_hwclks)""")
edit("\treturn cc->rclks[idx] ? &cc->rclks[idx]->hw : ERR_PTR(-ENOENT);",
     "\treturn idx < cc->num_rclks && cc->rclks[idx] ? &cc->rclks[idx]->hw : ERR_PTR(-ENOENT);")
p.write_text(s)
# Unit-test the generated exact mapping model, including provider-local
# overlaps and unknown IDs. This tests generation, not hardware clocks.
for name,entries in maps.items():
    assert len(entries)==len(set(entries))
    assert all(0<=v<1024 for v in entries.values())
    assert 0xffffffff not in entries
print("M8 translation generator checks passed; board opt-in remains disabled")
PY
# M9: the donor RPM clock driver already uses msm_rpm_send_message().
# Enable it against the existing CAF RPM transport rather than enabling
# the unrelated upstream transport just to satisfy a stale dependency.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import re, sys, csv
root,old,dest=map(Path,sys.argv[1:])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b))
edit("drivers/clk/qcom/Kconfig",
     'config QCOM_CLK_SMD_RPM\n\ttristate "RPM over SMD based Clock Controller"\n\tdepends on COMMON_CLK_QCOM && QCOM_SMD_RPM',
     'config QCOM_CLK_SMD_RPM\n\ttristate "RPM over SMD based Clock Controller"\n\tdepends on COMMON_CLK_QCOM && MSM_RPM_SMD')
# Generate source-checked cross-provider mappings. Keep the actual DTs
# untouched: RPM controller probe, IRQ and transport still need migration.
# Distinguish direct RPM resources from the independent voter objects.
def defs(p):
    return {k:int(v,0) for k,v in re.findall(r"^#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)\b",p.read_text(),re.M)}
def table(p,n):
    s=re.sub(r'/\*.*?\*/|//[^\n]*','',p.read_text(),flags=re.S)
    m=re.search(r'\b'+re.escape(n)+r'\s*\[\s*\]\s*=\s*\{(.*?)^\s*\};',s,re.M|re.S)
    assert m,n
    return m.group(1)
legacy=defs(old/"include/dt-bindings/clock/msm-clocks-8998.h")
rpm=table(root/"drivers/clk/qcom/clk-smd-rpm.c","msm8998_clks")
native=dict(re.findall(r'\[(\w+)\]\s*=\s*&(\w+)\.hw',rpm))
indices=defs(root/"include/dt-bindings/clock/qcom,rpmcc.h")
rpm_old=set(re.findall(r'CLK_LIST\(\s*(\w+)\s*\)',table(old/"drivers/clk/msm/clock-gcc-8998.c","msm_clocks_rpm_8998")))
# Explicit aliases are based on the actual donor's resource and voter
# objects, not merely similar names. MMSSNOC_AXI uses a new voter
# wrapping the RPM resource; preserve the separate native voter.
aliases={
 "cxo_clk_src":"RPM_SMD_XO_CLK_SRC","cxo_clk_src_ao":"RPM_SMD_XO_A_CLK_SRC",
 "cxo_dwc3_clk":"CXO_SMD_DWC3_CLK","cxo_lpm_clk":"CXO_SMD_LPM_CLK",
 "cxo_pil_lpass_clk":"CXO_SMD_PIL_LPASS_CLK","cxo_pil_ssc_clk":"CXO_SMD_PIL_SSC_CLK",
 "ipa_clk":"RPM_SMD_IPA_CLK","ce1_clk":"RPM_SMD_CE1_CLK","qdss_clk":"RPM_SMD_QDSS_CLK",
 "qdss_a_clk":"RPM_SMD_QDSS_A_CLK","rf_clk3":"RPM_SMD_RF_CLK3","rf_clk3_pin":"RPM_SMD_RF_CLK3_PIN",
 "ln_bb_clk1":"RPM_SMD_LN_BB_CLK1","ln_bb_clk2":"RPM_SMD_LN_BB_CLK2","rf_clk2_pin":"RPM_SMD_RF_CLK2_PIN",
 "aggre1_noc_clk":"RPM_SMD_AGGR1_NOC_CLK","aggre1_noc_a_clk":"RPM_SMD_AGGR1_NOC_A_CLK",
 "aggre2_noc_clk":"RPM_SMD_AGGR2_NOC_CLK","aggre2_noc_a_clk":"RPM_SMD_AGGR2_NOC_A_CLK",
 "cnoc_clk":"RPM_SMD_CNOC_CLK","cnoc_a_clk":"RPM_SMD_CNOC_A_CLK",
 "snoc_clk":"RPM_SMD_SNOC_CLK","snoc_a_clk":"RPM_SMD_SNOC_A_CLK",
 "bimc_msmbus_clk":"BIMC_MSMBUS_CLK","bimc_msmbus_a_clk":"BIMC_MSMBUS_A_CLK",
 "qseecom_ce1_clk":"QSEECOM_CE1_CLK","qcrypto_ce1_clk":"QCRYPTO_CE1_CLK","qcedev_ce1_clk":"QCEDEV_CE1_CLK",
 "mmssnoc_axi_clk":"MMSSNOC_AXI_CLK","mmssnoc_axi_a_clk":"MMSSNOC_AXI_A_CLK",
}
rows=[]
for field,sym in aliases.items():
    assert field in rpm_old and "clk_"+field in legacy and sym in native and sym in indices,(field,sym)
    rows.append(("gcc",hex(legacy["clk_"+field]),"clk_"+field,"rpmcc",sym,indices[sym],native[sym],"candidate; check RPM resource/vote semantics"))
cpu=table(root/"drivers/clk/qcom/clk-cpu-osm-legacy.c","osm_qcom_clk_hws")
ci=defs(root/"include/dt-bindings/clock/qcom,cpu-osm.h")
for field,sym in [("pwrcl_clk","PWRCL_CLK"),("perfcl_clk","PERFCL_CLK")]:
    assert re.search(r'\['+sym+r'\]\s*=\s*&'+field+r'\.hw',cpu)
    rows.append(("cpu",hex(legacy["clk_"+field]),"clk_"+field,"cpu-osm",sym,ci[sym],field,"candidate; preserve Samsung speedbin tables"))
# The donor's actual MSM8998 MDSS tree uses the 10nm PLL implementation.
# Map identical DSI mux objects and explicit DP divider/mux candidates.
# Do NOT equate legacy 2x/div5 with native /10 or alias the 8998 HDMI PLL
# to the unrelated 28lpm hardware.
pi=defs(root/"include/dt-bindings/clock/mdss-10nm-pll-clk.h")
pll=[
 ("dsi0","dsi0pll_byteclk_mux","BYTECLK_MUX_0_CLK","dsi0pll_byteclk_mux"),
 ("dsi0","dsi0pll_pclk_mux","PCLK_MUX_0_CLK","dsi0pll_pclk_mux"),
 ("dsi1","dsi1pll_byteclk_mux","BYTECLK_MUX_1_CLK","dsi1pll_byteclk_mux"),
 ("dsi1","dsi1pll_pclk_mux","PCLK_MUX_1_CLK","dsi1pll_pclk_mux"),
 ("dp","vco_divsel_two_clk_src","DP_VCO_DIVIDED_TWO_CLK_SRC","dp_vco_divsel_two_clk_src"),
 ("dp","vco_divsel_four_clk_src","DP_VCO_DIVIDED_FOUR_CLK_SRC","dp_vco_divsel_four_clk_src"),
 ("dp","vco_divided_clk_src_mux","DP_VCO_DIVIDED_CLK_SRC_MUX","dp_phy_pll_vco_div_clk"),
]
for provider,field,sym,obj in pll:
    source=root/("drivers/clk/qcom/mdss/mdss-"+("dp" if provider=="dp" else "dsi")+"-pll-10nm.c")
    assert re.search(r'\['+sym+r'\]\s*=\s*&'+obj+r'(?:\.clkr)?\.hw',source.read_text()),sym
    rows.append((provider,hex(legacy["clk_"+field]),"clk_"+field,provider+"-10nm",sym,pi[sym],obj,"candidate; verify PLL rates/parents/bindings"))
with (dest/"m9-cross-provider-clock-map.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["old_provider","legacy_id","legacy_symbol","native_provider","native_symbol","native_index","native_object","status"])
    w.writerows(rows)
print("M9 RPM candidates",len(aliases),"CPU candidates",2,"PLL candidates",len(pll))
# Capture the legacy and native provider definitions, including interrupt
# and regulator dependencies, for the next actual binding migration.
files=["drivers/rpmsg/rpm-smd.c","drivers/clk/qcom/clk-smd-rpm.c","drivers/clk/qcom/clk-cpu-osm-legacy.c","drivers/clk/qcom/mdss/mdss-pll.c"]
with (dest/"m9-provider-binding-evidence.txt").open("w") as f:
    for rel in files:
        f.write("\n=== "+rel+" ===\n")
        for i,l in enumerate((root/rel).read_text().splitlines(),1):
            if re.search(r'compatible|of_irq_get|of_platform_populate|of_iomap|devm_regulator_get|of_clk_add_provider|devm_clk_get',l):
                f.write(f"{i}: {l}\n")
    f.write("\n=== donor MSM8998 DT RPM and CPU provider declarations ===\n")
    s=(root/"arch/arm64/boot/dts/qcom/msm8998.dtsi").read_text()
    for anchor in ("rpm_bus:","rpm-glink {","clock_cpu:","clock_gcc:"):
        a=s.index(anchor)
        f.write(s[a:a+1100]+"\n")
(dest/"M9-BOOT-GATE.txt").write_text(
    "NOT FLASHABLE. Cross-provider map is evidence only; actual board DTs unchanged.\n"
    "RPM transport expects qcom,rpm-smd and an IRQ; Samsung uses qcom,rpm-glink and lacks that IRQ. Do not activate clock providers until binding and regulator review.\n"
    "GCC CE1 fixed-factor objects are outside the registered provider table and overlap native PLL indices; need separate namespace. Do not blindly expose via hwclks.\n"
    "CPU OSM needs compatible and parent-clock reconciliation. Keep Samsung speedbin/voltage tables.\n"
    "DP link divider and HDMI PLL are deliberately unmapped. Debug muxes, auxiliary MMCC clocks, audio, ADC, thermal, ABI remain open.\n")
PY
# M10: expose legacy CE1 fixed-factor clocks in a separate ID namespace.
# The native GCC fixed-factor clocks are already registered by GCC probe;
# their numeric indices overlap native PLL indices. Never use those indices
# to address the fixed factors in the native regmap clock array.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import re,sys
root,old,dest=map(Path,sys.argv[1:])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b))
edit("drivers/clk/qcom/common.h","struct qcom_cc_desc {","""struct qcom_cc_legacy_clock {
    u32 id;
    struct clk_hw *hw;
};

struct qcom_cc_desc {
    const struct qcom_cc_legacy_clock *legacy_clks;
    size_t num_legacy_clks;""")
edit("drivers/clk/qcom/common.c","struct qcom_cc {\n","""struct qcom_cc {
    const struct qcom_cc_legacy_clock *legacy_clks;
    size_t num_legacy_clks;
""")
edit("drivers/clk/qcom/common.c",
     '\tcc->rclks = rclks;',
     '\tcc->legacy_clks = desc->legacy_clks;\n\tcc->num_legacy_clks = desc->num_legacy_clks;\n\tcc->rclks = rclks;')
edit("drivers/clk/qcom/common.c",
     '        int rc = gts4l_translate_clock(clkspec->np, idx, &idx);',
     '''        size_t i;
        int rc;
        for (i = 0; i < cc->num_legacy_clks; i++)
            if (cc->legacy_clks[i].id == idx)
                return cc->legacy_clks[i].hw;
        rc = gts4l_translate_clock(clkspec->np, idx, &idx);''')
edit("drivers/clk/qcom/gcc-msm8998.c",
     "static const struct qcom_cc_desc gcc_msm8998_desc = {",
     """static const struct qcom_cc_legacy_clock gts4l_gcc_fixed_clks[] = {
    { 0x2eb28c01U, &gcc_ce1_ahb_m_clk.hw },
    { 0xc174dfbaU, &gcc_ce1_axi_m_clk.hw },
};

static const struct qcom_cc_desc gcc_msm8998_desc = {
    .legacy_clks = gts4l_gcc_fixed_clks,
    .num_legacy_clks = ARRAY_SIZE(gts4l_gcc_fixed_clks),""")
# Validate reset namespace by matching the real old/new controller tables.
# Neither translate nor guess reset IDs: preserve exactly matching entries.
def table(p,n):
    s=p.read_text()
    m=re.search(r'\b'+re.escape(n)+r'\s*\[\s*\]\s*=\s*\{(.*?)^\s*\};',s,re.M|re.S)
    assert m,n
    return dict((k,int(v,16)) for k,v in re.findall(r'\[(\w+)\]\s*=\s*\{\s*(0x[0-9a-fA-F]+)',m.group(1)))
a=table(old/"drivers/clk/msm/clock-gcc-8998.c","gcc_8998_resets")
b=table(root/"drivers/clk/qcom/gcc-msm8998.c","gcc_msm8998_resets")
assert a==b,(a,b)
legacy=(old/"include/dt-bindings/clock/msm-clocks-8998.h").read_text()
for sym,val in [("clk_gcc_ce1_ahb_m_clk",0x2eb28c01),("clk_gcc_ce1_axi_m_clk",0xc174dfba)]:
    m=re.search(r'^#define\s+'+sym+r'\s+(0x[0-9a-fA-F]+)',legacy,re.M)
    assert m and int(m.group(1),16)==val,sym
print("M10 GCC fixed-factor namespace and reset register tables verified")
PY
# M11: fix native PLL resource parser: DSI 10nm must not fall through
# to the separate DP chain and release its own successfully acquired resources.
python3 - "$donor" <<'PY'
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"drivers/clk/qcom/mdss/mdss-pll.c"
s=p.read_text()
a='\t}\n\tif (!strcmp(compatible_stream, "qcom,mdss_dp_pll_10nm"))'
b='\t} else if (!strcmp(compatible_stream, "qcom,mdss_dp_pll_10nm"))'
assert s.count(a)==1
s=s.replace(a,b)
a='\telse\n\t\tgoto err;\n\n\treturn rc;\n\nerr:\n\tmdss_pll_resource_release(pdev, pll_res);'
b='\telse {\n\t\trc = -EINVAL;\n\t\tgoto err;\n\t}\n\n\treturn rc;\n\nerr:\n\tmdss_pll_resource_release(pdev, pll_res);'
assert s.count(a)==1
p.write_text(s.replace(a,b))
PY
# M12a: the donor mistakenly writes the droop detector bit to the
# GFX3D CBCR (bit 0 is its branch enable). Verify the Samsung hardware
# register definitions and original sequence before correcting it.
python3 - "$donor" "$samsung" <<'PY'
from pathlib import Path
import re,sys
root,old=map(Path,sys.argv[1:])
hw=(old/"include/dt-bindings/clock/msm-clocks-hwio-8998.h").read_text()
for name,val in (("GPUCC_GPU_DD_WRAP_CTRL",0x430),("GPUCC_GFX3D_CBCR",0x1098)):
    m=re.search(r"^#define\s+"+name+r"\s+(0x[0-9a-fA-F]+)\b",hw,re.M)
    assert m and int(m[1],16)==val,(name,val)
legacy=(old/"drivers/clk/msm/clock-gpu-8998.c").read_text()
for evidence in ('virt_base_gfx + GPUCC_GPU_DD_WRAP_CTRL',
                 '"qcom,gfxfreq-speedbin0"',
                 '"qcom,gfxfreq-mx-speedbin0"',
                 'devm_regulator_get(&pdev->dev, "vdd_mx")'):
    # The last call spans lines in the original source.
    assert evidence in re.sub(r'\s+', ' ', legacy),(evidence)
p=root/"drivers/clk/qcom/gpucc-msm8998.c"
s=p.read_text()
a="\t/* Tweak droop detector (GPUCC_GPU_DD_WRAP_CTRL) to reduce leakage */\n\tregmap_write_bits(regmap, gpucc_gfx3d_clk.clkr.enable_reg, BIT(0), BIT(0));\n\n"
assert s.count(a)==1
s=s.replace(a,"")
a="\tenable_gfx_crc(base);\n"
assert s.count(a)==1
s=s.replace(a,a+"\n\t/* GPUCC_GPU_DD_WRAP_CTRL is not the graphics branch CBCR. */\n\tregmap_update_bits(regmap, 0x0430, BIT(0), BIT(0));\n")
p.write_text(s)
print("M12a GPU droop register corrected from CBCR 0x1098 to 0x0430")
PY
# M12b: Samsung-specific voltage data is loaded before CCF registration.
# Separate regulator handles retain independent source and PLL votes on MX.
python3 - "$donor" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])/"drivers/clk/qcom/gpucc-msm8998.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
# Extra zero row protects the CCF initial-level rollback index (num_levels).
# The nine real rows are filled from the original Samsung device tree.
edit("enum {\n\tP_GPU_XO,", """#define GTS4L_GPU_LEVELS 9
static int gts4l_source_uv[(GTS4L_GPU_LEVELS + 1) * 2];
static int gts4l_pll_uv[GTS4L_GPU_LEVELS + 1];
static unsigned long gts4l_source_fmax[GTS4L_GPU_LEVELS];
static unsigned long gts4l_pll_fmax[GTS4L_GPU_LEVELS] = { 0, 1420000500 };
static DEFINE_VDD_REGULATORS(gts4l_source_vdd, GTS4L_GPU_LEVELS, 2,
                            gts4l_source_uv);
static DEFINE_VDD_REGULATORS(gts4l_pll_vdd, GTS4L_GPU_LEVELS, 1,
                            gts4l_pll_uv);
static struct clk_init_data gts4l_pll_init, gts4l_branch_init, gts4l_source_init;

enum {
	P_GPU_XO,""")
helper="""/* Preserve Samsung's independent GX+MX source vote and PLL MX vote. */
static int gts4l_gpu_voltage_init(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *np = dev->of_node;
	u32 gx[GTS4L_GPU_LEVELS * 3], mx[GTS4L_GPU_LEVELS * 2];
	struct regulator *reg;
	struct clk *xo;
	int i;

	if (of_property_count_u32_elems(np, "qcom,gfxfreq-speedbin0") != ARRAY_SIZE(gx) ||
	    of_property_count_u32_elems(np, "qcom,gfxfreq-mx-speedbin0") != ARRAY_SIZE(mx) ||
	    of_property_read_u32_array(np, "qcom,gfxfreq-speedbin0", gx, ARRAY_SIZE(gx)) ||
	    of_property_read_u32_array(np, "qcom,gfxfreq-mx-speedbin0", mx, ARRAY_SIZE(mx)))
		return -EINVAL;

	for (i = 0; i < GTS4L_GPU_LEVELS; i++) {
		u32 expected_rate = i ? ftbl_gfx3d_clk_src[i - 1].freq : 0;
		u32 expected_mx = !i ? 0 : i <= 4 ? 128 : i <= 6 ? 256 : 384;

		if (gx[3*i] != expected_rate || gx[3*i+1] != i ||
		    gx[3*i+2] != expected_mx || mx[2*i] != expected_rate ||
		    mx[2*i+1] != expected_mx)
			return -EINVAL;
		gts4l_source_fmax[i] = gx[3*i];
		gts4l_source_uv[2*i] = gx[3*i+1];
		gts4l_source_uv[2*i+1] = gx[3*i+2];
		gts4l_pll_uv[i] = mx[2*i+1];
	}
	/* Require early GPUCC registration before programming the full block. */
	xo = devm_clk_get(dev, "gpucc_xo");
	if (IS_ERR(xo))
		return PTR_ERR(xo);

	reg = devm_regulator_get(dev, "vdd_gpucc");
	if (IS_ERR(reg))
		return PTR_ERR(reg);
	gts4l_source_vdd.regulator[0] = reg;
	reg = devm_regulator_get(dev, "vdd_mx");
	if (IS_ERR(reg))
		return PTR_ERR(reg);
	gts4l_source_vdd.regulator[1] = reg;
	reg = devm_regulator_get(dev, "vdd_gpu_mx");
	if (IS_ERR(reg))
		return PTR_ERR(reg);
	gts4l_pll_vdd.regulator[0] = reg;

	/* Do not change the ordinary donor clock descriptions. */
	gts4l_source_init = gfx3d_clk_data;
	gts4l_source_init.vdd_class = &gts4l_source_vdd;
	gts4l_source_init.rate_max = gts4l_source_fmax;
	gts4l_source_init.num_rate_max = GTS4L_GPU_LEVELS;
	gfx3d_clk_src.clkr.hw.init = &gts4l_source_init;

	gts4l_pll_init = *gpu_pll0_pll.clkr.hw.init;
	gts4l_pll_init.vdd_class = &gts4l_pll_vdd;
	gts4l_pll_init.rate_max = gts4l_pll_fmax;
	gts4l_pll_init.num_rate_max = GTS4L_GPU_LEVELS;
	gpu_pll0_pll.clkr.hw.init = &gts4l_pll_init;

	gts4l_branch_init = *gpucc_gfx3d_clk.clkr.hw.init;
	gts4l_branch_init.vdd_class = NULL;
	gts4l_branch_init.rate_max = NULL;
	gts4l_branch_init.num_rate_max = 0;
	gpucc_gfx3d_clk.clkr.hw.init = &gts4l_branch_init;
	return 0;
}

"""
edit("int gpucc_msm8998_probe(struct platform_device *pdev)\n",helper+"int gpucc_msm8998_probe(struct platform_device *pdev)\n")
# Fix CRC table off-by-one and handle failed power/rate operations.
edit("static void enable_gfx_crc(void __iomem *base)\n{\n\tu32 regval;\n\n\tclk_set_rate(gpucc_gfx3d_clk.clkr.hw.clk, \n\t\t\tftbl_gfx3d_clk_src[VDD_GFX_LOW_SVS].freq);",
"""static int enable_gfx_crc(void __iomem *base, struct regulator *gx)
{
	u32 regval;
	int rc, disable_rc;

	/* Samsung's safe start is speedbin index 2 (257 MHz). The donor
	 * table has no OFF row: index 1 is 257 MHz and index 7 is 710 MHz.
	 */
	rc = clk_set_rate(gpucc_gfx3d_clk.clkr.hw.clk,
			  ftbl_gfx3d_clk_src[VDD_GFX_LOW_SVS - 1].freq);
	if (rc)
		return rc;""")
edit('\tif (regulator_enable(vdd_gpucc.regulator[0]))\n\t\tpr_warn("Failed to enable VDD_GPUCC during CRC sequence!\\n");',"""	rc = regulator_enable(gx);
	if (rc)
		goto collapse_cx;""")
edit("\tclk_prepare_enable(gpucc_gfx3d_clk.clkr.hw.clk);",
"""	rc = clk_prepare_enable(gpucc_gfx3d_clk.clkr.hw.clk);
	if (rc)
		goto collapse_gx;""")
edit("\tclk_set_rate(gpucc_gfx3d_clk.clkr.hw.clk, \n\t\t\tftbl_gfx3d_clk_src[VDD_GFX_TURBO_L1].freq);",
"""	rc = clk_set_rate(gpucc_gfx3d_clk.clkr.hw.clk,
			  ftbl_gfx3d_clk_src[VDD_GFX_TURBO_L1 - 1].freq);""")
edit("\t/* Turn off the gpu_cx and gpu_gx GDSCs */","collapse_gx:\n\t/* Turn off the gpu_cx and gpu_gx GDSCs */")
edit("\tregulator_disable(vdd_gpucc.regulator[0]);\n\tregval = readl_relaxed(base + GPU_CX_GDSCR_OFFSET);",
"""	disable_rc = regulator_disable(gx);
	if (!rc)
		rc = disable_rc;
collapse_cx:
	regval = readl_relaxed(base + GPU_CX_GDSCR_OFFSET);""")
edit("\twritel_relaxed(regval, base + GPU_CX_GDSCR_OFFSET);\n}\n\n/*\nstatic struct mux_clk gfxcc_dbg_clk",
"\twritel_relaxed(regval, base + GPU_CX_GDSCR_OFFSET);\n\treturn rc;\n}\n\n/*\nstatic struct mux_clk gfxcc_dbg_clk")
edit("\tvoid __iomem *base;\n\tint rc;\n\n\tres = platform_get_resource", """	void __iomem *base;
	int rc;
	bool samsung = of_property_read_bool(pdev->dev.of_node,
					     "samsung,legacy-gpu-voltage-votes");

	res = platform_get_resource""")
edit("\tif (IS_ERR(base)) {\n\t\tdev_err(&pdev->dev, \"Unable to map GFX3D clock controller.\\n\");\n\t\treturn -EINVAL;\n\t}",
"\tif (!base)\n\t\treturn -ENOMEM;")
# Move CRC fixed-factor registration after regulator lookup, avoiding
# registering any clock while a prerequisite is still deferring.
a="\t/* Register clock fixed factor for CRC divide. */\n\trc = devm_clk_hw_register(&pdev->dev, &crc_div.hw);\n\tif (rc) {\n\t\tdev_err(&pdev->dev, \"Failed to register hardware clock\\n\");\n\t\treturn rc;\n\t}\n\n"
edit(a,"")
edit("\tvdd_gpucc.regulator[0] = devm_regulator_get(&pdev->dev, \"vdd_gpucc\");",
"""	if (samsung) {
		rc = gts4l_gpu_voltage_init(pdev);
		if (rc)
			return rc;
	} else {
	vdd_gpucc.regulator[0] = devm_regulator_get(&pdev->dev, "vdd_gpucc");""")
edit("\t/* Clear the DBG_CLK_DIV bits of the GPU debug register */",
"\t}\n\n"+a+"\t/* Clear the DBG_CLK_DIV bits of the GPU debug register */")
edit("\tenable_gfx_crc(base);",
"""	rc = enable_gfx_crc(base, samsung ? gts4l_source_vdd.regulator[0] :
			    vdd_gpucc.regulator[0]);
	if (rc)
		return rc;""")
p.write_text(s)
print("M12b Samsung GPU source dual-rail and PLL voltage voting implemented; CRC indices corrected")
PY
# M13a: the board's only external audio clock is a parented dummy
# LNBB2 wrapper, with no GPIO or pinctrl. Implement just that interface
# using CCF, not the legacy audio provider's unrelated GPIO/AFE clocks.
python3 - "$donor" "$samsung" <<'PY'
from pathlib import Path
import sys,re
root,old=map(Path,sys.argv[1:])
legacy=(old/"sound/soc/codecs/audio-ext-clk.c").read_text()
assert "audio_pmi_lnbb_clk.c.parent = audio_clk;" in legacy
assert "audio_pmi_lnbb_clk.gpio = -EINVAL;" in legacy
assert re.search(r"static struct audio_ext_pmi_clk audio_pmi_lnbb_clk\s*=\s*\{.*?\.ops\s*=\s*&clk_ops_dummy",legacy,re.S)
hdr=(old/"include/dt-bindings/clock/audio-ext-clk.h").read_text()
assert re.search(r"#define\s+clk_audio_pmi_lnbb_clk\s+0x57312343\b",hdr)
p=root/"drivers/clk/qcom/gts4l-audio-lnbb.c"
assert not p.exists()
p.write_text("""/* Samsung GTS4L LNBB2 audio reference clock, CCF migration. */
#include <linux/clk.h>
#include <linux/clk-provider.h>
#include <linux/err.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>

static struct clk_hw *gts4l_lnbb_get(struct of_phandle_args *spec, void *data)
{
	if (spec->args_count != 1 || spec->args[0] != 0x57312343)
		return ERR_PTR(-EINVAL);
	return data;
}

static int gts4l_lnbb_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct clk *parent;
	struct clk_fixed_factor *factor;
	struct clk_init_data init = {};
	const char *parent_name;
	int ret;

	parent = devm_clk_get(dev, "osr_clk");
	if (IS_ERR(parent))
		return PTR_ERR(parent);
	parent_name = __clk_get_name(parent);
	if (!parent_name)
		return -EINVAL;

	factor = devm_kzalloc(dev, sizeof(*factor), GFP_KERNEL);
	if (!factor)
		return -ENOMEM;
	init.name = "audio_ext_pmi_lnbb_clk";
	init.ops = &clk_fixed_factor_ops;
	init.parent_names = &parent_name;
	init.num_parents = 1;
	/* The old wrapper has no programmable rate or independent gate. */
	factor->mult = 1;
	factor->div = 1;
	factor->hw.init = &init;
	ret = devm_clk_hw_register(dev, &factor->hw);
	if (ret)
		return ret;
	return devm_of_clk_add_hw_provider(dev, gts4l_lnbb_get, &factor->hw);
}

static const struct of_device_id gts4l_lnbb_match[] = {
	{ .compatible = "samsung,gts4l-audio-lnbb" },
	{}
};
static struct platform_driver gts4l_lnbb_driver = {
	.probe = gts4l_lnbb_probe,
	.driver = {
		.name = "gts4l-audio-lnbb",
		.of_match_table = gts4l_lnbb_match,
	},
};
builtin_platform_driver(gts4l_lnbb_driver);
""")
mk=root/"drivers/clk/qcom/Makefile"
mk.write_text(mk.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-audio-lnbb.o\n")
# DP provider must propagate actual registration errors, rather than
# claiming success when the consumer cannot resolve its clocks.
p=root/"drivers/clk/qcom/mdss/mdss-dp-pll-10nm.c"
s=p.read_text()
a='pr_debug("%s SUCCESS\\n", __func__);\n\t}\n\treturn 0;\nclk_reg_fail:'
assert s.count(a)==1
s=s.replace(a,'pr_debug("%s SUCCESS\\n", __func__);\n\t}\n\treturn rc;\nclk_reg_fail:')
p.write_text(s)
# Cross-check the legacy lane offsets and all shared register definitions
# used to construct the later DP resource mapping.
h=(old/"drivers/clk/msm/mdss/mdss-dp-pll-8998.h").read_text()
u=(root/"drivers/clk/qcom/mdss/mdss-dp-pll-10nm-util.c").read_text()
def defs(t):
    return {k:int(v,16) for k,v in re.findall(r"^#define\s+(\w+)\s+(0x[0-9a-fA-F]+)\b",t,re.M)}
a,b=defs(h),defs(u)
assert a["QSERDES_TX0_OFFSET"]==0x400 and a["QSERDES_TX1_OFFSET"]==0x800
common={k for k in a.keys() & b.keys() if k.startswith("TXn_")}
assert len(common)>=20 and all(a[k]==b[k] for k in common)
print("M13a DP lane offsets and",len(common),"shared TX register definitions verified; provider errors propagated")
PY
# M13b: port the actual MSM8998 DP register programming, not the
# incompatible newer 10nm PHY. Keep the original PHY-relative TX offsets.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re,csv
root,old,dest=map(Path,sys.argv[1:])
legacy=old/"drivers/clk/msm/mdss"
native=root/"drivers/clk/qcom/mdss"
hdr=(legacy/"mdss-dp-pll-8998.h").read_text()
util=(legacy/"mdss-dp-pll-8998-util.c").read_text()
other=(native/"mdss-dp-pll-10nm-util.c").read_text()
def defs(s):return {k:int(v,16) for k,v in re.findall(r"^#define\s+(\w+)\s+(0x[0-9a-fA-F]+)\b",s,re.M)}
a,b=defs(hdr),defs(other+(native/"mdss-dp-pll-10nm.h").read_text())
diff=[(k,a[k],b[k]) for k in sorted(a.keys()&b.keys()) if a[k]!=b[k]]
assert len(diff)==19 and all(k.startswith("DP_PHY_") for k,_,_ in diff)
with (dest/"m13b-dp-phy-register-differences.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n");w.writerow(["register","samsung_offset","donor_offset"])
    w.writerows((k,hex(v),hex(n)) for k,v,n in diff)
# Keep copyright and the entire original register definition block.
# Remove obsolete msm-clk declarations; use private static CCF adapters.
cut=hdr.index("int dp_vco_set_rate(")
(native/"gts4l-dp-8998-regs.h").write_text(hdr[:cut]+"\n#endif /* __MDSS_DP_PLL_8998_H */\n")
def between(a,b):
    assert util.count(a)==1 and util.count(b)==1,(a,b)
    return util[util.index(a):util.index(b)]
# Preserve the exact register sequences from the pinned Samsung source.
program=between("int dp_config_vco_rate(", "static bool dp_pll_lock_status(")
program=program.replace("int dp_config_vco_rate(","static int gts4l_dp_config_vco_rate(",1)
power=between("static int dp_pll_enable(", "int dp_vco_prepare(")
power=power.replace("struct clk *c)","struct clk_hw *hw)").replace("mdss_dp_to_vco_clk(c)","to_dp_vco_hw(hw)")
power=power.replace("dp_pll_enable(","gts4l_dp_enable(").replace("dp_pll_disable(","gts4l_dp_disable(")
assert "struct clk *c" not in power and "mdss_dp_to_vco_clk" not in power
# Original divider hardware programming, adapted to the CCF resource object.
link=between("int link2xclk_divsel_set_div(", "int link2xclk_divsel_get_div(")
link=link.replace("int link2xclk_divsel_set_div(struct div_clk *clk, int div)","static int gts4l_dp_link_config(struct mdss_pll_resources *dp_res)")
link=link.replace("\tstruct mdss_pll_resources *dp_res = clk->priv;","").replace("__func__, div, link2xclk_div_tx0","__func__, 5, link2xclk_div_tx0")
assert "clk->priv" not in link
# Keep the original VCO rate readback logic, but translate the API.
readback=between("unsigned long dp_vco_get_rate(", "long dp_vco_round_rate(")
readback=readback.replace("unsigned long dp_vco_get_rate(struct clk *c)","static unsigned long gts4l_dp_recalc(struct clk_hw *hw, unsigned long parent_rate)").replace("mdss_dp_to_vco_clk(c)","to_dp_vco_hw(hw)")
readback=readback.replace("DEV_ERR(","pr_err(").replace("return rc;","return vco->rate;")
readback=readback.replace("return (unsigned long)vco_rate;","vco->rate = vco_rate;\n\treturn (unsigned long)vco_rate;")
copyright=util[:util.index("#define pr_fmt")]
adapter=r'''
static int gts4l_dp_set_rate(struct clk_hw *hw, unsigned long rate,
                            unsigned long parent_rate)
{
	struct dp_pll_vco_clk *vco = to_dp_vco_hw(hw);
	struct mdss_pll_resources *res = vco->priv;
	int rc;
	if (rate != 1620000 && rate != 2700000 && rate != 5400000)
		return -EINVAL;
	rc = mdss_pll_resource_enable(res, true);
	if (rc)
		return rc;
	rc = gts4l_dp_config_vco_rate(vco, rate);
	if (!rc) {
		vco->rate = rate;
		res->vco_cached_rate = rate;
	}
	mdss_pll_resource_enable(res, false);
	return rc;
}
static long gts4l_dp_round(struct clk_hw *hw, unsigned long rate,
                           unsigned long *parent_rate)
{
	return rate <= 1620000 ? 1620000 :
	       rate <= 2700000 ? 2700000 : 5400000;
}
static int gts4l_dp_prepare(struct clk_hw *hw)
{
	struct dp_pll_vco_clk *vco = to_dp_vco_hw(hw);
	struct mdss_pll_resources *res = vco->priv;
	int rc;
	rc = mdss_pll_resource_enable(res, true);
	if (rc)
		return rc;
	if (!vco->rate)
		vco->rate = 1620000;
	rc = gts4l_dp_config_vco_rate(vco, vco->rate);
	if (!rc)
		rc = gts4l_dp_enable(hw);
	if (rc)
		gts4l_dp_disable(hw);
	mdss_pll_resource_enable(res, false);
	return rc;
}
static void gts4l_dp_unprepare(struct clk_hw *hw)
{
	struct dp_pll_vco_clk *vco = to_dp_vco_hw(hw);
	struct mdss_pll_resources *res = vco->priv;
	if (mdss_pll_resource_enable(res, true))
		return;
	gts4l_dp_disable(hw);
	res->handoff_resources = false;
	res->pll_on = false;
	mdss_pll_resource_enable(res, false);
}
static const struct clk_ops gts4l_dp_vco_ops = {
	.recalc_rate = gts4l_dp_recalc,
	.round_rate = gts4l_dp_round,
	.set_rate = gts4l_dp_set_rate,
	.prepare = gts4l_dp_prepare,
	.unprepare = gts4l_dp_unprepare,
};
static struct dp_pll_vco_clk gts4l_dp_vco = {
	.min_rate = 1620000, .max_rate = 5400000,
	.hw.init = &(struct clk_init_data) {
		.name = "gts4l_dp_vco_clk",
		.ops = &gts4l_dp_vco_ops,
		.flags = CLK_GET_RATE_NOCACHE,
	},
};
static int gts4l_link_prepare(struct clk_hw *hw)
{
	return gts4l_dp_link_config(gts4l_dp_vco.priv);
}
static unsigned long gts4l_link_recalc(struct clk_hw *hw, unsigned long rate)
{
	return rate / 5;
}
static long gts4l_link_round(struct clk_hw *hw, unsigned long rate,
                             unsigned long *parent_rate)
{
	long rounded = clk_hw_round_rate(clk_hw_get_parent(hw), rate * 5);
	if (rounded < 0)
		return rounded;
	*parent_rate = rounded;
	return rounded / 5;
}
static int gts4l_link_set_rate(struct clk_hw *hw, unsigned long rate,
                               unsigned long parent_rate)
{
	if (rate != parent_rate / 5)
		return -EINVAL;
	return gts4l_dp_link_config(gts4l_dp_vco.priv);
}
static const struct clk_ops gts4l_link_ops = {
	.prepare = gts4l_link_prepare,
	.recalc_rate = gts4l_link_recalc,
	.round_rate = gts4l_link_round,
	.set_rate = gts4l_link_set_rate,
};
static struct clk_hw gts4l_link = {
	.init = &(struct clk_init_data) {
		.name = "dp_link_2x_clk_divsel_five",
		.ops = &gts4l_link_ops,
		.parent_names = (const char *[]){"gts4l_dp_vco_clk"},
		.num_parents = 1,
		.flags = CLK_SET_RATE_PARENT | CLK_GET_RATE_NOCACHE,
	},
};
#define GTS4L_DP_DIV(_var, _name, _div) \
static struct clk_fixed_factor _var = { \
	.mult = 1, .div = _div, \
	.hw.init = &(struct clk_init_data) { \
		.name = _name, .ops = &clk_fixed_factor_ops, \
		.parent_names = (const char *[]){"gts4l_dp_vco_clk"}, \
		.num_parents = 1, .flags = CLK_GET_RATE_NOCACHE, \
	}, \
}
GTS4L_DP_DIV(gts4l_div2, "gts4l_dp_div2", 2);
GTS4L_DP_DIV(gts4l_div4, "gts4l_dp_div4", 4);
static u8 gts4l_pixel_get_parent(struct clk_hw *hw)
{
	struct mdss_pll_resources *res = gts4l_dp_vco.priv;
	u32 v;
	if (mdss_pll_resource_enable(res, true))
		return 0;
	v = MDSS_PLL_REG_R(res->phy_base, DP_PHY_VCO_DIV) & 3;
	mdss_pll_resource_enable(res, false);
	return v == 2 ? 1 : 0;
}
static int gts4l_pixel_set_parent(struct clk_hw *hw, u8 index)
{
	struct mdss_pll_resources *res = gts4l_dp_vco.priv;
	u32 v;
	int rc;
	if (index > 1)
		return -EINVAL;
	rc = mdss_pll_resource_enable(res, true);
	if (rc)
		return rc;
	v = MDSS_PLL_REG_R(res->phy_base, DP_PHY_VCO_DIV);
	v = (v & ~3U) | (index ? 2 : 1);
	MDSS_PLL_REG_W(res->phy_base, DP_PHY_VCO_DIV, v);
	wmb();
	mdss_pll_resource_enable(res, false);
	return 0;
}
static const struct clk_ops gts4l_pixel_ops = {
	.get_parent = gts4l_pixel_get_parent,
	.set_parent = gts4l_pixel_set_parent,
	.determine_rate = __clk_mux_determine_rate_closest,
};
static struct clk_hw gts4l_pixel = {
	.init = &(struct clk_init_data) {
		.name = "dp_vco_divided_clk_src_mux",
		.ops = &gts4l_pixel_ops,
		.parent_names = (const char *[]){"gts4l_dp_div2", "gts4l_dp_div4"},
		.num_parents = 2,
		.flags = CLK_GET_RATE_NOCACHE | CLK_SET_RATE_NO_REPARENT,
	},
};
static struct clk_hw *gts4l_dp_get(struct of_phandle_args *spec, void *data)
{
	if (spec->args_count != 1)
		return ERR_PTR(-EINVAL);
	switch (spec->args[0]) {
	case 0xcfe3f5dd: return &gts4l_link;
	case 0xb5cfc6a8: return &gts4l_div2.hw;
	case 0xe0da19c0: return &gts4l_div4.hw;
	case 0x3f8197c2: return &gts4l_pixel;
	default: return ERR_PTR(-ENOENT);
	}
}
int gts4l_dp_clock_register(struct platform_device *pdev,
                            struct mdss_pll_resources *res)
{
	struct clk_hw *clocks[] = {&gts4l_dp_vco.hw, &gts4l_link,
		&gts4l_div2.hw, &gts4l_div4.hw, &gts4l_pixel};
	int i, rc;
	if (!res || !res->pll_base || !res->phy_base)
		return -EINVAL;
	gts4l_dp_vco.priv = res;
	for (i = 0; i < ARRAY_SIZE(clocks); i++) {
		rc = devm_clk_hw_register(&pdev->dev, clocks[i]);
		if (rc)
			return rc;
	}
	return devm_of_clk_add_hw_provider(&pdev->dev, gts4l_dp_get, res);
}
'''
includes="""
#include <linux/kernel.h>
#include <linux/err.h>
#include <linux/clk.h>
#include <linux/clk-provider.h>
#include <linux/iopoll.h>
#include <linux/delay.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/usb/usbpd.h>
#include "mdss-pll.h"
#include "mdss-dp-pll.h"
#include "gts4l-dp-8998-regs.h"
"""
out=copyright+includes+program+power+link+readback+adapter
assert not re.search(r"\b(?:DEV_DBG|DEV_ERR|mdss_dp_to_vco_clk|struct div_clk|enum handoff)\b",out)
(native/"gts4l-dp-8998.c").write_text(out)
mk=native/"Makefile"
mk.write_text(mk.read_text()+"\nobj-$(CONFIG_QCOM_MDSS_PLL) += gts4l-dp-8998.o\n")
def edit(p,a,b):
    s=p.read_text();assert s.count(a)==1,(p,a,s.count(a));p.write_text(s.replace(a,b))
edit(native/"mdss-pll.h","\tMDSS_DP_PLL_10NM,","\tMDSS_DP_PLL_10NM,\n\tMDSS_DP_PLL_GTS4L_8998,")
edit(native/"mdss-dp-pll.h","int dp_pll_clock_register_14nm(","int gts4l_dp_clock_register(struct platform_device *pdev,\n\t\t\t\tstruct mdss_pll_resources *res);\n\nint dp_pll_clock_register_14nm(")
p=native/"mdss-pll.c"
edit(p,'\telse if (!strcmp(compatible_stream, "qcom,mdss_dp_pll_7nm"))',
       '\telse if (!strcmp(compatible_stream, "samsung,gts4l-mdss-dp-pll-8998"))\n\t\tpll_res->pll_interface_type = MDSS_DP_PLL_GTS4L_8998;\n\telse if (!strcmp(compatible_stream, "qcom,mdss_dp_pll_7nm"))')
edit(p,"\tcase MDSS_DP_PLL_10NM:","\tcase MDSS_DP_PLL_GTS4L_8998:\n\t\trc = gts4l_dp_clock_register(pdev, pll_res);\n\t\tbreak;\n\tcase MDSS_DP_PLL_10NM:")
edit(p,'\t{.compatible = "qcom,mdss_dp_pll_10nm"},','\t{.compatible = "samsung,gts4l-mdss-dp-pll-8998"},\n\t{.compatible = "qcom,mdss_dp_pll_10nm"},')
p=root/"drivers/clk/qcom/mmcc-msm8998.c"
edit(p,'\t"dp_link_clk_divsel_ten",','''#ifdef CONFIG_SEC_GTS4LWIFI_PROJECT
	"dp_link_2x_clk_divsel_five",
#else
	"dp_link_clk_divsel_ten",
#endif''')
# Existing DP pixel RCG has no freq table, so generic table-based ops
# are inappropriate. Use the donor's own DP fractional-clock operations.
a=p.read_text();i=a.index("static struct clk_rcg2 dp_pixel_clk_src = {");j=a.index("\n};",i);part=a[i:j];assert part.count("&clk_rcg2_ops")==1
p.write_text(a[:i]+part.replace("&clk_rcg2_ops","&clk_dp_ops")+a[j:])
# Verify legacy /5 -> existing /2 link and 5/16 crypto arithmetic.
for lane,link_rate,crypto in [(1620000,162000,101250),(2700000,270000,168750),(5400000,540000,337500)]:
    assert lane//5//2==link_rate and lane//5*5//16==crypto
print("M13b original MSM8998 DP register programming ported; 19 PHY offsets differ; /5 link and crypto arithmetic verified")
PY
# M13c: retain the MSM8998 HDMI PLL arithmetic and register sequences.
# The original 8998 binding selects the 3.3 variant (a PHY programming
# variant, not permission to change any external regulator voltage).
python3 - "$donor" "$samsung" <<'PY'
from pathlib import Path
import sys,re
root,old=map(Path,sys.argv[1:])
native=root/"drivers/clk/qcom/mdss"
legacy=old/"drivers/clk/msm/mdss"
original=(legacy/"mdss-hdmi-pll-8998.c").read_text()
oldparser=(legacy/"mdss-pll.c").read_text()
assert re.search(r'!strcmp\(compatible_stream, "qcom,mdss_hdmi_pll_8998"\)\)\s*\{\s*pll_res->pll_interface_type = MDSS_HDMI_PLL_8998_3_3;',oldparser)
assert re.search(r'case MDSS_HDMI_PLL_8998_3_3:\s*rc = hdmi_8998_3p3_pll_clock_register',oldparser)
# The donor already has the equivalent hdmi_pll_vco_clk state with clk_hw.
# Retain all arithmetic and hardware functions, translate only their API.
s=original[:original.index("static enum handoff hdmi_8998_vco_handoff(")]
for header in ("linux/clk/msm-clk-provider.h","linux/clk/msm-clk.h","linux/clk/msm-clock-generic.h","dt-bindings/clock/msm-clocks-8998.h"):
    a="#include <"+header+">\n";assert s.count(a)==1;s=s.replace(a,"")
s=s.replace("#include <linux/math64.h>","#include <linux/math64.h>\n#include <linux/clk.h>\n#include <linux/clk-provider.h>\n#include <linux/of.h>\n#include <linux/platform_device.h>")
s=s.replace("struct clk *c","struct clk_hw *c").replace("to_hdmi_vco_clk(c)","to_hdmi_vco_clk_hw(c)")
# Make reference frequency integral; the original uses an unnecessary
# floating constant in otherwise integer register arithmetic.
assert s.count("#define HDMI_REF_CLOCK_HZ\t\t\t(HDMI_REF_CLOCK_MHZ * 1000000)")==1
s=s.replace("#define HDMI_REF_CLOCK_HZ\t\t\t(HDMI_REF_CLOCK_MHZ * 1000000)","#define HDMI_REF_CLOCK_HZ\t\t\t19200000ULL")
# Reject invalid or unset rate before the original divider's divisions.
a="\tbclk = rate * HDMI_BIT_CLK_TO_PIX_CLK_RATIO;"
assert s.count(a)==1
s=s.replace(a,"\tif (rate < HDMI_VCO_MIN_RATE_HZ || rate > HDMI_VCO_MAX_RATE_HZ)\n\t\treturn -EINVAL;\n\n"+a)
# Do not use the legacy arbitrary fallback if the divider search fails.
a="static void hdmi_8998_get_div("
assert s.count(a)==1;s=s.replace(a,"static int hdmi_8998_get_div(")
a="\t\t\t/* set to default values */"
i=s.index(a);j=s.index("\n\t\t}",i)
s=s[:i]+'\t\t\tpr_err("No valid PLL divider for pixel rate %lu\\n", pclk);\n\t\t\treturn -EINVAL;'+s[j:]
a="\tcfg->tx_band = found_tx_band_sel;\n}"
assert s.count(a)==1;s=s.replace(a,"\tcfg->tx_band = found_tx_band_sel;\n\treturn 0;\n}")
a="\thdmi_8998_get_div(cfg, rate);"
assert s.count(a)==1;s=s.replace(a,"\trc = hdmi_8998_get_div(cfg, rate);\n\tif (rc)\n\t\treturn rc;")
a="\thdmi_8998_get_div(&cfg, pixel_clk);"
assert s.count(a)==1;s=s.replace(a,"\tif (pixel_clk < HDMI_VCO_MIN_RATE_HZ || pixel_clk > HDMI_VCO_MAX_RATE_HZ ||\n\t    hdmi_8998_get_div(&cfg, pixel_clk))\n\t\treturn -EINVAL;")
# Atomic updates are retained only within the same divider configuration.
# Compare old and new derived divider and transmitter settings.
a="\t\t\tif (abs(rate - vco->rate) < range_limit)\n\t\t\t\tatomic_update = true;"
assert s.count(a)==1
s=s.replace(a,'''			if ((rate > vco->rate ? rate - vco->rate : vco->rate - rate) < range_limit) {
				struct hdmi_8998_reg_cfg old_cfg = {0}, new_cfg = {0};

				if (!hdmi_8998_config_phy(vco->rate, &old_cfg, ver) &&
				    !hdmi_8998_config_phy(rate, &new_cfg, ver) &&
				    old_cfg.hsclk_sel == new_cfg.hsclk_sel &&
				    old_cfg.tx_band == new_cfg.tx_band) {
					/* A fractional-only update must not change any
					 * other programmed field, including analog tuning. */
					old_cfg.dec_start_mode0 = new_cfg.dec_start_mode0;
					old_cfg.div_frac_start1_mode0 = new_cfg.div_frac_start1_mode0;
					old_cfg.div_frac_start2_mode0 = new_cfg.div_frac_start2_mode0;
					old_cfg.div_frac_start3_mode0 = new_cfg.div_frac_start3_mode0;
					old_cfg.vco_freq = new_cfg.vco_freq;
					if (!memcmp(&old_cfg, &new_cfg, sizeof(old_cfg)))
						atomic_update = true;
				}
			}''')
# Keep the actual prepare/unprepare resource lifetime and reprogram after
# a power cycle. Refuse prepare if no valid rate has ever been requested.
a="\tif (!vco->rate_set && vco->rate) {"
assert s.count(a)==1;s=s.replace(a,"\tif (!vco->rate) {\n\t\trc = -EINVAL;\n\t\tgoto error;\n\t}\n\tif (!vco->rate_set) {")
a="error:\n\tif (rc)\n\t\tmdss_pll_resource_enable(io, false);"
assert s.count(a)==1
s=s.replace(a,"error:\n\tif (rc) {\n\t\t_W(io->phy_base, PHY_PD_CTL, 0);\n\t\twmb();\n\t\tio->pll_on = false;\n\t\tvco->rate_set = false;\n\t\tmdss_pll_resource_enable(io, false);\n\t}")
s+=r'''
/* Original 8998 binding selected HDMI_VERSION_8998_3_3. */
static int gts4l_hdmi_set_rate(struct clk_hw *hw, unsigned long rate,
                              unsigned long parent_rate)
{
	return hdmi_8998_vco_set_rate(hw, rate, HDMI_VERSION_8998_3_3);
}
static long gts4l_hdmi_round_rate(struct clk_hw *hw, unsigned long rate,
                                 unsigned long *parent_rate)
{
	return hdmi_8998_vco_round_rate(hw, rate);
}
static unsigned long gts4l_hdmi_recalc_rate(struct clk_hw *hw,
                                            unsigned long parent_rate)
{
	/* The legacy driver did not implement hardware rate readback. */
	return to_hdmi_vco_clk_hw(hw)->rate;
}
static int gts4l_hdmi_prepare(struct clk_hw *hw)
{
	return hdmi_8998_vco_prepare(hw, HDMI_VERSION_8998_3_3);
}
static const struct clk_ops gts4l_hdmi_ops = {
	.set_rate = gts4l_hdmi_set_rate,
	.round_rate = gts4l_hdmi_round_rate,
	.recalc_rate = gts4l_hdmi_recalc_rate,
	.prepare = gts4l_hdmi_prepare,
	.unprepare = hdmi_8998_vco_unprepare,
};
static struct hdmi_pll_vco_clk gts4l_hdmi = {
	.min_rate = HDMI_VCO_MIN_RATE_HZ,
	.max_rate = HDMI_VCO_MAX_RATE_HZ,
	.hw.init = &(struct clk_init_data) {
		.name = "hdmipll",
		.ops = &gts4l_hdmi_ops,
	},
};
static struct clk_hw *gts4l_hdmi_get(struct of_phandle_args *spec, void *data)
{
	if (spec->args_count != 1 || spec->args[0] != 0xbb7dc20d)
		return ERR_PTR(-EINVAL);
	return &gts4l_hdmi.hw;
}
int gts4l_hdmi_clock_register(struct platform_device *pdev,
                              struct mdss_pll_resources *res)
{
	int rc;
	if (!res || !res->pll_base || !res->phy_base)
		return -EINVAL;
	gts4l_hdmi.priv = res;
	rc = devm_clk_hw_register(&pdev->dev, &gts4l_hdmi.hw);
	if (rc)
		return rc;
	return devm_of_clk_add_hw_provider(&pdev->dev, gts4l_hdmi_get, res);
}
'''
assert not re.search(r"\b(?:to_hdmi_vco_clk|CLK_INIT|enum handoff|struct clk_lookup)\b",s)
(native/"gts4l-hdmi-8998.c").write_text(s)
mk=native/"Makefile"
mk.write_text(mk.read_text()+"\nobj-$(CONFIG_QCOM_MDSS_PLL) += gts4l-hdmi-8998.o\n")
def edit(p,a,b):
    s=p.read_text();assert s.count(a)==1,(p,a,s.count(a));p.write_text(s.replace(a,b))
edit(native/"mdss-pll.h","\tMDSS_HDMI_PLL_28LPM,","\tMDSS_HDMI_PLL_28LPM,\n\tMDSS_HDMI_PLL_GTS4L_8998,")
edit(native/"mdss-hdmi-pll.h","int hdmi_pll_clock_register_28lpm(","int gts4l_hdmi_clock_register(struct platform_device *pdev,\n\t\t\t\tstruct mdss_pll_resources *res);\n\nint hdmi_pll_clock_register_28lpm(")
p=native/"mdss-pll.c"
edit(p,'\telse if (!strcmp(compatible_stream, "qcom,mdss_hdmi_pll_28lpm"))',
       '\telse if (!strcmp(compatible_stream, "samsung,gts4l-mdss-hdmi-pll-8998"))\n\t\tpll_res->pll_interface_type = MDSS_HDMI_PLL_GTS4L_8998;\n\telse if (!strcmp(compatible_stream, "qcom,mdss_hdmi_pll_28lpm"))')
edit(p,"\tcase MDSS_HDMI_PLL_28LPM:","\tcase MDSS_HDMI_PLL_GTS4L_8998:\n\t\trc = gts4l_hdmi_clock_register(pdev, pll_res);\n\t\tbreak;\n\tcase MDSS_HDMI_PLL_28LPM:")
edit(p,'\t{.compatible = "qcom,mdss_hdmi_pll_28lpm"},','\t{.compatible = "samsung,gts4l-mdss-hdmi-pll-8998"},\n\t{.compatible = "qcom,mdss_hdmi_pll_28lpm"},')
print("M13c Samsung HDMI 8998 PLL CCF port, original 3.3 programming variant, 25-600 MHz limits")
PY
# M13c.1: resolve actual build-log errors and obtain precise section
# mismatch details without turning on the debug config or changing inlining.
python3 - "$donor" <<'PY'
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"arch/arm64/boot/Makefile"
s=p.read_text()
a=r'DTB_OBJS := $(shell find $(obj)/dts/ -name \*.dtb)'
b=r'DTB_OBJS := $(if $(wildcard $(obj)/dts/),$(shell find $(obj)/dts/ -name \*.dtb))'
assert s.count(a)==1,(p,a)
p.write_text(s.replace(a,b))
# modpost already checks sections; -S hides details. Remove just that
# conditional argument, retaining all other modpost flags and checks.
p=root/"scripts/Makefile.modpost"
s=p.read_text()
a=' $(if $(CONFIG_DEBUG_SECTION_MISMATCH),,-S)      '+chr(92)+'\n'
assert s.count(a)==1,(p,a)
p.write_text(s.replace(a,""))
print("M13c.1 guarded optional Kbuild DTB scan; full modpost section diagnostics enabled")
PY
# M13c.2: SPM registration is deliberately init-only. The regulator
# is bool (not tristate); built-in callers do not need an exported symbol.
# Keep the original arch_initcall, function and header annotations intact.
python3 - "$donor" "$dest" <<'PY'
from pathlib import Path
import sys,re,subprocess
root,dest=map(Path,sys.argv[1:])
p=root/"drivers/regulator/spm-regulator.c"
s=p.read_text()
assert re.search(r"config REGULATOR_SPM\n\s+bool\b",(root/"drivers/regulator/Kconfig").read_text())
assert s.count("int __init spm_regulator_init(void)")==1
assert s.count("arch_initcall(spm_regulator_init);")==1
assert "int __init spm_regulator_init(void);" in (root/"include/linux/regulator/spm-regulator.h").read_text()
a="EXPORT_SYMBOL(spm_regulator_init);\n"
assert s.count(a)==1
p.write_text(s.replace(a,""))
# Record callers from the actual prepared source (including untracked ports).
r=subprocess.run(["git","grep","--untracked","-n","-w","spm_regulator_init","--","*.c","*.h"],cwd=root,text=True,stdout=subprocess.PIPE,check=True)
(dest/"m13c2-spm-init-references.txt").write_text(r.stdout)
print("M13c.2 removed init-only SPM symbol export; original arch_initcall retained")
PY
# M14b: PM8998 HC raw-code provider. Do not alias ADC5 or non-HC VADC.
# Retain old DT calibration/decimation encodings and the HC data-hold
# protocol. No processed thermistor temperatures or fabricated channels.
python3 - "$donor" "$samsung" <<'PY'
from pathlib import Path
import sys,re
root,old=map(Path,sys.argv[1:])
legacy=(old/"drivers/hwmon/qpnp-adc-voltage.c").read_text()
hdr=(old/"include/linux/qpnp/qpnp-adc.h").read_text()
for key,num in [("QPNP_VADC_HC1_STATUS1",8),("QPNP_VADC_HC1_DATA_HOLD_CTL",0x3f),("QPNP_VADC_HC1_ADC_DIG_PARAM",0x42),("QPNP_VADC_HC1_FAST_AVG_CTL",0x43),("QPNP_VADC_HC1_ADC_CH_SEL_CTL",0x44),("QPNP_VADC_HC1_DELAY_CTL",0x45),("QPNP_VADC_EN_CTL1",0x46),("QPNP_VADC_HC1_DATA0",0x50),("QPNP_VADC_HC1_DATA1",0x51),("QPNP_VADC_HC1_DATA_CHECK_USR",0x8000),("QPNP_VADC_ACCESS",0xd0),("QPNP_VADC_ACCESS_DATA",0xa5),("QPNP_VADC_PERH_RESET_CTL3",0xda)]:
    m=re.search(r"^#define\s+"+key+r"\s+(0x[0-9a-fA-F]+)\b",legacy,re.M)
    assert m and int(m[1],16)==num,(key,num)
for key,num in [("VADC_VREF_GND",0),("VADC_CALIB_VREF_1P25",1),("VADC_CALIB_VREF",2),("VADC_AMUX_THM4_PU2",0x50),("VADC_AMUX2_GPIO_PU2",0x53),("VADC_AMUX3_GPIO_PU2",0x54),("VADC_AMUX4_GPIO_PU2",0x55)]:
    m=re.search(r"\b"+key+r"\s*=\s*(0x[0-9a-fA-F]+|\d+)",hdr)
    assert m and int(m[1],0)==num,(key,num)
adc=root/"drivers/iio/adc"
(adc/"gts4l-pm8998-hc.c").write_text(r'''// SPDX-License-Identifier: GPL-2.0
/*
 * PM8998 HC VADC raw IIO adapter for Samsung gts4l.
 * Register definitions and conversion protocol derived from Qualcomm's
 * qpnp-adc-voltage.c (Samsung 4.4 source).
 */
#include <linux/bitops.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/iio/iio.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/regmap.h>

#define HC_STATUS 0x08
#define HC_HOLD 0x3f
#define HC_DIG 0x42
#define HC_ENABLE 0x46
#define HC_DATA 0x50
#define HC_ACCESS 0xd0
#define HC_RESET 0xda
#define HC_MAX_CODE 0x7fff
#define HC_ABSOLUTE 2
#define HC_RATIOMETRIC 1

struct hc_channel {
	u8 channel, calibration, cal_val, decimation, settle, average;
};
struct hc_adc {
	struct regmap *map;
	struct mutex lock;
	u32 base;
	unsigned int count;
	struct hc_channel *props;
	bool calibrated;
	bool faulted;
};

static int hc_convert(struct hc_adc *adc, const struct hc_channel *p, int *val)
{
	u8 buf[6], data[2];
	unsigned int status;
	int rc, cleanup, i;

	if (adc->faulted)
		return -EIO;
	rc = regmap_bulk_read(adc->map, adc->base + HC_DIG, buf, 6);
	if (rc)
		return rc;
	buf[0] = (buf[0] & ~(BIT(6) | 0x30 | 0x0c)) |
		(p->cal_val << 6) | (p->calibration << 4) |
		(p->decimation << 2);
	buf[1] = (buf[1] & ~7) | p->average;
	buf[2] = p->channel;
	buf[3] = (buf[3] & ~0xf) | p->settle;
	buf[4] |= BIT(7);
	buf[5] |= BIT(7);
	rc = regmap_bulk_write(adc->map, adc->base + HC_DIG, buf, 6);
	if (rc)
		goto out;
	/* Bounded polling, following the original HC status protocol. */
	for (i = 0; i < 1600; i++) {
		rc = regmap_read(adc->map, adc->base + HC_STATUS, &status);
		if (rc)
			goto out;
		if ((status & 3) == 1)
			break;
		usleep_range(213, 214);
	}
	if (i == 1600) {
		rc = -ETIMEDOUT;
		goto out;
	}
	rc = regmap_update_bits(adc->map, adc->base + HC_HOLD, BIT(1), BIT(1));
	if (rc)
		goto out;
	rc = regmap_bulk_read(adc->map, adc->base + HC_DATA, data, 2);
	if (!rc) {
		*val = ((unsigned int)data[1] << 8) | data[0];
		if (*val > HC_MAX_CODE)
			rc = -EIO;
	}
out:
	/* Always disable conversion and release hold, even on read errors. */
	cleanup = regmap_write(adc->map, adc->base + HC_ENABLE, 0);
	if (cleanup) {
		adc->faulted = true;
		if (!rc)
			rc = cleanup;
	}
	cleanup = regmap_update_bits(adc->map, adc->base + HC_HOLD, BIT(1), 0);
	if (cleanup) {
		adc->faulted = true;
		if (!rc)
			rc = cleanup;
	}
	return rc;
}

static int hc_check_references(struct hc_adc *adc)
{
	struct hc_channel p = { .decimation = 2, .cal_val = 0 };
	int ref, ground, rc, mode;

	/* Explicitly initialize calibration mode rather than using the
	 * uninitialized legacy HC calibration structure. Both reference
	 * pairs must produce a positive span before exposing samples.
	 * Raw codes require no software offset/gain scaling. */
	for (mode = HC_ABSOLUTE; mode >= HC_RATIOMETRIC; mode--) {
		p.calibration = mode;
		p.channel = mode == HC_ABSOLUTE ? 1 : 2;
		rc = hc_convert(adc, &p, &ref);
		if (rc)
			return rc;
		p.channel = 0;
		rc = hc_convert(adc, &p, &ground);
		if (rc)
			return rc;
		if (ref <= ground)
			return -EIO;
	}
	adc->calibrated = true;
	return 0;
}

static int hc_read_raw(struct iio_dev *indio,
		       const struct iio_chan_spec *chan,
		       int *val, int *val2, long mask)
{
	struct hc_adc *adc = iio_priv(indio);
	int rc = 0;

	if (mask != IIO_CHAN_INFO_RAW)
		return -EINVAL;
	mutex_lock(&adc->lock);
	if (!adc->calibrated)
		rc = hc_check_references(adc);
	if (!rc)
		rc = hc_convert(adc, &adc->props[chan->address], val);
	mutex_unlock(&adc->lock);
	return rc ? rc : IIO_VAL_INT;
}

static int hc_xlate(struct iio_dev *indio, const struct of_phandle_args *spec)
{
	struct hc_adc *adc = iio_priv(indio);
	unsigned int i;

	if (spec->args_count != 1)
		return -EINVAL;
	for (i = 0; i < adc->count; i++)
		if (adc->props[i].channel == spec->args[0])
			return i;
	return -EINVAL;
}

static const struct iio_info hc_info = {
	.driver_module = THIS_MODULE,
	.read_raw = hc_read_raw,
	.of_xlate = hc_xlate,
};

static int hc_read_prop(struct device_node *node, const char *key,
			u8 *out, u32 max, bool optional)
{
	u32 value = 0;
	int rc;

	rc = of_property_read_u32(node, key, &value);
	if (rc && (!optional || of_find_property(node, key, NULL)))
		return rc;
	if (value > max)
		return -EINVAL;
	*out = value;
	return 0;
}

static int hc_parse_channel(struct device_node *node, struct hc_channel *p)
{
	const char *cal;
	int rc;

	rc = hc_read_prop(node, "reg", &p->channel, 255, false);
	if (rc)
		return rc;
	rc = of_property_read_string(node, "qcom,calibration-type", &cal);
	if (rc)
		return rc;
	if (!strcmp(cal, "ratiometric"))
		p->calibration = HC_RATIOMETRIC;
	else if (!strcmp(cal, "absolute"))
		p->calibration = HC_ABSOLUTE;
	else
		return -EINVAL;
	rc = hc_read_prop(node, "qcom,decimation", &p->decimation, 3, false);
	if (rc)
		return rc;
	rc = hc_read_prop(node, "qcom,hw-settle-time", &p->settle, 15, false);
	if (rc)
		return rc;
	rc = hc_read_prop(node, "qcom,fast-avg-setup", &p->average, 7, false);
	if (rc)
		return rc;
	return hc_read_prop(node, "qcom,cal-val", &p->cal_val, 1, true);
}

static int hc_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *node = dev->of_node, *child;
	struct iio_dev *indio;
	struct hc_adc *adc;
	struct iio_chan_spec *chans;
	unsigned int i = 0, j, reset;
	u32 v;
	int rc;

	indio = devm_iio_device_alloc(dev, sizeof(*adc));
	if (!indio)
		return -ENOMEM;
	adc = iio_priv(indio);
	adc->map = dev_get_regmap(dev->parent, NULL);
	if (!adc->map)
		return -EPROBE_DEFER;
	if (of_property_read_u32(node, "reg", &adc->base) ||
	    adc->base != 0x3100 ||
	    of_property_read_u32(node, "qcom,adc-bit-resolution", &v) ||
	    v != 15 ||
	    of_property_read_u32(node, "qcom,adc-vdd-reference", &v) ||
	    v != 1875)
		return -EINVAL;
	adc->count = of_get_available_child_count(node);
	if (!adc->count || adc->count > 256)
		return -EINVAL;
	chans = devm_kcalloc(dev, adc->count, sizeof(*chans), GFP_KERNEL);
	adc->props = devm_kcalloc(dev, adc->count, sizeof(*adc->props), GFP_KERNEL);
	if (!chans || !adc->props)
		return -ENOMEM;
	mutex_init(&adc->lock);
	for_each_available_child_of_node(node, child) {
		rc = hc_parse_channel(child, &adc->props[i]);
		if (rc)
			goto bad_child;
		for (j = 0; j < i; j++)
			if (adc->props[j].channel == adc->props[i].channel) {
				rc = -EINVAL;
				goto bad_child;
			}
		chans[i].type = IIO_VOLTAGE;
		chans[i].indexed = 1;
		chans[i].channel = adc->props[i].channel;
		chans[i].address = i;
		chans[i].info_mask_separate = BIT(IIO_CHAN_INFO_RAW);
		i++;
	}
	/* Original secure warm-reset programming sequence. */
	rc = regmap_write(adc->map, adc->base + HC_ACCESS, 0xa5);
	if (rc)
		return rc;
	rc = regmap_read(adc->map, adc->base + HC_RESET, &reset);
	if (rc)
		return rc;
	rc = regmap_write(adc->map, adc->base + HC_ACCESS, 0xa5);
	if (rc)
		return rc;
	rc = regmap_write(adc->map, adc->base + HC_RESET, reset | BIT(2));
	if (rc)
		return rc;
	indio->dev.parent = dev;
	indio->dev.of_node = node;
	indio->name = "gts4l-pm8998-hc";
	indio->info = &hc_info;
	indio->modes = INDIO_DIRECT_MODE;
	indio->channels = chans;
	indio->num_channels = adc->count;
	return devm_iio_device_register(dev, indio);
bad_child:
	of_node_put(child);
	return rc;
}

static const struct of_device_id hc_match[] = {
	{ .compatible = "samsung,gts4l-pm8998-hc-vadc" },
	{ }
};
static struct platform_driver hc_driver = {
	.probe = hc_probe,
	.driver = {
		.name = "gts4l-pm8998-hc",
		.of_match_table = hc_match,
	},
};
module_platform_driver(hc_driver);
MODULE_LICENSE("GPL v2");
''')
p=adc/"Makefile"
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-pm8998-hc.o\n")
print("M14b PM8998 HC raw IIO provider generated; original register and channel definitions verified")
PY
# M14c: raw IIO return codes and battery thermal fault propagation.
# Deliberately latch an ADC failure for this trial; no automatic charging
# restart on stale readings. Board policies/thresholds remain unchanged.
python3 - "$donor" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,dest=map(Path,sys.argv[1:])
base=root/"drivers/battery_v2"
def edit(s,a,b):
    assert s.count(a)==1,(a,s.count(a))
    return s.replace(a,b)
ink=(root/"drivers/iio/inkern.c").read_text()
assert "ret = iio_channel_read(chan, val, NULL, IIO_CHAN_INFO_RAW);" in ink
provider=(root/"drivers/iio/adc/gts4l-pm8998-hc.c").read_text()
assert "return rc ? rc : IIO_VAL_INT;" in provider
p=base/"sec_adc.c"
s=p.read_text()
s=edit(s,'#include "include/sec_adc.h"','#include "include/sec_adc.h"\n#include <linux/iio/iio.h>')
a=s.index("    adc = iio_channel_get(battery->dev, gts4l_adc_names[channel]);")
b=s.index("\n}\n",a)
s=s[:a]+r'''    /* Raw-only HC provider; never let IIO fall back to raw values
     * presented as processed voltage for nonexistent board channels. */
    if (channel == SEC_BAT_ADC_CHANNEL_BAT_CHECK ||
        channel == SEC_BAT_ADC_CHANNEL_INBAT_VOLTAGE)
        return -EOPNOTSUPP;
    adc = iio_channel_get(battery->dev, gts4l_adc_names[channel]);
    if (IS_ERR(adc))
        return PTR_ERR(adc);
    for (tries = 0; tries < RETRY_CNT; tries++) {
        ret = iio_read_channel_raw(adc, &data);
        if (ret == IIO_VAL_INT)
            break;
        if (ret >= 0)
            ret = -EINVAL;
    }
    iio_channel_release(adc);
    if (ret != IIO_VAL_INT)
        return ret < 0 ? ret : -EIO;
    if (data < 0 || data > 0x7fff)
        return -ERANGE;
    return data;'''+s[b:]
a="\tint i = 0;\n\n\tfor (i = 0; i < count; i++) {"
s=edit(s,a,"\tint i = 0;\n\n\tif (count < 3 || count > 1024)\n\t\treturn -EINVAL;\n\tfor (i = 0; i < count; i++) {")
s=edit(s,"\tif (temp_adc < 0)\n\t\treturn true;","\tif (temp_adc < 0)\n\t\treturn false;")
a="\tif (temp_adc_table[0].adc >= temp_adc) {"
s=edit(s,a,r'''	/* Keep the legacy fixed ambient value separate; it is not a
	 * physical sensor. Reject missing, invalid or out-of-table
	 * physical thermistor data instead of silently clamping a fault. */
	if (!temp_adc_table || temp_adc_table_size < 2)
		return false;
	if (channel != SEC_BAT_ADC_CHANNEL_TEMP_AMBIENT) {
		unsigned int n;

		for (n = 1; n < temp_adc_table_size; n++)
			if (temp_adc_table[n - 1].adc >= temp_adc_table[n].adc)
				return false;
		if (temp_adc < temp_adc_table[0].adc ||
		    temp_adc > temp_adc_table[temp_adc_table_size - 1].adc)
			return false;
	}
'''+a)
p.write_text(s)
p=base/"include/sec_battery.h"
s=p.read_text()
s=edit(s,"\tint temperature;\t/* battery temperature */","\tstruct mutex gts4l_temp_lock;\n\tbool gts4l_adc_fault;\n\tint temperature;\t/* battery temperature */")
p.write_text(s)
p=base/"sec_battery.c"
s=p.read_text()
a="static int sec_bat_set_charge("
s=edit(s,a,r'''/* A coherent complete sample is required before charging is allowed.
 * Failed measurements latch the interlock until reboot for this trial.
 * The original fixed ambient reading is retained separately and is not
 * counted as a physical sensor. */
static bool gts4l_bat_sample(struct sec_battery_info *battery)
{
	union power_supply_propval bat, chg, slave, blkt, amb;
	bool ok = false;

	mutex_lock(&battery->gts4l_temp_lock);
	if (READ_ONCE(battery->gts4l_adc_fault))
		goto out;
	if (battery->pdata->thermal_source != SEC_BATTERY_THERMAL_SOURCE_ADC ||
	    !battery->pdata->chg_thermal_source ||
	    !battery->pdata->slave_thermal_source ||
	    !battery->pdata->blkt_thermal_source ||
	    battery->pdata->usb_thermal_source ||
	    battery->pdata->wpc_thermal_source ||
	    battery->pdata->coil_thermal_source)
		goto fault;
	if (!sec_bat_get_value_by_adc(battery, SEC_BAT_ADC_CHANNEL_TEMP, &bat) ||
	    !sec_bat_get_value_by_adc(battery, SEC_BAT_ADC_CHANNEL_CHG_TEMP, &chg) ||
	    !sec_bat_get_value_by_adc(battery, SEC_BAT_ADC_CHANNEL_SLAVE_CHG_TEMP, &slave) ||
	    !sec_bat_get_value_by_adc(battery, SEC_BAT_ADC_CHANNEL_BLKT_TEMP, &blkt) ||
	    !sec_bat_get_value_by_adc(battery, SEC_BAT_ADC_CHANNEL_TEMP_AMBIENT, &amb))
		goto fault;
	battery->temperature = bat.intval;
	battery->chg_temp = chg.intval;
	battery->slave_chg_temp = slave.intval;
	battery->blkt_temp = blkt.intval;
	battery->temper_amb = amb.intval;
	ok = true;
	goto out;
fault:
	WRITE_ONCE(battery->gts4l_adc_fault, true);
	dev_err(battery->dev, "ADC thermal sample invalid; charging interlock latched\n");
out:
	mutex_unlock(&battery->gts4l_temp_lock);
	return ok;
}

/* The vendor macro discards errors. Keep real return codes for the
 * charging command, and do not mistake an absent provider for success. */
static int gts4l_charge_command(const char *name, int mode)
{
	struct power_supply *psy;
	union power_supply_propval val = { .intval = mode };
	int rc;

	psy = get_power_supply_by_name(name);
	if (!psy)
		return -ENODEV;
	if (!psy->desc->set_property)
		rc = -EOPNOTSUPP;
	else
		rc = psy->desc->set_property(psy,
				POWER_SUPPLY_PROP_CHARGING_ENABLED, &val);
	power_supply_put(psy);
	return rc;
}

'''+a)
start=s.index(a);end=s.index("\n}\n",start)+3
fn=s[start:end]
fn=edit(fn,"\tstruct timespec ts = {0, };","\tstruct timespec ts = {0, };\n\tint charger_rc, fg_rc;\n\tbool refused = false;")
a1="\tif (battery->cable_type == SEC_BATTERY_CABLE_HMT_CONNECTED)\n\t\treturn 0;"
fn=edit(fn,a1,r'''	/* Gate every normal charge-enable request, not just monitor work.
	 * Use the original battery thresholds; do not begin charging on
	 * an invalid sample or a known unsafe battery temperature. */
	if (chg_mode == SEC_BAT_CHG_MODE_CHARGING &&
	    (!gts4l_bat_sample(battery) ||
	     battery->temperature >= battery->temp_high_threshold ||
	     battery->temperature <= battery->temp_low_threshold ||
	     READ_ONCE(battery->gts4l_adc_fault))) {
		chg_mode = SEC_BAT_CHG_MODE_CHARGING_OFF;
		refused = true;
		if (battery->status != POWER_SUPPLY_STATUS_DISCHARGING)
			battery->status = POWER_SUPPLY_STATUS_NOT_CHARGING;
	}
	if (battery->cable_type == SEC_BATTERY_CABLE_HMT_CONNECTED &&
	    !READ_ONCE(battery->gts4l_adc_fault) && !refused)
		return 0;''')
a1="\tval.intval = chg_mode;\n\tpsy_do_property(battery->pdata->charger_name, set,\n\t\tPOWER_SUPPLY_PROP_CHARGING_ENABLED, val);\n\tpsy_do_property(battery->pdata->fuelgauge_name, set,\n\t\tPOWER_SUPPLY_PROP_CHARGING_ENABLED, val);\n\n\treturn 0;"
fn=edit(fn,a1,r'''	charger_rc = gts4l_charge_command(battery->pdata->charger_name, chg_mode);
	fg_rc = gts4l_charge_command(battery->pdata->fuelgauge_name, chg_mode);
	if (charger_rc || fg_rc) {
		dev_err(battery->dev, "charge mode %d failed: charger=%d fg=%d\n",
			chg_mode, charger_rc, fg_rc);
		if (chg_mode == SEC_BAT_CHG_MODE_CHARGING) {
			WRITE_ONCE(battery->gts4l_adc_fault, true);
			battery->charging_block = true;
			battery->status = POWER_SUPPLY_STATUS_NOT_CHARGING;
			gts4l_charge_command(battery->pdata->charger_name,
					     SEC_BAT_CHG_MODE_CHARGING_OFF);
			gts4l_charge_command(battery->pdata->fuelgauge_name,
					     SEC_BAT_CHG_MODE_CHARGING_OFF);
		}
		return charger_rc ? charger_rc : fg_rc;
	}
	return refused ? -EAGAIN : 0;''')
s=s[:start]+fn+s[end:]
start=s.index("static void sec_bat_get_temperature_info(")
a=s.index("\tcase SEC_BATTERY_THERMAL_SOURCE_ADC:",start)
b=s.index("#if defined(CONFIG_ENG_BATTERY_CONCEPT)",a)
s=s[:a]+r'''	case SEC_BATTERY_THERMAL_SOURCE_ADC:
		if (!gts4l_bat_sample(battery)) {
			if (battery->status != POWER_SUPPLY_STATUS_DISCHARGING)
				sec_bat_set_charging_status(battery,
					POWER_SUPPLY_STATUS_NOT_CHARGING);
			sec_bat_set_charge(battery, SEC_BAT_CHG_MODE_CHARGING_OFF);
			return;
		}
		/* Preserve the original packed charger temperature report,
		 * without a signed-left-shift of a negative temperature. */
		value.intval = ((u32)(u16)battery->slave_chg_temp << 16) |
			       (u16)battery->chg_temp;
		psy_do_property(battery->pdata->charger_name, set,
			POWER_SUPPLY_PROP_TEMP, value);
'''+s[b:]
a="\tsec_bat_get_battery_info(battery);\n#if defined(CONFIG_BATTERY_CISD)"
s=edit(s,a,r'''	sec_bat_get_battery_info(battery);
	/* Skip all recharge, store-mode and current-selection paths when
	 * the sample is invalid. Continue regular monitoring and reporting. */
	if (READ_ONCE(battery->gts4l_adc_fault)) {
		power_supply_changed(battery->psy_bat);
		goto skip_monitor;
	}
#if defined(CONFIG_BATTERY_CISD)''')
s=edit(s,"\tmutex_init(&battery->adclock);","\tmutex_init(&battery->adclock);\n\tmutex_init(&battery->gts4l_temp_lock);")
p.write_text(s)
# Explicitly inventory legacy sysfs and direct charging commands for the
# next review, including paths outside the main battery driver.
rows=[]
for path in base.rglob("*.c"):
    for i,line in enumerate(path.read_text(errors="replace").splitlines(),1):
        if re.search(r"POWER_SUPPLY_PROP_CHARGING_ENABLED|sec_bat_get_value_by_adc\(",line):
            rows.append(f"{path.relative_to(root)}:{i}: {line.strip()}")
(dest/"m14c-charge-and-adc-callers.txt").write_text("\n".join(rows)+"\n")
print("M14c raw IIO success corrected; invalid thermistor sample interlock and charging command error handling installed")
PY
# M14d1: preserve Samsung AP/WiFi temperature ABI and calibration.
# Native IIO supplies the original raw HC codes; no fabricated temperature.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
p=old/"drivers/hwmon/sec_thermistor.c"
s=p.read_text()
def edit(s,a,b):
    assert s.count(a)==1,(a,s.count(a))
    return s.replace(a,b)
h=(old/"include/linux/platform_data/sec_thermistor.h").read_text()
h=edit(h,"#include <linux/qpnp/qpnp-adc.h>","#include <linux/types.h>")
(root/"include/linux/platform_data/sec_thermistor.h").write_text(h)
s=edit(s,"#include <linux/iio/consumer.h>","#include <linux/iio/consumer.h>\n#include <linux/iio/iio.h>\n#include <linux/mutex.h>")
s=edit(s,"struct qpnp_vadc_chip *therm_vadc_dev;","static DEFINE_MUTEX(sec_therm_lock);")
s=edit(s,"\tstruct qpnp_vadc_chip\t*vadc_dev;","\tstruct iio_channel *adc;")
s=edit(s,"\tof_property_read_u32(np, \"adc_channel\", &channel);","\tif (of_property_read_u32(np, \"adc_channel\", &channel))\n\t\treturn ERR_PTR(-EINVAL);")
s=edit(s,"if (len1 != len2) {","if (len1 != len2 || len1 < 2 * sizeof(u32) || len1 % sizeof(u32)) {")
s=edit(s,"\t\tpdata->adc_table[i].temperature = (int)temp;","\t\tpdata->adc_table[i].temperature = (int)temp;\n\t\tif (adc > 0x7fff || (i && pdata->adc_table[i-1].adc >= (int)adc))\n\t\t\treturn ERR_PTR(-EINVAL);")
a=s.index("static int sec_therm_get_adc_data(")
b=s.index("static int convert_adc_to_temper(",a)
s=s[:a]+r'''static int sec_therm_get_adc_data(struct sec_therm_info *info)
{
	int adc, min_adc = 0, max_adc = 0, total = 0, i, rc;

	for (i = 0; i < ADC_SAMPLING_CNT; i++) {
		rc = iio_read_channel_raw(info->adc, &adc);
		if (rc != IIO_VAL_INT)
			return rc < 0 ? rc : -EIO;
		if (adc < 0 || adc > 0x7fff)
			return -ERANGE;
		if (!i)
			min_adc = max_adc = adc;
		else {
			min_adc = min(min_adc, adc);
			max_adc = max(max_adc, adc);
		}
		total += adc;
	}
	adc = (total - min_adc - max_adc) / (ADC_SAMPLING_CNT - 2);
	/* Out-of-table measurements cannot be distinguished from a fault. */
	if (adc < info->pdata->adc_table[0].adc ||
	    adc > info->pdata->adc_table[info->pdata->adc_arr_size-1].adc)
		return -ERANGE;
	return adc;
}

'''+s[b:]
s=edit(s,"\tif (!info->pdata->adc_table || !info->pdata->adc_arr_size) {\n\t\t/* using fake temp */\n\t\treturn 300;\n\t}","\t/* Table shape is validated before publishing the device. */")
s=edit(s,"\treturn sprintf(buf, \"%d\\n\", adc);","\tif (adc < 0)\n\t\treturn adc;\n\treturn sprintf(buf, \"%d\\n\", adc);")
a=s.index("int sec_therm_get_ap_temperature(void)")
b=s.index("static struct platform_driver sec_thermistor_driver",a)
s=s[:a]+r'''int sec_therm_get_ap_temperature(void)
{
	int adc, ret = -ENODEV;

	mutex_lock(&sec_therm_lock);
	if (g_ap_therm_info) {
		adc = sec_therm_get_adc_data(g_ap_therm_info);
		ret = adc < 0 ? adc : convert_adc_to_temper(g_ap_therm_info, adc);
	}
	mutex_unlock(&sec_therm_lock);
	return ret;
}

static int sec_therm_probe(struct platform_device *pdev)
{
	const struct of_device_id *id = of_match_device(sec_therm_match, &pdev->dev);
	const struct platform_device_id *pdev_id;
	struct sec_therm_platform_data *pdata;
	struct sec_therm_info *info;
	int ret;

	if (!id)
		return -ENODEV;
	pdev_id = id->data;
	if (pdev_id->driver_data != TYPE_SEC_THREM_AP &&
	    pdev_id->driver_data != TYPE_SEC_THREM_WF)
		return -ENODEV;
	pdata = sec_therm_parse_dt(pdev);
	if (IS_ERR(pdata))
		return PTR_ERR(pdata);
	if (!pdata || pdata->adc_channel !=
	    (pdev_id->driver_data == TYPE_SEC_THREM_AP ? 0x4d : 0x57))
		return -EINVAL;
	info = devm_kzalloc(&pdev->dev, sizeof(*info), GFP_KERNEL);
	if (!info)
		return -ENOMEM;
	info->pdata = pdata;
	info->adc = devm_iio_channel_get(&pdev->dev, "therm");
	if (IS_ERR(info->adc))
		return PTR_ERR(info->adc);
	if (IS_ERR_OR_NULL(sec_class))
		return -EPROBE_DEFER;
	strlcpy(info->name, pdev_id->name, sizeof(info->name));

	mutex_lock(&sec_therm_lock);
	if (sec_therm_single_inst[pdev_id->driver_data]) {
		ret = -EBUSY;
		goto unlock;
	}
	info->dev = device_create(sec_class, &pdev->dev, 0, info,
				  "%s", pdev_id->name);
	if (IS_ERR(info->dev)) {
		ret = PTR_ERR(info->dev);
		goto unlock;
	}
	ret = sysfs_create_group(&info->dev->kobj, &sec_therm_attr_group);
	if (ret)
		goto unregister;
	info->hwmon_dev = hwmon_device_register(info->dev);
	if (IS_ERR(info->hwmon_dev)) {
		ret = PTR_ERR(info->hwmon_dev);
		goto remove_group;
	}
	platform_set_drvdata(pdev, info);
	sec_therm_single_inst[pdev_id->driver_data] = true;
	if (pdev_id->driver_data == TYPE_SEC_THREM_AP)
		g_ap_therm_info = info;
	mutex_unlock(&sec_therm_lock);
	return 0;
remove_group:
	sysfs_remove_group(&info->dev->kobj, &sec_therm_attr_group);
unregister:
	device_unregister(info->dev);
unlock:
	mutex_unlock(&sec_therm_lock);
	return ret;
}

static int sec_therm_remove(struct platform_device *pdev)
{
	const struct of_device_id *id = of_match_device(sec_therm_match, &pdev->dev);
	const struct platform_device_id *pdev_id = id->data;
	struct sec_therm_info *info = platform_get_drvdata(pdev);

	mutex_lock(&sec_therm_lock);
	if (g_ap_therm_info == info)
		g_ap_therm_info = NULL;
	sec_therm_single_inst[pdev_id->driver_data] = false;
	mutex_unlock(&sec_therm_lock);
	hwmon_device_unregister(info->hwmon_dev);
	sysfs_remove_group(&info->dev->kobj, &sec_therm_attr_group);
	device_unregister(info->dev);
	platform_set_drvdata(pdev, NULL);
	return 0;
}

'''+s[b:]
assert "qpnp_vadc" not in s
(root/"drivers/hwmon/sec_thermistor.c").write_text(s)
p=root/"drivers/hwmon/Makefile"
assert "sec_thermistor.o" not in p.read_text()
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += sec_thermistor.o\n")
# Verify the native TSENS split against the original physical offsets.
a=(old/"drivers/thermal/msm-tsens.c").read_text()
b=(root/"drivers/thermal/tsens2xxx.c").read_text()
pairs=[("TSENS_TM_INT_EN","TSENS_TM_INT_EN"),("TSENS_TM_UPPER_LOWER_INT_STATUS","TSENS_TM_UPPER_LOWER_INT_STATUS"),("TSENS_TM_UPPER_LOWER_INT_CLEAR","TSENS_TM_UPPER_LOWER_INT_CLEAR"),("TSENS_TM_UPPER_LOWER_INT_MASK","TSENS_TM_UPPER_LOWER_INT_MASK"),("TSENS_TM_CRITICAL_INT_STATUS","TSENS_TM_CRITICAL_INT_STATUS"),("TSENS_TM_CRITICAL_INT_CLEAR","TSENS_TM_CRITICAL_INT_CLEAR"),("TSENS_TM_CRITICAL_INT_MASK","TSENS_TM_CRITICAL_INT_MASK"),("TSENS_TM_UPPER_LOWER_THRESHOLD","TSENS_TM_SN_UPPER_LOWER_THRESHOLD"),("TSENS_TM_SN_CRITICAL_THRESHOLD","TSENS_TM_SN_CRITICAL_THRESHOLD"),("TSENS_TM_TRDY","TSENS_TM_TRDY")]
def offset(text,key):
    m=re.search(r"^#define\s+"+key+r"\(n\)\s+\(\(n\)\s*\+\s*(0x[0-9a-fA-F]+)\)",text,re.M)
    assert m,key
    return int(m[1],16)
rows=["legacy_register\tnative_register\tlegacy_offset\tnative_offset"]
for x,y in pairs:
    u,v=offset(a,x),offset(b,y)
    assert u==0x1000+v,(x,u,v)
    rows.append(f"{x}\t{y}\t{u:#x}\t{v:#x}")
(dest/"m14d1-tsens-register-offsets.tsv").write_text("\n".join(rows)+"\n")
print("M14d1 AP/WiFi raw IIO thermistor port; 10 TSENS register offsets validated")
PY
# M14d2a: native TSENS binding. Do not report invalid samples as valid
# on this board. Existing hardware watchdog/reset behavior is not removed.
python3 - "$donor" "$dest" <<'PY'
from pathlib import Path
import sys
root,dest=map(Path,sys.argv[1:])
p=root/"drivers/thermal/tsens2xxx.c"
s=p.read_text()
if "#include <linux/of.h>" not in s:
    a="#include <linux/kernel.h>"
    if a not in s:
        a="#include <linux/module.h>"
    if a not in s:
        a="#include <linux/interrupt.h>"
    assert s.count(a)==1,(p,a)
    s=s.replace(a,a+"\n#include <linux/of.h>")
a="\tif (last_temp == last_temp2)\n"
assert s.count(a)==1
s=s.replace(a,'''	/* On gts4l, three samples without a hardware validity flag
	 * are not valid data, even when two numerical codes agree. */
	if (of_property_read_bool(tmdev->pdev->dev.of_node,
				 "samsung,gts4l-strict-valid"))
		return -ENODATA;

'''+a)
a="if (IS_ERR(tm->sensor[i].tzd))"
assert s.count(a)==2
s=s.replace(a,"if (IS_ERR_OR_NULL(tm->sensor[i].tzd))")
p.write_text(s)
# A required hardware sensor that does not register must not silently
# turn into a successful probe. Check the audited original sensor IDs.
p=root/"drivers/thermal/msm-tsens.c"
s=p.read_text()
a="\tint i = 0, sensor_missing = 0;\n"
assert s.count(a)==1
s=s.replace(a,a+'''	bool strict = of_property_read_bool(tmdev->pdev->dev.of_node,
					   "samsung,gts4l-strict-valid");
	u32 required[TSENS_MAX_SENSORS];
	unsigned int n, j, mask = 0;

	if (strict) {
		int count = of_property_count_u32_elems(tmdev->pdev->dev.of_node,
						      "qcom,sensor-id");

		if (count <= 0 || count > TSENS_MAX_SENSORS)
			return -EINVAL;
		n = count;
		if (of_property_read_u32_array(tmdev->pdev->dev.of_node,
					       "qcom,sensor-id", required, n))
			return -EINVAL;
		for (j = 0; j < n; j++) {
			if (required[j] >= TSENS_MAX_SENSORS ||
			    (mask & BIT(required[j])))
				return -EINVAL;
			mask |= BIT(required[j]);
			if (!tmdev->ops->sensor_en(tmdev, required[j]))
				return -ENODEV;
		}
	}
''')
a="\t\tif (tmdev->ops->sensor_en(tmdev, i)) {"
assert s.count(a)==1
s=s.replace(a,'''		if (strict && !(mask & BIT(i)))
			continue;
'''+a)
a="\t\t\tif (IS_ERR(tmdev->sensor[i].tzd)) {\n"
assert s.count(a)==1
s=s.replace(a,a+'''				if (strict)
					return PTR_ERR(tmdev->sensor[i].tzd);
''')
p.write_text(s)
print("M14d2a strict TSENS validity and required-sensor registration checks; null IRQ zone guard")
PY
# M14d2b1: native CPU device hotplug with the original Samsung sensor
# associations and thresholds. Separate aggregate and per-core reasons;
# only restore CPUs this driver actually offlined, never touch CPU0.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/msm_thermal.c").read_text()
for key in ("qcom,limits-info","qcom,temperature-sensor","qcom,hotplug-mitigation-enable","qcom,core-limit-temp","qcom,core-temp-hysteresis","qcom,hotplug-temp","qcom,hotplug-temp-hysteresis","device_offline(cpu_dev)","device_online(cpu_dev)"):
    assert key in legacy,key
thermal=root/"drivers/thermal"
(thermal/"gts4l-core-thermal.c").write_text(r'''// SPDX-License-Identifier: GPL-2.0
/*
 * Samsung gts4l trial CPU thermal mitigation using native 4.14 APIs.
 * Original sensor selection and hotplug thresholds from msm_thermal.
 * Not a port of the voltage-vote or secure-reset mechanisms.
 */
#include <linux/bitops.h>
#include <linux/cpu.h>
#include <linux/device.h>
#include <linux/err.h>
#include <linux/jiffies.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/thermal.h>
#include <linux/workqueue.h>

#define GTS4L_CPUS 8

struct gts4l_core_thermal {
	struct device *dev;
	struct delayed_work work;
	unsigned long allowed, aggregate, emergency, owned;
	unsigned int poll_ms;
	int core_high, core_low, cpu_high, cpu_low;
	char primary[THERMAL_NAME_LENGTH];
	char sensor[GTS4L_CPUS][THERMAL_NAME_LENGTH];
};

static int gts4l_read_temp(const char *name, int *temp)
{
	struct thermal_zone_device *zone;

	/* TSENS is built in and its driver suppresses runtime unbinding. */
	zone = thermal_zone_get_zone_by_name(name);
	if (IS_ERR(zone))
		return PTR_ERR(zone);
	return thermal_zone_get_temp(zone, temp);
}

/* Called with device hotplug lock held. Only successful transitions
 * acquire ownership. Do not bring a previously offline CPU online. */
static void gts4l_apply(struct gts4l_core_thermal *t, bool complete)
{
	unsigned long want = (t->aggregate | t->emergency) & t->allowed;
	int cpu, rc;
	struct device *dev;

	for (cpu = GTS4L_CPUS - 1; cpu > 0; cpu--) {
		if (!(want & BIT(cpu)) || !cpu_online(cpu))
			continue;
		dev = get_cpu_device(cpu);
		if (!dev || !cpu_is_hotpluggable(cpu))
			continue;
		rc = device_offline(dev);
		if (!rc && !cpu_online(cpu))
			t->owned |= BIT(cpu);
		else if (rc < 0)
			dev_warn_ratelimited(t->dev, "CPU%d thermal offline: %d\n", cpu, rc);
	}
	/* Missing or invalid temperature never authorizes recovery. */
	if (!complete)
		return;
	for (cpu = 1; cpu < GTS4L_CPUS; cpu++) {
		if (!(t->owned & BIT(cpu)) || (want & BIT(cpu)))
			continue;
		if (cpu_online(cpu)) {
			t->owned &= ~BIT(cpu);
			continue;
		}
		dev = get_cpu_device(cpu);
		if (!dev || !cpu_is_hotpluggable(cpu))
			continue;
		rc = device_online(dev);
		if (rc >= 0 && cpu_online(cpu))
			t->owned &= ~BIT(cpu);
		else if (rc < 0)
			dev_warn_ratelimited(t->dev, "CPU%d thermal online: %d\n", cpu, rc);
		/* At most one recovery attempt per interval. */
		break;
	}
}

static void gts4l_core_work(struct work_struct *work)
{
	struct gts4l_core_thermal *t = container_of(to_delayed_work(work),
					struct gts4l_core_thermal, work);
	int cpu, temp, primary = 0;
	bool primary_ok, complete = true;

	primary_ok = !gts4l_read_temp(t->primary, &primary);
	if (!primary_ok)
		complete = false;
	for (cpu = 1; cpu < GTS4L_CPUS; cpu++) {
		if (!(t->allowed & BIT(cpu)))
			continue;
		if (gts4l_read_temp(t->sensor[cpu], &temp)) {
			complete = false;
			continue;
		}
		if (temp >= t->cpu_high)
			t->emergency |= BIT(cpu);
		else if (temp <= t->cpu_low)
			t->emergency &= ~BIT(cpu);
	}

	lock_device_hotplug();
	if (primary_ok && primary >= t->core_high) {
		/* Original progressive high-to-low core mitigation, one
		 * additional core per interval. Skip already offline CPUs. */
		for (cpu = GTS4L_CPUS - 1; cpu > 0; cpu--) {
			if (!(t->allowed & BIT(cpu)) ||
			    ((t->aggregate | t->emergency) & BIT(cpu)) ||
			    !cpu_online(cpu) || !cpu_is_hotpluggable(cpu))
				continue;
			t->aggregate |= BIT(cpu);
			break;
		}
	} else if (complete && primary <= t->core_low) {
		for (cpu = 1; cpu < GTS4L_CPUS; cpu++)
			if (t->aggregate & BIT(cpu)) {
				t->aggregate &= ~BIT(cpu);
				break;
			}
	}
	gts4l_apply(t, complete);
	unlock_device_hotplug();
	if (!complete)
		dev_warn_ratelimited(t->dev, "thermal sample incomplete; CPU recovery blocked\n");
	queue_delayed_work(system_freezable_wq, &t->work,
			   msecs_to_jiffies(t->poll_ms));
}

static int gts4l_core_probe(struct platform_device *pdev)
{
	struct device_node *np = pdev->dev.of_node;
	struct gts4l_core_thermal *t;
	u32 id, high, hyst;
	int cpu;

	if (!of_property_read_bool(np, "samsung,gts4l-native-core-thermal"))
		return -ENODEV;
	if (num_possible_cpus() != GTS4L_CPUS)
		return -EINVAL;
	t = devm_kzalloc(&pdev->dev, sizeof(*t), GFP_KERNEL);
	if (!t)
		return -ENOMEM;
	t->dev = &pdev->dev;
	if (of_property_read_u32(np, "qcom,poll-ms", &t->poll_ms) ||
	    t->poll_ms != 100 ||
	    of_property_read_u32(np, "qcom,sensor-id", &id) || id != 1)
		return -EINVAL;
	snprintf(t->primary, sizeof(t->primary), "tsens_tz_sensor%u", id);
	if (of_property_read_u32(np, "qcom,core-limit-temp", &high) ||
	    of_property_read_u32(np, "qcom,core-temp-hysteresis", &hyst) ||
	    high != 70 || hyst != 10)
		return -EINVAL;
	t->core_high = high * 1000;
	t->core_low = (high - hyst) * 1000;
	if (of_property_read_u32(np, "qcom,hotplug-temp", &high) ||
	    of_property_read_u32(np, "qcom,hotplug-temp-hysteresis", &hyst) ||
	    high != 105 || hyst != 20 ||
	    !of_property_read_bool(np, "qcom,online-hotplug-core"))
		return -EINVAL;
	t->cpu_high = high * 1000;
	t->cpu_low = (high - hyst) * 1000;
	for_each_possible_cpu(cpu) {
		struct device_node *cn, *limits, *sensor;
		const char *name;
		int rc;

		if (cpu >= GTS4L_CPUS)
			return -EINVAL;
		cn = of_get_cpu_node(cpu, NULL);
		if (!cn)
			return -EINVAL;
		limits = of_parse_phandle(cn, "qcom,limits-info", 0);
		of_node_put(cn);
		if (!limits)
			return -EINVAL;
		if (!of_property_read_bool(limits, "qcom,hotplug-mitigation-enable") ||
		    of_property_read_bool(limits, "qcom,boot-frequency-mitigate") ||
		    of_property_read_bool(limits, "qcom,emergency-frequency-mitigate")) {
			of_node_put(limits);
			return -EINVAL;
		}
		sensor = of_parse_phandle(limits, "qcom,temperature-sensor", 0);
		of_node_put(limits);
		if (!sensor)
			return -EINVAL;
		rc = of_property_read_string(sensor, "qcom,sensor-name", &name);
		if (!rc && strlcpy(t->sensor[cpu], name, sizeof(t->sensor[cpu])) >= sizeof(t->sensor[cpu]))
			rc = -EINVAL;
		of_node_put(sensor);
		if (rc)
			return rc;
		/* Deliberately preserve the boot CPU. Critical shutdown remains
		 * active on its TSENS zone. */
		if (cpu)
			t->allowed |= BIT(cpu);
	}
	if (t->allowed != 0xfe)
		return -EINVAL;
	platform_set_drvdata(pdev, t);
	INIT_DELAYED_WORK(&t->work, gts4l_core_work);
	queue_delayed_work(system_freezable_wq, &t->work,
			   msecs_to_jiffies(t->poll_ms));
	return 0;
}

static int gts4l_core_remove(struct platform_device *pdev)
{
	struct gts4l_core_thermal *t = platform_get_drvdata(pdev);

	cancel_delayed_work_sync(&t->work);
	/* Do not re-online cores with unknown temperature on removal. */
	return 0;
}

static const struct of_device_id gts4l_core_match[] = {
	{ .compatible = "qcom,msm-thermal" },
	{ }
};
static struct platform_driver gts4l_core_driver = {
	.probe = gts4l_core_probe,
	.remove = gts4l_core_remove,
	.driver = {
		.name = "gts4l-core-thermal",
		.of_match_table = gts4l_core_match,
		.suppress_bind_attrs = true,
	},
};
module_platform_driver(gts4l_core_driver);
MODULE_LICENSE("GPL v2");
''')
p=thermal/"Makefile"
assert "gts4l-core-thermal.o" not in p.read_text()
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-core-thermal.o\n")
print("M14d2b1 Samsung CPU hotplug thresholds and native device hotplug policy generated")
PY
# M14d2b2a: verify exact legacy cold restriction semantics against the
# native provider APIs. Keep votes and secure firmware invocation disabled
# until provider availability and safe arbitration are established.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/msm_thermal.c").read_text()
rpm=(root/"drivers/regulator/rpm-smd-regulator.c").read_text()
cpr=(root/"drivers/regulator/cpr3-regulator.c").read_text()
scm=(root/"drivers/soc/qcom/scm.c").read_text()
hdr=(root/"include/soc/qcom/scm.h").read_text()
cpu=(root/"drivers/cpufreq/cpufreq.c").read_text()
checks=[
 ("legacy cold enable",legacy,"temp <=  msm_thermal_info.vdd_rstr_temp_degC"),
 ("legacy warm release",legacy,"temp > msm_thermal_info.vdd_rstr_temp_hyst_degC"),
 ("legacy voltage vote",legacy,"regulator_set_voltage(r->reg, r->levels[level],"),
 ("legacy voltage release",legacy,"regulator_set_voltage(r->reg, r->min_level,"),
 ("legacy CPU floor",legacy,"update_cpu_min_freq_all(r, r->levels[level])"),
 ("legacy secure command",legacy,"#define THERM_SECURE_BITE_CMD 8"),
 ("legacy secure guard",legacy,"if (!scm_is_secure_device())"),
 ("native RPM floor level",rpm,'if (of_property_read_bool(node, "qcom,use-voltage-floor-level"))'),
 ("native RPM floor index",rpm,"reg->voltage_index = RPM_REGULATOR_PARAM_FLOOR_LEVEL;"),
 ("native CPR corner",cpr,"corner -= CPR3_CORNER_OFFSET;"),
 ("native SCM availability",scm,"int scm_is_call_available(u32 svc_id, u32 cmd_id)"),
 ("native SCM secure guard",scm,"bool scm_is_secure_device(void)"),
 ("native SCM atomic",scm,"int scm_call2_atomic(u32 fn_id, struct scm_desc *desc)"),
 ("native CPU policy notifier",cpu,"CPUFREQ_ADJUST, new_policy"),
 ("native CPU policy verification",cpu,"ret = cpufreq_driver->verify(new_policy);"),
]
for label,src,needle in checks:
    assert needle in src,(label,needle)
assert re.search(r"#define\s+SCM_SVC_BOOT\s+0x1\b",hdr)
(dest/"m14d2b2a-native-api-audit.tsv").write_text("check\tstatus\n"+"\n".join(label+"\tverified source" for label,_,_ in checks)+"\n")
# Pure policy function, shared between kernel source and host test.
# Values are millidegrees C. Unknown data can never release an existing
# vote or authorize a normal-temperature assumption at startup.
thermal=root/"drivers/thermal"
(thermal/"gts4l-cold-policy.h").write_text(r'''/* SPDX-License-Identifier: GPL-2.0 */
#ifndef GTS4L_COLD_POLICY_H
#define GTS4L_COLD_POLICY_H
enum gts4l_cold_state {
	GTS4L_COLD_UNKNOWN,
	GTS4L_COLD_OFF,
	GTS4L_COLD_ON
};
static inline enum gts4l_cold_state gts4l_cold_next(
	enum gts4l_cold_state prev, unsigned int count,
	unsigned int valid, int lowest)
{
	if (valid && lowest <= 5000)
		return GTS4L_COLD_ON;
	if (count && valid == count && lowest > 10000)
		return GTS4L_COLD_OFF;
	return prev;
}
#endif
''')
test=dest/"m14d2b2a-cold-policy-test.c"
test.write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-cold-policy.h"
int main(void)
{
	assert(gts4l_cold_next(GTS4L_COLD_UNKNOWN,20,0,0)==GTS4L_COLD_UNKNOWN);
	assert(gts4l_cold_next(GTS4L_COLD_UNKNOWN,20,19,20000)==GTS4L_COLD_UNKNOWN);
	assert(gts4l_cold_next(GTS4L_COLD_UNKNOWN,20,20,10001)==GTS4L_COLD_OFF);
	assert(gts4l_cold_next(GTS4L_COLD_UNKNOWN,20,1,5000)==GTS4L_COLD_ON);
	assert(gts4l_cold_next(GTS4L_COLD_OFF,20,20,5001)==GTS4L_COLD_OFF);
	assert(gts4l_cold_next(GTS4L_COLD_OFF,20,20,5000)==GTS4L_COLD_ON);
	assert(gts4l_cold_next(GTS4L_COLD_ON,20,20,10000)==GTS4L_COLD_ON);
	assert(gts4l_cold_next(GTS4L_COLD_ON,20,19,20000)==GTS4L_COLD_ON);
	assert(gts4l_cold_next(GTS4L_COLD_ON,20,20,10001)==GTS4L_COLD_OFF);
	assert(gts4l_cold_next(GTS4L_COLD_ON,20,0,0)==GTS4L_COLD_ON);
	assert(gts4l_cold_next(GTS4L_COLD_OFF,20,1,-1000)==GTS4L_COLD_ON);
	puts("M14d2b2a cold policy: 11/11 host boundary and fault cases passed");
	return 0;
}
''')
print("M14d2b2a native RPM/CPR/SCM/cpufreq source interfaces audited; no votes enabled")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d2b2a-cold-policy-test.c" -o "$dest/m14d2b2a-cold-policy-test"
"$dest/m14d2b2a-cold-policy-test" | tee "$dest/m14d2b2a-cold-policy-test.log"
# M14d2b2b: separate cold-policy controller, so missing regulators do not
# prevent the existing high-temperature CPU mitigation driver from binding.
python3 - "$donor" "$dest" <<'PY'
from pathlib import Path
import sys
root,dest=map(Path,sys.argv[1:])
core=(root/"drivers/regulator/core.c").read_text()
assert "if (*min_uV < rdev->constraints->min_uV)\n\t\t*min_uV = rdev->constraints->min_uV;" in core
assert "ret = regulator_check_consumers(rdev, &min_uV, &max_uV);" in core
thermal=root/"drivers/thermal"
p=thermal/"gts4l-cold-policy.h"
s=p.read_text()
a="#endif\n"
assert s.count(a)==1
s=s.replace(a,r'''/* Never raise an existing maximum, including a hot thermal cap. */
static inline unsigned int gts4l_cold_floor(unsigned int current_min,
	unsigned int current_max, unsigned int requested)
{
	unsigned int floor = requested < current_max ? requested : current_max;

	return floor > current_min ? floor : current_min;
}
'''+a)
p.write_text(s)
(thermal/"gts4l-cold-thermal.c").write_text(r'''// SPDX-License-Identifier: GPL-2.0
/*
 * Galaxy Tab S4 cold-temperature restriction trial.
 * The regulator API values below are RPM level and CPR corner IDs,
 * not literal voltages. No exclusive regulator or enable votes.
 */
#include <linux/cpu.h>
#include <linux/cpufreq.h>
#include <linux/device.h>
#include <linux/err.h>
#include <linux/jiffies.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/regulator/consumer.h>
#include <linux/thermal.h>
#include <linux/workqueue.h>
#include "gts4l-cold-policy.h"

#define GTS4L_TSENS_COUNT 20
#define GTS4L_COLD_DIG 256
#define GTS4L_COLD_GFX 5
#define GTS4L_COLD_CPU 1248000

struct gts4l_cold_thermal {
	struct device *dev;
	struct delayed_work work;
	struct notifier_block freq_nb;
	struct regulator *dig, *gfx;
	const char *sensor[GTS4L_TSENS_COUNT];
	enum gts4l_cold_state state;
	bool dig_applied, gfx_applied, floor_on;
	bool policy_refresh_pending;
	unsigned int poll_ms;
};

/* Run after other existing policy adjusters. Never increase policy->max.
 * The cpufreq driver subsequently verifies the resulting range. */
static int gts4l_cold_adjust(struct notifier_block *nb,
			    unsigned long event, void *data)
{
	struct gts4l_cold_thermal *t = container_of(nb,
				struct gts4l_cold_thermal, freq_nb);
	struct cpufreq_policy *policy = data;

	if (event == CPUFREQ_ADJUST && READ_ONCE(t->floor_on))
		policy->min = gts4l_cold_floor(policy->min, policy->max,
					      GTS4L_COLD_CPU);
	return NOTIFY_OK;
}

/* One update per online policy, not per CPU. A later CPU online or
 * userspace policy update also runs the notifier. */
static bool gts4l_cold_refresh_policies(void)
{
	cpumask_t done;
	struct cpufreq_policy *policy;
	int cpu;
	bool complete = true;

	cpumask_clear(&done);
	get_online_cpus();
	for_each_online_cpu(cpu) {
		if (cpumask_test_cpu(cpu, &done))
			continue;
		policy = cpufreq_cpu_get(cpu);
		if (!policy) {
			complete = false;
			continue;
		}
		cpumask_or(&done, &done, policy->related_cpus);
		cpufreq_cpu_put(policy);
		cpufreq_update_policy(cpu);
	}
	put_online_cpus();
	return complete;
}

static void gts4l_cold_set_floor(struct gts4l_cold_thermal *t, bool on)
{
	if (READ_ONCE(t->floor_on) != on) {
		WRITE_ONCE(t->floor_on, on);
		t->policy_refresh_pending = true;
	}
	if (t->policy_refresh_pending)
		t->policy_refresh_pending = !gts4l_cold_refresh_policies();
}

static void gts4l_cold_votes(struct gts4l_cold_thermal *t)
{
	int rc;

	if (t->state == GTS4L_COLD_ON) {
		if (!t->dig_applied) {
			rc = regulator_set_voltage(t->dig, GTS4L_COLD_DIG, INT_MAX);
			if (!rc)
				t->dig_applied = true;
			else
				dev_err_ratelimited(t->dev, "cold DIG vote: %d\n", rc);
		}
		if (!t->gfx_applied) {
			rc = regulator_set_voltage(t->gfx, GTS4L_COLD_GFX, INT_MAX);
			if (!rc)
				t->gfx_applied = true;
			else
				dev_err_ratelimited(t->dev, "cold GFX vote: %d\n", rc);
		}
		/* Keep successful votes on partial failure, retry failures.
		 * Do not request higher CPU frequency until both votes succeed. */
		gts4l_cold_set_floor(t, t->dig_applied && t->gfx_applied);
	} else if (t->state == GTS4L_COLD_OFF) {
		gts4l_cold_set_floor(t, false);
		if (t->policy_refresh_pending)
			return;
		if (t->dig_applied) {
			/* Original release request; regulator core clamps to 16. */
			rc = regulator_set_voltage(t->dig, 0, INT_MAX);
			if (!rc)
				t->dig_applied = false;
			else
				dev_err_ratelimited(t->dev, "cold DIG release: %d\n", rc);
		}
		if (t->gfx_applied) {
			rc = regulator_set_voltage(t->gfx, 1, INT_MAX);
			if (!rc)
				t->gfx_applied = false;
			else
				dev_err_ratelimited(t->dev, "cold GFX release: %d\n", rc);
		}
	}
}

static void gts4l_cold_work(struct work_struct *work)
{
	struct gts4l_cold_thermal *t = container_of(to_delayed_work(work),
					struct gts4l_cold_thermal, work);
	unsigned int i, valid = 0;
	int lowest = INT_MAX, temp;
	enum gts4l_cold_state next;

	for (i = 0; i < GTS4L_TSENS_COUNT; i++) {
		struct thermal_zone_device *zone;

		/* Built-in TSENS driver suppresses runtime unbinding. */
		zone = thermal_zone_get_zone_by_name(t->sensor[i]);
		if (IS_ERR(zone) || thermal_zone_get_temp(zone, &temp))
			continue;
		lowest = min(lowest, temp);
		valid++;
	}
	next = gts4l_cold_next(t->state, GTS4L_TSENS_COUNT, valid, lowest);
	if (next != t->state) {
		dev_info(t->dev, "cold state %d -> %d; valid=%u lowest=%d\n",
			 t->state, next, valid, lowest);
		t->state = next;
	}
	if (valid != GTS4L_TSENS_COUNT)
		dev_warn_ratelimited(t->dev, "cold policy incomplete: %u/20\n", valid);
	gts4l_cold_votes(t);
	queue_delayed_work(system_freezable_wq, &t->work,
			   msecs_to_jiffies(t->poll_ms));
}

static int gts4l_cold_probe(struct platform_device *pdev)
{
	struct device_node *np = pdev->dev.of_node;
	struct gts4l_cold_thermal *t;
	unsigned int i, j;
	u32 v;
	int rc;

	t = devm_kzalloc(&pdev->dev, sizeof(*t), GFP_KERNEL);
	if (!t)
		return -ENOMEM;
	t->dev = &pdev->dev;
	if (of_property_read_u32(np, "polling-delay", &t->poll_ms) ||
	    t->poll_ms != 100 ||
	    of_property_read_u32(np, "samsung,cold-enable-millicelsius", &v) ||
	    v != 5000 ||
	    of_property_read_u32(np, "samsung,cold-release-millicelsius", &v) ||
	    v != 10000 ||
	    of_property_read_u32(np, "samsung,dig-floor-level", &v) ||
	    v != GTS4L_COLD_DIG ||
	    of_property_read_u32(np, "samsung,gfx-corner", &v) ||
	    v != GTS4L_COLD_GFX ||
	    of_property_read_u32(np, "samsung,cpu-floor-khz", &v) ||
	    v != GTS4L_COLD_CPU ||
	    of_property_count_strings(np, "samsung,thermal-zone-names") != GTS4L_TSENS_COUNT)
		return -EINVAL;
	for (i = 0; i < GTS4L_TSENS_COUNT; i++) {
		rc = of_property_read_string_index(np, "samsung,thermal-zone-names",
						  i, &t->sensor[i]);
		if (rc)
			return rc;
		for (j = 0; j < i; j++)
			if (!strcmp(t->sensor[i], t->sensor[j]))
				return -EINVAL;
	}
	/* Optional API avoids silently substituting a dummy regulator. */
	t->dig = devm_regulator_get_optional(&pdev->dev, "vdd-dig");
	if (IS_ERR(t->dig))
		return PTR_ERR(t->dig);
	t->gfx = devm_regulator_get_optional(&pdev->dev, "vdd-gfx");
	if (IS_ERR(t->gfx))
		return PTR_ERR(t->gfx);
	t->freq_nb.notifier_call = gts4l_cold_adjust;
	t->freq_nb.priority = INT_MIN;
	rc = cpufreq_register_notifier(&t->freq_nb, CPUFREQ_POLICY_NOTIFIER);
	if (rc)
		return rc;
	platform_set_drvdata(pdev, t);
	t->state = GTS4L_COLD_UNKNOWN;
	INIT_DELAYED_WORK(&t->work, gts4l_cold_work);
	queue_delayed_work(system_freezable_wq, &t->work,
			   msecs_to_jiffies(t->poll_ms));
	return 0;
}

/* Built-in board-specific driver; no userspace bind/unbind. */
static int gts4l_cold_remove(struct platform_device *pdev)
{
	struct gts4l_cold_thermal *t = platform_get_drvdata(pdev);

	cancel_delayed_work_sync(&t->work);
	WRITE_ONCE(t->floor_on, false);
	cpufreq_unregister_notifier(&t->freq_nb, CPUFREQ_POLICY_NOTIFIER);
	gts4l_cold_refresh_policies();
	return 0;
}

static const struct of_device_id gts4l_cold_match[] = {
	{ .compatible = "samsung,gts4l-cold-thermal" },
	{ }
};
static struct platform_driver gts4l_cold_driver = {
	.probe = gts4l_cold_probe,
	.remove = gts4l_cold_remove,
	.driver = {
		.name = "gts4l-cold-thermal",
		.of_match_table = gts4l_cold_match,
		.suppress_bind_attrs = true,
	},
};
module_platform_driver(gts4l_cold_driver);
MODULE_LICENSE("GPL v2");
''')
p=thermal/"Makefile"
assert "gts4l-cold-thermal.o" not in p.read_text()
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-cold-thermal.o\n")
(dest/"m14d2b2b-floor-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-cold-policy.h"
int main(void)
{
	assert(gts4l_cold_floor(300000,2000000,1248000)==1248000);
	assert(gts4l_cold_floor(300000,1000000,1248000)==1000000);
	assert(gts4l_cold_floor(1500000,2000000,1248000)==1500000);
	assert(gts4l_cold_floor(300000,1248000,1248000)==1248000);
	assert(gts4l_cold_floor(300000,300000,1248000)==300000);
	puts("M14d2b2b CPU floor: 5/5 host cases passed");
	return 0;
}
''')
print("M14d2b2b regulator release clamping verified; native cold voltage and CPU floor trial generated")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d2b2b-floor-test.c" -o "$dest/m14d2b2b-floor-test"
"$dest/m14d2b2b-floor-test" | tee "$dest/m14d2b2b-floor-test.log"
# M14d2c1: preserve native critical shutdown even if secure reset is
# unavailable or returns. Only audited board zones and freshly confirmed
# critical temperatures can enter the Samsung SCM reset path.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/msm_thermal.c").read_text()
lmh=(old/"drivers/thermal/msm_lmh_dcvs.c").read_text()
for k,v in {"MSM_LIMITS_HIGH_THRESHOLD_VAL":85000,"MSM_LIMITS_ARM_THRESHOLD_VAL":65000,"MSM_LIMITS_LOW_THRESHOLD_OFFSET":500,"MSM_LIMITS_POLLING_DELAY_MS":10,"MSM_LIMITS_CLUSTER_0_REQ":0x179c1b04,"MSM_LIMITS_CLUSTER_1_REQ":0x179c3b04,"MSM_LIMITS_CLUSTER_0_INT_CLR":0x179ce808,"MSM_LIMITS_CLUSTER_1_INT_CLR":0x179cc808}.items():
    m=re.search(r"^#define\s+"+k+r"\s+(\w+)",lmh,re.M)
    assert m and int(m[1],0)==v,(k,v)
assert "#define THERM_SECURE_BITE_CMD 8" in legacy
assert "if (!scm_is_secure_device())" in legacy
p=root/"drivers/thermal/thermal_core.c"
s=p.read_text()
a="#include <linux/of.h>"
assert s.count(a)==1
s=s.replace(a,a+"\n#if defined(CONFIG_SEC_GTS4LWIFI_PROJECT) && defined(CONFIG_QCOM_SCM)\n#include <soc/qcom/scm.h>\n#endif")
a="static void handle_critical_trips(struct thermal_zone_device *tz,"
assert s.count(a)==1
s=s.replace(a,r'''/* Only used after the native emergency poweroff has been scheduled.
 * Secure firmware command 1:8 is from the original Samsung kernel.
 * A returned call is never considered proof of a thermal reset. */
static void gts4l_try_secure_thermal_reset(struct thermal_zone_device *tz,
					   int trip_temp)
{
#if defined(CONFIG_SEC_GTS4LWIFI_PROJECT) && defined(CONFIG_QCOM_SCM)
	struct device_node *np;
	struct scm_desc desc = {0};
	int i, count, temp, rc;
	const char *name;
	bool matched = false;

	if (trip_temp != 115000)
		return;
	np = of_find_node_by_path("/thermal-zones");
	if (!np)
		return;
	if (!of_property_read_bool(np, "samsung,gts4l-secure-reset-trial"))
		goto put;
	count = of_property_count_strings(np, "samsung,secure-reset-zone-names");
	if (count != 20)
		goto put;
	for (i = 0; i < count; i++)
		if (!of_property_read_string_index(np,
				"samsung,secure-reset-zone-names", i, &name) &&
		    !strcmp(tz->type, name)) {
			matched = true;
			break;
		}
put:
	of_node_put(np);
	if (!matched)
		return;
	/* Do not invoke secure reset on stale cached temperatures. */
	if (thermal_zone_get_temp(tz, &temp) || temp < trip_temp)
		return;
	if (!is_scm_armv8() || !scm_is_secure_device() ||
	    scm_is_call_available(SCM_SVC_BOOT, 8) <= 0) {
		dev_emerg(&tz->device, "secure thermal reset unavailable; native shutdown retained\n");
		return;
	}
	desc.args[0] = 0;
	desc.arginfo = SCM_ARGS(1);
	dev_emerg(&tz->device, "confirmed thermal limit; requesting original secure reset\n");
	rc = scm_call2_atomic(SCM_SIP_FNID(SCM_SVC_BOOT, 8), &desc);
	dev_emerg(&tz->device, "secure thermal reset returned %d; native shutdown retained\n", rc);
#endif
}

'''+a)
a="\t\t\tthermal_emergency_poweroff();\n\t\t\torderly_poweroff(true);"
assert s.count(a)==1
s=s.replace(a,"\t\t\tthermal_emergency_poweroff();\n\t\t\tgts4l_try_secure_thermal_reset(tz, trip_temp);\n\t\t\torderly_poweroff(true);")
p.write_text(s)
# Identify native matching drivers without assuming donor filenames.
rows=[]
for path in sorted((root/"drivers").rglob("*.c")):
    if not any(x in path.parts for x in ("thermal","clk","cpufreq","soc")):
        continue
    for i,line in enumerate(path.read_text(errors="replace").splitlines(),1):
        if any(k in line for k in ("qcom,msm-hw-limits","qcom,legacy-lmh-enable","MSM_LIMITS_CLUSTER_0_REQ","179ce800","179CE800","SCM_SVC_LMH")):
            rows.append(f"{path.relative_to(root)}:{i}: {line.strip()}")
(dest/"m14d2c1-native-lmh-inventory.txt").write_text("\n".join(rows)+"\n")
print("M14d2c1 original LMH constants verified; guarded SCM reset trial generated; LMH writes unchanged")
PY
# M14d2c2a: exact legacy LMH protocol and non-writing observer.
# Do not claim hardware protection until the secure firmware programming
# and IRQ ownership path can be validated together.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
src=(old/"drivers/thermal/msm_lmh_dcvs.c").read_text()
for k,v in {"MSM_LIMITS_DCVSH":0x10,"MSM_LIMITS_NODE_DCVS":0x44435653,"MSM_LIMITS_SUB_FN_THERMAL":0x54484d4c,"MSM_LIMITS_ALGO_MODE_ENABLE":0x454e424c,"MSM_LIMITS_HI_THRESHOLD":0x48494748,"MSM_LIMITS_LOW_THRESHOLD":0x4c4f5700,"MSM_LIMITS_ARM_THRESHOLD":0x41524d00,"MSM_LIMITS_CLUSTER_0":0x6370302d,"MSM_LIMITS_CLUSTER_1":0x6370312d}.items():
    m=re.search(r"^#define\s+"+k+r"\s+(\w+)",src,re.M)
    assert m and int(m[1],0)==v,(k,v)
assert "_max = (_val) & 0x3FF;" in src and "_max *= 19200;" in src
for needle in ("payload[0] = fn;","payload[1] = 0;","payload[2] = setting;","payload[3] = enable_val1 ? 2 : 1;","payload[4] = val;","payload[5] = val1;"):
    assert needle in src,needle
assert "of_platform_populate(pdev->dev.of_node, NULL, NULL, &pdev->dev);" in (root/"drivers/clk/qcom/clk-cpu-osm-legacy.c").read_text()
thermal=root/"drivers/thermal"
(thermal/"gts4l-lmh-protocol.h").write_text(r'''/* SPDX-License-Identifier: GPL-2.0 */
#ifndef GTS4L_LMH_PROTOCOL_H
#define GTS4L_LMH_PROTOCOL_H
#define GTS4L_LMH_THERMAL 0x54484d4cU
#define GTS4L_LMH_ENABLE  0x454e424cU
#define GTS4L_LMH_HIGH    0x48494748U
#define GTS4L_LMH_LOW     0x4c4f5700U
#define GTS4L_LMH_ARM     0x41524d00U
static inline unsigned int gts4l_lmh_decode(unsigned int raw)
{
	return (raw & 0x3ffU) * 19200U;
}
static inline unsigned int gts4l_lmh_payload(unsigned int *p,
	unsigned int algorithm, unsigned int setting, unsigned int value,
	unsigned int second, int two)
{
	p[0] = algorithm;
	p[1] = 0;
	p[2] = setting;
	p[3] = two ? 2 : 1;
	p[4] = value;
	p[5] = two ? second : 0;
	return two ? 6 : 5;
}
#endif
''')
(thermal/"gts4l-lmh-observer.c").write_text(r'''// SPDX-License-Identifier: GPL-2.0
/*
 * Samsung MSM8998 LMH observation trial. No firmware programming,
 * IRQ ownership, interrupt clears or scheduler frequency votes.
 * The OSM parent populates these original child devices.
 */
#include <linux/cpu.h>
#include <linux/device.h>
#include <linux/err.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/sysfs.h>
#include <soc/qcom/scm.h>
#include "gts4l-lmh-protocol.h"

struct gts4l_lmh {
	void __iomem *request;
	u32 cluster;
	int scm_available;
};

static ssize_t request_raw_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);

	return scnprintf(buf, PAGE_SIZE, "0x%08x\n",
			 readl_relaxed(lmh->request));
}
static DEVICE_ATTR_RO(request_raw);

static ssize_t requested_limit_khz_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);
	unsigned int khz = gts4l_lmh_decode(readl_relaxed(lmh->request));

	/* Zero is not a validated operating-frequency limit. */
	if (!khz)
		return -ENODATA;
	return scnprintf(buf, PAGE_SIZE, "%u\n", khz);
}
static DEVICE_ATTR_RO(requested_limit_khz);

static ssize_t scm_command_available_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);

	return scnprintf(buf, PAGE_SIZE, "%d\n", lmh->scm_available);
}
static DEVICE_ATTR_RO(scm_command_available);

static struct attribute *gts4l_lmh_attrs[] = {
	&dev_attr_request_raw.attr,
	&dev_attr_requested_limit_khz.attr,
	&dev_attr_scm_command_available.attr,
	NULL,
};
static const struct attribute_group gts4l_lmh_group = {
	.attrs = gts4l_lmh_attrs,
};

static int gts4l_lmh_probe(struct platform_device *pdev)
{
	struct device_node *np = pdev->dev.of_node;
	struct gts4l_lmh *lmh;
	u32 cluster, addr, high, arm, irq_clear;
	int cpu, count = 0;

	if (!of_property_read_bool(np, "samsung,gts4l-lmh-observe"))
		return -ENODEV;
	if (of_property_read_u32(np, "samsung,cluster", &cluster) ||
	    cluster > 1 ||
	    of_property_read_u32(np, "samsung,request-register", &addr) ||
	    addr != (cluster ? 0x179c3b04 : 0x179c1b04) ||
	    of_property_read_u32(np, "samsung,irq-clear-register", &irq_clear) ||
	    irq_clear != (cluster ? 0x179cc808 : 0x179ce808) ||
	    of_property_read_u32(np, "ss,high-thresh", &high) ||
	    high != 85000 ||
	    of_property_read_u32(np, "samsung,arm-threshold", &arm) ||
	    arm != 65000)
		return -EINVAL;
	for_each_possible_cpu(cpu) {
		struct device_node *cn = of_get_cpu_node(cpu, NULL);
		struct device_node *ref;

		if (!cn)
			return -EINVAL;
		ref = of_parse_phandle(cn, "qcom,lmh-dcvs", 0);
		of_node_put(cn);
		if (ref == np)
			count++;
		of_node_put(ref);
	}
	if (count != 4)
		return -EINVAL;
	lmh = devm_kzalloc(&pdev->dev, sizeof(*lmh), GFP_KERNEL);
	if (!lmh)
		return -ENOMEM;
	lmh->cluster = cluster;
	/* This register is within the OSM parent's region; do not claim
	 * the overlapping range as an independent exclusive resource. */
	lmh->request = devm_ioremap(&pdev->dev, addr, sizeof(u32));
	if (!lmh->request)
		return -ENOMEM;
	lmh->scm_available = is_scm_armv8() ?
		scm_is_call_available(SCM_SVC_LMH, 0x10) : -EOPNOTSUPP;
	platform_set_drvdata(pdev, lmh);
	dev_info(&pdev->dev, "LMH cluster %u observation only; SCM availability %d\n",
		 cluster, lmh->scm_available);
	return sysfs_create_group(&pdev->dev.kobj, &gts4l_lmh_group);
}

static int gts4l_lmh_remove(struct platform_device *pdev)
{
	sysfs_remove_group(&pdev->dev.kobj, &gts4l_lmh_group);
	return 0;
}

static const struct of_device_id gts4l_lmh_match[] = {
	{ .compatible = "samsung,gts4l-lmh-observer" },
	{ }
};
static struct platform_driver gts4l_lmh_driver = {
	.probe = gts4l_lmh_probe,
	.remove = gts4l_lmh_remove,
	.driver = {
		.name = "gts4l-lmh-observer",
		.of_match_table = gts4l_lmh_match,
	},
};
module_platform_driver(gts4l_lmh_driver);
MODULE_LICENSE("GPL v2");
''')
p=thermal/"Makefile"
assert "gts4l-lmh-observer.o" not in p.read_text()
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-lmh-observer.o\n")
(dest/"m14d2c2a-lmh-protocol-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-lmh-protocol.h"
int main(void)
{
	unsigned int p[6];
	assert(gts4l_lmh_decode(0)==0);
	assert(gts4l_lmh_decode(1)==19200);
	assert(gts4l_lmh_decode(0xfffffc41U)==1248000);
	assert(gts4l_lmh_decode(0x3ff)==19641600);
	assert(gts4l_lmh_payload(p,GTS4L_LMH_THERMAL,GTS4L_LMH_ENABLE,1,0,0)==5 && p[0]==0x54484d4c && p[1]==0 && p[2]==0x454e424c && p[3]==1 && p[4]==1);
	assert(gts4l_lmh_payload(p,GTS4L_LMH_THERMAL,GTS4L_LMH_HIGH,85000,0,0)==5 && p[2]==0x48494748 && p[4]==85000);
	assert(gts4l_lmh_payload(p,GTS4L_LMH_THERMAL,GTS4L_LMH_LOW,84500,0,0)==5 && p[2]==0x4c4f5700 && p[4]==84500);
	assert(gts4l_lmh_payload(p,GTS4L_LMH_THERMAL,GTS4L_LMH_ARM,65000,0,0)==5 && p[2]==0x41524d00 && p[4]==65000);
	assert(gts4l_lmh_payload(p,GTS4L_LMH_THERMAL,GTS4L_LMH_HIGH,85000,123,1)==6 && p[3]==2 && p[5]==123);
	puts("M14d2c2a LMH protocol: 9/9 host cases passed");
	return 0;
}
''')
print("M14d2c2a original LMH protocol verified; read-only observer generated")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d2c2a-lmh-protocol-test.c" -o "$dest/m14d2c2a-lmh-protocol-test"
"$dest/m14d2c2a-lmh-protocol-test" | tee "$dest/m14d2c2a-lmh-protocol-test.log"
# M14d2c2b: extend the existing observer with guarded original LMH
# threshold programming and IRQ-driven scheduler capacity reporting.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/msm_lmh_dcvs.c").read_text()
walt=(root/"kernel/sched/walt.c").read_text()
assert "sched_update_cpu_freq_min_max(&hw->core_map, 0, max_limit);" in legacy
assert "void sched_update_cpu_freq_min_max(const cpumask_t *cpus, u32 fmin, u32 fmax)" in walt
assert "writel_relaxed(0xFF, hw->int_clr_reg);" in legacy
assert "dmac_flush_range(payload, (void *)payload + payload_len);" in legacy
p=root/"drivers/thermal/gts4l-lmh-observer.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("#include <linux/io.h>","#include <linux/io.h>\n#include <linux/interrupt.h>\n#include <linux/jiffies.h>\n#include <linux/pm_opp.h>\n#include <linux/sched.h>\n#include <linux/slab.h>\n#include <linux/workqueue.h>\n#include <asm/cacheflush.h>")
edit("\tint scm_available;\n};",r'''	int scm_available;
	struct device *dev;
	void __iomem *irq_clear;
	cpumask_t cpus;
	struct delayed_work work;
	int irq;
	bool irq_claimed;
	bool stopping;
	unsigned long irq_masked;
	u32 last_cap;
	int programming_status;
};''')
a="static ssize_t request_raw_show("
edit(a,r'''/* Use the original SCM buffer contract and cache maintenance.
 * Firmware receives exactly five u32 words for these settings. */
static int gts4l_lmh_write(struct gts4l_lmh *lmh, u32 setting, u32 value)
{
	struct scm_desc desc = {0};
	u32 *payload;
	unsigned int words;
	int rc;

	payload = kcalloc(6, sizeof(*payload), GFP_KERNEL);
	if (!payload)
		return -ENOMEM;
	words = gts4l_lmh_payload(payload, GTS4L_LMH_THERMAL,
				  setting, value, 0, 0);
	desc.args[0] = SCM_BUFFER_PHYS(payload);
	desc.args[1] = words * sizeof(*payload);
	desc.args[2] = 0x44435653;
	desc.args[3] = lmh->cluster ? 0x6370312d : 0x6370302d;
	desc.args[4] = 0;
	desc.arginfo = SCM_ARGS(5, SCM_RO, SCM_VAL, SCM_VAL, SCM_VAL, SCM_VAL);
	dmac_flush_range(payload, (void *)payload + desc.args[1]);
	rc = scm_call2(SCM_SIP_FNID(SCM_SVC_LMH, 0x10), &desc);
	kfree(payload);
	return rc;
}

static int gts4l_lmh_program(struct gts4l_lmh *lmh)
{
	int rc;

	/* Original Samsung order: enable, high, low, arm.
	 * No attempt to disable protection on partial failure. */
	rc = gts4l_lmh_write(lmh, GTS4L_LMH_ENABLE, 1);
	if (!rc)
		rc = gts4l_lmh_write(lmh, GTS4L_LMH_HIGH, 85000);
	if (!rc)
		rc = gts4l_lmh_write(lmh, GTS4L_LMH_LOW, 84500);
	if (!rc)
		rc = gts4l_lmh_write(lmh, GTS4L_LMH_ARM, 65000);
	return rc;
}

/* 4.14 OPP lookups return references; release them on every success.
 * Unknown or zero register values never release an existing cap. */
static int gts4l_lmh_read_cap(struct gts4l_lmh *lmh, u32 *cap, u32 *max)
{
	struct device *cpu = get_cpu_device(cpumask_first(&lmh->cpus));
	struct dev_pm_opp *opp;
	unsigned long hz = ULONG_MAX, requested;
	u32 raw = gts4l_lmh_decode(readl_relaxed(lmh->request));

	if (!cpu || !raw)
		return -ENODATA;
	opp = dev_pm_opp_find_freq_floor(cpu, &hz);
	if (IS_ERR(opp))
		return PTR_ERR(opp);
	dev_pm_opp_put(opp);
	*max = hz / 1000;
	requested = (unsigned long)raw * 1000;
	hz = requested;
	opp = dev_pm_opp_find_freq_floor(cpu, &hz);
	if (IS_ERR(opp) && PTR_ERR(opp) == -ERANGE) {
		hz = requested;
		opp = dev_pm_opp_find_freq_ceil(cpu, &hz);
	}
	if (IS_ERR(opp))
		return PTR_ERR(opp);
	dev_pm_opp_put(opp);
	*cap = hz / 1000;
	return (*cap && *max && *cap <= *max) ? 0 : -ERANGE;
}

static void gts4l_lmh_poll(struct work_struct *work)
{
	struct gts4l_lmh *lmh = container_of(to_delayed_work(work),
					 struct gts4l_lmh, work);
	u32 cap, max;
	int rc;

	if (READ_ONCE(lmh->stopping))
		return;
	rc = gts4l_lmh_read_cap(lmh, &cap, &max);
	if (rc) {
		dev_warn_ratelimited(lmh->dev, "LMH limit unavailable: %d\n", rc);
		goto retry;
	}
	if (READ_ONCE(lmh->last_cap) != cap) {
		sched_update_cpu_freq_min_max(&lmh->cpus, 0, cap);
		WRITE_ONCE(lmh->last_cap, cap);
	}
	if (cap >= max) {
		if (test_bit(0, &lmh->irq_masked)) {
			/* Original hardware acknowledgement sequence. */
			writel_relaxed(0xff, lmh->irq_clear);
			mb();
			clear_bit(0, &lmh->irq_masked);
			if (!READ_ONCE(lmh->stopping))
				enable_irq(lmh->irq);
		}
		return;
	}
retry:
	if (!READ_ONCE(lmh->stopping))
		queue_delayed_work(system_wq, &lmh->work, msecs_to_jiffies(10));
}

static irqreturn_t gts4l_lmh_irq(int irq, void *data)
{
	struct gts4l_lmh *lmh = data;

	if (!READ_ONCE(lmh->stopping) &&
	    !test_and_set_bit(0, &lmh->irq_masked)) {
		disable_irq_nosync(irq);
		queue_delayed_work(system_wq, &lmh->work, 0);
	}
	return IRQ_HANDLED;
}

static ssize_t programming_status_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);

	return scnprintf(buf, PAGE_SIZE, "%d\n", READ_ONCE(lmh->programming_status));
}
static DEVICE_ATTR_RO(programming_status);

static ssize_t scheduler_limit_khz_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);

	return scnprintf(buf, PAGE_SIZE, "%u\n", READ_ONCE(lmh->last_cap));
}
static DEVICE_ATTR_RO(scheduler_limit_khz);

'''+a)
edit("\t&dev_attr_scm_command_available.attr,","\t&dev_attr_scm_command_available.attr,\n\t&dev_attr_programming_status.attr,\n\t&dev_attr_scheduler_limit_khz.attr,")
edit("\tint cpu, count = 0;","\tint cpu, count = 0, rc;\n\tcpumask_t mask;")
edit("\tfor_each_possible_cpu(cpu) {","\tcpumask_clear(&mask);\n\tfor_each_possible_cpu(cpu) {")
edit("\t\tif (ref == np)\n\t\t\tcount++;","\t\tif (ref == np) {\n\t\t\tcount++;\n\t\t\tcpumask_set_cpu(cpu, &mask);\n\t\t}")
edit("\tlmh->cluster = cluster;","\tlmh->cluster = cluster;\n\tlmh->dev = &pdev->dev;\n\tcpumask_copy(&lmh->cpus, &mask);\n\tlmh->programming_status = -EOPNOTSUPP;\n\tINIT_DELAYED_WORK(&lmh->work, gts4l_lmh_poll);")
edit("\treturn sysfs_create_group(&pdev->dev.kobj, &gts4l_lmh_group);",r'''	rc = sysfs_create_group(&pdev->dev.kobj, &gts4l_lmh_group);
	if (rc)
		return rc;
	/* Remain an observer if any prerequisite is missing. Do not
	 * change firmware until the interrupt path is established. */
	if (!of_property_read_bool(np, "samsung,gts4l-lmh-program-trial") ||
	    lmh->scm_available <= 0)
		return 0;
	lmh->irq_clear = devm_ioremap(&pdev->dev, irq_clear, sizeof(u32));
	if (!lmh->irq_clear) {
		WRITE_ONCE(lmh->programming_status, -ENOMEM);
		return 0;
	}
	lmh->irq = platform_get_irq(pdev, 0);
	if (lmh->irq < 0) {
		WRITE_ONCE(lmh->programming_status, lmh->irq);
		return 0;
	}
	rc = devm_request_threaded_irq(&pdev->dev, lmh->irq, NULL,
			gts4l_lmh_irq, IRQF_TRIGGER_HIGH | IRQF_ONESHOT,
			dev_name(&pdev->dev), lmh);
	if (rc) {
		WRITE_ONCE(lmh->programming_status, rc);
		return 0;
	}
	lmh->irq_claimed = true;
	rc = gts4l_lmh_program(lmh);
	WRITE_ONCE(lmh->programming_status, rc);
	if (rc)
		dev_err(&pdev->dev, "LMH programming incomplete: %d; retaining IRQ monitoring\n", rc);
	else
		dev_info(&pdev->dev, "LMH threshold commands accepted; runtime protection unverified\n");
	queue_delayed_work(system_wq, &lmh->work, 0);
	return 0;''')
edit("\tsysfs_remove_group(&pdev->dev.kobj, &gts4l_lmh_group);\n\treturn 0;",r'''	struct gts4l_lmh *lmh = platform_get_drvdata(pdev);

	WRITE_ONCE(lmh->stopping, true);
	if (lmh->irq_claimed)
		disable_irq(lmh->irq);
	cancel_delayed_work_sync(&lmh->work);
	sysfs_remove_group(&pdev->dev.kobj, &gts4l_lmh_group);
	/* No attempt to disable the original firmware algorithm. */
	return 0;''')
edit("\t\t.of_match_table = gts4l_lmh_match,","\t\t.of_match_table = gts4l_lmh_match,\n\t\t.suppress_bind_attrs = true,")
s=s.replace(" * Samsung MSM8998 LMH observation trial. No firmware programming,\n * IRQ ownership, interrupt clears or scheduler frequency votes."," * Samsung MSM8998 LMH activation trial. Original SCM programming,\n * IRQ ownership, interrupt clear and WALT scheduler reporting.")
p.write_text(s)
print("M14d2c2b original LMH threshold programming, IRQ polling and WALT reporting trial generated")
PY
# M14d2c3: preserve Samsung's independent reliability/current enable
# requests, with separately observable errors and initialization gating.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/msm_thermal.c").read_text()
for k,v in {"MSM_LIMITS_SUB_FN_REL":0x52454c00,"MSM_LIMITS_SUB_FN_CRNT":0x43524e54}.items():
    m=re.search(r"^#define\s+"+k+r"\s+(\w+)",legacy,re.M)
    assert m and int(m[1],0)==v,(k,v)
for cluster in (0,1):
    for alg in ("REL","CRNT"):
        assert re.search(r"msm_lmh_dcvs_write\(MSM_LIMITS_CLUSTER_"+str(cluster)+r",\s*MSM_LIMITS_SUB_FN_"+alg+r",\s*MSM_LIMITS_ALGO_MODE_ENABLE, 1, 0, 0\)",legacy)
assert 'devm_clk_get(&pdev->dev, clk_name)' in legacy
thermal=root/"drivers/thermal"
p=thermal/"gts4l-lmh-protocol.h"
s=p.read_text()
a="#define GTS4L_LMH_THERMAL 0x54484d4cU"
assert s.count(a)==1
p.write_text(s.replace(a,a+"\n#define GTS4L_LMH_REL     0x52454c00U\n#define GTS4L_LMH_CRNT    0x43524e54U"))
p=thermal/"gts4l-lmh-observer.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("\tint programming_status;\n};",r'''	int programming_status;
	int reliability_status;
	int current_status;
	bool initialized;
};''')
edit("static int gts4l_lmh_write(struct gts4l_lmh *lmh, u32 setting, u32 value)","static int gts4l_lmh_write(struct gts4l_lmh *lmh, u32 algorithm,\n\t\t\t   u32 setting, u32 value)")
edit("words = gts4l_lmh_payload(payload, GTS4L_LMH_THERMAL,","words = gts4l_lmh_payload(payload, algorithm,")
for setting,value in [("ENABLE",1),("HIGH",85000),("LOW",84500),("ARM",65000)]:
    edit(f"gts4l_lmh_write(lmh, GTS4L_LMH_{setting}, {value})",f"gts4l_lmh_write(lmh, GTS4L_LMH_THERMAL, GTS4L_LMH_{setting}, {value})")
edit("\tif (READ_ONCE(lmh->stopping))\n\t\treturn;\n\trc = gts4l_lmh_read_cap", "\tif (READ_ONCE(lmh->stopping) || !smp_load_acquire(&lmh->initialized))\n\t\treturn;\n\trc = gts4l_lmh_read_cap")
edit("\t\tqueue_delayed_work(system_wq, &lmh->work, 0);\n\t}\n\treturn IRQ_HANDLED;", "\t\t/* The probe queues the initial poll after all SCM calls. */\n\t\tif (smp_load_acquire(&lmh->initialized))\n\t\t\tqueue_delayed_work(system_wq, &lmh->work, 0);\n\t}\n\treturn IRQ_HANDLED;")
a="static ssize_t scheduler_limit_khz_show("
edit(a,r'''static ssize_t reliability_status_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);

	return scnprintf(buf, PAGE_SIZE, "%d\n", READ_ONCE(lmh->reliability_status));
}
static DEVICE_ATTR_RO(reliability_status);

static ssize_t current_status_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_lmh *lmh = dev_get_drvdata(dev);

	return scnprintf(buf, PAGE_SIZE, "%d\n", READ_ONCE(lmh->current_status));
}
static DEVICE_ATTR_RO(current_status);

'''+a)
edit("\t&dev_attr_scheduler_limit_khz.attr,","\t&dev_attr_scheduler_limit_khz.attr,\n\t&dev_attr_reliability_status.attr,\n\t&dev_attr_current_status.attr,")
edit("\tlmh->programming_status = -EOPNOTSUPP;","\tlmh->programming_status = -EOPNOTSUPP;\n\tlmh->reliability_status = -EOPNOTSUPP;\n\tlmh->current_status = -EOPNOTSUPP;")
a="\tqueue_delayed_work(system_wq, &lmh->work, 0);\n\treturn 0;\n}"
edit(a,r'''	/* Parent OSM probe already populated OPPs and child devices.
	 * As in the original, attempt each algorithm independently;
	 * never disable an existing algorithm on an error. */
	if (of_property_read_bool(np, "samsung,gts4l-lmh-rel-crnt-trial")) {
		rc = gts4l_lmh_write(lmh, GTS4L_LMH_REL, GTS4L_LMH_ENABLE, 1);
		WRITE_ONCE(lmh->reliability_status, rc);
		if (rc)
			dev_err(&pdev->dev, "LMH reliability enable: %d\n", rc);
		rc = gts4l_lmh_write(lmh, GTS4L_LMH_CRNT, GTS4L_LMH_ENABLE, 1);
		WRITE_ONCE(lmh->current_status, rc);
		if (rc)
			dev_err(&pdev->dev, "LMH current enable: %d\n", rc);
	}
	/* IRQ may have masked the line during initialization. Publish
	 * completion before queuing work, regardless of command results. */
	smp_store_release(&lmh->initialized, true);
	queue_delayed_work(system_wq, &lmh->work, 0);
	return 0;
}''')
p.write_text(s)
(dest/"m14d2c3-lmh-algorithm-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-lmh-protocol.h"
int main(void)
{
	unsigned int p[6];
	assert(gts4l_lmh_payload(p,GTS4L_LMH_REL,GTS4L_LMH_ENABLE,1,0,0)==5 &&
		p[0]==0x52454c00 && p[1]==0 && p[2]==0x454e424c && p[3]==1 && p[4]==1 && p[5]==0);
	assert(gts4l_lmh_payload(p,GTS4L_LMH_CRNT,GTS4L_LMH_ENABLE,1,0,0)==5 &&
		p[0]==0x43524e54 && p[1]==0 && p[2]==0x454e424c && p[3]==1 && p[4]==1 && p[5]==0);
	puts("M14d2c3 REL/CRNT protocol: 2/2 host cases passed");
	return 0;
}
''')
print("M14d2c3 independent original REL/CRNT enables and IRQ initialization barrier generated")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d2c3-lmh-algorithm-test.c" -o "$dest/m14d2c3-lmh-algorithm-test"
"$dest/m14d2c3-lmh-algorithm-test" | tee "$dest/m14d2c3-lmh-algorithm-test.log"
# M14d3a: retain firmware-selected PMIC threshold/clock, original zone
# names and hardware shutdown. PM8998 die ADC raw scaling is explicit.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/qpnp-temp-alarm.c").read_text()
scale=(old/"drivers/hwmon/qpnp-adc-common.c").read_text()
native=(root/"drivers/thermal/qcom-spmi-temp-alarm.c").read_text()
for needle in ("chip->thresh = reg & SHUTDOWN_CTRL1_THRESHOLD_MASK;","chip->clock_rate = (reg & SHUTDOWN_CTRL1_CLK_RATE_MASK)","ALARM_CTRL_FORCE_ENABLE"):
    assert needle in legacy,needle
for needle in ("QPNP_VADC_HC_VREF_CODE","chan_properties->offset_gain_numerator * 2","adc_chan_result->measurement -= KELVINMIL_DEGMIL"):
    assert needle in scale,needle
assert "{ 90000, 110000, 140000}" in native
thermal=root/"drivers/thermal"
(thermal/"gts4l-pmic-alarm-policy.h").write_text(r'''/* SPDX-License-Identifier: GPL-2.0 */
#ifndef GTS4L_PMIC_ALARM_POLICY_H
#define GTS4L_PMIC_ALARM_POLICY_H
/* Original Samsung HC die scaling, unity prescale, mC.
 * 32767 * 1875000 exceeds 32 bits; use a 64-bit product. */
static inline int gts4l_die_mc(unsigned int raw)
{
	return (int)((unsigned long long)raw * 1875000 / 16384 / 2) - 273160;
}
/* Native 4.14 revision-specific hardware stage table. */
static inline int gts4l_alarm_trip(unsigned int gen2_v1,
	unsigned int threshold, unsigned int stage)
{
	static const int newer[] = {90000, 110000, 140000};

	if (threshold > 3 || stage < 1 || stage > 3)
		return -1;
	return (gen2_v1 ? newer[stage - 1] : 105000 + ((int)stage - 1) * 20000)
		+ (int)threshold * 5000;
}
static inline unsigned int gts4l_alarm_stage(unsigned int gen2,
	unsigned int status)
{
	static const unsigned int map[8] = {0,1,1,2,2,3,3,3};

	return gen2 ? map[(status >> 4) & 7] : status & 3;
}
#endif
''')
# Adapt native register interface, retaining original copyright header.
header=native[:native.index("#include <linux/bitops.h>")]
(thermal/"gts4l-pmic-alarm.c").write_text(header+r'''/*
 * Galaxy Tab S4 board adaptation: preserve firmware-selected threshold
 * and clock, keep hardware shutdown enabled, report real die ADC data
 * or explicitly stage-derived estimates. No software shutdown override.
 */
#include <linux/bitops.h>
#include <linux/err.h>
#include <linux/iio/consumer.h>
#include <linux/iio/iio.h>
#include <linux/interrupt.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/regmap.h>
#include <linux/thermal.h>
#include "gts4l-pmic-alarm-policy.h"

#define TM_TYPE 0x04
#define TM_SUBTYPE 0x05
#define TM_DIG_MAJOR 0x01
#define TM_STATUS 0x08
#define TM_SHUTDOWN 0x40
#define TM_ALARM 0x46
#define TM_OVERRIDE (BIT(7) | BIT(6))

struct gts4l_alarm {
	struct device *dev;
	struct regmap *map;
	struct iio_channel *adc;
	struct thermal_zone_device *zone;
	struct mutex lock;
	unsigned int base, threshold;
	bool gen2, gen2_v1, has_adc;
	int irq;
};

static int gts4l_alarm_get_temp(struct thermal_zone_device *tz, int *temp)
{
	struct gts4l_alarm *a = tz->devdata;
	unsigned int status, stage;
	int rc, raw, estimate;

	mutex_lock(&a->lock);
	rc = regmap_read(a->map, a->base + TM_STATUS, &status);
	if (rc)
		goto out;
	stage = gts4l_alarm_stage(a->gen2, status);
	estimate = stage ? gts4l_alarm_trip(a->gen2_v1, a->threshold, stage) : 37000;
	if (!a->has_adc) {
		/* Legacy PM8005 stage-zero estimate, not a measured die temp. */
		*temp = estimate;
		rc = 0;
		goto out;
	}
	rc = iio_read_channel_raw(a->adc, &raw);
	if (rc != IIO_VAL_INT || raw <= 0 || raw > 0x7fff) {
		rc = rc < 0 ? rc : -ERANGE;
		/* A real hardware alarm is valid evidence even if ADC fails.
		 * Never substitute a nominal safe temperature on ADC failure. */
		if (stage) {
			*temp = estimate;
			rc = 0;
		}
		goto out;
	}
	*temp = gts4l_die_mc(raw);
	if (stage)
		*temp = max(*temp, estimate);
	rc = 0;
out:
	mutex_unlock(&a->lock);
	return rc;
}

/* Preserve original trip indices: stage3 critical, then stages2/1 hot.
 * Derive numeric temperatures from the hardware revision and threshold
 * actually read at probe, not from a guessed static DT value. */
static int gts4l_alarm_trip_temp(struct thermal_zone_device *tz, int trip, int *temp)
{
	struct gts4l_alarm *a = tz->devdata;

	if (trip < 0 || trip > 2)
		return -EINVAL;
	*temp = gts4l_alarm_trip(a->gen2_v1, a->threshold, 3 - trip);
	return 0;
}
static int gts4l_alarm_trip_type(struct thermal_zone_device *tz, int trip,
				enum thermal_trip_type *type)
{
	if (trip < 0 || trip > 2)
		return -EINVAL;
	*type = trip == 0 ? THERMAL_TRIP_CRITICAL : THERMAL_TRIP_HOT;
	return 0;
}
static int gts4l_alarm_crit(struct thermal_zone_device *tz, int *temp)
{
	return gts4l_alarm_trip_temp(tz, 0, temp);
}
static struct thermal_zone_device_ops gts4l_alarm_ops = {
	.get_temp = gts4l_alarm_get_temp,
	.get_trip_temp = gts4l_alarm_trip_temp,
	.get_trip_type = gts4l_alarm_trip_type,
	.get_crit_temp = gts4l_alarm_crit,
};

static irqreturn_t gts4l_alarm_irq(int irq, void *data)
{
	struct gts4l_alarm *a = data;

	thermal_zone_device_update(a->zone, THERMAL_EVENT_UNSPECIFIED);
	return IRQ_HANDLED;
}

static int gts4l_alarm_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *np = dev->of_node;
	struct gts4l_alarm *a;
	const char *name;
	unsigned int type, subtype, rev, ctrl, check;
	unsigned long flags;
	int rc;

	a = devm_kzalloc(dev, sizeof(*a), GFP_KERNEL);
	if (!a)
		return -ENOMEM;
	a->dev = dev;
	mutex_init(&a->lock);
	a->map = dev_get_regmap(dev->parent, NULL);
	if (!a->map)
		return -EPROBE_DEFER;
	if (of_property_read_u32(np, "reg", &a->base) || a->base != 0x2400 ||
	    of_property_read_string(np, "label", &name))
		return -EINVAL;
	a->has_adc = !strcmp(name, "pm8998_tz");
	if (!a->has_adc && strcmp(name, "pm8005_tz"))
		return -EINVAL;
	if (a->has_adc) {
		a->adc = devm_iio_channel_get(dev, "thermal");
		if (IS_ERR(a->adc))
			return PTR_ERR(a->adc);
	}
	a->irq = platform_get_irq(pdev, 0);
	if (a->irq < 0)
		return a->irq;
	rc = regmap_read(a->map, a->base + TM_TYPE, &type);
	if (rc)
		return rc;
	rc = regmap_read(a->map, a->base + TM_SUBTYPE, &subtype);
	if (rc)
		return rc;
	rc = regmap_read(a->map, a->base + TM_DIG_MAJOR, &rev);
	if (rc)
		return rc;
	if (type != 9 || (subtype != 8 && subtype != 9))
		return -ENODEV;
	a->gen2 = subtype == 9;
	a->gen2_v1 = a->gen2 && rev >= 1;
	rc = regmap_read(a->map, a->base + TM_SHUTDOWN, &ctrl);
	if (rc)
		return rc;
	a->threshold = ctrl & 3;
	/* Preserve all other bits including clock rate and threshold. */
	rc = regmap_update_bits(a->map, a->base + TM_SHUTDOWN, TM_OVERRIDE, 0);
	if (rc)
		return rc;
	rc = regmap_read(a->map, a->base + TM_SHUTDOWN, &check);
	if (rc)
		return rc;
	if ((check & TM_OVERRIDE) || (check & 0xf) != (ctrl & 0xf))
		return -EIO;
	rc = regmap_write(a->map, a->base + TM_ALARM, BIT(7));
	if (rc)
		return rc;
	rc = regmap_read(a->map, a->base + TM_ALARM, &check);
	if (rc)
		return rc;
	if (!(check & BIT(7)))
		return -EIO;
	/* Register zone before requesting IRQ; GEN2 has no interrupt on
	 * transitions between nonzero stages, so also poll periodically. */
	a->zone = thermal_zone_device_register(name, 3, 0, a,
				&gts4l_alarm_ops, NULL, 0, 1000);
	if (IS_ERR(a->zone))
		return PTR_ERR(a->zone);
	flags = IRQF_TRIGGER_RISING | IRQF_ONESHOT;
	if (a->gen2)
		flags |= IRQF_TRIGGER_FALLING;
	rc = devm_request_threaded_irq(dev, a->irq, NULL, gts4l_alarm_irq,
				       flags, name, a);
	if (rc) {
		thermal_zone_device_unregister(a->zone);
		return rc;
	}
	platform_set_drvdata(pdev, a);
	dev_info(dev, "PMIC alarm %s threshold=%u subtype=%u rev=%u adc=%u\n",
		 name, a->threshold, subtype, rev, a->has_adc);
	return 0;
}
static int gts4l_alarm_remove(struct platform_device *pdev)
{
	struct gts4l_alarm *a = platform_get_drvdata(pdev);

	devm_free_irq(&pdev->dev, a->irq, a);
	thermal_zone_device_unregister(a->zone);
	return 0;
}
static const struct of_device_id gts4l_alarm_match[] = {
	{ .compatible = "samsung,gts4l-pmic-alarm" },
	{ }
};
static struct platform_driver gts4l_alarm_driver = {
	.probe = gts4l_alarm_probe,
	.remove = gts4l_alarm_remove,
	.driver = {
		.name = "gts4l-pmic-alarm",
		.of_match_table = gts4l_alarm_match,
		.suppress_bind_attrs = true,
	},
};
module_platform_driver(gts4l_alarm_driver);
MODULE_LICENSE("GPL v2");
''')
p=thermal/"Makefile"
assert "gts4l-pmic-alarm.o" not in p.read_text()
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-pmic-alarm.o\n")
(dest/"m14d3a-pmic-policy-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-pmic-alarm-policy.h"
int main(void)
{
	assert(gts4l_die_mc(0)==-273160);
	assert(gts4l_die_mc(16384)==664340);
	assert(gts4l_die_mc(32767)==1601782);
	assert(gts4l_die_mc(5211)==25020);
	assert(gts4l_alarm_trip(0,0,1)==105000);
	assert(gts4l_alarm_trip(0,3,3)==160000);
	assert(gts4l_alarm_trip(1,0,1)==90000);
	assert(gts4l_alarm_trip(1,3,3)==155000);
	assert(gts4l_alarm_trip(1,4,1)==-1);
	assert(gts4l_alarm_stage(0,0xff)==3);
	assert(gts4l_alarm_stage(1,0x20)==1);
	assert(gts4l_alarm_stage(1,0x40)==2);
	assert(gts4l_alarm_stage(1,0x70)==3);
	puts("M14d3a PMIC policy: 13/13 host cases passed");
	return 0;
}
''')
# Exact independent integer reference for the two nontrivial samples.
p=dest/"m14d3a-pmic-policy-test.c"
s=p.read_text()
s=s.replace("1601782",str(32767*1875000//16384//2-273160)).replace("25020",str(5211*1875000//16384//2-273160))
p.write_text(s)
print("M14d3a native PMIC alarm trial generated; original threshold and clock preserved")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3a-pmic-policy-test.c" -o "$dest/m14d3a-pmic-policy-test"
"$dest/m14d3a-pmic-policy-test" | tee "$dest/m14d3a-pmic-policy-test.log"
# M14d3b1: native measurement path for three original ADC-TM thermal
# channels. No threshold register writes, fabricated trip points or IRQ claims.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/qpnp-adc-tm.c").read_text()
common=(old/"drivers/hwmon/qpnp-adc-common.c").read_text()
for k,v in {"QPNP_BTM_HC_STATUS1":0x08,"QPNP_BTM_HC_STATUS_LOW":0x0a,"QPNP_BTM_HC_STATUS_HIGH":0x0b,"QPNP_BTM_HC_ADC_DIG_PARAM":0x42,"QPNP_BTM_HC_FAST_AVG_CTL":0x43,"QPNP_BTM_EN_CTL1":0x46,"QPNP_BTM_CONV_REQ":0x47,"QPNP_BTM_MEAS_INTERVAL_CTL":0x50,"QPNP_BTM_MEAS_INTERVAL_CTL2":0x51}.items():
    matches=re.findall(r"^#define\s+"+k+r"\s+(0x[0-9a-f]+)\b",legacy,re.M|re.I)
    assert matches and all(int(x,16)==v for x in matches),(k,v,matches)
for k,v in {"ADC_CH_SEL_CTL":0x60,"LOW_THR0":0x61,"LOW_THR1":0x62,"HIGH_THR0":0x63,"HIGH_THR1":0x64,"MEAS_INTERVAL_CTL":0x65,"CTL":0x66,"EN":0x67}.items():
    matches=re.findall(r"^#define\s+QPNP_BTM_Mn_"+k+r"\(n\)\s+\(\(n\s*\*\s*8\)\s*\+\s*(0x[0-9a-f]+)\)",legacy,re.M|re.I)
    assert matches and all(int(x,16)==v for x in matches),(k,v,matches)
print("M14d3b1.1 17 ADC-TM register definitions verified numerically, including duplicate definitions")
m=re.search(r"static const struct qpnp_vadc_map_pt adcmap_100k_104ef_104fb_1875_vref\[\] = \{(.*?)\n\};",common,re.S)
assert m
table=[(int(x),int(y)) for x,y in re.findall(r"\{\s*(\d+),\s*(-?\d+)\s*\}",m[1])]
assert len(table)==34 and [y for x,y in table]==list(range(-40,126,5))
assert all(a[0]>b[0] for a,b in zip(table,table[1:]))
for name in ("qpnp_adc_scale_therm_pu2","qpnp_adc_tdkntcg_therm","qpnp_adc_tm_scale_voltage_therm_pu2","qpnp_adc_tm_scale_therm_voltage_pu2"):
    f=re.search(r"int32_t "+name+r"\(.*?\n\}",common,re.S)
    assert f and "adcmap_100k_104ef_104fb_1875_vref" in f[0],name
thermal=root/"drivers/thermal"
header=common[:common.index("#include")]
# Retain upstream notice from the source containing the original table.
(thermal/"gts4l-adc-tm-policy.h").write_text(header+r'''
#ifndef GTS4L_ADC_TM_POLICY_H
#define GTS4L_ADC_TM_POLICY_H
struct gts4l_tm_point { int mv, c; };
static const struct gts4l_tm_point gts4l_tm_table[] = {
'''+''.join("\t{%d, %d},\n"%t for t in table)+r'''};
#define GTS4L_TM_POINTS 34
/* Return status separately: negative physical temperatures are valid.
 * Reject outside calibrated range rather than report a clamped value. */
static inline int gts4l_tm_mv_to_mc(int mv, int *mc)
{
	int i;

	if (mv > gts4l_tm_table[0].mv ||
	    mv < gts4l_tm_table[GTS4L_TM_POINTS-1].mv)
		return -1;
	for (i = 1; i < GTS4L_TM_POINTS; i++) {
		const struct gts4l_tm_point *a = &gts4l_tm_table[i-1];
		const struct gts4l_tm_point *b = &gts4l_tm_table[i];

		if (mv >= b->mv) {
			/* Preserve original integer Celsius interpolation. */
			*mc = (a->c + (b->c-a->c)*(mv-a->mv)/(b->mv-a->mv))*1000;
			return 0;
		}
	}
	return -1;
}
static inline int gts4l_tm_raw_to_mc(int raw, int *mc)
{
	if (raw < 0 || raw > 0x7fff)
		return -1;
	return gts4l_tm_mv_to_mc(raw * 1875 / 16384, mc);
}
#endif
''')
(thermal/"gts4l-adc-tm-measure.c").write_text(r'''// SPDX-License-Identifier: GPL-2.0
/*
 * Original PM8998 ADC-TM temperature names, native IIO measurement only.
 * No autonomous hardware threshold monitoring in this milestone.
 */
#include <linux/device.h>
#include <linux/err.h>
#include <linux/iio/consumer.h>
#include <linux/iio/iio.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/thermal.h>
#include "gts4l-adc-tm-policy.h"

struct gts4l_tm_sensor {
	struct iio_channel *adc;
	struct thermal_zone_device *zone;
};
struct gts4l_tm {
	struct gts4l_tm_sensor sensor[3];
};

static int gts4l_tm_temp(struct thermal_zone_device *tz, int *temp)
{
	struct gts4l_tm_sensor *s = tz->devdata;
	int raw, rc;

	rc = iio_read_channel_raw(s->adc, &raw);
	if (rc != IIO_VAL_INT)
		return rc < 0 ? rc : -EIO;
	if (gts4l_tm_raw_to_mc(raw, temp))
		return -ERANGE;
	return 0;
}
static struct thermal_zone_device_ops gts4l_tm_ops = {
	.get_temp = gts4l_tm_temp,
};

static int gts4l_tm_probe(struct platform_device *pdev)
{
	static const char * const names[] = {"msm_therm", "quiet_therm", "xo_therm"};
	struct device *dev = &pdev->dev;
	struct gts4l_tm *tm;
	int i, rc;
	u32 base;

	if (of_property_read_u32(dev->of_node, "reg", &base) || base != 0x3400 ||
	    of_property_count_strings(dev->of_node, "io-channel-names") != 3)
		return -EINVAL;
	tm = devm_kzalloc(dev, sizeof(*tm), GFP_KERNEL);
	if (!tm)
		return -ENOMEM;
	/* Resolve all three channels before publishing any thermal zones. */
	for (i = 0; i < ARRAY_SIZE(names); i++) {
		tm->sensor[i].adc = devm_iio_channel_get(dev, names[i]);
		if (IS_ERR(tm->sensor[i].adc))
			return PTR_ERR(tm->sensor[i].adc);
	}
	for (i = 0; i < ARRAY_SIZE(names); i++) {
		tm->sensor[i].zone = thermal_zone_device_register(names[i],
				0, 0, &tm->sensor[i], &gts4l_tm_ops, NULL, 0, 0);
		if (IS_ERR(tm->sensor[i].zone)) {
			rc = PTR_ERR(tm->sensor[i].zone);
			goto unregister;
		}
	}
	platform_set_drvdata(pdev, tm);
	dev_info(dev, "ADC-TM thermal measurements only; hardware trips not configured\n");
	return 0;
unregister:
	while (i--)
		thermal_zone_device_unregister(tm->sensor[i].zone);
	return rc;
}
static int gts4l_tm_remove(struct platform_device *pdev)
{
	struct gts4l_tm *tm = platform_get_drvdata(pdev);
	int i;

	for (i = 0; i < ARRAY_SIZE(tm->sensor); i++)
		thermal_zone_device_unregister(tm->sensor[i].zone);
	return 0;
}
static const struct of_device_id gts4l_tm_match[] = {
	{ .compatible = "samsung,gts4l-adc-tm-measure" },
	{ }
};
static struct platform_driver gts4l_tm_driver = {
	.probe = gts4l_tm_probe,
	.remove = gts4l_tm_remove,
	.driver = {
		.name = "gts4l-adc-tm-measure",
		.of_match_table = gts4l_tm_match,
		.suppress_bind_attrs = true,
	},
};
module_platform_driver(gts4l_tm_driver);
MODULE_LICENSE("GPL v2");
''')
p=thermal/"Makefile"
assert "gts4l-adc-tm-measure.o" not in p.read_text()
p.write_text(p.read_text()+"\nobj-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += gts4l-adc-tm-measure.o\n")
# Test all exact table points and every adjacent midpoint; verify
# negative temperatures, endpoint rejection, and raw-code bounds.
(dest/"m14d3b1-adc-tm-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	int i, mc, mv, expected;
	for (i=0;i<GTS4L_TM_POINTS;i++)
		assert(!gts4l_tm_mv_to_mc(gts4l_tm_table[i].mv,&mc) &&
		       mc==gts4l_tm_table[i].c*1000);
	for (i=1;i<GTS4L_TM_POINTS;i++) {
		mv=(gts4l_tm_table[i-1].mv+gts4l_tm_table[i].mv)/2;
		expected=(gts4l_tm_table[i-1].c+
			5*(gts4l_tm_table[i-1].mv-mv)/
			(gts4l_tm_table[i-1].mv-gts4l_tm_table[i].mv))*1000;
		assert(!gts4l_tm_mv_to_mc(mv,&mc) && mc==expected);
	}
	assert(gts4l_tm_mv_to_mc(1832,&mc));
	assert(gts4l_tm_mv_to_mc(45,&mc));
	assert(gts4l_tm_raw_to_mc(-1,&mc));
	assert(gts4l_tm_raw_to_mc(0x8000,&mc));
	assert(gts4l_tm_raw_to_mc(0,&mc));
	assert(!gts4l_tm_raw_to_mc(8192,&mc) && mc==25000);
	puts("M14d3b1 ADC-TM calibration: 73/73 host cases passed");
	return 0;
}
''')
(dest/"m14d3b1-original-thermistor-table.tsv").write_text("millivolts\tcelsius\n"+"".join(f"{x}\t{y}\n" for x,y in table))
# Find all original and native driver references without assuming ICNSS
# implements the old VPH monitor in the donor.
for label,base in (("samsung",old),("donor",root)):
    rows=[]
    for p in (base/"drivers").rglob("*.c"):
        for i,line in enumerate(p.read_text(errors="replace").splitlines(),1):
            if any(k in line for k in ("qpnp_get_adc_tm(","qpnp_adc_tm_channel_measure(","qpnp_adc_tm_disable_chan_meas(","qcom,icnss-adc_tm","qcom,qpnp-adc-tm-hc")):
                rows.append(f"{p.relative_to(base)}:{i}: {line.strip()}")
    (dest/f"m14d3b1-{label}-adc-tm-callers.txt").write_text("\n".join(rows)+"\n")
print("M14d3b1 original ADC-TM register protocol and 34-point thermistor table audited; measurement-only driver generated")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3b1-adc-tm-test.c" -o "$dest/m14d3b1-adc-tm-test"
"$dest/m14d3b1-adc-tm-test" | tee "$dest/m14d3b1-adc-tm-test.log"
# M14d3b2a: original reverse conversion, slot encoding and interrupt
# decision helpers. Observe configuration without touching status registers
# (read/clear semantics need validation) or issuing any hardware writes.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/qpnp-adc-tm.c").read_text()
common=(old/"drivers/hwmon/qpnp-adc-common.c").read_text()
for needle in ("QPNP_BTM_Mn_CTL(i), &adc_tm_ctl","adc_tm_ctl &= QPNP_BTM_Mn_MEAS_EN;","status_low = adc_tm_ctl & QPNP_BTM_Mn_LOW_THR_INT_EN;","QPNP_BTM_Mn_EN(i), &ctl, 1","status_low & 0x1"):
    # Whitespace in the original macro call is not significant.
    assert re.sub(r"\s+","",needle) in re.sub(r"\s+","",legacy),needle
assert "param->low_thr_voltage *= QPNP_VADC_HC_VREF_CODE;" in common
assert "do_div(param->low_thr_voltage, QPNP_VADC_HC_VDD_REFERENCE_MV);" in common
thermal=root/"drivers/thermal"
p=thermal/"gts4l-adc-tm-policy.h"
s=p.read_text()
assert s.count("#endif\n")==1
s=s.replace("#endif\n",r'''/* Native thermal inputs use mC; legacy reverse scaling accepts whole C.
 * Reject fractional-degree and out-of-table requests rather than guessing. */
static inline int gts4l_tm_mc_to_raw(int mc, unsigned int *raw)
{
	int c, i, mv;

	if (mc < -40000 || mc > 125000 || mc % 1000)
		return -1;
	c = mc / 1000;
	for (i = 1; i < GTS4L_TM_POINTS; i++) {
		const struct gts4l_tm_point *a = &gts4l_tm_table[i-1];
		const struct gts4l_tm_point *b = &gts4l_tm_table[i];

		if (c <= b->c) {
			mv = a->mv + (b->mv-a->mv)*(c-a->c)/(b->c-a->c);
			*raw = (unsigned int)(mv * 16384 / 1875);
			return 0;
		}
	}
	return -1;
}
#define GTS4L_TM_MEAS 0x80U
#define GTS4L_TM_HIGH 0x02U
#define GTS4L_TM_LOW  0x01U
/* NTC: warmer temperature means lower ADC code. */
static inline int gts4l_tm_pair(int cool_mc, int warm_mc,
	unsigned int *low, unsigned int *high)
{
	unsigned int l,h;

	if (cool_mc >= warm_mc ||
	    gts4l_tm_mc_to_raw(warm_mc,&l) ||
	    gts4l_tm_mc_to_raw(cool_mc,&h) || l >= h)
		return -1;
	*low=l;
	*high=h;
	return 0;
}
/* Build one audited thermal slot block without touching slot 0 (VPH).
 * The original thermal timer selects timer2 with interval code zero.
 * The original calibration selector is ratiometric, settling index 2.
 * Do not treat the enable bits as part of the calibration register. */
static inline int gts4l_tm_slot(unsigned int slot, int cool_mc, int warm_mc,
	unsigned char *block)
{
	static const unsigned char channels[] = {0x4d,0x51,0x4c};
	unsigned int low,high;

	if (slot < 1 || slot > 3 || gts4l_tm_pair(cool_mc,warm_mc,&low,&high))
		return -1;
	block[0]=channels[slot-1];
	block[1]=low & 0xff;
	block[2]=low >> 8;
	block[3]=high & 0xff;
	block[4]=high >> 8;
	block[5]=1;
	block[6]=0x12;
	block[7]=GTS4L_TM_MEAS|GTS4L_TM_LOW|GTS4L_TM_HIGH;
	return 0;
}
static inline unsigned int gts4l_tm_pending(unsigned int slot,
	unsigned int low_status, unsigned int high_status, unsigned int en)
{
	unsigned int hit=0;

	if (slot > 7 || !(en & GTS4L_TM_MEAS))
		return 0;
	if ((low_status & (1U<<slot)) && (en & GTS4L_TM_LOW))
		hit |= GTS4L_TM_LOW;
	if ((high_status & (1U<<slot)) && (en & GTS4L_TM_HIGH))
		hit |= GTS4L_TM_HIGH;
	return hit;
}
static inline int gts4l_tm_active(unsigned int en)
{
	return !!((en & GTS4L_TM_MEAS) &&
		(en & (GTS4L_TM_HIGH|GTS4L_TM_LOW)));
}
#endif
''')
p.write_text(s)
p=thermal/"gts4l-adc-tm-measure.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("#include <linux/platform_device.h>","#include <linux/platform_device.h>\n#include <linux/regmap.h>")
edit("struct gts4l_tm {\n\tstruct gts4l_tm_sensor sensor[3];","struct gts4l_tm {\n\tstruct regmap *map;\n\tu32 base;\n\tstruct gts4l_tm_sensor sensor[3];")
a="static int gts4l_tm_probe("
edit(a,r'''/* Configuration only. Avoid interrupt status and data registers until
 * their side effects are verified. This is not a coherent live snapshot
 * if firmware is modifying the same peripheral. */
static ssize_t bank_configuration_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	unsigned int bank, request, timer, i, j;
	unsigned int data[8];
	ssize_t n = 0;
	int rc;

	rc = regmap_read(tm->map, tm->base+0x46, &bank);
	if (rc)
		return rc;
	rc = regmap_read(tm->map, tm->base+0x47, &request);
	if (rc)
		return rc;
	rc = regmap_read(tm->map, tm->base+0x51, &timer);
	if (rc)
		return rc;
	n += scnprintf(buf+n, PAGE_SIZE-n,
		       "bank=%02x request=%02x timer=%02x\n",bank,request,timer);
	for (i=0;i<8;i++) {
		for (j=0;j<8;j++) {
			rc = regmap_read(tm->map,tm->base+0x60+i*8+j,&data[j]);
			if (rc)
				return rc;
		}
		n += scnprintf(buf+n,PAGE_SIZE-n,
			"slot=%u channel=%02x low=%04x high=%04x timer=%02x ctl=%02x en=%02x active=%u\n",
			i,data[0],data[1]|(data[2]<<8),data[3]|(data[4]<<8),
			data[5],data[6],data[7],gts4l_tm_active(data[7]));
	}
	return n;
}
static DEVICE_ATTR_RO(bank_configuration);

'''+a)
edit("\tif (!tm)\n\t\treturn -ENOMEM;\n\t/* Resolve all three channels","\tif (!tm)\n\t\treturn -ENOMEM;\n\ttm->base = base;\n\ttm->map = dev_get_regmap(dev->parent, NULL);\n\tif (!tm->map)\n\t\treturn -EPROBE_DEFER;\n\t/* Resolve all three channels")
edit("\tplatform_set_drvdata(pdev, tm);\n\tdev_info(dev, \"ADC-TM thermal measurements only; hardware trips not configured\\n\");","\tplatform_set_drvdata(pdev, tm);\n\trc = device_create_file(dev, &dev_attr_bank_configuration);\n\tif (rc)\n\t\tgoto unregister;\n\tdev_info(dev, \"ADC-TM measurement and read-only bank configuration; no hardware trips configured\\n\");")
edit("\tfor (i = 0; i < ARRAY_SIZE(tm->sensor); i++)\n\t\tthermal_zone_device_unregister", "\tdevice_remove_file(&pdev->dev, &dev_attr_bank_configuration);\n\tfor (i = 0; i < ARRAY_SIZE(tm->sensor); i++)\n\t\tthermal_zone_device_unregister")
p.write_text(s)
(dest/"m14d3b2a-threshold-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	unsigned int raw,lo,hi,i,j,expected;
	unsigned char b[8];
	static const unsigned char ids[]={0x4d,0x51,0x4c};
	for (i=0;i<GTS4L_TM_POINTS;i++) {
		expected=(unsigned int)(gts4l_tm_table[i].mv*16384/1875);
		assert(!gts4l_tm_mc_to_raw(gts4l_tm_table[i].c*1000,&raw) && raw==expected);
	}
	assert(gts4l_tm_mc_to_raw(-41000,&raw));
	assert(gts4l_tm_mc_to_raw(126000,&raw));
	assert(gts4l_tm_mc_to_raw(25001,&raw));
	assert(gts4l_tm_pair(25000,25000,&lo,&hi));
	assert(gts4l_tm_pair(30000,25000,&lo,&hi));
	assert(!gts4l_tm_pair(25000,85000,&lo,&hi) && lo<hi);
	for (i=1;i<=3;i++) {
		assert(!gts4l_tm_slot(i,25000,85000,b));
		assert(b[0]==ids[i-1] && (unsigned int)(b[1]|(b[2]<<8))==lo &&
		       (unsigned int)(b[3]|(b[4]<<8))==hi && b[5]==1 &&
		       b[6]==0x12 && b[7]==0x83);
	}
	assert(gts4l_tm_slot(0,25000,85000,b));
	assert(gts4l_tm_slot(4,25000,85000,b));
	for (i=0;i<8;i++) {
		assert(gts4l_tm_pending(i,1U<<i,0,0x83)==1);
		assert(gts4l_tm_pending(i,0,1U<<i,0x83)==2);
		assert(gts4l_tm_pending(i,1U<<i,1U<<i,0x83)==3);
		assert(gts4l_tm_pending(i,1U<<i,1U<<i,0x03)==0);
		assert(gts4l_tm_pending(i,1U<<i,1U<<i,0x82)==2);
		for(j=0;j<8;j++)
			if(i!=j)
				assert(!gts4l_tm_pending(i,1U<<j,1U<<j,0x83));
	}
	assert(gts4l_tm_active(0x81) && gts4l_tm_active(0x82) &&
	       gts4l_tm_active(0x83) && !gts4l_tm_active(0x80) &&
	       !gts4l_tm_active(0x03));
	puts("M14d3b2a ADC-TM reverse conversion, slot encoding and interrupt mask tests passed");
	return 0;
}
''')
print("M14d3b2a ADC-TM threshold helpers and read-only configuration diagnostics generated")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3b2a-threshold-test.c" -o "$dest/m14d3b2a-threshold-test"
"$dest/m14d3b2a-threshold-test" | tee "$dest/m14d3b2a-threshold-test.log"
# M14d3b2b1: model a bank-safe activation plan before wiring any writes.
# Preserve all unowned slot bytes; reject any unowned measurement because
# the bank-wide timer, ADC setup and conversion request are shared.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/qpnp-adc-tm.c").read_text()
for k,v in {"QPNP_BTM_CONV_REQ":0x47,"QPNP_CONV_REQ":0x52,"QPNP_ADC_TM_MEAS_INTERVAL_CTL2_MASK":0xf0,"QPNP_ADC_TM_MEAS_INTERVAL_CTL3_MASK":0x0f,"QPNP_BTM_CTL_CAL_SEL":0x30,"QPNP_BTM_CTL_HW_SETTLE_DELAY_MASK":0x0f}.items():
    matches=re.findall(r"^#define\s+"+k+r"\s+(0x[0-9a-f]+)\b",legacy,re.M|re.I)
    assert matches and all(int(x,16)==v for x in matches),(k,v,matches)
fn=legacy.split("static int32_t qpnp_adc_tm_rc_check_channel_en(",1)[1].split("static int32_t qpnp_adc_tm_enable_if_channel_meas(",1)[0]
assert re.search(r"\n\s*break;\s*\n\s*\}",fn)
assert "QPNP_BTM_Mn_CTL(i)" in fn
assert "adc_tm_ctl &= QPNP_BTM_Mn_MEAS_EN;" in fn
assert "QPNP_CONV_REQ, QPNP_CONV_REQ_SET" in re.sub(r"\s+"," ",legacy)
p=root/"drivers/thermal/gts4l-adc-tm-policy.h"
s=p.read_text()
assert s.count("#endif\n")==1
s=s.replace("#endif\n",r'''/* Bank-wide activation preflight, not permission to write registers.
 * A measurement-only unowned slot is still a bank user. Never infer
 * bank ownership from its threshold interrupt-enable bits alone. */
#define GTS4L_TM_THERMAL_SLOTS 0x0eU
static inline unsigned int gts4l_tm_measuring(const unsigned char en[8])
{
	unsigned int i, mask=0;

	for (i=0;i<8;i++)
		if (en[i] & GTS4L_TM_MEAS)
			mask |= 1U<<i;
	return mask;
}
static inline int gts4l_tm_bank_available(const unsigned char en[8])
{
	return !(gts4l_tm_measuring(en) & ~GTS4L_TM_THERMAL_SLOTS);
}
/* These are the original thermal timer2 code zero and timer3 mask.
 * Unknown/reserved slot bits are carried forward, not overwritten. */
static inline unsigned char gts4l_tm_timer2(unsigned char old)
{
	return old & 0x0fU;
}
static inline int gts4l_tm_prepare(unsigned int slot, int cool, int warm,
	const unsigned char old[8], unsigned char next[8])
{
	unsigned char b[8];
	unsigned int i;

	if (gts4l_tm_slot(slot,cool,warm,b))
		return -1;
	b[6] = (old[6] & 0xc0U) | (b[6] & 0x3fU);
	b[7] = (old[7] & 0x7cU) | (b[7] & 0x83U);
	for (i=0;i<8;i++)
		next[i]=b[i];
	return 0;
}
#endif
''')
p.write_text(s)
(dest/"m14d3b2b1-bank-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	unsigned int i,j,k,mask;
	unsigned char en[8],old[8],next[8],expected[8];
	/* Exhaustive bank ownership masks, even without interrupt enables. */
	for (mask=0;mask<256;mask++) {
		for(i=0;i<8;i++)
			en[i]=(mask&(1U<<i))?0x80:0x03;
		assert(gts4l_tm_measuring(en)==mask);
		assert(gts4l_tm_bank_available(en)==!(mask & ~0x0eU));
		for(i=0;i<8;i++)
			en[i]|=3;
		assert(gts4l_tm_measuring(en)==mask);
		assert(gts4l_tm_bank_available(en)==!(mask & ~0x0eU));
	}
	for(i=0;i<256;i++)
		assert(gts4l_tm_timer2(i)==(i&15));
	/* Every combination of original control and enable bytes, all slots. */
	for(i=1;i<=3;i++) {
		assert(!gts4l_tm_slot(i,25000,85000,expected));
		for(j=0;j<256;j++)
			for(k=0;k<256;k++) {
				memset(old,0xa5,sizeof(old));
				old[6]=j;
				old[7]=k;
				assert(!gts4l_tm_prepare(i,25000,85000,old,next));
				assert(!memcmp(next,expected,6));
				assert(next[6]==((j&0xc0)|0x12));
				assert(next[7]==((k&0x7c)|0x83));
			}
	}
	memset(next,0x5a,sizeof(next));
	memcpy(expected,next,sizeof(next));
	for(i=0;i<8;i++) {
		if(i<1 || i>3) {
			assert(gts4l_tm_prepare(i,25000,85000,old,next));
			assert(!memcmp(next,expected,8));
		}
	}
	assert(gts4l_tm_prepare(1,85000,25000,old,next));
	assert(!memcmp(next,expected,8));
	puts("M14d3b2b1 bank ownership, timer preservation and masked slot preparation passed");
	return 0;
}
''')
print("M14d3b2b1 original HC bank controls audited; third legacy re-enable defect verified")
PY
cc -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3b2b1-bank-test.c" -o "$dest/m14d3b2b1-bank-test"
"$dest/m14d3b2b1-bank-test" | tee "$dest/m14d3b2b1-bank-test.log"
# M14d3b2b2: native single-shot threshold transaction, explicit opt-in.
# No default limits; no automatic arming at probe. Keep boot gate closed.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/qpnp-adc-tm.c").read_text()
for k,v in {"QPNP_STATUS1":0x08,"QPNP_REVISION3":0x02,"QPNP_PERPH_SUBTYPE":0x05,"QPNP_PERPH_SUBTYPE_TWO_CHANNEL_SUPPORT":0x22}.items():
    matches=re.findall(r"^#define\s+"+k+r"\s+(0x[0-9a-f]+)\b",legacy,re.M|re.I)
    assert matches and all(int(x,16)==v for x in matches),(k,v,matches)
p=root/"drivers/thermal/gts4l-adc-tm-measure.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("#include <linux/regmap.h>","#include <linux/regmap.h>\n#include <linux/interrupt.h>\n#include <linux/mutex.h>\n#include <linux/delay.h>")
edit("struct gts4l_tm {\n\tstruct regmap *map;",r'''struct gts4l_tm {
	struct mutex lock;
	struct device *dev;
	int irq;
	bool irq_owned, irq_disabled, stopping, saved, fault;
	unsigned int slot, last_slot, last_hit, events;
	unsigned char original[8], dig, avg, timer;
	struct regmap *map;''')
edit("static int gts4l_tm_probe(",r'''/* Experimental opt-in; do not claim IRQs or modify the bank on probe.
 * The bank must initially be entirely idle, including thermal slots.
 * One slot per transaction, one notification per threshold window.
 * No assumption that reading status clears it: never write status. */
static bool threshold_trial;
module_param(threshold_trial, bool, 0400);

#define TM_BANK 0x46
#define TM_REQ_EN 0x47
#define TM_REQ 0x52
#define TM_DIG 0x42
#define TM_AVG 0x43
#define TM_TIMER 0x51
#define TM_STATUS 0x08
#define TM_LOW_STATUS 0x0a
#define TM_HIGH_STATUS 0x0b
#define TM_ENABLE 0x80
#define TM_SLOT(n) (0x60+8*(n))

static int gts4l_tm_read(struct gts4l_tm *tm, unsigned int reg,
		       unsigned char *val)
{
	unsigned int v;
	int rc = regmap_read(tm->map, tm->base+reg, &v);

	if (!rc)
		*val = v;
	return rc;
}
static int gts4l_tm_write(struct gts4l_tm *tm, unsigned int reg,
			unsigned char val)
{
	unsigned char v;
	int rc = regmap_write(tm->map, tm->base+reg, val);

	if (rc)
		return rc;
	rc = gts4l_tm_read(tm, reg, &v);
	return rc ? rc : (v == val ? 0 : -EIO);
}
static int gts4l_tm_idle(struct gts4l_tm *tm)
{
	unsigned char status;
	int i, rc;

	for (i=0;i<50;i++) {
		rc = gts4l_tm_read(tm, TM_STATUS, &status);
		if (rc)
			return rc;
		if (!(status & BIT(1)))
			return 0;
		usleep_range(2000,2100);
	}
	return -ETIMEDOUT;
}
/* Caller holds lock. Only restore after a successful stop and idle check.
 * On failure retain the snapshot, prohibit rearm, and report the fault. */
static int gts4l_tm_restore(struct gts4l_tm *tm)
{
	int rc, i;

	if (!tm->saved)
		return 0;
	rc = gts4l_tm_write(tm, TM_REQ_EN, 0);
	if (rc)
		goto fail;
	rc = gts4l_tm_write(tm, TM_BANK, 0);
	if (rc)
		goto fail;
	rc = gts4l_tm_idle(tm);
	if (rc)
		goto fail;
	/* Original slot was not measuring. Restore enable byte last. */
	for (i=0;i<8;i++) {
		rc = gts4l_tm_write(tm, TM_SLOT(tm->slot)+i, tm->original[i]);
		if (rc)
			goto fail;
	}
	rc = gts4l_tm_write(tm, TM_TIMER, tm->timer);
	if (rc)
		goto fail;
	rc = gts4l_tm_write(tm, TM_DIG, tm->dig);
	if (rc)
		goto fail;
	rc = gts4l_tm_write(tm, TM_AVG, tm->avg);
	if (rc)
		goto fail;
	tm->saved = false;
	tm->slot = 0;
	return 0;
fail:
	tm->fault = true;
	dev_err(tm->dev, "ADC-TM rollback failed: %d\n", rc);
	return rc;
}
static void gts4l_tm_fault(struct gts4l_tm *tm)
{
	tm->fault = true;
	if (tm->irq_owned && !tm->irq_disabled) {
		disable_irq_nosync(tm->irq);
		tm->irq_disabled = true;
	}
}
static irqreturn_t gts4l_tm_irq(int irq, void *data)
{
	struct gts4l_tm *tm = data;
	struct thermal_zone_device *zone = NULL;
	unsigned char lo, hi, en;
	unsigned int hit;
	int rc;

	mutex_lock(&tm->lock);
	if (!tm->saved || tm->stopping || tm->fault)
		goto out;
	rc = gts4l_tm_read(tm, TM_LOW_STATUS, &lo);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_HIGH_STATUS, &hi);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_SLOT(tm->slot)+7, &en);
	if (rc) {
		gts4l_tm_restore(tm);
		gts4l_tm_fault(tm);
		goto out;
	}
	hit = gts4l_tm_pending(tm->slot,lo,hi,en);
	if (!hit)
		goto out;
	tm->last_slot = tm->slot;
	tm->last_hit = hit;
	tm->events++;
	zone = tm->sensor[tm->slot-1].zone;
	/* Stop the entire single-shot transaction before notifying.
	 * No automatically invented hysteresis or rearm policy. */
	rc = gts4l_tm_restore(tm);
	if (rc)
		gts4l_tm_fault(tm);
out:
	mutex_unlock(&tm->lock);
	if (zone) {
		sysfs_notify(&tm->dev->kobj, NULL, "threshold_event");
		thermal_zone_device_update(zone, THERMAL_TRIP_VIOLATED);
	}
	return IRQ_HANDLED;
}
static int gts4l_tm_arm(struct gts4l_tm *tm, unsigned int slot,
		       int cool, int warm)
{
	unsigned char en[8], next[8], bank, req, subtype, lo, hi;
	unsigned int i;
	int rc;

	if (!threshold_trial)
		return -EOPNOTSUPP;
	if (tm->saved || tm->stopping || tm->fault)
		return -EBUSY;
	if (slot < 1 || slot > 3)
		return -EINVAL;
	/* Preserve measurement-only behaviour on boards requiring the
	 * legacy optional external voltage votes until those are ported. */
	if (of_find_property(tm->dev->of_node,"hkadc_ldo-supply",NULL) ||
	    of_find_property(tm->dev->of_node,"hkadc_ok-supply",NULL))
		return -EOPNOTSUPP;
	rc = gts4l_tm_read(tm, 0x05, &subtype);
	if (rc)
		return rc;
	if (subtype == 0x22)
		return -EOPNOTSUPP;
	rc = gts4l_tm_read(tm, TM_BANK, &bank);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_REQ_EN, &req);
	if (rc)
		return rc;
	if (bank || req)
		return -EBUSY;
	for (i=0;i<8;i++) {
		rc = gts4l_tm_read(tm, TM_SLOT(i)+7, &en[i]);
		if (rc)
			return rc;
	}
	if (!gts4l_tm_bank_available(en) || gts4l_tm_measuring(en))
		return -EBUSY;
	rc = gts4l_tm_idle(tm);
	if (rc)
		return rc;
	for (i=0;i<8;i++) {
		rc = gts4l_tm_read(tm, TM_SLOT(slot)+i, &tm->original[i]);
		if (rc)
			return rc;
	}
	if (gts4l_tm_prepare(slot,cool,warm,tm->original,next))
		return -EINVAL;
	rc = gts4l_tm_read(tm, TM_DIG, &tm->dig);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_AVG, &tm->avg);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_TIMER, &tm->timer);
	if (rc)
		return rc;
	/* Original DT has zero decimation and averaging setup.
	 * Do not overwrite an unexplained nonzero averaging configuration. */
	if (tm->avg)
		return -EBUSY;
	if (!tm->irq_owned) {
		rc = devm_request_threaded_irq(tm->dev,tm->irq,NULL,
			gts4l_tm_irq,IRQF_TRIGGER_RISING|IRQF_ONESHOT,
			"gts4l-adc-tm",tm);
		if (rc)
			return rc;
		tm->irq_owned = true;
	}
	/* Status is examined only with IRQ ownership, on an idle bank.
	 * Do not arm over an unexplained latched event. */
	rc = gts4l_tm_read(tm, TM_LOW_STATUS, &lo);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_HIGH_STATUS, &hi);
	if (rc)
		return rc;
	if (lo || hi)
		return -EBUSY;
	tm->slot = slot;
	tm->saved = true;
	rc = gts4l_tm_write(tm, TM_DIG, 0);
	if (!rc)
		rc = gts4l_tm_write(tm, TM_TIMER,gts4l_tm_timer2(tm->timer));
	for (i=0;!rc && i<8;i++)
		rc = gts4l_tm_write(tm, TM_SLOT(slot)+i, next[i]);
	if (!rc)
		rc = gts4l_tm_write(tm, TM_BANK, TM_ENABLE);
	if (!rc)
		rc = gts4l_tm_write(tm, TM_REQ_EN, TM_ENABLE);
	/* Conversion request is a strobe, not a readback register. */
	if (!rc)
		rc = regmap_write(tm->map,tm->base+TM_REQ,TM_ENABLE);
	if (rc && gts4l_tm_restore(tm))
		gts4l_tm_fault(tm);
	return rc;
}
static ssize_t threshold_window_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	unsigned int slot;
	int cool,warm,rc;
	char extra;

	mutex_lock(&tm->lock);
	if (tm->stopping) {
		rc = -EBUSY;
	} else if (sysfs_streq(buf,"disarm")) {
		rc = gts4l_tm_restore(tm);
		if (rc)
			gts4l_tm_fault(tm);
	} else if (sscanf(buf,"%u %d %d %c",&slot,&cool,&warm,&extra)==3) {
		rc = gts4l_tm_arm(tm,slot,cool,warm);
	} else {
		rc = -EINVAL;
	}
	mutex_unlock(&tm->lock);
	return rc ? rc : count;
}
static DEVICE_ATTR_WO(threshold_window);
static ssize_t threshold_event_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	ssize_t n;

	mutex_lock(&tm->lock);
	n = scnprintf(buf,PAGE_SIZE,
		"enabled=%u armed=%u slot=%u last_slot=%u hit=%u events=%u fault=%u\n",
		threshold_trial,tm->saved,tm->slot,tm->last_slot,
		tm->last_hit,tm->events,tm->fault);
	mutex_unlock(&tm->lock);
	return n;
}
static DEVICE_ATTR_RO(threshold_event);
static int gts4l_tm_probe(''')
edit("\ttm->base = base;","\tmutex_init(&tm->lock);\n\ttm->dev = dev;\n\ttm->irq = platform_get_irq(pdev, 0);\n\tif (threshold_trial && tm->irq < 0)\n\t\treturn tm->irq;\n\ttm->base = base;")
edit("\tdev_info(dev, \"ADC-TM measurement and read-only bank configuration; no hardware trips configured\\n\");",r'''	rc = device_create_file(dev, &dev_attr_threshold_event);
	if (rc)
		goto remove_bank;
	rc = device_create_file(dev, &dev_attr_threshold_window);
	if (rc)
		goto remove_event;
	dev_info(dev, "ADC-TM measurement; explicit single-shot trial=%u\n",
		 threshold_trial);''')
edit("\treturn 0;\nunregister:\n\twhile (i--)", "\treturn 0;\nremove_event:\n\tdevice_remove_file(dev, &dev_attr_threshold_event);\nremove_bank:\n\tdevice_remove_file(dev, &dev_attr_bank_configuration);\nunregister:\n\twhile (i--)")
edit("\tdevice_remove_file(&pdev->dev, &dev_attr_bank_configuration);",r'''	device_remove_file(&pdev->dev, &dev_attr_threshold_window);
	mutex_lock(&tm->lock);
	tm->stopping = true;
	gts4l_tm_restore(tm);
	mutex_unlock(&tm->lock);
	if (tm->irq_owned)
		devm_free_irq(&pdev->dev, tm->irq, tm);
	device_remove_file(&pdev->dev, &dev_attr_threshold_event);
	device_remove_file(&pdev->dev, &dev_attr_bank_configuration);''')
edit("static const struct of_device_id gts4l_tm_match[]",r'''static void gts4l_tm_shutdown(struct platform_device *pdev)
{
	struct gts4l_tm *tm = platform_get_drvdata(pdev);

	mutex_lock(&tm->lock);
	tm->stopping = true;
	if (gts4l_tm_restore(tm))
		gts4l_tm_fault(tm);
	mutex_unlock(&tm->lock);
}
static const struct of_device_id gts4l_tm_match[]''')
edit("\t.remove = gts4l_tm_remove,","\t.remove = gts4l_tm_remove,\n\t.shutdown = gts4l_tm_shutdown,")
# Serialize configuration diagnostics with the native transaction as well.
edit("static ssize_t bank_configuration_show(", "static ssize_t gts4l_tm_bank_show(")
edit("static DEVICE_ATTR_RO(bank_configuration);",r'''static ssize_t bank_configuration_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	ssize_t rc;

	mutex_lock(&tm->lock);
	rc = gts4l_tm_bank_show(dev,attr,buf);
	mutex_unlock(&tm->lock);
	return rc;
}
static DEVICE_ATTR_RO(bank_configuration);''')
p.write_text(s)
print("M14d3b2b2 native opt-in single-shot ADC-TM transaction and threaded IRQ generated")
PY
# M14d3b2b3a: concurrent thermal windows, independent one-shot comparators.
# Preserve the previous single-window command; batch requests are atomic.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
thermal=root/"drivers/thermal"
p=thermal/"gts4l-adc-tm-policy.h"
s=p.read_text()
assert s.count("#endif\n")==1
s=s.replace("#endif\n",r'''/* Clear only a comparator actually enabled and reported for this slot.
 * Stop its measurement when both comparators are disabled. */
static inline unsigned char gts4l_tm_after_hit(unsigned char en,
	unsigned int hit)
{
	unsigned char next = en & ~(hit & (GTS4L_TM_LOW|GTS4L_TM_HIGH));

	if (!(next & (GTS4L_TM_LOW|GTS4L_TM_HIGH)))
		next &= ~GTS4L_TM_MEAS;
	return next;
}
static inline unsigned int gts4l_tm_hits(unsigned int slots,
	unsigned int lo, unsigned int hi, const unsigned char en[8])
{
	unsigned int i, hits=0;

	for (i=1;i<=3;i++)
		if (slots & (1U<<i))
			hits |= gts4l_tm_pending(i,lo,hi,en[i]) << (2*i);
	return hits;
}
#endif
''')
p.write_text(s)
p=thermal/"gts4l-adc-tm-measure.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
def replace_func(a,b,code):
    global s
    assert s.count(a)==1 and s.count(b)==1,(a,b)
    start=s.index(a)
    end=s.index(b,start)
    s=s[:start]+code+s[end:]
edit("unsigned int slot, last_slot, last_hit, events;\n\tunsigned char original[8], dig, avg, timer;",
r'''unsigned int slots, active, last_slot, last_hit, events;
	unsigned int hits[4], slot_events[4];
	unsigned char original[4][8], dig, avg, timer;''')
edit("/* Experimental opt-in; do not claim IRQs or modify the bank on probe.\n * The bank must initially be entirely idle, including thermal slots.\n * One slot per transaction, one notification per threshold window.\n * No assumption that reading status clears it: never write status. */",
r'''/* Experimental opt-in; do not claim IRQs or modify the bank on probe.
 * Initially idle bank; one atomic batch of up to three thermal windows.
 * Each comparator is masked after its crossing, independently.
 * No assumption that reading status clears it: never write status. */''')
edit("int rc, i;\n\n\tif (!tm->saved)", "int rc, i, slot;\n\n\tif (!tm->saved)")
edit("for (i=0;i<8;i++) {\n\t\trc = gts4l_tm_write(tm, TM_SLOT(tm->slot)+i, tm->original[i]);\n\t\tif (rc)\n\t\t\tgoto fail;\n\t}",
r'''for (slot=1;slot<=3;slot++) {
		if (!(tm->slots & BIT(slot)))
			continue;
		for (i=0;i<8;i++) {
			rc = gts4l_tm_write(tm, TM_SLOT(slot)+i,
					       tm->original[slot][i]);
			if (rc)
				goto fail;
		}
	}''')
edit("tm->slot = 0;", "tm->slots = 0;\n\ttm->active = 0;")
replace_func("static irqreturn_t gts4l_tm_irq(", "static int gts4l_tm_arm(",r'''static irqreturn_t gts4l_tm_irq(int irq, void *data)
{
	struct gts4l_tm *tm = data;
	unsigned char lo, hi, en[8] = {0}, next;
	unsigned int slot, hits, hit, notify = 0;
	int rc;

	mutex_lock(&tm->lock);
	if (!tm->saved || tm->stopping || tm->fault)
		goto out;
	rc = gts4l_tm_read(tm, TM_LOW_STATUS, &lo);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_HIGH_STATUS, &hi);
	if (rc)
		goto fault;
	for (slot=1;slot<=3;slot++) {
		if (!(tm->active & BIT(slot)))
			continue;
		rc = gts4l_tm_read(tm, TM_SLOT(slot)+7, &en[slot]);
		if (rc)
			goto fault;
	}
	hits = gts4l_tm_hits(tm->active,lo,hi,en);
	for (slot=1;slot<=3;slot++) {
		hit = (hits >> (2*slot)) & 3;
		if (!hit)
			continue;
		tm->last_slot = slot;
		tm->last_hit = hit;
		tm->hits[slot] = hit;
		tm->events++;
		tm->slot_events[slot]++;
		notify |= BIT(slot);
		/* Mask only the triggered comparator(s); the other slots
		 * and the opposite comparator remain armed. */
		next = gts4l_tm_after_hit(en[slot],hit);
		rc = gts4l_tm_write(tm,TM_SLOT(slot)+7,next);
		if (rc)
			goto fault;
		if (!(next & GTS4L_TM_MEAS))
			tm->active &= ~BIT(slot);
	}
	if (!tm->active && gts4l_tm_restore(tm))
		gts4l_tm_fault(tm);
	goto out;
fault:
	gts4l_tm_restore(tm);
	gts4l_tm_fault(tm);
out:
	mutex_unlock(&tm->lock);
	if (notify)
		sysfs_notify(&tm->dev->kobj,NULL,"threshold_event");
	for (slot=1;slot<=3;slot++) {
		if (!(notify & BIT(slot)))
			continue;
		/* Original Samsung ADC-TM thermal-client wakeup surface. */
		sysfs_notify(&tm->sensor[slot-1].zone->device.kobj,NULL,"type");
		thermal_zone_device_update(tm->sensor[slot-1].zone,
					   THERMAL_TRIP_VIOLATED);
	}
	return IRQ_HANDLED;
}
''')
replace_func("static int gts4l_tm_arm(", "static ssize_t threshold_window_store(",r'''static int gts4l_tm_arm(struct gts4l_tm *tm, unsigned int slots,
		       const int cool[4], const int warm[4])
{
	unsigned char en[8], next[4][8], bank, req, subtype, lo, hi;
	unsigned int i, slot;
	int rc;

	if (!threshold_trial)
		return -EOPNOTSUPP;
	if (tm->saved || tm->stopping || tm->fault)
		return -EBUSY;
	if (!slots || (slots & ~GTS4L_TM_THERMAL_SLOTS))
		return -EINVAL;
	if (of_find_property(tm->dev->of_node,"hkadc_ldo-supply",NULL) ||
	    of_find_property(tm->dev->of_node,"hkadc_ok-supply",NULL))
		return -EOPNOTSUPP;
	rc = gts4l_tm_read(tm, 0x05, &subtype);
	if (rc)
		return rc;
	if (subtype == 0x22)
		return -EOPNOTSUPP;
	rc = gts4l_tm_read(tm, TM_BANK, &bank);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_REQ_EN, &req);
	if (rc)
		return rc;
	if (bank || req)
		return -EBUSY;
	for (i=0;i<8;i++) {
		rc = gts4l_tm_read(tm, TM_SLOT(i)+7, &en[i]);
		if (rc)
			return rc;
	}
	if (!gts4l_tm_bank_available(en) || gts4l_tm_measuring(en))
		return -EBUSY;
	rc = gts4l_tm_idle(tm);
	if (rc)
		return rc;
	/* Validate and snapshot every selected slot before any writes. */
	for (slot=1;slot<=3;slot++) {
		if (!(slots & BIT(slot)))
			continue;
		for (i=0;i<8;i++) {
			rc = gts4l_tm_read(tm,TM_SLOT(slot)+i,
					      &tm->original[slot][i]);
			if (rc)
				return rc;
		}
		if (gts4l_tm_prepare(slot,cool[slot],warm[slot],
				     tm->original[slot],next[slot]))
			return -EINVAL;
	}
	rc = gts4l_tm_read(tm, TM_DIG, &tm->dig);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_AVG, &tm->avg);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_TIMER, &tm->timer);
	if (rc)
		return rc;
	if (tm->avg)
		return -EBUSY;
	if (!tm->irq_owned) {
		rc = devm_request_threaded_irq(tm->dev,tm->irq,NULL,
			gts4l_tm_irq,IRQF_TRIGGER_RISING|IRQF_ONESHOT,
			"gts4l-adc-tm",tm);
		if (rc)
			return rc;
		tm->irq_owned = true;
	}
	rc = gts4l_tm_read(tm, TM_LOW_STATUS, &lo);
	if (!rc)
		rc = gts4l_tm_read(tm, TM_HIGH_STATUS, &hi);
	if (rc)
		return rc;
	if (lo || hi)
		return -EBUSY;
	tm->slots = slots;
	tm->active = slots;
	tm->saved = true;
	rc = gts4l_tm_write(tm, TM_DIG, 0);
	if (!rc)
		rc = gts4l_tm_write(tm, TM_TIMER,gts4l_tm_timer2(tm->timer));
	/* Program all threshold blocks before enabling any measurement. */
	for (slot=1;!rc && slot<=3;slot++) {
		if (!(slots & BIT(slot)))
			continue;
		for (i=0;!rc && i<7;i++)
			rc = gts4l_tm_write(tm,TM_SLOT(slot)+i,next[slot][i]);
	}
	for (slot=1;!rc && slot<=3;slot++)
		if (slots & BIT(slot))
			rc = gts4l_tm_write(tm,TM_SLOT(slot)+7,next[slot][7]);
	if (!rc)
		rc = gts4l_tm_write(tm, TM_BANK, TM_ENABLE);
	if (!rc)
		rc = gts4l_tm_write(tm, TM_REQ_EN, TM_ENABLE);
	if (!rc)
		rc = regmap_write(tm->map,tm->base+TM_REQ,TM_ENABLE);
	if (rc && gts4l_tm_restore(tm))
		gts4l_tm_fault(tm);
	return rc;
}
''')
replace_func("static ssize_t threshold_window_store(", "static DEVICE_ATTR_WO(threshold_window);",r'''static ssize_t threshold_window_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	unsigned int slot, slots=0;
	int cool[4]={0},warm[4]={0},c,w,rc=-EINVAL,n;
	const char *p=buf;
	unsigned int i;

	mutex_lock(&tm->lock);
	if (tm->stopping) {
		rc = -EBUSY;
	} else if (sysfs_streq(buf,"disarm")) {
		rc = gts4l_tm_restore(tm);
		if (rc)
			gts4l_tm_fault(tm);
	} else {
		/* One to three whitespace-separated triples. %n includes
		 * trailing whitespace and rejects any unparsed suffix. */
		for (i=0;i<3;i++) {
			n=0;
			if (sscanf(p,"%u %d %d %n",&slot,&c,&w,&n)!=3 ||
			    n<=0 || slot<1 || slot>3 || (slots & BIT(slot)))
				goto out;
			slots |= BIT(slot);
			cool[slot]=c;
			warm[slot]=w;
			p+=n;
			if (!*p) {
				rc=gts4l_tm_arm(tm,slots,cool,warm);
				goto out;
			}
		}
	}
out:
	mutex_unlock(&tm->lock);
	return rc ? rc : count;
}
''')
# Linux kernel vsscanf %n handling after whitespace at end needs explicit check.
# Use %n immediately after third integer and manually skip whitespace.
edit("#include <linux/delay.h>","#include <linux/delay.h>\n#include <linux/ctype.h>\n#include <linux/pm.h>")
edit("/* One to three whitespace-separated triples. %n includes\n\t\t * trailing whitespace and rejects any unparsed suffix. */","/* One to three whitespace-separated triples; reject suffixes. */")
edit('sscanf(p,"%u %d %d %n",&slot,&c,&w,&n)', 'sscanf(p,"%u %d %d%n",&slot,&c,&w,&n)')
edit("p+=n;\n\t\t\tif (!*p)", "p+=n;\n\t\t\twhile (isspace(*p))\n\t\t\t\tp++;\n\t\t\tif (!*p)")
edit('"enabled=%u armed=%u slot=%u last_slot=%u hit=%u events=%u fault=%u\\n",\n\t\tthreshold_trial,tm->saved,tm->slot,tm->last_slot,\n\t\ttm->last_hit,tm->events,tm->fault);',
r'''"enabled=%u armed=%u slots=%02x active=%02x last_slot=%u hit=%u events=%u fault=%u\n"
		"slot1_hit=%u slot1_events=%u slot2_hit=%u slot2_events=%u slot3_hit=%u slot3_events=%u\n",
		threshold_trial,tm->saved,tm->slots,tm->active,tm->last_slot,
		tm->last_hit,tm->events,tm->fault,tm->hits[1],tm->slot_events[1],
		tm->hits[2],tm->slot_events[2],tm->hits[3],tm->slot_events[3]);''')
edit("ADC-TM measurement; explicit single-shot trial=%u", "ADC-TM measurement; explicit multi-slot trial=%u")
# No wake/retention assumptions: reject system suspend while the trial owns
# a bank. A later milestone must replace this with real suspend/wake policy.
edit("static const struct of_device_id gts4l_tm_match[]",r'''static int gts4l_tm_suspend(struct device *dev)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	int rc;

	mutex_lock(&tm->lock);
	rc = tm->saved ? -EBUSY : 0;
	mutex_unlock(&tm->lock);
	return rc;
}
static const struct dev_pm_ops gts4l_tm_pm = {
	.suspend = gts4l_tm_suspend,
};
static const struct of_device_id gts4l_tm_match[]''')
edit('.name = "gts4l-adc-tm-measure",','.name = "gts4l-adc-tm-measure",\n\t\t.pm = &gts4l_tm_pm,')
p.write_text(s)
(dest/"m14d3b2b3a-multi-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	unsigned int mask,lo,hi,slot,hit,expected,byte;
	unsigned char en[8],next;
	for (byte=0;byte<256;byte++)
		for (hit=0;hit<4;hit++) {
			next=gts4l_tm_after_hit(byte,hit);
			expected=byte & ~hit;
			if (!(expected & 3))
				expected &= ~0x80;
			assert(next==expected);
			assert((next & 0x7c)==(byte & 0x7c));
		}
	for (mask=0;mask<16;mask++)
		for (lo=0;lo<256;lo++)
			for (hi=0;hi<256;hi++) {
				expected=0;
				for (slot=0;slot<8;slot++)
					en[slot]=0x83;
				for (slot=1;slot<=3;slot++)
					if (mask & (1U<<slot))
						expected |= (((lo>>slot)&1) |
							(((hi>>slot)&1)<<1)) << (2*slot);
				assert(gts4l_tm_hits(mask,lo,hi,en)==expected);
				en[1]=0x82; en[2]=0x81; en[3]=0x03;
				assert(gts4l_tm_hits(mask,lo,hi,en)==
				       (expected & ((2U<<2)|(1U<<4))));
			}
	puts("M14d3b2b3a multi-slot dispatch and independent comparator masking passed");
	return 0;
}
''')
print("M14d3b2b3a native atomic multi-slot request and per-comparator interrupt masking generated")
PY
cc -O2 -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3b2b3a-multi-test.c" -o "$dest/m14d3b2b3a-multi-test"
"$dest/m14d3b2b3a-multi-test" | tee "$dest/m14d3b2b3a-multi-test.log"
# M14d3b2b3b1: explicit independent comparator control for measuring slots.
# No status reads in the live control path: they might consume other events.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/thermal/thermal_core.c").read_text()
donor=(root/"drivers/thermal/thermal_sysfs.c").read_text()
for needle in ("trip_point_type_activate","activate_trip_type","configurable_hi","configurable_low"):
    assert needle in legacy,needle
assert "trip_point_type_activate" not in donor
(dest/"m14d3b2b3b1-abi.txt").write_text(
    "Samsung legacy: writable trip_point_N_type, enabled/disabled; configurable_hi/low.\n"
    "Donor: no trip_point_type_activate handler; native set_trip_temp is distinct.\n"
    "This stage uses a separate explicit diagnostic control, not legacy ABI emulation.\n")
thermal=root/"drivers/thermal"
p=thermal/"gts4l-adc-tm-policy.h"
s=p.read_text()
assert s.count("#endif\n")==1
s=s.replace("#endif\n",r'''/* Live comparator control is confined to a slot already measuring.
 * Enabling a comparator requires a fresh sample strictly on its safe side.
 * This does not establish that the peripheral's latched status is clear. */
static inline int gts4l_tm_control(unsigned int en, unsigned int bit,
	unsigned int enable, int raw, unsigned int threshold,
	unsigned char *next)
{
	if (bit != GTS4L_TM_LOW && bit != GTS4L_TM_HIGH)
		return -1;
	if (!(en & GTS4L_TM_MEAS) || !(en & 3))
		return -1;
	if (enable) {
		if (!(en & bit) &&
		    (raw < 0 || raw > 0x7fff || threshold > 0x7fff ||
		     (bit == GTS4L_TM_LOW && (unsigned int)raw <= threshold) ||
		     (bit == GTS4L_TM_HIGH && (unsigned int)raw >= threshold)))
			return -1;
		*next = en | bit;
	} else {
		*next = gts4l_tm_after_hit(en,bit);
	}
	return 0;
}
#endif
''')
p.write_text(s)
p=thermal/"gts4l-adc-tm-measure.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("static DEVICE_ATTR_WO(threshold_window);",r'''static DEVICE_ATTR_WO(threshold_window);
/* Caller holds bank lock. Only the selected slot EN byte may change.
 * Do not restart a stopped slot or the global bank in this trial. */
static int gts4l_tm_control_live(struct gts4l_tm *tm, unsigned int slot,
				unsigned int bit, bool enable)
{
	unsigned char en, next, lsb, msb;
	unsigned int offset, threshold=0;
	int raw=0, rc;

	if (!threshold_trial)
		return -EOPNOTSUPP;
	if (tm->stopping || tm->fault || !tm->saved)
		return -EBUSY;
	if (slot<1 || slot>3 ||
	    (bit != GTS4L_TM_LOW && bit != GTS4L_TM_HIGH))
		return -EINVAL;
	if (!(tm->active & BIT(slot)))
		return -EAGAIN;
	rc = gts4l_tm_read(tm, TM_SLOT(slot)+7, &en);
	if (rc)
		return rc;
	if (enable && !(en & bit)) {
		offset = bit == GTS4L_TM_LOW ? 1 : 3;
		rc = gts4l_tm_read(tm, TM_SLOT(slot)+offset, &lsb);
		if (!rc)
			rc = gts4l_tm_read(tm, TM_SLOT(slot)+offset+1, &msb);
		if (rc)
			return rc;
		threshold = lsb | (msb<<8);
		rc = iio_read_channel_raw(tm->sensor[slot-1].adc,&raw);
		if (rc != IIO_VAL_INT)
			return rc < 0 ? rc : -EIO;
	}
	if (gts4l_tm_control(en,bit,enable,raw,threshold,&next))
		return -EAGAIN;
	if (next == en)
		return 0;
	rc = gts4l_tm_write(tm, TM_SLOT(slot)+7, next);
	if (rc) {
		gts4l_tm_restore(tm);
		gts4l_tm_fault(tm);
		return rc;
	}
	if (!(next & GTS4L_TM_MEAS))
		tm->active &= ~BIT(slot);
	if (!tm->active) {
		rc = gts4l_tm_restore(tm);
		if (rc)
			gts4l_tm_fault(tm);
	}
	return rc;
}
static ssize_t threshold_control_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	struct gts4l_tm *tm = dev_get_drvdata(dev);
	unsigned int slot, bit;
	char direction[8], action[8], extra;
	bool enable;
	int rc;

	if (sscanf(buf,"%1u %7s %7s %c",&slot,direction,action,&extra)!=3)
		return -EINVAL;
	if (!strcmp(direction,"warm"))
		bit = GTS4L_TM_LOW;
	else if (!strcmp(direction,"cool"))
		bit = GTS4L_TM_HIGH;
	else
		return -EINVAL;
	if (!strcmp(action,"enable"))
		enable = true;
	else if (!strcmp(action,"disable"))
		enable = false;
	else
		return -EINVAL;
	mutex_lock(&tm->lock);
	rc = gts4l_tm_control_live(tm,slot,bit,enable);
	mutex_unlock(&tm->lock);
	return rc ? rc : count;
}
static DEVICE_ATTR_WO(threshold_control);''')
edit("\tdev_info(dev, \"ADC-TM measurement; explicit multi-slot trial=%u\\n\",",r'''	rc = device_create_file(dev, &dev_attr_threshold_control);
	if (rc)
		goto remove_window;
	dev_info(dev, "ADC-TM measurement; explicit multi-slot trial=%u\n",''')
edit("remove_event:\n\tdevice_remove_file(dev, &dev_attr_threshold_event);","remove_window:\n\tdevice_remove_file(dev, &dev_attr_threshold_window);\nremove_event:\n\tdevice_remove_file(dev, &dev_attr_threshold_event);")
edit("\tdevice_remove_file(&pdev->dev, &dev_attr_threshold_window);","\tdevice_remove_file(&pdev->dev, &dev_attr_threshold_control);\n\tdevice_remove_file(&pdev->dev, &dev_attr_threshold_window);")
p.write_text(s)
(dest/"m14d3b2b3b1-control-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	unsigned int en,bit,enable,i,expected;
	int raw[]={-1,0,999,1000,1001,32767,32768};
	unsigned char next;
	int valid,rc;
	for (en=0;en<256;en++)
		for (bit=0;bit<4;bit++)
			for (enable=0;enable<2;enable++)
				for (i=0;i<sizeof(raw)/sizeof(raw[0]);i++) {
					valid=(bit==1 || bit==2) &&
					      (en&128) && (en&3);
					if (enable && !(en&bit))
						valid=valid && raw[i]>=0 && raw[i]<=32767 &&
						      (bit==1 ? raw[i]>1000 : raw[i]<1000);
					next=0xa5;
					rc=gts4l_tm_control(en,bit,enable,raw[i],1000,&next);
					assert(!rc==!!valid);
					if (!valid) {
						assert(next==0xa5);
						continue;
					}
					expected=enable ? en|bit : en&~bit;
					if (!(expected&3))
						expected &= ~128U;
					assert(next==expected);
					assert((next&0x7c)==(en&0x7c));
				}
	assert(gts4l_tm_control(0x82,1,1,32767,32768,&next));
	assert(gts4l_tm_control(0x81,2,1,0,32768,&next));
	puts("M14d3b2b3b1 independent comparator policy: 14336 matrix cases plus 2 bounds passed");
	return 0;
}
''')
print("M14d3b2b3b1 explicit live comparator control and legacy ABI inventory generated")
PY
cc -O2 -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3b2b3b1-control-test.c" -o "$dest/m14d3b2b3b1-control-test"
"$dest/m14d3b2b3b1-control-test" | tee "$dest/m14d3b2b3b1-control-test.log"
# M14d3b2b3b2: driver-local Samsung trip sysfs compatibility.
# Keep native thermal core and temperature units unchanged.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys
root,old,dest=map(Path,sys.argv[1:])
thermal=root/"drivers/thermal"
legacy=(old/"drivers/thermal/thermal_core.c").read_text()
common=(old/"drivers/hwmon/qpnp-adc-common.c").read_text()
hdr=(old/"include/linux/qpnp/qpnp-adc.h").read_text()
assert "ADC_TM_TRIP_HIGH_WARM = 0" in hdr
assert "ADC_TM_TRIP_LOW_COOL," in hdr
assert 'return sprintf(buf, "configurable_hi\\n");' in legacy
assert 'return sprintf(buf, "configurable_low\\n");' in legacy
assert "param->low_thr_temp, &param->low_thr_voltage" in common
p=thermal/"gts4l-adc-tm-policy.h"
s=p.read_text()
assert s.count("#endif\n")==1
s=s.replace("#endif\n",r'''/* Legacy trip values are signed whole Celsius, not native mC.
 * Unconfigured endpoints are never armed. */
static inline int gts4l_tm_legacy_code(int c, unsigned int *raw)
{
	if (c < -40 || c > 125)
		return -1;
	return gts4l_tm_mc_to_raw(c*1000,raw);
}
static inline int gts4l_tm_legacy_block(unsigned int slot,
	int cool, int warm, unsigned int mask,
	const unsigned char old[8], unsigned char next[8])
{
	static const unsigned char channels[]={0x4d,0x51,0x4c};
	unsigned int lo=0, hi=0;
	unsigned char b[8];
	unsigned int i;

	if (slot<1 || slot>3 || !mask || (mask&~3U))
		return -1;
	if ((mask&1) && gts4l_tm_legacy_code(warm,&lo))
		return -1;
	if ((mask&2) && gts4l_tm_legacy_code(cool,&hi))
		return -1;
	if (mask==3 && (cool>=warm || lo>=hi))
		return -1;
	for (i=0;i<8;i++)
		b[i]=old[i];
	b[0]=channels[slot-1];
	if (mask&1) {
		b[1]=lo&255; b[2]=lo>>8;
	}
	if (mask&2) {
		b[3]=hi&255; b[4]=hi>>8;
	}
	b[5]=1;
	b[6]=(old[6]&0xc0)|0x12;
	b[7]=(old[7]&0x7c)|0x80|mask;
	for (i=0;i<8;i++)
		next[i]=b[i];
	return 0;
}
#endif
''')
p.write_text(s)
p=thermal/"gts4l-adc-tm-measure.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("struct gts4l_tm_sensor {\n\tstruct iio_channel *adc;",r'''struct gts4l_tm;
struct gts4l_tm_sensor {
	struct gts4l_tm *tm;
	unsigned int slot;
	int trip[2];
	unsigned int valid, requested;
	bool mode;
	struct iio_channel *adc;''')
edit("bool irq_owned, irq_disabled, stopping, saved, fault;","bool irq_owned, irq_disabled, stopping, saved, fault, legacy_owner;")
# Extend the existing transaction encoder, retaining the diagnostic path.
edit("const int cool[4], const int warm[4])","const int cool[4], const int warm[4],\n\t\t       const unsigned int masks[4])")
edit("if (gts4l_tm_prepare(slot,cool[slot],warm[slot],\n\t\t\t\t     tm->original[slot],next[slot]))\n\t\t\treturn -EINVAL;",r'''if (masks) {
			if (gts4l_tm_legacy_block(slot,cool[slot],warm[slot],
					masks[slot],tm->original[slot],next[slot]))
				return -EINVAL;
		} else if (gts4l_tm_prepare(slot,cool[slot],warm[slot],
					    tm->original[slot],next[slot])) {
			return -EINVAL;
		}''')
edit("rc=gts4l_tm_arm(tm,slots,cool,warm);","rc=gts4l_tm_arm(tm,slots,cool,warm,NULL);")
# Keep diagnostic and legacy clients from manipulating each other's bank.
edit("if (tm->stopping) {\n\t\trc = -EBUSY;\n\t} else if (sysfs_streq(buf,\"disarm\"))","if (tm->stopping || tm->legacy_owner) {\n\t\trc = -EBUSY;\n\t} else if (sysfs_streq(buf,\"disarm\"))")
edit("rc = gts4l_tm_control_live(tm,slot,bit,enable);","rc = tm->legacy_owner ? -EBUSY :\n\t\tgts4l_tm_control_live(tm,slot,bit,enable);")
# Synchronize one-shot requests with IRQ masking before notification.
edit("tm->hits[slot] = hit;","tm->hits[slot] = hit;\n\t\tif (tm->legacy_owner)\n\t\t\ttm->sensor[slot-1].requested &= ~hit;")
# On any hardware fault clear requested software state, not configured values.
edit("static void gts4l_tm_fault(struct gts4l_tm *tm)\n{\n\ttm->fault = true;",r'''static void gts4l_tm_fault(struct gts4l_tm *tm)
{
	unsigned int i;

	tm->fault = true;
	if (tm->legacy_owner)
		for (i=0;i<3;i++)
			tm->sensor[i].requested=0;''')
edit("static DEVICE_ATTR_WO(threshold_control);",r'''static DEVICE_ATTR_WO(threshold_control);
/* Legacy attributes live on the thermal zone device, not the PMIC parent.
 * Native zone has zero core-managed trips: no fabricated critical trips,
 * and no shared thermal core changes. All stores serialize on bank lock. */
static int gts4l_tm_legacy_apply(struct gts4l_tm *tm)
{
	int cool[4]={0},warm[4]={0},rc;
	unsigned int masks[4]={0},slots=0,i,raw;
	struct gts4l_tm_sensor *sensor;

	if (!threshold_trial)
		return -EOPNOTSUPP;
	if (tm->stopping || tm->fault || (tm->saved && !tm->legacy_owner))
		return -EBUSY;
	for (i=1;i<=3;i++) {
		sensor=&tm->sensor[i-1];
		if (!sensor->mode || !sensor->requested)
			continue;
		masks[i]=sensor->requested;
		warm[i]=sensor->trip[0];
		cool[i]=sensor->trip[1];
		if ((masks[i]&~sensor->valid) ||
		    ((masks[i]&1) && gts4l_tm_legacy_code(warm[i],&raw)) ||
		    ((masks[i]&2) && gts4l_tm_legacy_code(cool[i],&raw)) ||
		    (masks[i]==3 && cool[i]>=warm[i]))
			return -EINVAL;
		slots |= BIT(i);
	}
	/* Conservative stop/restore/reconfigure, not live threshold writes.
	 * On failure, stop monitoring and latch the fault rather than claiming
	 * that old requests remain armed. Existing windows may be interrupted. */
	tm->legacy_owner=true;
	rc=gts4l_tm_restore(tm);
	if (!rc && slots)
		rc=gts4l_tm_arm(tm,slots,cool,warm,masks);
	if (rc)
		gts4l_tm_fault(tm);
	if (!slots && !rc)
		tm->legacy_owner=false;
	return rc;
}
static ssize_t legacy_trip_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct thermal_zone_device *tz=container_of(dev,struct thermal_zone_device,device);
	struct gts4l_tm_sensor *sensor=tz->devdata;
	struct gts4l_tm *tm=sensor->tm;
	unsigned int trip;
	ssize_t rc;

	if (sscanf(attr->attr.name,"trip_point_%u_",&trip)!=1 || trip>1)
		return -EINVAL;
	if (strstr(attr->attr.name,"_type"))
		return scnprintf(buf,PAGE_SIZE,"%s\n",
				trip ? "configurable_low" : "configurable_hi");
	mutex_lock(&tm->lock);
	rc=(sensor->valid & BIT(trip)) ?
		scnprintf(buf,PAGE_SIZE,"%d\n",sensor->trip[trip]) : -ENODATA;
	mutex_unlock(&tm->lock);
	return rc;
}
static ssize_t legacy_trip_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	struct thermal_zone_device *tz=container_of(dev,struct thermal_zone_device,device);
	struct gts4l_tm_sensor *sensor=tz->devdata;
	struct gts4l_tm *tm=sensor->tm;
	unsigned int trip,raw,old_valid,old_requested;
	int c=0,old_temp,rc=0;
	bool type,enable=false;

	if (sscanf(attr->attr.name,"trip_point_%u_",&trip)!=1 || trip>1)
		return -EINVAL;
	type=!!strstr(attr->attr.name,"_type");
	if (type) {
		if (sysfs_streq(buf,"enabled"))
			enable=true;
		else if (!sysfs_streq(buf,"disabled"))
			return -EINVAL;
	} else if (kstrtoint(buf,10,&c) || gts4l_tm_legacy_code(c,&raw)) {
		return -EINVAL;
	}
	mutex_lock(&tm->lock);
	if (!threshold_trial) {
		rc=-EOPNOTSUPP;
		goto out;
	}
	if (tm->fault || tm->stopping || (tm->saved && !tm->legacy_owner)) {
		rc=-EBUSY;
		goto out;
	}
	old_temp=sensor->trip[trip];
	old_valid=sensor->valid;
	old_requested=sensor->requested;
	if (type) {
		if (enable && !(sensor->valid & BIT(trip))) {
			rc=-ENODATA;
			goto out;
		}
		if (enable)
			sensor->requested |= BIT(trip);
		else
			sensor->requested &= ~BIT(trip);
	} else {
		sensor->trip[trip]=c;
		sensor->valid |= BIT(trip);
	}
	if (sensor->requested==3 && sensor->trip[1]>=sensor->trip[0]) {
		sensor->trip[trip]=old_temp;
		sensor->valid=old_valid;
		sensor->requested=old_requested;
		rc=-EINVAL;
		goto out;
	}
	if (sensor->mode && (type || (sensor->requested & BIT(trip)))) {
		rc=gts4l_tm_legacy_apply(tm);
		if (rc && !tm->fault) {
			sensor->trip[trip]=old_temp;
			sensor->valid=old_valid;
			sensor->requested=old_requested;
		}
	}
out:
	mutex_unlock(&tm->lock);
	return rc ? rc : count;
}
static ssize_t legacy_mode_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct thermal_zone_device *tz=container_of(dev,struct thermal_zone_device,device);
	struct gts4l_tm_sensor *sensor=tz->devdata;
	ssize_t n;

	mutex_lock(&sensor->tm->lock);
	n=scnprintf(buf,PAGE_SIZE,"%s\n",sensor->mode?"enabled":"disabled");
	mutex_unlock(&sensor->tm->lock);
	return n;
}
static ssize_t legacy_mode_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	struct thermal_zone_device *tz=container_of(dev,struct thermal_zone_device,device);
	struct gts4l_tm_sensor *sensor=tz->devdata;
	struct gts4l_tm *tm=sensor->tm;
	bool mode,old_mode;
	int rc;

	if (sysfs_streq(buf,"enabled"))
		mode=true;
	else if (sysfs_streq(buf,"disabled"))
		mode=false;
	else
		return -EINVAL;
	mutex_lock(&tm->lock);
	old_mode=sensor->mode;
	sensor->mode=mode;
	rc=gts4l_tm_legacy_apply(tm);
	if (rc)
		sensor->mode=old_mode;
	mutex_unlock(&tm->lock);
	return rc ? rc : count;
}
static DEVICE_ATTR(trip_point_0_type,0644,legacy_trip_show,legacy_trip_store);
static DEVICE_ATTR(trip_point_1_type,0644,legacy_trip_show,legacy_trip_store);
static DEVICE_ATTR(trip_point_0_temp,0644,legacy_trip_show,legacy_trip_store);
static DEVICE_ATTR(trip_point_1_temp,0644,legacy_trip_show,legacy_trip_store);
static DEVICE_ATTR(mode,0644,legacy_mode_show,legacy_mode_store);
static struct attribute *gts4l_tm_legacy_attrs[]={
	&dev_attr_trip_point_0_type.attr, &dev_attr_trip_point_1_type.attr,
	&dev_attr_trip_point_0_temp.attr, &dev_attr_trip_point_1_temp.attr,
	&dev_attr_mode.attr,NULL
};
static const struct attribute_group gts4l_tm_legacy_group={
	.attrs=gts4l_tm_legacy_attrs,
};''')
# Publish groups only after all native zones are present. Roll back groups
# before unregistering zones; remove user access before freeing IRQ.
edit("int i, rc;\n\tu32 base;","int i, rc, groups=0;\n\tu32 base;")
edit("tm->sensor[i].adc = devm_iio_channel_get(dev, names[i]);","tm->sensor[i].tm=tm;\n\t\ttm->sensor[i].slot=i+1;\n\t\ttm->sensor[i].adc = devm_iio_channel_get(dev, names[i]);")
edit("\tdev_info(dev, \"ADC-TM measurement; explicit multi-slot trial=%u\\n\",",r'''	if (threshold_trial) {
		for (groups=0;groups<ARRAY_SIZE(names);groups++) {
			rc=sysfs_create_group(&tm->sensor[groups].zone->device.kobj,
					      &gts4l_tm_legacy_group);
			if (rc)
				goto remove_groups;
		}
	}
	dev_info(dev, "ADC-TM measurement; explicit multi-slot trial=%u\n",''')
edit("remove_window:\n\tdevice_remove_file(dev, &dev_attr_threshold_window);",r'''remove_groups:
	while (groups--)
		sysfs_remove_group(&tm->sensor[groups].zone->device.kobj,
				   &gts4l_tm_legacy_group);
	device_remove_file(dev,&dev_attr_threshold_control);
remove_window:
	device_remove_file(dev, &dev_attr_threshold_window);''')
edit("\tdevice_remove_file(&pdev->dev, &dev_attr_threshold_control);",r'''	if (threshold_trial)
		for (i=0;i<ARRAY_SIZE(tm->sensor);i++)
			sysfs_remove_group(&tm->sensor[i].zone->device.kobj,
					   &gts4l_tm_legacy_group);
	device_remove_file(&pdev->dev, &dev_attr_threshold_control);''')
p.write_text(s)
(dest/"m14d3b2b3b2-abi-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	unsigned int raw,slot,mask,i;
	int c;
	unsigned char old[8],next[8];
	memset(old,0xa5,8);
	for(c=-40;c<=125;c++) {
		assert(!gts4l_tm_legacy_code(c,&raw));
		for(slot=1;slot<=3;slot++) {
			assert(!gts4l_tm_legacy_block(slot,0,c,1,old,next));
			assert((unsigned int)(next[1]|next[2]<<8)==raw);
			assert(next[3]==old[3] && next[4]==old[4]);
			assert(next[7]==((old[7]&0x7c)|0x81));
			assert(!gts4l_tm_legacy_block(slot,c,0,2,old,next));
			assert((unsigned int)(next[3]|next[4]<<8)==raw);
			assert(next[1]==old[1] && next[2]==old[2]);
			assert(next[7]==((old[7]&0x7c)|0x82));
		}
	}
	assert(gts4l_tm_legacy_code(-41,&raw));
	assert(gts4l_tm_legacy_code(126,&raw));
	for(slot=0;slot<8;slot++)
		for(mask=0;mask<8;mask++) {
			memset(next,0x5a,8);
			if(slot<1 || slot>3 || mask<1 || mask>3) {
				assert(gts4l_tm_legacy_block(slot,0,50,mask,old,next));
				for(i=0;i<8;i++) assert(next[i]==0x5a);
			} else {
				assert(!gts4l_tm_legacy_block(slot,0,50,mask,old,next));
				assert((next[7]&0x83)==(0x80|mask));
			}
		}
	assert(gts4l_tm_legacy_block(1,50,0,3,old,next));
	assert(gts4l_tm_legacy_block(1,50,50,3,old,next));
	puts("M14d3b2b3b2 legacy Celsius and independent comparator encoding passed");
	return 0;
}
''')
print("M14d3b2b3b2 driver-local legacy trip and mode files generated")
PY
cc -O2 -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3b2b3b2-abi-test.c" -o "$dest/m14d3b2b3b2-abi-test"
"$dest/m14d3b2b3b2-abi-test" | tee "$dest/m14d3b2b3b2-abi-test.log"
# M14d3c: VPH measurement and original ICNSS voltage policy audit.
# Original Samsung disables VBATT by default; donor has no VBATT client.
# No slot-zero writes, WLAN firmware messages or changes to ICNSS lifecycle.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import sys,re
root,old,dest=map(Path,sys.argv[1:])
legacy=(old/"drivers/soc/qcom/icnss.c").read_text()
native=(root/"drivers/soc/qcom/icnss.c").read_text()
common=(old/"drivers/hwmon/qpnp-adc-common.c").read_text()
hdr=(old/"include/linux/qpnp/qpnp-adc.h").read_text()
for k,v in {"HIGH":3600000,"LOW":3450000,"GUARD":20000}.items():
    assert re.search(r"^#define\s+ICNSS_THRESHOLD_"+k+r"\s+"+str(v)+r"\b",legacy,re.M)
assert re.search(r"^#define\s+ICNSS_QUIRKS_DEFAULT\s+\(BIT\(VBATT_DISABLE\)",legacy,re.M)
for n in ("qpnp_adc_tm_channel_measure","qpnp_adc_tm_disable_chan_meas","wlfw_vbatt_send_sync_msg"):
    assert n in legacy and n not in native,n
assert re.search(r"qpnp_vadc_amux_scaling_ratio\[\]\s*=\s*\{\s*\{1,\s*1\},\s*\{1,\s*3\}",hdr)
for k,v in {"QPNP_VADC_HC_VREF_CODE":"0x4000","QPNP_VADC_HC_VDD_REFERENCE_MV":"1875","QPNP_VADC_HC_MAX_CODE":"0x7FFF"}.items():
    assert re.search(r"^#define\s+"+k+r"\s+"+v+r"\b",common,re.M|re.I)
for n in ("scale_voltage *= (adc_properties->adc_vdd_reference * 1000);","scale_voltage *= chan_properties->offset_gain_denominator;","low_thr = (param->low_thr/param->gain_den);","high_thr = (param->high_thr/param->gain_den);"):
    assert n in common,n
p=root/"drivers/thermal/gts4l-adc-tm-policy.h"
s=p.read_text()
assert s.count("#endif\n")==1
s=s.replace("#endif\n",r'''/* VPH_PWR: original HC unity ADC gain and external 1:3 prescale.
 * Match Samsung's integer rounding order, reject invalid codes. */
#define GTS4L_VPH_LOW_UV 3450000U
#define GTS4L_VPH_HIGH_UV 3600000U
#define GTS4L_VPH_GUARD_UV 20000U
static inline int gts4l_vph_raw_to_uv(int raw, unsigned int *uv)
{
	if (raw<0 || raw>0x7fff)
		return -1;
	*uv=(unsigned int)(((unsigned long long)raw*1875000)/16384)*3;
	return 0;
}
static inline int gts4l_vph_uv_to_raw(unsigned int uv, unsigned int *raw)
{
	unsigned long long code=(unsigned long long)(uv/3)*16384/1875000;
	if (code>0x7fff)
		return -1;
	*raw=(unsigned int)code;
	return 0;
}
/* Reproduce original ICNSS notification policy, not a firmware client.
 * Below/above limits request only the recovery comparator. */
static inline unsigned int gts4l_vph_window(unsigned int uv,
	unsigned int *low, unsigned int *high)
{
	if (uv<GTS4L_VPH_LOW_UV) {
		*low=0;
		*high=GTS4L_VPH_LOW_UV+GTS4L_VPH_GUARD_UV;
		return 2;
	}
	if (uv>GTS4L_VPH_HIGH_UV) {
		*low=GTS4L_VPH_HIGH_UV-GTS4L_VPH_GUARD_UV;
		*high=0;
		return 1;
	}
	*low=GTS4L_VPH_LOW_UV;
	*high=GTS4L_VPH_HIGH_UV;
	return 3;
}
#endif
''')
p.write_text(s)
p=root/"drivers/thermal/gts4l-adc-tm-measure.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
edit("struct gts4l_tm_sensor sensor[3];","struct iio_channel *vph;\n\tstruct gts4l_tm_sensor sensor[3];")
edit("static int gts4l_tm_probe(",r'''/* Fresh native VADC reading only: never touches ADC-TM slot zero. */
static ssize_t vph_voltage_uv_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct gts4l_tm *tm=dev_get_drvdata(dev);
	int raw,rc;
	unsigned int uv;

	rc=iio_read_channel_raw(tm->vph,&raw);
	if (rc!=IIO_VAL_INT)
		return rc<0 ? rc : -EIO;
	if (gts4l_vph_raw_to_uv(raw,&uv))
		return -ERANGE;
	return scnprintf(buf,PAGE_SIZE,"%u\n",uv);
}
static DEVICE_ATTR_RO(vph_voltage_uv);
static int gts4l_tm_probe(''')
edit('of_property_count_strings(dev->of_node, "io-channel-names") != 3','of_property_count_strings(dev->of_node, "io-channel-names") != 4')
edit("\t/* Resolve all three channels before publishing any thermal zones. */","\ttm->vph=devm_iio_channel_get(dev,\"vph_pwr\");\n\tif (IS_ERR(tm->vph))\n\t\treturn PTR_ERR(tm->vph);\n\t/* Resolve all three channels before publishing any thermal zones. */")
edit("\tdev_info(dev, \"ADC-TM measurement; explicit multi-slot trial=%u\\n\",",r'''	rc=device_create_file(dev,&dev_attr_vph_voltage_uv);
	if (rc)
		goto remove_groups;
	dev_info(dev, "ADC-TM measurement; explicit multi-slot trial=%u\n",''')
edit("\tdevice_remove_file(&pdev->dev, &dev_attr_threshold_control);","\tdevice_remove_file(&pdev->dev,&dev_attr_vph_voltage_uv);\n\tdevice_remove_file(&pdev->dev, &dev_attr_threshold_control);")
p.write_text(s)
(dest/"m14d3c-vph-test.c").write_text(r'''#include <assert.h>
#include <stdio.h>
#include "gts4l-adc-tm-policy.h"
int main(void)
{
	unsigned int raw,uv,lo,hi,mask,expected,reverse,last=0;
	int i;
	for(i=0;i<=32767;i++) {
		assert(!gts4l_vph_raw_to_uv(i,&uv));
		expected=(unsigned int)((unsigned long long)i*1875000/16384)*3;
		assert(uv==expected && uv>=last);
		assert(!gts4l_vph_uv_to_raw(uv,&reverse));
		assert(reverse<=(unsigned int)i && reverse+1>=(unsigned int)i);
		last=uv;
	}
	assert(gts4l_vph_raw_to_uv(-1,&uv));
	assert(gts4l_vph_raw_to_uv(32768,&uv));
	assert(gts4l_vph_uv_to_raw(0xffffffffU,&raw));
	for(uv=3400000;uv<=3650000;uv++) {
		mask=gts4l_vph_window(uv,&lo,&hi);
		if(uv<3450000) assert(mask==2 && lo==0 && hi==3470000);
		else if(uv>3600000) assert(mask==1 && lo==3580000 && hi==0);
		else assert(mask==3 && lo==3450000 && hi==3600000);
		if(mask&1) assert(!gts4l_vph_uv_to_raw(lo,&raw));
		if(mask&2) assert(!gts4l_vph_uv_to_raw(hi,&raw));
	}
	puts("M14d3c VPH 32768 raw codes, 250001 voltage policy cases and bounds passed");
	return 0;
}
''')
(dest/"m14d3c-icnss-audit.txt").write_text(
    "Samsung ICNSS VBATT_DISABLE default confirmed. Native donor has no VBATT client.\n"
    "Legacy VPH 0x83; prescale 1:3; ADC-TM slot 0; absolute calibration; settle 0.\n"
    "Legacy low/high/guard: 3450000/3600000/20000 microvolts.\n"
    "Native VADC read-only VPH diagnostic and host policy tests only. No firmware message or IRQ client.\n"
    "Slot zero remains reserved; optional firmware feature deferred pending runtime requirements.\n")
PY
cc -O2 -Wall -Wextra -Werror -I"$donor/drivers/thermal" "$dest/m14d3c-vph-test.c" -o "$dest/m14d3c-vph-test"
"$dest/m14d3c-vph-test" | tee "$dest/m14d3c-vph-test.log"
# Explicit board identity; do not import old ARM64 core Kconfig.
cat > "$donor/arch/arm64/Kconfig.gts4l" <<'KCONFIG'
config SEC_GTS4LWIFI_PROJECT
    bool "Samsung Galaxy Tab S4 Wi-Fi"
    depends on ARCH_MSM8998

config MACH_GTS4LWIFI_XX
    bool "SM-T830 open market"
    depends on SEC_GTS4LWIFI_PROJECT

config DRV_SAMSUNG
    bool "Samsung device driver support"
    depends on SEC_GTS4LWIFI_PROJECT

config SAMSUNG_PRODUCT_SHIP
    bool "Samsung production configuration"
    depends on DRV_SAMSUNG
KCONFIG
add_line arch/arm64/Kconfig 'source "arch/arm64/Kconfig.gts4l"'
link_kconfig drivers/input/touchscreen/Kconfig drivers/input/touchscreen/stm_fts1ba90a
link_kconfig drivers/input/touchscreen/Kconfig drivers/input/touchscreen/synaptics_dsx2
link_kconfig drivers/input/Kconfig drivers/input/wacom
add_line drivers/input/touchscreen/Makefile 'obj-$(CONFIG_TOUCHSCREEN_FTS1BA90A) += stm_fts1ba90a/'
add_line drivers/input/touchscreen/Makefile 'obj-$(CONFIG_TOUCHSCREEN_SYNAPTICS_I2C_DSX2) += synaptics_dsx2/'
add_line drivers/input/Makefile 'obj-$(CONFIG_INPUT_WACOM) += wacom/'
link_kconfig drivers/staging/Kconfig drivers/staging/samsung
add_line drivers/staging/Makefile 'obj-$(CONFIG_SEC_EXT) += samsung/'
link_kconfig drivers/Kconfig drivers/staging/samsung/sec_notifier
add_line drivers/Makefile 'obj-$(CONFIG_VBUS_NOTIFIER) += staging/samsung/sec_notifier/'
link_kconfig drivers/Kconfig drivers/battery_v2
link_kconfig drivers/Kconfig drivers/muic
link_kconfig drivers/Kconfig drivers/ccic
add_line drivers/Makefile 'obj-$(CONFIG_BATTERY_SAMSUNG_V2) += battery_v2/'
add_line drivers/Makefile 'obj-$(CONFIG_USE_MUIC) += muic/'
add_line drivers/Makefile 'obj-$(CONFIG_CCIC_NOTIFIER) += ccic/'
link_kconfig drivers/usb/Kconfig drivers/usb/notify
link_kconfig drivers/usb/Kconfig drivers/usb/manager
add_line drivers/usb/Makefile 'obj-$(CONFIG_USB_NOTIFY_LAYER) += notify/'
add_line drivers/usb/Makefile 'obj-$(CONFIG_USB_TYPEC_MANAGER_NOTIFIER) += manager/'
# Carry the S2MU004 PMIC registration, not a replacement power_supply core.
cat >> "$donor/drivers/mfd/Kconfig" <<'KCONFIG'

config MFD_S2MU004
    bool "Samsung S2MU004 interface PMIC"
    depends on I2C=y
    select MFD_CORE
KCONFIG
add_line drivers/mfd/Makefile 'obj-$(CONFIG_MFD_S2MU004) += s2mu004_core.o s2mu004_irq.o'
# Samsung panel compilation trial. The 4.14 MDSS implementation remains intact.
# Its Samsung callback/structure integration still requires explicit porting.
link_kconfig drivers/video/fbdev/msm/Kconfig drivers/video/fbdev/msm/samsung
add_line drivers/video/fbdev/msm/Makefile 'obj-$(CONFIG_FB_MSM_MDSS_SAMSUNG) += samsung/'
# Device trees are flattened and self-contained. Build only Wi-Fi DTBs.
mkdir -p "$donor/arch/arm64/boot/dts/samsung"
for rev in 02 04 06; do
    name="msm8998-sec-gts4lwifi-r$rev"
    cp "$samsung/arch/arm64/boot/dts/samsung/$name.dts" "$donor/arch/arm64/boot/dts/samsung/"
    # Add explicit extcon provider/consumer link and board polarity GPIO.
    python3 - "$donor/arch/arm64/boot/dts/samsung/$name.dts" <<'PY'
from pathlib import Path
import re, sys
p = Path(sys.argv[1])
s = p.read_text()
used = [int(x, 0) for x in re.findall(r"(?<![\w,])phandle\s*=\s*<(0x[0-9a-fA-F]+|\d+)>;", s)]
handle = max(used) + 1
pin = re.search(r'compatible = "qcom,msm8998-pinctrl";[^{}]*?\bphandle\s*=\s*<(0x[0-9a-fA-F]+|\d+)>;', s)
assert pin, p
anchor = 'compatible = "samsung,usb-notifier";'
assert s.count(anchor) == 1, p
s = s.replace(anchor, anchor + "\n\t\t\tphandle = <0x%x>;\n\t\t\tsamsung,polarity-gpio = <%s 38 0>;" % (handle,pin.group(1)))
anchor = 'compatible = "qcom,dwc-usb3-msm";'
assert s.count(anchor) == 1, p
s = s.replace(anchor, anchor + "\n\t\t\textcon = <0x%x>;" % handle)
p.write_text(s)
PY
    dtc -I dts -O dtb -o "$dest/$name.dtb" "$donor/arch/arm64/boot/dts/samsung/$name.dts" \
        2> "$dest/$name.dtc.log"
    fdtget -t s "$dest/$name.dtb" / model
    fdtget -t x "$dest/$name.dtb" / qcom,msm-id
    fdtget -t x "$dest/$name.dtb" / qcom,board-id
done
add_line arch/arm64/boot/dts/Makefile 'dts-dirs += samsung'
# The existing dts Makefile calculates subdir-y before its last line.
# Insert the Samsung directory before that assignment instead.
sed -i '/^dts-dirs += samsung$/d; /^subdir-y[[:space:]]*:=/i dts-dirs += samsung' \
    "$donor/arch/arm64/boot/dts/Makefile"
cat > "$donor/arch/arm64/boot/dts/samsung/Makefile" <<'MAKE'
dtb-$(CONFIG_SEC_GTS4LWIFI_PROJECT) += msm8998-sec-gts4lwifi-r02.dtb \
    msm8998-sec-gts4lwifi-r04.dtb msm8998-sec-gts4lwifi-r06.dtb
always := $(dtb-y)
MAKE
cp "$samsung/arch/arm64/configs/gts4lwifi_defconfig" "$donor/arch/arm64/configs/gts4lwifi_migration_defconfig"
# Use the donor's native 4.14 memory, scheduler, KGSL and ION implementations.
# Try its explicit pre-4.14 userspace compatibility settings.
cd "$donor"
export ARCH=arm64
export CROSS_COMPILE="$TOOLCHAIN/bin/aarch64-linux-gnu-"
test -x "${CROSS_COMPILE}gcc"
"${CROSS_COMPILE}gcc" --version | tee -a "$dest/manifest.txt"
# Preserve the imported source changes for reproducible review, without copying the kernel tree.
git add -A
git diff --cached --stat > "$dest/source-diff-stat.txt"
git diff --cached --name-status > "$dest/source-diff-files.txt"
make O="$out" HOSTCC="gcc -fcommon" gts4lwifi_migration_defconfig
scripts/config --file "$out/.config" \
    --enable ARCH_QCOM --enable ARCH_MSM8998 \
    --enable SEC_GTS4LWIFI_PROJECT --enable MACH_GTS4LWIFI_XX --enable DRV_SAMSUNG \
    --enable SEC_EXT --enable SEC_SYSFS --enable MFD_S2MU004 \
    --enable QCOM_KGSL --disable QCOM_KGSL_LEGACY --enable QCOM_KGSL_OLD_BINARIES_COMPAT \
    --enable ION --enable ION_LEGACY --enable ION_SYSTEM_HEAP \
    --enable FB_MSM --enable FB_MSM_MDSS --enable FB_MSM_MDSS_SAMSUNG \
    --enable PANEL_ANA38401_AMSA05RB01_WQXGA \
    --enable TOUCHSCREEN_FTS1BA90A --enable TOUCHSCREEN_SYNAPTICS_I2C_DSX2 \
    --enable INPUT_WACOM --enable EPEN_WACOM_W9019 \
    --enable MAILBOX --enable QCOM_APCS_IPC --enable HWSPINLOCK --enable HWSPINLOCK_QCOM \
    --enable QCOM_SMEM --enable QCOM_SMEM_STATE --enable RPMSG_QCOM_SMD \
    --enable RPMSG_QCOM_GLINK_SMEM --enable RPMSG_QCOM_GLINK_RPM --enable MSM_RPM_SMD \
    --enable QRTR --enable QRTR_SMD --enable QCOM_QMI_HELPERS \
    --enable MSM_QDSP6_APRV2_RPMSG --disable MSM_QDSP6_APRV3_RPMSG \
    --enable WCD9XXX_CODEC_CORE --enable MSM_CDC_PINCTRL --enable SND_HWDEP_ROUTING \
    --enable COMMON_CLK_QCOM --enable MSM_GCC_8998 --enable MSM_MMCC_8998 \
    --enable MSM_GPUCC_8998 --disable CLOCK_CPU_OSM --enable CLOCK_CPU_OSM_LEGACY \
    --enable QCOM_CLK_SMD_RPM --enable REGULATOR_RPM_SMD --enable QCOM_MDSS_PLL \
    --disable LTO --disable LTO_CLANG --enable LTO_NONE --disable CFI_CLANG \
    --disable SHADOW_CALL_STACK --disable INIT_STACK_ALL_ZERO --disable LD_DEAD_CODE_DATA_ELIMINATION \
    --enable EXTCON --enable MOTOR_S2MU004 \
    --enable USB --enable USB_GADGET --enable USB_DWC3 \
    --enable USB_DWC3_DUAL_ROLE --enable USB_DWC3_MSM \
    --disable USB_DWC3_QCOM --disable USB_DWC3_OF_SIMPLE \
    --enable HWMON --enable IIO --enable REGMAP_SPMI \
    --enable THERMAL --enable THERMAL_OF --enable THERMAL_TSENS --enable HOTPLUG_CPU --enable CPU_FREQ \
    --enable QCOM_SCM --set-val THERMAL_EMERGENCY_POWEROFF_DELAY_MS 1000 \
    --enable IKCONFIG --enable IKCONFIG_PROC --enable ZRAM \
    --disable ZSWAP --disable VNSWAP \
    --disable ARCH_ONEPLUS_CHEESEBURGER --disable ARCH_ONEPLUS_DUMPLING \
    --disable BUILD_QCOM_REFERENCE_PLATFORMS --disable BUILD_ARM64_APPENDED_DTB_IMAGE \
    --disable LOCALVERSION_AUTO --set-str LOCALVERSION "-gts4l-m18f"
# Aarch32 vDSO is optional for this compile-only test if no cross compiler is installed.
if command -v arm-linux-gnueabi-gcc >/dev/null; then
    export CROSS_COMPILE_ARM32=arm-linux-gnueabi-
elif command -v arm-linux-gnueabihf-gcc >/dev/null; then
    export CROSS_COMPILE_ARM32=arm-linux-gnueabihf-
else
    scripts/config --file "$out/.config" --disable COMPAT_VDSO
    echo 'compat_vdso=disabled for this trial: ARM32 toolchain unavailable' >> "$dest/manifest.txt"
fi
make O="$out" HOSTCC="gcc -fcommon" olddefconfig
# M15b: resolve the existing donor production memory configuration with
# the same Kconfig/toolchain, then adopt only the named native options.
# No code imports or changes to algorithms, thresholds, or Android LMK policy.
profile_out="$work/m15b-native-profile"
mkdir -p "$profile_out"
profile=arch/arm64/configs/msm8998_oneplus_android_defconfig
git show "HEAD:$profile" | cmp - "$profile"
make O="$profile_out" HOSTCC="gcc -fcommon" msm8998_oneplus_android_defconfig
cp "$profile_out/.config" "$dest/m15b-donor-resolved.config"
cp "$out/.config" "$dest/m15b-before.config"
python3 - "$donor" "$out" "$dest" <<'PY'
from pathlib import Path
import csv,re,subprocess,sys
root,out,dest=map(Path,sys.argv[1:])
def config(p):
    d={}
    for line in p.read_text().splitlines():
        m=re.fullmatch(r"CONFIG_(\w+)=(.*)",line)
        if m: d[m[1]]=m[2]
        m=re.fullmatch(r"# CONFIG_(\w+) is not set",line)
        if m: d[m[1]]="n"
    return d
native=config(dest/"m15b-donor-resolved.config")
before=config(dest/"m15b-before.config")
# These are existing donor options, not a wholesale smartphone defconfig.
# Keep the same zram diagnostics, codec availability, scheduler settings,
# THP setting and userspace memory-kill strategy for controlled comparison.
opts=["SWAP","ZRAM","ZRAM_DEDUP","ZRAM_WRITEBACK","ZPOOL","ZSMALLOC",
      "MEMCG","MEMCG_SWAP","MEMCG_SWAP_ENABLED","MEMCG_FORCE_USE_VM_SWAPPINESS",
      "PSI","PSI_DEFAULT_DISABLED","COMPACTION","MIGRATION",
      "BALANCE_ANON_FILE_RECLAIM","PROCESS_RECLAIM"]
required=["SWAP","ZRAM","ZRAM_DEDUP","ZSMALLOC","MEMCG","MEMCG_SWAP",
          "PSI","COMPACTION","MIGRATION","BALANCE_ANON_FILE_RECLAIM"]
for k in required:
    assert native.get(k)=="y",(k,native.get(k))
with (dest/"m15b-config-selection.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["option","migration_before","donor_resolved","requested"])
    for k in opts:
        value=native.get(k)
        if value not in ("y","m","n"):
            w.writerow([k,before.get(k,"absent"),value or "absent","unchanged"])
            continue
        flag={"y":"--enable","m":"--module","n":"--disable"}[value]
        if before.get(k)!=value:
            subprocess.run([str(root/"scripts/config"),"--file",str(out/".config"),flag,k],check=True)
        w.writerow([k,before.get(k,"absent"),value,value])
        print("M15b native selection",k,before.get(k,"absent"),"->",value)
PY
make O="$out" HOSTCC="gcc -fcommon" olddefconfig
python3 - "$donor" "$out" "$dest" <<'PY'
from pathlib import Path
import csv,re,sys
root,out,dest=map(Path,sys.argv[1:])
def config(p):
    d={}
    for line in p.read_text().splitlines():
        m=re.fullmatch(r"CONFIG_(\w+)=(.*)",line)
        if m: d[m[1]]=m[2]
        m=re.fullmatch(r"# CONFIG_(\w+) is not set",line)
        if m: d[m[1]]="n"
    return d
before=config(dest/"m15b-before.config")
after=config(out/".config")
native=config(dest/"m15b-donor-resolved.config")
with (dest/"m15b-config-selection.tsv").open() as f:
    rows=list(csv.DictReader(f,delimiter="\t"))
for row in rows:
    if row["requested"]!="unchanged":
        assert after.get(row["option"])==row["requested"],(row,after.get(row["option"]))
# Preserve the previous diagnostic, codec, scheduler and userspace LMK policy.
preserve=["ZSMALLOC_STAT","ZSWAP","VNSWAP","TRANSPARENT_HUGEPAGE",
          "ANDROID_LOW_MEMORY_KILLER","ANDROID_LOW_MEMORY_KILLER_TNG",
          "ANDROID_BINDER_IPC","ANDROID_BINDERFS",
          "SCHED_WALT","SCHED_TUNE","CRYPTO_LZO","CRYPTO_LZ4",
          "CRYPTO_LZ4HC","CRYPTO_DEFLATE","CRYPTO_ZSTD"]
for k in preserve:
    assert before.get(k)==after.get(k),(k,before.get(k),after.get(k))
changed=[(k,before.get(k,"absent"),after.get(k,"absent"),native.get(k,"absent"))
         for k in sorted(set(before)|set(after)) if before.get(k)!=after.get(k)]
with (dest/"m15b-effective-config-diff.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["option","before","after","donor_resolved"])
    w.writerows(changed)
for row in changed:
    print("M15b effective config change:",*row)
for k in preserve:
    print("M15b retained:",k,after.get(k,"absent"),"donor:",native.get(k,"absent"))
zram=(root/"drivers/block/zram/zram_drv.c").read_text()
m=re.search(r'default_compressor\s*=\s*"([^"]+)"',zram)
assert m
print("M15b native zram default compressor:",m[1])
(dest/"M15B-NATIVE-CONFIG.txt").write_text(
    "NOT FLASHABLE. Align named existing memory options to the resolved donor production profile.\n"
    "No kernel code changes. Preserve previous diagnostics, codec availability, THP, scheduler and Android LMK policy.\n"
    "Native zram source default compressor: "+m[1]+". Android init may select another supported algorithm.\n"
    "No imposed zram size, swappiness, writeback device, reclaim thresholds or userspace tuning.\n"
    "All effective Kconfig changes reported; Android ABI and hardware validation remain outstanding.\n")
print("M15b resolved native memory configuration gate PASSED; effective changed options:",len(changed))
PY
# M18f: preserve native ARM64 KASLR build and selected RELOCATABLE path.
# Disable only runtime randomization using the built-in nokaslr token.
# Early parser explicitly honors CMDLINE_EXTEND before firmware args.
cp "$out/.config" "$dest/m18f-before.config"
scripts/config --file "$out/.config" \
    --enable RANDOMIZE_BASE \
    --disable CMDLINE_FORCE --disable CMDLINE_FROM_BOOTLOADER \
    --enable CMDLINE_EXTEND --set-str CMDLINE "ignore_loglevel initcall_debug printk.time=1 nokaslr"
make O="$out" HOSTCC="gcc -fcommon" olddefconfig
python3 - "$out" "$dest" <<'PY'
from pathlib import Path
import re,sys
out,dest=map(Path,sys.argv[1:])
def config(p):
    d={}
    for line in p.read_text().splitlines():
        m=re.fullmatch(r"CONFIG_(\w+)=(.*)",line)
        if m: d[m[1]]=m[2]
        m=re.fullmatch(r"# CONFIG_(\w+) is not set",line)
        if m: d[m[1]]="n"
    return d
before=config(dest/"m18f-before.config")
after=config(out/".config")
assert before.get("RANDOMIZE_BASE")==after.get("RANDOMIZE_BASE")=="y"
assert before.get("RELOCATABLE")==after.get("RELOCATABLE")=="y"
for k in ("ARM64_MODULE_PLTS","KALLSYMS_BASE_RELATIVE"):
    assert before.get(k)==after.get(k),(k,before.get(k),after.get(k))
assert after.get("CMDLINE_EXTEND")=="y"
assert after.get("CMDLINE_FORCE")!="y"
assert after.get("CMDLINE")=='"ignore_loglevel initcall_debug printk.time=1 nokaslr"'
for k in ("PSTORE","PSTORE_RAM","PSTORE_CONSOLE","PSTORE_PMSG","QCOM_WATCHDOG_V2","WATCHDOG","THERMAL","PSI","MEMCG","ZRAM","PROCESS_RECLAIM"):
    assert before.get(k)==after.get(k)=="y",(k,before.get(k),after.get(k))
assert before.get("PANIC_TIMEOUT")==after.get("PANIC_TIMEOUT")=="5"
changes=[(k,before.get(k,"absent"),after.get(k,"absent")) for k in sorted(set(before)|set(after)) if before.get(k)!=after.get(k)]
with (dest/"m18f-config-diff.tsv").open("w") as f:
    f.write("option\tbefore\tafter\n")
    for row in changes:
        f.write("\t".join(row)+"\n")
        print("M18f diagnostic config:",*row)
PY
# Verify the native ramoops layout matches the recovery kernel's original
# region: one 256 KiB record, console, ftrace, pmsg, no per-CPU flags.
for name in msm8998-sec-gts4lwifi-r02 msm8998-sec-gts4lwifi-r04 msm8998-sec-gts4lwifi-r06; do
    dt="$dest/$name.dtb"
    node="/reserved-memory/ramoops@84F00000"
    test "$(fdtget -t s "$dt" "$node" compatible)" = ramoops
    test "$(fdtget -t x "$dt" "$node" reg)" = "0 84f00000 0 100000"
    for opt in record-size console-size ftrace-size pmsg-size; do
        test "$(fdtget -t x "$dt" "$node" "$opt")" = 40000
    done
    if fdtget -t x "$dt" "$node" flags >/dev/null 2>&1; then
        test "$(fdtget -t x "$dt" "$node" flags)" = 0
    fi
done
printf 'M17a original ramoops physical layout verified in all three candidate DTBs\n'
cat > "$dest/M18F-DIAGNOSTIC-GATE.txt" <<'EOF'
NOT FLASHABLE AS DELIVERED. M18e restored native KASLR and relocation and returned to continuous reboot, compared with M17d fixed hang. Preserve CONFIG_RANDOMIZE_BASE=y and selected CONFIG_RELOCATABLE=y, and enable runtime nokaslr through CMDLINE_EXTEND. The sole new kernel code change is an early parser check for the built-in token, because the donor normally prefers firmware /chosen/bootargs. No boot arguments discarded, no forced command line, no new memory or driver changes. Retain existing DLOAD guards and Samsung header marker. This disables randomization of the kernel, linear map and module region as provided by the native nokaslr path, not relocation. Physical boot remains unverified. Preserve rollback and recovery.
EOF
# Publish requested configuration separately, before any compiler normalization.
cp "$out/.config" "$dest/requested-kernel.config"
cp "$out/.config" "$dest/kernel.config"
# M15a: preserve the pinned donor's native memory and Android infrastructure.
# Audit source provenance and configuration only; do not import experimental
# Samsung 4.4 or newer-kernel memory, capability, or scheduler algorithms.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import csv,re,sys,subprocess
root,old,dest=map(Path,sys.argv[1:])
def git(*args):
    return subprocess.check_output(["git","-C",str(root),*args],text=True)
def config(p):
    d={}
    for line in p.read_text(errors="replace").splitlines():
        m=re.fullmatch(r"CONFIG_(\w+)=(.*)",line)
        if m: d[m[1]]=m[2]
        m=re.fullmatch(r"# CONFIG_(\w+) is not set",line)
        if m: d[m[1]]="n"
    return d
def tsv(name,header,rows):
    with (dest/name).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
# git add -A was executed immediately before Kconfig. Include both index and
# worktree changes and any newly created source files, not just staged ones.
protected=["mm","drivers/block/zram","include/linux/zsmalloc.h",
           "include/linux/zpool.h","include/linux/swap.h","include/linux/mmzone.h",
           "include/uapi/linux/capability.h","include/linux/capability.h",
           "kernel/capability.c","security/commoncap.c",
           "kernel/sched/psi.c","include/linux/psi.h","include/linux/psi_types.h",
           "drivers/android","fs/proc/task_mmu.c"]
changed=git("diff","--name-status","HEAD","--",*protected)
untracked=git("ls-files","--others","--exclude-standard","--",*protected)
(dest/"m15a-protected-source-diff.txt").write_text(changed+untracked)
assert not changed and not untracked,("native infrastructure source changed",changed,untracked)
# Audit scheduler changes separately. M1 moves a donor IRQ helper block
# outside the WALT conditional, a compile compatibility fix, not tuning.
sched=git("diff","--name-status","HEAD","--","kernel/sched")
(dest/"m15a-scheduler-source-diff.txt").write_text(
    git("diff","HEAD","--","kernel/sched"))
assert all(line.split("\t")[-1]=="kernel/sched/sched.h"
           for line in sched.splitlines()),("unexpected scheduler modification",sched)
terms={
 "include/uapi/linux/capability.h":["CAP_LAST_CAP","CAP_AUDIT_READ","CAP_PERFMON","CAP_BPF","CAP_CHECKPOINT_RESTORE"],
 "drivers/block/zram/zcomp.c":['"lzo"','"lzo-rle"','"lz4"','"lz4hc"','"deflate"','"842"','"zstd"'],
 "drivers/block/zram/Kconfig":["config ZRAM","config ZRAM_DEDUP","config ZRAM_WRITEBACK"],
 "mm/zsmalloc.c":["zs_compact(","zs_shrinker","migrate_zspage","zs_pool_stats"],
 "mm/workingset.c":["workingset_refault(","WORKINGSET_ANON","workingset_activation("],
 "mm/vmscan.c":["vm_swappiness =","DIRECT_RECLAIM_FILE_PAGES_ONLY","snapshot_refaults","WORKINGSET_ACTIVATE","kswapd"],
 "mm/Kconfig":["config BALANCE_ANON_FILE_RECLAIM","config PROCESS_RECLAIM","config ZSWAP","config ZSMALLOC"],
 "kernel/sched/psi.c":["psi_trigger_create(","psi_poll_work("],
 "drivers/android/Kconfig":["config ANDROID_BINDERFS","config ANDROID_BINDER_IPC"],
 "mm/memcontrol.c":['"memory.reclaim"','"memory.high"','"memory_files"','"swap.max"'],
}
rows=[]
for rel,needles in terms.items():
    for term in needles:
        for label,tree in (("Samsung_4.4",old),("donor_4.14",root)):
            p=tree/rel
            matches=[str(i)+":"+line.strip() for i,line in enumerate(p.read_text(errors="replace").splitlines(),1) if term in line] if p.exists() else []
            rows.append((label,rel,term,len(matches),"; ".join(matches[:6])))
tsv("m15a-native-source-inventory.tsv",["tree","source","term","match_count","evidence"],rows)
# Compare actual resolved migration config with original Samsung config
# and the donor's tracked ARM64 defconfigs; do not assume a donor profile.
opts=["SWAP","ZRAM","ZRAM_DEDUP","ZRAM_WRITEBACK","ZSMALLOC","ZSMALLOC_STAT",
      "ZPOOL","ZSWAP","VNSWAP","CRYPTO_LZO","CRYPTO_LZ4","CRYPTO_LZ4HC","CRYPTO_ZSTD","CRYPTO_DEFLATE",
      "MEMCG","MEMCG_SWAP","MEMCG_SWAP_ENABLED","CGROUPS","CGROUP_BPF","PSI","PSI_DEFAULT_DISABLED",
      "COMPACTION","MIGRATION","TRANSPARENT_HUGEPAGE","BALANCE_ANON_FILE_RECLAIM","PROCESS_RECLAIM",
      "DIRECT_RECLAIM_FILE_PAGES_ONLY","ANDROID_LOW_MEMORY_KILLER","ANDROID_LOW_MEMORY_KILLER_TNG",
      "ANDROID_BINDER_IPC","ANDROID_BINDERFS","ANDROID_BINDER_DEVICES","ASHMEM","MEMFD_CREATE",
      "BPF","BPF_SYSCALL","BPF_JIT","SECCOMP","SECCOMP_FILTER","CHECKPOINT_RESTORE",
      "SCHED_WALT","SCHED_TUNE","SCHED_AUTOGROUP","COMPAT","COMPAT_VDSO"]
profiles=[("Samsung_4.4",config(old/"arch/arm64/configs/gts4lwifi_defconfig")),
          ("migration_resolved",config(dest/"kernel.config"))]
for path in git("ls-tree","-r","--name-only","HEAD","arch/arm64/configs").splitlines():
    if path.endswith("defconfig") and re.search(r"oneplus|cheese|dumpling|msm8998|msm-perf",path,re.I):
        profiles.append((path,config(root/path)))
tsv("m15a-config-profiles.tsv",["option"]+[name for name,_ in profiles],
    ([k]+[values.get(k,"not explicitly set") for _,values in profiles] for k in opts))
cap=(root/"include/uapi/linux/capability.h").read_text()
m=re.search(r"^#define\s+CAP_LAST_CAP\s+(\w+)",cap,re.M)
assert m
value=m[1]
if not value.isdigit():
    n=re.search(r"^#define\s+"+re.escape(value)+r"\s+(\d+)",cap,re.M)
    assert n
    value=n[1]
(dest/"m15a-capability-ceiling.txt").write_text("CAP_LAST_CAP="+value+"\nNo capability backport applied.\n")
(dest/"M15A-NATIVE-BASELINE.txt").write_text(
    "NOT FLASHABLE. Native means the exact pinned CAF/OpenELA donor, not pristine upstream Linux.\n"
    "No custom MM, reclaim, zram, zsmalloc, PSI, Binder or capability source changes.\n"
    "Existing M1 scheduler header build compatibility edit is separately reported.\n"
    "M15a baseline used unchanged resolved configuration; M15b aligns named native memory settings before this audit.\n"
    "ZRAM enabled and ZSWAP/VNSWAP disabled as in previous migration baseline; no tuning changes made here.\n"
    "Missing Android ABI features require concrete userspace evidence before consideration; do not fake CAP_LAST_CAP.\n"
    "Source/config evidence does not establish hardware operation, Android boot compatibility or memory performance.\n")
print("M15a donor source provenance gate PASSED; CAP_LAST_CAP="+value+"; native configuration audit emitted")
PY
# Record every original enabled setting that was not preserved.
# This includes legitimate removals/renames and unported drivers.
grep -E '^CONFIG_[A-Za-z0-9_]+=(y|m)$' "$samsung/arch/arm64/configs/gts4lwifi_defconfig" | sort > "$dest/samsung-enabled.txt"
grep -E '^CONFIG_[A-Za-z0-9_]+=(y|m)$' "$out/.config" | sort > "$dest/migration-enabled.txt"
comm -23 "$dest/samsung-enabled.txt" "$dest/migration-enabled.txt" > "$dest/config-not-preserved.txt"
for opt in ARCH_MSM8998 SEC_GTS4LWIFI_PROJECT QCOM_KGSL QCOM_KGSL_OLD_BINARIES_COMPAT ION ION_LEGACY FB_MSM_MDSS FB_MSM_MDSS_SAMSUNG PANEL_ANA38401_AMSA05RB01_WQXGA TOUCHSCREEN_FTS1BA90A INPUT_WACOM EPEN_WACOM_W9019 BATTERY_SAMSUNG BATTERY_SAMSUNG_V2 MFD_S2MU004 SCSI_UFS_QCOM ANDROID_BINDER_IPC ZRAM MEMCG PSI USB_DWC3 USB_DWC3_DUAL_ROLE USB_DWC3_MSM EXTCON COMMON_CLK_QCOM MSM_GCC_8998 MSM_MMCC_8998 MSM_GPUCC_8998 CLOCK_CPU_OSM_LEGACY QCOM_CLK_SMD_RPM REGULATOR_RPM_SMD QCOM_MDSS_PLL; do
    if grep -Fxq "CONFIG_$opt=y" "$out/.config"; then
        printf '%s=enabled\n' "$opt"
    else
        printf '%s=MISSING_OR_NOT_BUILT_IN\n' "$opt"
    fi
done | tee "$dest/critical-config.txt"
if grep -q MISSING_OR_NOT_BUILT_IN "$dest/critical-config.txt"; then
    echo "Critical configuration gate failed" >&2
    exit 1
fi
# M7: examine actual generated config and DTBs, without changing hardware
# bindings. Reports are evidence for subsequent ports, not boot approval.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import re, sys, struct, subprocess, collections, difflib, csv
root, old, dest = map(Path, sys.argv[1:])
def write(name, text):
    (dest / name).write_text(text)
def tsv(name, headers, rows):
    with (dest/name).open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(headers)
        w.writerows(rows)
def config(path):
    d = {}
    for line in path.read_text().splitlines():
        m = re.match(r"CONFIG_(\w+)=(.*)",line)
        if m: d[m[1]]=m[2]
        m = re.match(r"# CONFIG_(\w+) is not set",line)
        if m: d[m[1]]="n"
    return d
orig=config(old/"arch/arm64/configs/gts4lwifi_defconfig")
new=config(dest/"kernel.config")
mappings={
 "USB_DWC3_QCOM":"USB_DWC3_MSM",
 "COMMON_CLK_MSM":"COMMON_CLK_QCOM",
 "SENSORS_QPNP_ADC_VOLTAGE":"QCOM_SPMI_VADC",
}
rows=[]
for k in sorted(set(orig)|set(new)):
    if orig.get(k)==new.get(k): continue
    rows.append((k,orig.get(k,"absent"),new.get(k,"absent"),mappings.get(k,""),new.get(mappings.get(k,""),"absent") if k in mappings else ""))
tsv("m7-config-diff.tsv",["option","Samsung_4.4","M7_4.14","candidate_renamed_option","candidate_value"],rows)
groups={
 "clock":["COMMON_CLK_QCOM","MSM_GCC_8998","MSM_MMCC_8998","MSM_GPUCC_8998","QCOM_CLK_SMD_RPM","COMMON_CLK_MSM"],
 "boot_storage":["ARCH_MSM8998","REGULATOR","SPMI","SPMI_MSM_PMIC_ARB","MFD_SPMI_PMIC","SCSI_UFS_QCOM","SCSI_UFSHCD","EXT4_FS","F2FS_FS","BLK_DEV_INITRD","DEVTMPFS","EXFAT_FS"],
 "power":["BATTERY_SAMSUNG","BATTERY_SAMSUNG_V2","MFD_S2MU004","MOTOR_S2MU004","IIO","QCOM_SPMI_VADC","QCOM_SPMI_ADC5","THERMAL","THERMAL_QPNP_ADC_TM","QCOM_SMD_RPM","MSM_RPM_SMD"],
 "display":["QCOM_KGSL","QCOM_KGSL_OLD_BINARIES_COMPAT","ION","ION_LEGACY","FB_MSM_MDSS","FB_MSM_MDSS_SAMSUNG","PANEL_ANA38401_AMSA05RB01_WQXGA","MSM_VIDC_V4L2"],
 "input_usb":["INPUT_WACOM","EPEN_WACOM_W9019","TOUCHSCREEN_FTS1BA90A","USB_DWC3_MSM","USB_DWC3_DUAL_ROLE","EXTCON","USB_CONFIGFS","USB_CONFIGFS_F_FS"],
 "android":["ANDROID_BINDER_IPC","ANDROID_BINDERFS","ANDROID_BINDER_DEVICES","ASHMEM","MEMFD_CREATE","CGROUPS","MEMCG","MEMCG_SWAP","CGROUP_BPF","PSI","BPF","BPF_SYSCALL","BPF_JIT","SECCOMP","SECCOMP_FILTER","CHECKPOINT_RESTORE","ZRAM","ZRAM_DEF_COMP","ZSWAP","VNSWAP","IKCONFIG_PROC","COMPAT","COMPAT_VDSO","ANDROID_LOW_MEMORY_KILLER","ANDROID_LOW_MEMORY_KILLER_TNG"],
 "connectivity_audio":["WLAN","CFG80211","CNSS","CNSS2","BT","SND_SOC_MSM8998","MSM_QDSP6_APRV2_RPMSG","WCD9XXX_CODEC_CORE","QCOM_SMEM","QCOM_QMI_HELPERS","QRTR","RPMSG_QCOM_GLINK_SMEM"],
}
tsv("m7-subsystem-config.tsv",["group","option","Samsung_4.4","M7_4.14"],((g,k,orig.get(k,"absent"),new.get(k,"absent")) for g,ks in groups.items() for k in ks))
# Read the actual flattened binary DTB, including all nodes, inherited
# status, exact cell widths and provider references. No DTS regex parser.
def parse_fdt(p):
    b=p.read_bytes()
    magic,total,off,strings,*rest=struct.unpack_from(">10I",b)
    assert magic==0xd00dfeed and total<=len(b),p
    nodes={}; stack=[]
    while off<total:
        token=struct.unpack_from(">I",b,off)[0]; off+=4
        if token==1:
            e=b.index(0,off); name=b[off:e].decode(errors="replace"); off=(e+4)&~3
            path=("/"+"/".join(stack[1:]+[name])) if stack else "/"
            stack.append(name); nodes[path]={}
        elif token==2: stack.pop()
        elif token==3:
            n,idx=struct.unpack_from(">II",b,off); off+=8
            name=b[strings+idx:b.index(0,strings+idx)].decode(errors="replace")
            path="/"+"/".join(stack[1:])
            nodes[path][name]=b[off:off+n]; off=(off+n+3)&~3
        elif token==4: pass
        elif token==9: return nodes
        else: raise ValueError((p,token,off))
    raise ValueError("missing FDT_END")
def strs(b): return b.rstrip(b"\0").decode(errors="replace").split("\0") if b else []
def cells(b): return list(struct.unpack(">%dI"%(len(b)//4),b)) if len(b)%4==0 else []
def active(path,nodes):
    while True:
        if strs(nodes[path].get("status",b"okay\0"))[0] not in ("okay","ok"): return False
        if path=="/": return True
        path=path.rsplit("/",1)[0] or "/"
# Source-level compatible candidates, not a claim that matching driver is
# built or successfully probes. Include DTSI match tables in a separate report
# only when they are source files with actual literal compatible assignments.
p=subprocess.run(["git","grep","-n","-E",r'\.compatible[[:space:]]*=',"--","*.c","*.h"],cwd=root,text=True,stdout=subprocess.PIPE,check=False)
assert p.returncode in (0,1)
compat=collections.defaultdict(set)
for line in p.stdout.splitlines():
    m=re.search(r'\.compatible\s*=\s*"([^"]+)"',line)
    if m: compat[m[1]].add(line.split(":",1)[0])
node_rows=[]; refs=[]; unresolved=[]; clk_rows=[]; adc_rows=[]; boot_rows=[]
# Candidate clock translation: match old symbolic IDs to the actual
# indexed gcc clock table, not just arbitrary integer header definitions.
def defines(path):
    if not path.exists(): return {}
    return {k:int(v,0) for k,v in re.findall(r"^#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)\b",path.read_text(),re.M)}
legacy=defines(old/"include/dt-bindings/clock/msm-clocks-8998.h")
legacy_by_id=collections.defaultdict(list)
for k,v in legacy.items(): legacy_by_id[v].append(k)
gcc=root/"drivers/clk/qcom/gcc-msm8998.c"
gcc_header=defines(root/"include/dt-bindings/clock/qcom,gcc-msm8998.h")
gcc_candidates=collections.defaultdict(list)
for sym,field in re.findall(r"\[(\w+)\]\s*=\s*&(\w+)\.clkr",gcc.read_text()):
    if sym in gcc_header: gcc_candidates[field].append((sym,gcc_header[sym]))
for dtb in sorted(dest.glob("*.dtb")):
    nodes=parse_fdt(dtb)
    handles={}
    for path,props in nodes.items():
        h=cells(props.get("phandle",props.get("linux,phandle",b"")))
        if h:
            if h[0] in handles: unresolved.append((dtb.name,path,"phandle",hex(h[0]),"duplicate",handles[h[0]]))
            handles[h[0]]=path
    for path,props in nodes.items():
        enabled=active(path,nodes)
        cs=strs(props.get("compatible",b""))
        matches=sorted({f for s in cs for f in compat.get(s,[])})
        if cs: node_rows.append((dtb.name,path,enabled,";".join(cs),";".join(matches),"literal candidate" if matches else "no literal source match"))
        if not enabled: continue
        for prop,val in props.items():
            if prop in ("clocks","assigned-clocks","assigned-clock-parents","resets","power-domains","iommus","phys","dmas","io-channels","interrupts-extended","extcon","memory-region","interrupt-parent") or prop.endswith("-supply") or prop.endswith("-gpios") or prop.endswith("-gpio"):
                widths={"clocks":"#clock-cells","assigned-clocks":"#clock-cells","assigned-clock-parents":"#clock-cells","resets":"#reset-cells","power-domains":"#power-domain-cells","iommus":"#iommu-cells","phys":"#phy-cells","dmas":"#dma-cells","io-channels":"#io-channel-cells","interrupts-extended":"#interrupt-cells"}
                width=widths.get(prop,"#gpio-cells" if prop.endswith(("-gpios","-gpio")) else None)
                arr=cells(val); i=0; index=0
                names=strs(props.get({"clocks":"clock-names","resets":"reset-names","io-channels":"io-channel-names"}.get(prop,""),b""))
                while i<len(arr):
                    h=arr[i]; i+=1
                    if not h:
                        if prop not in ("assigned-clocks","assigned-clock-parents"): unresolved.append((dtb.name,path,prop,"0","zero phandle",""))
                        index+=1; continue
                    provider=handles.get(h)
                    if provider is None:
                        unresolved.append((dtb.name,path,prop,hex(h),"provider not found","")); break
                    pp=nodes[provider]; sizes=cells(pp.get(width,b"")) if width else [0]
                    if not sizes:
                        unresolved.append((dtb.name,path,prop,hex(h),"missing "+str(width),provider)); break
                    n=sizes[0]
                    if i+n>len(arr):
                        unresolved.append((dtb.name,path,prop,hex(h),"truncated specifier",provider)); break
                    args=arr[i:i+n]; i+=n
                    pcs=strs(pp.get("compatible",b""))
                    name=names[index] if index<len(names) else ""
                    refs.append((dtb.name,path,prop,name,provider,";".join(pcs),",".join(hex(x) for x in args),active(provider,nodes)))
                    if prop in ("clocks","assigned-clocks","assigned-clock-parents") and args:
                        for arg in args:
                            syms=legacy_by_id.get(arg,[])
                            candidates=[]
                            if any(x.startswith("qcom,gcc-8998") for x in pcs):
                                for sym in syms: candidates+=gcc_candidates.get(sym.removeprefix("clk_"),[])
                            clk_rows.append((dtb.name,path,prop,name,provider,hex(arg),";".join(syms),";".join("%s=%d"%x for x in candidates),"candidate only" if candidates else "needs review"))
                    index+=1
        if any("battery" in x or "vadc" in x or "adc-tm" in x for x in cs):
            adc_rows.append((dtb.name,path,";".join(cs),";".join(strs(props.get("io-channel-names",b""))),";".join(k for k in props if "adc" in k or "therm" in k)))
        if any(re.search(r"gcc|clock|rpm|ufs|vadc|adc-tm|mdss|kgsl|smmu|spmi|regulator",x) for x in cs):
            boot_rows.append((dtb.name,path,";".join(cs),";".join(matches)))
tsv("m7-dt-compatible.tsv",["dtb","node","enabled","compatible","literal_source_candidates","status"],node_rows)
tsv("m7-dt-references.tsv",["dtb","consumer","property","name","provider","provider_compatible","specifier","provider_enabled"],refs)
tsv("m7-dt-reference-issues.tsv",["dtb","node","property","phandle","issue","provider"],unresolved)
tsv("m7-clock-translation-candidates.tsv",["dtb","consumer","property","name","provider","legacy_id","legacy_symbols","candidate_native_index","status"],clk_rows)
tsv("m7-battery-adc.tsv",["dtb","node","compatible","io_channel_names","adc_related_properties"],adc_rows)
tsv("m7-boot-critical-bindings.tsv",["dtb","node","compatible","literal_source_candidates"],boot_rows)
# Compare exact vendor-facing definitions; presence and text equality are
# not ABI proof (structure layout, ioctl encodings and behavior need review).
uapi=["include/uapi/linux/msm_kgsl.h","include/uapi/linux/msm_mdp.h","include/uapi/linux/msm_mdp_ext.h","include/uapi/linux/msm_ion.h","include/uapi/linux/ion.h","drivers/staging/android/uapi/ion.h","include/uapi/linux/videodev2.h","include/uapi/linux/msm_vidc.h","include/uapi/linux/qseecom.h","include/uapi/linux/android/binder.h","include/uapi/linux/android/binderfs.h","include/uapi/linux/input-event-codes.h","include/uapi/linux/sync_file.h"]
ur=[]; diffs=[]
for rel in uapi:
    a,b=old/rel,root/rel
    aa=a.read_text(errors="replace").splitlines() if a.exists() else []
    bb=b.read_text(errors="replace").splitlines() if b.exists() else []
    ur.append((rel,a.exists(),b.exists(),"identical" if a.exists() and b.exists() and aa==bb else "review"))
    if aa!=bb: diffs.extend(difflib.unified_diff(aa,bb,fromfile="4.4/"+rel,tofile="4.14/"+rel,lineterm=""))
tsv("m7-uapi-inventory.tsv",["path","Samsung_4.4","M7_4.14","status"],ur)
write("m7-uapi.diff","\n".join(diffs)+"\n")
# Android interfaces: exact source evidence, no assumptions about running
# userspace or backports based on version number alone.
checks={"mm/memcontrol.c":["memory_files","swap.max","memory.reclaim","memory.high"],"fs/proc/task_mmu.c":["RssAnon","RssFile","RssShmem"],"include/uapi/linux/capability.h":["CAP_CHECKPOINT_RESTORE","CAP_BPF","CAP_PERFMON","CAP_LAST_CAP"],"kernel/sched/psi.c":["psi_trigger_create","psi_poll"],"include/uapi/linux/bpf.h":["BPF_MAP_TYPE","BPF_PROG_TYPE_CGROUP"],"drivers/android/binder.c":["binderfs"]}
lines=[]
for rel,terms in checks.items():
    p=root/rel
    data=p.read_text(errors="replace").splitlines() if p.exists() else []
    for term in terms:
        hits=[f"{i+1}:{l.strip()}" for i,l in enumerate(data) if term in l]
        lines.append((rel,term,p.exists(),"; ".join(hits[:12]) if hits else "not found at this path"))
tsv("m7-android-source-checks.tsv",["source","term","file_exists","matches"],lines)
write("M7-BOOT-BLOCKERS.txt","""NOT FLASHABLE. Clean compilation is not board validation.
Known blocker: legacy GCC compatible and hashed clock identifiers differ from donor indexed bindings. Candidate mappings are not applied.
Known blocker: Samsung QPNP ADC consumer lacks verified IIO channel mappings, calibration and compatible provider.
Pending: panel on/off/brightness and ESD callbacks, power sequencing, RPM/regulator bindings, IRQ and reserved-memory ownership, UFS and USB PHY, vendor ioctl/layout compatibility, Android 17 runtime requirements.
Reports of literal compatible matches are not proof of binding, configuration or probe success. Missing matches can be legitimate generic nodes, macros, or alternative drivers.
Device-tree references report structural candidates/issues, not semantic validation. GPIO-like vendor properties may require manual interpretation.
""")
print("M7 audit:",len(rows),"config differences;",len(node_rows),"compatible nodes;",len(refs),"provider references;",len(unresolved),"structural reference issues;",len(clk_rows),"clock entries across revisions")
PY
# Correlate M7's binary-DTB scan with all M8 provider tables.
python3 - "$dest" <<'PY'
from pathlib import Path
import sys,csv,collections
d=Path(sys.argv[1])
def read(n):
    with (d/n).open() as f:return list(csv.DictReader(f,delimiter="\t"))
maps={(r["provider"],r["legacy_id"]):r for r in read("m8-provider-clock-map.tsv") if r["native_index"]}
providers={"/soc/qcom,gcc@100000":"gcc","/soc/qcom,mmsscc@c8c0000":"mmcc","/soc/qcom,gpucc@5065000":"gpu_early","/soc/qcom,gfxcc@5065000":"gfx"}
seen=set();counts=collections.Counter(); rows=[]
for r in read("m7-clock-translation-candidates.tsv"):
    k=(r["dtb"],r["provider"],r["legacy_id"])
    if k in seen:continue
    seen.add(k)
    provider=providers.get(r["provider"],"other")
    hit=maps.get((provider,r["legacy_id"]))
    counts[(r["dtb"],provider,bool(hit))]+=1
    rows.append((r["dtb"],r["provider"],r["legacy_id"],r["legacy_symbols"],hit["native_symbol"] if hit else "",hit["native_index"] if hit else "","candidate; review hardware semantics" if hit else "unmapped"))
with (d/"m8-board-clock-coverage.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n");w.writerow(["dtb","provider","legacy_id","legacy_symbols","native_symbol","native_index","status"]);w.writerows(rows)
for (dtb,p,hit),n in sorted(counts.items()):
    if "r06" in dtb:print("M8 r06",p,"candidate" if hit else "unmapped",n)
(d/"M8-BOOT-GATE.txt").write_text("NOT FLASHABLE. Native GCC/MMCC/GPUCC and legacy CPU OSM compiled for audit. No board provider compatible or hashed ID is changed; no samsung,legacy-clock-ids property is emitted. Candidate mappings are exact source-table symbol matches, not verified clock register, parent, rate or voltage semantics. Unmapped IDs, RPM clocks/regulators, display PLLs, CPU OSM, ADC/thermal, vendor ABI and device-tree provider activation remain blockers.\n")
PY
# M9: count distinct board mappings by old provider, not by global hash.
python3 - "$dest" <<'PY'
import csv,sys,collections
from pathlib import Path
d=Path(sys.argv[1])
def read(n):
    with (d/n).open() as f:return list(csv.DictReader(f,delimiter="\t"))
maps={(r["old_provider"],r["legacy_id"]):r for r in read("m9-cross-provider-clock-map.tsv")}
paths={"qcom,gcc@100000":"gcc","qcom,cpu-clock-8998@179c0000":"cpu","qcom,mdss_dsi_pll@c994400":"dsi0","qcom,mdss_dsi_pll@c996400":"dsi1","qcom,mdss_dp_pll@c011000":"dp"}
counts=collections.Counter()
with (d/"m9-board-clock-coverage.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["dtb","old_provider","legacy_id","legacy_symbol","native_provider","native_symbol","native_index","status"])
    for r in read("m8-board-clock-coverage.tsv"):
        if r["native_index"]:
            row=(r["dtb"],r["provider"],r["legacy_id"],r["legacy_symbols"],"same controller",r["native_symbol"],r["native_index"],"M8 candidate")
        else:
            m=maps.get((paths.get(r["provider"].rsplit("/",1)[-1]),r["legacy_id"]))
            row=(r["dtb"],r["provider"],r["legacy_id"],r["legacy_symbols"],m["native_provider"] if m else "",m["native_symbol"] if m else "",m["native_index"] if m else "","M9 candidate" if m else "unmapped")
        w.writerow(row)
        if "r06" in r["dtb"]:counts[row[-1]]+=1
print("M9 r06 coverage:",dict(counts))
PY
# M10: materialize trial DTBs. Baseline M7-M9 audit files intentionally
# describe the pre-activation DTBs; keep those separately for comparison.
# Use libfdt utilities to avoid accidental textual replacement of numbers.
python3 - "$donor" "$dest" <<'PY'
from pathlib import Path
import csv,collections,struct,sys,subprocess,shutil
root,dest=map(Path,sys.argv[1:])
def run(*args):
    return subprocess.check_output([str(x) for x in args],text=True).strip()
def parse(p):
    b=p.read_bytes()
    magic,total,off,strings,*_=struct.unpack_from(">10I",b)
    assert magic==0xd00dfeed and total<=len(b)
    nodes={}; stack=[]
    while off<total:
        t=struct.unpack_from(">I",b,off)[0];off+=4
        if t==1:
            e=b.index(0,off);name=b[off:e].decode();off=(e+4)&~3
            stack.append(name);nodes["/".join(stack) or "/"]={}
        elif t==2:stack.pop()
        elif t==3:
            n,i=struct.unpack_from(">II",b,off);off+=8
            k=b[strings+i:b.index(0,strings+i)].decode()
            nodes["/".join(stack) or "/"][k]=b[off:off+n];off=(off+n+3)&~3
        elif t==4:pass
        elif t==9:return nodes
        else:raise ValueError((p,t))
    raise ValueError("missing FDT_END")
def cells(b):
    assert len(b)%4==0
    return list(struct.unpack(">%dI"%(len(b)//4),b))
def read(n):
    with (dest/n).open() as f:return list(csv.DictReader(f,delimiter="\t"))
rpmmap={int(r["legacy_id"],16):int(r["native_index"]) for r in read("m9-cross-provider-clock-map.tsv") if r["old_provider"]=="gcc" and r["native_provider"]=="rpmcc"}
gccmap={int(r["legacy_id"],16):int(r["native_index"]) for r in read("m8-provider-clock-map.tsv") if r["provider"]=="gcc" and r["native_index"]}
fixed={0x2eb28c01,0xc174dfba}
# Keep old physical addresses and regulator values. Cross-check against
# the donor's pinned MSM8998 board definitions before making changes.
dts=(root/"arch/arm64/boot/dts/qcom/msm8998.dtsi").read_text()
for evidence in ('reg = <0x778000 0x7000>;', 'reg = <0x17911000 0x1000>;', 'compatible = "qcom,msm8998-apcs-hmss-global";', 'interrupts = <GIC_SPI 168 IRQ_TYPE_EDGE_RISING>;', 'mboxes = <&apcs_glb 0>;'):
    assert evidence in dts,evidence
baseline=dest/"m10-baseline-dtbs";baseline.mkdir()
report=[]
for dtb in sorted(dest.glob("*.dtb")):
    shutil.copy2(dtb,baseline/dtb.name)
    n=parse(dtb)
    oldbus="/soc/qcom,rpm-smd"
    transport="/soc/qcom,glink-smem-native-xprt-rpm@778000"
    gcc="/soc/qcom,gcc@100000"
    ram="/soc/rpm-glink-message-ram@778000"
    mbox="/soc/mailbox@17911000"
    rpmcc=oldbus+"/qcom,rpmcc"
    assert n[oldbus]["compatible"]==b"qcom,rpm-glink\0"
    assert n[transport]["compatible"]==b"qcom,glink-rpm-native-xprt\0"
    assert cells(n[transport]["reg"])==[0x778000,0x7000,0x17911008,4]
    assert cells(n[transport]["qcom,irq-mask"])==[1]
    irq=cells(n[transport]["interrupts"]);assert irq==[0,168,1]
    assert n[gcc]["compatible"]==b"qcom,gcc-8998-v2\0"
    assert cells(n[gcc]["reg"])==[0x100000,0xb0000]
    assert all(p not in n for p in (ram,mbox,rpmcc))
    handles={cells(v.get("phandle",v.get("linux,phandle",b"")))[0]:p for p,v in n.items() if "phandle" in v or "linux,phandle" in v}
    gh=cells(n[gcc]["phandle"])[0]
    rh,mh,ch=range(max(handles)+1,max(handles)+4)
    def put(p,k,*values,typ="x"):
        run("fdtput","-t",typ,dtb,p,k,*([format(v,"x") for v in values] if typ=="x" else values))
    def new(p):run("fdtput","-c",dtb,p)
    def delete(p,k):run("fdtput","-d",dtb,p,k)
    new(ram);put(ram,"compatible","qcom,rpm-msg-ram",typ="s")
    put(ram,"reg",0x778000,0x7000);put(ram,"phandle",rh)
    new(mbox);put(mbox,"compatible","qcom,msm8998-apcs-hmss-global",typ="s")
    put(mbox,"reg",0x17911000,0x1000);put(mbox,"#mbox-cells",1);put(mbox,"phandle",mh)
    put(transport,"compatible","qcom,glink-rpm",typ="s")
    # Native transport obtains message RAM and IPC from separate providers.
    for k in ("reg","reg-names","qcom,irq-mask"):
        delete(transport,k)
    put(transport,"qcom,rpm-msg-ram",rh);put(transport,"mboxes",mh,0)
    put(oldbus,"compatible","qcom,rpm-smd",typ="s")
    put(oldbus,"interrupts",*irq);put(oldbus,"rpm-channel-type",15)
    new(rpmcc);put(rpmcc,"compatible","qcom,rpmcc-msm8998","qcom,rpmcc",typ="s")
    put(rpmcc,"#clock-cells",1);put(rpmcc,"phandle",ch)
    put(gcc,"compatible","qcom,gcc-msm8998-v2",typ="s")
    put(gcc,"samsung,legacy-clock-ids")
    # Only rewrite actual clock phandle specifiers, using their provider
    # cell width. Keep GCC hashes for the opt-in translator; redirect RPM
    # hashes to distinct native RPM resource/voter indices.
    counts=collections.Counter(); changes=[]; unresolved=[]
    for p,v in n.items():
        for prop in ("clocks","assigned-clocks","assigned-clock-parents"):
            if prop not in v:continue
            a=cells(v[prop]);i=0;out=list(a)
            while i<len(a):
                h=a[i]
                if h==0:
                    i+=1;continue
                assert h in handles,(dtb,p,prop,h)
                provider=n[handles[h]]
                width=cells(provider["#clock-cells"])[0]
                assert i+1+width<=len(a),(dtb,p,prop)
                if h==gh:
                    assert width==1
                    ident=a[i+1]
                    if ident in rpmmap:
                        out[i:i+2]=[ch,rpmmap[ident]]
                        counts["rpm"]+=1
                        changes.append((p,prop,hex(ident),"rpmcc",rpmmap[ident]))
                    elif ident in gccmap or ident in fixed:
                        counts["gcc"]+=1
                    else:
                        unresolved.append((p,prop,hex(ident)))
                i+=1+width
            if out!=a:put(p,prop,*out)
    # The Samsung regulator subtree and supply phandles must be byte-for-byte
    # unchanged. Check every preexisting property except intended clock edits.
    after=parse(dtb)
    for p,v in n.items():
        if p.startswith(oldbus+"/"):
            assert p in after and all(after[p].get(k)==b for k,b in v.items() if k not in ("clocks","assigned-clocks","assigned-clock-parents")),(dtb,p)
        for k,b in v.items():
            if k.endswith("-supply"):
                assert after[p].get(k)==b,(dtb,p,k)
    assert not unresolved,(dtb.name,unresolved)
    assert after[gcc]["samsung,legacy-clock-ids"]==b""
    assert cells(after[rpmcc]["phandle"])==[ch]
    # Retain actual activated DTS and recompile to validate DTB structure.
    # The generated binary is the audited input to later boot packaging.
    target=root/"arch/arm64/boot/dts/samsung"/(dtb.stem+".dts")
    with (dest/(dtb.stem+".m10.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    final=parse(dtb)
    assert final==after,(dtb,"DT roundtrip changed properties")

    # M11 extends the M10 trial, not the original tree. Preserve original
    # speed-bin data, supplies and PLL spread-spectrum policy. Do not enable
    # the full GFX provider until its MX-voltage table is reconciled.
    m11before=parse(dtb)
    mm="/soc/qcom,mmsscc@c8c0000"
    early="/soc/qcom,gpucc@5065000"
    gfx="/soc/qcom,gfxcc@5065000"
    cpu="/soc/qcom,cpu-clock-8998@179c0000"
    dsi0="/soc/qcom,mdss_dsi_pll@c994400"
    dsi1="/soc/qcom,mdss_dsi_pll@c996400"
    dbg="/soc/qcom,debugcc@162000"
    voters="/soc/vote-clock-controller@8c0000"
    native_dts=(root/"arch/arm64/boot/dts/qcom/msm8998-mdss-pll.dtsi").read_text()
    native_soc=(root/"arch/arm64/boot/dts/qcom/msm8998.dtsi").read_text()
    for evidence in ('compatible = "qcom,mdss_dsi_pll_10nm";','<0x0c994200 0x100>','<0x0c996200 0x100>','qcom,supply-name = "gdsc";'):
        assert evidence in native_dts,evidence
    for evidence in ('compatible = "qcom,mmsscc-voters-msm8998";','compatible = "qcom,gpucc-early-msm8998";','clock-names = "aux_clk", "xo_a";'):
        assert evidence in native_soc,evidence
    for p,compat in [(mm,"qcom,mmsscc-8998-v2"),(early,"qcom,gpucc-8998-v2"),(cpu,"qcom,cpu-clock-osm-msm8998-v2"),(dsi0,"qcom,mdss_dsi_pll_8998"),(dsi1,"qcom,mdss_dsi_pll_8998")]:
        assert m11before[p]["compatible"]==compat.encode()+b"\0",(dtb,p)
    def handle(p):return cells(m11before[p]["phandle"])[0]
    mmh,eh,cpuh,dh0,dh1=map(handle,(mm,early,cpu,dsi0,dsi1))
    allh={cells(v.get("phandle",v.get("linux,phandle",b"")))[0]:p for p,v in m11before.items() if "phandle" in v or "linux,phandle" in v}
    vh=max(allh)+1
    assert voters not in m11before
    new(voters);put(voters,"compatible","qcom,mmsscc-voters-msm8998",typ="s")
    put(voters,"reg",0xc8c0000,0x40000);put(voters,"#clock-cells",1);put(voters,"phandle",vh)
    put(mm,"compatible","qcom,mmcc-msm8998-v2",typ="s");put(mm,"samsung,legacy-clock-ids")
    put(early,"compatible","qcom,gpucc-early-msm8998",typ="s");put(early,"samsung,legacy-clock-ids")
    put(early,"#reset-cells",1)
    put(cpu,"compatible","qcom,clk-cpu-osm-msm8998-v2",typ="s")
    assert m11before[cpu]["clock-names"]==b"aux_clk\0xo_ao\0"
    put(cpu,"clock-names","aux_clk","xo_a",typ="s")
    # Native debug mux interfaces are different; no fabricated debug
    # clock handles. Explicitly disable this diagnostic-only consumer.
    assert m11before[dbg]["compatible"]==b"qcom,cc-debug-8998\0"
    put(dbg,"status","disabled",typ="s")
    # M11.1: all pinned Samsung Wi-Fi revisions already have the donor's
    # GDSC supply-entry layout. Validate it, do not recreate or overwrite it.
    # Keep the original supply phandle and all voltage/load constraints.
    for p,index,dyn in [(dsi0,0,0xc994200),(dsi1,1,0xc996200)]:
        props=m11before[p]
        assert cells(props["cell-index"])==[index]
        assert props["reg-names"]==b"pll_base\0phy_base\0gdsc_base\0"
        assert props["gdsc-supply"]
        put(p,"compatible","qcom,mdss_dsi_pll_10nm",typ="s")
        put(p,"reg",*cells(props["reg"]),dyn,0x100)
        put(p,"reg-names","pll_base","phy_base","gdsc_base","dynamic_pll_base",typ="s")
        supplies=p+"/qcom,platform-supply-entries"
        entry=supplies+"/qcom,platform-supply-entry@0"
        expected_parent={"#address-cells":struct.pack(">I",1),
                         "#size-cells":struct.pack(">I",0)}
        expected_entry={"reg":struct.pack(">I",0),"qcom,supply-name":b"gdsc\0"}
        for k in ("min-voltage","max-voltage","enable-load","disable-load"):
            expected_entry["qcom,supply-"+k]=struct.pack(">I",0)
        assert m11before.get(supplies)==expected_parent,(dtb.name,p,"GDSC supply parent mismatch",m11before.get(supplies))
        assert m11before.get(entry)==expected_entry,(dtb.name,p,"GDSC supply entry mismatch",m11before.get(entry))
        assert {q for q in m11before if q.startswith(supplies+"/")}=={entry},(dtb.name,p,"unexpected PLL supply descendants")
        print("M11.1",dtb.name,p,"existing GDSC supply binding verified and retained")
    # Independent JPEG voters are native software clocks, not aliases
    # of the shared underlying JPEG rate clock.
    import re
    hdr=(root/"include/dt-bindings/clock/qcom,mmcc-msm8998.h").read_text()
    def defindex(sym):
        match=re.search(r"^#define\s+"+sym+r"\s+(0x[0-9a-fA-F]+|\d+)\b",hdr,re.M)
        assert match,sym
        return int(match.group(1),0)
    routes={(mmh,0xc9efa6ac):(vh,defindex("MMSS_CAMSS_JPEG0_VOTE_CLK")),
            (mmh,0x371ec109):(vh,defindex("MMSS_CAMSS_JPEG0_DMA_VOTE_CLK")),
            (mmh,0xfb32f31e):(dh0,6),(mmh,0x585ef6d4):(dh1,24),
            (mmh,0x87c1612):(dh0,9),(mmh,0x8067c5a3):(dh1,27)}
    # Legacy ext_* clock objects merely forward to the named DSI PLL
    # outputs; redirect those consumers to the real native mux outputs.
    cross=read("m9-cross-provider-clock-map.tsv")
    for row in cross:
        h={"cpu":cpuh,"dsi0":dh0,"dsi1":dh1}.get(row["old_provider"])
        if h is not None:routes[(h,int(row["legacy_id"],16))]=(h,int(row["native_index"]))
    maps11=collections.defaultdict(set)
    for row in read("m8-provider-clock-map.tsv"):
        if row["native_index"] and row["provider"] in ("mmcc","gpu_early"):
            maps11[row["provider"]].add(int(row["legacy_id"],16))
    m11unmapped=[];m11changes=[]
    def enabled(p):
        while True:
            if m11before[p].get("status",b"okay\0") not in (b"ok\0",b"okay\0"):return False
            if p=="/":return True
            p=p.rsplit("/",1)[0] or "/"
    for p,props in m11before.items():
        for prop in ("clocks","assigned-clocks","assigned-clock-parents"):
            if prop not in props:continue
            a=cells(props[prop]);out=list(a);i=0
            while i<len(a):
                h=a[i]
                if not h:i+=1;continue
                assert h in allh,(p,h)
                width=cells(m11before[allh[h]]["#clock-cells"])[0]
                assert i+1+width<=len(a)
                if h in (mmh,eh,cpuh,dh0,dh1):
                    assert width==1
                    ident=a[i+1];target=routes.get((h,ident))
                    if target:
                        out[i:i+2]=list(target);m11changes.append((p,prop,hex(ident),hex(target[0]),target[1]))
                    elif (h==mmh and ident in maps11["mmcc"]) or (h==eh and ident in maps11["gpu_early"]):
                        pass
                    elif p==dbg or not enabled(p):
                        m11unmapped.append((p,prop,hex(ident),"disabled diagnostic/consumer"))
                    else:
                        m11unmapped.append((p,prop,hex(ident),"ACTIVE: requires review"))
                i+=width+1
            if out!=a:put(p,prop,*out)
    # Keep unresolved active references visible and fail if the trial
    # introduces a new unresolved functional reference at an activated provider.
    with (dest/(dtb.stem+".m11-clock-redirects.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["consumer","property","old_id","new_phandle","new_index"]);w.writerows(m11changes)
    with (dest/(dtb.stem+".m11-unmapped.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["consumer","property","id","status"]);w.writerows(m11unmapped)
    # These are trial DTBs, so report active failures rather than claiming
    # boot readiness or disabling their devices. The separate flash gate
    # remains unconditional. CPU voltage/speedbin and GPU settings exact.
    after11=parse(dtb)
    for pll in (dsi0,dsi1):
        prefix=pll+"/qcom,platform-supply-entries"
        before_supply={p:v for p,v in m11before.items() if p==prefix or p.startswith(prefix+"/")}
        after_supply={p:v for p,v in after11.items() if p==prefix or p.startswith(prefix+"/")}
        assert before_supply==after_supply,(dtb.name,pll,"PLL supply subtree changed")
    for p in (cpu,gfx):
        for k,v in m11before[p].items():
            if "speedbin" in k or k.endswith("-supply"):
                assert after11[p][k]==v,(dtb,p,k)
    for p,props in m11before.items():
        for k,v in props.items():
            if k.endswith("-supply"):
                assert after11[p].get(k)==v,(dtb,p,k)
    with (dest/(dtb.stem+".m11.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==after11,(dtb,"M11 roundtrip changed properties")
    # M12a: validate the Samsung dual-rail data and the donor rate table.
    # Do not activate full GFXCC until source-clock dual votes, PLL votes,
    # voltage handoff and CRC power sequence have been reconciled.
    gf=after11[gfx]
    assert gf["compatible"]==b"qcom,gfxcc-8998-v2\0",(dtb,gfx)
    assert gf["vdd_mx-supply"]==gf["vdd_gpu_mx-supply"],(dtb,"MX supply identities")
    assert gf["vdd_gpucc-supply"]!=gf["vdd_mx-supply"],(dtb,"GX/MX supply identities")
    rates=[0,180000000,257000000,342000000,414000000,515000000,596000000,670000000,710000000]
    mx=[0,128,128,128,128,256,256,384,384]
    expected_gx=[x for i,freq in enumerate(rates) for x in (freq,i,mx[i])]
    expected_mx=[x for i,freq in enumerate(rates) for x in (freq,mx[i])]
    assert cells(gf["qcom,gfxfreq-speedbin0"])==expected_gx,(dtb,"GX/MX speedbin")
    assert cells(gf["qcom,gfxfreq-mx-speedbin0"])==expected_mx,(dtb,"PLL MX speedbin")
    src=(root/"drivers/clk/qcom/gpucc-msm8998.c").read_text()
    tbl=re.search(r"static struct freq_tbl ftbl_gfx3d_clk_src\[\] = \{(.*?)\};",src,re.S)
    assert tbl and [int(x) for x in re.findall(r"\bF\(\s*(\d+),",tbl[1])]==rates[1:],(dtb,"native GPU frequency table")
    assert "VDD_GPU_MX_FMAX_MAP1(MIN, 1420000500)" in src
    assert "VDD_GPU_MX_FMAX_MAP3(LOW, 414000000," in src
    levels=(root/"include/linux/regulator/rpm-smd-regulator.h").read_text()
    for name,level in (("MIN_SVS",48),("SVS",128),("NOM",256),("TURBO",384)):
        assert re.search(r"\bRPM_REGULATOR_LEVEL_"+name+r"\s*=\s*"+str(level)+r"\b",levels),name
    with (dest/(dtb.stem+".m12a-gpu-voltage-audit.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["gfx_hz","samsung_gx_corner","samsung_source_mx_level","samsung_pll_mx_min_active","donor_source_mx_vote","donor_branch_mx_level","donor_pll_mx_min_active"])
        for i,freq in enumerate(rates):
            w.writerow([freq,i,mx[i],128 if freq else "off", "none",mx[i] if freq else "off",48 if freq else "off"])
    print("M12a",dtb.name,"eight GPU rates and both Samsung voltage tables verified before M12b activation")
    # The donor's actual provider and legacy namespace mapping are used;
    # debug is still disabled. No fabricated PLL or diagnostic clock.
    put(gfx,"compatible","qcom,gpucc-msm8998",typ="s")
    put(gfx,"samsung,legacy-clock-ids")
    put(gfx,"samsung,legacy-gpu-voltage-votes")
    put(gfx,"#reset-cells",1)
    assert "clocks" not in gf and "clock-names" not in gf,(dtb,gfx)
    early_map={int(r["legacy_id"],16):r for r in read("m8-provider-clock-map.tsv") if r["provider"]=="gpu_early" and r["native_index"]}
    xo=early_map[0xc4e1a890]
    assert xo["native_symbol"]=="GPUCC_XO",xo
    put(gfx,"clocks",eh,0xc4e1a890);put(gfx,"clock-names","gpucc_xo",typ="s")
    gfx_map={int(r["legacy_id"],16):r for r in read("m8-provider-clock-map.tsv") if r["provider"]=="gfx" and r["native_index"]}
    assert gfx_map[0x917f76ef]["native_symbol"]=="GFX3D_CLK_SRC"
    assert gfx_map[0x95f01bd5]["native_symbol"]=="GPUCC_GFX3D_CLK"
    final12=parse(dtb)
    gfxh=cells(gf["phandle"])[0]
    hh={cells(v.get("phandle",v.get("linux,phandle",b"")))[0]:p for p,v in final12.items() if "phandle" in v or "linux,phandle" in v}
    def active12(path):
        while True:
            if final12[path].get("status",b"okay\0") not in (b"okay\0",b"ok\0"):return False
            if path=="/":return True
            path=path.rsplit("/",1)[0] or "/"
    refs12=[]
    for path,props in final12.items():
        for prop in ("clocks","assigned-clocks","assigned-clock-parents"):
            if prop not in props:continue
            a=cells(props[prop]);i=0
            while i<len(a):
                h=a[i];i+=1
                if not h:continue
                width=cells(final12[hh[h]]["#clock-cells"])[0]
                assert i+width<=len(a),(dtb,path,prop)
                if h==gfxh:
                    assert width==1
                    ident=a[i];mapped=ident in gfx_map
                    refs12.append((path,prop,hex(ident),active12(path),mapped))
                    assert mapped or not active12(path),(dtb,path,prop,hex(ident))
                i+=width
    assert all(final12[gfx][k]==v for k,v in gf.items() if k!="compatible"),(dtb,"GFX original properties changed")
    with (dest/(dtb.stem+".m12b-gfx-references.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["consumer","property","legacy_id","active","mapped"]);w.writerows(refs12)
    with (dest/(dtb.stem+".m12b.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final12,(dtb,"M12b DT roundtrip changed properties")
    print("M12b",dtb.name,"full GFXCC activated; active mapped references",sum(x[3] and x[4] for x in refs12),"active unmapped",sum(x[3] and not x[4] for x in refs12))
    # M13a: preserve the external audio wrapper and its original hash,
    # while using the actual native RPM LNBB2 resource as parent.
    audio="/soc/audio_ext_clk_lnbb"
    dp="/soc/qcom,mdss_dp_pll@c011000"
    hdmi="/soc/qcom,mdss_hdmi_pll@0xc9a0600"
    ap=final12[audio]
    assert ap["compatible"]==b"qcom,audio-ref-clk\0"
    assert ap["clock-names"]==b"osr_clk\0" and "qcom,node_has_rpm_clock" in ap
    assert not any(k.startswith("pinctrl") or "gpio" in k for k in ap)
    assert cells(ap["#clock-cells"])==[1]
    assert cells(ap["clocks"])==[ch,rpmmap[0xf83e6387]],(dtb,"LNBB2 native RPM parent")
    assert any(r["legacy_id"]=="0xf83e6387" and r["native_symbol"]=="RPM_SMD_LN_BB_CLK2" for r in read("m9-cross-provider-clock-map.tsv"))
    audioh=cells(ap["phandle"])[0]
    refs13=[]
    for path,props in final12.items():
        for prop in ("clocks","assigned-clocks","assigned-clock-parents"):
            if prop not in props:continue
            aa=cells(props[prop]);i=0
            while i<len(aa):
                h=aa[i];i+=1
                if not h:continue
                width=cells(final12[hh[h]]["#clock-cells"])[0]
                assert i+width<=len(aa),(dtb,path,prop)
                if h==audioh:
                    assert width==1 and aa[i]==0x57312343,(dtb,path,prop,aa[i])
                    refs13.append((path,prop,hex(aa[i]),active12(path)))
                i+=width
    assert refs13
    put(audio,"compatible","samsung,gts4l-audio-lnbb",typ="s")
    # External DP and HDMI keep their original binding pending migration.
    dp_props=final12[dp];hdmi_props=final12[hdmi]
    assert dp_props["compatible"]==b"qcom,mdss_dp_pll_8998\0"
    assert cells(dp_props["reg"])==[0xc011c00,0x190,0xc011000,0x910,0xc8c2300,8]
    assert dp_props["reg-names"]==b"pll_base\0phy_base\0gdsc_base\0"
    assert hdmi_props["compatible"]==b"qcom,mdss_hdmi_pll_8998\0"
    assert cells(hdmi_props["reg"])==[0xc9a0600,0xb10,0xc9a1200,0xe4,0xc8c2300,8]
    assert 0x800+0xf0+4<=0x910
    dp_src=(root/"drivers/clk/qcom/mdss/mdss-dp-pll-10nm.c").read_text()
    assert re.search(r"static struct clk_fixed_factor dp_phy_pll_link_clk\s*=\s*\{\s*\.div\s*=\s*10",dp_src)
    assert "!pll_res->ln_tx0_base || !pll_res->ln_tx1_base" in dp_src
    assert '"dp_phy_pll_link_clk"' in dp_src and '"dp_phy_pll_vco_div_clk"' in dp_src
    mm_src=(root/"drivers/clk/qcom/mmcc-msm8998.c").read_text()
    assert '"dp_link_clk_divsel_ten"' in mm_src and '"dp_vco_divided_clk_src_mux"' in mm_src
    with (dest/(dtb.stem+".m13a-external-clock-audit.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["provider","finding","status"])
        for path,prop,ident,act in refs13:
            w.writerow(["LNBB2 audio",f"{path} {prop} {ident} active={act}","native CCF wrapper; RPM parent retained"])
        w.writerows([
            ["DP","legacy divide 5 vs native divide 10","must preserve actual link/crypto rates"],
            ["DP","TX0 0xc011400, TX1 0xc011800 within existing PHY span; shared offsets verified","candidate subregions; not activated"],
            ["DP","MMCC parent names differ from registered native names","resolve before activation"],
            ["HDMI","legacy MSM8998 PLL has no matching native donor driver","port original hardware; do not substitute 28LPM"],
        ])
    final13=parse(dtb)
    assert final13[dp]==dp_props and final13[hdmi]==hdmi_props
    assert {k:v for k,v in final13[audio].items() if k!="compatible"}=={k:v for k,v in ap.items() if k!="compatible"}
    assert all(final13[p]==v for p,v in final12.items() if p!=audio),(dtb,"unrelated DT change")
    with (dest/(dtb.stem+".m13a.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final13,(dtb,"M13a DT roundtrip changed properties")
    print("M13a",dtb.name,"LNBB2 audio CCF wrapper activated; references",len(refs13),"DP and HDMI audit retained")
    # Keep all original DP resources and hashed consumer references.
    # Only the compatible selects the new silicon-specific CCF adapter.
    dph=cells(final13[dp]["phandle"])[0]
    dpmaps={0xcfe3f5dd:"link-div5",0xb5cfc6a8:"pixel-div2",0xe0da19c0:"pixel-div4",0x3f8197c2:"pixel-mux"}
    refsdp=[]
    for path,props in final13.items():
        for prop in ("clocks","assigned-clocks","assigned-clock-parents"):
            if prop not in props:continue
            aa=cells(props[prop]);i=0
            while i<len(aa):
                h=aa[i];i+=1
                if not h:continue
                width=cells(final13[hh[h]]["#clock-cells"])[0]
                assert i+width<=len(aa),(dtb,path,prop)
                if h==dph:
                    assert width==1 and aa[i] in dpmaps,(dtb,path,prop,aa[i])
                    refsdp.append((path,prop,hex(aa[i]),dpmaps[aa[i]],active12(path)))
                i+=width
    assert set(x[3] for x in refsdp)==set(dpmaps.values()),(dtb,refsdp)
    put(dp,"compatible","samsung,gts4l-mdss-dp-pll-8998",typ="s")
    final13b=parse(dtb)
    assert all(final13b[p]==v for p,v in final13.items() if p!=dp)
    assert {k:v for k,v in final13b[dp].items() if k!="compatible"}=={k:v for k,v in final13[dp].items() if k!="compatible"}
    with (dest/(dtb.stem+".m13b-dp-references.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["consumer","property","original_hash","native_clock","active"]);w.writerows(refsdp)
    with (dest/(dtb.stem+".m13b.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final13b,(dtb,"M13b DT roundtrip changed properties")
    print("M13b",dtb.name,"MSM8998 DP provider activated;",len(refsdp),"references; original PHY resources retained")
    # HDMI uses its original PLL and PHY ranges and supply constraints.
    hp=final13b[hdmi];hdmih=cells(hp["phandle"])[0]
    assert hp["reg-names"]==b"pll_base\0phy_base\0gdsc_base\0"
    assert hp["clock-names"]==b"iface_clk\0ref_clk\0ref_clk_src\0"
    assert cells(hp["#clock-cells"])==[1]
    for name in ("gdsc-supply","vdda-pll-supply","vdda-phy-supply"):
        assert cells(hp[name])[0] in hh
    supply=hdmi+"/qcom,platform-supply-entries"
    assert cells(final13b[supply]["#address-cells"])==[1]
    assert cells(final13b[supply]["#size-cells"])==[0]
    for i,name,uv,on,off in [(0,"gdsc",0,0,0),(1,"vdda-pll",1200000,14200,1),(2,"vdda-phy",1800000,13100,4)]:
        sp=final13b[supply+"/qcom,platform-supply-entry@"+str(i)]
        assert cells(sp["reg"])==[i] and sp["qcom,supply-name"]==name.encode()+b"\0"
        for key,value in [("min-voltage",uv),("max-voltage",uv),("enable-load",on),("disable-load",off)]:
            assert cells(sp["qcom,supply-"+key])==[value],(dtb,name,key)
    assert '"hdmipll"' in (root/"drivers/clk/qcom/mmcc-msm8998.c").read_text()
    # The highest original lane-3 TX register is inside the PLL mapping.
    assert 3*0x200+0x400+0x2c+4<=cells(hp["reg"])[1]
    refshdmi=[]
    for path,props in final13b.items():
        for prop in ("clocks","assigned-clocks","assigned-clock-parents"):
            if prop not in props:continue
            aa=cells(props[prop]);i=0
            while i<len(aa):
                h=aa[i];i+=1
                if not h:continue
                width=cells(final13b[hh[h]]["#clock-cells"])[0]
                assert i+width<=len(aa),(dtb,path,prop)
                if h==hdmih:
                    assert width==1 and aa[i]==0xbb7dc20d,(dtb,path,prop,aa[i])
                    refshdmi.append((path,prop,hex(aa[i]),"hdmipll",active12(path)))
                i+=width
    assert refshdmi and any(x[0]==mm for x in refshdmi)
    put(hdmi,"compatible","samsung,gts4l-mdss-hdmi-pll-8998",typ="s")
    final13c=parse(dtb)
    assert all(final13c[p]==v for p,v in final13b.items() if p!=hdmi)
    assert {k:v for k,v in final13c[hdmi].items() if k!="compatible"}=={k:v for k,v in hp.items() if k!="compatible"}
    with (dest/(dtb.stem+".m13c-hdmi-references.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["consumer","property","original_hash","native_clock","active"]);w.writerows(refshdmi)
    with (dest/(dtb.stem+".m13c.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final13c,(dtb,"M13c DT roundtrip changed properties")
    print("M13c",dtb.name,"MSM8998 HDMI provider activated;",len(refshdmi),"references; original three supply entries retained")
    # M14a: inventory the real Samsung PM8998 HC ADC and thermal paths.
    # Never reinterpret hardware channel IDs using the older VADC binding.
    def only_compat(c):
        # compare complete strings, not prefixes
        paths=[p for p,v in final13c.items() if c.encode() in v.get("compatible",b"").split(b"\0")]
        assert len(paths)==1,(dtb,c,paths)
        return paths[0]
    bat=only_compat("samsung,sec-battery")
    vadc=only_compat("qcom,qpnp-vadc-hc")
    tm=only_compat("qcom,qpnp-adc-tm-hc")
    bp=final13c[bat];vp=final13c[vadc];tp=final13c[tm]
    vh=cells(vp["phandle"])[0];th=cells(tp["phandle"])[0]
    assert cells(bp["qcom,sec-battery-vadc"])==[vh]
    assert cells(tp["qcom,adc_tm-vadc"])==[vh]
    assert cells(vp["reg"])==[0x3100,0x100] and cells(tp["reg"])==[0x3400,0x100]
    assert cells(vp["qcom,adc-bit-resolution"])==[15]
    assert cells(vp["qcom,adc-vdd-reference"])==[1875]
    assert "io-channels" not in bp and "io-channel-names" not in bp
    channels={cells(v["reg"])[0]:(p,v) for p,v in final13c.items() if p.rsplit("/",1)[0]==vadc and "reg" in v}
    adc_rows=[]
    for name,ch,label,table,src in [
        ("adc-temp",0x54,"bat_therm","temp","thermal_source"),
        ("adc-chg-temp",0x50,"chg_therm","chg_temp","chg_thermal_source"),
        ("adc-blkt-temp",0x55,"blanket_therm","blkt_temp","blkt_thermal_source"),
        ("adc-slave-chg-temp",0x53,"slave_therm","slave_chg_temp","slave_thermal_source")]:
        p,v=channels[ch]
        assert v["label"]==label.encode()+b"\0",(dtb,ch)
        assert v["qcom,calibration-type"]==b"ratiometric\0"
        assert cells(v["qcom,pre-div-channel-scaling"])==[0]
        assert cells(v["qcom,decimation"])==[0] and cells(v["qcom,hw-settle-time"])==[2]
        assert cells(v["qcom,fast-avg-setup"])==[0]
        x=cells(bp["battery,"+table+"_table_adc"])
        y=[n if n<2**31 else n-2**32 for n in cells(bp["battery,"+table+"_table_data"])]
        assert len(x)==len(y)==23 and all(a<b for a,b in zip(x,x[1:]))
        assert y==list(range(900,-201,-50))
        assert cells(bp["battery,"+src])==[2 if src=="thermal_source" else 1]
        for raw,temp in zip(x,y):
            adc_rows.append((name,hex(ch),label,raw,temp,"raw HC code; mapping not activated"))
    assert cells(bp["battery,adc_check_count"])==[5]
    assert cells(bp["battery,temp_adc_type"])==[1]
    assert cells(bp["battery,battery_check_type"])==[0]
    assert cells(bp["battery,usb_thermal_source"])==[0]
    assert cells(bp["battery,wpc_thermal_source"])==[0]
    assert cells(bp["battery,coil_thermal_source"])==[0]
    assert 0x56 not in channels and 0x84 not in channels
    with (dest/(dtb.stem+".m14a-battery-thermistors.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["iio_consumer_name","legacy_channel","board_label","raw_adc","temperature_deci_c","status"])
        w.writerows(adc_rows)
    # Preserve the entire Samsung policy and inventory every relevant
    # legacy provider reference, including non-battery clients.
    with (dest/(dtb.stem+".m14a-battery-policy.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["property","original_bytes_hex"])
        w.writerows((k,v.hex()) for k,v in sorted(bp.items()) if k.startswith("battery,"))
    with (dest/(dtb.stem+".m14a-adc-consumers.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["consumer","property","provider","active"])
        for path,props in final13c.items():
            for key,v in props.items():
                if key.endswith("-vadc") or key.endswith("-adc_tm"):
                    if len(v)==4 and cells(v)[0] in (vh,th):
                        w.writerow([path,key,"HC VADC" if cells(v)[0]==vh else "HC ADC-TM",active12(path)])
    for mode in ("event","normal","lpm"):
        for name,value in [("temp_highlimit_threshold",800),("temp_high_threshold",500),("temp_low_threshold",0)]:
            assert cells(bp["battery,"+name+"_"+mode])==[value]
    assert cells(bp["battery,chg_float_voltage"])==[4350]
    assert cells(bp["battery,swelling_drop_float_voltage"])==[4150]
    assert all(final13c[p]==m11before[p] for p in final13c if p==bat or p.startswith(vadc+"/") or p.startswith(tm+"/") or p in (vadc,tm))
    print("M14a",dtb.name,"4 thermistor mappings identified; 92 calibration points; battery and HC ADC/ADC-TM policy unchanged")
    # Trial provider binding; original channel properties are preserved.
    # No processed-voltage or nonexistent channel mapping is fabricated.
    put(vadc,"compatible","samsung,gts4l-pm8998-hc-vadc",typ="s")
    put(vadc,"#io-channel-cells",1)
    put(bat,"io-channels",vh,0x54,vh,0x50,vh,0x55,vh,0x53)
    put(bat,"io-channel-names","adc-temp","adc-chg-temp","adc-blkt-temp","adc-slave-chg-temp",typ="s")
    final14b=parse(dtb)
    assert all(final14b[p]==v for p,v in final13c.items() if p not in (vadc,bat))
    assert {k:v for k,v in final14b[vadc].items() if k not in ("compatible","#io-channel-cells")}=={k:v for k,v in vp.items() if k!="compatible"}
    assert {k:v for k,v in final14b[bat].items() if k not in ("io-channels","io-channel-names")}==bp
    assert cells(final14b[bat]["io-channels"])==[vh,0x54,vh,0x50,vh,0x55,vh,0x53]
    assert final14b[bat]["io-channel-names"]==b"adc-temp\0adc-chg-temp\0adc-blkt-temp\0adc-slave-chg-temp\0"
    with (dest/(dtb.stem+".m14b.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14b,(dtb,"M14b DT roundtrip changed properties")
    print("M14b",dtb.name,"HC IIO provider and four raw thermistor mappings activated in trial DTB; legacy ADC-TM unchanged")
    # Samsung thermistor bindings: exact old raw tables and channel IDs.
    therms=[]
    for compat,ch,label in [("samsung,sec-ap-thermistor",0x4d,"msm_therm"),("samsung,sec-wf-thermistor",0x57,"wifi_therm")]:
        paths=[p for p,v in final14b.items() if compat.encode() in v.get("compatible",b"").split(b"\0")]
        assert len(paths)==1,(dtb,compat,paths)
        path=paths[0];v=final14b[path]
        assert cells(v["qcom,therm-vadc"])==[vh] and cells(v["adc_channel"])==[ch]
        assert channels[ch][1]["label"]==label.encode()+b"\0"
        assert channels[ch][1]["qcom,calibration-type"]==b"ratiometric\0"
        x=cells(v["adc_array"])
        y=[n if n<2**31 else n-2**32 for n in cells(v["temp_array"])]
        assert len(x)==len(y)==23 and all(a<b for a,b in zip(x,x[1:]))
        assert y==list(range(900,-201,-50))
        assert "io-channels" not in v and "io-channel-names" not in v
        put(path,"io-channels",vh,ch)
        put(path,"io-channel-names","therm",typ="s")
        therms.append(path)
    final14d1=parse(dtb)
    assert all(final14d1[p]==v for p,v in final14b.items() if p not in therms)
    for p in therms:
        assert {k:v for k,v in final14d1[p].items() if k not in ("io-channels","io-channel-names")}==final14b[p]
    # Preserve SoC thermal policy; inventory native split resources but do not
    # activate TSENS without verified thermal zones/cooling and reset policy.
    tsens=[(p,v) for p,v in final14d1.items() if b"qcom,msm8998-tsens" in v.get("compatible",b"").split(b"\0")]
    assert len(tsens)==2
    rows=[]
    for p,v in sorted(tsens,key=lambda t:cells(t[1]["reg"])[0]):
        base,size=cells(v["reg"])
        assert base in (0x10aa000,0x10ad000) and size==0x2000
        assert v["reg-names"]==b"tsens_physical\0"
        cl=cells(v["qcom,client-id"]);hw=cells(v["qcom,sensor-id"])
        assert len(cl)==len(hw)==cells(v["qcom,sensors"])[0]
        for cid,hid in zip(cl,hw):
            rows.append((p,cid,hid,hex(base),hex(base+0x1000),"candidate only"))
    assert len(rows)==20 and len({r[1] for r in rows})==20
    with (dest/(dtb.stem+".m14d1-tsens-map.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["node","legacy_client","hardware_id","srot_base","tm_base","status"]);w.writerows(rows)
    policy=[(p,v) for p,v in final14d1.items() if b"qcom,msm-thermal" in v.get("compatible",b"").split(b"\0")]
    assert len(policy)==1
    path,v=policy[0]
    for k,val in [("qcom,poll-ms",100),("qcom,therm-reset-temp",115),("qcom,core-limit-temp",70),("qcom,hotplug-temp",105)]:
        assert cells(v[k])==[val],(dtb,k)
    with (dest/(dtb.stem+".m14d1-soc-policy.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["node","property","original_bytes_hex"])
        for p,props in final14d1.items():
            if p==path or p.startswith(path+"/"):
                w.writerows((p,k,v.hex()) for k,v in sorted(props.items()))
    with (dest/(dtb.stem+".m14d1.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d1,(dtb,"M14d1 DT roundtrip changed properties")
    print("M14d1",dtb.name,"AP/WiFi thermistors mapped; 46 calibration points; 20 TSENS IDs audited; SoC policy unchanged")
    # Native TSENS split and one OF thermal zone per original client.
    # Critical shutdown is a trial software equivalent of the numerical
    # threshold only, not the legacy hardware reset or CPU hotplug policy.
    assert "/thermal-zones" not in final14d1
    handles={cells(v[k])[0] for v in final14d1.values() for k in ("phandle","linux,phandle") if k in v}
    next_handle=max(handles)+1
    new("/thermal-zones")
    changes={}
    zones={}
    for p,v in tsens:
        base,size=cells(v["reg"])
        assert size==0x2000
        put(p,"reg",base,0x1000,base+0x1000,0x1000)
        put(p,"reg-names","tsens_srot_physical","tsens_tm_physical",typ="s")
        put(p,"#thermal-sensor-cells",1)
        put(p,"samsung,gts4l-strict-valid")
        if "phandle" in v:
            h=cells(v["phandle"])[0]
        elif "linux,phandle" in v:
            h=cells(v["linux,phandle"])[0]
            put(p,"phandle",h)
        else:
            h=next_handle;next_handle+=1
            put(p,"phandle",h)
        changes[p]=h
        for cid,hid in zip(cells(v["qcom,client-id"]),cells(v["qcom,sensor-id"])):
            zone="/thermal-zones/tsens_tz_sensor"+str(cid)
            assert zone not in zones
            new(zone)
            put(zone,"thermal-sensors",h,hid)
            put(zone,"polling-delay",100)
            put(zone,"polling-delay-passive",100)
            new(zone+"/trips")
            trip=zone+"/trips/critical"
            new(trip)
            put(trip,"temperature",115000)
            put(trip,"hysteresis",10000)
            put(trip,"type","critical",typ="s")
            zones[zone]=(cid,hid,h)
    final14d2a=parse(dtb)
    assert len(zones)==20
    assert all(final14d2a[p]==v for p,v in final14d1.items() if p not in changes)
    for p,h in changes.items():
        v=final14d1[p];w=final14d2a[p]
        base,size=cells(v["reg"])
        assert cells(w["reg"])==[base,0x1000,base+0x1000,0x1000]
        assert w["reg-names"]==b"tsens_srot_physical\0tsens_tm_physical\0"
        assert cells(w["#thermal-sensor-cells"])==[1] and w["samsung,gts4l-strict-valid"]==b""
        assert {k:x for k,x in w.items() if k not in ("reg","reg-names","phandle","#thermal-sensor-cells","samsung,gts4l-strict-valid")}=={k:x for k,x in v.items() if k not in ("reg","reg-names","phandle")}
    for zone,(cid,hid,h) in zones.items():
        v=final14d2a[zone];t=final14d2a[zone+"/trips/critical"]
        assert cells(v["thermal-sensors"])==[h,hid]
        assert cells(v["polling-delay"])==[100]
        assert cells(t["temperature"])==[115000] and t["type"]==b"critical\0"
    with (dest/(dtb.stem+".m14d2a-tsens-zones.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["zone","original_client","hardware_id","provider","critical_millicelsius"])
        w.writerows((z,cid,hid,hex(h),115000) for z,(cid,hid,h) in zones.items())
    with (dest/(dtb.stem+".m14d2a.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2a,(dtb,"M14d2a DT roundtrip changed properties")
    print("M14d2a",dtb.name,"20 named TSENS zones; native split resources; 115C critical shutdown trial")
    # Follow original CPU -> limits-info -> temperature-sensor phandles,
    # never infer sensor IDs from sequential CPU numbers.
    hmap={cells(v["phandle"])[0]:p for p,v in final14d2a.items() if "phandle" in v}
    cpu_rows=[]
    for p,v in final14d2a.items():
        if v.get("device_type")!=b"cpu\0":
            continue
        reg=cells(v["reg"])
        assert len(reg)==2 and reg[0]==0
        mpidr=reg[1]
        assert mpidr in (0,1,2,3,0x100,0x101,0x102,0x103)
        idx=(mpidr>>8)*4+(mpidr&0xff)
        lim=hmap[cells(v["qcom,limits-info"])[0]]
        lp=final14d2a[lim]
        assert lp["qcom,hotplug-mitigation-enable"]==b""
        assert "qcom,boot-frequency-mitigate" not in lp and "qcom,emergency-frequency-mitigate" not in lp
        sp=hmap[cells(lp["qcom,temperature-sensor"])[0]]
        name=final14d2a[sp]["qcom,sensor-name"].rstrip(b"\0").decode()
        assert "/thermal-zones/"+name in zones
        cid,hid,h=zones["/thermal-zones/"+name]
        cpu_rows.append((idx,hex(mpidr),name,cid,hid,"boot CPU retained" if idx==0 else "hotplug eligible"))
    cpu_rows.sort()
    assert [row[0] for row in cpu_rows]==list(range(8))
    assert [row[3] for row in cpu_rows]==[1,2,3,4,7,8,9,10]
    thermal_path,thermal_props=policy[0]
    for k,val in [("qcom,core-temp-hysteresis",10),("qcom,hotplug-temp-hysteresis",20),("qcom,sensor-id",1)]:
        assert cells(thermal_props[k])==[val]
    assert thermal_props["qcom,online-hotplug-core"]==b""
    put(thermal_path,"samsung,gts4l-native-core-thermal")
    final14d2b1=parse(dtb)
    assert all(final14d2b1[p]==v for p,v in final14d2a.items() if p!=thermal_path)
    assert {k:v for k,v in final14d2b1[thermal_path].items() if k!="samsung,gts4l-native-core-thermal"}==final14d2a[thermal_path]
    with (dest/(dtb.stem+".m14d2b1-cpu-thermal.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["cpu","mpidr","sensor_name","legacy_client","hardware_id","trial_status"]);w.writerows(cpu_rows)
    with (dest/(dtb.stem+".m14d2b1.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2b1,(dtb,"M14d2b1 DT roundtrip changed properties")
    print("M14d2b1",dtb.name,"8 original CPU sensor associations; 7 eligible hotplug CPUs; 70/60C and 105/85C trial thresholds")
    # Validate original provider identities and preserve all raw policy
    # values. The legacy property names call these microvolts, but RPM
    # floor levels and CPR corner IDs are not physical voltages.
    v=final14d2b1[thermal_path]
    assert cells(v["qcom,vdd-restriction-temp"])==[5]
    assert cells(v["qcom,vdd-restriction-temp-hysteresis"])==[10]
    assert "qcom,vdd-restriction-sensor-id" not in v
    assert "qcom,disable-vdd-rstr" not in v
    hmap={cells(props["phandle"])[0]:p for p,props in final14d2b1.items() if "phandle" in props}
    dig=hmap[cells(v["vdd-dig-supply"])[0]]
    gfx=hmap[cells(v["vdd-gfx-supply"])[0]]
    dp=final14d2b1[dig];gp=final14d2b1[gfx]
    assert dp["regulator-name"]==b"pm8998_s1_floor_level\0"
    assert dp["qcom,use-voltage-floor-level"]==b""
    assert cells(dp["regulator-min-microvolt"])==[16]
    assert cells(dp["regulator-max-microvolt"])==[384]
    assert cells(gp["regulator-min-microvolt"])==[1]
    assert cells(gp["regulator-max-microvolt"])==[8]
    assert len(cells(gp["qcom,corner-frequencies"]))==8
    expected=[("vdd-dig",[256,384,384],0,dig,"RPM floor level"),("vdd-gfx",[5,6,6],1,gfx,"CPR corner"),("vdd-apps",[1248000],0,"CPU policies","kHz minimum")]
    rows=[]
    for name,levels,minimum,provider,units in expected:
        p=thermal_path+"/qcom,"+name+"-rstr"
        props=final14d2b1[p]
        assert props["qcom,vdd-rstr-reg"]==name.encode()+b"\0"
        assert cells(props["qcom,levels"])==levels
        if name=="vdd-apps":
            assert props["qcom,freq-req"]==b""
        else:
            assert cells(props["qcom,min-level"])==[minimum]
        rows.append((name,provider,units,",".join(map(str,levels)),minimum,"audit only"))
    with (dest/(dtb.stem+".m14d2b2a-cold-rails.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["rail","provider","units","levels","legacy_release_min","status"])
        w.writerows(rows)
    assert parse(dtb)==final14d2b1
    print("M14d2b2a",dtb.name,"3 cold restriction rails audited; all 20 TSENS; enable <=5C, release >10C; no votes activated")
    # Independent sibling device: preserve the original policy node and
    # regulator handles unchanged; no dummy regulator or voltage aliases.
    cold=thermal_path.rsplit("/",1)[0]+"/gts4l-cold-thermal"
    assert cold not in final14d2b1
    names=[z.rsplit("/",1)[1] for z in sorted(zones,key=lambda z:zones[z][0])]
    assert len(names)==len(set(names))==20
    new(cold)
    put(cold,"compatible","samsung,gts4l-cold-thermal",typ="s")
    put(cold,"vdd-dig-supply",cells(v["vdd-dig-supply"])[0])
    put(cold,"vdd-gfx-supply",cells(v["vdd-gfx-supply"])[0])
    put(cold,"polling-delay",100)
    put(cold,"samsung,cold-enable-millicelsius",5000)
    put(cold,"samsung,cold-release-millicelsius",10000)
    put(cold,"samsung,dig-floor-level",256)
    put(cold,"samsung,gfx-corner",5)
    put(cold,"samsung,cpu-floor-khz",1248000)
    put(cold,"samsung,thermal-zone-names",*names,typ="s")
    final14d2b2b=parse(dtb)
    assert set(final14d2b2b)==set(final14d2b1)|{cold}
    assert all(final14d2b2b[p]==v for p,v in final14d2b1.items())
    cp=final14d2b2b[cold]
    assert cp["vdd-dig-supply"]==v["vdd-dig-supply"] and cp["vdd-gfx-supply"]==v["vdd-gfx-supply"]
    assert cp["samsung,thermal-zone-names"]==b"".join(n.encode()+b"\0" for n in names)
    with (dest/(dtb.stem+".m14d2b2b.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2b2b,(dtb,"M14d2b2b DT roundtrip changed properties")
    print("M14d2b2b",dtb.name,"cold controller trial: 20 original zones; DIG 256; GFX 5; CPU 1248000 kHz")
    # Audit original cluster LMH references; no donor register ranges,
    # algorithms or thresholds are installed in this milestone.
    lmhs=[(p,v) for p,v in final14d2b2b.items() if b"qcom,msm-hw-limits" in v.get("compatible",b"").split(b"\0")]
    assert len(lmhs)==2
    lmhmap={}
    for p,v in lmhs:
        irq=cells(v["interrupts"])
        assert irq in ([0,37,4],[0,38,4])
        idx=irq[1]-37
        assert cells(v["ss,high-thresh"])==[85000]
        lmhmap[cells(v["phandle"])[0]]=(idx,p)
    refs=[]
    for p,v in final14d2b2b.items():
        if v.get("device_type")!=b"cpu\0":
            continue
        mpidr=cells(v["reg"])[1]
        idx,path=lmhmap[cells(v["qcom,lmh-dcvs"])[0]]
        assert idx==mpidr>>8
        refs.append((hex(mpidr),idx,path,37+idx,85000,65000,hex([0x179c1b04,0x179c3b04][idx]),hex([0x179ce808,0x179cc808][idx])))
    assert len(refs)==8
    with (dest/(dtb.stem+".m14d2c1-lmh.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["cpu_mpidr","cluster","original_node","gic_spi","high_millicelsius","arm_millicelsius","legacy_request_register","legacy_irq_clear"]);w.writerows(sorted(refs))
    put("/thermal-zones","samsung,gts4l-secure-reset-trial")
    put("/thermal-zones","samsung,secure-reset-zone-names",*names,typ="s")
    final14d2c1=parse(dtb)
    assert set(final14d2c1)==set(final14d2b2b)
    assert all(final14d2c1[p]==v for p,v in final14d2b2b.items() if p!="/thermal-zones")
    assert final14d2c1["/thermal-zones"]["samsung,secure-reset-zone-names"]==b"".join(n.encode()+b"\0" for n in names)
    with (dest/(dtb.stem+".m14d2c1.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2c1,(dtb,"M14d2c1 DT roundtrip changed properties")
    print("M14d2c1",dtb.name,"8 LMH CPU references; 85C high/65C arm; 20 guarded secure reset zones")
    # Bind only the observer to the existing OSM child nodes. The old
    # compatible is replaced to avoid an unintended donor driver binding.
    for p,v in lmhs:
        idx=cells(v["interrupts"])[1]-37
        put(p,"compatible","samsung,gts4l-lmh-observer",typ="s")
        put(p,"samsung,gts4l-lmh-observe")
        put(p,"samsung,cluster",idx)
        put(p,"samsung,request-register",[0x179c1b04,0x179c3b04][idx])
        put(p,"samsung,irq-clear-register",[0x179ce808,0x179cc808][idx])
        put(p,"samsung,arm-threshold",65000)
    final14d2c2a=parse(dtb)
    assert set(final14d2c2a)==set(final14d2c1)
    lmhp={p for p,v in lmhs}
    assert all(final14d2c2a[p]==v for p,v in final14d2c1.items() if p not in lmhp)
    for p,v in lmhs:
        w=final14d2c2a[p]
        assert {k:x for k,x in w.items() if not k.startswith("samsung,") and k!="compatible"}=={k:x for k,x in v.items() if k!="compatible"}
    with (dest/(dtb.stem+".m14d2c2a.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2c2a,(dtb,"M14d2c2a DT roundtrip changed properties")
    print("M14d2c2a",dtb.name,"2 original LMH cluster observers; no firmware writes or IRQ claims")
    for p,v in lmhs:
        put(p,"samsung,gts4l-lmh-program-trial")
    final14d2c2b=parse(dtb)
    assert set(final14d2c2b)==set(final14d2c2a)
    assert all(final14d2c2b[p]==v for p,v in final14d2c2a.items() if p not in lmhp)
    for p in lmhp:
        assert final14d2c2b[p]["samsung,gts4l-lmh-program-trial"]==b""
        assert {k:v for k,v in final14d2c2b[p].items() if k!="samsung,gts4l-lmh-program-trial"}==final14d2c2a[p]
    with (dest/(dtb.stem+".m14d2c2b.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2c2b,(dtb,"M14d2c2b DT roundtrip changed properties")
    print("M14d2c2b",dtb.name,"2 LMH activation trial flags; original 85/84.5/65C thresholds and IRQs preserved")
    # Original policy enables these algorithms when OSM is available.
    # The legacy OSM driver populates these exact children after OPP setup.
    assert final14d2c2b[thermal_path]["clock-names"]==b"osm\0"
    osm_ref=cells(final14d2c2b[thermal_path]["clocks"])[0]
    osm_paths=[p for p,v in final14d2c2b.items() if "phandle" in v and cells(v["phandle"])==[osm_ref]]
    assert len(osm_paths)==1
    for p in lmhp:
        assert p.rsplit("/",1)[0]==osm_paths[0],(p,osm_paths)
        put(p,"samsung,gts4l-lmh-rel-crnt-trial")
    final14d2c3=parse(dtb)
    assert set(final14d2c3)==set(final14d2c2b)
    assert all(final14d2c3[p]==v for p,v in final14d2c2b.items() if p not in lmhp)
    for p in lmhp:
        assert final14d2c3[p]["samsung,gts4l-lmh-rel-crnt-trial"]==b""
        assert {k:v for k,v in final14d2c3[p].items() if k!="samsung,gts4l-lmh-rel-crnt-trial"}==final14d2c2b[p]
    with (dest/(dtb.stem+".m14d2c3.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d2c3,(dtb,"M14d2c3 DT roundtrip changed properties")
    print("M14d2c3",dtb.name,"2 original OSM children; 4 independent REL/CRNT enable requests in trial")
    alarms=[(p,v) for p,v in final14d2c3.items() if b"qcom,qpnp-temp-alarm" in v.get("compatible",b"").split(b"\0")]
    assert len(alarms)==2
    assert {v["label"] for p,v in alarms}=={b"pm8998_tz\0",b"pm8005_tz\0"}
    assert channels[6][1]["label"]==b"die_temp\0"
    assert cells(channels[6][1]["qcom,pre-div-channel-scaling"])==[0]
    assert cells(channels[6][1]["qcom,scale-function"])==[3]
    for p,v in alarms:
        assert cells(v["reg"])==[0x2400,0x100]
        assert not any(k in v for k in ("qcom,threshold-set","qcom,clock-rate","qcom,allow-override"))
        put(p,"compatible","samsung,gts4l-pmic-alarm",typ="s")
        if v["label"]==b"pm8998_tz\0":
            assert cells(v["interrupts"])==[0,0x24,0,1]
            assert cells(v["qcom,channel-num"])==[6]
            assert cells(v["qcom,temp_alarm-vadc"])==[vh]
            put(p,"io-channels",vh,6)
            put(p,"io-channel-names","thermal",typ="s")
        else:
            assert cells(v["interrupts"])==[4,0x24,0,1]
            assert "qcom,channel-num" not in v and "qcom,temp_alarm-vadc" not in v
    final14d3a=parse(dtb)
    alarm_paths={p for p,v in alarms}
    assert set(final14d3a)==set(final14d2c3)
    assert all(final14d3a[p]==v for p,v in final14d2c3.items() if p not in alarm_paths)
    for p,v in alarms:
        assert {k:x for k,x in final14d3a[p].items() if k not in ("compatible","io-channels","io-channel-names")}=={k:x for k,x in v.items() if k!="compatible"}
    with (dest/(dtb.stem+".m14d3a.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d3a,(dtb,"M14d3a DT roundtrip changed properties")
    print("M14d3a",dtb.name,"2 PMIC alarms; PM8998 raw die ADC; PM8005 stage estimates; threshold/clock unchanged")
    tm_paths=[p for p,v in final14d3a.items() if b"qcom,qpnp-adc-tm-hc" in v.get("compatible",b"").split(b"\0")]
    assert len(tm_paths)==1
    tm=tm_paths[0];tv=final14d3a[tm]
    assert cells(tv["reg"])==[0x3400,0x100]
    assert cells(tv["interrupts"])==[0,0x34,0,1]
    assert cells(tv["qcom,adc_tm-vadc"])==[vh]
    assert cells(tv["qcom,adc-bit-resolution"])==[15]
    assert cells(tv["qcom,adc-vdd-reference"])==[1875]
    assert cells(tv["qcom,decimation"])==cells(tv["qcom,fast-avg-setup"])==[0]
    print("M14d3b2b2",dtb.name,"optional ADC-TM external supplies:",[k for k in ("hkadc_ldo-supply","hkadc_ok-supply") if k in tv])
    mapping=[(0x83,0x60,"vph_pwr",0,1,False),(0x4d,0x68,"msm_therm",2,0,True),(0x51,0x70,"quiet_therm",2,0,True),(0x4c,0x78,"xo_therm",4,0,True)]
    kids={cells(v["reg"])[0]:(p,v) for p,v in final14d3a.items() if p.rsplit("/",1)[0]==tm}
    assert set(kids)=={r[0] for r in mapping}
    for ch,slot,name,scale,prescale,therm in mapping:
        p,v=kids[ch]
        assert v["label"]==channels[ch][1]["label"]==name.encode()+b"\0"
        assert cells(v["qcom,btm-channel-number"])==[slot]
        assert cells(v["qcom,scale-function"])==cells(channels[ch][1]["qcom,scale-function"])==[scale]
        assert cells(v["qcom,pre-div-channel-scaling"])==[prescale]
        assert v["qcom,calibration-type"]== (b"ratiometric\0" if therm else b"absolute\0")
        assert ("qcom,thermal-node" in v)==therm
        assert cells(v["qcom,hw-settle-time"])==[2 if therm else 0]
    put(tm,"compatible","samsung,gts4l-adc-tm-measure",typ="s")
    put(tm,"io-channels",vh,0x4d,vh,0x51,vh,0x4c,vh,0x83)
    put(tm,"io-channel-names","msm_therm","quiet_therm","xo_therm","vph_pwr",typ="s")
    final14d3b1=parse(dtb)
    assert set(final14d3b1)==set(final14d3a)
    assert all(final14d3b1[p]==v for p,v in final14d3a.items() if p!=tm)
    assert {k:v for k,v in final14d3b1[tm].items() if k not in ("compatible","io-channels","io-channel-names")}=={k:v for k,v in tv.items() if k!="compatible"}
    with (dest/(dtb.stem+".m14d3b1-adc-tm-slots.tsv")).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(["channel","slot","label","scale","prescale","thermal_node"])
        w.writerows((hex(c),hex(slot),name,scale,pre,therm) for c,slot,name,scale,pre,therm in mapping)
    with (dest/(dtb.stem+".m14d3b1.dtc.log")).open("w") as err:
        subprocess.run(["dtc","-I","dtb","-O","dts","-o",str(target),str(dtb)],stderr=err,check=True)
        subprocess.run(["dtc","-I","dts","-O","dtb","-o",str(dtb),str(target)],stderr=err,check=True)
    assert parse(dtb)==final14d3b1,(dtb,"M14d3b1 DT roundtrip changed properties")
    print("M14d3c",dtb.name,"3 native thermal measurements and 1 read-only VPH channel; slot zero remains reserved")
    print("M11",dtb.name,"redirects",len(m11changes),"unmapped activated-provider references",len(m11unmapped),"active",sum(x[3].startswith("ACTIVE") for x in m11unmapped))

    report.extend((dtb.name,*x) for x in changes)
    print("M10",dtb.name,"RPM consumer references redirected",counts["rpm"],"GCC references covered",counts["gcc"],"unmapped",len(unresolved))
with (dest/"m10-rpm-clock-redirects.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["dtb","consumer","property","legacy_id","provider","native_index"]);w.writerows(report)
(dest/"M10-BOOT-GATE.txt").write_text(
    "NOT FLASHABLE. Trial DTBs activate native RPM transport, RPM clocks, and GCC. "
    "M7-M9 reports are baseline/pre-activation; M10 redirects are actual trial changes. "
    "No regulator resource or voltage constraints altered. GCC reset register tables checked; "
    "fixed-factor clocks have independent legacy lookup. Hardware semantics, RPM probe/SMEM transport, "
    "MMCC/GPU/CPU/PLL provider activation, ADC/thermal, vendor ABI and board boot remain unverified.\n")
PY
cat > "$dest/M11-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Trial DTBs activate CPU OSM, early GPUCC, MMCC, JPEG voters and internal DSI PLL providers. All CPU speedbin properties, original regulator supply references and validated DSI GDSC supply subtrees are preserved. Legacy debug controller is explicitly disabled. Full GFXCC still needs GPU MX voltage-vote reconciliation; DP and HDMI PLLs, external audio clock, ADC/thermal, storage and Android ABI are not validated. Any active unresolved references in the M11 reports are blockers. M7-M9 reports describe the baseline rather than final trial DTBs.
EOF
cat > "$dest/M12A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M12a does not activate full GFXCC. Samsung's source clock votes both GX and MX; donor source votes GX only and its branch votes MX. Samsung's PLL uses the first active entry of the parsed MX class (128); donor PLL uses MIN_SVS (48). Preserve source-clock votes independently of the branch, including GDSC root-clock use. The donor's droop write is corrected to 0x0430 after CRC, following Samsung's sequence. CRC sequencing, handoff, regulator lifetime and rate transitions remain unvalidated. The M11.1 DT activation scope is unchanged.
EOF
cat > "$dest/M12B-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Full GFXCC trial uses Samsung's source GX+MX and independent PLL MX votes read from the original tables; branch vote removed only for the opt-in Samsung node. Early GPUCC dependency explicit. CRC frequency indices corrected, checked rate/enable errors and collapse path added. The donor CRC power/reset sequence, parent rates, CCF handoff/rollback and regulator-provider operation still require hardware validation. No debug clock alias, no frequency or original regulator-table change. External PLL/audio, battery/thermal and Android runtime remain blockers. M12a audit describes pre-activation data; M12b reference report describes final trial DTBs.
EOF
cat > "$dest/M13A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M13a integrates only the board-specific LNBB2 audio wrapper using native CCF and the existing RPM LNBB2 parent; original consumer phandle/hash is unchanged. DP native provider registration errors now propagate. DP /5 versus /10, MMCC parent names, PHY subregions and rate/power sequencing require reconciliation before activation. HDMI requires the real MSM8998 PLL implementation. Battery/thermal and Android runtime remain unverified.
EOF
cat > "$dest/M13B-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M13b ports original Samsung MSM8998 DP register programming and PHY-relative lane offsets into a CCF provider. Native /5 link and /2,/4 pixel clocks retain legacy hashes. The MMCC DP pixel clock uses donor DP-specific operations instead of generic table-based ops. No unsupported 8.1 Gbps mode. All original DP resources and supply references retained. DP PLL resource lifetime, CCF handoff, pixel fractional rate and physical link training remain unvalidated. HDMI still lacks its real provider. Battery/thermal and Android runtime remain blockers.
EOF
cat > "$dest/M13C-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M13c ports original MSM8998 HDMI PLL arithmetic and register programming into CCF using Samsung's original 3.3 PHY programming variant (not a regulator-voltage setting). Retains original 25-600 MHz rate bounds, GDSC and 1.2/1.8 V supplies, MMIO and consumer hash. Invalid divider selection returns an error instead of arbitrary fallback. Atomic updates restricted to fractional-only changes. Original hardware rate readback was not implemented and no bootloader handoff state is fabricated. Physical HDMI/DP link operation, MMCC clock probe ordering, regulator lifetime, battery/thermal and Android ABI remain unverified.
EOF
cat > "$dest/M13C1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M13c compiled successfully but emitted a missing Kbuild DTB output directory error, legacy extract-ikconfig broken pipe and one modpost section mismatch summary. M13c.1 guards the optional Kbuild scan, independently validates the compressed embedded config and enables full modpost diagnostics without enabling CONFIG_DEBUG_SECTION_MISMATCH or changing compiler inlining. Section mismatch is not suppressed or assumed harmless; inspect m13c1-section-mismatches.txt before subsequent integration. No HDMI, DP, GPU, or power-driver changes.
EOF
cat > "$dest/M13C2-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M13c.1 eliminated both build tooling errors and exposed the sole modpost mismatch: spm_regulator_init is __init but exported. M13c.2 removes the unnecessary export, retains built-in arch_initcall and original initialization ordering, inventories source references and requires zero section mismatch diagnostics plus absence of the export in linked symbols. Existing unrelated compiler warnings and physical hardware validation remain open.
EOF
cat > "$dest/M14A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M14a audits the original PM8998 HC VADC and ADC-TM providers and Samsung raw-code thermistor tables, records legacy provider consumers and checks preserved battery charging policy. No ADC binding is activated. Required battery, charger, blanket and slave thermistors use channel IDs 0x54,0x50,0x55,0x53. Native IIO provider must preserve HC register programming, calibration, conversion and raw code semantics. Legacy ADC-TM clients (thermal, ICNSS and others) need separate review. Battery ID and VBAT voltage paths are not assumed supported by this board's HC DT channels. ADC failure propagation into charging decisions remains a boot blocker. No battery/thermal limits changed.
EOF
cat > "$dest/M14B-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M14b adds a PM8998-specific raw-only IIO provider with original HC register sequence, raw code validity, bounded polling, hold/disable cleanup and explicit reference pair checks. Trial DTBs map four original Samsung thermistors only; no processed temperature or voltage scaling, no invented channels. The explicit reference check and polling instead of IRQ are deliberate trial choices and need real hardware validation. Legacy VADC users, ADC-TM, calibration compatibility, charging fault propagation, warm-reset/PM behavior and thermal protection remain unvalidated. Do not boot or charge with this trial.
EOF
cat > "$dest/M14C-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M14c corrects positive IIO_VAL_INT success handling, rejects unsupported processed voltage paths, corrects false-success ADC temperature errors, validates sample count and physical table boundaries, and requires a complete four-sensor sample before normal charge enables. Trial latch persists until reboot; invalid readings do not overwrite reported temperatures as a group. Main battery monitor skips recharge/current selection after a fault; normal charging command propagates supply errors and attempts charging off on enable failure. Legacy direct charger controls, initial charger hardware state, concurrency across power_supply callbacks, sysfs status reporting, PM suspend/polling, ADC-TM and actual fail-safe shutdown are NOT validated. No claim of physical charging safety; do not boot this trial. Original DT charging policy untouched.
EOF
cat > "$dest/M14D1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M14d1 ports Samsung AP/WiFi thermistor raw ADC measurements, preserves sec class names and deci-C temperature ABI, rejects invalid/out-of-table measurements, preserves original seven-sample trimmed average, and audits 20 legacy TSENS sensor IDs and ten register offsets. Native TSENS compiled but resource binding and thermal zone/cooling/reset policy migration remain incomplete; ADC-TM, PMIC alarms, ICNSS clients and charging interlock hardware behavior remain blockers. No change to original thermal limits. Do not boot this trial.
EOF
cat > "$dest/M14D2A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Native TSENS resource split and 20 original client names mapped to exact hardware sensor IDs. Strict validity rejects three invalid samples, guards null IRQ zone pointers and requires all original IDs to be enabled and registered. Trial OF zones use 100ms polling and 115C critical shutdown; this preserves the numeric reset threshold but is not equivalent to Samsung's legacy hardware thermal reset, CPU hotplug or voltage restriction policy. Existing TSENS watchdog and first-round BUG behavior retained pending dedicated analysis. No 70C core-limit or 105C hotplug policy activated. ADC-TM, PMIC alarms, other thermal clients, charging and physical runtime validation remain blockers. Do not boot.
EOF
cat > "$dest/M14D2B1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M14d2b1 audits original CPU->limits-info->sensor links and introduces native device-hotplug trial at original 70/60C aggregate and 105/85C per-core hysteresis, 100ms freezable polling, independent reasons, boot CPU excluded, only own successful offline transitions eligible for recovery, incomplete readings block recovery. Continuous aggregate policy is a conservative trial departure from original boot-polling-to-userspace transition; no thermal hotplug veto against external re-online, and arbitration with core_ctl/userspace, zone lifetimes, startup, suspend and thermal hardware behavior still need testing. Frequency flags are absent in original CPU limit nodes; no new frequency or voltage votes. Original secure bite, cold voltage restrictions, hardware limits, PMIC alarms and ADC-TM remain unported. Do not boot.
EOF
cat > "$dest/M14D2B2A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Source and DT audit verifies original all-TSENS 5C enable / >10C release, PM8998 S1 RPM floor level 256, GPU CPR corner 5, and CPU minimum frequency 1248000 kHz. Original release values are 0,1,0 respectively; RPM provider constraint starts at level 16. No votes activated. Host policy test checks exact boundaries, unknown startup and invalid-sample release prevention. Native SCM service 1 command 8 atomic interface exists in source, but secure-device check and firmware availability/runtime semantics, Samsung reset counters/debug upload, and emergency fallback are unresolved; no secure call issued. CPU minimum frequency arbitration, provider probe and release semantics require further validation before activation. Existing critical shutdown and hotplug trial retained. Do not boot.
EOF
cat > "$dest/M14D2B2B-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Trial cold controller uses original 20 TSENS names and 5C/>10C policy, regulator consumers for DIG RPM floor 256 and GFX CPR corner 5, original release requests 0 (core clamps to 16) and 1, CPU minimum 1248000 kHz capped by current policy maximum. Failed votes retried, successful partial votes retained, CPU floor requested only after both rail requests succeed, incomplete data cannot release cold policy. Independent probe so missing cold providers do not block hotplug. No SCM reset invocation added; original native critical shutdown trial remains. Regulator provider binding/probe and actual RPM/CPR votes, CPU frequency notifier ordering/rounding and void cpufreq_update_policy result, startup unknown state, concurrency, suspend and shutdown behavior, actual sensor operation, hardware limits, PMIC alarm and ADC-TM remain boot blockers. No hardware charging or boot test authorized.
EOF
cat > "$dest/M14D2C1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Secure reset trial uses original SCM service 1 command 8 only for the 20 audited TSENS names, the original 115C critical threshold, a fresh confirmed critical reading, ARMv8 SCM, secure-device state and positive firmware command availability. Native emergency fallback scheduled before invocation; any return continues native orderly shutdown. 1000ms fallback is an unprofiled trial choice, not an original Samsung delay. No secure reset has been executed or tested. Samsung reset counters and debug upload bookkeeping not restored. LMH audit preserves both cluster thresholds 85C high/65C arm, interrupt and register mappings; no new LMH writes or donor ranges activated. Runtime arbitration, PMIC alarms, ADC-TM and other prior blockers remain. Do not boot.
EOF
cat > "$dest/M14D2C2A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Original LMH command payload and request decoding tested; two board-specific read-only observers bind through original OSM child topology and expose raw register, decoded requested limit and SCM command availability. Observer changes no hardware mitigation registers, issues no LMH write commands, owns no IRQ and makes no scheduler vote. Original LMH 85C high, 84.5C low and 65C arm, 10ms poll and IRQ clear protocol retained as audited requirements; actual algorithm enable, interrupt handling, REL/CRNT and scheduler integration remain incomplete. No LMH hardware protection claim. All previous boot blockers remain. Do not boot.
EOF
cat > "$dest/M14D2C2B-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. M14d2c2b enables trial SCM thermal algorithm programming only after positive SCM command availability, explicit board flag, successful MMIO mapping and IRQ registration. Original enable/high/low/arm sequence, 85/84.5/65C thresholds, 10ms poll, OPP floor/ceil and WALT reporting, original IRQ acknowledgement. Failed or partial programming retains observation and IRQ monitoring; no rollback disables protection. No REL/CRNT algorithms, software LMH max-frequency caps or virtual limits_sensor ABI restored yet. OPP and WALT actual runtime availability, firmware command response semantics, startup/suspend/IRQ re-arm races and scheduler arbitration require hardware validation. No physical firmware calls or thermal testing performed. Prior boot blockers remain.
EOF
cat > "$dest/M14D2C3-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Original REL and CRNT enable payloads independently attempted on each cluster after OSM parent population, successful IRQ setup and SCM command availability. Separate read-only return status, no disable/rollback, interrupt poll held until programming completes. Original algorithm requests preserved but cross-cluster ordering differs (each child programs its own REL then CRNT rather than REL both then CRNT both); firmware responses are transport status, not evidence of hardware enablement. Legacy configurable limits_sensor ABI, software LMH cap requests and cooling-device registration not restored. Runtime IRQ rearm, scheduler arbitration, suspend, OPP availability and all earlier hardware validation blockers remain. Do not boot.
EOF
cat > "$dest/M14D3A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. PM8998 and PM8005 native regmap alarm trial retains original zone names and firmware threshold/clock bits; disables shutdown override, enables alarm and checks readback. PM8998 raw HC channel 6 scaling uses original unity-prescale die formula, rejects invalid raw and uses stage bound on ADC failure only if alarm stage nonzero. PM8005 stage-zero 37C is explicitly legacy estimate, not measured. Trip map uses donor revision-specific GEN2 v1 values rather than original fixed GEN1 mapping; stage-derived estimates are not exact temperatures. Added 1000ms polling to cover GEN2 nonzero stage transitions; trial choice. IRQ registered after zone and removed before unregister. Hardware PMIC revisions, scaling, stage behaviour, shutdown and suspend untested. ADC-TM, ICNSS consumers and all prior boot blockers remain. Do not boot.
EOF
cat > "$dest/M14D3B1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Three original ADC-TM temperature zone names use native HC IIO raw measurement and exact original 34-point 1875mV thermistor table. Whole-degree legacy interpolation converted explicitly to native millidegrees; out-of-calibration values rejected, not clamped. No thermal trips, ADC-TM hardware writes, autonomous monitoring or IRQ claims. Four original slots and provider references preserved; VPH ICNSS client not restored. Original configurable trip ABI and reverse scaling, bank/IRQ synchronization, hardware monitoring and runtime validation remain boot blockers. Do not boot.
EOF
cat > "$dest/M14D3B2A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. ADC-TM reverse scaling preserves original integer Celsius interpolation and 16384/1875 threshold encoding. Whole-degree inputs only; out-of-range, inverted and equal thresholds rejected. Pure slot-block encoder for slots 1-3 excludes VPH slot 0. Host tests exercise all 34 calibration points, warm/cool comparator direction, slot encoding, masked interrupts, cross-slot isolation and bank-active predicate. Read-only bank_configuration sysfs diagnostic reads configuration of all eight hardware slots; does not read IRQ status or data, and is not atomic with firmware. No DT changes, bank writes, IRQ claims, timer setup, autonomous threshold activation or ICNSS callback integration. Original HC re-enable helper reads CTL rather than EN and masks away threshold interrupt bits; do not copy that logic. Hardware slot encoding and timer semantics remain unvalidated on-device. Prior boot blockers remain.
EOF
cat > "$dest/M14D3B2B1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Host-only activation preflight and exhaustive mask tests. Reject any measurement-enabled unowned slot (0 or 4-7), regardless of interrupt state; preserve timer3 nibble and unowned control/enable bits in prepared thermal slot configuration. Original HC re-enable helper also unconditionally exits after first slot. Original HC enable sequence uses both 0x47 and 0x52; runtime write sequencing, ownership, voltage votes, IRQ status/acknowledgement and suspend must be reconciled before activation. No native register writes or IRQ claims added; no fabricated boot-time thresholds. Configurable-trip activation ABI and all earlier boot blockers remain. Do not boot.
EOF
cat > "$dest/M14D3B2B2-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Native experimental single-slot, single-shot transaction: threshold_trial module parameter defaults false; no IRQ claim or bank write at probe. Explicit paired whole-degree millidegree thresholds only; bank must be entirely idle and no slot measuring, including owned slots. Refuse optional external HKADC supply configuration, two-channel peripheral subtype and unexplained averaging/status state. Snapshot, configure with readback, enable bank/request, issue conversion strobe. Threaded IRQ reads both status bytes, filters by active slot and enable bits, restores original bank/slot configuration, notifies thermal zone and diagnostic event. No writes to interrupt status. Rollback failures are latched and prohibit rearming; disable IRQ on detected fault. No automatic thresholds, no suspend/wake support, no verified firmware arbitration or status clearing semantics, no continuous multi-slot or configurable-trip ABI, no ICNSS client. Runtime electrical correctness, register readback semantics, error injection, IRQ deassertion and rollback remain unverified. Prior boot blockers remain. Do not boot.
EOF
cat > "$dest/M14D3B2B3A-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Experimental opt-in atomic batch of one to three thermal slots, no thresholds invented or activated at probe. All selected slots snapshotted before writes; configure all blocks before enabling measurements. Each reported enabled comparator is masked separately; the opposite comparator and other slots remain armed until triggered. Restore entire original transaction after all selected comparators are exhausted or on explicit disarm/fault. Per-slot last-event and event counters plus original Samsung thermal-zone type sysfs notification. Existing single-window syntax retained; new batch syntax is whitespace-separated slot/cool_mC/warm_mC triples. Active windows cannot be edited or independently rearmed yet; all slots must initially be idle. Suspend is refused while the transaction owns hardware, not wake-capable monitoring. Original configurable trip ABI, runtime shared bank arbitration including ICNSS, external voltage votes, IRQ deassertion/ack, failure injection and hardware validation remain blockers. No boot image or installer.
EOF
cat > "$dest/M14D3B2B3B1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Explicit threshold_control accepts slot/warm-or-cool/enable-or-disable for already measuring slots in an opt-in active transaction. Only selected EN byte is written; no bank restart or live interrupt-status read. Reenable requires a fresh raw IIO sample strictly on the safe side of the configured comparator. This sample does not guarantee status deassertion or absence of subsequent crossings; latched IRQ semantics remain unverified. Opposite comparator and other slots preserved. A fully stopped slot cannot be restarted independently yet. Final comparator disable restores original transaction; write failures attempt rollback and latch fault. No changes to shared thermal core or legacy writable trip ABI, no new limits or unit conversions. Legacy ABI inventory emitted. Previous suspend restriction, firmware arbitration, regulator, ICNSS, hardware validation and boot blockers remain.
EOF
cat > "$dest/M14D3B2B3B2-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Opt-in driver-local legacy trip_point_0/1_type, trip_point_0/1_temp and mode sysfs attributes on ADC-TM thermal zones only, no shared thermal core modifications. Legacy trip values whole Celsius; native temp stays millidegrees, so complete legacy units ABI is not restored. No default trips; enable only explicitly configured comparators and stage requests while mode disabled. Uses conservative stop/restore/rebuild for live changes, may interrupt other windows and lose pending events; failed rebuild latches fault, clears requests and forbids rearm. No live status writes, independent single-sided threshold encoding preserves disabled threshold bytes. Legacy and diagnostic bank requests excluded from concurrent ownership. No native core-managed trips, full vendor HAL compatibility, hardware failure injection, status semantics, wake/suspend support, firmware arbitration, optional supply votes or ICNSS integration. Prior blockers remain. Do not boot.
EOF
cat > "$dest/M14D3C-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Original Samsung ICNSS VBATT_DISABLE default and donor absence of VBATT client verified. Add read-only VPH voltage diagnostic using native IIO raw channel 0x83 and source-derived 1:3 absolute HC scaling. All three DT revisions retain original ADC-TM slot mappings and append VPH IIO consumer. Legacy ICNSS low/high/guard policy covered by host tests but not connected to hardware thresholds or WLAN firmware. Slot zero remains reserved; no ICNSS lifecycle, QMI protocol, IRQ or regulator changes. Optional active VBATT monitoring deferred unless runtime evidence establishes need. Existing thermal IRQ, suspend/wake, legacy ABI, bank arbitration, voltage votes, hardware validation and boot blockers remain. No boot image or installer.
EOF
# Refresh source manifest to include the actual activated DTS files.
git add -A
git diff --cached --stat > "$dest/source-diff-stat.txt"
git diff --cached --name-status > "$dest/source-diff-files.txt"
# Keep compiling independent objects after an error to expose integration blockers.
jobs="$(nproc)"
if (( jobs > 24 )); then jobs=24; fi
# Capture symbol providers even if linking fails; keep native config and
# compilation diagnostics instead of blindly adding stubs.
set +e
make O="$out" HOSTCC="gcc -fcommon" -k -j"$jobs" Image.gz 2>&1 | tee "$dest/compile.log"
build_rc=${PIPESTATUS[0]}
set -e
# Keep exact source/target section mismatch diagnostics, not just a count.
python3 - "$dest/compile.log" "$dest/m13c1-section-mismatches.txt" <<'PY'
from pathlib import Path
import sys
lines=Path(sys.argv[1]).read_text(errors="replace").splitlines()
hits=[i for i,line in enumerate(lines) if "section mismatch" in line.lower() or "section mismatches" in line.lower()]
indices=sorted({j for i in hits for j in range(max(0,i-1),min(len(lines),i+10))})
Path(sys.argv[2]).write_text("\n".join(lines[j] for j in indices)+"\n" if indices else "No section mismatch diagnostics reported.\n")
PY
if (( build_rc != 0 )); then
    python3 - "$dest/compile.log" "$dest/unresolved-symbols.txt" <<'PY'
import re,sys
from collections import Counter
from pathlib import Path
counts=Counter(re.findall(r"undefined reference to \x60([^']+)'",Path(sys.argv[1]).read_text(errors="replace")))
Path(sys.argv[2]).write_text("".join(f"{n:5} {sym}\n" for sym,n in counts.most_common()))
PY
    # grep both definitions and callers in the exact migrated source.
    # Bound output per symbol; no extra upstream fetch.
    while read -r count symbol; do
        printf '\n=== %s (%s references) ===\n' "$symbol" "$count"
        git grep -n -w "$symbol" -- '*.c' '*.h' | head -n 25 || true
    done < "$dest/unresolved-symbols.txt" > "$dest/symbol-source-matches.txt"
    exit "$build_rc"
fi
# A successful link alone is insufficient if modpost finds an init-section
# lifetime violation. Retain detailed diagnostics and stop before publishing
# a new kernel image as a passed migration baseline.
if grep -Ei 'section mismatch|section mismatches' "$dest/compile.log"; then
    printf 'M13c.2 section mismatch gate FAILED\n' >&2
    exit 1
fi
printf 'M13c.2 section mismatch gate PASSED\n'
# Validate the independently rebuilt binary and its embedded config.
"${CROSS_COMPILE}readelf" -h "$out/vmlinux" > "$dest/m7-elf-header.txt"
"${CROSS_COMPILE}nm" --defined-only "$out/vmlinux" > "$dest/m7-linked-symbols.txt"
grep -Eq '[[:space:]]bank_configuration_show$' "$dest/m7-linked-symbols.txt"
printf 'M14d3b2a native ADC-TM configuration diagnostic linked\n'
for sym in gts4l_tm_irq threshold_window_store threshold_event_show; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d3b2b2 native ADC-TM transaction interface and IRQ handler linked\n'
grep -Eq '[[:space:]]gts4l_tm_suspend$' "$dest/m7-linked-symbols.txt"
printf 'M14d3b2b3a multi-slot ADC-TM trial linked\n'
grep -Eq '[[:space:]]threshold_control_store$' "$dest/m7-linked-symbols.txt"
printf 'M14d3b2b3b1 live comparator control linked\n'
for sym in legacy_trip_show legacy_trip_store legacy_mode_show legacy_mode_store; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d3b2b3b2 legacy trip sysfs trial linked\n'
grep -Eq '[[:space:]]vph_voltage_uv_show$' "$dest/m7-linked-symbols.txt"
printf 'M14d3c VPH read-only diagnostic linked\n'
test -s "$out/drivers/thermal/gts4l-adc-tm-measure.o"
for sym in gts4l_tm_probe gts4l_tm_temp; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d3b1 native ADC-TM measurement driver linked\n'
test -s "$out/drivers/thermal/gts4l-pmic-alarm.o"
for sym in gts4l_alarm_probe gts4l_alarm_irq gts4l_alarm_get_temp; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d3a native PMIC alarm linked\n'
for sym in reliability_status_show current_status_show; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d2c3 independent LMH algorithm status interfaces linked\n'
grep -Fxq 'CONFIG_SCHED_WALT=y' "$out/.config"
grep -Fxq 'CONFIG_PM_OPP=y' "$out/.config"
for sym in gts4l_lmh_poll gts4l_lmh_irq sched_update_cpu_freq_min_max; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d2c2b LMH IRQ and WALT reporting linked\n'
test -s "$out/drivers/thermal/gts4l-lmh-observer.o"
grep -Eq '[[:space:]]gts4l_lmh_probe$' "$dest/m7-linked-symbols.txt"
printf 'M14d2c2a native LMH observer linked\n'
grep -Fxq 'CONFIG_QCOM_SCM=y' "$out/.config"
grep -Fxq 'CONFIG_THERMAL_EMERGENCY_POWEROFF_DELAY_MS=1000' "$out/.config"
for sym in scm_call2_atomic scm_is_call_available scm_is_secure_device; do grep -Eq "[[:space:]]${sym}$" "$dest/m7-linked-symbols.txt"; done
printf 'M14d2c1 native SCM interfaces linked; 1000ms emergency fallback configured\n'
grep -Fxq 'CONFIG_CPU_FREQ=y' "$out/.config"
test -s "$out/drivers/thermal/gts4l-cold-thermal.o"
grep -Eq '[[:space:]]gts4l_cold_work$' "$dest/m7-linked-symbols.txt"
printf 'M14d2b2b native cold controller linked\n'
grep -Fxq 'CONFIG_HOTPLUG_CPU=y' "$out/.config"
test -s "$out/drivers/thermal/gts4l-core-thermal.o"
grep -Eq '[[:space:]]gts4l_core_work$' "$dest/m7-linked-symbols.txt"
printf 'M14d2b1 native core thermal policy linked\n'
test -s "$out/drivers/hwmon/sec_thermistor.o"
grep -Eq '[[:space:]]sec_therm_get_ap_temperature$' "$dest/m7-linked-symbols.txt"
test -s "$out/drivers/thermal/msm-tsens.o"
printf 'M14d1 Samsung thermistor ABI and native TSENS compiled\n'
test -s "$out/drivers/iio/adc/gts4l-pm8998-hc.o"
grep -Eq '[[:space:]]hc_read_raw$' "$dest/m7-linked-symbols.txt"
printf 'M14b HC raw IIO provider object and read callback linked\n'
grep -Eq '[[:space:]]spm_regulator_init$' "$dest/m7-linked-symbols.txt"
if grep -Eq '[[:space:]]__ksymtab_spm_regulator_init$' "$dest/m7-linked-symbols.txt"; then
    printf 'M13c.2 SPM init export still present\n' >&2
    exit 1
fi
printf 'M13c.2 SPM init function retained; exported symbol absent\n'
cp "$out/System.map" "$dest/System.map"
# Extract the embedded gzip stream directly, with CRC/EOF and both
# kernel magic markers verified. The old tail|zcat script emitted EPIPE
# when zcat stopped reading after the embedded member.
python3 - "$out/arch/arm64/boot/Image.gz" "$dest/m7-embedded.config" <<'PY'
from pathlib import Path
import gzip,sys,zlib
image=Path(sys.argv[1])
raw=gzip.decompress(image.read_bytes())
marker=b"IKCFG_ST\x1f\x8b\x08"
assert raw.count(marker)==1,("embedded config start marker count",raw.count(marker))
start=raw.index(marker)+8
decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
config=decoder.decompress(raw[start:])+decoder.flush()
assert decoder.eof,"truncated embedded config gzip stream"
assert decoder.unused_data.startswith(b"IKCFG_ED"),"missing embedded config end marker"
assert config.startswith(b"#"),"unexpected embedded config format"
Path(sys.argv[2]).write_bytes(config)
print("M13c.1 embedded config gzip CRC, stream end and both markers verified")
PY
cmp "$out/.config" "$dest/m7-embedded.config"
# Kbuild may rewrite .config during compiler checks. Publish the effective
# configuration only after linking and verify the actual artifact bytes.
cp "$out/.config" "$dest/kernel.config"
diff -u "$dest/requested-kernel.config" "$dest/kernel.config" > "$dest/m9-config-normalization.diff" || test "$?" = 1
cmp "$dest/kernel.config" "$dest/m7-embedded.config"
if grep -Fxq "CONFIG_LTO_CLANG=y" "$dest/kernel.config"; then exit 1; fi
printf "M9 effective config matches embedded binary\n"
# M15c: verify native Android-facing config and compiled ABI surfaces.
# This is a compatibility inventory, not a claim of Android 17 compliance.
python3 - "$donor" "$samsung" "$out" "$dest" <<'PY'
from pathlib import Path
import csv,re,sys
root,old,out,dest=map(Path,sys.argv[1:])
def config(p):
    d={}
    for line in p.read_text(errors="replace").splitlines():
        m=re.fullmatch(r"CONFIG_(\w+)=(.*)",line)
        if m: d[m[1]]=m[2]
        m=re.fullmatch(r"# CONFIG_(\w+) is not set",line)
        if m: d[m[1]]="n"
    return d
def tsv(name,header,rows):
    with (dest/name).open("w") as f:
        w=csv.writer(f,delimiter="\t",lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
cfg=config(dest/"m7-embedded.config")
orig=config(old/"arch/arm64/configs/gts4lwifi_defconfig")
native=config(dest/"m15b-donor-resolved.config")
opts={
 "process":["COMPAT","COMPAT_VDSO","SECCOMP","SECCOMP_FILTER","CHECKPOINT_RESTORE","MEMFD_CREATE","ASHMEM","PID_NS"],
 "binder":["ANDROID_BINDER_IPC","ANDROID_BINDERFS","ANDROID_BINDER_DEVICES"],
 "network_bpf":["BPF","BPF_SYSCALL","BPF_JIT","BPF_JIT_ALWAYS_ON","CGROUP_BPF","BPF_EVENTS","BPF_STREAM_PARSER","NET_CLS_BPF","NET_ACT_BPF"],
 "pressure":["CGROUPS","MEMCG","MEMCG_SWAP","MEMCG_SWAP_ENABLED","PSI","PSI_DEFAULT_DISABLED","PROCESS_RECLAIM","ANDROID_LOW_MEMORY_KILLER","ANDROID_LOW_MEMORY_KILLER_TNG"],
 "security":["SECURITY","SECURITY_SELINUX","SECURITY_SELINUX_BOOTPARAM","SECURITY_SELINUX_DEVELOP","AUDIT","AUDITSYSCALL","SECURITY_SELINUX_DISABLE"],
 "storage":["BLK_DEV_DM","DM_CRYPT","DM_VERITY","DM_DEFAULT_KEY","FS_ENCRYPTION","EXT4_ENCRYPTION","F2FS_FS_ENCRYPTION","FS_VERITY","EXT4_FS","F2FS_FS","EXFAT_FS","EROFS_FS"],
 "graphics":["ION","ION_LEGACY","DMA_SHARED_BUFFER","DMABUF_HEAPS","SYNC_FILE","QCOM_KGSL","QCOM_KGSL_OLD_BINARIES_COMPAT"],
}
rows=[]
for group,keys in opts.items():
    for k in keys:
        rows.append((group,k,orig.get(k,"unspecified"),native.get(k,"absent"),cfg.get(k,"absent")))
        print("M15c config",group,k,cfg.get(k,"absent"))
tsv("m15c-android-config.tsv",["group","option","Samsung_defconfig","donor_resolved","migration_embedded"],rows)
# Gate only features known to be enabled in the proven baseline.
for k in ("ANDROID_BINDER_IPC","ANDROID_BINDERFS","CGROUPS","MEMCG","MEMCG_SWAP","PSI","ZRAM","PROCESS_RECLAIM"):
    assert cfg.get(k)=="y",(k,cfg.get(k))
checks={
 "include/uapi/linux/capability.h":["CAP_LAST_CAP","CAP_AUDIT_READ","CAP_PERFMON","CAP_BPF","CAP_CHECKPOINT_RESTORE"],
 "security/selinux/include/classmap.h":['"capability2"','"bpf"','"perfmon"','"checkpoint_restore"'],
 "include/uapi/linux/bpf.h":["BPF_MAP_TYPE_HASH","BPF_MAP_TYPE_ARRAY","BPF_MAP_TYPE_LPM_TRIE","BPF_MAP_TYPE_RINGBUF","BPF_PROG_TYPE_CGROUP_SKB","BPF_PROG_TYPE_CGROUP_SOCK_ADDR","BPF_OBJ_GET_INFO_BY_FD","BPF_LINK_CREATE"],
 "kernel/bpf/syscall.c":["SYSCALL_DEFINE3(bpf","case BPF_OBJ_GET_INFO_BY_FD"],
 "include/uapi/linux/android/binder.h":["BINDER_VERSION","BINDER_GET_NODE_INFO_FOR_REF","BINDER_ENABLE_ONEWAY_SPAM_DETECTION","BINDER_FREEZE"],
 "include/uapi/linux/android/binderfs.h":["BINDER_CTL_ADD"],
 "drivers/android/binderfs.c":["init_binderfs","binder-control","register_filesystem(&binder_fs_type)"],
 "include/uapi/linux/fs.h":["FS_IOC_ADD_ENCRYPTION_KEY","FS_IOC_REMOVE_ENCRYPTION_KEY","FS_IOC_GET_ENCRYPTION_POLICY_EX","FSCRYPT_POLICY_V2"],
 "include/uapi/linux/fscrypt.h":["FS_IOC_ADD_ENCRYPTION_KEY","FS_IOC_REMOVE_ENCRYPTION_KEY","FS_IOC_GET_ENCRYPTION_POLICY_EX","FSCRYPT_POLICY_V2"],
 "fs/crypto/keyring.c":["fscrypt_ioctl_add_key","fscrypt_ioctl_remove_key"],
 "fs/ext4/ioctl.c":["FS_IOC_ADD_ENCRYPTION_KEY","FS_IOC_GET_ENCRYPTION_POLICY_EX"],
 "fs/f2fs/file.c":["FS_IOC_ADD_ENCRYPTION_KEY","FS_IOC_GET_ENCRYPTION_POLICY_EX"],
 "fs/proc/task_mmu.c":["RssAnon","RssFile","RssShmem","SwapPss","Pss_Anon","Pss_File"],
 "mm/memcontrol.c":['.name = "high"','.name = "max"','.name = "swap.max"','.name = "oom_control"','.name = "pressure_level"','.name = "reclaim"'],
 "drivers/dma-buf/Kconfig":["config DMABUF_HEAPS","config SYNC_FILE"],
}
evidence=[]
for rel,terms in checks.items():
    for label,tree in (("Samsung_4.4",old),("donor_4.14",root)):
        p=tree/rel
        lines=p.read_text(errors="replace").splitlines() if p.is_file() else []
        for term in terms:
            hits=[str(i)+":"+l.strip() for i,l in enumerate(lines,1) if term in l]
            evidence.append((label,rel,term,p.is_file(),len(hits),"; ".join(hits[:6])))
tsv("m15c-android-source-abi.tsv",["tree","path","term","file_exists","match_count","evidence"],evidence)
sym={line.split()[-1] for line in (dest/"m7-linked-symbols.txt").read_text().splitlines() if len(line.split())>=3}
groups={
 "binder":["binder_init","init_binderfs"],
 "bpf":["sys_bpf","__arm64_sys_bpf","__se_sys_bpf","bpf_prog_get","bpf_map_get"],
 "pressure":["psi_trigger_create","psi_proc_init"],
 "fscrypt":["fscrypt_ioctl_add_key","fscrypt_ioctl_remove_key","fscrypt_ioctl_get_policy_ex"],
 "security":["cap_capable","security_capable","selinux_capable"],
}
linkrows=[]
for group,names in groups.items():
    for name in names:
        present=name in sym
        linkrows.append((group,name,present))
        print("M15c linked",group,name,"present" if present else "not exact symbol")
tsv("m15c-linked-abi.tsv",["group","symbol","exact_linked_symbol"],linkrows)
assert {"init_binderfs","psi_trigger_create"} <= sym
for rel in ("drivers/android/binder.o","drivers/android/binderfs.o","kernel/sched/psi.o"):
    assert (out/rel).is_file(),rel
(dest/"M15C-ANDROID-ABI-GATE.txt").write_text(
    "NOT FLASHABLE. Native Android ABI source/config/link inventory only, no new kernel patches.\n"
    "CAP_LAST_CAP remains 37; actual LineageOS binary and policy requirements not established.\n"
    "BPF commands/helpers, verifier behavior, fscrypt ioctls, vendor graphics ABI and SELinux permissions require runtime or exact userspace evidence.\n"
    "Source matches and exact linked symbols are evidence of availability, not proof of correct behavior; absence can reflect inlining or alternate paths.\n"
    "Probe existing working tablet before changing kernel capabilities, BPF or storage ABI. No writes to device data or settings in supplied probe.\n"
    "All prior physical validation and boot blockers remain.\n")
print("M15c native ABI inventory PASSED; BinderFS and PSI symbols linked; no CAP or BPF backport")
PY
# Android shell probe: read-only, run on the existing working ROM as well as
# on any eventual test boot. No root request, no mounts, no tuning.
cat > "$dest/m15c-device-abi-probe.sh" <<'SH'
#!/system/bin/sh
echo '=== kernel and ROM ==='
uname -a
for p in ro.product.device ro.build.version.release ro.build.version.sdk ro.build.fingerprint ro.vendor.build.version.sdk ro.product.first_api_level; do
    printf '%s=' "$p"
    getprop "$p"
done
echo '=== capabilities and policy ==='
cat /proc/sys/kernel/cap_last_cap 2>&1
getenforce 2>&1
echo '=== mounts ==='
grep -E ' (cgroup|cgroup2|binder|bpf|ext4|f2fs|erofs) ' /proc/mounts
echo '=== ABI nodes ==='
for p in /dev/binder /dev/hwbinder /dev/vndbinder /dev/binderfs /dev/ion /dev/dma_heap /sys/fs/bpf /proc/pressure /proc/self/reclaim /sys/block/zram0; do
    ls -ld "$p" 2>&1
done
echo '=== memory and compression ==='
for p in /proc/pressure/memory /proc/swaps /proc/sys/vm/swappiness /sys/block/zram0/comp_algorithm /sys/block/zram0/mm_stat; do
    echo "$p"
    cat "$p" 2>&1
done
echo '=== effective kernel configuration ==='
if [ -r /proc/config.gz ]; then
    zcat /proc/config.gz | grep -E '^(CONFIG_|# CONFIG_)(ANDROID_BINDER|BPF|CGROUP_BPF|MEMCG|PSI|ASHMEM|MEMFD|FS_ENCRYPTION|EXT4_ENCRYPTION|F2FS_FS_ENCRYPTION|DMABUF_HEAPS|ION|SECURITY_SELINUX|ZRAM|ZSMALLOC|PROCESS_RECLAIM|ANDROID_LOW_MEMORY_KILLER|SECCOMP)'
else
    echo '/proc/config.gz not readable'
fi
SH

# Recheck all critical options after compiler normalization.
while IFS="=" read -r opt state; do
    test "$state" = enabled
    grep -Fxq "CONFIG_$opt=y" "$dest/kernel.config"
done < "$dest/critical-config.txt"
gzip -t "$out/arch/arm64/boot/Image.gz"
# Correlate literal compatible candidates with built object files. This is
# evidence of compilation only; probe and module/runtime compatibility remain untested.
python3 - "$out" "$dest" <<'PY'
from pathlib import Path
import csv, sys
out,dest=map(Path,sys.argv[1:])
with (dest/"m7-dt-compatible.tsv").open() as f, (dest/"m7-dt-compiled-candidates.tsv").open("w") as g:
    r=csv.DictReader(f,delimiter="\t")
    w=csv.writer(g,delimiter="\t",lineterminator="\n")
    w.writerow(["dtb","node","enabled","compatible","compiled_object_candidates"])
    for row in r:
        files=[p for p in row["literal_source_candidates"].split(";") if p.endswith(".c") and (out/Path(p).with_suffix(".o")).exists()]
        w.writerow([row["dtb"],row["node"],row["enabled"],row["compatible"],";".join(files)])
PY
cp "$out/arch/arm64/boot/Image.gz" "$dest/Image.gz"
cat "$dest/Image.gz" "$dest/msm8998-sec-gts4lwifi-r02.dtb" "$dest/msm8998-sec-gts4lwifi-r04.dtb" "$dest/msm8998-sec-gts4lwifi-r06.dtb" > "$dest/Image.gz-dtb"
# Even successful linking does not establish panel, power or vendor ABI compatibility.
# M16a: verify complete boot payload, not a flashable Android boot image.
# The previous 4.4 AK3 package deliberately kept the installed DTB.
# For this migration the new translated DTBs must travel with the kernel.
python3 - "$dest" <<'PY'
from pathlib import Path
import csv,hashlib,struct,subprocess,sys,zlib
d=Path(sys.argv[1])
def sha(b):
    return hashlib.sha256(b).hexdigest()
gz=(d/"Image.gz").read_bytes()
joined=(d/"Image.gz-dtb").read_bytes()
decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
raw=decoder.decompress(joined)+decoder.flush()
assert decoder.eof and not decoder.unconsumed_tail
consumed=len(joined)-len(decoder.unused_data)
assert consumed==len(gz) and joined[:consumed]==gz
assert len(raw)>=64 and raw[56:60]==b"ARM\x64", "not an arm64 Image"
text_offset,image_size,flags=struct.unpack_from("<QQQ",raw,8)
names=["msm8998-sec-gts4lwifi-r02.dtb","msm8998-sec-gts4lwifi-r04.dtb","msm8998-sec-gts4lwifi-r06.dtb"]
rows=[]
offset=consumed
for name in names:
    b=(d/name).read_bytes()
    magic,size=struct.unpack_from(">II",b)
    assert magic==0xd00dfeed and size==len(b) and joined[offset:offset+size]==b,(name,offset,size)
    def prop(p,kind):
        return subprocess.check_output(["fdtget","-t",kind,str(d/name),"/",p],text=True).strip()
    model=prop("model","s")
    msm=prop("qcom,msm-id","x")
    board=prop("qcom,board-id","x")
    rows.append((name,offset,size,sha(b),model,msm,board))
    offset+=size
assert offset==len(joined), "unaccounted appended payload bytes"
with (d/"m16a-boot-payload.tsv").open("w") as f:
    w=csv.writer(f,delimiter="\t",lineterminator="\n")
    w.writerow(["dtb","offset","bytes","sha256","model","qcom_msm_id","qcom_board_id"])
    w.writerows(rows)
(d/"m16a-boot-payload.txt").write_text(
    "NOT FLASHABLE. Raw kernel payload only, not an Android boot image.\n"
    +"Image.gz bytes="+str(len(gz))+"\nImage.gz sha256="+sha(gz)
    +"\nImage.gz-dtb bytes="+str(len(joined))+"\nImage.gz-dtb sha256="+sha(joined)
    +"\nUncompressed Image bytes="+str(len(raw))+"\nARM64 text_offset="+hex(text_offset)
    +"\nARM64 image_size="+hex(image_size)+"\nARM64 flags="+hex(flags)
    +"\nThree complete FDT blobs verified in original Wi-Fi revision order.\n"
    +"Original boot header, actual DTB placement, ramdisk, AVB and partition size not yet verified.\n")
print("M16a raw payload gate PASSED:",len(gz),"gzip bytes;",len(joined),"combined bytes; 3 complete DTBs")
PY
# A non-mutating host tool to inspect the exact backed-up boot partition.
# Do not infer header layout from Android release or change AVB metadata.
cat > "$dest/m16a-inspect-boot.py" <<'PY'
#!/usr/bin/env python3
import hashlib,json,struct,sys,zlib
from pathlib import Path
def inspect(b):
    if len(b)<1632 or b[:8]!=b"ANDROID!":
        raise ValueError("Expected Android legacy boot header at offset zero")
    kernel,ka,ramdisk,ra,second,sa,tags,page,version,os_version=struct.unpack_from("<10I",b,8)
    if version not in (0,1,2):
        raise ValueError("Unsupported or ambiguous legacy header version: "+str(version))
    header_len={0:1632,1:1648,2:1660}[version]
    if page<2048 or page>65536 or page&(page-1) or page<header_len or len(b)<page:
        raise ValueError("Invalid page/header size")
    if version and struct.unpack_from("<I",b,1644)[0]!=header_len:
        raise ValueError("Unexpected declared boot header size")
    align=lambda n:(n+page-1)//page*page
    sections={}
    offset=page
    for name,size in (("kernel",kernel),("ramdisk",ramdisk),("second",second)):
        if offset+size>len(b):
            raise ValueError("Truncated "+name)
        sections[name]={"offset":offset,"size":size,"sha256":hashlib.sha256(b[offset:offset+size]).hexdigest()}
        offset+=align(size)
    if version>=1:
        size,pos=struct.unpack_from("<IQ",b,1632)
        if size:
            if pos!=offset or pos+size>len(b):
                raise ValueError("Unexpected recovery DTBO layout")
            sections["recovery_dtbo"]={"offset":pos,"size":size}
            offset+=align(size)
    if version==2:
        size,addr=struct.unpack_from("<IQ",b,1648)
        if offset+size>len(b):
            raise ValueError("Truncated separate DTB")
        sections["dtb"]={"offset":offset,"size":size,"address":hex(addr)}
        offset+=align(size)
    k=b[page:page+kernel]
    appended=[]
    if k.startswith(b"\x1f\x8b"):
        dec=zlib.decompressobj(16+zlib.MAX_WBITS)
        dec.decompress(k)
        if not dec.eof:
            raise ValueError("Truncated kernel gzip")
        tail=dec.unused_data
        pos=kernel-len(tail)
        while tail.startswith(b"\xd0\x0d\xfe\xed") and len(tail)>=40:
            size=struct.unpack_from(">I",tail,4)[0]
            if size<40 or size>len(tail):
                raise ValueError("Invalid appended FDT length")
            appended.append({"offset_within_kernel":pos,"size":size,"sha256":hashlib.sha256(tail[:size]).hexdigest()})
            tail=tail[size:]
            pos+=size
        suffix={"gzip_bytes":kernel-len(dec.unused_data),"appended_dtbs":appended,"unparsed_tail_bytes":len(tail)}
    else:
        suffix={"kernel_format":"not gzip; inspect with original tooling"}
    footer=None
    if len(b)>=64 and b[-64:-60]==b"AVBf":
        major,minor,original,vbmeta,size=struct.unpack_from(">IIQQQ",b,len(b)-60)
        if original>vbmeta or vbmeta+size>len(b)-64 or original<page+kernel:
            raise ValueError("Invalid AVB footer bounds")
        footer={"version":f"{major}.{minor}","original_image_size":original,"vbmeta_offset":vbmeta,"vbmeta_size":size}
    return {"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest(),"header_version":version,"page_size":page,
            "addresses":{"kernel":hex(ka),"ramdisk":hex(ra),"second":hex(sa),"tags":hex(tags)},
            "os_version_raw":hex(os_version),"sections":sections,"kernel_layout":suffix,
            "avb_footer_at_end":footer,"aligned_payload_end":offset,
            "warning":"Inspection only; no signature validation or flashability determination."}
if __name__=="__main__":
    if len(sys.argv)!=2:
        sys.exit("usage: python3 m16a-inspect-boot.py original-boot.img")
    try:
        print(json.dumps(inspect(Path(sys.argv[1]).read_bytes()),indent=2))
    except (ValueError,struct.error,zlib.error) as exc:
        sys.exit(str(exc))
PY
python3 - "$dest" <<'PY'
import gzip,runpy,struct,sys
from pathlib import Path
d=Path(sys.argv[1])
inspect=runpy.run_path(str(d/"m16a-inspect-boot.py"))["inspect"]
page=2048
g=gzip.compress(b"synthetic kernel")
dt=struct.pack(">II",0xd00dfeed,40)+bytes(32)
k=g+dt
h=bytearray(page)
h[:8]=b"ANDROID!"
struct.pack_into("<10I",h,8,len(k),0x8000,3,0,0,0,0,page,0,0)
b=bytes(h)+k+bytes(page-len(k))+b"ram"+bytes(page-3)
r=inspect(b)
assert r["header_version"]==0 and r["sections"]["ramdisk"]["offset"]==2*page
assert r["kernel_layout"]["appended_dtbs"][0]["offset_within_kernel"]==len(g)
assert r["kernel_layout"]["unparsed_tail_bytes"]==0
for bad in (b"bad",b[:page+len(k)-1]):
    try:
        inspect(bad)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted malformed fixture")
print("M16a boot inspection synthetic legacy header, appended DTB and truncated input tests passed")
PY
cat > "$dest/M16A-BOOT-PREFLIGHT.txt" <<'EOF'
NOT FLASHABLE. The complete gzip kernel and all three translated Wi-Fi DTBs are byte-verified. This is not a boot.img and must not be sent to Odin or flashed to boot.
Before packaging: acquire the exact currently working SM-T830 boot partition image and independent verified restore path. Inspect header version, page size, ramdisk, DTB placement, original AVB/footer metadata and partition capacity. Do not reuse the older AK3 kernel-only recipe or retain an incompatible 4.4 DTB. No assumption of AVB bypass, no change to verified boot, no partition writes. Retain known-good recovery and boot backup off-device. Source/build validation does not establish runtime thermal protection or hardware correctness; unresolved driver, Android and power issues remain.
EOF
# M16b1: offline, device-specific boot body reconstruction. Never emit a
# flashable image or copy the original AVB footer onto modified contents.
cat > "$dest/m16b-prepare-boot.py" <<'PY'
#!/usr/bin/env python3
"""Inspect or reconstruct an unsealed v0 boot body. Never flash its output."""
import argparse,hashlib,json,struct,zlib
from pathlib import Path

EXPECTED_BACKUP="6f905633029d8887c6bfc7afc3046378558be2c4e48a4539b148c5a3376fa5b7"
EXPECTED_SIZE=67108864
PAGE=4096
def sha(b):
    return hashlib.sha256(b).hexdigest()
def align(n):
    return (n+PAGE-1)//PAGE*PAGE
def check(ok,msg):
    if not ok:
        raise ValueError(msg)
def dtbs(payload):
    dec=zlib.decompressobj(16+zlib.MAX_WBITS)
    image=dec.decompress(payload)+dec.flush()
    check(dec.eof and not dec.unconsumed_tail,"Incomplete gzip kernel")
    check(len(image)>=64 and image[56:60]==b"ARM\x64","Missing ARM64 image header")
    tail=dec.unused_data
    pos=len(payload)-len(tail)
    rows=[]
    while tail:
        check(len(tail)>=40 and tail[:4]==b"\xd0\x0d\xfe\xed","Unexpected appended data")
        size,off,stroff,_,ver,_,_,strsize,structsize=struct.unpack_from(">9I",tail,4)
        check(40<=size<=len(tail) and ver>=17 and off+structsize<=size and stroff+strsize<=size,"Malformed FDT bounds")
        b=tail[:size]
        cursor=off
        end=off+structsize
        depth=0
        props={}
        while cursor+4<=end:
            tok=struct.unpack_from(">I",b,cursor)[0];cursor+=4
            if tok==1:
                n=b.index(0,cursor,end)
                cursor=(n+4)&~3
                depth+=1
            elif tok==2:
                depth-=1
                check(depth>=0,"FDT node underflow")
            elif tok==3:
                check(cursor+8<=end,"Truncated FDT property")
                length,nameoff=struct.unpack_from(">II",b,cursor);cursor+=8
                check(nameoff<strsize and cursor+length<=end,"FDT property outside bounds")
                n=b.index(0,stroff+nameoff,stroff+strsize)
                name=b[stroff+nameoff:n].decode("ascii")
                if depth==1:
                    props[name]=b[cursor:cursor+length]
                cursor=(cursor+length+3)&~3
            elif tok==4:
                continue
            elif tok==9:
                check(depth==0,"FDT root not closed")
                break
            else:
                raise ValueError("Unknown FDT token")
        else:
            raise ValueError("Missing FDT end")
        def cells(name):
            value=props.get(name,b"")
            check(len(value)%4==0,"Malformed "+name)
            return [hex(x) for x in struct.unpack(">%dI"%(len(value)//4),value)]
        rows.append({"offset":pos,"size":size,"sha256":sha(b),
            "model":props.get("model",b"").rstrip(b"\0").decode(errors="replace"),
            "compatible":props.get("compatible",b"").rstrip(b"\0").decode(errors="replace").split("\0"),
            "msm_id":cells("qcom,msm-id"),"board_id":cells("qcom,board-id"),
            "pmic_id":cells("qcom,pmic-id")})
        tail=tail[size:]
        pos+=size
    return rows
def legacy_id(kernel,ramdisk,second=b""):
    h=hashlib.sha1()
    for section in (kernel,ramdisk,second):
        h.update(section)
        h.update(struct.pack("<I",len(section)))
    return h.digest()+bytes(12)
def prepare(original,payload):
    check(len(original)==EXPECTED_SIZE and sha(original)==EXPECTED_BACKUP,
          "Original backup does not match the verified SM-T830 partition")
    check(original[:8]==b"ANDROID!","Wrong boot magic")
    ks,ka,rs,ra,ss,sa,tags,page,version,osv=struct.unpack_from("<10I",original,8)
    check((ka,ra,ss,sa,tags,page,version,osv)==(0x8000,0x1000000,0,0,0x100,PAGE,0,0x220001ab),
          "Unexpected boot header metadata")
    check((ks,rs)==(17263216,2966682),"Unexpected original section lengths")
    kernel=original[PAGE:PAGE+ks]
    ro=PAGE+align(ks)
    ramdisk=original[ro:ro+rs]
    check(sha(kernel)=="ce73623f51c49351bb7195a2e0c86d81b597bbb3704b3a6ef2fce2ff5442ac62","Original kernel mismatch")
    check(sha(ramdisk)=="f7097f67119f3055922fedb952cf266601ac5a23a9feb2e1ed627ed2a7a4e450","Original ramdisk mismatch")
    end=ro+align(rs)
    check(original[-64:-60]==b"AVBf","Original AVB footer missing")
    major,minor,origsize,vboff,vbsz=struct.unpack_from(">IIQQQ",original,len(original)-60)
    check((major,minor,origsize,vboff,vbsz)==(1,0,end,end,704),"Unexpected AVB layout")
    check(original[vboff:vboff+4]==b"AVB0","Missing vbmeta header")
    algorithm=struct.unpack_from(">I",original,vboff+28)[0]
    olddt=dtbs(kernel)
    newdt=dtbs(payload)
    check(len(olddt)==6 and len(newdt)==3,"Unexpected DTB counts")
    check(all(x["msm_id"] and x["board_id"] for x in newdt),"Candidate DTB missing board identifiers")
    # Do not alter unknown boot metadata. Verify the existing mkbootimg ID
    # convention before constructing a new header.
    oldid=original[576:608]
    expected=legacy_id(kernel,ramdisk)
    id_matches=oldid==expected
    # Some boot image producers leave the ID zero. Preserve no assumptions:
    # such an image requires review rather than automatic reconstruction.
    report={"original_sha256":sha(original),"original_payload_bytes":end,
        "candidate_kernel_sha256":sha(payload),"candidate_kernel_bytes":len(payload),
        "candidate_body_bytes":PAGE+align(len(payload))+align(len(ramdisk)),
        "ramdisk_sha256":sha(ramdisk),"header_id_sha1_verified":id_matches,
        "avb_algorithm_type":algorithm,"original_vbmeta_size":vbsz,
        "original_dtbs":olddt,"candidate_dtbs":newdt,
        "warning":"Unsealed body only. No AVB footer, no signing, no flash. DTB selection and recovery remain unverified."}
    check(report["candidate_body_bytes"]<EXPECTED_SIZE-65536,"Candidate exceeds conservative size bound")
    return report,ramdisk,id_matches
def body(original,payload,ramdisk):
    header=bytearray(original[:PAGE])
    struct.pack_into("<I",header,8,len(payload))
    header[576:608]=legacy_id(payload,ramdisk)
    # Zero only new alignment padding. Preserve original ramdisk bytes.
    result=bytes(header)+payload+bytes(align(len(payload))-len(payload))+ramdisk+bytes(align(len(ramdisk))-len(ramdisk))
    check(len(result)==PAGE+align(len(payload))+align(len(ramdisk)),"Reconstruction length error")
    check(result[PAGE:PAGE+len(payload)]==payload,"Reconstructed kernel mismatch")
    ro=PAGE+align(len(payload))
    check(result[ro:ro+len(ramdisk)]==ramdisk,"Reconstructed ramdisk mismatch")
    check(result[:8]==b"ANDROID!" and result[576:608]==legacy_id(payload,ramdisk),"Reconstructed header mismatch")
    return result
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("original",type=Path)
    p.add_argument("payload",type=Path)
    p.add_argument("--prepare-body",action="store_true",help="explicitly write an UNSEALED, NOT-FLASHABLE body for offline inspection")
    args=p.parse_args()
    original=args.original.read_bytes()
    payload=args.payload.read_bytes()
    # Match the payload against the build artifact's checksum manifest.
    manifest=args.payload.parent/"SHA256SUMS"
    expected=[line.split()[0] for line in manifest.read_text().splitlines()
              if len(line.split())==2 and line.split()[1].lstrip("*")==args.payload.name]
    check(len(expected)==1 and sha(payload)==expected[0],"Candidate checksum mismatch")
    report,ramdisk,id_matches=prepare(original,payload)
    print(json.dumps(report,indent=2))
    if args.prepare_body:
        check(id_matches,"Original boot ID convention not verified; refusing reconstruction")
        result=body(original,payload,ramdisk)
        output=Path("M16b-UNSEALED-NOT-FLASHABLE.bin")
        with output.open("xb") as f:
            f.write(result)
        print("Offline body:",output,"SHA256:",sha(result))
if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,struct.error,zlib.error) as exc:
        raise SystemExit(str(exc))
PY
python3 - "$dest" <<'PY'
from pathlib import Path
import gzip,hashlib,runpy,struct,sys
d=Path(sys.argv[1])
m=runpy.run_path(str(d/"m16b-prepare-boot.py"))
payload=(d/"Image.gz-dtb").read_bytes()
assert len(m["dtbs"](payload))==3
# Header ID and page-layout reconstruction tests, without device bytes.
h=bytearray(4096)
h[:8]=b"ANDROID!"
r=b"unchanged ramdisk"
for k in (b"x",b"x"*4096,b"x"*4097,payload):
    b=m["body"](h,k,r)
    assert len(b)%4096==0
    assert struct.unpack_from("<I",b,8)[0]==len(k)
    expected=hashlib.sha1(k+struct.pack("<I",len(k))+r+struct.pack("<I",len(r))+bytes(4)).digest()+bytes(12)
    assert b[576:608]==expected
    assert b[4096+m["align"](len(k)):][:len(r)]==r
print("M16b1 offline body layout, SHA1 boot ID and 3 candidate DTB parser tests passed")
PY
cat > "$dest/M16B1-BOOT-GATE.txt" <<'EOF'
NOT FLASHABLE. Device-specific offline tool validates the verified 64 MiB boot backup, original v0 header, kernel/ramdisk hashes, AVB footer bounds and candidate checksum. Prints original and candidate DTB identity cells plus AVB algorithm type. Optional explicit reconstruction writes only an unsealed body with verified legacy SHA1 boot ID convention. No footer reuse, AVB signing, vbmeta alteration, boot partition writes or installer. Actual original backup not available to CI; device-specific validation must run on host. Confirm live board IDs, original AVB metadata, independently usable recovery path and hardware safety before creating a flashable test image.
EOF
# M17d: prove the header-only source modification and emitted image fields.
python3 - "$donor" "$samsung" "$dest" <<'PY'
from pathlib import Path
import gzip,struct,subprocess,sys
root,old,d=map(Path,sys.argv[1:])
p="arch/arm64/kernel/head.S"
base=subprocess.check_output(["git","-C",str(root),"show","HEAD:"+p],text=True)
actual=(root/p).read_text()
marker="\t.quad\t0xecefecef\t\t\t// Samsung non-PROCA image marker"
assert actual.count(marker)==1
assert actual.replace(marker,"\t.quad\t0\t\t\t\t// reserved")==base
# M4 already appends the original Samsung hardware-revision early_param.
# Reconstruct that exact baseline, not a pristine donor setup.c.
setup_base=subprocess.check_output(["git","-C",str(root),"show","HEAD:arch/arm64/kernel/setup.c"],text=True)
src=(old/"arch/arm64/kernel/setup.c").read_text()
a=src.index("static int __init msm_hw_rev_setup(")
b=src.index('early_param("androidboot.revision", msm_hw_rev_setup);',a)+len('early_param("androidboot.revision", msm_hw_rev_setup);')
expected_setup=setup_base+"\nunsigned int system_rev;\nEXPORT_SYMBOL(system_rev);\n"+src[a:b]+"\n"
assert (root/"arch/arm64/kernel/setup.c").read_text()==expected_setup,"setup.c differs from donor plus original M4 hardware revision parser"
original=(old/p).read_text()
assert ".quad\t0xecefecef\t\t\t// Magic number for proca ta" in original
assert "#ifdef CONFIG_PROCA" in original
raw=gzip.decompress((d/"Image.gz").read_bytes())
branch,res0=struct.unpack_from("<II",raw,0)
off,size,flags,res1,res2,res3=struct.unpack_from("<6Q",raw,8)
assert branch&0xfc000000==0x14000000 and res0==0
target=(branch&0x03ffffff)*4
assert 64<=target<len(raw)
assert off==0x80000 and size>=len(raw) and flags==0xa
assert (res1,res2,res3)==(0,0xecefecef,0)
assert raw[56:64]==b"ARM\x64\x00\x00\x00\x00"
assert 0x80000000+off+size<=0x84f00000
(d/"m17d-arm64-header.txt").write_text("Header: "+raw[:64].hex(" ")+"\nDecompressed bytes: "+str(len(raw))+"\nEntry branch target: "+hex(target)+"\nText offset: "+hex(off)+"\nRuntime image size: "+hex(size)+"\nFlags: "+hex(flags)+"\nReserved 2: "+hex(res2)+"\n")
print("M17d ARM64 header gate PASSED: Samsung non-PROCA marker at offset 0x28; native startup otherwise unchanged")
PY
cat > "$dest/M17D-HEADER-GATE.txt" <<'EOF'
NOT FLASHABLE AS DELIVERED. Working original SM-T830 boot image has ARM64 text offset 0x80000, flags 0xa, reserved field at offset 0x28 = 0xecefecef; M17c had zero in this field. Original Samsung head.S explicitly emits that magic when CONFIG_PROCA is not enabled. Test the original marker only; no PROCA implementation, secure-world calls, firmware or bootloader changes. Remove M17c physical and early mapping checkpoints entirely. M18f retains graphics and verbose initcall logging, preserves native KASLR/RELOCATABLE build, requests runtime nokaslr and uses unique M18f release suffix. Compile-time gate checks head.S differs from pinned donor by precisely one header data line, setup.c matches donor plus the exact existing M4 Samsung hardware revision parser, and emitted header fields match expected values. This is a compatibility hypothesis, not proof that bootloader consumes the marker. Persistent RAM logging was unavailable during previous trial. Preserve recovery and original rollback boot image.
EOF
# M18f: require actual embedded configuration and linked relocation metadata.
for cfg in "$dest/kernel.config" "$dest/m7-embedded.config" "$dest/requested-kernel.config"; do
    grep -Fxq 'CONFIG_RANDOMIZE_BASE=y' "$cfg"
    grep -Fxq 'CONFIG_RELOCATABLE=y' "$cfg"
    grep -Fxq 'CONFIG_CMDLINE="ignore_loglevel initcall_debug printk.time=1 nokaslr"' "$cfg"
done
python3 - "$out" "$dest" <<'PY'
from pathlib import Path
import re, subprocess, sys
o,d=map(Path,sys.argv[1:])
# ELF64 section table is the authoritative linked relocation inventory.
import struct
with (o/"vmlinux").open("rb") as f:
    h=f.read(64)
    assert h[:6]==b"\x7fELF\x02\x01"
    assert struct.unpack_from("<H",h,18)[0]==183
    shoff=struct.unpack_from("<Q",h,40)[0]
    entsize,count,names=struct.unpack_from("<HHH",h,58)
    assert entsize==64 and 0<names<count
    f.seek(shoff)
    sections=[struct.unpack("<IIQQQQIIQQ",f.read(64)) for _ in range(count)]
    n=sections[names]
    f.seek(n[4])
    strings=f.read(n[5])
    def name(s):
        return strings[s[0]:].split(b"\0",1)[0].decode()
    rela=[s for s in sections if name(s)==".rela.dyn"]
    assert len(rela)==1 and rela[0][1]==4 and rela[0][9]==24 and rela[0][5]>=24 and rela[0][5]%24==0
    count=rela[0][5]//24
symbols=(d/"System.map").read_text()
for sym in ("kaslr_early_init","__relocate_kernel"):
    assert re.search(r"\s"+re.escape(sym)+r"$",symbols,re.M),sym
(d/"m18f-relocation-gate.txt").write_text("CONFIG_RANDOMIZE_BASE=y\nCONFIG_RELOCATABLE=y\nNative kaslr_early_init and __relocate_kernel linked\n.rela.dyn entries: "+str(count)+"\nRuntime nokaslr requested via CMDLINE_EXTEND; early parser explicitly recognizes it\n")
print("M18f native KASLR/relocation gate PASSED; .rela.dyn entries:",count)
PY
# M18f source gate: exactly one intended early parser addition.
python3 - "$donor" "$dest" <<'PY'
from pathlib import Path
import subprocess,sys
root,d=map(Path,sys.argv[1:])
p="arch/arm64/kernel/kaslr.c"
base=subprocess.check_output(["git","-C",str(root),"show","HEAD:"+p],text=True)
added='\tif (IS_ENABLED(CONFIG_CMDLINE_EXTEND)) {\n\t\tcmdline = CONFIG_CMDLINE;\n\t\tstr = strstr(cmdline, "nokaslr");\n\t\tif (str && (str == cmdline || *(str - 1) == \' \') &&\n\t\t    (!str[7] || str[7] == \' \'))\n\t\t\treturn 0;\n\t}\n\n'
actual=(root/p).read_text()
assert actual.count(added)==1 and actual.replace(added,"",1)==base
assert (d/"kernel.config").read_text().count('CONFIG_CMDLINE="ignore_loglevel initcall_debug printk.time=1 nokaslr"')==1
assert 'CONFIG_CMDLINE_EXTEND=y' in (d/"m7-embedded.config").read_text().splitlines()
(d/"M18F-RUNTIME-NOKASLR.txt").write_text("Native relocation retained. Built-in nokaslr recognized before the firmware bootargs lookup; native seed retrieval and early FDT mapping preserved. No CMDLINE_FORCE. Diagnostic only, not a permanent security configuration. Physical behavior not yet known.\n")
print("M18f early nokaslr parser source gate PASSED")
PY
# No AK3 installer or flashable boot image is produced at M18f.
(cd "$dest"; sha256sum Image.gz Image.gz-dtb *.dtb kernel.config m7-embedded.config requested-kernel.config > SHA256SUMS)
