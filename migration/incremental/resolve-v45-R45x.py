#!/usr/bin/env python3
"""R45x: reviewed MIPS emulation, CIFS, firmware stepping and binding resolutions."""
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
        if k=='ours':return o
        if k=='csr':return t
        if k=='igb':return o.replace(b'&data[4]',b'&data[TEST_LINK]')
        raise ValueError(k)
    b=pat.sub(resolve,b)
    if k=='csr':
        x=b"\t{'G', '0'}, {'H', '0'}, {'I', '0'}\n};"
        assert b.count(x)==1
        b=b.replace(x,b"\t{'G', '0'}, {'H', '0'}, {'I', '0'},\n\t{'J', '0'}, {'K', '0'}\n};")
        assert b.count(b'static const struct stepping_info skl_stepping_info[]')==1
        assert b.count(b'static const struct stepping_info kbl_stepping_info[]')==1
    return b

before=index()
assert len(before)==491
rules=r"""arch/mips/math-emu/cp1emu.c	ours	2	c2392d7785fb3c8640f261cbb475f88d7ca455cfdf68aa112f633082cbdfe40b	626dacfee11fd4977c65f0afa8b80c966e32a00867d75440a9e29ee1edf51631	Preserve branch PC argument for newer mips_dsemul and existing negative-return check.
arch/mips/include/asm/fpu_emulator.h	ours	1	223923454b93cc92f0bbfd1fcf8eb442eebb73b9ef51d82ba77451f18606c1a8	8b6421219fcfd739500aaa36a0a5ea29370e108322d25d09dfcc93e1a2e306a9	Keep newer dsemul header and avoid restoring obsolete instruction cookie definitions.
fs/cifs/cifssmb.c	ours	1	15344974626f466c7de713c578a5b659401587b4c25bfa9a3f4f5cb924ef9bca	a8dad71906d6089bc340b6ba79749a27a9199f89eee415514544ad01da858846	Preserve response-buffer ownership transfer in newer discard helper.
drivers/gpu/drm/i915/intel_csr.c	csr	1	ea7f85b2fd1bf2bdf5a21ad4d4d33562121590e63dee6634677a691cbee5ac37	6ddfd1c0f47cbb4b699528807e138c1427ecc3c8fde362585a4a068d86fe44a4	Add Kaby Lake table, retain vendor Skylake J0/K0 entries without duplicate table.
Documentation/Makefile	ours	1	9fb1c956f97ab54b2d6a92b081dd111a5b13eb971866b8b44b826c0509753ee5	c6981f2555e2520a4f6cf4ad53d79764984429589c89424ac2fdb58c36ae38a0	Retain vendor documentation directory layout pending documentation target audit.
drivers/net/ethernet/intel/igb/igb_ethtool.c	igb	2	950497e00a6b700376d7a20fc5ffa4874105b757d807590bdb034dc26b17f9f7	c71bfe830a4536bb91fe019758ce1d61e9b90e93ec53ba7caff0c68b88527429	Use TEST_LINK index while retaining vendor unconditional online test and avoiding obsolete else branch.
include/dt-bindings/pinctrl/omap.h	ours	1	2ddb7f924a292e6ac750848654f49642ad8444162b7fdb69e7d9c85e1e702313	88cff4512d964248a5615e0301c43b73c6e24afc2b3218c085b1e5cec77c6384	Preserve vendor physical-address binding compatibility alongside offset macros."""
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
assert len(out)==7 and blocks==9
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45x.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45x_staged_files={len(out)}\nR45x_reviewed_blocks={blocks}\nR45x_remaining_conflicted_files={len(after)}\nR45x_remaining_text_blocks={remaining_blocks}\n')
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
