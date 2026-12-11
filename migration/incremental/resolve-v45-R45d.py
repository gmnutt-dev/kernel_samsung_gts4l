#!/usr/bin/env python3
"""R45d: preserve complete superseding backports and repair false rename matches."""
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
def tree(rev,path):
    d=git('ls-tree',rev,'--',path).decode().strip()
    return d.split('\t')[0].split()[2] if d else None
def stage_from(rev,path,oid):
    assert tree(rev,path)==oid,(rev,path)
    subprocess.run(['git','checkout',rev,'--',path],check=True)
    assert git('rev-parse',':'+path).decode().strip()==oid,path
def remove(path):
    subprocess.run(['git','rm','-f','--',path],check=True,stdout=subprocess.DEVNULL)
    assert not pathlib.Path(path).exists()
before=index()
assert len(before)==831
# Check exact original tree blobs, not just index stages: rename conflicts
# can use synthesized blobs which already contain merge conflict markers.
whole={
 'arch/arm64/kernel/entry.S':(
 ('7ed3d75f630418b56a1add8c91b308b48cd69774','ae2a3fee9db3a39fcded6a6609eb6ae5cde99cbd','1f7f5a2b61bf0de999d80e6ced16bec120f716b6'),
 'All upstream 4.5 deltas present: irq.h, SP_EL0, IRQ stack entry/exit, stack frame, IRQ tracing and user return path; preserve later thread-info-in-task and Samsung bitscatter.'),
 'arch/arm64/net/bpf_jit_comp.c':(
 ('b162ad70effcfeacbc7a304d569b222717f495d7','4042f4faf4e85938cc81d6b97246eadccaaf4bd2','a34420a5df9a2e5134beb26964f08c57d97c0d16'),
 'All upstream deltas present: A/X initialization removed, updated copyright, JIT fault instruction validation and cleanup; preserve newer tail calls, atomic operations and multistage JIT.')
}
records=[]
for path,(ids,reason) in whole.items():
    assert tuple(tree(r,path) for r in (old,vendor,new))==ids,path
    assert tuple(before[path][str(i)][1] for i in (1,2,3))==ids,path
    stage_from(vendor,path,ids[1])
    records.append((path,'superseding-backport',reason,ids[1]))
# The following three paths were incorrectly correlated by Git rename
# similarity (mostly the GPL comment). Restore the intended independent
# addition/deletion results from exact tree snapshots.
rename_group={
 'arch/arm/kernel/paravirt.c':(
 (None,None,'53f371ed4568c8a08cf07fc27fafccc4dc44770e'),
 '3','abccb07a9e044bb53df2d8cacd2eb2df021225ef',new,
 'Independent new ARM32 paravirtualization source; not a rename of ARM64 PSCI assembly.'),
 'arch/arm64/kernel/vdso32/vdso.S':(
 (None,'fe19ff70eb76cebc8cfe34e033f9efa7b7529afd',None),
 '2','abccb07a9e044bb53df2d8cacd2eb2df021225ef',vendor,
 'Independent Samsung compat vDSO assembly; retain original instead of synthesized PSCI/paravirt merge.'),
 'arch/arm64/kernel/psci-call.S':(
 ('cf83e61cd3b59436eb75d30b76f590d4e4b7f7b8',None,None),
 '1','cf83e61cd3b59436eb75d30b76f590d4e4b7f7b8',None,
 'Both trees deleted the legacy PSCI assembly in favor of SMCCC; retain deletion.')
}
# The synthetic delta commit has a fresh timestamp on each replay. Its
# abbreviated ID is embedded in the eight-character conflict markers, so
# the generated blob ID is not reproducible. Verify every byte except that
# exact marker-label ID, using the normalized SHA256 from the R45c artifact.
synthetic_paths=('arch/arm/kernel/paravirt.c','arch/arm64/kernel/vdso32/vdso.S')
synthetic_oids=[]
for path,(ids,slot,oid,source,reason) in rename_group.items():
    assert tuple(tree(r,path) for r in (old,vendor,new))==ids,path
    assert set(before[path])=={slot},(path,before[path])
    mode,actual=before[path][slot]
    assert mode=='100644',(path,mode)
    if path in synthetic_paths:
        raw=git('cat-file','blob',actual)
        normalized,n=re.subn(rb'(?m)^(\|{8} parent of |>{8} )[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\):)',rb'\g<1>DELTA\g<2>',raw)
        assert n==8,(path,n)
        assert hashlib.sha256(normalized).hexdigest()=='63c3b299d4b1634ee7d59c8ccbfedb895ac858ff22dc44a78122ef557e2ea45b',(path,actual)
        synthetic_oids.append(actual)
    else:
        assert actual==oid,(path,actual)
