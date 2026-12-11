#!/usr/bin/env python3
"""R45ap: reconcile Android fence cleanup, GPIO clocks, usbmon and CPSW PHY attachment."""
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
        if p in ('drivers/staging/android/sync.c','drivers/clk/clk-gpio.c'):return t
        if p in ('drivers/usb/mon/mon_text.c','drivers/net/ethernet/ti/cpsw.c'):return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/net/ethernet/ti/cpsw.c':
        out=change(out,b'\tdev_info(priv->dev, "phy found : id is : 0x%x\\n", slave->phy->phy_id);',b'\tphy_attached_info(slave->phy);')
    if p=='drivers/staging/android/sync.c':
        s=out[out.index(b'static void sync_fence_free('):out.index(b'static int sync_fence_release(')]
        assert s.count(b'fence_remove_callback(')==1 and b'atomic_read' not in s and b'spin_lock' not in s
    if p=='drivers/clk/clk-gpio.c':
        s=out[out.index(b'static void __init of_gpio_clk_setup('):out.index(b'static void __init of_gpio_gate_clk_setup(')]
        assert s.count(b'of_clk_get_parent_count(node)')==1 and s.count(b'kfree(data);')==1
    if p=='drivers/usb/mon/mon_text.c':
        for f,g in [(b'mon_text_read_t(',b'mon_text_read_u('),(b'mon_text_read_u(',b'mon_text_read_wait(struct mon_reader_text *rp,')]:
            a=out.index(b'static ssize_t '+f); e=out.index(b'static ssize_t '+g,a) if g==b'mon_text_read_u(' else out.index(b'static struct mon_event_text *'+g,a)
            s=out[a:e];assert s.count(b'mon_text_read_wait(rp, file)')==1 and s.count(b'kmem_cache_free(rp->e_slab, ep)')==1
    return out

rules=r"""drivers/staging/android/sync.c 2 0 f83e00c7805130e1ab6dda8d853c2b642b8a4f92 dc3c18d543e49a7de1a57bee1daf7f25263c8bc4 ed43796b5b582ddee27c86d659aa6503faee4de3 fb2ae021caafe605d41f10fe427c0a616377d09b9aa8e1265612c06ffcc6a90b 0619c30d1049e5dc2c7c6c5d2b8400326129d51d01b5630c56223817359f4c0e 3bfcc6d8eafe5276f45119a0b153262dee3cd8a5aa8297ee6f6dc4e4d692d0fa Always remove each callback before fence_put using vendor lock-taking helper; callback node initialized on add failure; avoid status-dependent cleanup race.
drivers/clk/clk-gpio.c 2 0 335322dc403f48fcf773028d232e5c772f3cd8b5 9bc801f3a7bae845f17970b39b62ce158f99989f 7b09a265d79fc8595a31332ecd40480beaed7bc5 16563209c3065c6d414cee97a0e9e9bd8a147f483cc74093fa0cbadfe98e08d8 d3cddae989329e35393eba611bfbb06b6a98599574cf288c5707756e459d886b 29cb3ba97e350aa4243f4485b4784ba470f6bffe95d8288fb2caf4b5291768e3 Use native zero-parent support and free delayed registration data on parent allocation failure.
drivers/usb/mon/mon_text.c 2 0 ad408251d9557c2504bd35dcd53ae416344bf08d d0c7f4949f6f179f123c2bd55e5c0405f938e773 e59334b09c4126ac75077c8b5333222f5e66f4b8 0d7e3654e60b038b17f8a5d1458e2f3657f1109117531feacf536af604571710 e9d1faaef8d650d436395d09a552a72091bb4b78cb89bae0234c18dd5da86815 59812ddc83d2b02537f99c16184f119ae1071a4b8ec0fe7b78523805efc7b249 Retain newer bounded partial-read implementation and single locked event fetch; upstream assignment split is already present.
drivers/net/ethernet/ti/cpsw.c 1 0 fc958067d10a77d248115968ec0dc4625460aee2 6ee0bd72d89b7b5ade8f3c3fcda5b52001d87698 42fdfd4d9d4f9873c8b26f1518aa56b3c5e719b0 b5df39068f475fb9ead32004eb1a6662fcba26b145051678befeb6585ec7c20a 66a6a0e9e1bffd4c201bf27cb396d6da48ab01c666203090087bef13fd2d1298 6cfbee777140846ac7bb016c6c7eaaf30b244bccf39b8c249f943b922356939d Preserve vendor error paths and single shared PHY startup; use new upstream phy_attached_info helper."""

before=index()
assert len(before)==370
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
assert len(out)==4 and len(complete)==4 and blocks==7
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ap.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==366 and remaining_blocks==1421,(len(after),remaining_blocks)
summary=(f'R45ap_staged_files={len(complete)}\nR45ap_partial_files={len(out)-len(complete)}\nR45ap_reviewed_blocks={blocks}\nR45ap_remaining_conflicted_files={len(after)}\nR45ap_remaining_text_blocks={remaining_blocks}\n')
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
