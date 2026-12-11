#!/usr/bin/env python3
"""R45ao: reconcile MMC rescan, timeout and capability interfaces; GPIO and UBI."""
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
        if p=='drivers/mmc/core/core.c':
            if b'spin_lock_irqsave' in o:
                return o[o.index(b'\tspin_lock_irqsave'):]
            if b'extend_wakelock' in o and b'trigger_card_event' in t:return t+o
            if b'mmc_rescan_try_freq' in o:
                return change(o,b'\tmmc_claim_host(host);\n',b'')
        if p=='drivers/mmc/core/host.c':
            if b'\tregister_pm_notifier' in o:return change(o,b'register_pm_notifier(&host->pm_notify)',b'mmc_register_pm_notifier(host)')
            if b'\tunregister_pm_notifier' in o:return change(o,b'unregister_pm_notifier(&host->pm_notify)',b'mmc_unregister_pm_notifier(host)')
        if p=='drivers/mmc/core/mmc_ops.c':
            if b'int retries = 5;' in o:return o+t
            if b'time_after(jiffies, timeout)' in o:return change(o,b'if (time_after(jiffies, timeout))',b'if (expired && R1_CURRENT_STATE(status) == R1_STATE_PRG)')
        if p=='include/linux/mmc/host.h':
            assert not base and b'MMC_CAP2_PACKED_WR_CONTROL' in o
            return o+change(t,b'(1 << 19)',b'(1 << 23)')
        if p=='drivers/gpio/gpiolib.c':return o
        if p=='drivers/mtd/ubi/wl.c':return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/gpio/gpiolib.c':
        out=change(out,b'\tdescs = kcalloc(chip->ngpio, sizeof(descs[0]), GFP_KERNEL);',b'\tif (chip->ngpio == 0) {\n\t\tchip_err(chip, "tried to insert a GPIO chip with zero lines\\n");\n\t\treturn -EINVAL;\n\t}\n\n\tdescs = kcalloc(chip->ngpio, sizeof(descs[0]), GFP_KERNEL);')
    if p=='drivers/mmc/core/core.c':
        a=out.index(b'void mmc_rescan(struct work_struct *work)');e=out.index(b'void mmc_start_host(',a);s=out[a:e]
        assert s.count(b'host->ops->card_event(host);')==1 and s.count(b'mmc_claim_host(host);')==2 and s.count(b'mmc_release_host(host);')==3
    if p=='drivers/mmc/core/mmc_ops.c':
        assert out.count(b'bool expired = false;')==1 and out.count(b'if (expired && R1_CURRENT_STATE(status) == R1_STATE_PRG)')==1
    if p=='include/linux/mmc/host.h':
        bits=re.findall(rb'(?m)^#define MMC_CAP2_\w+\s+\(1 << (\d+)\)',out)
        assert len(set(bits))==len(bits) and bits.count(b'23')==1
    return out

rules=r"""drivers/mmc/core/core.c 3 0 5ae89e48fd85b575cf743363b3a298b49872b7db 0743fd72b62f4abb5e4ddf654653d7f3e6d7a893 f95d41ffc766e5038059d0be82eaeb6aa4b0fe7a e7bdb6560d83c5e7e747a8ac20778fbab023f4be166741250ee41553b469f898 4f1726ca8e33e6782c666819eb155731600f8b26c8223eca664eeb8e2d9f762b a4e42c4081647c0d79aea77c41e0cbf7c74cc37d8b8a98127d00f79bec074488 Claim host for card event after rescan gating; preserve vendor f_min probe and wake lock; remove duplicate claim.
drivers/mmc/core/host.c 2 0 da950c44204d27d6db8cd5a2d56b6b3e88e27c09 c9637a2f48216742844cccc2fb44878198dc3185 0aecd5c00b866571a852c19c91af766591d4025e f2556d88eb4bf5954acd59f5e2d8c26e9c00db273be7496169bfd2774994f5ed 267e4eb6eed2ccf8f222865fcbcf8300b4b1f2efd94f4e51d3fb40144aab0c5d 6af85d8910a769e7ea58c17c7bfe8d1c1111a1c119509ed8b90724c1e58d4eb8 Use upstream PM notifier helpers while retaining vendor ignore flag for both registration and removal.
drivers/mmc/core/mmc_ops.c 2 0 1f444269ebbe66027831757403d1bdd53d1b6a8d 7fe8caeb3499f586300c421a50781e6574f08db6 2c90635c89afbb3782a48145fe830828dca4ec27 984cd616a526e1a45246aad80ce4c6f6de629231df3115b9ee308e4dcf12b2fd 331f44774a2d549b9b08914e7772a2fee78d58a9e45e6d44a7a393f75af18fb7 562271ec6320b06e6d170db4edebd9d19590d39d3c708281306e4cbaf58c896c Use upstream pre-status expiration test only if card still programming; preserve vendor bounded retries.
include/linux/mmc/host.h 1 0 8673ffe3d86ef83fc657cde31a43058b94840f61 04f99091065e73286ed53bef47ec776a3070cdd0 8dd4d290ab0d8608b9596c18da8db1096715badb 0088c68fb2da5e118e8f755f6499ac025e1f02235c30ad32f63db445e917677e 1ffc490d053e39d77b49ffe9ec71427aac4a7eb4c370bd69dab65f705380856c 72b26cdd98d62631953f4fe11f368d55c733902de8411b1bfde57094295bce47 Assign NO_SDIO unused bit 23 instead of collision with vendor packed write bit 19; preserve all vendor flag values.
drivers/gpio/gpiolib.c 2 0 4e4c3083ae567f02db4ff15444ec173ac53ebe0c 3659a9ad0a35d1b578a8abbf095220fedf781abf 5c1ba879f889055865d5f2adc7df467ffb9a0a66 564161a743e554f476640e4cb0b721f43d1f00bf7f8f4ad4c157553a527c1565 8354ed2c0909daca0cae596f6ec952f68f9fd15713cec6ec2bb1e07c9f700ec4 03387e99c58a9301e815f9d16039af390e657064215a8c08c1473610d5e97a90 Reject zero GPIO lines before descriptor allocation; retain vendor device and OF node handling.
drivers/mtd/ubi/wl.c 2 0 56065632a5b85ebf50022f883e1edc968a069f93 45c0347b4eb45d053e5093fc6ff8db17da04d0a9 17ec948ac40e5c63fd8f16608ee503bc7aeee5f0 6abbaa691e76b3c3667aa25288552c534061f52630ceb5154593d7177832483d 119239709edf625fd98b380d4e1fecef1d79d57a6b90f6fd0fc9e65864569ea6 66173ac6c726ed8a13b3ce340f905fd8a176b05b7d725c3a1da2abb76c7058e9 Retain newer source PEB keep/erase handling and upstream destination clean handling already present."""

before=index()
assert len(before)==376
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
assert len(out)==6 and len(complete)==6 and blocks==12
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ao.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==370 and remaining_blocks==1428,(len(after),remaining_blocks)
summary=(f'R45ao_staged_files={len(complete)}\nR45ao_partial_files={len(out)-len(complete)}\nR45ao_reviewed_blocks={blocks}\nR45ao_remaining_conflicted_files={len(after)}\nR45ao_remaining_text_blocks={remaining_blocks}\n')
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
