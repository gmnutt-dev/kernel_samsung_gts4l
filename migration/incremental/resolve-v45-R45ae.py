#!/usr/bin/env python3
"""R45ae: reviewed F2FS GC, overlayfs xattrs, Btrfs accounting and xHCI resolutions."""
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
        if k=='udf':return o.replace(b'mutex_unlock(&inode->i_mutex)',b'inode_unlock(inode)')
        if k=='xhci':
            if b'XHCI_MISSING_CAS' in o:
                assert not base
                return o+t
            if b'SSIC_PORT_CFG2' in o:return t
        return o
    out=pat.sub(resolve,b)
    if k=='xhci':
        start=out.index(b'\n\t\t\t/* Mark SSIC port as unused(suspend) or used(resume) */')
        end=out.index(b'\n\t\t}\n\t}\n}',start)
        out=out[:start]+out[start:end].replace(b'\n\t',b'\n')+out[end+len(b'\n\t\t}'):]
        assert out.count(b'for (i = 0; i < SSIC_PORT_NUM; i++)')==1
    return out

before=index()
assert len(before)==427
rules=r"""fs/btrfs/super.c	ours	1	6fbec16dcf6d018da6b7e70705fc9aae93f33601161e352a7f0674a9f3220233	eded1506c47fe2f26e8701984544d08c6260db2ea5440bbcd5557c0877717fa7	Keep later free-metadata underflow guard and mixed-profile/full-space checks.
fs/overlayfs/copy_up.c	ours	2	2449025a2e9d33b93d307ea7d9197a3850436eb5b4b3162b35b28e25658ece3c	a021277bcfb26f4bf840ef8f2861572e0bf32b4b9424b4743883a6fdd85b00fe	Keep bounded xattr iteration, private attribute filtering and existing dynamic value resizing.
fs/f2fs/gc.c	ours	5	6518e40ea960a3f04b9461856e5333ebfab8d065d1da921486c26232a8088409	dd7be1e4a27c714b5f72aece4f29aab1f066542574ac8a4dc01e14aa671cbfd0	Preserve Samsung power-aware GC policy, AT_SSR, greedy cost scaling and newer checkpoint error handling.
fs/udf/file.c	udf	2	c562ff8b56e7f79caaf71d0f73c31a37f740c6561b9bd29d374cf939498a51d3	720daebf5a426c465212f3e2b200749657e07a15ceca454a53c4c3885dbe2fa4	Preserve actual-length accounting after write; use upstream inode_unlock on both paths.
drivers/usb/host/xhci-pci.c	xhci	3	12c9610927377009030ee10c05d66df621c21ca31ceb3cd80b511555d8277d08	b3ce5d8f2baed5f2c972b69d123967ee3a19aae9dcf9ccbb82d8a36cf35318fe	Retain later Intel quirks, add Cherryview SSIC quirk and eliminate duplicated port loop.
drivers/net/ethernet/intel/i40e/i40e_main.c	ours	1	3cdfb376742a7803c5b561985b2edd196bbc7dae7563daeb8aecddb9ce1b0850	f707301b9127ad44fe81b565992c3db7c342975412cb45fb1a7ef58b7563c55d	Retain worker scheduling for filter changes rather than older synchronous application.
lib/list_debug.c	ours	1	6af4485c6cdb6cccdc1d4feda3e12e89b7affd58e0f9549c08786a824b2a4a65	355931126ed0f93728d52ce0198d1c097422684cfb78d529da311b3578a32c2b	Preserve newer validity-only function and corruption rejection; do not restore obsolete list mutation."""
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
assert len(out)==7 and blocks==15
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45ae.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45ae_staged_files={len(out)}\nR45ae_reviewed_blocks={blocks}\nR45ae_remaining_conflicted_files={len(after)}\nR45ae_remaining_text_blocks={remaining_blocks}\n')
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
