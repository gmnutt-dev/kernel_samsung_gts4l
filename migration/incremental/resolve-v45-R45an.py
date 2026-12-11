#!/usr/bin/env python3
"""R45an: reconcile Qualcomm DWC3, Samsung gadget support and EXT4 extent locking."""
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
        if p=='drivers/usb/dwc3/Kconfig':
            assert not t and b'USB_ANDROID_SAMSUNG_DISABLE_U1_U2' in o
            return o
        if p=='drivers/usb/dwc3/ep0.c':
            assert not t
            if b'USB_REQ_SET_INTERFACE' in o:return o
            assert o.count(b'\tdwc->setup_packet_pending = true;\n')==1
            return o.replace(b'\tdwc->setup_packet_pending = true;\n',b'')
        if p=='drivers/usb/gadget/function/Makefile':
            assert not base and b'usb_f_tcm-y' in t
            return o+t
        if p=='drivers/usb/gadget/udc/udc-core.c':
            assert not t and b'usb_udc_attach_driver' in o
            return o
        if p=='fs/ext4/extents.c':
            assert o==b'\tmutex_lock(&inode->i_mutex);\n' and t==b'\tinode_lock(inode);\n'
            return t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/usb/dwc3/Kconfig':assert out.count(b'config USB_DWC3_QCOM\n')==1
    if p=='drivers/usb/dwc3/ep0.c':
        assert out.count(b'dwc->setup_packet_pending = true;')==2
        assert out.count(b'case USB_REQ_SET_INTERFACE:')==1
    if p=='drivers/usb/gadget/function/Makefile':assert out.count(b'obj-$(CONFIG_USB_F_TCM)')==1
    if p=='drivers/usb/gadget/udc/udc-core.c':assert out.count(b'int usb_udc_attach_driver(')==1
    if p=='fs/ext4/extents.c':assert b'mutex_lock(&inode->i_mutex)' not in out and b'mutex_unlock(&inode->i_mutex)' not in out
    return out

rules=r"""drivers/usb/dwc3/Kconfig 1 0 5a42c459040295a98c286ca993f9468a054682ca 724cc8d7777f660517ce59e3afa07ac1a5012c81 a64ce1c94d6d36901a97cda2a62c536423420eb7 932c7fbeb15a089313c51c00645c8b669e4653a0d9a4602d468a6d09eee2cd19 3739d3ce3b0119585b376f2699bffb8568fc76be8bcd7464ddeb270208469924 3199e9a06ce23581f56e98d0e4ad56906e4c79594c5efe8a1bbc845b88383fd8 Retain Qualcomm glue build option and Samsung charging and U1/U2 controls; vendor Makefile still uses USB_DWC3_QCOM.
drivers/usb/dwc3/ep0.c 2 0 5320e939e0902647edb21a5e55d7e537c1b03b33 fab5b6c34811a7869d4696e66a93d087b581e102 8d6b75c2f53b2e0d0991ca3dddc784f6dccecadb 3c9d77b463821a2a5adaba852e987acef16a36bae02fc46a9597d583ee3477ab 6073d7ab9728c0f4fe9754f880d09ec40757da8f10629afafa7ab1b7911d7b48 36eb01586cb12abb79c57e249698c6b040b3af1c24aa27b7c65dbd80a1d6648a Retain Samsung alternate-interface FIFO handling and endpoint diagnostics; use actual TRB setup-pending status rather than every not-ready event.
drivers/usb/gadget/function/Makefile 1 0 bd7def576955d825bf1651508fd715c964bd33c2 201ea44dc49a03d9e0a0baf7d390cb8b77c5697c cb8c225e854925ec3d7b66c621f359539b350e46 6e9ecddb7d70bbb34fea3f1556be730c499dd4b7afd1f2ce8d4cf62ad124f02f b08556002cae36cd17d5e46ffcdb35506dc5ba6612517219088ae12062f01248 6a51701e9f6affb17c3569f65baf614c523c19a5a9be9050c91918e442d2ee0d Keep Samsung and Qualcomm gadget objects and add native TCM gadget target.
drivers/usb/gadget/udc/udc-core.c 1 0 f660afba715da9babd033892e7b08c6096abfed9 6f9d68451f2a1915f6728aea2759e2446097c45d b86a6f03592ec9e1d42f5bdc813b83c1297b6e52 1e95c78c4233b23aff03620c014096a8ed737a854799f122fba3d15321a5230a ad723f3fd2404ac1e7302f0f61a130c2baa0e599083de467dab70125801fffd4 604c5437b70ebfba156a9a84b04c72b71c537c1ed890ff6f30e3247c02cf84f0 Retain explicit named-UDC attach API used by vendor configfs; keep new pending driver infrastructure.
fs/ext4/extents.c 2 0 551353b1b17ab930ead8eff62ee3a699b4cfe10f 3e789d742cc3f860d7a7bfe4c4e5695c8acf4b27 3753ceb0b0dd7b610c8e3ddefe4b992c07416fff e8fb76256266ee90bbc7f7eb5b8e5bf1a091273b255aa7712e11fb55e0272b65 2d21353564de608e6148c83dcc591fd50389555eb26dd384b759da3ad66291db c15b5fcf7ae3a3e027d00be770a3ce6ba54a6513e260a5b0997d9cd632da7deb Use native inode locking wrappers for collapse and insert range matching existing unlocks; retain vendor writeback ordering."""

before=index()
assert len(before)==381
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
assert len(out)==5 and len(complete)==5 and blocks==7
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45an.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==376 and remaining_blocks==1440,(len(after),remaining_blocks)
summary=(f'R45an_staged_files={len(complete)}\nR45an_partial_files={len(out)-len(complete)}\nR45an_reviewed_blocks={blocks}\nR45an_remaining_conflicted_files={len(after)}\nR45an_remaining_text_blocks={remaining_blocks}\n')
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
