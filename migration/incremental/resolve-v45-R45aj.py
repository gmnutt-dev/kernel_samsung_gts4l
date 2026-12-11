#!/usr/bin/env python3
"""R45aj: reconcile filesystem, memory reporting and block splitting conflicts."""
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
def change(b,a,c):
    assert b.count(a)==1,a
    return b.replace(a,c)
def transform(p,b):
    def resolve(m):
        o,base,t=m.groups()
        if p in ('fs/proc/meminfo.c','fs/fs-writeback.c','block/blk-merge.c'):return o
        if p in ('fs/hugetlbfs/inode.c','fs/efivarfs/file.c'):return t
        if p=='fs/f2fs/xattr.c':
            if b'f2fs_xattr_generic_list' in o:
                assert not t
                return t
            assert o.count(b'if (!handler)')==1
            return o.replace(b'if (!handler)',b'if (!handler || (handler->list && !handler->list(dentry)))')
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='fs/hugetlbfs/inode.c':assert out.count(b'hugetlb_vmdelete_list(struct rb_root *root,')==1
    if p=='fs/f2fs/xattr.c':assert b'f2fs_xattr_generic_list' not in out and out.count(b'handler->list(dentry)')==1
    return out

rules=r"""fs/proc/meminfo.c 1 0 9155a5a0d3b9de6114e32d4108e67d7c038f0e20 83720460c5bc74c51a9caae002495b4d59d8a4c3 df4661abadc40fa406f9b36c3dfd344179e90eb8 195cdba135b5f8af3ac1ed7d9e158c660f91b0b71aeda36ea62bc8044ad3d69b 7dc0745c42dd34be117c2139b67bb77a32b512e213e243487ba8e09f0c09b3bd 4f59de28f3d56baaefece00adc48a373bf2fbc76b4f9744f066d8fd95481915d Retain si_mem_available helper; vendor implementation already uses totalreserve_pages and includes indirectly reclaimable memory.
fs/hugetlbfs/inode.c 1 0 de4bdfac0cec36f7f3e1d5cee94ec4aecef3e311 b4da6e816e82d6cd315b90c4ab45efaea24dd987 e1f465a389d5be1b27f8fd98451312bb94b454b8 a1a98bd833e06d6738f3ab30d8a9444bb4d02a0850d48adfa2dd7c73a5135b90 ff3b7f7a3e958c2cbd568e31660c1aa739e7e9b661aebbfb310d210064bee852 b587ab762cf7861ff32fecfdb1ffc9a25271669fdde8878702b01e4ecc9aafdb Remove duplicate later helper; keep earlier definition with per-VMA end calculation used by remove_inode_hugepages.
fs/f2fs/xattr.c 2 0 862368a32e5354c3d9458f39f933e87d05c3e287 1b8c85a774f6b48bdef13b4036afbc2e96461fb1 10f1e784fa2390148aaa37f527526162be2d724d b6159efd124c1410abef1846a93ce143df359f344abd66ae58feab21d186eaf9 1343613b67e3c5ff90ebb7de4bd954e7f0a1c3a9211a1aff08a61182f884ea05 3bcb5238fe81be4b12e0ff00712c0a3b2e266233f67bda3265134306b4b5b509 Remove obsolete list callback; retain xattr corruption bounds and integrate boolean permission filtering for user and trusted attributes.
fs/fs-writeback.c 1 0 023f6a1f23cd034810aa26acde809cde118841f2 7284c7a51f48cf7fa535471e372082f89e48a313 5c46ed9f3e14087d4fa7bad553eb360b30fb4fd8 221c3e5af50c7fde2a965b20cd42833ef6518612e181fe56fec1d6f574510ad3 69cc92f0815135e6c69a028659e14d68385415788d28c4393c49d29c52fe1894 fcbaa2c979b56bb6cf37286ece52d04adbb51a2fb82d7899ee7aecf615b19f25 Retain rcu_barrier before workqueue flush; wait for callbacks rather than just grace period.
block/blk-merge.c 1 0 e01405a3e8b3f51ce0424a844fadb3304bda5e44 c76432752386125523c3f60450cd8a2d5696e625 261353166dcf33a042ea4466ecae044388dddc98 3520aadc9c50e9eda40274246d6e7447ca2fff32af4df73b507e60d17e3e90f3 ce17f2f70e187289de2dedee9e4699929fb83cb89108e2aad49c2ba0de96805b 1ef2aaf02c2506e635dcd84ebc324b7ae2812e12758c3dfac7c975711afe216f Preserve BIO_MAX_PAGES bound for bounce cloning; clean merged downstream max_sectors split already integrates upstream change.
fs/efivarfs/file.c 1 0 90001da9abfdfe98b01a0eacdb5381425234b126 66842e55c48cdc0efdde1db8f01b564b651ef85d d48e0d261d78da6e1ce2830e65000e37ed4bd292 a4014d95772289724ad10180c0c1f83240b2b43e9c21c5345e5d8ea421ec993a 02acf04751a5749cc9dd485f785180a26ea5975fbbf4f19abb8928a603c80037 21417f40db377145421d3023594f4953388c266101affa1ae78c7f06d978f418 Use inode_lock and inode_unlock wrappers while preserving immutable flag permission and mount write handling."""

before=index()
assert len(before)==403
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1)},p
    b=pathlib.Path(p).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==n and digest(b)==inputhash,p
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==blockhash,p
    b=transform(p,b)
    assert digest(b)==outputhash,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',b))==left,p
    assert len(list(pat.finditer(b)))==left,p
    out[p]=b
    if left==0:complete.add(p)
    blocks+=n-left
    records.append((p,n,left,blockhash,inputhash,outputhash,reason))
assert len(out)==6 and len(complete)==6 and blocks==7
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45aj.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==397 and remaining_blocks==1464,(len(after),remaining_blocks)
summary=(f'R45aj_staged_files={len(complete)}\nR45aj_partial_files={len(out)-len(complete)}\nR45aj_reviewed_blocks={blocks}\nR45aj_remaining_conflicted_files={len(after)}\nR45aj_remaining_text_blocks={remaining_blocks}\n')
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
