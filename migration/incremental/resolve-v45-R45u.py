#!/usr/bin/env python3
"""R45u: reviewed DMA, graphics, network and perf resolutions."""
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
def transform(b,kind):
    def resolve(m):
        o,a,t=m.groups()
        if kind=='ours':return o
        if kind=='theirs':return t
        if kind=='cherry':return t+o.split(b'\n',1)[1]
        if kind=='perf':return o.replace(b'\n\n\tif (!addr)\n',b'\n\tint ret;\n\n\tif (!addr || kernel == NULL) {\n\t\tdso__put(kernel);\n')
        if kind=='batman':return o.replace(b'tt_global_entry->common.flags',b'common->flags')
        raise ValueError(kind)
    out=pat.sub(resolve,b)
    if kind=='perf':
        x=b'\t\tdso__put(kernel);\n\t\treturn -1;\n\n\tret = __machine__create_kernel_maps'
        assert out.count(x)==1
        out=out.replace(x,b'\t\tdso__put(kernel);\n\t\treturn -1;\n\t}\n\n\tret = __machine__create_kernel_maps')
    return out

before=index()
assert len(before)==526
rules=r"""arch/x86/kernel/vm86_32.c	ours	1	08f72698a815c1768153edf40e39c35a2a2026ad0c487f5e4e2e10ddfe831b5e	ca4c02bb20081ed75fc9e7ac3899486500f1666b25badefb52be905248d355cd	Retain newer static_cpu_has interface.
fs/btrfs/disk-io.c	ours	1	7e9900fe3f356020c06d6bd4f13362fb5ddb96904450f17bbad56e6fa80e579a	f7794e0cd598c96abd0d953ede68ea67539bd5d5027ce10983b49b3f3340b023	Retain newer static_cpu_has interface for SSE4.2.
drivers/gpu/drm/i915/intel_display.c	cherry	1	d39db31ded2b8f8736968dbf04459ecc48fe057c6d83b4dba681879f6847cfab	df90a7352536a765e85d593edda8588e4f3192a8b75d95227896e1eac657f375	Include Cherryview in port probing while preserving local port detection variables.
tools/perf/util/machine.c	perf	1	d5069609666f29c5f0acf426222e90f3f93822bb5121b900815e5df5d67445e7	82ec2d3a4a6c06b25d56ae00bac7d2722adb098f2b83ab6f470ad31f66d7ef89	Preserve kallsyms helper, declare ret and release kernel DSO on early error.
drivers/scsi/g_NCR5380.c	theirs	1	d5ed50ec9300eb6f04da927a62af207384f15e2b3c972e29fdf17256361c23c7	66538316d8bb0649f24299285023e8479a31f3a2c84c154099f751f8e80e3653	Use configured controller status register, matching surrounding accesses.
sound/soc/samsung/s3c2412-i2s.c	ours	2	08c5e3093d2e99595c0f9c467ccccdff1462f58d897a7ddcf83ce692426763c3	ee5025da3990e11154c78803d61599dfe6eca16bae5c14e166c10adc9636dd78	Preserve slave DMA ID and channel names with vendor DMA structure.
sound/soc/samsung/s3c24xx-i2s.c	ours	2	08c5e3093d2e99595c0f9c467ccccdff1462f58d897a7ddcf83ce692426763c3	b909fb5b4eebd1b3dcad0dc40f222dcbc5bfb58b368ab42863f8bf86931f5409	Preserve slave DMA ID and channel names with vendor DMA structure.
drivers/net/ipvlan/ipvlan_main.c	theirs	1	1b7ccdc960bae12633a607025f20bd0890597b2c01ae03d65eb5211458bcef6b	eaeb6f0eac484db853b4bb9cb0b24539de0ddd689e354cda5a1cba4bc4d0e1d8	Restrict advertised TX checksum features to native hardware checksum, matching always-on feature mask.
net/batman-adv/translation-table.c	batman	1	fdfa63c613cf47a04bb8da80ec2cdb0cadc5c811d2fae3e0ddebd96d9e8ef1e8	e21bb5c703fd5d15275e30c375a8a5b1c12cc9625f6c0ccab09da810510e1771	Use common alias while preserving multicast guard and sync flag mask.
Documentation/cgroup-v1/00-INDEX	ours	1	1889c6a9439e88e2fe3a89d9f5ff23928e3ebe16c0f786fa7abdf035081a13e0	11391edd8a46b32ef9538671b076654ecc1a994a27a3b7e7f3e56043c17c06c3	Keep vendor removal of obsolete resource counter and relocated unified hierarchy documentation."""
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
assert len(out)==10 and blocks==12
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45u.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45u_staged_files={len(out)}\nR45u_reviewed_blocks={blocks}\nR45u_remaining_conflicted_files={len(after)}\nR45u_remaining_text_blocks={remaining_blocks}\n')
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
