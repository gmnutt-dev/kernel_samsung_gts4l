#!/usr/bin/env python3
"""R45al: reconcile Ethernet, USB serial and ALSA safety fixes."""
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
        if p=='drivers/net/ethernet/realtek/r8169.c':
            assert not o and b.count(base)==2
            return o
        if p=='drivers/usb/serial/cp210x.c':
            assert not base
            if b'.tx_empty' in t:return o+t
            assert set(re.findall(rb'USB_DEVICE\([^)]*\)',t)) <= set(re.findall(rb'USB_DEVICE\([^)]*\)',o))
            return o
        if p=='drivers/net/ethernet/cadence/macb.c':
            assert t.count(b'MACB_CAPS_USRIO_DEFAULT_IS_MII')==2
            return t.replace(b'MACB_CAPS_USRIO_DEFAULT_IS_MII',b'MACB_CAPS_USRIO_DEFAULT_IS_MII_GMII')
        if p in ('sound/core/rawmidi.c','sound/core/rawmidi_compat.c'):return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/net/ethernet/realtek/r8169.c':assert out.count(b'static void rtl_init_rxcfg(')==1
    if p=='drivers/usb/serial/cp210x.c':assert all(out.count(x)==1 for x in (b'.tx_empty',b'.throttle',b'.unthrottle'))
    if p=='drivers/net/ethernet/cadence/macb.c':assert not re.search(rb'\bMACB_CAPS_USRIO_DEFAULT_IS_MII\b',out)
    if p=='sound/core/rawmidi_compat.c':assert out.count(b'static int snd_rawmidi_ioctl_status_x32(')==1
    return out

rules=r"""drivers/net/ethernet/realtek/r8169.c 1 0 79ef799f88ab1fc2518736163c5674aec360c065 55b0f11bf2a028902022c1c4c5654c0b6c9c7e43 dd2cf3738b738bdf5b21e73587c5ab9aeecbe3c7 16ab1c2f9536e9eb98a73d6f094d94e4e1833ee2664b85d93dc072c65032b521 38d29ab9e3a883f7bf2e504b6271043d9dca1cdb37b17a2c3a7c700720f7d91a 3bb406e0508cd2cf013ea8046f9e92f739eb1e3051e59b8c736c54a016baeb52 Remove duplicate rtl_init_rxcfg; existing earlier definition contains newer per-version RX settings including upstream grouping.
drivers/usb/serial/cp210x.c 2 0 7d4f51a32e66fcb2b7568af975fcd5574edd7f88 e41996c06dcae1ffa6f7f92908bf170397ed5e4b 73a366de5102ada85dbf9539c75a9bb70ddaf4fd 355995a688e535f2dfb41fbf09ef18cb683c241d7047343300eb351ee938799e 748ab1ae6c265892cf48c260f69e39f02c5fbaab7f590183c42031d1983f2f8d eb201cbcd3316e7201ade661941eb870732cae321adc03389ed5df42df2e9f17 Preserve superset of upstream device IDs and vendor throttle callbacks; add native tx_empty callback already implemented by clean merge.
drivers/net/ethernet/cadence/macb.c 1 0 169059c92f80b776fb3901578ba56bb959624a07 ef6a7624ab97a1bcfdcd0c782830f925856d4b6c 50c94104f19cc5d90b5fb3d4643bae1d4624e127 a0de3fa9bfe53f2eab520996ff893e767c8d75cdc6c74e815f3d4bd24641324c fd50f9e10fc07bc926b294b39ce3932639bb22a97eead71fc192c00601414987 881cc047715022f6c17e94ecca3b55ad6a2543a2187e27bfe9b850ac87b6ac19 Integrate native USRIO-disabled guard matching clean-merged closing brace; preserve vendor MII/GMII capability name.
sound/core/rawmidi.c 1 0 a7759846fbaadff0c9493760ce7b14eff7ca8ad9 a7a1b1c4cad9a458cc6159b2aa250a12fd930f5f 795437b1008200cd534f9a46ad0272f3dbc20ca4 3d1b8ce222f11b67c9fb88eff25440f0e9720f93cd03c361202313159042e04c aa8e74cee6c85804c608d413ce5126a20d7959148a3ca680ed24456dd179fd4c 10347260a134167fa8e702aa630a1ad0b807c6df446228097034d8f1e09ab7d8 Retain upstream pointer-before-unlock fix plus vendor realloc mutex cleanup on copy failure.
sound/core/rawmidi_compat.c 1 0 5268c1f58c25b7e143b5713a45dac36220558cc5 4e304a24924a4c6ec8546a166a0ea2c930edb39a f69764d7cdd7025d3935143883c162372e3c0c7c 1c6ec613533742d2c7f6b7e9ca61133daca3fda86c5b289d3e9c540646542d7d b380519212d0fc78f71569ceecab4fd64f30937fd7c5b28236214e85e06546ea 499c27d94209041bedfc6d015399e9c393b2552aa362e091e1daeafc07cffdb4 Retain newer per-stream null checks including input-only devices on x32."""

before=index()
assert len(before)==392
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
assert len(out)==5 and len(complete)==5 and blocks==6
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45al.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==387 and remaining_blocks==1453,(len(after),remaining_blocks)
summary=(f'R45al_staged_files={len(complete)}\nR45al_partial_files={len(out)-len(complete)}\nR45al_reviewed_blocks={blocks}\nR45al_remaining_conflicted_files={len(after)}\nR45al_remaining_text_blocks={remaining_blocks}\n')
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
