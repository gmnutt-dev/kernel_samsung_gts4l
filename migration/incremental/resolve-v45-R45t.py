#!/usr/bin/env python3
"""R45t: reviewed zram, scheduler, tracing and driver resolutions."""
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
def digest(b):
    b=re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)
    return hashlib.sha256(b).hexdigest()
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def transform(b,kind):
    def resolve(m):
        o,a,t=m.groups()
        if kind=='ours':return o
        if kind=='theirs':return t
        if kind=='concat':
            assert not a
            return o+t
        if kind=='dsi':
            assert o.count(b'u64 iova')==1
            return o.replace(b'u64 iova',b'u64 dma_base')
        if kind=='ftrace':
            if b'FTRACE_OPS_FL_RCU' in t:
                assert not a and o.count(b'1 << 16')==1
                return o+t.replace(b'1 << 15',b'1 << 17')
            assert b'FTRACE_REF_MAX_SHIFT' in o
            return o
        if kind=='kvm':
            if b'mmio_needed' in o:return o
            assert not a and b'mmio_exit_kernel' in t
            return o+t
        if kind=='um':
            assert not a and b'TIF_SECCOMP' in t and b'\t\t9' in t
            return o+t.replace(b'\t\t9',b'\t\t10')
        raise ValueError(kind)
    return pat.sub(resolve,b)

before=index()
assert len(before)==538
rules=r"""drivers/block/zram/zram_drv.c	ours	2	8c768e335848230952ce1a41ca9b2f9c8248b8b1969319f334100bf3463037ed	630620f3e094a87e44cca22fcf597e8eaf5bdd662545076aca35bc1803556548	Preserve single queue cleanup and remove device ID only on successful device removal.
kernel/sched/sched.h	ours	1	bffec8f43e588472a52461bb2470af9d0566afa2ca5bbf003156a1d1b86f9389	c701d95131c083b5c629be3ca836844c38e5bd342fb1682f0e6c818f16688cbf	Identical CONFIG_SMP set_task_rq_fair declaration and fallback already immediately follow conflict.
drivers/gpu/drm/msm/dsi/dsi.h	dsi	2	9dcfffc980edf310967367ee9fb7e60a4121e53152293a932f05ab8c7cbbecaf	2b779a85944b55dbb2c8bdd6b76f61617ae6e4c0714fd3e86d3c8bd311c531c6	Keep 64-bit DMA addresses; match previously reconciled manager parameter naming.
include/linux/ftrace.h	ftrace	2	74e9a06055f370f06bfba510eb97d3ca2533c81fd82c556f7b2fac45a97ae392	62a7df0a0a88ccbef35f9da09ce90593b198ddac08ab8bc782ef9e2502bee485	Allocate unused ops flag bit 17 to upstream RCU; retain distinct permanent/direct flags and nine record flag bits.
drivers/net/wireless/ath/wil6210/wil_platform.h	ours	2	e07a19228633fc26bd8947b44b7b3e68ca62493a0ab8c6668cabb7453503e27e	37d94bd03ad957eda4978ab1d757e8c94395d7b9022d762ecda2254a4bb67b43	Retain later general event notifier and radio sleep callback instead of older crash-only interface.
drivers/usb/gadget/function/u_serial.c	concat	2	dcff25c9d914aabaed9f0cb85806a106cd3777557218b59cf689aa3f546fec05	c39a4a8d87b978adadca174b2bbf03a505c58850afffb6552d1b17efabac7d47	Preserve debugfs/workqueue includes and byte counters, add upstream console/thread includes and disconnect call.
arch/arm/kvm/mmio.c	kvm	2	2349a0759fba8a26b88fe8754f1430a212b36337489427f7ee776ae17e9b13f2	3fb215da430d5742f11d04a316188090fea5d2849b0ba0bef619737912df27a3	Keep mmio_needed and existing successful read copy; add native in-kernel MMIO exit statistic.
arch/um/include/asm/thread_info.h	um	1	53b3ffb57453d4126a397303ca00ceb01fc55a41e11ed01c19fa3d630b15985f	1422ca3a99546e85e9145021a76033cb59d8db00086815a044589d4dceb499f9	Preserve vendor MM_RELEASED flag bit 9 and assign independent SECCOMP flag to unused bit 10.
arch/x86/kernel/cpu/microcode/core.c	theirs	1	c3dd436f1027a16d55eaa809de03794975b88a8d34a8fcfd8439d39ccef3ddd6	c099c02a9239c373f9ef01ddac5ff26a75e7ed5bebfdaf88c16ab19463dcaadf	Use the same CPUID vendor/family helpers as BSP and early reload; retain upstream CPUID guard.
fs/ext4/namei.c	ours	1	2bbcefe9bed9412fe49b1f629f8efa7cbb9e6e1b03add92f689806d2ce89f51d	982e89043bc67a18a5f4e28bab9308fee0bf669af036c4cfbb942e5197f1ce22	Preserve newer EXDEV behavior on encryption context mismatch and project inheritance check.
arch/powerpc/platforms/pseries/ras.c	ours	1	ddf3e77ae3fe9c6b54423f87bf004b796dbfa46dcd844fb79736fdd09055c5f2	9c3b4c1177eab4b4295e8c42c9fe6586eac49c5ef967d9c6248fb7534fcc6d6b	Retain newer vendor decision not to power off solely for UPS transition.
drivers/infiniband/ulp/ipoib/ipoib_ib.c	ours	1	eba6345712d3a668d9aaf878287edbe9de187f06a67694de5484ab0f6ba83f39	ff7ef280f8a1efed97e4a7ff84a5c6a69a7279ce881dbba822f4bf4cacab202d	Keep later pseudo-header handling and do not reintroduce skb truesize overwrite."""
out={}
records=[]
blocks=0
for line in rules.splitlines():
    path,kind,n,expected,result,reason=line.split('\t',5)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==int(n),path
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==expected,path
    b=transform(b,kind)
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    blocks+=len(ms)
    records.append((path,kind,n,expected,result,reason))
assert len(out)==12 and blocks==18
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45t.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45t_staged_files={len(out)}\nR45t_reviewed_blocks={blocks}\nR45t_remaining_conflicted_files={len(after)}\nR45t_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
