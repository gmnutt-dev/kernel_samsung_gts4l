### Tab S4 Linux 4.5 D45a / SM-T830 only
properties() { '
kernel.string=Tab S4 Linux 4.5 D45a original DTBs diagnostic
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
case "$(uname -r)" in 4.4.*) ;; *) abort "Restore and boot the known-working 4.4 kernel before D45a.";; esac;
[ -b "$BLOCK" ] || abort "Boot partition not found.";
[ "$(readlink -f "$BLOCK")" = "$(readlink -f /dev/block/bootdevice/by-name/boot)" ] || abort "Unexpected target partition.";
[ -d /sdcard/Download ] || abort "Internal Download storage unavailable.";
cd "$AKHOME" || abort "Missing installer directory.";
sha256sum -c kernel.sha256 || abort "Kernel checksum mismatch.";
split_boot;
[ -s "$BOOTIMG" ] || abort "Boot dump missing.";
boot_size="$(blockdev --getsize64 "$BLOCK")" || abort "Cannot determine boot partition size.";
case "$boot_size" in ''|*[!0-9]*) abort "Invalid boot partition size.";; esac;
[ "$boot_size" -gt 0 ] && [ "$(wc -c < "$BOOTIMG")" -eq "$boot_size" ] || abort "Incomplete boot partition backup.";
[ -s "$SPLITIMG/ramdisk.cpio" ] || abort "Expected boot ramdisk not found.";
[ -s "$SPLITIMG/kernel_dtb" ] || abort "Expected appended DTB not found.";
backup="/sdcard/Download/TabS4-D45a-backup-$(date +%Y%m%d-%H%M%S)";
mkdir "$backup" || abort "Cannot create backup directory.";
cp "$BOOTIMG" "$backup/boot.img" || abort "Boot backup failed.";
(cd "$backup" && sha256sum boot.img > boot.img.sha256 && sha256sum -c boot.img.sha256) || abort "Boot backup verification failed.";
[ "$(sha256sum "$BOOTIMG" | cut -d' ' -f1)" = "$(sha256sum "$backup/boot.img" | cut -d' ' -f1)" ] || abort "Backup differs from boot partition dump.";
sync;
ui_print "Verified full boot backup: $backup";
# Keep the existing appended DTBs, using the previous Stage8 bare Image.gz flow.
cp "$SPLITIMG/kernel_dtb" "$backup/original.kernel_dtb" || abort "DTB backup failed.";
(cd "$backup" && sha256sum original.kernel_dtb > original.kernel_dtb.sha256 && sha256sum -c original.kernel_dtb.sha256) || abort "DTB checksum verification failed.";
ui_print "Retaining existing DTBs from the restored 4.4 boot image.";
sync;
flash_boot;
sync;
ui_print "Flash complete. Do not reboot unless off-device rollback is ready.";
