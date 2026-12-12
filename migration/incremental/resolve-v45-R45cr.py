#!/usr/bin/env python3
"""R45cr: reconcile watchdog hardware heartbeat and reference-counted device lifetime."""
import collections,csv,hashlib,pathlib,re,subprocess,sys,zipfile
stage,report=map(pathlib.Path,sys.argv[1:3])
old,vendor,new=sys.argv[3:6]
def git(*args):
    return subprocess.check_output(['git',*args])
def index():
    d=collections.defaultdict(dict)
    for e in git('ls-files','-u','-z').split(b'\0'):
        if not e:continue
        m,p=e.split(b'\t',1)
        mode,oid,slot=m.decode().split()
        d[p.decode('utf-8','surrogateescape')][slot]=(mode,oid)
    return d
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def digest(b):
    return hashlib.sha256(re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)).hexdigest()
choices={p:None for p in ('drivers/watchdog/watchdog_dev.c','include/linux/watchdog.h','Documentation/watchdog/watchdog-kernel-api.txt')}
clean_paths=['drivers/watchdog/watchdog_core.c']
# Exact zero-context diffs against the upstream-selected merged working copies.
# Every deleted line and hunk length is verified, and the aggregate manifest
# below pins the original conflict blocks, index and complete output bytes.
patches={
'Documentation/watchdog/watchdog-kernel-api.txt':r'''@@ -54,0 +55 @@
+	unsigned int max_hw_heartbeat_ms;
@@ -79 +80,10 @@
-* max_timeout: the watchdog timer's maximum timeout value (in seconds).
+  If set, the minimum configurable value for 'timeout'.
+* max_timeout: the watchdog timer's maximum timeout value (in seconds),
+  as seen from userspace. If set, the maximum configurable value for
+  'timeout'. Not used if max_hw_heartbeat_ms is non-zero.
+* max_hw_heartbeat_ms: Maximum hardware heartbeat, in milli-seconds.
+  If set, the infrastructure will send heartbeats to the watchdog driver
+  if 'timeout' is larger than max_hw_heartbeat_ms, unless WDOG_ACTIVE
+  is set and userspace failed to send a heartbeat for at least 'timeout'
+  seconds. max_hw_heartbeat_ms must be set if a driver does not implement
+  the stop function.
@@ -112,2 +121,0 @@
-	void (*ref)(struct watchdog_device *) __deprecated;
-	void (*unref)(struct watchdog_device *) __deprecated;
@@ -176 +184 @@
-The 'ref' and 'unref' operations are no longer used and deprecated.
+The core holds references to its private device data across open files.
@@ -181,3 +189,2 @@
-  is active or not. When the watchdog is active after booting, then you should
-  set this status bit (Note: when you register the watchdog timer device with
-  this bit set, then opening /dev/watchdog will skip the start operation)
+  is active or not from user perspective. User space is expected to send
+  heartbeat requests to the driver while this flag is set.
@@ -185,0 +193,10 @@
+* WDOG_HW_RUNNING: Set by the watchdog driver if the hardware watchdog is
+  running. The bit must be set if the watchdog timer hardware can not be
+  stopped. The bit may also be set if the watchdog timer is running after
+  booting, before the watchdog device is opened. If set, the watchdog
+  infrastructure will send keepalives to the watchdog hardware while
+  WDOG_ACTIVE is not set.
+  Note: when you register the watchdog timer device with this bit set,
+  then opening /dev/watchdog will skip the start operation but send a keepalive
+  request instead.
+* WDOG_STOP_ON_REBOOT: the core should stop the watchdog on shutdown.
''',
'include/linux/watchdog.h':r'''@@ -13,0 +14,2 @@
+#include <linux/device.h>
+#include <linux/kernel.h>
@@ -35,2 +37,2 @@
- * these operations. The start and stop function are mandatory, all other
- * functions are optional.
+ * these operations. Start is mandatory; stop may be omitted when
+ * max_hw_heartbeat_ms is provided.
@@ -63 +65,6 @@
- * @max_timeout:The watchdog devices maximum timeout value (in seconds).
+ * @max_timeout:The watchdog devices maximum timeout value (in seconds)
+ *		as configurable from user space. Only relevant if
+ *		max_hw_heartbeat_ms is not provided.
+ * @max_hw_heartbeat_ms:
+ *		Hardware limit for maximum timeout, in milli-seconds.
+ *		Replaces max_timeout if specified.
@@ -78,2 +85 @@
- * The lock field is for watchdog core internal use only and should not be
- * touched.
+ * The wd_data field is for watchdog core internal use only.
@@ -90,0 +97 @@
+	unsigned int max_hw_heartbeat_ms;
@@ -99,0 +107 @@
+#define WDOG_HW_RUNNING		3	/* True if HW watchdog running */
@@ -163,0 +172,3 @@
+/* Internal watchdog device lifecycle helper. */
+int watchdog_dev_stop_on_reboot(struct watchdog_device *wdd);
+
''',
'drivers/watchdog/watchdog_core.c':r'''@@ -147,7 +147,2 @@
-		if (watchdog_active(wdd)) {
-			int ret;
-
-			ret = wdd->ops->stop(wdd);
-			if (ret)
-				return NOTIFY_BAD;
-		}
+		if (watchdog_dev_stop_on_reboot(wdd))
+			return NOTIFY_BAD;
''',
'drivers/watchdog/watchdog_dev.c':r'''@@ -65,0 +66,4 @@
+	struct delayed_work work;
+	unsigned long last_keepalive;
+	bool allow_ping;
+	bool owner_pinned;
@@ -112 +116 @@
-	virt_timeout = wdd->last_keepalive + msecs_to_jiffies(timeout_ms);
+	virt_timeout = wdd->wd_data->last_keepalive + msecs_to_jiffies(timeout_ms);
@@ -127,0 +132 @@
+/* Called with the core mutex held; pin the owner while hardware runs. */
@@ -130,8 +135,16 @@
-	if (watchdog_need_worker(wdd)) {
-		long t = watchdog_next_keepalive(wdd);
-
-		if (t > 0)
-			mod_delayed_work(watchdog_wq, &wdd->work, t);
-	} else {
-		cancel_delayed_work(&wdd->work);
-	}
+	struct watchdog_core_data *wd_data = wdd->wd_data;
+	long t = 0;
+
+	if (watchdog_hw_running(wdd) && !wd_data->owner_pinned) {
+		__module_get(wdd->ops->owner);
+		wd_data->owner_pinned = true;
+	} else if (!watchdog_hw_running(wdd) && wd_data->owner_pinned) {
+		wd_data->owner_pinned = false;
+		module_put(wdd->ops->owner);
+	}
+	if (wd_data->allow_ping && watchdog_need_worker(wdd))
+		t = watchdog_next_keepalive(wdd);
+	if (t > 0)
+		mod_delayed_work(watchdog_wq, &wd_data->work, t);
+	else
+		cancel_delayed_work(&wd_data->work);
@@ -170 +183 @@
-	if (!watchdog_active(wdd))
+	if (!watchdog_active(wdd) && !watchdog_hw_running(wdd))
@@ -173 +186 @@
-	wdd->last_keepalive = jiffies;
+	wdd->wd_data->last_keepalive = jiffies;
@@ -180,0 +194,2 @@
+	struct watchdog_core_data *wd_data =
+		container_of(to_delayed_work(work), struct watchdog_core_data, work);
@@ -183,7 +198,14 @@
-	wdd = container_of(to_delayed_work(work), struct watchdog_device,
-			       work);
-
-	mutex_lock(&wdd->lock);
-	if (wdd && (watchdog_active(wdd) || watchdog_hw_running(wdd)))
-		__watchdog_ping(wdd);
-	mutex_unlock(&wdd->lock);
+	mutex_lock(&wd_data->lock);
+	wdd = wd_data->wdd;
+	if (wdd && wd_data->allow_ping && watchdog_need_worker(wdd)) {
+		/* Never extend a userspace deadline after the last permissible ping. */
+		unsigned long deadline = wd_data->last_keepalive +
+			msecs_to_jiffies(wdd->timeout * 1000);
+		unsigned int hm = min_not_zero(wdd->timeout * 1000,
+					       wdd->max_hw_heartbeat_ms);
+
+		if (!watchdog_active(wdd) ||
+		    time_before_eq(jiffies, deadline - msecs_to_jiffies(hm)))
+			__watchdog_ping(wdd);
+	}
+	mutex_unlock(&wd_data->lock);
@@ -206,3 +228,6 @@
-
-	if (watchdog_active(wdd))
-		return 0;
+	unsigned long started_at;
+
+	if (watchdog_active(wdd)) {
+		wdd->wd_data->allow_ping = true;
+		return watchdog_ping(wdd);
+	}
@@ -217 +242,3 @@
-		wdd->last_keepalive = started_at;
+		set_bit(WDOG_HW_RUNNING, &wdd->status);
+		wdd->wd_data->allow_ping = true;
+		wdd->wd_data->last_keepalive = started_at;
@@ -238 +265 @@
-	int err;
+	int err = 0;
@@ -250 +276,0 @@
-		clear_bit(WDOG_HW_RUNNING, &wdd->status);
@@ -251,0 +278,2 @@
+		if (!err)
+			clear_bit(WDOG_HW_RUNNING, &wdd->status);
@@ -291,0 +320,2 @@
+	int err;
+
@@ -298 +328,5 @@
-	return wdd->ops->set_timeout(wdd, timeout);
+	err = wdd->ops->set_timeout(wdd, timeout);
+
+	if (!err)
+		watchdog_update_worker(wdd);
+	return err;
@@ -640,0 +675 @@
+	mutex_lock(&wd_data->lock);
@@ -641,0 +677,4 @@
+	if (!wdd) {
+		err = -ENODEV;
+		goto out_clear;
+	}
@@ -658,0 +698 @@
+	mutex_unlock(&wd_data->lock);
@@ -666,0 +707 @@
+	mutex_unlock(&wd_data->lock);
@@ -717,0 +759,3 @@
+	watchdog_update_worker(wdd);
+
+done:
@@ -720,2 +763,0 @@
-
-done:
@@ -752,0 +795,14 @@
+static void watchdog_detach_data(struct watchdog_device *wdd)
+{
+	struct watchdog_core_data *wd_data = wdd->wd_data;
+
+	mutex_lock(&wd_data->lock);
+	wd_data->wdd = NULL;
+	wdd->wd_data = NULL;
+	mutex_unlock(&wd_data->lock);
+	cancel_delayed_work_sync(&wd_data->work);
+	if (wd_data->owner_pinned)
+		module_put(wd_data->cdev.owner);
+	kref_put(&wd_data->kref, watchdog_core_data_release);
+}
+
@@ -762,0 +819,3 @@
+	INIT_DELAYED_WORK(&wd_data->work, watchdog_ping_work);
+	wd_data->allow_ping = handle_boot_enabled;
+	wd_data->last_keepalive = jiffies;
@@ -765,0 +825,3 @@
+	/* Fill in the data structures */
+	cdev_init(&wd_data->cdev, &watchdog_fops);
+	wd_data->cdev.owner = wdd->ops->owner;
@@ -778 +840,2 @@
-			kfree(wd_data);
+			wdd->wd_data = NULL;
+			kref_put(&wd_data->kref, watchdog_core_data_release);
@@ -783,3 +845,0 @@
-	/* Fill in the data structures */
-	cdev_init(&wd_data->cdev, &watchdog_fops);
-	wd_data->cdev.owner = wdd->ops->owner;
@@ -795 +854,0 @@
-			kref_put(&wd_data->kref, watchdog_core_data_release);
@@ -796,0 +856 @@
+		watchdog_detach_data(wdd);
@@ -819,6 +879 @@
-	mutex_lock(&wd_data->lock);
-	wd_data->wdd = NULL;
-	wdd->wd_data = NULL;
-	mutex_unlock(&wd_data->lock);
-
-	kref_put(&wd_data->kref, watchdog_core_data_release);
+	watchdog_detach_data(wdd);
@@ -846,0 +902,3 @@
+
+	if (!watchdog_wq)
+		return -ENODEV;
@@ -861,0 +920,5 @@
+	mutex_lock(&wdd->wd_data->lock);
+	watchdog_update_worker(wdd);
+	if (watchdog_hw_running(wdd) && !watchdog_active(wdd) && handle_boot_enabled)
+		mod_delayed_work(watchdog_wq, &wdd->wd_data->work, 0);
+	mutex_unlock(&wdd->wd_data->lock);
@@ -878,0 +942,23 @@
+/* Stop on shutdown independently of userspace nowayout policy. */
+int watchdog_dev_stop_on_reboot(struct watchdog_device *wdd)
+{
+	struct watchdog_core_data *wd_data = wdd->wd_data;
+	int ret = 0;
+
+	mutex_lock(&wd_data->lock);
+	if (watchdog_active(wdd) || watchdog_hw_running(wdd)) {
+		if (!wdd->ops->stop)
+			ret = -EOPNOTSUPP;
+		else
+			ret = wdd->ops->stop(wdd);
+		if (!ret) {
+			clear_bit(WDOG_ACTIVE, &wdd->status);
+			clear_bit(WDOG_HW_RUNNING, &wdd->status);
+			wd_data->allow_ping = false;
+			watchdog_update_worker(wdd);
+		}
+	}
+	mutex_unlock(&wd_data->lock);
+	return ret;
+}
+
@@ -887,0 +974,4 @@
+
+	watchdog_wq = alloc_workqueue("watchdogd", WQ_HIGHPRI | WQ_MEM_RECLAIM, 0);
+	if (!watchdog_wq)
+		return -ENOMEM;
@@ -892 +982 @@
-		return err;
+		goto err_wq;
@@ -899 +989 @@
-		return err;
+		goto err_wq;
@@ -902,0 +993,4 @@
+err_wq:
+	destroy_workqueue(watchdog_wq);
+	watchdog_wq = NULL;
+	return err;
@@ -913,0 +1008,2 @@
+	destroy_workqueue(watchdog_wq);
+	watchdog_wq = NULL;
'''
}
def apply_exact(p,b):
    lines=b.splitlines(keepends=True)
    hunks=[]
    for chunk in re.split(rb'(?m)(?=^@@ )',patches[p].encode()):
        if not chunk:continue
        header,_,rest=chunk.partition(b'\n')
        m=re.fullmatch(rb'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@',header)
        assert m,(p,header)
        start,n,_,nn=m.groups()
        n=int(n) if n is not None else 1
        nn=int(nn) if nn is not None else 1
        pos=int(start)-(1 if n else 0)
        changes=rest.splitlines(keepends=True)
        assert all(x[:1] in (b'-',b'+') for x in changes)
        old=[x[1:] for x in changes if x.startswith(b'-')]
        new=[x[1:] for x in changes if x.startswith(b'+')]
        assert len(old)==n and len(new)==nn,(p,header)
        assert lines[pos:pos+n]==old,(p,header)
        hunks.append((pos,n,new))
    for pos,n,new in reversed(hunks):
        lines[pos:pos+n]=new
    return b''.join(lines)
