#!/usr/bin/env python3
"""R45bn: reconcile F2FS, MMC, futex, scheduler and duplicate definitions."""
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
 'arch/x86/include/asm/fpu/internal.h':{i:'o' for i in range(1,5)},
 'arch/x86/mm/tlb.c':{i:'o' for i in range(1,5)},
 'drivers/thermal/rcar_thermal.c':{3:'o'},
 'drivers/net/usb/r8152.c':{11:'o'},
 'drivers/input/joystick/xpad.c':{4:'o',5:'o'},
 'drivers/iommu/io-pgtable-arm.c':{6:'o'},
 'drivers/mmc/core/mmc.c':{1:'o',2:'o',3:'o'},
 'drivers/mmc/core/sd.c':{1:'o',2:'o'},
 'fs/f2fs/checkpoint.c':{i:'o' for i in range(1,28)},
 'fs/f2fs/segment.c':{i:'o' for i in range(1,9)},
 'fs/f2fs/extent_cache.c':{4:'o',8:'o'},
 'fs/f2fs/file.c':{12:'o',13:'o',24:'o',25:'o',26:'o'},
 'fs/f2fs/namei.c':{3:'o',8:'o',10:'o'},
 'fs/f2fs/node.c':{16:'o'},
 'fs/f2fs/super.c':{2:'o',4:'o'},
 'include/net/sock.h':{4:'o',7:'o'},
 'include/net/cls_cgroup.h':{1:'o'},
 'kernel/sched/core.c':{1:'o',2:'o'},
 'kernel/futex.c':{15:'o'},
 'net/batman-adv/bridge_loop_avoidance.c':{4:'o',5:'o'},
}
# Identical nearby literal definitions in the same lexical preprocessor branch.
macro_rules=r"""
arch/mips/pic32/pic32mzda/early_pin.h:192-206,193-207,194-208,195-210,216-229,209-231,221-232
arch/x86/include/asm/msr-index.h:236-257,239-260,240-261
drivers/clk/bcm/clk-bcm2835.c:129-133
drivers/clk/tegra/clk-tegra-periph.c:78-82
drivers/clk/tegra/clk-tegra210.c:129-137
drivers/gpu/drm/amd/powerplay/inc/smu7.h:29-33,30-34
drivers/gpu/drm/gma500/psb_drv.h:189-198,191-200,192-201,194-203
drivers/net/ethernet/broadcom/bnx2x/bnx2x_reg.h:850-855,1013-1020,6877-6889,6878-6890,6879-6891,6880-6892,6881-6893,6882-6894,6883-6895,6884-6896,6885-6897,6877-6901,6878-6902,6879-6903,6880-6904,6881-6905,6882-6906,6883-6907,6884-6908,6885-6909,6877-6913,6878-6914,6879-6915,6880-6916,6881-6917,6882-6918,6883-6919,6884-6920,6885-6921
drivers/net/ethernet/hisilicon/hns/hns_dsaf_reg.h:299-304
drivers/net/ethernet/ibm/ibmvnic.h:70-105
drivers/net/ethernet/intel/igb/e1000_defines.h:700-715,701-716,703-717,704-718,705-719,708-722,709-723
drivers/net/ethernet/intel/ixgbe/ixgbe_type.h:84-91,85-92
drivers/net/ethernet/qlogic/qed/qed_hsi.h:1876-1878,1877-1879,4417-4437,4418-4438,4419-4439,4420-4440,4421-4441,4422-4442,4423-4443,4424-4444,4427-4447,4428-4448,4429-4449,4430-4450,4431-4451,4432-4452,4433-4453,4434-4454,4523-4543,4524-4544,4525-4545,4526-4546,4527-4547,4528-4548,4529-4549,4530-4550,4533-4553,4534-4554,4535-4555,4536-4556,4537-4557,4538-4558,4539-4559,4540-4560
drivers/net/ethernet/xilinx/xilinx_axienet.h:103-124,104-125,105-126
drivers/net/phy/marvell.c:60-64,61-65,62-66
drivers/net/wan/dscc4.c:282-305
drivers/net/wireless/atmel/atmel.c:263-272
drivers/net/wireless/intel/iwlwifi/iwl-7000.c:101-103
drivers/net/wireless/marvell/mwifiex/sdio.h:43-59
drivers/rtc/rtc-rx8010.c:26-27
drivers/rtc/rtc-sunxi.c:57-60
drivers/scsi/hpsa.h:385-387
drivers/scsi/ipr.h:1650-1666
drivers/scsi/lpfc/lpfc_hw4.h:2991-3005,2998-3012,2999-3013,3000-3014,3860-3876,3861-3877,3863-3879,3864-3880,3860-3892,3861-3893,3863-3895,3864-3896
drivers/staging/media/bcm2048/radio-bcm2048.c:137-152,138-153,139-154,140-155,141-156,142-157,143-158
drivers/staging/rdma/hfi1/mad.h:184-222,185-223,186-224,187-225,188-226
drivers/usb/phy/phy-twl6030-usb.c:73-76
drivers/xen/tmem.c:68-86,69-87
include/linux/brcmphy.h:101-110
sound/soc/codecs/da7218.h:285-291
sound/soc/codecs/da7219.h:457-463
"""
macro_pairs={p:[tuple(map(int,pair.split('-'))) for pair in pairs.split(',')] for p,pairs in (s.split(':') for s in macro_rules.strip().splitlines())}
clean_paths=sorted(macro_pairs)

