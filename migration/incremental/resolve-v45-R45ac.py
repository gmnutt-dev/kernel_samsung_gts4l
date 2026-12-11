#!/usr/bin/env python3
"""R45ac: reviewed zram compression, kernfs, tick and driver resolutions."""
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
    def once(b,x,y):
        assert b.count(x)==1,(x,b.count(x))
        return b.replace(x,y)
    def resolve(m):
        o,base,t=m.groups()
        if k=='theirs':return t
        if k=='mlx':return once(o,b'reserved_1',b'reserved_at_8')
        if k=='zcomp' and b'__get_free_pages' in o:return once(o,b'GFP_KERNEL | __GFP_ZERO',b'flags | __GFP_ZERO')
        return o
    b=pat.sub(resolve,b)
    if k=='zcomp':b=once(b,b'zcomp_strm_alloc(comp);',b'zcomp_strm_alloc(comp, GFP_KERNEL);')
    if k=='tick':b=once(b,b'#if defined(CONFIG_NO_HZ_COMMON) || defined(CONFIG_HIGH_RES_TIMERS)\n/*\n * The time, when the last jiffy update happened. Protected by jiffies_lock.\n */\nstatic ktime_t last_jiffies_update;\n',b'#if defined(CONFIG_NO_HZ_COMMON) || defined(CONFIG_HIGH_RES_TIMERS)\n')
    return b

before=index()
assert len(before)==446
rules=r"""drivers/block/zram/zcomp.c	zcomp	4	22466d0d25adb45b2f71baaacceb3436ec69f89964019fce924128370ac2fa16	8a17d4cc4dd72b8c66b091452594b162482d37bbe72ac80e0d4c0c812c6a91c1	Keep crypto compression and per-CPU streams; propagate allocation flags to buffer and pass GFP_KERNEL at CPU preparation.
drivers/block/zram/zcomp.h	ours	1	ed6515c1d7db21b29ffa0837eb1927a7a879725e9976cdb26dfb46d2db77dca5	855524ee91f33b1554e8a511940ccdae800e5e7b1b753fe946d9492776c3058e	Keep crypto transform and per-CPU stream declarations matching zcomp.c.
net/ipv6/reassembly.c	ours	1	0e6f31f8807b9e1df73c5e55656d7d8567a3d5e7f2c612340b29b5f2c1190635	c8e0c65bf3eaaa09aae44852f8db08bdb908c86d2856906ddbfbc89350501457	Keep relocated rhashtable-based fragment initialization and avoid second inet_frags_init.
fs/kernfs/dir.c	ours	1	c8d1054a31dfc4128b578e71346c0f9082f42f2a556b4bf23409d6aeef4aa943	0d41f40bbc4ec648cd42150ad7524ede1e303b7372bc78e17c0b935b9ae57576	Keep later cyclic IDR and generation tracking, with unaccounted GFP_KERNEL preload.
include/linux/mlx5/mlx5_ifc.h	mlx	1	6bc9ff1291cf59ab0dc5ac43176bec8dd25930026ea59fdfd4350f51c7ca941b	8deabf2b64f1d4579397bc88fa8c2a9cbc2870ff1d1582b256658f3e7db89584	Preserve later 16-bit buffer size layout while adopting upstream reserved-field naming.
drivers/net/ethernet/freescale/fec_main.c	ours	1	93e964df15bee88ae6c0cc4e33e1b3005e506348146b49914656c68d4b882f8d	0e4c26b4140519c39662b2a662452b108bc707c5ee60839e16d9305def3bda23	Retain vendor unconditional MAC reprogramming and existing upstream type casts.
arch/s390/include/asm/elf.h	ours	1	cf0669986f48b383a6aa9963e9cd4ce3d893fa044dc468381b05bb591442eeb1	d6dd01f0a7a7422da1185ddfc4115401f8d177d134d0cf569441a5aec3d33631	Preserve later fixed PIE base and existing is_compat_task conversion.
drivers/tty/serial/8250/8250_mtk.c	theirs	1	7eb68e5837dd84ce8820d63132cb9cce3af1514f9e503d3730f590908a04262d	9ea25cd2b1927ff6abb5ff95ed8fa63075e8f3c8abd03e316cfb7bc8b60ad7f0	Remove unused remove callback; driver already builtin with bind attributes suppressed.
kernel/time/tick-sched.c	tick	1	ca69bce4bcff079f6ca07adce1336d6220b6b60474fd47d8bee7cc0a21549603	3b2504619ae730c5cba6e77e1601f9794a5522650c808a07d1d69c8d1c8e1f68	Keep vendor CPU tick save/restore and jiffy timestamp helper; remove duplicate last_jiffies_update declaration."""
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
assert len(out)==9 and blocks==12
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45ac.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45ac_staged_files={len(out)}\nR45ac_reviewed_blocks={blocks}\nR45ac_remaining_conflicted_files={len(after)}\nR45ac_remaining_text_blocks={remaining_blocks}\n')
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
