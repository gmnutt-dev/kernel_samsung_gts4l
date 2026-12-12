#!/usr/bin/env python3
"""R45bx: preserve pinmux layouts and reconcile independent initialization and documentation."""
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
 'Documentation/filesystems/porting':None,
 'drivers/pinctrl/sh-pfc/pfc-r8a7790.c':None,
 'drivers/pinctrl/sh-pfc/pfc-r8a7791.c':None,
 'net/batman-adv/hard-interface.c':{2},
 'sound/soc/intel/Kconfig':{2},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='Documentation/filesystems/porting':return t+o
        if p.endswith(('pfc-r8a7790.c','pfc-r8a7791.c')):
            if p.endswith('pfc-r8a7791.c') and i==1:return o.replace(b'2017 Renesas',b'2013, 2017 Renesas')
            return o
        if p=='net/batman-adv/hard-interface.c':return t+o
        if p=='sound/soc/intel/Kconfig':return t.replace(b'depends on X86 && I2C\n',b'depends on X86 && I2C && ACPI\n').replace(b'        tristate',b'\ttristate')
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='Documentation/filesystems/porting':
        for a in (b'->get_link() gets struct delayed_call *done now',b'->free_inode().  If ->destroy_inode()',b'd_splice_alias() will do the'):
            assert out.count(a)==1,a
    if p.endswith(('pfc-r8a7790.c','pfc-r8a7791.c')):
        for a in (b'SH_PFC_PIN_GROUP(scif_clk)',b'SH_PFC_PIN_GROUP(scif_clk_b)',b'SH_PFC_FUNCTION(scif_clk)',b'SH_PFC_FUNCTION(avb)',b'SH_PFC_PIN_GROUP(avb_link)',b'SH_PFC_PIN_GROUP(avb_magic)',b'SH_PFC_PIN_GROUP(avb_phy_int)',b'SH_PFC_PIN_GROUP(avb_mdio)',b'SH_PFC_PIN_GROUP(avb_mii)',b'SH_PFC_PIN_GROUP(avb_gmii)'):
            assert out.count(a)==1,a
        tables=list(re.finditer(rb'struct sh_pfc_(pin_group|function) common\[(\d+)\];.*?\.common = \{(.*?)\n\t\}',out,re.S))
        assert len(tables)==2
        for m in tables:
            assert int(m[2])==len(re.findall(rb'(?:SH_PFC_(?:PIN_GROUP|FUNCTION)|VIN_DATA_PIN_GROUP)\(',m[3])),p
        assert b'.groups = pinmux_groups.common,' in out and b'.functions = pinmux_functions.common,' in out
    if p=='net/batman-adv/hard-interface.c':
        for a in (b'INIT_HLIST_HEAD(&hard_iface->neigh_list);',b'mutex_init(&hard_iface->bat_iv.ogm_buff_mutex);',b'spin_lock_init(&hard_iface->neigh_list_lock);'):
            assert out.count(a)==1,a
    if p=='sound/soc/intel/Kconfig':
        assert out.count(b'tristate "ASoC Audio driver for Intel Baytrail and Baytrail-CR with RT5640 codec"\n\tdepends on X86 && I2C && ACPI')==1
    return out

before=index()
assert len(before)==150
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='98cb269aeefe81f4da197421b76bd41fbd7b50674a48bed142570275e29292e4','R45bx aggregate source/index/output identity mismatch'
assert len(out)==5 and len(complete)==3 and blocks==8 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bx.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==147 and remaining_blocks==721,(len(after),remaining_blocks)
summary=(f'R45bx_staged_files={len(complete)}\nR45bx_partial_files={len(out)-len(complete)}\nR45bx_reviewed_blocks={blocks}\nR45bx_clean_duplicate_files={len(clean_out)}\nR45bx_remaining_conflicted_files={len(after)}\nR45bx_remaining_text_blocks={remaining_blocks}\n')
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
