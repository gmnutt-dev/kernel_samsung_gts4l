#!/usr/bin/env python3
"""R45ce: reconcile duplicate UDP implementations, mesh neighbour lifetimes and futex keys."""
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
choices={
 'net/ipv4/udp.c':None,
 'net/ipv6/udp.c':None,
 'net/batman-adv/originator.c':None,
 'net/batman-adv/types.h':None,
 'net/batman-adv/bridge_loop_avoidance.c':None,
 'kernel/futex.c':{1,2,3,4,5},
 'kernel/events/core.c':{5},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='net/batman-adv/originator.c':
            if i==6:return o+t
            return t if i in (1,2,3,5,7,8) else o
        if p=='net/batman-adv/types.h':
            # Keep the new single-hop diagnostic callback, not the removed
            # legacy destructor which dereferenced the parent originator.
            return t.splitlines(keepends=True)[0]
        return o
    out=pat.sub(resolve,b)
    if p in ('net/ipv4/udp.c','net/ipv6/udp.c'):
        a=b'\tbool select_ok = true;\n'
        assert out.count(a)==2
        out=out.replace(a,b'')
        expected={'net/ipv4/udp.c':'5dbe1ccd9a93680605e226fbae104a81f5acd407','net/ipv6/udp.c':'ede1fc66eb1aa0c43996c4b254bbfba1f61e90c5'}[p]
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()==expected
        assert b'udp_portaddr_for_each_entry_rcu(sk, &hslot2->head)' in out
        assert b'select_ok' not in out
    if p=='net/batman-adv/originator.c':
        a=b'\thlist_add_head(&hardif_neigh->list, &hard_iface->neigh_list);'
        assert out.count(a)==1
        out=out.replace(a,b'\thlist_add_head_rcu(&hardif_neigh->list, &hard_iface->neigh_list);')
        for a in (b'batadv_hardif_neigh_release(struct batadv_hardif_neigh_node *hardif_neigh)',b'void batadv_hardif_neigh_free_ref(',b'int batadv_hardif_neigh_seq_print_text(',b'static void batadv_neigh_node_release(',b'static void batadv_orig_node_release(',b'static void batadv_orig_ifinfo_release('):assert out.count(a)==1,a
        assert b'spin_unlock_bh(&orig_node->neigh_list_lock);\n\n\tif (hardif_neigh)\n\t\tbatadv_hardif_neigh_free_ref(hardif_neigh);\n\treturn neigh_node;' in out
        assert b'batadv_hardif_neigh_free_ref(hardif_neigh);\n\t\tbatadv_hardif_neigh_free_ref(hardif_neigh);' in out
        assert b'atomic_inc(&hardif_neigh->refcount);' in out
        assert b'last_candidate = orig_node->last_bonding_candidate;' in out and b'batadv_orig_node_vlan_free_ref(vlan);' in out
        assert b'bat_priv->bat_algo_ops->bat_neigh_print(bat_priv, seq);' in out
    if p=='net/batman-adv/types.h':
        assert out.count(b'void (*bat_neigh_print)(')==1
        assert b'(*bat_neigh_free)' not in out
    if p=='net/batman-adv/bridge_loop_avoidance.c':
        assert out.count(b'old_backbone_gw->crc ^= crc16(0, claim->addr, ETH_ALEN);')==2
        assert out.count(b'batadv_claim_free_ref(claim_removed_entry);')==1
        assert b'claim->backbone_gw = NULL;' in out
    if p=='kernel/futex.c':
        start=out.index(b'get_futex_key(u32 __user *uaddr,');end=out.index(b'\n}\n',start)+3
        fn=out[start:end]
        assert not pat.search(fn)
        assert b'key->shared.i_seq = get_inode_sequence_number(inode);' in fn
        assert b'if (READ_ONCE(page_head->mapping) != mapping)' in fn
        assert b'lock_page(page_head);\n\t\tshmem_swizzled = PageSwapCache(page_head) || page_head->mapping;\n\t\tunlock_page(page_head);' in fn
        assert b'out:\n\tput_page(page_head);\n\treturn err;' in fn
    if p=='kernel/events/core.c':
        start=out.index(b'find_lively_task_by_vpid(pid_t vpid)');end=out.index(b'\n}\n',start)+3
        assert b'ptrace_may_access' not in out[start:end]
        assert out.count(b'if (!ptrace_may_access(task, PTRACE_MODE_READ_REALCREDS))')==1
        assert b'err = mutex_lock_interruptible(&task->signal->cred_guard_mutex);' in out
    return out

before=index()
assert len(before)==124
assert b'u64 i_seq;' in pathlib.Path('include/linux/futex.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='55ddb84905848fe8443dd82fb50f7389bb11d07e6ee86e6c18644e6b74bb5675','R45ce aggregate source/index/output identity mismatch'
assert len(out)==7 and len(complete)==5 and blocks==45 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45ce.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==119 and remaining_blocks==497,(len(after),remaining_blocks)
summary=(f'R45ce_staged_files={len(complete)}\nR45ce_partial_files={len(out)-len(complete)}\nR45ce_reviewed_blocks={blocks}\nR45ce_clean_duplicate_files={len(clean_out)}\nR45ce_remaining_conflicted_files={len(after)}\nR45ce_remaining_text_blocks={remaining_blocks}\n')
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
