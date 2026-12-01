# Stage 8F local installation (experimental)

SM-T830 only. The CI workflow uses gts4lwifi_defconfig and Linaro GCC 6.5.0. It packages the bare Image.gz, not Image.gz-dtb, to preserve the existing device tree and ramdisk. No vendor module changes or AVB partition changes are intended. The AnyKernel3 revision is pinned; the toolchain download SHA-256 is recorded, not independently pinned.

## Build and download

Open the GitHub Actions tab, select Tab S4 experimental kernel, and select a successful run on the Stage 8 branch. Download its artifact and extract the OUTER archive. Verify the inner TabS4-Stage8F-SM-T830.zip against SHA256SUMS. The outer archive is not flashable.

## Installation

1. Install Kernel Flasher from https://github.com/capntrips/KernelFlasher/releases and grant root.
2. Back up the boot partition in Kernel Flasher. Copy that backup to microSD or another device. Do not proceed unless you have a proven recovery route.
3. In Kernel Flasher select the boot partition and flash the inner AnyKernel3 ZIP. The installer checks the device, booted Android, kernel checksum, expected ramdisk/DTB, and saves a second verified full boot backup under Download. AnyKernel3 checks repacked image size and attempts to preserve Magisk. The installer does not reboot automatically.
4. Reboot only after successful flashing and backup confirmation. Verify root, kernel version and Stage 7 diagnostics.

## Recovery limitations

Kernel Flasher can restore the boot backup only while Android/root is usable. A raw boot.img is not a recovery-installable ZIP. Lineage Recovery signature policy and local rollback capability are not verified; no guaranteed tablet-only rollback is provided. Do not reboot into this experimental kernel away from a known working recovery option (Odin or a verified recovery restore). AVB compatibility, Magisk preservation and hardware behavior remain untested. No release signing or AVB bypass is attempted.

If the kernel will not boot, restore the original boot image using a previously verified device-specific recovery method. Do not flash another partition or change vbmeta to make this package boot.

The workflow creates CI artifacts, not a signed production release. A successful compile is not a native device test.

8E is based on 8C-R1, not Stage 8D. See STAGE8C-R1.md. Leave the graphics compatibility override disabled for the comparison.

8F is based on 8E; keep graphics override disabled for matched tests. See STAGE8F.md.
