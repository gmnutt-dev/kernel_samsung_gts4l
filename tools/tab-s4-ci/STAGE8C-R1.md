# Stage 8C-R1 — MDSS regression isolation

Parent: Stage 8C cf9d59a276644d83c5b3b1dad9b8425f9af9d9ff.
The Stage 8 main experimental branch remains unchanged at Stage 8D.

User reports that SimCity ads were less reliable in 8C than 8B, sometimes freezing part way through. This test restores the Stage 8B no-retire-fence path in mdss_fb_handle_buf_sync_ioctl: do not install the release-only fence. The existing fence/descriptor leak is deliberately reintroduced for isolation. Do not treat this as a permanent fix. Keep the corrected retire-fence error pointer and all other 8C changes (ION SG duplication, CMA failure rollback and free attributes, Binder cleanup, KGSL counters). No Stage 8D deferred ION changes, graphics property changes or reclaim changes.

The existing stage8c_mdss_stats parameter now reports release_only_fences=0 (no installation) and release_only_requests=N (legacy branch entered). A zero request count means the reverted path has not executed since boot. Kernel Lab's old installed-fence counter remains compatible; use the raw parameter for the request count.

Test on the same ROM and app versions, without graphics compatibility override, with comparable recent apps and uptime. First test cold startup and repeated ads; then warm usage. Retain Stage 8B and 8C artifacts and verified boot backup. If R1 improves playback and the request count is nonzero, investigate display fence signalling and userspace compatibility before attempting a permanent leak fix. If R1 fails, isolate CMA normal-release attributes next, preserving rollback fixes. A nonzero counter alone does not prove the cause. No native testing yet.
