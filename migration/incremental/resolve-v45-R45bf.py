#!/usr/bin/env python3
"""R45bf: reconcile block queue timeouts, AMDGPU and UAPI export policy."""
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
        if p=='block/blk-mq.c':
            if b'percpu_ref_tryget' in o:
                assert b'blk_queue_enter(q, true)' in t
                return o
            assert b'cpumask_set_cpu(i, hctx->tags->cpumask)' in o and not t
            return t
        if p=='drivers/gpu/drm/amd/amdgpu/gfx_v7_0.c':
            assert b'sync_seq[ring->idx]' in o and b'sync_seq;' in t
            return o
        if p=='drivers/gpu/drm/amd/amdgpu/amdgpu_connectors.c':
            assert b'amdgpu_atombios_dp_get_dpcd(amdgpu_connector)' in o and b'if (!amdgpu_display_hpd_sense' in t
            return o
        if p=='drivers/gpu/drm/amd/amdgpu/atombios_dp.c':
            assert b'for (i = 0; i < ARRAY_SIZE(link_rates)' in o and b'for (lane_num = 1;' in t
            return o
        if p in ('include/uapi/drm/Kbuild','include/uapi/linux/Kbuild'):
            assert b'no-export-headers' in o and b'header-y' in t
            return o
        if p=='drivers/staging/android/TODO':
            assert b'vsoc.c' in o and b'sync framework:' in t
            return o+t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='block/blk-mq.c':
        s=out[out.index(b'static void blk_mq_timeout_work('):];s=s[:s.index(b'\n}\n')]
        assert s.count(b'percpu_ref_tryget(&q->q_usage_counter)')==1 and b'blk_queue_exit(q);' in s
        s=out[out.index(b'static void blk_mq_map_swqueue('):];s=s[:s.index(b'\n}\n')]
        assert s.count(b'cpumask_copy(hctx->tags->cpumask, hctx->cpumask);')==1 and s.count(b'queue_for_each_ctx(q, ctx, i)')==1
    if p=='drivers/gpu/drm/amd/amdgpu/gfx_v7_0.c':assert out.count(b'ring->fence_drv.sync_seq[ring->idx]')==1
    if p=='drivers/gpu/drm/amd/amdgpu/amdgpu_connectors.c':
        s=out[out.index(b'static void amdgpu_connector_hotplug('):] if b'static void amdgpu_connector_hotplug(' in out else out[:out.index(b'static void amdgpu_connector_property_change_mode(')]
        assert b'if (amdgpu_atombios_dp_get_dpcd(amdgpu_connector))' in s and b'saved_dpms' not in s
    if p.startswith('include/uapi/'):
        assert b'header-y +=' not in out
    return out

