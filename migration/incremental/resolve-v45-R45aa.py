#!/usr/bin/env python3
"""R45aa: reviewed MD, Bluetooth, pipe accounting, ARM KVM and driver resolutions."""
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
def digest(b):
    b=re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)
    return hashlib.sha256(b).hexdigest()
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def transform(b,k):
    def resolve(m):
        o,base,t=m.groups()
        if k=='md':
            assert t.startswith(base)
            return o+t[len(base):]
        if k=='hci':
            assert o.endswith(base)
            return o[:-len(base)]+t
        if k=='module':return o.replace(b'me->core_size',b'me->core_layout.size')
        if k in ('ours','arm'):return o
        if k=='theirs':return t
        raise ValueError(k)
    out=pat.sub(resolve,b)
    if k=='arm':
        x=b'\t/* set size of VMID supported by CPU */\n\tkvm_vmid_bits = kvm_get_vmid_bits();\n\tkvm_info("%d-bit VMID\\n", kvm_vmid_bits);\n\n'
        assert out.count(x+x)==1
        out=out.replace(x+x,x)
    return out

before=index()
assert len(before)==463
rules=r"""drivers/md/md.c	md	1	82d851e6f5570880dc8b4a04d4ddde555629fedfe56ac287c40ab3a626237d76	53d45f89f2e7bfbc6e4ec13bc8e6f9ba444fe0f659d3b489634f0217a6409498	Pair journal-add suspend and resume while retaining three-argument superblock validation.
drivers/net/wireless/intel/iwlwifi/mvm/nvm.c	theirs	1	f0d9951d383181cf70d6904978e34fc278b183fe86029dbd77851916c497176d	17dcb962ad583d6f5a250813bcf06301ee187ccd939ca864a9f309f1ae6b382e	Use response-version-dependent channel count and restore allocation size; debug logging already follows copy.
net/bluetooth/l2cap_core.c	ours	1	1530025f7d659aca56eeddea008296448943559de81229aa023b9b0a01d3f589	237dff2a5d7463cea7c3754f7f4e5c0d66e240b5fe41b8399c5f9e5cd26cdc09	Retain cached txseq across possible skb free; upstream unused err already removed.
drivers/bluetooth/hci_ldisc.c	hci	1	dca4cf597173c5275e9d219a4e960570c99fc629996f9ff6ce265da920ee0496	c7e95b43f53c9dd10858ee8b5e8ad60aff897496f7065fd145eef3dc235aef31	Retain protocol and RX locks, remove premature line-discipline flush.
fs/pipe.c	ours	1	05db249948f46558537225096076b6ade1c31ff4e6a5e0ae8bd462050853d0f6	840fbd15b5cf047298485e287107b9a79f5e1f9da0083bbe43fbb39b646ba839	Preserve newer minimum pipe buffer count and max-size cap with upstream accounting.
drivers/pci/host/pcie-rcar.c	theirs	1	6c182b54515396db229b3a470bd8a4dfa27e1bf03909b1c691dd40b5c7c4d193	a43602bda917ff44e562410aa04c6e68cd59177b0cce23b71af59e00138f08dc	Add R8A7795 registration using existing hardware initializer.
arch/s390/kernel/module.c	module	1	8d9a6edae7517fabcea9a18a6a4135d67867f968c8472787fe57c0e036f5f3c3	e8d378b7e9ad7b2701b80b0a23ca95b8d70910465a2dab181569a4c7ec712198	Use core_layout.size while retaining mitigation PLT entry sizing.
drivers/net/ethernet/mellanox/mlx5/core/en_main.c	theirs	1	1e553ab2c868ed00c4a43975f8ba95f192bf825ebc0c904d623148ba0dcec200	713e6b3a5e48c57edb053db9fe73ac86246ab0ff6182fc12ec1f37c953c0d874	Restore RSS hash helper referenced by merged caller; retain LRO function signature.
arch/arm/kvm/arm.c	arm	1	1e6151504830ce3c210b8b52b4fff2dd88987f48f4f30cc8b5050dc9e851eb33	1dd7a301afbf1bc084141b5548d6f9129b053c70726ff8ff366fd5a7062d36ff	Subsystem initialization already moved to init_subsystems; remove duplicate VMID initialization."""
out={}
records=[]
blocks=0
for line in rules.splitlines():
    path,kind,n,expected,result,reason=line.split('\t',5)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==int(n),path
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==expected,path
    b=transform(b,kind)
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    blocks+=len(ms)
    records.append((path,kind,n,expected,result,reason))
assert len(out)==9 and blocks==9
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45aa.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45aa_staged_files={len(out)}\nR45aa_reviewed_blocks={blocks}\nR45aa_remaining_conflicted_files={len(after)}\nR45aa_remaining_text_blocks={remaining_blocks}\n')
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
