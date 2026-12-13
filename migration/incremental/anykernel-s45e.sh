### Tab S4 Linux 4.5 S45e / SM-T830 only
properties() { '
kernel.string=Tab S4 Linux 4.5 S45e compound-tail diagnostic
do.devicecheck=1
do.modules=0
do.systemless=0
do.cleanup=1
do.cleanuponabort=0
device.name1=gts4lwifi
device.name2=gts4llte
supported.versions=
supported.patchlevels=
supported.vendorpatchlevels=
'; }
BLOCK=boot;
IS_SLOT_DEVICE=0;
RAMDISK_COMPRESSION=auto;
PATCH_VBMETA_FLAG=0;
. tools/ak3-core.sh;
[ "$(getprop ro.product.model)" = SM-T830 ] || [ "$(getprop ro.product.vendor.model)" = SM-T830 ] || abort "SM-T830 only.";
[ "$(getprop sys.boot_completed)" = 1 ] || abort "Install from booted Android with Kernel Flasher only.";
case "$(uname -r)" in 4.4.*) ;; *) abort "Restore and boot the known-working 4.4 kernel before S45e.";; esac;
[ -b "$BLOCK" ] || abort "Boot partition not found.";
[ "$(readlink -f "$BLOCK")" = "$(readlink -f /dev/block/bootdevice/by-name/boot)" ] || abort "Unexpected target partition.";
[ -d /sdcard/Download ] || abort "Internal Download storage unavailable.";
cd "$AKHOME" || abort "Missing installer directory.";
sha256sum -c kernel.sha256 || abort "Kernel or DTB checksum mismatch.";
split_boot;
[ -s "$BOOTIMG" ] || abort "Boot dump missing.";
boot_size="$(blockdev --getsize64 "$BLOCK")" || abort "Cannot determine boot partition size.";
case "$boot_size" in ''|*[!0-9]*) abort "Invalid boot partition size.";; esac;
[ "$boot_size" -gt 0 ] && [ "$(wc -c < "$BOOTIMG")" -eq "$boot_size" ] || abort "Incomplete boot partition backup.";
[ -s "$SPLITIMG/ramdisk.cpio" ] || abort "Expected boot ramdisk not found.";
[ -s "$SPLITIMG/kernel_dtb" ] || abort "Expected appended DTB not found.";
backup="/sdcard/Download/TabS4-S45e-backup-$(date +%Y%m%d-%H%M%S)";
mkdir "$backup" || abort "Cannot create backup directory.";
cp "$BOOTIMG" "$backup/boot.img" || abort "Boot backup failed.";
(cd "$backup" && sha256sum boot.img > boot.img.sha256 && sha256sum -c boot.img.sha256) || abort "Boot backup verification failed.";
[ "$(sha256sum "$BOOTIMG" | cut -d' ' -f1)" = "$(sha256sum "$backup/boot.img" | cut -d' ' -f1)" ] || abort "Backup differs from boot partition dump.";
sync;
ui_print "Verified full boot backup: $backup";
# Save original DTB and install the verified compiled DTB stream, as in S45c.
cp "$SPLITIMG/kernel_dtb" "$backup/original.kernel_dtb" || abort "DTB backup failed.";
(cd "$backup" && sha256sum original.kernel_dtb > original.kernel_dtb.sha256 && sha256sum -c original.kernel_dtb.sha256) || abort "DTB checksum verification failed.";
cp "$AKHOME/candidate.kernel_dtb" "$SPLITIMG/kernel_dtb" || abort "Cannot replace appended DTBs.";
cmp "$AKHOME/candidate.kernel_dtb" "$SPLITIMG/kernel_dtb" || abort "DTB copy mismatch.";
ui_print "Using verified S45e appended DTB input; standard AK3 Magisk handling remains enabled.";
sync;
flash_boot;
sync;
# Preserve exact generated boot image and compare the written image prefix.
[ -s "$AKHOME/boot-new.img" ] || abort "Flash attempted: generated boot image unavailable; restore before reboot.";
cp "$AKHOME/boot-new.img" "$backup/boot-new.img" || abort "Flash attempted: cannot save generated image; restore before reboot.";
(cd "$backup" && sha256sum boot-new.img > boot-new.img.sha256 && sha256sum -c boot-new.img.sha256) || abort "Flash attempted: generated image checksum failed; restore before reboot.";
image_bytes="$(wc -c < "$backup/boot-new.img")";
expected="$(sha256sum "$backup/boot-new.img" | cut -d' ' -f1)";
actual="$(head -c "$image_bytes" "$BLOCK" | sha256sum | cut -d' ' -f1)";
printf 'expected=%s\nreadback=%s\nbytes=%s\n' "$expected" "$actual" "$image_bytes" > "$backup/flash-readback.txt";
[ "$actual" = "$expected" ] || abort "Flash readback mismatch. Restore known-working boot before reboot.";
sync;
ui_print "Verified written image. Save $backup off-device before reboot.";
