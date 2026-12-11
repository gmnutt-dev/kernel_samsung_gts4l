#!/usr/bin/env python3
"""R45i: preserve reviewed newer APIs and integrate independent upstream changes."""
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
before=index()
assert len(before)==791
rules=r"""include/linux/arm-smccc.h	8e0745f7110945b2bf64cf7e33f4e600682a38983132d573620db7f530cdcdf0	d4545ebac23db8f8f2dc8c1eb08c938f57a84da407393f23d5cd56a9ac9d9f88	1	Preserve SMCCC v1.1, unsigned call encoding and PSCI wrappers; v1.0 definitions already present.
include/linux/lz4.h	daf34505772b5999b07520c4621c2d037db749bd1e293d81f7106b61b687543d	238918dbf8ee941cd35f6dc782218b62504a7b22d0aab45f15796d0e310c97f5	1	Preserve newer streaming compression ABI and workspace size constants; older fixed buffer sizes incompatible.
include/linux/uaccess.h	318617a1080e3e18379ab3d19f0479b9eaaa1c712cb4134b4990e4a2c8f65edd	2dfc63c12ca1f064ebafa77f1f9e96e6227c8f783489fe514affaada2ead3811	1	Preserve newer access_ok and fault-label API rather than regress to older unsafe access signatures.
include/linux/mdio.h	2c26e32a8dd480fbdd5a5c0dc9af95f22cb4d6fd49f81f14beec068ac35f10e5	1f6165b6bb35b8f1d7d274b2be4e3179c51ea15dcf941bc972c8763ce8615263	3	Add mii_bus forward declaration; rest of MDIO declarations identical.
include/linux/devpts_fs.h	dcd873994d0a80eabea9257c165a6e1c24153827e1e5910347b30a7edc26eaa5	f41d32d07b42e6a821e49eb39c96de3e367f19dff2ee27539176c733a8baf1f4	1,1	Preserve later explicit pts_fs_info acquisition and release and dentry API; driver and filesystem callers need coordinated review.
include/linux/filter.h	b17c61bf49c2a5f91be927bcd8e5f96f3e173f8284b8b650884266d6ccca2dc8	4cdcaac259659d28b05013d7b831271a8a4e0d82f8733bcca2cff51e250f1277	1,1,1,1	Existing BPF scratch buffer layout and clear/save/restore logic already implement 4.5 changes with later preemption handling.
arch/arm64/boot/dts/arm/juno.dts	899cf8bc5da884e13d5c000ce2cb771088c316c19755ccc478d0a228c1e38db8	b81a5674094e689c1eaf59bf552cf6ee39e60722f15b07cb0497c971c119e45b	3	Adopt upstream cluster idle entry latency 300 us for Juno reference board.
arch/arm64/boot/dts/arm/juno-r1.dts	a7f9de90cd56cb811da07cb2fea8ddd3ecd3de6c67d270ed8a28cba20e25b27b	179f776dbc821bca6badefdcd8ce587c9040a34909d750950d80dfd42178f0cc	3	Adopt upstream cluster idle entry latency 300 us for Juno R1 reference board.
include/linux/module.h	1effd380731067fbb4e902d4f43b0b87edc32fc75f6267b2cc038c153bf0d105	8c80b9dd790ef01391a65ebff84c37ba36db3577b909c8c83b25265d4395df86	3,1	Add native module_layout matching merged fields; preserve vendor RCU kallsyms declarations; dependent module code pending."""
out={}
records=[]
blocks=0
for line in rules.splitlines():
    path,expected,result,choices,reason=line.split('\t',4)
    assert set(before[path]) in ({'1','2','3'},{'2','3'}),path
    b=pathlib.Path(path).read_bytes()
    assert digest(b)==expected,(path,digest(b))
    choices=[int(x) for x in choices.split(',')]
    ms=list(pat.finditer(b))
    assert len(ms)==len(choices),path
    for m,k in reversed(list(zip(ms,choices))):
        b=b[:m.start()]+m[k]+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,} |\|{7,} |>{7,} )',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,expected,result,len(choices),reason))
    blocks+=len(choices)
assert len(out)==9 and blocks==14
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45i.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','normalized_input_sha256','output_sha256','reviewed_blocks','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45i_staged_files={len(out)}\nR45i_reviewed_blocks={blocks}\nR45i_remaining_conflicted_files={len(after)}\nR45i_remaining_text_blocks={remaining_blocks}\n')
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