def transform(p,b):
    out=apply_exact(p,pat.sub(lambda m:m[3],b))
    if p=='drivers/watchdog/watchdog_dev.c':
        assert not re.search(rb'wdd->(?:lock|work|last_keepalive|cdev)\b|wdd->ops->(?:ref|unref)\b|\bWDOG_UNREGISTERED\b',out)
        assert out.count(b'cancel_delayed_work_sync(&wd_data->work);')==1
        assert out.count(b'INIT_DELAYED_WORK(&wd_data->work, watchdog_ping_work);')==1
    return out
def clean_transform(p,b):
    return apply_exact(p,b)
before=index()
assert len(before)==56
records=[];out={};complete=set();clean_out={};blocks=0
for p in sorted(choices):
    b=pathlib.Path(p).read_bytes();ms=list(pat.finditer(b))
    o=transform(p,b);left=len(list(pat.finditer(o)))
    assert b!=o,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',o))==left,p
    assert len(ms)-left==(len(ms) if choices[p] is None else len(choices[p])),p
    records.append((p,len(ms),left,','.join(':'.join((s,*v)) for s,v in sorted(before[p].items())),hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest(),digest(b),digest(o)))
    blocks+=len(ms)-left;out[p]=o
    if left==0:complete.add(p)
for p in sorted(clean_paths):
    b=pathlib.Path(p).read_bytes();o=clean_transform(p,b)
    assert b!=o and p not in before and not pat.search(b) and not pat.search(o),p
    entry=git('ls-files','-s','--',p).decode().strip().split()
    assert len(entry)==4 and entry[0]=='100644' and entry[2]=='0' and entry[3]==p,p
    assert git('hash-object',p).decode().strip()==entry[1],p
    records.append((p,0,0,'clean','-',digest(b),digest(o)))
    clean_out[p]=o
