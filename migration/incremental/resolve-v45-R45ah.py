#!/usr/bin/env python3
"""R45ah: reconcile THP migration, mempolicy retry and PMD remap."""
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
        if p=='mm/mempolicy.c':
            if b'int nid;' in o:return change(o,b'int nid;',b'int nid, ret;')
            if b'mapped_pte = pte =' in o:return b'retry:\n'+o
            if b'MPOL_MF_MOVE' in o:return o
        if p=='mm/migrate.c':return change(o,b'page_remove_rmap(page);',b'page_remove_rmap(page, true);')
        if p=='mm/mremap.c':return t
        raise AssertionError(p)
    b=pat.sub(resolve,b)
    if p=='mm/mempolicy.c':
        b=change(b,b'pte_unmap_unlock(pte, ptl);\n\t\t\tlock_page(page);',b'pte_unmap_unlock(mapped_pte, ptl);\n\t\t\tlock_page(page);')
        b=change(b,b'\t\t\t\tpte = pte_offset_map_lock(walk->mm, pmd,',b'\t\t\t\tmapped_pte = pte = pte_offset_map_lock(walk->mm, pmd,')
    if p=='mm/mremap.c':
        b=change(b,b'\t\t\t\tif (moved) {\n\t\t\t\t\tneed_flush = true;\n\t\t\t\t\tcontinue;\n\t\t\t\t}',b'\t\t\t\tif (moved)\n\t\t\t\t\tcontinue;')
        assert b'need_flush' not in b and b'if (err > 0)' not in b
    return b

rules=r"""mm/mempolicy.c 3 0 87a177917cb2e60a13b09e6a53836ccd9f9275bf 374360758f782d455d836706b5b699cec8a5c834 9a3f6b90e6283b24bff091213768612b04b6d928 16afac667b719881bd78d07a6467cb6df604b212e943950a849d3a222ab5036f 064904a0e61596f6b9919e8957f3e0d62e336d1a896dec71358581c50f6ea782 1ccdff566f490ded0e9b294fe0d2d44740450eec79a3857908b502a517157415 Integrate upstream THP split retry and return variable; maintain vendor mapped PTE lifetime and migration guards.
mm/migrate.c 1 0 7890d0bb5e23c3db75cc682878a2c5ec89b0e513 1ab5640f47460620be2110bc27b1d46d659f14c2 3ad0fea5c4387c5b6ff1d8fb513b73488b9180f2 daf714414efd1079636c2eabd2eaedd2116df932e949667e06b1d7de9d0fef92 949d52fdad3d5e1f8b965d89b3c47ab400b7ad4848e30a4c5dcdf99d773dc979 a7c9386713621957c46d5daebb68da28d8bfd9c400bbb8174c781eda93a4cda5 Use compound-aware reverse mapping removal and preserve vendor page owner migration reason.
mm/mremap.c 1 0 c25bc6268e46506dba0320d15bb5c2e7d3e079f3 813bd1a49d1aebcf44746d8ec75d95fc03ea9f89 8eeba02fc99137b5a47996750159de8a455e2c4d 6d1c83dd1acbbb7042f89896930a815096cd8ed3a448e26cb7b3e910c5c4c4f6 550337088083c02f7a10be4223345fc8912a849f8bbcd8d4ccf3831aae33f504 11dcf7f143bea7fefd6a31f3237a80a7f7812a3facaabffb47b4a519ae106b4a Use bool PMD move and upstream split fallback; retain per-move TLB flushing under page table locks."""

before=index()
assert len(before)==409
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
assert len(out)==3 and len(complete)==3 and blocks==5
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ah.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==406 and remaining_blocks==1479,(len(after),remaining_blocks)
summary=(f'R45ah_staged_files={len(complete)}\nR45ah_partial_files={len(out)-len(complete)}\nR45ah_reviewed_blocks={blocks}\nR45ah_remaining_conflicted_files={len(after)}\nR45ah_remaining_text_blocks={remaining_blocks}\n')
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
