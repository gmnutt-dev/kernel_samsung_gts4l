#!/usr/bin/env python3
"""R45e: reconcile memblock and pressure-accounting dependency groups."""
import collections,csv,hashlib,pathlib,re,subprocess,sys,zipfile
vendor,old,new=sys.argv[1:4]
stage,report=map(pathlib.Path,sys.argv[4:])
def git(*args):
    return subprocess.check_output(['git',*args])
def index():
    d=collections.defaultdict(dict)
    for e in git('ls-files','-u','-z').split(b'\0'):
        if not e: continue
        m,p=e.split(b'\t',1)
        mode,oid,slot=m.decode().split()
        d[p.decode('utf-8','surrogateescape')][slot]=(mode,oid)
    return d
def digest(b):
    # Synthetic commit ID alone varies; verify all remaining bytes.
    b=re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)
    return hashlib.sha256(b).hexdigest()
def once(b,a,c):
    assert b.count(a)==1,(a,b.count(a))
    return b.replace(a,c,1)
def original(p):
    return git('show',vendor+':'+p)
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def blocks(b,choices):
    ms=list(pat.finditer(b))
    seen=set()
    for m in reversed(ms):
        h=hashlib.sha256(b'\0'.join(m.groups())).hexdigest()
        if h not in choices:continue
        assert h not in seen
        seen.add(h)
        value=choices[h](m)
        b=b[:m.start()]+value+b[m.end():]
    assert seen==set(choices),(seen,set(choices))
    return b
before=index()
assert len(before)==825
hashes={
 'mm/memblock.c':'7a7ab84901e3fe379ed2f343c5752b374cc197344693f454cafbb4bcad286740',
 'include/linux/memblock.h':'ce0989eb1a0a66752129f371879a0850e607fd3d319fd8888cead75a76d19bc2',
 'mm/util.c':'54de1cf89825cf48cb7d7e1dfd25d91b5bd6d0b54dc32e67006e9bf2beb6c045',
 'mm/vmpressure.c':'c31666acb6b3f5611830e1e9da94fe2e0c560ed8116cebd895a3909747dc4bc1',
 'include/linux/vmpressure.h':'6852db55edb0523a921d04a21f06fed223f3078bd66b848eb5d4f7715448914e',
 'mm/vmscan.c':'9c9bedbc420d33dc8745199cfa42b2d17ddb74d51db83be8dc479d0114a3be98',
 'include/linux/memcontrol.h':'62470f160523638fca9551ee95e55f0221f1420e57a56b3653231515434c4f9b',
}
data={}
for p,h in hashes.items():
    assert set(before[p])=={'1','2','3'},p
    b=pathlib.Path(p).read_bytes()
    assert digest(b)==h,(p,digest(b),h)
    data[p]=b
out={}
# Memblock: preserve vendor seqlock-wrapped search and reverse iterator.
# Upstream loop refactor and bool APIs are already partly merged.
p='mm/memblock.c'
out[p]=blocks(data[p],{
 'e6e748c6a8455928234838c6ed85d1e3eb0ecfd4117e83b70ddcd97821b0c173':
 lambda m:once(m[1],b'int __init memblock_is_reserved(',b'bool __init memblock_is_reserved(')
})
p='include/linux/memblock.h'
out[p]=blocks(data[p],{
 '5eb3e7ee6c581beca7aa9be359a87128a8f748f164273b8d92d2002cbd83f360':lambda m:m[3],
 '5117db41e04c8d616509d7427834b7fca2becb892117a3f3f0cf2d906038bf43':
 lambda m:once(m[1],b'int memblock_is_reserved(',b'bool memblock_is_reserved('),
 'a560684e625b13801876a19257b692fdb4459c2d23854291dd8dd082aaea7ebc':
 lambda m: m[1].split(b'#ifdef CONFIG_ARCH_DISCARD_MEMBLOCK\n',1)[0]+m[3]
})
for p in ('mm/memblock.c','include/linux/memblock.h'):
    for fn in (b'memblock_is_memory',b'memblock_is_reserved'):
        assert len(re.findall(rb'(?m)^bool[^\n]*\b'+fn+rb'\(',out[p]))==1,(p,fn)
