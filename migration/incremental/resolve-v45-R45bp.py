#!/usr/bin/env python3
"""R45bp: reconcile wireless, audio, architecture safeguards and Xen barriers."""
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
# Complete newer vendor implementations. Confirm each reconstructed file
# against the exact stage-2 blob (not merely a matching conflict count).
vendor_paths = (
 'arch/powerpc/include/asm/uaccess.h',
 'arch/s390/include/asm/mmu_context.h',
 'arch/s390/kernel/perf_event.c',
 'arch/x86/include/asm/cpufeature.h',
 'arch/x86/include/asm/mmu_context.h',
 'arch/x86/include/asm/uaccess_32.h',
 'arch/x86/power/cpu.c',
 'drivers/net/wireless/ath/ath10k/core.h',
 'drivers/net/wireless/ath/ath10k/debug.c',
 'drivers/net/wireless/ath/ath10k/htt_rx.c',
 'drivers/net/wireless/ath/ath10k/htt_tx.c',
 'drivers/net/wireless/ath/ath10k/hw.h',
 'drivers/net/wireless/ath/ath10k/wmi.h',
 'kernel/locking/rtmutex.c',
 'net/vmw_vsock/af_vsock.c',
 'sound/pci/hda/patch_realtek.c',
)
choices={p:None for p in vendor_paths}
choices['drivers/net/wireless/ath/ath10k/core.c']={1,2,3,4,5}
choices['include/xen/interface/io/ring.h']=None
clean_paths=[]

def transform(p,b):
    ms=list(pat.finditer(b))
    if p in vendor_paths:
        out=pat.sub(lambda m:m[1],b)
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()==before[p]['2'][1],p
        return out
    if p=='drivers/net/wireless/ath/ath10k/core.c':
        i=0
        def resolve(m):
            nonlocal i
            i+=1
            if i not in choices[p]:return m.group()
            assert b'.cal_data_len =' in m[1] and b'.hw_4addr_pad =' in m[3],p
            return m[1]
        out=pat.sub(resolve,b)
        assert b'.hw_4addr_pad =' not in out
        return out
    if p=='include/xen/interface/io/ring.h':
        def resolve(m):
            o,t=m[1],m[3]
            # Only whitespace, one comment spelling, and the virt barrier API differ.
            normalize=lambda x:re.sub(rb'\s+',b'',re.sub(rb'/\*.*?\*/',b'',x,flags=re.S))
            assert normalize(o)==normalize(t.replace(b'virt_wmb()',b'wmb()').replace(b'virt_mb()',b'mb()'))
            return t
        out=pat.sub(resolve,b)
        assert out.count(b'virt_wmb();')==4 and out.count(b'virt_mb();')==4
        return out
    raise AssertionError(p)

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==225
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='8c38025341014a1c7f2f34bb7b30f5c704e65ee00e66ac2695412fbdd11b1d8d','R45bp aggregate source/index/output identity mismatch'
assert len(out)==18 and len(complete)==17 and blocks==70 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bp.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==208 and remaining_blocks==891,(len(after),remaining_blocks)
summary=(f'R45bp_staged_files={len(complete)}\nR45bp_partial_files={len(out)-len(complete)}\nR45bp_reviewed_blocks={blocks}\nR45bp_clean_duplicate_files={len(clean_out)}\nR45bp_remaining_conflicted_files={len(after)}\nR45bp_remaining_text_blocks={remaining_blocks}\n')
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