rules=r"""block/blk-mq.c 2 0 100644 6d6f8feb48c08ab875e67c496193a743709b0621 18d0a0270470abb5a53d20e08bf211da7b46d627 56c0a726b619374ec9f8cf4b60649a14919f0625 722076e7c07fc9aa6eb9c08d5875ac1a017f6329b413baa3eb76e67b0e6a7130 6e702114375426466db93564ae6d2e2c220b9e1fed80a960f83cb5ebc4d96421 74d4ba4a3edf5eb2b08fecabcf601a1f30a9e731bfb39c319b4f8d1962fb41a5 Preserve vendor timeout queue reference during freeze; remove redundant CPU mapping already copied from hctx.
drivers/gpu/drm/amd/amdgpu/gfx_v7_0.c 1 0 100644 72793f93e2fcc9989e5f936ec1d43ba0593ac69e 74750a28a7cbbeef4418135cd49ca58178582c46 06602df707f86375d8db781db550d6db160e06e0 e977a8f21e177034e0089880fdf11741b582ae04e5375887bf472a34b94af3b3 4bbee788bde25663e72575b678f47fe7b2f813c538f1a6162025a12406e0e758 0585a99fe861fa72e49341c5397a4c7f73bd6a7a77d96f17986c7e981e4f5a03 Retain vendor per-ring fence sequence array matching fence driver structure.
drivers/gpu/drm/amd/amdgpu/amdgpu_connectors.c 1 0 100644 89c3dd62ba21ecd116b8490ed105573cecd86a82 0a72780b0847808ff6d24528c2933dc217f94e6c 119cdc2c43e7cef7fadf72736100cfcef1e200cd 3f023927e6ce0695dab01db65ecf51d6f9b21436c8ba11085b26a9479e131824 06cca1df3ac4181b387c76babc8f2874baf9fc51655142422d4ba74232a1ac67 047fcfb816f35cdef7cdf9a2ea8ce14a68d059170a58f96bf997fd32481262f9 Preserve vendor hotplug gating and corrected DPCD return convention; avoid restoring obsolete saved DPMS logic.
drivers/gpu/drm/amd/amdgpu/atombios_dp.c 1 0 100644 92b6acadfc5270188b958049e4a468ead9f21ddc 7f85c2c1d68156a4d91bd4b18332df6f1886fb7c bf731e9f643e9ecddd367034179fae6a40d294ce c37a9da32d66c8ff3f4b19083e1b6a7b999a88cc766703222455a13dee1aa763 fa965a9a6451a675405464e54efbd1ac08c4db3f38e67dab9f8d5648c85dcf93 11776eee4ef2baa70368422becd14f5c423bd04a02fb12d0f9aa22cc40d2e955 Preserve vendor link-rate-first selection policy and Nutmeg special case.
include/uapi/drm/Kbuild 1 0 100644 38d437096c358c884a403e4f3f5be5fb86f21d3b bafc163da5b8f599ab791ea40a00cc07c5ff7979 9355dd8eff3ba39401dfe37e7fbf7737f0397f11 4443c029680235b2eacb6cb09da8a0df0d018b8dd784ca2e0afe6d351038bfce a218ec9b90e9f533114725fa95e9357148ef13958d376ec98b9e060432d03f17 3bfe1ba50939a1d5bd72048b68996c8ad235b4712c7529bf6c0da44b93b35ff5 Retain vendor automatic header export exclusions instead of obsolete explicit header list.
include/uapi/linux/Kbuild 1 0 100644 c2e5d6cb34e36ba2e409985c7d66c70347dbebc7 5d86acfa0bfd664bcbf1571652aa3866f0fa2cca ebd10e6245984fb5c38b6ee13c3861b8e78ed040 ed3e42e82bedf9204413aa0f004ae2da7d5e7effc89455a58810df99eaa01af9 40605dfb00e445f69f0f42f90654006c122c49a76fc0b08f5a63785cfc69f662 9b2c0e887cbfadfb29365b716dde7325eb7f3e929f6c7cdb4c5a5290f192ace4 Retain vendor automatic export exclusions and vservices conditional include.
drivers/staging/android/TODO 1 0 100644 8f3ac37bfe12e71cb9b0f2e936664ffe7ba20737 2188bc395a48ca1f3affd488ebd08af509e898a6 64d8c87209605cbfebbed27378adf9fd9a244bcb 1818bbf5a19a51bc90c4fc5f57426a77bf008f2b9cbbbb26f057dae07c37e6b0 dd3df86e44593fd66a5955d7e06a20d0675142e4708518b41a1c8a23a36e10c0 f9f200931f0a15ad4b91ac0effea7ff4f9c7adf3daed7f6fb43f2d4ef17c74c2 Preserve both vendor VSOC and native sync framework outstanding tasks."""

before=index()
assert len(before)==285
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,mode,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',10)
    n,left=int(n),int(left)
    assert before[p]=={str(i):(mode,oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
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
assert len(out)==7 and len(complete)==7 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bf.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==278 and remaining_blocks==1267,(len(after),remaining_blocks)
summary=(f'R45bf_staged_files={len(complete)}\nR45bf_partial_files={len(out)-len(complete)}\nR45bf_reviewed_blocks={blocks}\nR45bf_remaining_conflicted_files={len(after)}\nR45bf_remaining_text_blocks={remaining_blocks}\n')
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
