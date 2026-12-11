#!/usr/bin/env python3
"""R45am: reconcile clock registration, network metadata and driver cleanup."""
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
        if p=='net/unix/garbage.c':
            assert not o and b'unix_inflight' in t
            return o
        if p=='include/net/dst_metadata.h':
            return change(o,b'case METADATA_IP_TUNNEL:\n',b'case METADATA_IP_TUNNEL:\n\t\tif (a->u.tun_info.options_len != b->u.tun_info.options_len)\n\t\t\treturn 1;\n')
        if p in ('drivers/clk/qcom/common.c','drivers/hv/channel.c','drivers/dma/ste_dma40.c'):return t
        if p=='drivers/iommu/dmar.c':
            return b'\tiommu->drhd = drhd;\n\n\tif (intel_iommu_enabled && !drhd->ignored) {\n'
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/iommu/dmar.c':
        out=change(out,b'error_free_seq_id:\n\tdmar_free_seq_id(iommu);',b'err_unmap:\n\tunmap_iommu(iommu);\nerror_free_seq_id:\n\tdmar_free_seq_id(iommu);')
        assert out.count(b'drhd->iommu = iommu;')==1
    if p=='drivers/dma/ste_dma40.c':
        out=change(out,b'failure:\n\tkmem_cache_destroy(base->desc_slab);',b'failure:\n\tif (pm_runtime_enabled(base->dev))\n\t\tpm_runtime_disable(base->dev);\n\tkmem_cache_destroy(base->desc_slab);')
        out=change(out,b'\tkfree(base->lcla_pool.base_unaligned);\n\n\tif (base->phy_lcpa)',b'\tkfree(base->lcla_pool.base_unaligned);\n\n\tif (base->lcpa_base)\n\t\tiounmap(base->lcpa_base);\n\n\tif (base->phy_lcpa)')
        cleanup=out[out.index(b'failure:\n\tif (pm_runtime_enabled'):out.index(b'report_failure:\n\td40_err')]
        assert cleanup.count(b'kfree(base);')==1 and cleanup.count(b'pm_runtime_disable(base->dev);')==1
    if p=='drivers/clk/qcom/common.c':assert out.count(b'init_data.flags = CLK_IS_ROOT;')==1
    if p=='net/unix/garbage.c':assert b'void unix_inflight(' not in out and b'unsigned int unix_tot_inflight;' not in out
    return out

rules=r"""net/unix/garbage.c 1 0 a73a226f2d33f07261f606fa84ef4db8b91ed6fc fa2b740a4cbccaa1966db6883e729ab77bd0cee2 6a0d48525fcf9a71f54bb43495b200b300f5341e c1eacdc09dc3aa0b896f930595b2e7f34309d36b13c1e0b151e6c23baf91f879 7f6a2bc12467b03a153d362065efd7026c5b22989b79fb92c4727f73591fdf03 f8c237388a0b1b24b20b5e2a1cce7f50b80bcdbf58d42863ed4c99948d99de51 Preserve relocated vendor SCM accounting and avoid duplicate globals and functions.
include/net/dst_metadata.h 1 0 6816f0fa5693dc275e1e4997375f29b5d99f7b64 cc42b1fb9d3cb3d91e3950a3c38fb9effa27ee68 30a56ab2ccfb05d7bc9a527ebdc09da19b3d5f7b 6dac20c68da6ad3b9f1d3abc7a832b6faa6850b25707a3241b83711c7798ca1d efe082d1c9186e1dffe311236e042d563dbdf50d68eb3c8a36a19e2e811e7fa2 1c3afa5d67804ee3642fdbb46c28a401c1f661fc9969127200080b07b556c960 Check tunnel options lengths before comparison; preserve typed metadata and vendor allocation interfaces.
drivers/clk/qcom/common.c 1 0 8fa477293ae0ad1f21ab711d991dbc0898a4d34f f607fde5a4169e6656ce389efcb5ca1fdf6cb990 c112ebaba70d179b1f9d99a9fc253ecf34ee6dbe 229161a2723def6777b0d5fa88b7ddf15476d3f5afdec669b33f14b6253dbc16 35ae367ea3a75aa34d8e82f8b4fe50f9a21b5ee54c221e9334398f8b1b4ddafd fcf11fdb64fd0a0eaab55c1030394efbec2b921af58754dfbdb3fdcc9aa5892b Mark fallback fixed-rate board clocks as roots for the actual clock core root-list logic.
drivers/hv/channel.c 1 0 c4dcab048cb8ecbc38b7784408bfd7902d5a40a7 d037454fe7b81856725dde5ec0f3d0ec05b593e7 1161d68a18635d0c43c6722c78f1594c9c992045 cd796007276f09f5f77ef74d3cffec3784d0b3d228f2aca79d6de84c4b01b3e6 226dfc95daa60a0fb817d38242150fb13e18fc4448b830ac53d0efa022e6d475 995370fe31308b15459295a3e39c592f5d0f57fb057fec4be5225ce9588828f9 Integrate native unopened-channel cleanup guard with common tasklet reenable path.
drivers/dma/ste_dma40.c 1 0 dd3e7ba273ad02ba94880791729f03ce0bb40c83 fd61afd124e066b226d69d84496b7a4815cdf79a 6fb8307468ab60b847dab3c21f2899cd99876c69 dcb0a1e031ef390dd23c0f6c86c77265a59de8412049790bfac6d811a8247080 d5af5ac7fe5a7251606909a78a7f90f2539aff356dbc6e41e72d0428d74a3c36 e6fcfb1d86a98483373a8ace1c28e05c76d4c741e26ebbabc56dc1bfd4826852 Keep one upstream cleanup sequence with vendor LCPA unmap and guarded runtime PM disable.
drivers/iommu/dmar.c 1 0 80e3c176008e511ec75c1771758b63de8ad39d9d c2f677ff732e6a33e89b81de0fc571bec8a77cc4 8ffd7568fc919e32b97354b2777db21be263d37f a945f713afc4495080e1dc16621a7b3133f43f5c2ba8163c1fec486f8755f216 a5766ea1cae83dabd25d21a274979c287831643d17ea1968b7b7bd2d482ef843 83a7a9e5b6428c183fe0f982492ad18434c3e161f0950aff980e81d6a259fdeb Preserve ignored-unit guard and backpointer; publish only on success and restore missing error unmap."""

before=index()
assert len(before)==387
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
assert len(out)==6 and len(complete)==6 and blocks==6
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45am.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==381 and remaining_blocks==1447,(len(after),remaining_blocks)
summary=(f'R45am_staged_files={len(complete)}\nR45am_partial_files={len(out)-len(complete)}\nR45am_reviewed_blocks={blocks}\nR45am_remaining_conflicted_files={len(after)}\nR45am_remaining_text_blocks={remaining_blocks}\n')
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
