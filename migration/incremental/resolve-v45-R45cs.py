#!/usr/bin/env python3
"""R45cs: reconcile perf hotplug, TPM IRQ, socket accounting and ARM syscall generation."""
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
choices={p:None for p in ('kernel/events/core.c','drivers/char/tpm/tpm_tis.c','include/linux/blkdev.h','include/net/sock.h','arch/arm/include/uapi/asm/unistd.h','arch/arm/kernel/calls.S')}
clean_paths=['arch/arm/tools/syscall.tbl']
delete_paths={'arch/arm/kernel/calls.S'}
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if p=='include/linux/blkdev.h':
            if i==1:return b'extern void blk_recalc_rq_segments(struct request *rq);\n'+t
            return t+o[o.index(b'\n/*\n * X-axis'):]
        if p=='include/net/sock.h':
            if i==1:return o[:o.index(b'\nstruct cgroup;')]+b'\n'
            if i==2:return b'struct bpf_local_storage;\n'
            if i==4:return o.replace(b'struct cg_proto\t\t*sk_cgrp;',b'struct mem_cgroup\t*sk_memcg;')
            return t
        if p=='arch/arm/include/uapi/asm/unistd.h':return o
        return t
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='arch/arm/kernel/calls.S':
        assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()=='dfc7cd6851ad4bbd09b11ae94ee6056f691b1fcb'
        assert b'CALL(sys_copy_file_range)' in b
        return b''
    if p=='arch/arm/include/uapi/asm/unistd.h':
        assert out.count(b'#include <asm/unistd-common.h>')==1 and b'#define __NR_copy_file_range' not in out
    if p=='kernel/events/core.c':
        # Preserve the vendor's existing CPU-online retry only for PMUs
        # that retain events through hotplug. Use the new event callback ABI.
        once(b'static void perf_remove_from_context(struct perf_event *event, unsigned long flags)\n{\n\tlockdep_assert_held(&event->ctx->mutex);\n\n\tevent_function_call(event, __perf_remove_from_context, (void *)flags);\n}',b'''static void __ref perf_remove_from_context(struct perf_event *event, unsigned long flags)
{
	struct perf_event_context *ctx = event->ctx;

	lockdep_assert_held(&ctx->mutex);
#ifdef CONFIG_SMP
	if (!ctx->task && event->pmu->events_across_hotplug) {
		struct event_function_struct efs = {
			.event = event,
			.func = __perf_remove_from_context,
			.data = (void *)flags,
		};
		int ret;

		ret = cpu_function_call(event->cpu, event_function, &efs);
		if (ret == -ENXIO && (event->attach_state & PERF_ATTACH_CONTEXT)) {
			/* Vendor policy: retry on the original CPU. */
			ret = cpu_up(event->cpu);
			if (!ret)
				ret = cpu_function_call(event->cpu, event_function, &efs);
			if (ret)
				pr_err("Failed to remove perf event on CPU %d: %d\\n",
				       event->cpu, ret);
		}
		return;
	}
#endif
	event_function_call(event, __perf_remove_from_context, (void *)flags);
}''')
        assert b'perf_retry_remove(' not in out and b'struct remove_event ' not in out
    if p=='drivers/char/tpm/tpm_tis.c':
        # IRQ is managed by the physical parent device, as is tpmm_chip_alloc.
        out=out.replace(b'chip->pdev',b'chip->dev.parent')
        assert out.count(b'devm_request_irq(chip->dev.parent, irq,')==1
        assert out.count(b'devm_free_irq(chip->dev.parent, chip->vendor.irq, chip);')==1
        assert b'tis_int_probe' not in out and b'irq_r' not in out and b'chip->pdev' not in out
    if p=='include/linux/blkdev.h':
        assert b'extern int blk_queue_enter(struct request_queue *q, bool nowait);' in out
        assert b'extern long bdev_direct_access(struct block_device *, struct blk_dax_ctl *);' in out
        assert out.count(b'struct io_latency_state {')==1
    if p=='include/net/sock.h':
        start=out.index(b'#ifdef CONFIG_MEMCG_KMEM\n\t/*\n\t * cgroup specific init/deinit functions.')
        end=out.index(b'#endif\n',start)+len(b'#endif\n')
        out=out[:start]+out[end:]
        start=out.index(b'#if defined(CONFIG_MEMCG_KMEM) && defined(CONFIG_NET)\nextern struct static_key memcg_socket_limit_enabled;')
        end=out.index(b'#endif\n',start)+len(b'#endif\n')
        out=out[:start]+out[end:]
        assert not re.search(rb'\b(?:cg_proto|sk_cgrp|memcg_socket_limit_enabled|mem_cgroup_sockets_init|mem_cgroup_sockets_destroy)\b',out)
        assert out.count(b'struct mem_cgroup\t*sk_memcg;')==1
        assert out.count(b'kuid_t\t\t\tsk_uid;')==1 and b'knox_dns_pid;' in out
    return out

def clean_transform(p,b):
    assert p=='arch/arm/tools/syscall.tbl'
    assert not re.search(rb'(?m)^391\s|\bcopy_file_range\b',b)
    a=b'390\tcommon\tmlock2\t\t\tsys_mlock2\n'
    assert b.count(a)==1
    return b.replace(a,a+b'391\tcommon\tcopy_file_range\t\tsys_copy_file_range\n')

before=index()
assert len(before)==53
assert set(before['arch/arm/kernel/calls.S'])=={'1','3'}
assert before['arch/arm/kernel/calls.S']['3'][1]=='dfc7cd6851ad4bbd09b11ae94ee6056f691b1fcb'
entry=pathlib.Path('arch/arm/kernel/entry-common.S').read_bytes()
assert b'#include <calls-eabi.S>' in entry and b'#include <calls-oabi.S>' in entry and b'"calls.S"' not in entry
assert b'SYSCALL_DEFINE6(copy_file_range,' in pathlib.Path('fs/read_write.c').read_bytes()
assert b'int blk_queue_enter(struct request_queue *q, bool nowait)' in pathlib.Path('block/blk-core.c').read_bytes()
assert b'bdev_direct_access(bdev, dax)' in pathlib.Path('fs/dax.c').read_bytes()
assert b'mem_cgroup_charge_skmem(' in pathlib.Path('include/linux/memcontrol.h').read_bytes()
assert b'#define mem_cgroup_sockets_enabled' in pathlib.Path('include/linux/memcontrol.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='7a22359dc7db75dc03e1d25046c03eff485f02aa844c3995ee78b7814b094acc','R45cs aggregate source/index/output identity mismatch'
assert len(out)==6 and len(complete)==6 and blocks==16 and len(clean_out)==1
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
(report/'resolved-files-R45cs.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==47 and remaining_blocks==168,(len(after),remaining_blocks)
summary=(f'R45cs_staged_files={len(complete)}\nR45cs_partial_files={len(out)-len(complete)}\nR45cs_reviewed_blocks={blocks}\nR45cs_clean_duplicate_files={len(clean_out)}\nR45cs_remaining_conflicted_files={len(after)}\nR45cs_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
