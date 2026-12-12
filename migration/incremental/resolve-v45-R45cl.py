#!/usr/bin/env python3
"""R45cl: reconcile APIC, Qualcomm PLL, ACPI, perf and scheduler interfaces."""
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
choices={
 'arch/x86/kernel/apic/vector.c':None,
 'drivers/acpi/acpi_lpss.c':None,
 'drivers/clk/qcom/clk-alpha-pll.c':None,
 'drivers/clk/qcom/clk-alpha-pll.h':None,
 'kernel/events/core.c':{5,6},
 'kernel/sched/fair.c':{1,2},
 'net/bluetooth/hci_core.c':{2},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='drivers/acpi/acpi_lpss.c':return t
        if p=='kernel/events/core.c':
            if i==5:return o.replace(b'put_event(file->private_data);',b'perf_event_release_kernel(file->private_data);')
            a=b'\t\tgctx = __perf_event_ctx_lock_double(group_leader, ctx);\n'
            assert o.count(a)==1
            return o.replace(a,a+b'\t\tif (gctx->task == TASK_TOMBSTONE) {\n\t\t\terr = -ESRCH;\n\t\t\tgoto err_locked;\n\t\t}\n')
        if p=='net/bluetooth/hci_core.c':return t.replace(b'kfree_skb(skb);',b'dev_kfree_skb_irq(skb);')
        return o
    out=pat.sub(resolve,b)
    def blob(data):return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    if p=='arch/x86/kernel/apic/vector.c':
        orig=out.replace(b'EXPORT_SYMBOL_GPL(x86_vector_domain);\n',b'').replace(b'EXPORT_SYMBOL_GPL(irqd_cfg);\n',b'')
        assert blob(orig)=='592e260ba05b34a12c8ebc0ed7f6722624fa7339',blob(orig)
        assert out.count(b'EXPORT_SYMBOL_GPL(x86_vector_domain);')==1 and out.count(b'EXPORT_SYMBOL_GPL(irqd_cfg);')==1
    if p.startswith('drivers/clk/qcom/clk-alpha-pll.'):
        expected={'drivers/clk/qcom/clk-alpha-pll.c':'1d9085cff82c8cc764107af33fe00ff397a06158','drivers/clk/qcom/clk-alpha-pll.h':'9644ee46f09734c69d3b4327182dc79564428097'}[p]
        assert blob(out)==expected
        for sym in (b'clk_alpha_pll_ops',b'clk_alpha_pll_postdiv_ops',b'clk_alpha_pll_hwfsm_ops',b'clk_alpha_pll_slew_ops'):assert sym in out
    if p=='drivers/acpi/acpi_lpss.c':
        assert out.count(b'dev_pm_domain_set(&pdev->dev, &acpi_lpss_pm_domain);')==2
        assert out.count(b'dev_pm_domain_set(&pdev->dev, NULL);')==2
        assert b'case BUS_NOTIFY_DRIVER_NOT_BOUND:' in out
    if p=='kernel/events/core.c':
        assert b'event->state = PERF_EVENT_STATE_ACTIVE;\n\tperf_event_release_kernel(file->private_data);' in out
        assert b'gctx = __perf_event_ctx_lock_double(group_leader, ctx);\n\t\tif (gctx->task == TASK_TOMBSTONE)' in out
    if p=='kernel/sched/fair.c':
        start=out.index(b'void remove_entity_load_avg(struct sched_entity *se)\n{');end=out.index(b'\n}\n',start)
        fn=out[start:end]
        assert fn.count(b'sync_entity_load_avg(se);')==1 and b'atomic_long_add(se->avg.load_avg, &cfs_rq->removed_load_avg);' in fn
    if p=='net/bluetooth/hci_core.c':
        assert b'if (bt_cb(skb)->hci.req_flags & HCI_REQ_SKB)\n\t\t\t*req_complete_skb = bt_cb(skb)->hci.req_complete_skb;\n\t\telse\n\t\t\t*req_complete = bt_cb(skb)->hci.req_complete;\n\t\tdev_kfree_skb_irq(skb);' in out
    return out

before=index()
assert len(before)==90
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='368202b8f5a735bef1ee0b6d7742e057a2b185fcf7717f80a9a720368a7b3fd8','R45cl aggregate source/index/output identity mismatch'
assert len(out)==7 and len(complete)==4 and blocks==15 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cl.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==86 and remaining_blocks==284,(len(after),remaining_blocks)
summary=(f'R45cl_staged_files={len(complete)}\nR45cl_partial_files={len(out)-len(complete)}\nR45cl_reviewed_blocks={blocks}\nR45cl_clean_duplicate_files={len(clean_out)}\nR45cl_remaining_conflicted_files={len(after)}\nR45cl_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