assert out['include/linux/memblock.h'].count(b'#ifdef CONFIG_ARCH_DISCARD_MEMBLOCK\n')==1
assert out['mm/memblock.c'].count(b'for_each_memblock_type(type, rgn)')==3
assert b'raw_read_seqcount_begin(&memblock_seq)' in out['mm/memblock.c']
# Page mapping: retain the compound-head change and typed pointer from
# upstream, but preserve vendor non-anonymous movable mapping semantics.
p='mm/util.c'
out[p]=blocks(data[p],{
 '6c5c6a454bdde44f12aa897c9eebfda25d23a9bce8b092a955dbed7a49441fb4':
 lambda m:once(m[1],b'mapping = (unsigned long)page->mapping;',b'mapping = page->mapping;'),
 '0c03459c4e3ee48341e0c6b75aedaba02eef3ee6ba0d40fc354823c867600411':lambda m:m[1]
})
assert b'page = compound_head(page);' in out[p]
# The 4.5 pressure delta splits local efficiency from subtree notifications.
# The vendor already replaced the legacy subtree API with an order-aware
# notifier and allocation-stall model. Preserve it intact; expose local
# socket-pressure accounting separately with the native 4.5 sample window.
p='mm/vmpressure.c'
assert before[p]['2'][1]=='bcfa69c5a06909198ee082113bfe2f3c399d2214'
b=original(p)
b=once(b,b'#include <linux/vmpressure.h>\n',b'#include <linux/vmpressure.h>\n#include <linux/memcontrol.h>\n#include <linux/jiffies.h>\n')
local=b'''
#ifdef CONFIG_MEMCG
/*
 * Per-cgroup LRU reclaim efficiency for socket memory pressure (Linux 4.5).
 * Keep these counters independent of the vendor subtree/global notifier.
 */
void vmpressure_local(gfp_t gfp, struct mem_cgroup *memcg,
		      unsigned long scanned, unsigned long reclaimed)
{
	struct vmpressure *vmpr;
	unsigned long flags;
	enum vmpressure_levels level;

	if (!(gfp & (__GFP_HIGHMEM | __GFP_MOVABLE | __GFP_IO | __GFP_FS)))
		return;
	if (!scanned || !memcg || memcg == root_mem_cgroup)
		return;

	vmpr = memcg_to_vmpressure(memcg);
	spin_lock_irqsave(&vmpr->sr_lock, flags);
	scanned = vmpr->local_scanned += scanned;
	reclaimed = vmpr->local_reclaimed += reclaimed;
	if (scanned < SWAP_CLUSTER_MAX * 16) {
		spin_unlock_irqrestore(&vmpr->sr_lock, flags);
		return;
	}
	vmpr->local_scanned = vmpr->local_reclaimed = 0;
	spin_unlock_irqrestore(&vmpr->sr_lock, flags);

	level = vmpressure_level(vmpressure_calc_pressure(scanned, reclaimed));
	if (level > VMPRESSURE_LOW)
		memcg->socket_pressure = jiffies + HZ;
}
#endif

'''
b=once(b,b'/**\n * vmpressure() - Account memory pressure through scanned/reclaimed ratio\n',local+b'/**\n * vmpressure() - Account memory pressure through scanned/reclaimed ratio\n')
out[p]=b
p='include/linux/vmpressure.h'
assert before[p]['2'][1]=='e154fd79d3a2e457d3791438eed3f6d3ff2a6263'
b=original(p)
b=once(b,b'\tunsigned long pressure;\n',b'\tunsigned long pressure;\n\tunsigned long local_scanned;\n\tunsigned long local_reclaimed;\n')
b=once(b,b'#ifdef CONFIG_MEMCG\nextern void vmpressure_init',b'#ifdef CONFIG_MEMCG\nextern void vmpressure_local(gfp_t gfp, struct mem_cgroup *memcg,\n\t\t\t     unsigned long scanned, unsigned long reclaimed);\nextern void vmpressure_init')
b=once(b,b'#else\nstatic inline struct vmpressure *memcg_to_vmpressure',b'#else\nstatic inline void vmpressure_local(gfp_t gfp, struct mem_cgroup *memcg,\n\t\t\t\t    unsigned long scanned, unsigned long reclaimed) {}\nstatic inline struct vmpressure *memcg_to_vmpressure')
out[p]=b
p='mm/vmscan.c'
b=once(data[p],b'vmpressure(sc->gfp_mask, memcg, false,',b'vmpressure_local(sc->gfp_mask, memcg,')
b=blocks(b,{'27c009f2ce8d1828d0d12d8c4f1d83852dfa215194839eceb412624399cf7fd4':lambda m:m[1]})
assert b'vmpressure(sc->gfp_mask, sc->target_mem_cgroup,\n' in b
assert b'sc->nr_reclaimed - nr_reclaimed, sc->order);' in b
out[p]=b
assert b'unsigned long\t\tsocket_pressure;' in data['include/linux/memcontrol.h']
assert b'mem_cgroup_under_socket_pressure' in data['include/linux/memcontrol.h']
# All transformations computed and validated before touching the index.
fully=set(out)-{'mm/vmscan.c'}
for p in fully:
    assert not re.search(rb'(?m)^(?:<{7,} |\|{7,} |>{7,} )',out[p]),p
assert len(list(pat.finditer(out['mm/vmscan.c'])))==len(list(pat.finditer(data['mm/vmscan.c'])))-1
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in fully:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-fully
with (report/'resolved-files-R45e.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','status','normalized_before_sha256','normalized_after_sha256'])
    for p,b in sorted(out.items()):w.writerow([p,'staged' if p in fully else 'partial',hashes[p],digest(b)])
# Identify true source locations of every remaining nonmatching index blob.
# Exact blob provenance is evidence of a move, not proof of semantics.
orig={}
for rev in (old,vendor,new):
    by_path={};by_oid=collections.defaultdict(list)
    for e in git('ls-tree','-r','-z',rev).split(b'\0'):
        if not e:continue
        m,p=e.split(b'\t',1)
        mode,kind,oid=m.decode().split()
        p=p.decode('utf-8','surrogateescape')
        by_path[p]=(mode,oid);by_oid[oid].append(p)
    orig[rev]=(by_path,by_oid)
with (report/'index-provenance-R45e.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','stage','oid','original_locations'])
    for p,d in sorted(after.items()):
        for slot,(mode,oid) in sorted(d.items()):
            paths,oids=orig[(old,vendor,new)[int(slot)-1]]
            if paths.get(p)!=(mode,oid):
                w.writerow([p,slot,oid,';'.join(oids.get(oid,[])) or 'synthetic-or-modified'])
summary=(f'R45e_resolved_files={len(fully)}\nR45e_partial_files=1\nR45e_remaining_conflicted_files={len(after)}\nR45e_pressure_status=source-reconciled-dependent-memcontrol-pending\n')
with (report/'result.txt').open('a') as f:f.write(summary)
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
    for p in sorted(set(out)|{'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=orig[rev][0].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
