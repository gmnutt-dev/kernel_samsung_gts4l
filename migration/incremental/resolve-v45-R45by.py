#!/usr/bin/env python3
"""R45by: duplicate-first reconciliation of overlapping backports and clean merged definitions."""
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
 'include/linux/page-flags.h':{3,4,5},
 'include/linux/blkdev.h':{2},
 'drivers/net/wireless/ath/ath10k/mac.c':{3,12},
 'include/linux/mm.h':{3},
 'fs/f2fs/file.c':{21},
 'drivers/usb/gadget/function/f_midi.c':{5},
}
clean_paths=['arch/Kconfig','arch/arm64/Kconfig','drivers/pinctrl/qcom/Kconfig','include/linux/skbuff.h','arch/arm/boot/dts/imx25-pinfunc.h','mm/mmap.c','mm/page_alloc.c','drivers/staging/android/lowmemorykiller.c','arch/arm64/include/asm/pgtable.h']
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if i not in choices[p]:return m[0]
        return m[3] if p=='drivers/usb/gadget/function/f_midi.c' else m[1]
    out=pat.sub(resolve,b)
    if p=='include/linux/page-flags.h':
        for a in (b'__TESTCLEARFLAG(',b'PAGEFLAG(',b'__PAGEFLAG(',b'TESTSCFLAG('):
            assert len(re.findall(rb'(?m)^#define '+re.escape(a),out))==1,a
    if p=='include/linux/blkdev.h':
        assert b'static inline bool blk_rq_is_passthrough(struct request *rq)\n{\n\treturn rq->cmd_type != REQ_TYPE_FS;\n}' in out
    if p=='drivers/net/wireless/ath/ath10k/mac.c':
        assert out.count(b'bool ath10k_mac_tx_frm_has_freq(struct ath10k *ar)')==1
        assert out.count(b'static void ath10k_mac_tx_h_fill_cb(')==1
    if p=='include/linux/mm.h':
        assert b'extern unsigned long stack_guard_gap;' in out and b'static inline unsigned long vm_start_gap(' in out
        assert out.count(b'int vma_is_stack_for_task(struct vm_area_struct *vma, struct task_struct *t);')==1
        assert b'static inline int stack_guard_page_start(' not in out
    if p=='fs/f2fs/file.c':
        start=out.index(b'static int f2fs_ioc_get_encryption_pwsalt(');end=out.index(b'\n}\n',start)+3
        part=out[start:end]
        assert part.count(b'\tmnt_drop_write_file(filp);\n')==2
        part=part.replace(b'\t}\n\tmnt_drop_write_file(filp);\ngot_it:',b'\t}\ngot_it:')
        assert part.count(b'mnt_want_write_file(filp)')==part.count(b'mnt_drop_write_file(filp)')==1
        assert part.count(b'down_write(&sbi->sb_lock)')==part.count(b'up_write(&sbi->sb_lock)')==1
        assert b'goto out_err;' in part
        out=out[:start]+part+out[end:]
    if p=='drivers/usb/gadget/function/f_midi.c':
        start=out.index(b'static void f_midi_free(struct usb_function *f)');end=out.index(b'\n}\n',start)+3
        part=out[start:end]
        assert part.count(b'opts->func_inst.f = NULL;')==1
        assert part.count(b'kfifo_free(&midi->in_req_fifo);')==1 and part.index(b'kfifo_free(')<part.index(b'kfree(midi);')
        assert b'status = kfifo_alloc(&midi->in_req_fifo,' in out
    return out

def clean_transform(p,b):
    def remove_second(s):
        nonlocal b
        assert b.count(s)==2,(p,s)
        at=b.rindex(s);b=b[:at]+b[at+len(s):]
    if p=='arch/Kconfig':
        symbols=[prefix+suffix for prefix in ('ARCH_MMAP_RND_BITS','ARCH_MMAP_RND_COMPAT_BITS') for suffix in ('','_MIN','_MAX','_DEFAULT')]+['HAVE_ARCH_MMAP_RND_BITS','HAVE_ARCH_MMAP_RND_COMPAT_BITS']
        for sym in symbols:
            # The identical stanza includes only indented properties/help and blank lines.
            blocks=re.findall(rb'(?m)^config '+sym.encode()+rb'\n(?:(?:[ \t][^\n]*|)\n)*',b)
            assert len(blocks)==2 and blocks[0]==blocks[1],(sym,blocks)
            remove_second(blocks[0]);assert len(re.findall(rb'(?m)^config '+sym.encode()+rb'\n',b))==1
        assert b.count(b'config HAVE_EXIT_THREAD\n')==1 and b.count(b'config HAVE_COPY_THREAD_TLS\n')==1
    elif p in ('arch/arm64/Kconfig','drivers/pinctrl/qcom/Kconfig'):
        sym=b'ILLEGAL_POINTER_VALUE' if p.startswith('arch/') else b'PINCTRL_MSM8996'
        blocks=re.findall(rb'(?m)^config '+sym+rb'\n(?:(?:[ \t][^\n]*|)\n)*',b)
        assert len(blocks)==2 and blocks[0]==blocks[1],p
        remove_second(blocks[0]);assert b.count(b'config '+sym+b'\n')==1
        if p.startswith('drivers/'):assert b.count(b'config PINCTRL_MSM8998\n')==1
    elif p=='include/linux/skbuff.h':
        block=re.search(rb'(?m)^#define rb_to_skb\(rb\)[^\n]*\n(?:#define skb_rb_[^\n]*\n){4}\n',b).group()
        remove_second(block)
        for sym in (b'rb_to_skb',b'skb_rb_first',b'skb_rb_last',b'skb_rb_next',b'skb_rb_prev'):assert len(re.findall(rb'(?m)^#define '+sym+rb'\(',b))==1
    elif p=='arch/arm/boot/dts/imx25-pinfunc.h':
        s=re.search(rb'(?m)^#define MX25_PAD_A22__FEC_TDATA2[^\n]*\n',b).group();remove_second(s)
    else:
        hdr={'mm/mmap.c':'linux/mm.h','mm/page_alloc.c':'linux/page_ext.h','drivers/staging/android/lowmemorykiller.c':'linux/swap.h','arch/arm64/include/asm/pgtable.h':'asm/bug.h'}[p]
        remove_second(b'#include <'+hdr.encode()+b'>\n')
    return b

before=index()
assert len(before)==147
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='8cd6f9d024bff39983f7c82f982f32c9fbfa348bcbd4f481e0f06381d1c9db26','R45by aggregate source/index/output identity mismatch'
assert len(out)==6 and len(complete)==0 and blocks==9 and len(clean_out)==9
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45by.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==147 and remaining_blocks==712,(len(after),remaining_blocks)
summary=(f'R45by_staged_files={len(complete)}\nR45by_partial_files={len(out)-len(complete)}\nR45by_reviewed_blocks={blocks}\nR45by_clean_duplicate_files={len(clean_out)}\nR45by_remaining_conflicted_files={len(after)}\nR45by_remaining_text_blocks={remaining_blocks}\n')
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
