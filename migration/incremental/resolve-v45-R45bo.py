#!/usr/bin/env python3
"""R45bo: reconcile complete newer F2FS, OPP, EFI and NOMMU implementations; remove numeric duplicates."""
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
# Review related implementations as groups; for these files the resolved
# bytes must exactly reproduce the pinned vendor blob after removing the
# obsolete extent-shrinker local. This verifies no stale clean-merge code.
vendor_blobs={
 'drivers/base/power/opp/core.c':(15,'dc49c3948d00c9dddcceb9bb74a16b86d1deea8c'),
 'drivers/base/power/opp/debugfs.c':(1,'ef1ae6b5204273c62edba051dfcd9566d067c3be'),
 'drivers/base/power/opp/opp.h':(3,'f67f806fcf3ae8f13866336cdc54958bd57f59b9'),
 'drivers/firmware/efi/vars.c':(6,'6053638376195daab61514598cc6bf3bc5749341'),
 'fs/f2fs/data.c':(36,'5cdb84aaecf95237fc3a1a0032b6c37c08e897ab'),
 'fs/f2fs/extent_cache.c':(13,'59534200a9dbe91db895745c63845b3216576861'),
 'fs/f2fs/recovery.c':(5,'0ab6dccc13c00f3843da3466e8871712d3d8b2ec'),
 'fs/proc/task_nommu.c':(4,'37175621e8906881adf4e034ce06224664120031'),
}
choices={p:{i:'o' for i in range(1,n+1)} for p,(n,oid) in vendor_blobs.items()}
def transform(p,b):
    n,oid=vendor_blobs[p]
    assert len(list(pat.finditer(b)))==n,p
    out=pat.sub(lambda m:m.group(1),b)
    if p=='fs/f2fs/extent_cache.c':
        out=change(out,b'\tbool do_free = false;\n',b'')
    assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()==oid,p
    return out

macro_rules=r"""
drivers/clk/tegra/clk-tegra-periph.c:50-119,51-120
drivers/gpu/drm/amd/amdgpu/ci_dpm.c:55-190,56-191,57-192,58-193
drivers/net/ethernet/chelsio/cxgb4/t4_regs.h:378-457,379-458,382-465,383-466,386-481,392-508
drivers/net/ethernet/ibm/ibmvnic.h:70-171
drivers/net/ethernet/intel/i40e/i40e_adminq_cmd.h:2082-2131,2084-2133,2086-2135,2089-2139,2091-2141,2093-2143
drivers/net/ethernet/qlogic/qed/qed_hsi.h:4334-4379,4335-4380,4336-4381,4337-4382,4338-4383,4339-4384,4340-4385,4341-4386,4342-4387,4343-4388,4344-4389,4345-4390,4346-4391,4347-4392,4348-4393,4349-4394,4352-4397,4353-4398,4354-4399,4355-4400,4356-4401,4357-4402,4358-4403,4359-4404,4360-4405,4361-4406,4362-4407,4363-4408,4364-4409,4365-4410,4366-4411,4367-4412
drivers/scsi/bfa/bfa_fc.h:844-899,845-900,846-901,847-902,848-903,849-904,850-905,851-906,852-907,853-908,854-909,855-910
drivers/scsi/bfa/bfi_reg.h:67-314
drivers/scsi/lpfc/lpfc_hw4.h:1354-1405,1355-1406,2413-2668,2415-2670,2418-2673,2419-2674,2421-2676,2422-2677
drivers/video/fbdev/geode/display_gx1.h:41-149,42-150
"""
macro_pairs={p:[tuple(map(int,pair.split('-'))) for pair in pairs.split(',')] for p,pairs in (s.split(':') for s in macro_rules.strip().splitlines())}
clean_paths=sorted(macro_pairs)

def clean_transform(p,b):
    ls=b.splitlines(keepends=True); remove=set()
    for i,j in macro_pairs[p]:
        i-=1;j-=1;a=ls[i]
        assert 0<j-i<=300 and a==ls[j] and i not in remove and j not in remove,p
        m=re.fullmatch(rb'\s*#\s*define\s+([A-Za-z_]\w*)\s+(?:0[xX][0-9a-fA-F]+|[0-9]+)[uUlL]*\s*(?:/\*[^\n]*\*/\s*)?\n',a)
        assert m,p
        name=m[1]
        assert not re.search(rb'(?m)^\s*#\s*undef\s+'+re.escape(name)+rb'\b',b),p
        assert not any(x!=a for x in ls if re.match(rb'^\s*#\s*define\s+'+re.escape(name)+rb'\b',x)),p
        assert not any(re.match(rb'^\s*#\s*(?!define\b)\w+',x) or x.rstrip().endswith(b'\\') for x in ls[i+1:j]),p
        assert not (i and ls[i-1].rstrip().endswith(b'\\') or j and ls[j-1].rstrip().endswith(b'\\')),p
        remove.add(j)
    return b''.join(x for i,x in enumerate(ls) if i not in remove)

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==233
records=[];out={};complete=set();clean_out={};blocks=0
for p in sorted(choices):
    b=pathlib.Path(p).read_bytes();ms=list(pat.finditer(b))
    o=transform(p,b);left=len(list(pat.finditer(o)))
    assert b!=o,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',o))==left,p
    assert len(ms)-left==len(choices[p]),p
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='59cfdc0b54f25b7017aba689b3e900e4e811d93f87bad545b45d14f6f2afc14a','R45bo aggregate source/index/output identity mismatch'
assert len(out)==8 and len(complete)==8 and blocks==83 and len(clean_out)==10
assert sum(map(len,macro_pairs.values()))==74
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bo.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==225 and remaining_blocks==961,(len(after),remaining_blocks)
summary=(f'R45bo_staged_files={len(complete)}\nR45bo_partial_files={len(out)-len(complete)}\nR45bo_reviewed_blocks={blocks}\nR45bo_clean_duplicate_files={len(clean_out)}\nR45bo_remaining_conflicted_files={len(after)}\nR45bo_remaining_text_blocks={remaining_blocks}\n')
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