def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        pick=choices[p].get(i)
        return m.group() if pick is None else m.group(1 if pick=='o' else 3)
    out=pat.sub(resolve,b)
    assert set(choices[p])<=set(range(1,i+1)),p
    if p=='kernel/futex.c':
        # The initial requeue reference must be dropped once, including early goto out_unlock.
        out=change(out,b'\tput_pi_state(pi_state);\n\nout_unlock:\n\tput_pi_state(pi_state);',b'out_unlock:\n\tput_pi_state(pi_state);')
        assert out.count(b'out_unlock:\n\tput_pi_state(pi_state);\n\tdouble_unlock_hb(hb1, hb2);')==1
    if p=='arch/x86/include/asm/fpu/internal.h':
        for token in (b'#define XSTATE_OP(',b'#define XSTATE_XSAVE(',b'#define XSTATE_XRESTORE('):assert out.count(token)==1,token
    if p=='arch/x86/mm/tlb.c':
        assert out.count(b'if (current->active_mm != mm) {')==1 and b'base_pages_to_flush = TLB_FLUSH_ALL;' in out
    if p=='drivers/input/joystick/xpad.c':
        assert pat.sub(b'',out).count(b'static int xpad_start_xbox_one(')==1
    if p=='fs/f2fs/checkpoint.c':
        for token in (b'static int do_checkpoint(',b'static void update_ckpt_flags(',b'static void __remove_dirty_inode(',b'void f2fs_remove_dirty_inode('):assert out.count(token)==1,token
        assert out.count(b'next_free_nid(sbi, &last_nid);')==1 and b'commit_checkpoint(sbi, ckpt, start_blk);' in out
    if p=='fs/f2fs/segment.c':
        assert out.count(b'int f2fs_commit_inmem_pages(')==1 and out.count(b'void f2fs_drop_inmem_pages(')==1
    if p=='fs/f2fs/file.c':
        c=pat.sub(b'',out)
        assert b'ret = mnt_want_write_file(filp);' in c
        start=out.index(b'\n\t/* if in-place-update policy is enabled, don\'t waste time here */\n\tif (need_inplace_update(inode))')
        end=out.index(b'\nstatic int f2fs_move_file_range(',start)
        assert b'<<<<<<<' not in out[start:end] and out[start:end].count(b'static int f2fs_ioc_defragment(')==1
        out=out[:start]+b'\n\treturn 0;\n}\n'+out[end:]
        assert out.count(b'static int f2fs_ioc_defragment(')==1 and out.count(b'static int f2fs_defragment_range(')==1
    if p=='fs/f2fs/node.c':
        assert b'scan_curseg_cache(sbi);\n\n\tup_read(&nm_i->nat_tree_lock);' in out
    if p=='include/net/sock.h':
        c=pat.sub(b'',out)
        assert c.count(b'__u32\t\t\tsk_priority;')==c.count(b'__u32\t\t\tsk_mark;')==1
        assert c.count(b'static inline bool sk_stream_memory_free(')==1 and c.count(b'static inline bool __sk_stream_memory_free(')==1
    if p=='kernel/sched/core.c':
        assert out.count(b'static void cpu_cgroup_fork(')==out.count(b'static void cpu_cgroup_css_free(')==1
    return out

def clean_transform(p,b):
    ls=b.splitlines(keepends=True); remove=set()
    for i,j in macro_pairs[p]:
        i-=1;j-=1;a=ls[i]
        assert 0<j-i<=40 and a==ls[j] and i not in remove and j not in remove,p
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
assert len(before)==240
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='fc5d9efb96bb6c4a229869cc3fe2aa286b67dae82deacad5a4ef7cb73c0683de','R45bn aggregate source/index/output identity mismatch'
assert len(out)==20 and len(complete)==7 and blocks==74 and len(clean_out)==31
assert sum(map(len,macro_pairs.values()))==137
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bn.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==233 and remaining_blocks==1044,(len(after),remaining_blocks)
summary=(f'R45bn_staged_files={len(complete)}\nR45bn_partial_files={len(out)-len(complete)}\nR45bn_reviewed_blocks={blocks}\nR45bn_clean_duplicate_files={len(clean_out)}\nR45bn_remaining_conflicted_files={len(after)}\nR45bn_remaining_text_blocks={remaining_blocks}\n')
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
