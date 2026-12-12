#!/usr/bin/env python3
"""R45bw: reconcile battery locking, media buffers and architecture interfaces."""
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
 'arch/arm/Kconfig.debug':None,
 'arch/powerpc/kvm/book3s_hv.c':None,
 'drivers/media/v4l2-core/videobuf2-v4l2.c':None,
 'drivers/net/ethernet/hisilicon/hns/hns_enet.c':None,
 'drivers/power/bq27xxx_battery.c':None,
 'include/media/videobuf2-core.h':None,
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if p=='arch/arm/Kconfig.debug':return t
        if p=='arch/powerpc/kvm/book3s_hv.c':
            return o.replace(b'flush_fp_to_thread(current);\n\tflush_altivec_to_thread(current);\n\tflush_vsx_to_thread(current);',b'flush_all_to_thread(current);')
        if p=='drivers/media/v4l2-core/videobuf2-v4l2.c':return t
        if p=='drivers/net/ethernet/hisilicon/hns/hns_enet.c':return t.replace(b'int hns_nic_net_xmit_hw(',b'netdev_tx_t hns_nic_net_xmit_hw(')
        if p=='drivers/power/bq27xxx_battery.c':return o if i==1 else t
        if p=='include/media/videobuf2-core.h':return o.replace(b'int (*fill_user_buffer)',b'void (*fill_user_buffer)')
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='arch/arm/Kconfig.debug':
        assert b'DEBUG_UART_BCM63XX' not in out and b'default 0xfd000000 if DEBUG_SPEAR3XX || DEBUG_SPEAR13XX' in out
    if p=='arch/powerpc/kvm/book3s_hv.c':
        assert out.count(b'flush_all_to_thread(current);')==1 and b'ebb_regs[0] = mfspr(SPRN_EBBHR);' in out and b'mtspr(SPRN_EBBHR, ebb_regs[0]);' in out
    if p=='drivers/media/v4l2-core/videobuf2-v4l2.c':
        assert out.count(b'return res | vb2_core_poll(q, file, wait);')==1 and b'.verify_planes_array\t= __verify_planes_array_core,' in out and b'static void __fill_v4l2_buffer(' in out
    if p=='drivers/net/ethernet/hisilicon/hns/hns_enet.c':
        assert out.count(b'netdev_tx_t hns_nic_net_xmit_hw(')==1 and out.count(b'static int hns_nic_maybe_stop_tx(')==1 and out.count(b'static int hns_nic_maybe_stop_tso(')==1 and out.count(b'static void fill_tso_desc(')==1
    if p=='drivers/power/bq27xxx_battery.c':
        for name in (b'bq27xxx_battery_update',b'bq27xxx_battery_setup',b'bq27xxx_battery_teardown'):
            assert out.count(b'EXPORT_SYMBOL_GPL('+name+b');')==1
        assert out.count(b'void bq27xxx_battery_update(')==1 and out.count(b'static void bq27xxx_battery_update_unlocked(')==1 and b'mutex_lock(&di->lock);\n\tbq27xxx_battery_update_unlocked(di);\n\tmutex_unlock(&di->lock);' in out
        assert b'bq27xxx_powersupply_init(' not in out and b'bq27xxx_powersupply_unregister(' not in out
    if p=='include/media/videobuf2-core.h':
        assert out.count(b'int (*verify_planes_array)')==1 and out.count(b'void (*fill_user_buffer)')==1 and b'int (*fill_user_buffer)' not in out
    return out

before=index()
assert len(before)==156
assert b'netdev_tx_t hns_nic_net_xmit_hw(' in pathlib.Path('drivers/net/ethernet/hisilicon/hns/hns_enet.h').read_bytes()
assert b'vb2_core_poll(' in pathlib.Path('drivers/media/v4l2-core/videobuf2-core.c').read_bytes()
assert b'void flush_all_to_thread(' in pathlib.Path('arch/powerpc/kernel/process.c').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='0b459c06781a2ee720ceceed1d982159bc7daeca273041625adf6dc5061b9eda','R45bw aggregate source/index/output identity mismatch'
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
(report/'resolved-files-R45bw.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==150 and remaining_blocks==729,(len(after),remaining_blocks)
summary=(f'R45bw_staged_files={len(complete)}\nR45bw_partial_files={len(out)-len(complete)}\nR45bw_reviewed_blocks={blocks}\nR45bw_clean_duplicate_files={len(clean_out)}\nR45bw_remaining_conflicted_files={len(after)}\nR45bw_remaining_text_blocks={remaining_blocks}\n')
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
