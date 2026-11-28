# Stage 8B vendor memory integrity

Baseline: tested Stage 8A source 3bd202f76bc190a77bb336ef498d9b2f868d79bb. Keep its original successful build artifact and boot backup.

## Changes

- KGSL already-signalled fence free: complete release under the original pending_free claim; keep asynchronous wait and ordinary free semantics.
- VIDC partial plane mapping: unwind owned and borrowed planes and restore original user pointers. Decrement same-fd references and reap inactive owners only after the last borrower. Drain queued property responses at final instance destruction.
- IOMMU: own full scatterlist and original DMA arguments; active users and delayed cache holds are independent. Device-wide cache flush never removes an active mapping. Final backing-buffer destruction invalidates translations, counting and warning about active-user contract violations. Do not bypass hardware synchronization or arbitrarily drop active buffers.
- The IOMMU change is intentionally more extensive than the KGSL fix and requires camera/video/display tests; it serializes map/unmap and retains extra scatterlist metadata. Mismatched active DMA map parameters are rejected instead of silently reused.

## Read-only diagnostics

Find sysfs module parameter files:
```sh
su -c 'find /sys/module -name "stage8b_*_stats" -print'
su -c 'for p in /sys/module/*/parameters/stage8b_*_stats; do echo "$p"; cat "$p"; done'
```

KGSL signalled_fence_frees and signalled_fence_bytes count successful release requests on the corrected branch; logical bytes, not necessarily distinct physical RAM. VIDC rollback_planes, owned_frees and borrowed_puts count cleanup events. IOMMU maps/unmaps are cumulative hardware mappings, reuses are cache hits, active_users counts outstanding active acquisitions, final_active counts illegal active acquisitions at final ION destruction, and failed counts unsuccessful mapping requests. A nonzero final_active must be investigated. A nonzero maps-unmaps can be normal cached mappings.

Test normal boot, Magisk, camera, Google Maps, hardware video playback/ads, cold and warm SimCity startup, and the existing pressure monitor. Compare after app exit and cooldown, not just peak utilization. The Stage 8A and Stage 8B versions share kernel release number, use build timestamp and new stats files to distinguish them. No changes to reclaim or zRAM. CI compilation does not establish device stability; restore known-good Stage 8A boot image if necessary, using a verified recovery path.
