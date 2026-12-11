#!/usr/bin/env python3
"""R45ag: coordinated swap fullness, memcg swappiness and lazyfree reconciliation."""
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
        if p=='include/linux/swap.h':return t
        if p=='mm/swapfile.c':return t
        if p=='mm/vmscan.c':
            if b'try_to_unmap' in o:return t.replace(b'TTU_BATCH_FLUSH)))',b'TTU_BATCH_FLUSH), sc->target_vma))')
            return t
        if p=='mm/memory.c' and b'vm_swap_full' in o:return t
        if p=='mm/rmap.c' and b'enum ttu_flags flags = (enum ttu_flags)arg' in o:return o.replace(b'enum ttu_flags flags = (enum ttu_flags)arg;',b'struct rmap_private *rp = arg;\n\tenum ttu_flags flags = rp->flags;')
        return m.group()
    b=pat.sub(resolve,b)
    if p=='include/linux/swap.h':
        b=change(b,b'if (si->flags & SWP_FAST)',b'if (si && (si->flags & SWP_FAST))')
        b=change(b,b'#endif /* CONFIG_SWAP */\n\n#ifdef CONFIG_MEMCG\nstatic inline int mem_cgroup_swappiness',b'#endif /* CONFIG_SWAP */\n\n/* Caller holds the page lock; non-swapcache pages use global pressure. */\nstatic inline bool page_swap_full(struct page *page)\n{\n#ifdef CONFIG_SWAP\n\treturn vm_swap_full(PageSwapCache(page) ? page_swap_info(page) : NULL);\n#else\n\treturn false;\n#endif\n}\n\n#if defined(CONFIG_MEMCG) && !defined(CONFIG_MEMCG_FORCE_USE_VM_SWAPPINESS)\nstatic inline int mem_cgroup_swappiness')
        b=change(b,b'return vm_swap_full();',b'return page_swap_full(page);')
    if p=='mm/memcontrol.c':b=change(b,b'if (vm_swap_full())',b'if (page_swap_full(page))')
    if p=='mm/rmap.c':b=change(b,b'@arg: enum ttu_flags will be passed to this argument',b'@arg: pointer to struct rmap_private')
    return b

rules=r"""include/linux/swap.h 1 0 7ba7dccaf0e7e1291b3489c9ece30318cb44fc6f 4c8a2ddfacce4cf23c9e730fd2d4ddc866926aee d18b65c53dbb8b421f5a1499a2791ddc4f594319 7571327d1a4489bdb9fa7aefb39b004d135e3d693a3fb494367fb8f157a2a3f6 747b16a40c29869508a69ca39bd5c104c599d5ad320910a7ba6f4d304e4ff448 c583b3fe917a07c4fe588c08071c289c199e595f3e6e2986a4067b97cbf74490 Move swappiness condition; preserve fast swap policy and fix memcg fallback.
mm/swapfile.c 1 0 58877312cf6b94b74da00b8913bf8db64d56ab26 390db13ebc58f5d1f0a74129af2cc3201776ae5b d2c37365e2d6e429cf0f7cdbb62308f5e76aea93 041fcde9a6133e852ec822dd771fbe1164768991d16191d3a5ba462c318e3e1d b0dfc55fff98628fa7b9cd8c11bccf91616d3445753cb27f6e1e3bd6bbf0c68e 285d6658b553da7dc98f86440149d3d51ed2c5f7ffec34d892d7e5e8396cbec1 Use memcg-aware fullness under locked swapcache.
mm/vmscan.c 2 0 2aec4241b42a9f0b02c8f4124698d6b595c96390 80f82f7bd4cca4331e0edec44a1e660e08cb2e9c 71b1c29948dba30aab0a894ddc7c84eb62acde2b 0fbd95877822aaf01d86e9eef6c2e41391e6a38dcf838cb9395d67685bad028b 6e536224e06b339bf8384e202ce4b24eaa64b37a02ee2270bf0d39bdd01a6200 2e395dc2d129cee86c57384baa116da88d2de017d65ec1b2233543315bb79daa Integrate lazyfree flag and return capture with vendor target VMA; use memcg-aware fullness.
mm/memory.c 5 4 c387430f06c319d52794152b7e100a66a10c9f68 aacbbc70d4e10d6b2be915241d8f295fb667508e 8132787ae4d509d475ed6a77705076ddfee30630 130f99c0f9620cd85c3f9504f39053c3dd2a9ceedb984582ff5974e123e65db6 107076a9883c35b8169297f132c281a87b64db64588b85cbab251eeaa8c30949 a1d7a99a5d17d3e2e0b6dde5be19ec547a79ba9721ea8a409728bb91d9ede841 Resolve locked swap-in fullness test only.
mm/memcontrol.c 5 5 fc10620967c79d7b8fbbcc0f82fd9804b1562f13 b29c8ac4e85a47a0a087b70adc4d4c1c46813946 d06cae2de783acf462162e27f8770ff7bf60f4ad 308f5822cc610c96e9e5a5da961b719bd63e12b67122f31d54717c307bb49647 3d949ef9be1f48e7c8cedda3290ce0b36ddbf24c3e79cb81e86164d674afb697 62a7f25ba1ab718fb0d0a5bc4d8cbefb902939a6b91b4ea4a377512c0f12164c Repair clean-merge signature mismatch; defer lifecycle conflicts.
mm/rmap.c 2 1 b577fbb98d4baf352fa5e51cc536d02356b8392e 0ec9c255495551b94d8448bd237d57f31d0c47ef 79f3bf047f38497bdcdae741c2941370353a3ea7 9be985f94f8e3937be18cdad6bde82f1cf25aa9b2551b2634a6c8cab268671ef e4fd1b85f276517aadc17f1826bba958346fb91bfa33c3dc2c1d2366a35a8a00 abbca0bb5a25378f4fe9901cbe277dcc9ce1d48f5028a6a6fe241d92ec06a235 Preserve huge PMD sharing and use rmap_private callback for lazyfree; defer slab accounting."""

before=index()
assert len(before)==412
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
assert len(out)==6 and len(complete)==3 and blocks==6
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ag.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==409 and remaining_blocks==1484,(len(after),remaining_blocks)
summary=(f'R45ag_staged_files={len(complete)}\nR45ag_partial_files={len(out)-len(complete)}\nR45ag_reviewed_blocks={blocks}\nR45ag_remaining_conflicted_files={len(after)}\nR45ag_remaining_text_blocks={remaining_blocks}\n')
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
