# Stage 8D — graphics compatibility and deferred ION cleanup

Baseline: Stage 8C cf9d59a276644d83c5b3b1dad9b8425f9af9d9ff, CI run 46208586117 passed. Preserve that artifact and boot backup. Stage 8D changes one kernel driver and supplies a separate Magisk module. Neither change modifies LMKD, freezer policy, reclaim, zRAM, IOMMU ownership or cgroups.

## Independent graphics compatibility module

Google documents the legacy Composer fallback at https://source.android.com/docs/core/graphics/reduce-consumption . The Tab S4 device tree uses HIDL Composer 2.1 and legacy gralloc/ION. The module sets only surface_flinger.clear_slots_with_set_layer_buffer=true at boot using Magisk system.prop. It does not replace SurfaceFlinger or HWC. Correct HAL behavior with repeated setLayerBuffer operations remains unverified. Black display, graphical artifacts or boot instability are grounds to stop and disable the module. A verified recovery route is required before reboot. If Android cannot display a usable UI, use a previously verified Magisk safe-mode or recovery/ADB method to disable the module; tablet-only recovery is not guaranteed. Disable or uninstall the module and reboot to revert. No persistent property, service restart or automatic freezer change is made.

Test first on Stage 8C, with no other change. Install TabS4-GraphicsCache-Compat.zip in Magisk Modules, not Kernel Flasher, then reboot. Verify getprop surface_flinger.clear_slots_with_set_layer_buffer is true; this verifies property loading, not HAL behavior or actual cache purging. Use matched repeated video start/stop, Maps, SimCity ads and cold/warm startup. Record per-process DMA buffer accounting if available and memory after cooldown. For a ROM build, prefer the product configuration after validating the HAL.

## Kernel intervention

The ION deferred-free queue was LIFO, and its thread ran SCHED_IDLE. Stage 8D uses FIFO and normal low-priority scheduling (nice +10). The existing shrinker and page-pool behavior are unchanged. This is a cleanup latency experiment, not proof of a leak. Qualcomm MSM history includes ION_DEFER_FREE_NO_SCHED_IDLE; local implementation intentionally uses nice +10. See https://android.googlesource.com/kernel/msm/+/f53fbd1239eae041e0e5f818fce5272a8a0440b5%5E2..f53fbd1239eae041e0e5f818fce5272a8a0440b5/ .
Counters: queued_bytes cumulative enqueued bytes; pending_bytes queued plus destruction in flight; worker_done_bytes and drain_done_bytes cumulative sizes whose destruction returned. Page pools may retain pages; completed bytes are not necessarily returned to buddy allocator. Counters are sampled independently and may transiently disagree. Find with find /sys/module -name stage8d_ion_stats.

Test Stage 8D with graphics module disabled first, then enable it only if independent tests are successful. Do not flash both ZIPs using Kernel Flasher.

## Remaining investigations

- Obtain before/after DMA-BUF, per-process KGSL, ION and SurfaceFlinger cache ownership data. Follow process exit and cooldown to distinguish live ownership from leaks.
- Test cached-app freezer independently. Record settings get global cached_apps_freezer; use Developer options > Suspend execution for cached apps > Disabled, reboot if requested; restore previous value after test. Google https://source.android.com/docs/core/perf/cached-apps-freezer . Disabling can increase CPU/battery use and need not release memory. Do not change max cached processes or LMKD yet.
- ARGOS lifetime and caller synchronization, VIDC firmware timeout and KGSL failed GPU unmap recovery; Stage 8C counters indicate whether latter paths occur.
- Review Stage 8B IOMMU mapping locks and map/unmap allocation flags if stalls show relevant call stacks. Do not force free active mappings.
- Compare original Samsung Android 10 init, proprietary blobs, HAL lifecycle and memtrack accounting with LineageOS 24. Modern cgroup v2 memory and mmd features need coordinated userspace/kernel changes, not blindly enabling options.
- If needed, separate kmemleak build and targeted tracepoints. Kmemleak cannot detect every referenced allocation or pinned page.
- If retained memory is accounted for but repeated OOM/watchdog persists, revisit effective LMKD policy and reclaim/fragmentation under measured workloads.

## Quick snapshot

    su -c 'cat /proc/uptime; cat /proc/sys/kernel/random/boot_id; cat /proc/meminfo; cat /proc/pressure/memory; cat /sys/block/zram0/mm_stat; getprop surface_flinger.clear_slots_with_set_layer_buffer; settings get global cached_apps_freezer; for p in /sys/module/*/parameters/stage8*_stats /sys/module/kgsl/parameters/stage7h_kgsl_stats; do [ -r "$p" ] && echo "$p" && cat "$p"; done'

No native testing has been performed by the author of this change. A compile pass is not device validation. Preserve Stage 8C and a verified recovery route.
