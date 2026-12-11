#!/usr/bin/env python3
"""R45r: reconcile reviewed socket ABI, panic and independent driver changes."""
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
assert len(before)==565
rules=r"""include/uapi/linux/sock_diag.h	concat	72c3cabd93cc3eb262a88cf0bb0a45925b345030154d5fde09e0fde5455db759	224a9531e822a707d8d33b7f7ae3c12cf9a74beb675c7ab31786763789d08f56	Keep vendor alias and native name for the same socket-destroy ABI value.
security/selinux/nlmsgtab.c	theirs	3832d0327c9af0615f78a44211f26a4b7727ae32ee6d7659ca6c704b0dddc377	e1642556c85df8778eb9098cdb5ec4d8785dd5211c431ed881baf5cd4f45e898	Use native name for same SELinux write permission without duplicate entry.
drivers/net/wireless/intel/iwlwifi/iwl-7000.c	theirs	0be59f525ceebfad10f892a623bb1113d78448b5c845e0608ea3dea430e65398	fa48224386639e295d012007173ce237ba22225b71a5f9e84c234b0f05dda326	Add 3168 firmware maximum and update 7265D; 7265 unchanged.
drivers/infiniband/hw/mlx5/cq.c	mlx5	17a74be551260c0a4ef3436d92bee7cd10f27b0ace16ec079f0d6cdba0500cc5	a1e9f077d3f8fcd484ef2689779e7b26c82d19178cbc5a121000b5386896abc3	Preserve pre-roundup bounds check while allowing existing native flag validation.
arch/x86/kernel/setup.c	concat	56605bfee7f27eedc5acb61a05c96dfa06f5d3a21eb74996fa1d93ada764ed71	49d302ade2c757d570fc3f5fad037fc945c2c616e012b5b4c70748c764074f0b	Keep vendor PAT fallback and add upstream max_possible_pfn initialization.
kernel/panic.c	concat	ff563ddd1717a24225fa01a133cb12f6e426833774b5188817b966acf619674b	13c4d5e7948f32f9dac2bf4170d3070a47cec23790cbb9b3a7071d54d34f395d	Keep vendor force-off hook and add native NMI panic handler and panic_cpu state.
include/net/inet_sock.h	concat	07148dcac2c36e93af6b504f8f8c0e26054a15d18f2a861bf1b4d14fc5946cf7	8642539a5e59e09c1882c73844d57db86c3ec5c7c48e24442d8f95ffdcf1c8a7	Preserve RCU request option helper and add independent L3 master binding helper.
net/ipv4/ip_input.c	fragment	b5ef40c352b1bb54b46686b2ed3e24ea2297e005e26561672c718c4eee4cc4d6	fbf6541d32f97656e87b24e41ec353acc462b1ff73d8c7047e8bdd68a0236873	Preserve L3 master ingress path, refresh IP header after handler, add upstream fragment exclusion for early demux.
include/uapi/linux/fs.h	concat	1d43c774d2ecc2d86b1e1ca89b7ad72b5d065f1b10dbc0a4e90c673d4b739890	baf37c563bcc71af25426a312a177112d16e5984d62b98b573563ed2b3a61336	Preserve Android verity ABI bit and add upstream EA inode and EOF blocks constants."""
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
    if kind=='theirs':v=t
    elif kind=='concat':
        assert path=='include/uapi/linux/fs.h' or not a.strip(),path
        v=o+t
    elif kind=='mlx5':
        prefix=b'\tif (attr->flags)\n\t\treturn ERR_PTR(-EINVAL);\n\n'
        assert o.startswith(prefix)
        v=o[len(prefix):]
    elif kind=='fragment':
        assert o.endswith(a)
        v=o[:-len(a)]+b'\tiph = ip_hdr(skb);\n\n'+t
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==9
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45r.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45r_staged_files={len(out)}\nR45r_reviewed_blocks={len(out)}\nR45r_remaining_conflicted_files={len(after)}\nR45r_remaining_text_blocks={remaining_blocks}\n')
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