manifest='\n'.join('\t'.join(map(str,r)) for r in records)+'\n'
assert hashlib.sha256(manifest.encode()).hexdigest()=='e1eea49dfb46395812ecb7eb0cf2469b23c0ab6f25b457497fa6f134b5560a5d','R45cr aggregate source/index/output identity mismatch'
assert len(out)==3 and len(complete)==3 and blocks==23 and len(clean_out)==1
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cr.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==53 and remaining_blocks==184,(len(after),remaining_blocks)
summary=(f'R45cr_staged_files={len(complete)}\nR45cr_partial_files={len(out)-len(complete)}\nR45cr_reviewed_blocks={blocks}\nR45cr_clean_duplicate_files={len(clean_out)}\nR45cr_remaining_conflicted_files={len(after)}\nR45cr_remaining_text_blocks={remaining_blocks}\n')
with (report/'result.txt').open('a') as f:f.write(summary)

# Export exact conflict blocks, context and index identities for every
# subsystem. No additional automatic resolution from this diagnostic.
# Keep full conflicted working copies as individual entries, within a
# 32 MiB uncompressed budget; oversized files receive a marker inventory.
budget_all=32*1024*1024
used_all=0
coverage=[]
with zipfile.ZipFile(report/'all-conflict-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for path,d in sorted(after.items()):
        f=pathlib.Path(path)
        if not f.is_file() or f.is_symlink():
            coverage.append((path,'missing-or-nonregular',0))
            continue
        b=f.read_bytes()
        if b'\0' in b:
            coverage.append((path,'binary',len(b)))
            continue
        if used_all+len(b)>budget_all:
            coverage.append((path,'budget-excluded',len(b)))
            continue
        z.writestr('merged/'+path,b)
        used_all+=len(b)
        coverage.append((path,'included',len(b)))
with (report/'all-conflict-review-coverage.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','coverage','bytes'])
    w.writerows(coverage)
# Retain source/header cluster export.
original_trees={}
for rev in (old,vendor,new):
    d={}
    for entry in git('ls-tree','-r','-z',rev).split(b'\0'):
        if not entry:continue
        meta,p=entry.split(b'\t',1)
        mode,kind,oid=meta.decode().split()
        d[p.decode('utf-8','surrogateescape')]=(mode,oid)
    original_trees[rev]=d
# Include key dependent headers and current source in the next review.
budget=24*1024*1024
used=0
included=set()
with zipfile.ZipFile(report/'next-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    def add(p,b):
        global used
        if p in included or used+len(b)>budget:return
        z.writestr(p,b);included.add(p);used+=len(b)
    for p in sorted(after,key=lambda p:(0 if p.startswith('mm/') else 1 if p.startswith('include/linux/') else 2,p)):
        if not p.startswith(('mm/','arch/arm64/','include/linux/')):continue
        for slot,(mode,oid) in sorted(after[p].items()):
            if mode in ('100644','100755'):add(slot+'/'+p,git('cat-file','blob',oid))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
    for p in sorted({'include/linux/memcontrol.h','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
