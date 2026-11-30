# Stage 8E — resource lifecycle integrity

Base: 8C-R1 570a283232edcb778d66193ad3e837f19662128e. Preserve Stage 8B, 8C-R1 and 8D artifacts. No changes to MDSS legacy isolation path, CMA/ION ownership, Stage 8D ION deferred free policy, ART, LMKD, zRAM, scheduling or reclaim policy.

- Binder shrinker: pair write acquisition with write unlock on invalid VMA; replace synchronous mmput with existing mmput_async on successful shrinker path. Prevent final address space teardown under allocator mutex/reclaim. Counters: pages freed, invalid VMA, allocator/mmap lock skips, dead mm skips.
- Ashmem: only mark purged after successful hole punch. Failed ranges stay reclaimable. Bound attempted work in pages, allowing one indivisible range to exceed the requested scan size. Count attempted and logically purged pages, not necessarily resident physical pages; busy and failed ranges.
- Task lifecycle: count stack allocation/accounting and free, final task puts, deferred final mm teardown queued and completed. Counts are cumulative, include failed fork stack cleanup, and may be sampled during concurrent operations. Stack count is not equivalent to currently visible thread count. No stack reference lifetime changes.
- RCU: read existing per-flavor normal, no-CB, lazy no-CB and orphan queue counters, including possible offline CPUs. Approximate snapshots; no callback walking, forcing grace periods or priority changes. Lazy is a subset of nocb; queue counts are not bytes. SRCU/tasks RCU excluded.
- 8C-R1 original MDSS release-only leak remains intentionally unresolved. No Stage 8D ION FIFO/priority changes; keep graphics override disabled when comparing.

Read: su -c 'for p in /sys/module/*/parameters/stage8e_*_stats; do echo "$p"; cat "$p"; done'
Compare cold boot to same workload after hours, Chrome tabs and ChatGPT, repeated ads, then close/force-stop controlled apps and cool down. Record KernelStack, PageTables, slab, /proc/loadavg, /proc/stat, CPU/memory/IO PSI and these counters. Do not infer a leak from a single counter. A high queue that drains is delay, not proof of leakage.

Remaining: independent stack lifetime needs audit of every stack reader, arch unwind, scheduler and exit ownership; do not move free blindly. ART collector selection and UFFD compatibility not established. 6.18 port is a separate project; no change to that repo. Compile and native validation pending.
