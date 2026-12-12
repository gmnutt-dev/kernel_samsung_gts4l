#!/usr/bin/env python3
"""R45cx: reconcile futex PI and compat with media graph and devnode lifetimes."""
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
choices={p:None for p in ('kernel/futex.c','kernel/futex_compat.c','drivers/media/media-device.c','include/media/media-device.h')}
clean_paths=['drivers/media/media-devnode.c','include/media/media-devnode.h']
delete_paths={'kernel/futex_compat.c'}
def blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def transform(p,b):
    if p in delete_paths:
        assert blob(b)=='4ae3232e7a28a507d5ba316d9603c4275012a7ad'
        return b''
    out=pat.sub(lambda m:m[1] if p=='kernel/futex.c' else m[3],b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='kernel/futex.c':
        assert blob(out)=='e801818056c7e46adef7c73bc1c5552ea7637c76'
        # Keep the vendor PI lifetime and existing upstream fault API.
        # The head is pinned, whereas the tail might have been released.
        once(b'if (PageAnon(page)) {',b'if (PageAnon(page_head)) {')
        once(b'again:\n\t/* Ignore any VERIFY_READ mapping',b'again:\n\tro = 0;\n\t/* Ignore any VERIFY_READ mapping')
        once(b'\tif (err < 0)\n\t\treturn err;\n\telse\n\t\terr = 0;',b'\tif (err != 1)\n\t\treturn err < 0 ? err : -EFAULT;\n\terr = 0;')
        assert b'FAULT_FLAG_WRITE, NULL);' in out
        assert out.count(b'static int wake_futex_pi(')==1 and b'__rt_mutex_futex_unlock(&pi_state->pi_mutex, &wake_q)' in out
        for sig in (b'COMPAT_SYSCALL_DEFINE2(set_robust_list,',b'COMPAT_SYSCALL_DEFINE3(get_robust_list,',b'COMPAT_SYSCALL_DEFINE6(futex,'):
            assert out.count(sig)==1
    if p=='include/media/media-device.h':
        once(b'#include <linux/list.h>\n',b'#include <linux/idr.h>\n#include <linux/list.h>\n')
        once(b'\tstruct media_devnode *devnode;\n',b'\tstruct media_devnode *devnode;\n\tbool initialized;\n\tbool legacy_init;\n')
        once(b'/* media_devnode to media_device */\n#define to_media_device(node) container_of(node, struct media_device, devnode)\n\n',b'/* media_devnode to media_device */\n#define to_media_device(node) ((node)->media_dev)\n\n')
        once(b'#else\nstatic inline int media_device_register(',b'#else\nstatic inline void media_device_init(struct media_device *mdev) {}\nstatic inline void media_device_cleanup(struct media_device *mdev) {}\nstatic inline int media_device_register(')
    if p=='drivers/media/media-device.c':
        once(b'\tWARN_ON(entity->graph_obj.mdev != NULL);\n\tentity->graph_obj.mdev = mdev;',b'\tif (WARN_ON(entity->graph_obj.mdev != NULL))\n\t\treturn -EBUSY;\n\tif (WARN_ON(!mdev->initialized))\n\t\treturn -EINVAL;')
        once(b'\tif (!ida_pre_get(&mdev->entity_internal_idx, GFP_KERNEL))',b'retry:\n\tif (!ida_pre_get(&mdev->entity_internal_idx, GFP_KERNEL))')
        once(b'\t\tspin_unlock(&mdev->lock);\n\t\treturn ret;\n\t}\n\n\tmdev->entity_internal_idx_max',b'\t\tspin_unlock(&mdev->lock);\n\t\tif (ret == -EAGAIN)\n\t\t\tgoto retry;\n\t\treturn ret;\n\t}\n\n\tmdev->entity_internal_idx_max')
        once(b'void media_device_init(struct media_device *mdev)\n{\n',b'void media_device_init(struct media_device *mdev)\n{\n\tif (mdev->initialized)\n\t\treturn;\n\tmdev->id = 0;\n\tmdev->topology_version = 0;\n')
        once(b'\tida_init(&mdev->entity_internal_idx);',b'\tida_init(&mdev->entity_internal_idx);\n\tmdev->initialized = true;')
        once(b'void media_device_cleanup(struct media_device *mdev)\n{\n',b'void media_device_cleanup(struct media_device *mdev)\n{\n\tif (!mdev->initialized)\n\t\treturn;\n\tmdev->initialized = false;\n\tmdev->legacy_init = false;\n')
        start=out.index(b'int __must_check __media_device_register(');end=out.index(b'EXPORT_SYMBOL_GPL(media_device_unregister);',start)+len(b'EXPORT_SYMBOL_GPL(media_device_unregister);')
        out=out[:start]+b'''int __must_check __media_device_register(struct media_device *mdev,
					 struct module *owner)
{
	struct media_devnode *devnode;
	int ret;

	if (WARN_ON(!mdev->dev || !mdev->model[0]))
		return -EINVAL;
	if (WARN_ON(mdev->devnode))
		return -EBUSY;

	/* Legacy vendor drivers register before constructing their graph. */
	if (!mdev->initialized) {
		media_device_init(mdev);
		mdev->legacy_init = true;
	}

	devnode = kzalloc(sizeof(*devnode), GFP_KERNEL);
	if (!devnode) {
		ret = -ENOMEM;
		goto fail;
	}
	mdev->devnode = devnode;
	devnode->fops = &media_device_fops;
	devnode->parent = mdev->dev;
	devnode->release = media_device_release;
	mdev->topology_version = 0;
	ret = media_devnode_register(mdev, devnode, owner);
	if (ret < 0) {
		/* media_devnode_register owns the allocation on failure. */
		mdev->devnode = NULL;
		goto fail;
	}

	ret = device_create_file(&devnode->dev, &dev_attr_model);
	if (ret < 0) {
		media_devnode_unregister_prepare(devnode);
		mdev->devnode = NULL;
		media_devnode_unregister(devnode);
		goto fail;
	}

	dev_dbg(mdev->dev, "Media device registered\\n");
	return 0;

fail:
	if (mdev->legacy_init)
		media_device_cleanup(mdev);
	return ret;
}
EXPORT_SYMBOL_GPL(__media_device_register);

void media_device_unregister(struct media_device *mdev)
{
	struct media_entity *entity, *next;
	struct media_interface *intf, *tmp_intf;
	struct media_devnode *devnode;

	if (!mdev || !mdev->initialized)
		return;
	devnode = mdev->devnode;
	if (!media_devnode_is_registered(devnode))
		return;

	/* Stop opens and drain ioctls before tearing down the graph. */
	media_devnode_unregister_prepare(devnode);
	mutex_lock(&mdev->graph_mutex);
	spin_lock(&mdev->lock);
	list_for_each_entry_safe(entity, next, &mdev->entities, graph_obj.list)
		__media_device_unregister_entity(entity);
	list_for_each_entry_safe(intf, tmp_intf, &mdev->interfaces,
				 graph_obj.list) {
		__media_remove_intf_links(intf);
		media_gobj_destroy(&intf->graph_obj);
		kfree(intf);
	}
	spin_unlock(&mdev->lock);
	mutex_unlock(&mdev->graph_mutex);

	device_remove_file(&devnode->dev, &dev_attr_model);
	mdev->devnode = NULL;
	media_devnode_unregister(devnode);
	if (mdev->legacy_init)
		media_device_cleanup(mdev);
	dev_dbg(mdev->dev, "Media device unregistered\\n");
}
EXPORT_SYMBOL_GPL(media_device_unregister);'''+out[end:]
        assert b'mdev->entity_id' not in out and b'entity->parent' not in out and b'&mdev->devnode' not in out
        assert out.count(b'int __must_check media_device_register_entity(')==1 and out.count(b'void media_device_unregister_entity(')==1
    return out

def clean_transform(p,b):
    def once(a,c):
        nonlocal b
        assert b.count(a)==1,(p,a,b.count(a))
        b=b.replace(a,c)
    if p=='include/media/media-devnode.h':
        once(b'#include <linux/device.h>\n',b'#include <linux/device.h>\n#include <linux/mutex.h>\n')
        once(b'\tstruct media_device *media_dev;\n',b'\tstruct media_device *media_dev;\n\tstruct mutex ioctl_lock;\n')
    else:
        assert p=='drivers/media/media-devnode.c'
        once(b'\tif (!media_devnode_is_registered(devnode))\n\t\treturn -EIO;\n\n\treturn ioctl_func(filp, cmd, arg);',b'\tlong ret;\n\n\tmutex_lock(&devnode->ioctl_lock);\n\tif (!media_devnode_is_registered(devnode))\n\t\tret = -EIO;\n\telse\n\t\tret = ioctl_func(filp, cmd, arg);\n\tmutex_unlock(&devnode->ioctl_lock);\n\treturn ret;')
        # Keep declarations before statements.
        once(b'\tif (!ioctl_func)\n\t\treturn -ENOTTY;\n\n\tlong ret;',b'\tlong ret;\n\n\tif (!ioctl_func)\n\t\treturn -ENOTTY;')
        once(b'\t\tclear_bit(MEDIA_FLAG_REGISTERED, &devnode->flags);\n\t\tpr_err',b'\t\tmedia_devnode_unregister_prepare(devnode);\n\t\tpr_err')
        once(b'\tdevnode->media_dev = mdev;\n',b'\tdevnode->media_dev = mdev;\n\tmutex_init(&devnode->ioctl_lock);\n')
        once(b'\tclear_bit(MEDIA_FLAG_REGISTERED, &devnode->flags);\n\tmutex_unlock(&media_devnode_lock);\n}',b'\tclear_bit(MEDIA_FLAG_REGISTERED, &devnode->flags);\n\tmutex_unlock(&media_devnode_lock);\n\t/* Drain any ioctl which passed the registration check. */\n\tmutex_lock(&devnode->ioctl_lock);\n\tmutex_unlock(&devnode->ioctl_lock);\n}')
    return b

before=index()
assert len(before)==13
assert set(before['kernel/futex_compat.c'])=={'1','3'}
assert before['kernel/futex_compat.c']['3'][1]=='4ae3232e7a28a507d5ba316d9603c4275012a7ad'
assert b'futex_compat.o' not in pathlib.Path('kernel/Makefile').read_bytes()
assert b'obj-$(CONFIG_FUTEX) += futex.o' in pathlib.Path('kernel/Makefile').read_bytes()
rt=pathlib.Path('kernel/locking/rtmutex_common.h').read_bytes()
for name in (b'__rt_mutex_futex_unlock(',b'rt_mutex_start_proxy_lock(',b'rt_mutex_wait_proxy_lock(',b'rt_mutex_cleanup_proxy_lock('):assert name in rt
assert b'bool *unlocked' in pathlib.Path('include/linux/mm.h').read_bytes()
assert b'__media_entity_enum_init(' in pathlib.Path('include/media/media-entity.h').read_bytes()
assert b'media_devnode_register(struct media_device *mdev,' in pathlib.Path('include/media/media-devnode.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='446500d57de4ca96e9183ad4d69aa268c3ffb24282faf4520b502de42f241b9b','R45cx aggregate source/index/output identity mismatch'
assert len(out)==4 and len(complete)==4 and blocks==13 and len(clean_out)==2
for p,b in out.items():
    if p in delete_paths:
        assert p in complete and not b
        subprocess.run(['git','rm','-f','--',p],check=True)
    else:
        pathlib.Path(p).write_bytes(b)
        if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cx.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==9 and remaining_blocks==49,(len(after),remaining_blocks)
summary=(f'R45cx_staged_files={len(complete)}\nR45cx_partial_files={len(out)-len(complete)}\nR45cx_reviewed_blocks={blocks}\nR45cx_clean_duplicate_files={len(clean_out)}\nR45cx_remaining_conflicted_files={len(after)}\nR45cx_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','kernel/futex.c','include/linux/hugetlb.h','include/linux/pagemap.h','mm/page_alloc.c','mm/mempolicy.c','mm/hugetlb.c','mm/vmscan.c','mm/memory-failure.c','mm/memremap.c','drivers/media/v4l2-core/v4l2-device.c','drivers/media/v4l2-core/v4l2-dev.c','drivers/media/v4l2-core/v4l2-subdev.c','include/linux/cgroup.h','include/linux/cgroup-defs.h','include/linux/rcupdate.h','kernel/cgroup/cgroup-internal.h','kernel/cgroup/cgroup-v1.c','kernel/cgroup/Makefile','kernel/locking/rtmutex.c','kernel/locking/rtmutex_common.h','include/linux/rtmutex.h','include/linux/futex.h','include/linux/page_ref.h','mm/swap.c','mm/rmap.c','mm/migrate.c','mm/compaction.c','mm/memory_hotplug.c','include/linux/memremap.h','include/linux/mmzone.h','include/target/target_core_base.h','include/target/target_core_fabric.h','drivers/target/target_core_internal.h','drivers/gpu/drm/msm/msm_gem.c','drivers/gpu/drm/msm/dsi/dsi_manager.c','sound/core/compress_offload.c','sound/soc/soc-compress.c','drivers/leds/Kconfig','drivers/nvme/host/Makefile','drivers/nvme/host/core.c','drivers/nvme/host/scsi.c','drivers/iommu/Makefile','drivers/iommu/Kconfig','firmware/Makefile','kernel/Makefile','arch/arm64/include/asm/dma-mapping.h','arch/arm/include/asm/dma-mapping.h','include/linux/dma-mapping.h','drivers/gpu/drm/msm/dsi/dsi.h','drivers/gpu/drm/msm/dsi/dsi_cfg.c','drivers/gpu/drm/msm/msm_drv.h','drivers/gpu/drm/msm/hdmi/hdmi.h','arch/powerpc/include/asm/exception-64s.h','arch/powerpc/include/asm/ppc-opcode.h','arch/powerpc/mm/hash_utils_64.c','sound/soc/sh/rcar/core.c','sound/soc/sh/rcar/rsnd.h','sound/soc/sh/rcar/src.c','drivers/isdn/Makefile','drivers/staging/rdma/Makefile','drivers/iommu/Makefile','drivers/iommu/Kconfig','drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','drivers/soc/qcom/smem.c','include/linux/soc/qcom/smem.h','include/linux/soc/qcom/smem_state.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
