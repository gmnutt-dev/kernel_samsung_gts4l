#!/usr/bin/env python3
"""R45bd: reconcile LightNVM, Samsung I2S, mac80211 ROC and DRM probing."""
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
        if p=='drivers/lightnvm/gennvm.c':
            assert not t and b'return -ENODEV;' in o and b'gennvm_submit_io' in o
            return t
        if p=='include/linux/lightnvm.h':return t
        if p=='sound/soc/samsung/i2s.c':return t
        if p=='net/mac80211/offchannel.c':
            assert not t and b'ieee80211_free_txskb' in o
            return t
        if p=='drivers/gpu/drm/drm_probe_helper.c':
            if b'mod_delayed_work' in o:
                return b'\t\tdev->mode_config.delayed_event = true;\n\t\tif (dev->mode_config.poll_enabled)\n\t\t\tmod_delayed_work(system_wq,\n\t\t\t\t\t &dev->mode_config.output_poll_work, 0);\n'
            assert o==b'\tcount = (*connector_funcs->get_modes)(connector);\n'
            return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/lightnvm/gennvm.c':
        assert out.count(b'static int gennvm_submit_io(')==1 and b'gennvm_generic_to_addr_mode' not in out and b'gennvm_addr_to_generic_mode' not in out
        assert b'if (!dev->ops->submit_io)\n\t\treturn -ENODEV;' in out and b'rqd->end_io = gennvm_end_io;' in out
    if p=='include/linux/lightnvm.h':
        assert out.count(b'struct ppa_addr {')==1 and out.count(b'typedef void (nvm_end_io_fn)')==1 and out.count(b'struct nvm_id_lp_tbl {')==1
    if p=='net/mac80211/offchannel.c':
        assert out.count(b'static void ieee80211_roc_notify_destroy(')==1 and b'roc->work' not in out and b'roc->dependents' not in out
        assert b'ieee80211_free_txskb(&roc->sdata->local->hw, roc->frame);' in out and b'roc->mgmt_tx_cookie' in out
    if p=='sound/soc/samsung/i2s.c':
        assert out.count(b'pri_dai->filter = i2s_pdata->dma_filter;')==1 and out.count(b'sec_dai->filter = i2s_pdata->dma_filter;')==1
    if p=='drivers/gpu/drm/drm_probe_helper.c':
        s=out[out.index(b'old_status = connector->status;'):out.index(b'if (count == 0 && connector->status == connector_status_connected)')]
        assert s.count(b'if (old_status != connector->status)')==1 and s.count(b'mod_delayed_work(system_wq,')==1 and s.count(b'(*connector_funcs->get_modes)(connector)')==1
    return out

rules=r"""drivers/lightnvm/gennvm.c 1 0 100644 a54b339951a3e695bfa68e96fb6eaf2e3e451c62 2a96ff6923f02c331190581da6c3be8b07797566 7fb725b16148e4142d3767ce711b60450a3ff707 beceef23aa5d42eeb1965e8fad2d96db52ec149988f9fe8fe25f9b02cac90b61 fee9e908be12be86bc43f65e9fea81eeb1cccf4a38751fb3c65a90248c304c1d 4dd7ba0e4244bcb84806fd51b62b8491e045a608635e5834400201a2f93677d7 Remove obsolete duplicate address conversion and submit helpers; retain native shared conversion and vendor ENODEV guard.
include/linux/lightnvm.h 2 0 100644 034117b3be5f7d91e5e869ea9e856f51964ebac6 4bc4b1b131931a6d0ec6b83f43400e906317985c 2190419bdf0a04e549b64946037d8d61fd025781 4c3ba996cd7f3fdcd2f8b83010820e0907bd0a7e68ee208f1e2ff8c79d6f6241 3139fbe192a992df94498cd7b88522a355079d5559de2b406573f30b847c2d02 15221773e18a741830c786af7a65decfd86a60cd3b2711fc26d84eed993515db Integrate native memory capabilities, lower-page table and completion typedef; preserve existing generic PPA layout and bad-block flags.
sound/soc/samsung/i2s.c 2 0 100644 ea4ab374a2231d8a79799e821a90b6a759c2291e 91bad6731c9d34dc44318bfbe1267184c24cbc04 70a2559b63f9050bcbb86049717518d022463e2f 4664554a5bbdd189930ff17f2bb8f659bb878e9710ab6f047c76481104d35e4f dcaa56ed7ae0ebcfa39ea07ffd3eafbbd1ba902c5b4deae79a734d308383c20a 5395e47f71a19a13c8e4c3066a272f5f6d2942f10248005ea7601518ccca8f86 Initialize primary and secondary DMA filter callbacks to match native platform registration API.
net/mac80211/offchannel.c 1 0 100644 04401037140ee85e7fcf5ad84a29193cb1e19240 af489405d5b37c351a0221705406cb2656546dff 55a9c5b94ce128d06ffb3154173fa2ea62a53f9b d448b413f81a9a0d86ad52add5188b635d6cee799c6f6be16464990a265283a4 f7daf58e6f34148861011a9b8e6dbc0b64967f9e0db0d4db7f34928db9fa37ac 9cab4132be130dccdb29c3579852c4e4eded70fc5d2e209e4b4e2d85b3181c0e Remove obsolete per-request ROC workers and retain newer shared worker architecture including vendor management cookie and TX buffer release.
drivers/gpu/drm/drm_probe_helper.c 2 0 100644 f8b5fcfa91a27521d40e52b818b15dc3c6a6bbaf a0c3c0f4fb2364bf372485985571306788ad129c e714b5a7955f4fa7a8da56970d5dc2684182130a aad047f1f87c8109fb48a8dd74da85e378113ec79b213338527790163ae6b27b 1272002f2da6326d95e49670dfaf44b6c3f01e12eaa3c20f01061dd23bad2986 c91ed5406bbda853e7060334e233246390f1a3885cc99b0cae34ee72dea9987c Eliminate duplicate hotplug status check while retaining vendor mod_delayed_work and newer EDID retrieval delegation."""

before=index()
assert len(before)==296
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
assert len(out)==5 and len(complete)==5 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bd.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==291 and remaining_blocks==1285,(len(after),remaining_blocks)
summary=(f'R45bd_staged_files={len(complete)}\nR45bd_partial_files={len(out)-len(complete)}\nR45bd_reviewed_blocks={blocks}\nR45bd_remaining_conflicted_files={len(after)}\nR45bd_remaining_text_blocks={remaining_blocks}\n')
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
