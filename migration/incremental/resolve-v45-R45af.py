#!/usr/bin/env python3
"""R45af: reviewed zram backend deletions, DRM ABI and architecture reconciliations."""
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
    assert k=='ours'
    return pat.sub(lambda m:m.group(1),b)

before=index()
assert len(before)==420
rules=r"""drivers/scsi/hpsa.c	ours	1	e911055ec5b49f1c676bbe4463ca9ee04114035f9106bb5ad8f3174dae9b3c0f	3b05eff51828d362ddc54fcc49ec44865ea2ae48151ee0e01b94377c551e5379	Preserve newer spare-device filtering; hpsa_skip_device explicitly exempts enclosures as upstream requires.
arch/x86/kernel/paravirt.c	ours	2	03faf2fcbb83c44daa32b713cd4505b2951277230da1f772b7278f907f798251	d91177bdec9783b09825afa60ea7f108e5d058d89733f4133e639ad5364e9424	Preserve vendor usergs_sysret32 entry matching existing paravirt_types.h member.
arch/arm/mach-omap2/sleep34xx.S	ours	1	40a01963b1866ab7167f3ffab55b87b738bac3207dec0bea8ea0bc8b06625fd4	f5201a1058950125fc7d59f401e293d85721e2825e5ca467532bf5565d4ed8fa	Preserve newer secure RAM call accepting physical parameter address rather than relocated embedded parameters.
arch/mips/loongson64/loongson-3/hpet.c	ours	2	cfd38b431ab290184876a8927366bc4fbe00c844f07879366dfe8dfeaf9ee14d	5be4614b02ba5ace8fa6279fec1e69d77cb730b6b89f61a653ba002c36d3c09e	Preserve later HPET timing constants and signed counter delta.
arch/arm/include/asm/kvm_arm.h	ours	1	ba4eb35580a53a029d9b938b6d1102defb54244b7f903e052a21acc54904b1f0	1ad4f18c3ff205f56f8b2c9021ecdfa718cb78e0f2a09a67d165e0fc6e9e051f	Retain vendor VTTBR base mask and variable VMID width; avoid restoring older VTTBR shift.
include/uapi/drm/msm_drm.h	ours	2	141e70fc73c9e56406e8fd0983e54fdbf6e7c6853a6f1c498a67074431ca5726	50f4fe881a8c36292c7a1ea45eafb14d01fb1b26887e4bfdb44c6bb9dc376a48	Preserve vendor SDE header and C++ compatibility without changing ioctl layout."""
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
assert len(out)==6 and blocks==9
# Resolve modify/delete conflicts without resurrecting retired private backends.
deleted={
    'drivers/block/zram/zcomp_lz4.c':('f2afb7e988c3776fa557e9fa4a4945e9d55f0b29','0110086accba820402a24c2d3dfae2618c293089','b87dfa9832ee7bc4588dc3e1a3d5754a09a4abe2338c8c061918afa594694465'),
    'drivers/block/zram/zcomp_lzo.c':('da1bc47d588e94c9843966c3bb9295515187d79d','ed7a1f0549ecfe354726b244c42497e464be4ba4','c6e691bb0d8e306ac2a0cc4b09d30d8795cdf732a7cad319320325ede35e87a6'),
}
makefile=pathlib.Path('drivers/block/zram/Makefile').read_bytes()
assert b'zcomp.o' in makefile and b'zram_drv.o' in makefile
for path,(base,upstream,sha) in deleted.items():
    assert before[path]=={'1':('100644',base),'3':('100644',upstream)},path
    assert hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()==sha,path
    assert pathlib.Path(path).with_suffix('.o').name.encode() not in makefile,path
    records.append((path,'keep-vendor-deletion',0,sha,'DELETED','Private backend replaced by crypto compression; not referenced by merged Makefile.'))
for path in deleted:
    subprocess.run(['git','rm','-f','--',path],check=True)
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)-set(deleted)
assert all(not pathlib.Path(path).exists() for path in deleted)
with (report/'resolved-files-R45af.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45af_staged_files={len(out)+len(deleted)}\nR45af_deleted_files={len(deleted)}\nR45af_reviewed_blocks={blocks}\nR45af_remaining_conflicted_files={len(after)}\nR45af_remaining_text_blocks={remaining_blocks}\n')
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
