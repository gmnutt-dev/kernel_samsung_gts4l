#!/usr/bin/env python3
"""R45cy: reconcile newer cgroup lifecycle and SCSI target transport with merged interfaces."""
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
choices={p:None for p in ('kernel/cgroup/cgroup.c','drivers/target/target_core_transport.c')}
clean_paths=[]
delete_paths=set()
def blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def transform(p,b):
    out=pat.sub(lambda m:m[1],b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='kernel/cgroup/cgroup.c':
        # Upstream left an obsolete local helper in the renamed cgroup file;
        # the newer split implementation already defines it in its header.
        once(b'#include <linux/delay.h>\n',b'')
        once(b'static int notify_on_release(const struct cgroup *cgrp)\n{\n\treturn test_bit(CGRP_NOTIFY_ON_RELEASE, &cgrp->flags);\n}\n\n',b'')
        assert blob(out)=='de5a875c3f16a1af9d258a9717434ab6847453d7'
        assert b'cgroup1_mount(&cgroup_fs_type' in out and b'cgroup1_base_files' in out
    else:
        assert p=='drivers/target/target_core_transport.c'
        assert blob(out)=='13753d1afde97afd7c7c3c18e1f19ead72289182'
        # Keep vendor ACL and command refcount lifetimes. Preserve clean
        # upstream CPU-affinity scheduling and removal of the unused
        # request-stop mechanism, matching the merged se_cmd header.
        once(b'\tcmd->scsi_status = scsi_status;\n\n\n\tspin_lock_irqsave',b'\tcmd->scsi_status = scsi_status;\n\n\tspin_lock_irqsave')
        # Reconstruct the exact vendor blob as an independent check that
        # all other clean changes are the reviewed differences.
        v=out.replace(b'\t/*\n\t * Check for case where an explicit ABORT_TASK has been received',b'\t/*\n\t * See if we are waiting to complete for an exception condition.\n\t */\n\tif (cmd->transport_state & CMD_T_REQUEST_STOP) {\n\t\tspin_unlock_irqrestore(&cmd->t_state_lock, flags);\n\t\tcomplete(&cmd->task_stop_comp);\n\t\treturn;\n\t}\n\n\t/*\n\t * Check for case where an explicit ABORT_TASK has been received',1)
        v=v.replace(b'\tif (cmd->se_cmd_flags & SCF_USE_CPUID)\n\t\tqueue_work_on(cmd->cpuid, target_completion_wq, &cmd->work);\n\telse\n\t\tqueue_work(target_completion_wq, &cmd->work);',b'\tqueue_work(target_completion_wq, &cmd->work);',1)
        v=v.replace(b'\tinit_completion(&cmd->cmd_wait_comp);\n\tspin_lock_init',b'\tinit_completion(&cmd->cmd_wait_comp);\n\tinit_completion(&cmd->task_stop_comp);\n\tspin_lock_init',1)
        v=v.replace(b' * May only be used from process context.',b' * Many only be used from process context only',1)
        v=v.replace(b'\tdata_length, data_dir, task_attr, sense);\n\n\tif (flags & TARGET_SCF_USE_CPUID)\n\t\tse_cmd->se_cmd_flags |= SCF_USE_CPUID;\n\telse\n\t\tse_cmd->cpuid = WORK_CPU_UNBOUND;\n\n',b'\tdata_length, data_dir, task_attr, sense);\n',1)
        v=v.replace(b'gfp_t gfp, u64 tag, int flags)',b'gfp_t gfp, unsigned int tag, int flags)',1)
        v=v.replace(b'/*\n * Handle SAM-esque emulation for generic transport request failures.',b'''/*
 * If the cmd is active, request it to be stopped and sleep until it
 * has completed.
 */
bool target_stop_cmd(struct se_cmd *cmd, unsigned long *flags)
	__releases(&cmd->t_state_lock)
	__acquires(&cmd->t_state_lock)
{
	bool was_active = false;

	if (cmd->transport_state & CMD_T_BUSY) {
		cmd->transport_state |= CMD_T_REQUEST_STOP;
		spin_unlock_irqrestore(&cmd->t_state_lock, *flags);

		pr_debug("cmd %p waiting to complete\\n", cmd);
		wait_for_completion(&cmd->task_stop_comp);
		pr_debug("cmd %p stopped successfully\\n", cmd);

		spin_lock_irqsave(&cmd->t_state_lock, *flags);
		cmd->transport_state &= ~CMD_T_REQUEST_STOP;
		cmd->transport_state &= ~CMD_T_BUSY;
		was_active = true;
	}

	return was_active;
}

/*
 * Handle SAM-esque emulation for generic transport request failures.''',1)
        v=v.replace(b'\tlockdep_assert_held(&cmd->t_state_lock);\n\tWARN_ON_ONCE(!irqs_disabled());',b'\tlockdep_assert_held(&cmd->t_state_lock);',1)
        v=v.replace(b'\tcmd->scsi_status = scsi_status;\n\n\tspin_lock_irqsave',b'\tcmd->scsi_status = scsi_status;\n\n\n\tspin_lock_irqsave',1)
        assert blob(v)=='3902f2729350876058753da9ac59dc9a7a6b0b5d',blob(v)
        assert b'int transport_cmd_finish_abort(' in out and b'int target_put_sess_cmd(' in out
        assert not re.search(rb'\b(?:CMD_T_REQUEST_STOP|task_stop_comp|target_stop_cmd)\b',out)
    return out

before=index()
assert len(before)==9
assert b'static inline bool notify_on_release(' in pathlib.Path('kernel/cgroup/cgroup-internal.h').read_bytes()
assert b'struct cftype cgroup1_base_files[]' in pathlib.Path('kernel/cgroup/cgroup-v1.c').read_bytes()
base=pathlib.Path('include/target/target_core_base.h').read_bytes()
assert b'SCF_USE_CPUID' in base and b'TARGET_SCF_USE_CPUID' in base and b'int\t\t\tcpuid;' in base
assert b'CMD_T_REQUEST_STOP' not in base and b'task_stop_comp' not in base
assert b'int\ttransport_cmd_finish_abort(struct se_cmd *, int);' in pathlib.Path('drivers/target/target_core_internal.h').read_bytes()
assert b'int\ttarget_put_sess_cmd(struct se_cmd *);' in pathlib.Path('include/target/target_core_fabric.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='64b73726fa367d5a690981384cc3e6c1dd9f2d4fe584209a35fd3999c7f78df9','R45cy aggregate source/index/output identity mismatch'
assert len(out)==2 and len(complete)==2 and blocks==22 and len(clean_out)==0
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
(report/'resolved-files-R45cy.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==7 and remaining_blocks==27,(len(after),remaining_blocks)
summary=(f'R45cy_staged_files={len(complete)}\nR45cy_partial_files={len(out)-len(complete)}\nR45cy_reviewed_blocks={blocks}\nR45cy_clean_duplicate_files={len(clean_out)}\nR45cy_remaining_conflicted_files={len(after)}\nR45cy_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm_types.h','include/linux/page-flags-layout.h','include/linux/mm_inline.h','include/linux/migrate.h','include/linux/mmzone.h','include/linux/huge_mm.h','include/linux/hugetlb.h','include/linux/swapops.h','include/linux/page_ref.h','include/linux/pfn_t.h','include/linux/memory_hotplug.h','include/linux/memremap.h','mm/page_alloc.c','mm/swap.c','mm/rmap.c','mm/migrate.c','mm/memory_hotplug.c','mm/hugetlb.c','mm/mempolicy.c','arch/arm64/mm/mmu.c','arch/arm64/mm/gup.c','arch/arm64/include/asm/pgtable.h','arch/arm64/include/asm/pgtable-hwdef.h','kernel/memremap.c','kernel/futex.c','mm/memcontrol.c','drivers/target/target_core_tmr.c','drivers/target/target_core_sbc.c','drivers/target/target_core_device.c','kernel/futex.c','include/linux/hugetlb.h','include/linux/pagemap.h','mm/page_alloc.c','mm/mempolicy.c','mm/hugetlb.c','mm/vmscan.c','mm/memory-failure.c','mm/memremap.c','drivers/media/v4l2-core/v4l2-device.c','drivers/media/v4l2-core/v4l2-dev.c','drivers/media/v4l2-core/v4l2-subdev.c','include/linux/cgroup.h','include/linux/cgroup-defs.h','include/linux/rcupdate.h','kernel/cgroup/cgroup-internal.h','kernel/cgroup/cgroup-v1.c','kernel/cgroup/Makefile','kernel/locking/rtmutex.c','kernel/locking/rtmutex_common.h','include/linux/rtmutex.h','include/linux/futex.h','include/linux/page_ref.h','mm/swap.c','mm/rmap.c','mm/migrate.c','mm/compaction.c','mm/memory_hotplug.c','include/linux/memremap.h','include/linux/mmzone.h','include/target/target_core_base.h','include/target/target_core_fabric.h','drivers/target/target_core_internal.h','drivers/gpu/drm/msm/msm_gem.c','drivers/gpu/drm/msm/dsi/dsi_manager.c','sound/core/compress_offload.c','sound/soc/soc-compress.c','drivers/leds/Kconfig','drivers/nvme/host/Makefile','drivers/nvme/host/core.c','drivers/nvme/host/scsi.c','drivers/iommu/Makefile','drivers/iommu/Kconfig','firmware/Makefile','kernel/Makefile','arch/arm64/include/asm/dma-mapping.h','arch/arm/include/asm/dma-mapping.h','include/linux/dma-mapping.h','drivers/gpu/drm/msm/dsi/dsi.h','drivers/gpu/drm/msm/dsi/dsi_cfg.c','drivers/gpu/drm/msm/msm_drv.h','drivers/gpu/drm/msm/hdmi/hdmi.h','arch/powerpc/include/asm/exception-64s.h','arch/powerpc/include/asm/ppc-opcode.h','arch/powerpc/mm/hash_utils_64.c','sound/soc/sh/rcar/core.c','sound/soc/sh/rcar/rsnd.h','sound/soc/sh/rcar/src.c','drivers/isdn/Makefile','drivers/staging/rdma/Makefile','drivers/iommu/Makefile','drivers/iommu/Kconfig','drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','drivers/soc/qcom/smem.c','include/linux/soc/qcom/smem.h','include/linux/soc/qcom/smem_state.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
