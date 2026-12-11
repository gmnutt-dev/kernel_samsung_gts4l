#!/usr/bin/env python3
"""R45q: reconcile reviewed driver fixes and build paths."""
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
assert len(before)==575
rules=r"""drivers/net/phy/smsc.c	smsc	ba4915ebad710dbafccf769e504577d13b6f9f1e9e31356ca0071f604ee62aa7	35041476a13da6cd2025515d38a4eb51a39a2c092e5de4a9399e40df7d923f5c	Move status-error return before the existing energy-detect condition; remove duplicate link branch.
arch/x86/kernel/cpu/mtrr/generic.c	ours	e8d11a82de5cd8e6cad6c698d60dfda6150cd1bba3c20d2042535303b1156db6	0898c67edacbae66caa15ad5f6f00dfd98d333bf6253c2b7d58ad4354ea5e6ba	Preserve more precise fixed-range availability check.
sound/pci/hda/patch_ca0132.c	ours	0468699535f01a0fc4a7b4b7e490795ffa307dc27a0e0c56395bb8bfdb199703	aa06923a895a08e482b2ce49ea69cfb221db5eb2f1c99b7dfc9f2098464a8ed9	The jack table lookup and block_report assignment already precede scheduling.
security/integrity/ima/ima_policy.c	ima	8e6faac956c0f45f9bcfa1db111df98f2c31079e247d6f802d430a6ed687454f	59834f90f8729cf290656e4ef4cb47fa2639d16a3217687f69b6f565380c8560	Add temporary policy list required by merged users; retain default rules pointer initialization.
net/bluetooth/mgmt.c	concat	71d2bf725157ef2294291732e870b7762ddd6a0f1e9e03c16e454b60a641c9a1	eb575bb5339d5a265f1cc75abe55d23a03d8226ee4d130ae963e41c9804551b2	Preserve input length validation and add independent advertising instance bounds check.
fs/inode.c	ours	d69ac38447a4fa3a77534035dcdc4a008d24bcaa3e43e99f84abbd03ebd17996	1a8f2971f6e800fe38bb56c5bb7dea469881bb240d3c5871961a8271009c5d51	Writeback fields already initialized; security allocation occurs later, avoid double allocation and obsolete out label.
drivers/gpu/ipu-v3/ipu-common.c	ipu	eb7236c0000ee45c572669c98f4666aab1de9df5b02abfc0b9844a200864ad3b	755cabb92e80772d70a9ba6c300636013784c1122c154366d74cd433c09f88b6	Preserve platform data node, remove premature dev.of_node assignment to match later modalias comment.
drivers/acpi/acpica/psopcode.c	ours	c1942a72cc0c18cec8d4f445d2c4b210fb3685f855641031df0d1515088ce5bd	9a09354143c07d956d5425647aa941f35c8ad00409b37fd21c2a8e9d9b275200	Preserve newer operand resolution flag; upstream only changes indentation.
drivers/gpu/drm/gma500/mdfld_dsi_output.c	gma	7ddec5b8a25028de0899bed8a8d64f94e47acd22767724fd486fedba6cb4f838	6b827c0433382b1c61c7c405d4445a61c31e5433f9b3b9b65aafe569f219e611	Keep vendor DPMS callback, remove obsolete save/restore fields already assigned to driver-specific base.
drivers/gpu/drm/i915/intel_hdmi.c	hdmi	b8c47fe96ac9498423d58d97b7633d6bac5a075324c0e073500d2889216a0e76	d30178304a9ab02e5862c1b0e906551601163aa61f1d9f715d09af42a6cda9c5	Remove stale force branch referencing nonexistent parameter; retain balanced power domain get/put around EDID read."""
out={}
records=[]
for line in rules.splitlines():
    path,kind,expected,result,reason=line.split('\t',4)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==1,path
    m=ms[0]
    o,a,t=m.groups()
    assert hashlib.sha256(b'\0'.join(m.groups())).hexdigest()==expected,path
    if kind=='ours':v=o
    elif kind=='theirs':v=t
    elif kind=='concat':
        assert not a.strip(),path
        v=o+t
    elif kind=='smsc':
        v=t
    elif kind=='ima':
        v=b'static LIST_HEAD(ima_temp_rules);\n'+o
    elif kind in ('ipu','hdmi'):
        v=o
    elif kind=='gma':
        v=o.splitlines(keepends=True)[0]
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    def once(data,x,y):
        assert data.count(x)==1,(path,x,data.count(x))
        return data.replace(x,y)
    if kind=='smsc':
        b=once(b,b'int err = genphy_read_status(phydev);\n\n\tif (!phydev->link && priv->energy_enable)',b'int err = genphy_read_status(phydev);\n\n\tif (err)\n\t\treturn err;\n\n\tif (!phydev->link && priv->energy_enable)')
    if kind=='ipu':
        b=once(b,b'\t\tpdev->dev.of_node = of_node;\n\t\tpdev->dev.parent = dev;',b'\t\tpdev->dev.parent = dev;')
    if kind=='hdmi':
        b=once(b,b'\tif (force) {\n\t\tintel_display_power_get(dev_priv, POWER_DOMAIN_GMBUS);\n\n',b'\tintel_display_power_get(dev_priv, POWER_DOMAIN_GMBUS);\n\n')
        b=once(b,b'\t\tintel_display_power_put(dev_priv, POWER_DOMAIN_GMBUS);\n\t}\n\n\tto_intel_connector(connector)->detect_edid',b'\tintel_display_power_put(dev_priv, POWER_DOMAIN_GMBUS);\n\n\tto_intel_connector(connector)->detect_edid')
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==10
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45q.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45q_staged_files={len(out)}\nR45q_reviewed_blocks={len(out)}\nR45q_remaining_conflicted_files={len(after)}\nR45q_remaining_text_blocks={remaining_blocks}\n')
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
