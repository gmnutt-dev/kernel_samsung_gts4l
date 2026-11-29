### Tab S4 Stage 8C-R1 / SM-T830 only
properties() { '
kernel.string=Tab S4 Stage 8C-R1 Vendor Memory Integrity (experimental)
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
# Require the model in addition to the unified Lineage device name.
[ "$(getprop ro.product.model)" = SM-T830 ] || [ "$(getprop ro.product.vendor.model)" = SM-T830 ] || abort "SM-T830 only.";
[ "$(getprop sys.boot_completed)" = 1 ] || abort "Install from booted Android with Kernel Flasher only.";
[ -b "$BLOCK" ] || abort "Boot partition not found.";
[ -d /sdcard/Download ] || abort "Internal Download storage unavailable.";
cd "$AKHOME" || abort "Missing installer directory.";
sha256sum -c kernel.sha256 || abort "Kernel checksum mismatch.";
split_boot;
[ -s "$BOOTIMG" ] || abort "Boot dump missing.";
[ -s "$SPLITIMG/ramdisk.cpio" ] || abort "Expected boot ramdisk not found.";
[ -s "$SPLITIMG/kernel_dtb" ] || abort "Expected appended DTB not found.";
backup="/sdcard/Download/TabS4-Stage8C-R1-backup-$(date +%Y%m%d-%H%M%S)";
mkdir "$backup" || abort "Cannot create backup directory.";
cp "$BOOTIMG" "$backup/boot.img" || abort "Boot backup failed.";
(cd "$backup" && sha256sum boot.img > boot.img.sha256 && sha256sum -c boot.img.sha256) || abort "Boot backup verification failed.";
[ "$(sha256sum "$BOOTIMG" | cut -d' ' -f1)" = "$(sha256sum "$backup/boot.img" | cut -d' ' -f1)" ] || abort "Backup differs from boot partition dump.";
sync;
ui_print "Verified full boot backup: $backup";
# Bare Image.gz: retain current kernel_dtb and existing ramdisk.
flash_boot;
sync;
ui_print "Flash complete. Keep the backup; do not reboot without a recovery path.";
