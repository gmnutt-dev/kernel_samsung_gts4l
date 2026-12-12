#!/usr/bin/env python3
"""R45cn: reconcile proc memory reporting, xattr, Geneve and i.MX runtime PM."""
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
choices={p:None for p in ('fs/xattr.c','drivers/net/geneve.c','drivers/i2c/busses/i2c-imx.c','net/ipv4/Makefile','fs/proc/task_mmu.c')}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if p=='fs/xattr.c':return t
        if p=='net/ipv4/Makefile':return o
        if p=='drivers/net/geneve.c':
            if i==1:return t.replace(b'prio, ttl,',b'prio, ttl, 0,')
            if i==2:return t
            if i==3:return o.replace(b'htons(dst_port), true);',b'htons(dst_port), true,\n\t\t\t       GENEVE_F_UDP_ZERO_CSUM6_RX);').replace(b'geneve_change_mtu(dev, IP_MAX_MTU)',b'__geneve_change_mtu(dev, IP_MAX_MTU, false)')
            return o
        if p=='drivers/i2c/busses/i2c-imx.c':
            if i==1:return o+t.replace(b'goto rpm_disable;',b'goto clk_free_irq;')
            if i==2:return o
            if i==3:return o+t.replace(b'rpm_disable:\n',b'')
            if i==4:return o+t.replace(b'if (ret < 0)\n\t\treturn ret;',b'if (ret < 0) {\n\t\tpm_runtime_put_noidle(&pdev->dev);\n\t\treturn ret;\n\t}')
            return o+t
        if p=='fs/proc/task_mmu.c':
            if i==1:return o+t
            if i in (2,3):return t
            if i==8:return t.replace(b'\tmemset(&mss, 0, sizeof mss);\n\n',b'').replace(b'#ifdef CONFIG_SHMEM\n',b'#ifdef CONFIG_SHMEM\n\tmss->check_shmem_swap = false;\n').replace(b'mss.swap = shmem_swapped;',b'mss->swap += shmem_swapped;').replace(b'mss.check_shmem_swap',b'mss->check_shmem_swap')
            if i==9:return o.replace(b'if (pmd_trans_huge_lock(pmd, vma, &ptl) == 1) {',b'ptl = pmd_trans_huge_lock(pmd, vma);\n\tif (ptl) {')
            return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='fs/xattr.c':
        fn=out[out.index(b'generic_listxattr(struct dentry *dentry,'):out.index(b'/*\n * Find the handler',out.index(b'generic_listxattr(struct dentry *dentry,'))]
        assert fn.count(b'handler->list(dentry)')==2 and b'handler->list(handler,' not in fn
    if p=='net/ipv4/Makefile':
        assert out.count(b'obj-$(CONFIG_MEMCG_KMEM) += tcp_memcontrol.o')==1
        assert out.count(b'obj-$(CONFIG_NET_SOCK_MSG) += tcp_bpf.o')==1
    if p=='drivers/net/geneve.c':
        assert b'!udp_csum' not in out and out.count(b'!!(flags & GENEVE_F_UDP_ZERO_CSUM6_TX)')==1
        assert out.count(b'static int geneve_change_mtu(')==1
        assert b'prio, ttl, 0,\n\t\t\t     sport, geneve->dst_port,' in out
        assert b'htons(dst_port), true,\n\t\t\t       GENEVE_F_UDP_ZERO_CSUM6_RX);' in out
        assert b'err = __geneve_change_mtu(dev, IP_MAX_MTU, false);' in out
        assert b'geneve_dellink(dev, &list_kill);\n\tunregister_netdevice_many(&list_kill);' in out
    if p=='drivers/i2c/busses/i2c-imx.c':
        # get_sync takes a usage reference even when resume fails.
        once(b'result = pm_runtime_get_sync(i2c_imx->adapter.dev.parent);\n\tif (result < 0)\n\t\tgoto out;',b'result = pm_runtime_get_sync(i2c_imx->adapter.dev.parent);\n\tif (result < 0) {\n\t\tpm_runtime_put_noidle(i2c_imx->adapter.dev.parent);\n\t\tgoto out;\n\t}')
        assert out.count(b'platform_set_drvdata(pdev, i2c_imx);')==1
        assert out.count(b'goto clk_free_irq;')==2
        assert b'clk_free_irq:\n\tfree_irq(irq, i2c_imx);\n\tpm_runtime_put_noidle(&pdev->dev);' in out
        assert b'if (irq >= 0)\n\t\tfree_irq(irq, i2c_imx);\n\n\tclk_disable_unprepare(i2c_imx->clk);' in out
        assert b'goto rpm_disable;' not in out
    if p=='fs/proc/task_mmu.c':
        once(b'\tunsigned long anon, file;\n',b'')
        once(b'\t*resident = get_mm_counter(mm, MM_FILEPAGES) +\n\t\t\tget_mm_counter(mm, MM_ANONPAGES);',b'\t*resident = get_mm_rss(mm);')
        # The rollup structure accumulates all VMAs; only add the current
        # VMA's PSS to the locked total, never the previous VMA totals.
        once(b'\tbool last_vma;\n',b'\tbool last_vma;\n\tu64 pss_before;\n')
        once(b'\t/* mmap_sem is held in m_start */\n\twalk_page_vma(vma, &smaps_walk);\n\tif (vma->vm_flags & VM_LOCKED)\n\t\tmss->pss_locked += mss->pss;',b'\t/* mmap_sem is held in m_start */\n\tpss_before = mss->pss;\n\twalk_page_vma(vma, &smaps_walk);\n\tif (vma->vm_flags & VM_LOCKED)\n\t\tmss->pss_locked += mss->pss - pss_before;')
        assert out.count(b'anon = get_mm_counter(mm, MM_ANONPAGES);')==1
        assert b'shmem << (PAGE_SHIFT-10),' in out and b'mm->data_vm << (PAGE_SHIFT-10),' in out
        assert b'mss->swap += shmem_swapped;' in out and b'mss->check_shmem_swap = false;' in out
        assert b'pmd_trans_huge_lock(pmd, vma, &ptl)' not in out
        assert out.count(b'static int is_stack(')==1 and out.count(b'static void show_vma_header_prefix(')==1
    return out

before=index()
assert len(before)==81
assert b'bool (*list)(struct dentry *dentry);' in pathlib.Path('include/linux/xattr.h').read_bytes()
assert b'__u8 prio, __u8 ttl, __be32 label,' in pathlib.Path('include/net/udp_tunnel.h').read_bytes()
assert b'MM_SHMEMPAGES,' in pathlib.Path('include/linux/mm_types.h').read_bytes()
assert b'unsigned long data_vm;' in pathlib.Path('include/linux/mm_types.h').read_bytes()
assert re.search(rb'spinlock_t \*pmd_trans_huge_lock\(pmd_t \*pmd,\s*struct vm_area_struct \*vma\)',pathlib.Path('include/linux/huge_mm.h').read_bytes())
assert b'shmem_swap_usage(' in pathlib.Path('include/linux/shmem_fs.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='f256010549132b2ea2d597a0a50ca4809c2bb9a95e0cc8044036d6d2f3aa2b68','R45cn aggregate source/index/output identity mismatch'
assert len(out)==5 and len(complete)==5 and blocks==22 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cn.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==76 and remaining_blocks==248,(len(after),remaining_blocks)
summary=(f'R45cn_staged_files={len(complete)}\nR45cn_partial_files={len(out)-len(complete)}\nR45cn_reviewed_blocks={blocks}\nR45cn_clean_duplicate_files={len(clean_out)}\nR45cn_remaining_conflicted_files={len(after)}\nR45cn_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
