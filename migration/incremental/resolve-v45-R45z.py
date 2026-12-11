#!/usr/bin/env python3
"""R45z: reviewed overlayfs locking, syscall ABI, ARM PMU and driver resolutions."""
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
        if k=='theirs':return t
        if k=='ovldir':return o.replace(b'mutex_lock_nested(&dir->i_mutex, I_MUTEX_PARENT)',b'inode_lock_nested(dir, I_MUTEX_PARENT)').replace(b'mutex_unlock(&dir->i_mutex)',b'inode_unlock(dir)')
        if k=='ovlinode':return o.replace(b'mutex_lock(&upperdentry->d_inode->i_mutex)',b'inode_lock(upperdentry->d_inode)').replace(b'mutex_unlock(&upperdentry->d_inode->i_mutex)',b'inode_unlock(upperdentry->d_inode)')
        if k=='open':return o.replace(b'mutex_unlock(&dentry->d_inode->i_mutex)',b'inode_unlock(dentry->d_inode)').replace(b'mutex_unlock(&inode->i_mutex)',b'inode_unlock(inode)')
        if k=='pmu':return o+t if not base else o
        if k=='ixgbe':return o.replace(base,b'') if b'#include "ixgbe_model.h"' in o else o
        if k=='syscalls':return t+o if not base else o
        raise ValueError(k)
    out=pat.sub(resolve,b)
    if k=='ixgbe':assert out.count(b'#include <net/vxlan.h>')==1
    if k=='pmu':assert out.count(b'"arm,cortex-a72-pmu"')==1
    if k=='syscalls':assert out.count(b'#define __NR_copy_file_range 285')==1
    if k.startswith('ovl') or k=='open':assert b'->i_mutex' not in out
    return out

before=index()
assert len(before)==475
rules=r"""sound/soc/sh/rcar/ssi.c	theirs	1	9f66382fa1b58beab3947f5bcf76b98ab4d967b9394c4f904410e671d60f3870	b5a10a4aa94c78dbc0e0ee48cb2f72aa2a57424a1322ad022ae238ae75095efa	Restore SSI user count increment; PDTA already set in rsnd_ssi_config_init.
arch/s390/mm/mmap.c	ours	3	6e0e58694a1a957670e19af120fd7e642def7311d635d994901aa6363f88d8c9	fa553721d7c9df80b75281dfa8de75b5f13f981d2e2979a4c2d7ef6d7d1f7a6a	Match newer single-argument crst_table_upgrade preserved in R45o.
arch/tile/kernel/ptrace.c	ours	1	40844fbfd0292173c11f71457b9f5923f3abfcb731ecb3e0a9e165224a5a2daa	43ac0ebbfac6f84c4b4895fde18014975d086c548262d265ea48b7d1cb8b52e9	Preserve vendor seccomp data argument and context tracking exit.
fs/overlayfs/dir.c	ovldir	2	1363fb7e7c6c1d73eb1224faaa5154e30b6514e2eb93b8d21195bd708a8c358a	8573e3feb4f1d149da66681e182c0d788e7e91d1eb687841a8ef244fd71173cb	Preserve lookup failure path and conditional d_drop while using inode lock wrappers.
fs/overlayfs/inode.c	ovlinode	2	935aeb0e88b2dc03a91c18f5d985bce95ec9e85b9fb58ec632b90eb0e4bf78a9	fac07cf959888c63e9f17ce9eac3f93f0cbbcb912b50d3dda5470d68a36df671	Preserve mode clearing and conditional attribute copying with inode lock wrappers.
fs/open.c	open	2	5f0dbbe6071e804c141266917d0a1fe96ff404b8a6a5f0f7f1ad02dd499329dc	63e3250ade9b2dcc5a8bff663ee0ef8861c5bcdcaba64954fead8600339dd075	Preserve mount-aware notify_change2; match already merged inode_lock.
drivers/perf/perf_event_armv8.c	pmu	2	587442b990a48690de10f93cd5d05f7a3ea3ce8c2841d929eafca14ef216e07f	ab1170335539a9595ce3d35caf8a8b1b39af00d5a69106744d1ddb182a021561	Preserve Qualcomm PMU reset/user access policy and add Cortex-A72 registration for existing initializer.
drivers/net/ethernet/intel/ixgbe/ixgbe_main.c	ixgbe	2	2f95d2df5fc7f4769504411765feb7e6b533f088d3f22d84939fcdef551543b6	d226a7a7ee0f8bc4b1784af6b260f26a72e74f413ddd84d077b3d77db2ffee3d	Keep model header and TC offload; remove duplicate VXLAN include.
include/uapi/asm-generic/unistd.h	syscalls	2	0deed08c4fecd8571d75620aa16c88be18e1397c7abf6c782df1ca360709e524	6535ae63b13888f3ecd84456dd2a114ece9048c98c0375e074b24604662fd082	Add native copy_file_range number 285 without losing later syscall numbers or maximum 442.
drivers/s390/cio/chsc.c	ours	3	83f6b720fb9f1526c708300c351018c2757beca8a9d8f46977d4f379a77bb53c	0aeba89c4c56dee55f98351a9ce79e17e58fea2e64a4ac8e7319d0717ce83ae8	Preserve IRQ save/restore and existing capability guard; avoid duplicate check.
drivers/hid/hid-debug.c	ours	2	ed02b3b84b3e2084550365b7173cc0d1c4fd6e1f6acd2b0514bc3a39850286a6	06c1550dcda1cab6675277610495bf3c98802ef1980ef23fcbc3522123e6a1b4	Preserve newer FIFO implementation in place of obsolete ring-buffer loop.
include/net/udp.h	ours	2	f9a1bd5ffc121a83f618a6f1a7f4ff169e0b1847f0a2a19febdc92ef7ae8c0f5	5c6e243aed77a3415558aa31f23b7daaa2e52c65e856420e1747a0b252224e31	Preserve sdif parameter and skb argument consistent with earlier UDP diagnostic resolution."""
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
assert len(out)==12 and blocks==24
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45z.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45z_staged_files={len(out)}\nR45z_reviewed_blocks={blocks}\nR45z_remaining_conflicted_files={len(after)}\nR45z_remaining_text_blocks={remaining_blocks}\n')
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
