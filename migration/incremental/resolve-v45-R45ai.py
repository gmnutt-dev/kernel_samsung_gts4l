#!/usr/bin/env python3
"""R45ai: reconcile PFN mappings, VMA addressing and independent filesystem/perf conflicts."""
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
        if p=='mm/memory.c':
            if b'insert_pfn(vma, addr, pfn, pgprot)' in o:
                return change(o,b'ret = insert_pfn(vma, addr, pfn, pgprot);',b'ret = insert_pfn(vma, addr, __pfn_to_pfn_t(pfn, PFN_DEV), pgprot);')
            if b'page = pfn_to_page(pfn);' in o:
                return change(t,b'return insert_page(vma, addr, page, vma->vm_page_prot);',b'return insert_page(vma, addr, page, pgprot);')
            if b'pmd_trans_unstable(pmd)' in o:return t
        if p=='include/linux/mm.h' and b'vma_wants_writenotify' in o:
            return change(t,b'int vma_wants_writenotify(struct vm_area_struct *vma);',o.rstrip(b'\n'))
        if p=='mm/internal.h' and b'extern unsigned long vma_address' in o:return t
        if p=='fs/ioctl.c':
            assert not base and b'FS_IOC_CI_LOOKUP' in o and b'FICLONE' in t
            return o+t
        if p=='fs/nfs/read.c':return t
        if p=='kernel/events/ring_buffer.c':return o
        return m.group()
    b=pat.sub(resolve,b)
    if p=='mm/memory.c':
        a=b.index(b'int vm_insert_mixed(')
        e=b.index(b'EXPORT_SYMBOL(vm_insert_mixed);',a)
        b=b[:a]+change(b[a:e],b'pfn_modify_allowed(pfn, pgprot)',b'pfn_modify_allowed(pfn_t_to_pfn(pfn), pgprot)')+b[e:]
    if p=='fs/nfs/read.c':assert b.count(b'static void nfs_readpage_release(struct nfs_page *req)')==1
    if p=='fs/ioctl.c':assert all(b.count(b'case '+cmd+b':')==1 for cmd in (b'FS_IOC_CI_LOOKUP',b'FICLONE',b'FICLONERANGE',b'FIDEDUPERANGE'))
    if p=='kernel/events/ring_buffer.c':assert b.count(b'static void __rb_free_aux(')==1
    return b

rules=r"""mm/memory.c 4 1 c387430f06c319d52794152b7e100a66a10c9f68 aacbbc70d4e10d6b2be915241d8f295fb667508e 8132787ae4d509d475ed6a77705076ddfee30630 85c4e2300dcf5eedb21a6c6490cf2703eae169d1fe769603d42c8f61f2f2fa5f a1d7a99a5d17d3e2e0b6dde5be19ec547a79ba9721ea8a409728bb91d9ede841 7115ec95014c857d02cced667b22962d73deb54c9a23a0bfb245ef8c5a7821e4 Preserve PFN modification permission checks and caller pgprot; use pfn_t conversions and guard devmap PMD before PTE walk; defer splitting protocol.
include/linux/mm.h 4 3 00bad7793788b2fb3342bda26335fc0713f0e909 a08d4829ec4c92229021bb0245da7ce2f2494766 516e149443397dcf712e4e62aca6fb3c78e542b6 3bd9b9748aa2f198a72551ad9a9db0073f362a460e613c55f841e9f379a85531 0daf98999006c8d66744f763cc84556fada5f4c4ff957dbc0caef9b8ab78becd 4076915769ce94f2fe15f1e20109904da1a3d257fa7ed413812ee6bc842921ab Add upstream pte_devmap fallback while preserving two-argument vendor vma_wants_writenotify.
mm/internal.h 2 1 38e24b89e4c400394212941a1789dd75bb902198 a5e34a101bf9bbc468509bc9a7ab01c8259fb3df a38a21ebddb454540fc1dcae83be516ffc7cdf26 ceb02f874a60c2d8507b7c24b5ba24747da1393fdb9d84059da62fec8cdf2099 3056504820af4022d1888f5b31710f3fbd8a9150b98e273b132bbd51033e96f8 16743c826d710901e23b8b496c77e25b5e7ad7024ebe8da780c599c45fedb226 Move vma address calculation into shared header; vendor rmap implementation was removed by clean merge; defer tail references.
fs/ioctl.c 1 0 5d01d2638ca5482cc4edb2144be7ba3fc5f16aa4 9572bc93a625c63813da43d1b10752389bda1190 116a333e9c773c10b76a8030c268284869c2533e 10385df602e2c055f5fad9c4f438aca5291fa67db7e5c375c63ca3c109137d22 9c1ce02271dd4aa31d990b0a20069afff311aacf359f93533cb70b8d5618fbff 99e76a461233a455666841a4b1dc24dba99509e1a1b2385e52d9bc20c44bfa3d Preserve Samsung case-insensitive lookup ioctl and integrate native clone/dedupe dispatch.
fs/nfs/read.c 1 0 0a5e33f33b5c83c73e69f1bab538bbb254175c16 a25985705cd5533fbc2786e26e462e1ee7eca6e5 eb31e23e7defa5a1cdb494aae35b18ccd3a30a0f 8d6f94942053cc287e83b0c90ec06eab83edcb0b6ec5f0cd0363ce675d69ac61 54536e1d6efe05fa951e0fcbd392c5f91ac97a73bc1a787e7ea22b2806bd6057 c1a75dd3e4fae7b028f28d837c10dc9cfb7e6a7dfe689d7e493093a9bf988d80 Keep native read error propagation and remove duplicate release function already defined above.
kernel/events/ring_buffer.c 1 0 adfdc0536117c1f10bf8f0dd8014798011e1f855 ab24d51a5eaf474ba83757a75859d20b11bfecf9 1faad2cfdb9e4572c91431e4b11941266e23a231 82329ee5a6741bf825315ec70494305549706a2ba6048e9a9e615ef757cefb68 c674f9d369ab1088fd44aa4d98ccb8ff56952da4ae48d2d62a242a0916ba06fb 287c2741542152ad80dbc9e8ef70fd6605970ae4f4753143645924b629de99d5 Retain newer atomic-context warning in AUX buffer teardown."""

before=index()
assert len(before)==406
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
assert len(out)==6 and len(complete)==3 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ai.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==403 and remaining_blocks==1471,(len(after),remaining_blocks)
summary=(f'R45ai_staged_files={len(complete)}\nR45ai_partial_files={len(out)-len(complete)}\nR45ai_reviewed_blocks={blocks}\nR45ai_remaining_conflicted_files={len(after)}\nR45ai_remaining_text_blocks={remaining_blocks}\n')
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
