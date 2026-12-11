#!/usr/bin/env python3
"""R45ad: reviewed SCSI target UNMAP, allocation, filesystem and Android fence debug resolutions."""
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
    def once(b,x,y):
        assert b.count(x)==1,(x,b.count(x))
        return b.replace(x,y)
    def resolve(m):
        o,base,t=m.groups()
        if k=='theirs':return t
        if k=='target':return once(t,b'(q->limits.max_discard_sectors << 9) /\n\t\t\t\t\t\t\t\tblock_size;',b'\n\t\tq->limits.max_discard_sectors >> (ilog2(block_size) - 9);')
        if k=='regmap':return once(t,b'GFP_KERNEL',b'map->alloc_flags')
        if k=='kernfs':return t.replace(b'kernfs_getlink(dentry, body)',b'kernfs_getlink(inode, body)')
        if k=='ext4':return o.replace(b'mutex_unlock(&inode->i_mutex)',b'inode_unlock(inode)')
        if k=='syncdebug':
            if b'test_bit' in o:return o.replace(b'pt->base.',b'pt->')
            return b'\t\tstruct fence *pt = fence->cbs[i].sync_pt;\n\t\tspin_lock_irqsave(pt->lock, flags);\n\t\tsync_print_pt(s, pt, true);\n\t\tspin_unlock_irqrestore(pt->lock, flags);\n'
        raise ValueError(k)
    out=pat.sub(resolve,b)
    if k=='target':out=out.replace(b'max_unmap_lba_count = \n',b'max_unmap_lba_count =\n')
    if k=='syncdebug':out=once(out,b'sync_print_pt(s, _pt, true);',b'sync_print_pt(s, &_pt->base, true);')
    return out

before=index()
assert len(before)==437
rules=r"""drivers/target/target_core_device.c	target	1	5e1afece7fc7cebe8ad4c1890a26d4ea9760ab76f4e87c79421b14ef7a8588ca	2c5587bab52b2af2157d96efe828534d37910f8f49ec08fc0518036abb5ff2bf	Use explicit block size and discard-zeroes property; preserve overflow-safe sector conversion.
include/target/target_core_backend.h	theirs	1	0c3c57dba58adb25b5449615013a95e1f0911a053c76411d063b60805c49f42c	050ca66aef21d59aa8f933673c77d7bf523684984f8db34e0d7de00c42186563	Match three-argument UNMAP interface.
drivers/target/target_core_file.c	theirs	1	e536d405c3eaa04a0676fb4f0eca460dea96ac8af8dc95a678ab3ce2b5752e3a	225ce0850e6210913002dd374c35aa9586cd2fb1f07e421b184e4980d322e6f0	Pass FILEIO logical block size.
drivers/target/target_core_iblock.c	theirs	1	3ff05ca0acf803e1499fb9fdad8af1acec602b5983d731592ac459d74c0aeb03	e0647470fcc719c293eef3f48a82373c360ace2278cc6af0a00203f5dd9453a8	Pass IBLOCK hardware block size.
drivers/base/regmap/regcache-rbtree.c	regmap	2	a2d9c5e689f7ec3ea7057ad077d66d79751d97eb0d771e6e211256e09fedc3b2	061652f0a9fac8bb42339ab4b243406cb9ba8c250adb406f9b9f2a5cf72d6147	Integrate overflow-safe array allocations while preserving vendor allocation flags.
fs/kernfs/symlink.c	kernfs	2	ade518acfce1fc4b44b24106ad695c0d38cd788063d333cf62becb1f4772ee4e	e27808972ac6c19e63f01ce1594011c83221097771227674d40669ec1f62fb58	Use matching kzalloc and kfree_link; pass existing inode, avoid redeclaration.
fs/ext4/super.c	ext4	2	5e3c9fd1a0f3a5d69608eee2a073caad8208ca76fcb9cd78131b185f5928c23b	70a49caf468c8c7643302b64c81a4c7362cc3762b8d1884cc509346b5c638e09	Preserve truncate error reporting and project-quota mount options; use inode_unlock.
fs/jffs2/xattr.c	theirs	1	483b9628608b62fd76c0b2cad386b684c66ab2670d17e8481ea3e962d3b6dc0d	11c805e0a628d323dc1392823581fc4d8822e17fbd00f915696c00680ab8f157	Match converted xattr list callback and copy prefix/name with checked bounds.
drivers/pwm/pwm-lpc32xx.c	theirs	1	b670b505d5576cca89529579c353e7cffbade22066f8c7631cf10db9cd80479b	167b2796e819f5ae19c5bd0967c8d8de862c3cad58bea0e2e9fcbbed946e6272	Reject out-of-range divisors instead of silently programming wrong frequency.
drivers/staging/android/sync_debug.c	syncdebug	2	a043aa92bb1c2c9f4a20704a989d502da275946b14b2cb6148e3f9aa3e0754dc	283493e9ec8e600c6244bdf3149326bf43ff50e08659191ac4b86601d6479b82	Print generic DMA fences without invalid container cast; preserve signaled-bit check and lock."""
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
assert len(out)==10 and blocks==14
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45ad.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45ad_staged_files={len(out)}\nR45ad_reviewed_blocks={blocks}\nR45ad_remaining_conflicted_files={len(after)}\nR45ad_remaining_text_blocks={remaining_blocks}\n')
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
