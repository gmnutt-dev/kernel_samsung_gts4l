#!/usr/bin/env python3
"""R45y: reviewed net namespace, interrupt, display and input resolutions."""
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
def transform(b,k):
    def resolve(m):
        o,base,t=m.groups()
        if k=='ours':return o
        if k=='theirs':return t
        if k=='concat':
            assert not base
            return o+t
        if k=='netns':
            assert o.endswith(base)
            return o[:-len(base)]+t
        if k=='arc':return t if b'raw_spin_lock_irqsave' in t else o
        raise ValueError(k)
    return pat.sub(resolve,b)

before=index()
assert len(before)==484
rules=r"""net/netfilter/nf_conntrack_netlink.c	netns	1	89925bd975beeeb5eb0f69fa3e89a89b47a1200ca32ab0f48c1242ef3e4aac95	49c50c098a07270824e51b74da683733cab1215a62cb9d289ea3614432b0c68d	Retain lifetime callbacks and adopt the explicit net namespace argument used by the merged caller.
drivers/crypto/qat/qat_common/adf_common_drv.h	concat	2	bb50697825e630fff03b542e5c6d97f6b9fd7f16a83c92b55d548311b95e6546	6ae74dbe03b865355ad1c469934d2213007670abd58f89b08ddae19ed47b22e0	Keep PF workqueue declarations and add independent PF-to-VF interrupt helpers and stubs.
arch/s390/kernel/ipl.c	theirs	1	c5391829aaea44d87d7f0a81137210f7aee76bad3a8d349ce9485ddb399c797c	1f3412964cbfe3a5a252d4781379470d0c15b3589cbc908d3cc977aa625ce9eb	Clear subchannel state and remove stale fn_pre references from the now-argumentless reset function.
arch/arc/kernel/mcip.c	arc	2	01149d21ecfff2a75565002eba1463236f8824c1d2fe1af8c2b5a5108eb48f93	922c09232cd17e2d601c54981f4f44982e9b27d889ad0f3843cf06a79035e562	Use IPI_IRQ from asm/irq.h; restore missing spinlock acquisition paired with unlock.
drivers/gpu/drm/i915/intel_dsi_panel_vbt.c	theirs	1	e407d1c8c98a2e8ac868c333f4b07d18931a580a86b1e352dfda7035c5c96bc8	754b98f08233edec9e51cf428781b38c900f50c1636c2dd4f799de3012f98ace	Integrate platform and sequence-version guards before Valleyview GPIO register programming.
net/sunrpc/xprtrdma/backchannel.c	ours	2	be28e4ee99cf6123ea62d84bae7f4c1b5fb91a73577b615e62d0e3bda56e9293	7e82a8875b63a638db14d232c0a16b5e377810e1af09d854b753ebbebc3fc571	Keep newer rpcrdma_create_rep helper and avoid restoring incompatible receive buffer manipulation.
drivers/net/wireless/ath/wil6210/netdev.c	ours	1	0f1143d4795dc14ed2f5f5c88ccdd9fa53587f93421344530b6bcc3fd91ea06d	fa79c171da1af19ac11f8079382fb469923246de632c9a292b98d056eca94358	NAPI initialization relocated to wil_if_add; avoid duplicate registration.
arch/ia64/include/asm/barrier.h	theirs	1	1542d511b6f8ae4e54614ba022128230483ccfceea1ce9de8285cff6fca8cf69	9d7faf237d85b82a8669f4d688684c02dd969a40a64dbb57c48bcbf4c17353ff	Use generic smp_store_mb fallback.
drivers/hid/hid-multitouch.c	ours	1	523ae297fef628656eb19acdb5cd3efcb16f0bfb4369fc84cd92f0378e4b3bef	7813b3570741a5b1f54a174a520b9d61691127ce2c17f18c6533e09ea1a626e1	Preserve newer confidence handling with explicit confidence event state."""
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
assert len(out)==9 and blocks==12
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45y.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45y_staged_files={len(out)}\nR45y_reviewed_blocks={blocks}\nR45y_remaining_conflicted_files={len(after)}\nR45y_remaining_text_blocks={remaining_blocks}\n')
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