assert len(synthetic_oids)==2 and len(set(synthetic_oids))==1,synthetic_oids
# Only modify the rename group after all original trees and generated
# intermediate contents have been validated.
for path,(ids,slot,oid,source,reason) in rename_group.items():
    if source:
        target=ids[1 if source==vendor else 2]
        stage_from(source,path,target)
    else:
        remove(path)
        target='deleted'
    records.append((path,'repair-false-rename',reason,target))
# proc-macros.S was relocated to assembler.h before this upstream release
# in Samsung. All macros, including the two v4.5 additions, already exist.
p='arch/arm64/mm/proc-macros.S'
ids=('4c4d93c4bf65b154fd0df25c4b8165593ff044be',None,'e6a30e1268a8c7570c8298797d7cf27dcb0d649f')
assert tuple(tree(r,p) for r in (old,vendor,new))==ids
assert before[p]=={'1':('100644',ids[0]),'3':('100644',ids[2])}
assembler='arch/arm64/include/asm/assembler.h'
assert tree(vendor,assembler)=='c7fa12cb6e79080e39f311cd02092db6671775fc'
data=pathlib.Path(assembler).read_bytes()
for macro in (b'vma_vm_mm',b'mmid',b'dcache_line_size',b'icache_line_size',b'tcr_set_idmap_t0sz',b'dcache_by_line_op',b'reset_pmuserenr_el0'):
    assert len(re.findall(rb'(?m)^\s*\.macro\s+'+macro+rb'\b',data))==1,macro
remove(p)
records.append((p,'superseding-relocation','All seven macros in assembler.h including enhanced cache operations and guarded PMU reset; do not resurrect obsolete include.','deleted'))
after=index()
assert set(after)==set(before)-{r[0] for r in records}
with (report/'resolved-files-R45d.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','reason','result_blob'])
    w.writerows(records)
# Audit synthetic/relocated index blobs and marker widths. Git can generate
# 8+ marker conflicts not matched by our original seven-marker parser.
trees={}
for rev in (old,vendor,new):
    d={}
    for e in git('ls-tree','-r','-z',rev).split(b'\0'):
        if e:
            m,p=e.split(b'\t',1)
            mode,kind,oid=m.decode().split()
            d[p.decode('utf-8','surrogateescape')]=(mode,oid)
    trees[rev]=d
odd=[]
blocks=0
wide=0
for p,d in sorted(after.items()):
    for slot,(mode,oid) in sorted(d.items()):
        rev=(old,vendor,new)[int(slot)-1]
        expected=trees[rev].get(p)
        if (mode,oid)!=expected:
            odd.append((p,slot,oid,expected[1] if expected else 'absent'))
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():
        markers=re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes())
        blocks+=len(markers)
        wide+=sum(len(m)>7 for m in markers)
with (report/'index-path-mismatch-R45d.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','stage','index_blob','original_path_blob'])
    w.writerows(odd)
summary=(f'R45d_resolved_files={len(records)}\nR45d_remaining_conflicted_files={len(after)}\nR45d_remaining_text_blocks_all_marker_widths={blocks}\nR45d_wide_marker_blocks={wide}\nR45d_index_path_mismatches={len(odd)}\n')
with (report/'result.txt').open('a') as f: f.write(summary)
# Focus the next review on dependency clusters, not just individual files.
# Include unchanged original source versions for key shared headers.
budget=24*1024*1024
used=0
included=set()
with zipfile.ZipFile(report/'next-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    def add(p,data):
        global used
        if p in included or used+len(data)>budget:return
        z.writestr(p,data);included.add(p);used+=len(data)
    for p in sorted(after,key=lambda p:(0 if p.startswith('mm/') else 1 if p.startswith('arch/arm64/') else 2 if p.startswith('include/linux/') else 3,p)):
        if not p.startswith(('mm/','arch/arm64/','include/linux/')):continue
        d=after[p]
        if any(m not in ('100644','100755') for m,o in d.values()):continue
        for slot,(mode,oid) in sorted(d.items()):
            add(f'{slot}/{p}',git('cat-file','blob',oid))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
    for p in ['include/linux/vmpressure.h','include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/memblock.h','include/linux/radix-tree.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/slab.h','include/linux/gfp.h','include/linux/pfn_t.h']:
        for slot,rev in enumerate((old,vendor,new),1):
            value=trees[rev].get(p)
            if value:add(f'original/{slot}/{p}',git('cat-file','blob',value[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
