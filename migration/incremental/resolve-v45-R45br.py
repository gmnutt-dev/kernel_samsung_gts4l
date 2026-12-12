#!/usr/bin/env python3
"""R45br: reconcile snapshot allocation, terminal input, networking and hardware interfaces."""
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
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def digest(b):
    return hashlib.sha256(re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)).hexdigest()
def change(b,a,c):
    assert b.count(a)==1,a
    return b.replace(a,c)
# Explicit, individually reviewed conflict selections. All omitted blocks remain intact.
choices={
 'arch/x86/kernel/cpu/common.c':None,
 'drivers/mmc/host/renesas_sdhi_sys_dmac.c':None,
 'drivers/net/team/team.c':None,
 'drivers/infiniband/ulp/ipoib/ipoib_multicast.c':None,
 'fs/btrfs/ioctl.c':None,
 'drivers/tty/n_tty.c':None,
 'drivers/net/wireless/ath/ath10k/core.c':None,
 'drivers/net/wireless/ath/ath10k/wmi.c':None,
 'drivers/thermal/rcar_thermal.c':None,
 'include/net/cls_cgroup.h':None,
 'Documentation/cgroup-v2.txt':None,
}
clean_paths=[]
def transform(p,b):
    def resolve(m):
        o,t=m[1],m[3]
        if p=='drivers/net/team/team.c':
            if b'___team_compute_features' in o:return t.replace(b'static void __team_compute_features',b'static void ___team_compute_features')
            if b'vlan_features' in o:return o+b'\tnetdev_features_t enc_features = TEAM_ENC_FEATURES;\n'
            assert not o and b'NETIF_F_GSO_ENCAP_ALL' in t
            return t
        if p=='fs/btrfs/ioctl.c':
            if b'btrfs_root_refs' in o:return o+t
            if b'buf_limit' in o:return o.replace(b'16 * 1024 * 1024',b'SZ_16M')
            assert o==b'\tret = -EISDIR;\n' and b'BTRFS_INODE_NODATASUM' in t
            return b''
        if p=='drivers/tty/n_tty.c':
            if b'zero_buffer' in o and b'static inline int tty_copy_to_user' in o:
                return o[:o.index(b'static inline int tty_copy_to_user')]+t
            if o==b'\tint retval;\n':
                return b'\tsize_t first = min_t(size_t, n, N_TTY_BUF_SIZE - tail);\n\tu8 *from = read_buf_addr(ldata, tail);\n\tint retval;\n'
            assert b'is_eof' in o and b'zero_buffer' in o
            return o
        return o
    out=pat.sub(resolve,b)
    if p=='drivers/tty/n_tty.c':
        out=change(out,b'\ttty_audit_add_data(tty, from, n, ldata->icanon);\n\tretval = copy_to_user(to, from, n);\n\tif (!retval)\n\t\tzero_buffer(tty, from, n);\n\treturn retval;',b'\ttty_audit_add_data(tty, from, first, ldata->icanon);\n\tretval = copy_to_user(to, from, first);\n\tif (retval)\n\t\treturn retval;\n\tif (n > first) {\n\t\ttty_audit_add_data(tty, ldata->read_buf, n - first, ldata->icanon);\n\t\tretval = copy_to_user((u8 __user *)to + first,\n\t\t\t\t      ldata->read_buf, n - first);\n\t\tif (retval)\n\t\t\treturn retval;\n\t}\n\t/* Canonical reads do not advance read_tail on copy failure. */\n\tzero_buffer(tty, from, first);\n\tif (n > first)\n\t\tzero_buffer(tty, ldata->read_buf, n - first);\n\treturn 0;')
        assert out.count(b'tty_copy_to_user(tty, *b, tail, n)')==1
    if p=='drivers/net/wireless/ath/ath10k/core.c':
        out=change(out,b'\t}\n\n\tath10k_debug_print_board_info(ar);\n',b'\t}\n')
        assert out.count(b'ath10k_debug_print_board_info(ar);')==1
    if p=='drivers/net/wireless/ath/ath10k/wmi.c':
        assert out.count(b'.pull_echo_ev = ath10k_wmi_op_pull_echo_ev,')==5
    if p=='drivers/infiniband/ulp/ipoib/ipoib_multicast.c':
        assert out.count(b'init_completion(&mcast->done);')==1
    if p=='fs/btrfs/ioctl.c':
        assert out.count(b'pending_snapshot = kzalloc(sizeof(*pending_snapshot), GFP_NOFS);')==1
        assert out.index(b'pending_snapshot = kzalloc')<out.index(b'atomic_inc(&root->will_be_snapshoted);')
    if p=='drivers/net/team/team.c':
        assert out.count(b'static void ___team_compute_features(')==out.count(b'static void __team_compute_features(')==1
    if p=='arch/x86/kernel/cpu/common.c':
        assert out.count(b'c->x86_capability[CPUID_6_EAX] = cpuid_eax(0x00000006);')==1
    return out

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==193
# The native snapshot allocation requires the matching transaction fields.
snapshot=pathlib.Path('fs/btrfs/transaction.h').read_bytes().split(b'struct btrfs_pending_snapshot {',1)[1].split(b'};',1)[0]
assert re.search(rb'struct btrfs_root_item\s*\*root_item;',snapshot)
assert re.search(rb'struct btrfs_path\s*\*path;',snapshot)
records=[];out={};complete=set();clean_out={};blocks=0
for p in sorted(choices):
    b=pathlib.Path(p).read_bytes();ms=list(pat.finditer(b))
    o=transform(p,b);left=len(list(pat.finditer(o)))
    assert b!=o,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',o))==left,p
    assert len(ms)-left==(len(ms) if choices[p] is None else len(choices[p])),p
    records.append((p,len(ms),left,','.join(':'.join((s,*v)) for s,v in sorted(before[p].items())),hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest(),digest(b),digest(o)))
    blocks+=len(ms)-left;out[p]=o
    if left==0:complete.add(p)
for p in sorted(clean_paths):
    b=pathlib.Path(p).read_bytes();o=clean_transform(p,b)
    assert b!=o and p not in before and not pat.search(b) and not pat.search(o),p
    entry=git('ls-files','-s','--',p).decode().strip().split()
    assert len(entry)==4 and entry[0]=='100644' and entry[2]=='0' and entry[3]==p,p
    assert git('hash-object',p).decode().strip()==entry[1],p
    records.append((p,0,0,'clean','-',digest(b),digest(o)))
    clean_out[p]=o
manifest='\n'.join('\t'.join(map(str,r)) for r in records)+'\n'
assert hashlib.sha256(manifest.encode()).hexdigest()=='b8e56279600457d75138276890654454999a7d9bed2788d7d212a4aabbe53a23','R45br aggregate source/index/output identity mismatch'
assert len(out)==11 and len(complete)==11 and blocks==27 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45br.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==182 and remaining_blocks==811,(len(after),remaining_blocks)
summary=(f'R45br_staged_files={len(complete)}\nR45br_partial_files={len(out)-len(complete)}\nR45br_reviewed_blocks={blocks}\nR45br_clean_duplicate_files={len(clean_out)}\nR45br_remaining_conflicted_files={len(after)}\nR45br_remaining_text_blocks={remaining_blocks}\n')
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
