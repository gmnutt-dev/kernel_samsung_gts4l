#!/usr/bin/env python3
"""R45bm: reconcile duplicate overlaps and four clean-source duplicate files."""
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
 'arch/x86/include/asm/uaccess.h':{1:'o',2:'o',3:'o',4:'o'},
 'arch/x86/include/asm/uaccess_64.h':{i:'o' for i in range(1,11)},
 'drivers/hid/hid-sony.c':{3:'o'},
 'drivers/hv/hv_kvp.c':{i:'o' for i in range(1,5)},
 'drivers/net/ethernet/intel/i40evf/i40e_txrx.c':{2:'t'},
 'drivers/net/ethernet/renesas/sh_eth.c':{2:'o'},
 'drivers/usb/dwc3/gadget.c':{2:'o',8:'o',14:'o'},
 'drivers/gpu/drm/i915/intel_dp.c':{1:'o'},
 'drivers/iommu/io-pgtable-arm.c':{3:'o'},
 'drivers/net/wireless/ath/ath10k/htt_rx.c':{2:'o'},
 'fs/f2fs/f2fs.h':{3:'o',4:'o',9:'o',10:'o',12:'o',15:'o',16:'o'},
 'fs/f2fs/checkpoint.c':{27:'o',28:'o'},
 'fs/f2fs/data.c':{31:'o'},
 'fs/f2fs/debug.c':{6:'o'},
 'fs/f2fs/extent_cache.c':{7:'o',8:'o'},
 'fs/f2fs/file.c':{11:'o',13:'o'},
 'fs/f2fs/namei.c':{19:'o'},
 'fs/f2fs/node.c':{16:'o'},
 'fs/f2fs/super.c':{17:'o',21:'o'},
 'fs/namei.c':{3:'o'},
 'kernel/events/core.c':{12:'o',13:'o'},
 'kernel/locking/rtmutex.c':{2:'o',3:'o'},
 'sound/pci/hda/patch_realtek.c':{1:'o'},
 'include/uapi/linux/bpf.h':{1:'o',2:'o'},
 'fs/ext4/inode.c':{1:'o'},
}
clean_paths=['net/wireless/nl80211.c','include/linux/skbuff.h','drivers/mmc/card/block.c','drivers/hid/hid-ids.h']
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        pick=choices[p].get(i)
        return m.group() if pick is None else m.group(1 if pick=='o' else 3)
    out=pat.sub(resolve,b)
    assert set(choices[p])<=set(range(1,i+1)),p
    if p=='drivers/net/ethernet/intel/i40evf/i40e_txrx.c':assert pat.sub(b'',out).count(b'#define WB_STRIDE 0x3')==1
    if p=='drivers/hid/hid-sony.c':assert pat.sub(b'',out).count(b'INIT_WORK(&sc->state_worker, sony_state_worker);')==1
    if p=='drivers/hv/hv_kvp.c':assert out.count(b'static void kvp_host_handshake_func(struct work_struct *dummy)\n{')==1
    if p=='drivers/usb/dwc3/gadget.c':assert pat.sub(b'',out).count(b'dep->endpoint.desc = desc;')==1
    if p=='drivers/iommu/io-pgtable-arm.c':
        out=change(out,b'\n\t/* Only leaf entries at the last level */\n\tif (lvl == ARM_LPAE_MAX_LEVELS - 1)\n\t\tend = ptep;\n\telse\n\t\tend = (void *)ptep + table_size;\n\n\t/* Only leaf entries at the last level */\n\tif (lvl == ARM_LPAE_MAX_LEVELS - 1)\n\t\tgoto end;\n',b'\n\t/* Only leaf entries at the last level */\n\tif (lvl == ARM_LPAE_MAX_LEVELS - 1)\n\t\tgoto end;\n\tend = (void *)ptep + table_size;\n')
    if p=='fs/f2fs/f2fs.h':
        assert pat.sub(b'',out).count(b'struct percpu_counter total_valid_inode_count;')==1
        assert b'unsigned int total_valid_inode_count;' not in pat.sub(b'',out)
    if p=='fs/f2fs/namei.c':assert b'#endif\n};\n\nconst struct inode_operations f2fs_dir_inode_operations' in out
    if p=='fs/f2fs/data.c':assert b'if (need_balance && !IS_NOQUOTA(inode) &&' in out
    if p=='kernel/locking/rtmutex.c':assert pat.sub(b'',out).count(b'ret = __rt_mutex_slowtrylock(lock);\n\n\traw_spin_unlock_irqrestore')==1
    if p=='include/uapi/linux/bpf.h':assert out.count(b'__BPF_FUNC_MAPPER(__BPF_ENUM_FN)')==1
    return out

def clean_transform(p,b):
    if p=='net/wireless/nl80211.c':
        rx=re.compile(rb'(?m)^static int nl80211_abort_scan\([^\n]*\)\n\{.*?^\}\n\n',re.M|re.S)
        a,c=list(rx.finditer(b));assert a.group()==c.group()
        return b[:c.start()]+b[c.end():]
    if p=='include/linux/skbuff.h':
        rx=re.compile(rb'(?m)^static inline void skb_postpush_rcsum\([^;{}]*?\)\n\{.*?^\}\n\n',re.M|re.S)
        a,c=list(rx.finditer(b));assert b'__skb_postpush_rcsum(skb, start, len, 0);' in a.group() and b'csum_partial(start, len, skb->csum)' in c.group()
        return b[:c.start()]+b[c.end():]
    if p=='drivers/mmc/card/block.c':
        a=b'#define CID_MANFID_SANDISK\t0x2\n#define CID_MANFID_TOSHIBA\t0x11\n#define CID_MANFID_MICRON\t0x13\n#define CID_MANFID_SAMSUNG\t0x15\n'
        return change(b,a+b'#define CID_MANFID_KINGSTON\t0x70\n\n'+a,a+b'#define CID_MANFID_KINGSTON\t0x70\n')
    if p=='drivers/hid/hid-ids.h':
        a=b'#define USB_VENDOR_ID_SAMSUNG_ELECTRONICS\t\t0x04e8\n';assert b.count(a)==2
        i=b.rindex(a);assert b'#undef USB_VENDOR_ID_SAMSUNG_ELECTRONICS' not in b
        return b[:i]+b[i+len(a):]
    raise AssertionError(p)

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==243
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='c1f6d4a530ef9ec293722c5df621509318d4c2a5d8c70a89aa370da4c2a6a66d','R45bm aggregate source/index/output identity mismatch'
assert len(out)==25 and len(complete)==3 and blocks==55 and len(clean_out)==4
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bm.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==240 and remaining_blocks==1118,(len(after),remaining_blocks)
summary=(f'R45bm_staged_files={len(complete)}\nR45bm_partial_files={len(out)-len(complete)}\nR45bm_reviewed_blocks={blocks}\nR45bm_clean_duplicate_files={len(clean_out)}\nR45bm_remaining_conflicted_files={len(after)}\nR45bm_remaining_text_blocks={remaining_blocks}\n')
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
