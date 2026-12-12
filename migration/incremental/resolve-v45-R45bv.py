#!/usr/bin/env python3
"""R45bv: preserve vendor hardening while integrating v4.5 accounting and platform changes."""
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
choices={'arch/arm/boot/dts/bcm5301x.dtsi':None,'arch/mips/ralink/mt7620.c':None,'include/linux/thread_info.h':None,'kernel/fork.c':None,'mm/rmap.c':None,'sound/soc/sh/rcar/rsnd.h':None}
clean_paths=[]
def transform(p,b):
    def resolve(m):
        o,t=m[1],m[3]
        if p=='arch/arm/boot/dts/bcm5301x.dtsi':return t.replace(b'IRQ_TYPE_LEVEL_HIGH',b'IRQ_TYPE_EDGE_RISING')
        if p=='arch/mips/ralink/mt7620.c':return o
        if p=='include/linux/thread_info.h':return o.replace(b'GFP_KERNEL |',b'GFP_KERNEL_ACCOUNT |')
        if p in ('kernel/fork.c','mm/rmap.c'):return t.replace(b'SLAB_DESTROY_BY_RCU',b'SLAB_TYPESAFE_BY_RCU')
        if p=='sound/soc/sh/rcar/rsnd.h':return t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='arch/arm/boot/dts/bcm5301x.dtsi':
        for a in (b'reg = <0x20200 0x100>;',b'reg = <0x20600 0x100>;',b'GIC_PPI 11 IRQ_TYPE_EDGE_RISING',b'GIC_PPI 13 IRQ_TYPE_EDGE_RISING',b'periph_clk: periph_clk'):
            assert out.count(a)==1,a
        assert b'&clk_periph' not in out
    if p=='arch/mips/ralink/mt7620.c':
        for a in (b'FUNC("refclk", 0, 37, 1)',b'FUNC("perst", 0, 36, 1)',b'FUNC("wdt", 0, 38, 1)',b'FUNC("wled_an", 0, 44, 1)',b'FUNC("wled_kn", 0, 35, 1)',b'GRP_G("pwm0", pwm0_grp_mt7628'):
            assert out.count(a)==1,a
    if p=='include/linux/thread_info.h':assert out.count(b'GFP_KERNEL_ACCOUNT | __GFP_NOTRACK | __GFP_ZERO')==1
    if p=='kernel/fork.c':assert out.count(b'SLAB_NOTRACK|SLAB_ACCOUNT, sighand_ctor')==1 and b'SLAB_DESTROY_BY_RCU' not in out
    if p=='mm/rmap.c':assert b'SLAB_TYPESAFE_BY_RCU|SLAB_PANIC|SLAB_ACCOUNT' in out and b'SLAB_PANIC|SLAB_ACCOUNT);' in out and b'SLAB_DESTROY_BY_RCU' not in out
    if p=='sound/soc/sh/rcar/rsnd.h':
        for a in (b'RSND_MOD_SSIM3,',b'RSND_MOD_SSIM2,',b'RSND_MOD_SSIM1,',b'RSND_MOD_SSIP,'):assert out.count(a)==1,a
    return out

before=index()
assert len(before)==162
assert b'GFP_KERNEL_ACCOUNT' in pathlib.Path('include/linux/gfp.h').read_bytes()
slab=pathlib.Path('include/linux/slab.h').read_bytes()
assert b'SLAB_TYPESAFE_BY_RCU' in slab and b'SLAB_ACCOUNT' in slab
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='280132931febee85f899be16c80e3287b59cd7eb28517a6a53cfc5770193769c','R45bv aggregate source/index/output identity mismatch'
assert len(out)==6 and len(complete)==6 and blocks==9 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bv.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==156 and remaining_blocks==738,(len(after),remaining_blocks)
summary=(f'R45bv_staged_files={len(complete)}\nR45bv_partial_files={len(out)-len(complete)}\nR45bv_reviewed_blocks={blocks}\nR45bv_clean_duplicate_files={len(clean_out)}\nR45bv_remaining_conflicted_files={len(after)}\nR45bv_remaining_text_blocks={remaining_blocks}\n')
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
