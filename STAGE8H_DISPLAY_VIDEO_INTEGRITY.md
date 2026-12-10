# Stage 8H: display and video resource integrity

Base: Stage 8G, including the working SM-T830 AK3 build pipeline. Experimental; device testing required.

## Changes
- Install release-only MDSS fences by default, matching release+retire ownership transfer. Never artificially advance a fence as part of this fix. The original Samsung timeout recovery is unchanged, except that the duplicate fence wait now occurs only after a timeout and the timeline pointer is checked. Track first wait timeouts, terminal failures, timeline steps, signal calls without a commit, and release-only installation/legacy counts.
- Release owned MDSS DMA-BUF attachments without requiring an unrelated ION client; clear handles after failed import and successful detach.
- Track live overlay descriptors, allocations, frees, deferred transitions, purges and failed display wait/recovery operations. Do not change hardware buffer release timing.
- Instrument SMMU initial failures, retry count, recovered maps, final failures, cumulative retry microseconds, and initial EBUSY. Preserve 62 retries by default (only allocation failures/EBUSY are retryable), clamp at 62. Rate-limit terminal mapping errors.
- Skip empty VIDC internal buffer descriptors rather than abandoning subsequent cleanup; count failed release calls, failed close state transitions and residual registered records/owned logical bytes before ION teardown. Do not assume firmware DMA is quiescent.
- Optional same-device eviction of already idle IOMMU mappings after map allocation failure; scan at most 256 metadata nodes and evict at most 32 mappings, under the existing mapping mutex. No VM shrinker or active mapping eviction; retry is left to caller.
- Keep Stage 8G KGSL fixes, Wi-Fi defconfig, swap and reclaim policy. Matching Kernel Lab branch captures Stage 8G/8H raw and CSV counters.

## Controls (after reboot, before starting workload)
```sh
su -c 'for f in /sys/module/*/parameters/stage8h_*; do echo "$f"; cat "$f"; done'
```
- stage8h_install_release_only=Y: default ownership fix. N restores the known leaking Stage 8G legacy behavior for brief isolation only. No new signaling policy. If video ads freeze, compare fresh boots with Y and N; stop and report rather than forcing fence completion.
- stage8h_map_retry_limit=62: default vendor retry budget. Compare 8 only in a separate run; reducing this can cause failed display commits.
- stage8h_evict_on_failure=0: default off; compare 8 (per failed mapping attempt) only after baseline. Cumulative evicted bytes are logical mapping bytes, not physical RAM reclaimed.
- stage8g_max_idle=-1: default vendor caching. A separate boot with 0 tests admission bypass.
- stage8g_cancel_close_fences=N: leave off.

## Test sequence
1. Record known-good Stage 8G and keep a backup of boot image. Install directly downloadable Stage 8H AK3 zip from GitHub Actions.
2. Fresh reboot, collect baseline and run SimCity (include video ads) with normal Stage 8H defaults. Record Trebuchet responsiveness, stalls, memory pressure, and counters before/after closing. Wait 60 seconds idle.
3. Compare Chrome three-tab and Google TV playback/close, one workload per boot. Repeat each workload with only one runtime control changed if needed.
4. If fence timeout/recovery errors, IOMMU faults, quarantine growth, negative counters, or reproducible video regressions occur, stop and compare Stage 8G. Do not enable close-fence cancellation or forcibly release buffers.
5. Overlay counters are descriptor counts, not unique physical bytes. Residual VIDC byte counts and eviction bytes are cumulative logical sizes, not proof of leaked or freed physical pages.

Remaining work: validate release-only fence signaling and hardware ownership on failed commits; track unique/live display DMA-BUF bytes; fully audit VIDC firmware error recovery and remaining registered records. No forced cleanup of active DMA, no new automatic signaling or aggressive reclaim. 
