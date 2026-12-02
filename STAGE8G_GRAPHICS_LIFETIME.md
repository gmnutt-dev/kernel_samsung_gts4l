# Stage 8G: graphics resource lifetime integrity

Base: Stage 8F (77299870faab1d2b44029c1e13f8a23e0a3587c7).
Experimental source; compile and device testing required before distribution.

## Changes
- Balance process-private reference on failed context timeline creation.
- Reject new context events under the event-group lock after detachment begins.
- Preserve GPU VA and page-table pointer on failed unmap. At final KGSL memory-entry release, remove failed entries from the IDR but retain the complete allocation, DMA-BUF attachment, scatterlist, process reference and GPU VA in a quarantine list. Do not retry potentially partial unmaps or force release.
- Drain residual GPU VA allocator records only after IOMMU domain destruction.
- Serialize free-on-fence waiter registration, callback and optional cancellation using per-entry IRQ-safe locking, following the draw-object pattern.
- Count context, process, page-table, attachment and pending-fence lifetimes beyond diagnostic directory removal.
- Retain vendor delayed-unmap cache by default; allow bounded admission or immediate unmap for newly idle mappings.

## Baseline
Use Stage 8F build/repackaging procedure with this branch checked out. Preserve device defconfig and existing reclaim settings. Verify build success before flashing. Keep a known-good boot image.

Discover counters and controls on the device:
```sh
su -c 'for f in /sys/module/*/parameters/stage8g_*; do [ -r "$f" ] && echo "$f" && cat "$f"; done'
```

- stage8g_max_idle = -1: preserve existing caching; 0: bypass caching when final active user releases mapping; positive: cap new idle admissions. Existing idle entries are not flushed on policy change. Set after fresh reboot for a comparable test. Idle bytes are mapped logical bytes, not necessarily unique RAM.
- stage8g_cancel_close_fences = N (default): retain external fence semantics. Cancellation implementation is experimental and intentionally disabled. Do not enable until external DMA ownership and GPU quiescence are validated.
- quarantine counters count retained objects/bytes; these are not successfully reclaimed bytes. Quarantine retains ownership for this boot. Safe hardware/domain recovery is not implemented, and non-memory-entry teardown paths still require audit.
- residual_va_records_reaped is a cumulative count after domain destruction, not a live orphan count.

## Test
1. Compare Stage 8F vs Stage 8G defaults after reboot, same settings and three Chrome tabs, same sequence/duration, then close all tabs and record 60 seconds idle.
2. Repeat after reboot with idle cap 0; do not change fence policy. Compare idle map count, retained process/page-table count, pending fences and bytes, DMA-BUF attachments, quarantine, MemAvailable, swap and PSI.
3. Treat any quarantine growth, negative lifetime count, IOMMU fault, GPU reset, or regression as reason to stop and investigate. A stable positive count may be legitimate persistent service ownership.
4. Repeat with SimCity/Google TV only after controlled Chrome tests.
5. Use matching Kernel Lab branch experiment/stage8g-graphics-lifetime for raw and CSV logging. Counters are aggregate and not additive unique physical memory.

No build or device test has been verified in this commit series.
