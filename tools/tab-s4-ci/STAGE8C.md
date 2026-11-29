# Stage 8C — vendor and Binder memory lifetime corrections

Base: Stage 8B f8ea81fdd620fc9ecc5674166868d2350c32d98f.
Retain the Stage 8B boot backup and successful artifact. This is an experimental
SM-T830 kernel, not a verified public release.

## Corrections

- MDSS: release-only buffer sync ioctl now installs its release fence descriptor
  instead of leaking the file reference and descriptor reservation. Optional
  retire-fence handling remains separate; correct the retire-fence error pointer.
- ION: duplicate SG entries without copying the source chain/end bits; preserve
  page, offset, length, DMA address and (where separate) DMA length.
- ION CMA: release the contiguous allocation on both descriptor allocation and
  SG allocation failures. Propagate SG construction errors. Match DMA free
  attributes to allocation attributes for normal and rollback paths.
  Historical reference: Suren Baghdasaryan, f472ceb899e71996e73b6735afc1671cc736be6d,
  https://github.com/LineageOS/android_kernel_google_wahoo/commit/f472ceb899e71996e73b6735afc1671cc736be6d
- Binder: free undelivered one-way spam completion work in binder_release_work().
  Applicable portion of upstream Carlos Llamas commit
  1aa3aaf8953c84bad398adf6c3cabc9d6685bf7d,
  https://github.com/torvalds/linux/commit/1aa3aaf8953c84bad398adf6c3cabc9d6685bf7d
  The other upstream work type, BINDER_WORK_TRANSACTION_PENDING, is not in this
  tree; do not introduce it just to match upstream.

## Historical candidates reviewed, not duplicated

- KGSL anonymous buffer patch: upstream equivalent 13881b8b0cb2cd013e5fa365b1af2bbebf3adb36
  in LineageOS Wahoo. Local code already has anonymous put_page cleanup,
  memdesc ops for USER and ION and SG pointer reset. The local MAPPED guards
  intentionally block freeing backing pages after failed GPU unmap. Count these
  cases, do not bypass the guard: safe deferred ownership/recovery requires a
  separate design if counters are nonzero.
- VIDC 2a6985c2e196dc5869eb78bf2a74461bc0dc1fe9: validates vidc_driver
  before allocating the core at probe. Already present in msm_v4l2_vidc.c.
- ARGOS: active path drivers/misc/sec_argos.c still lacks full registration
  lifecycle management. No new change without verified callers and synchronization.
- No CIP version bump, LMKD, PSI, zRAM, swap, reclaim or scheduling policy changes.
  No change to Stage 8B IOMMU locking or secure buffer ownership.

## Read-only diagnostics

```sh
su -c 'for p in /sys/module/*/parameters/stage8c_*_stats; do echo "$p"; cat "$p"; done'
```

release_only_fences counts the corrected successful MDSS path.
rollbacks and rollback_bytes count CMA allocations freed following metadata
failure, not ordinary frees. anon_unmap_blocked / ion_unmap_blocked and
blocked_bytes count the existing guarded KGSL teardown paths, not actual
reclaimed memory; nonzero values require investigation.

Test cold boot, ordinary application use, repeated multimedia and display
transitions, camera, Maps, SimCity startup and advertisements after extended
uptime. Compare against Stage 8B using the same workload, recording boot ID,
PSI, zRAM, kernel/driver counters and process/heap ownership after cooldown.
Do not assume that a successful compile or a zero counter proves the absence
of other leaks.
