#!/usr/bin/env python3
"""R45ca: reconcile overlapping wireless, emulation, filesystem and networking implementations."""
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
 'arch/mips/math-emu/dsemul.c':None,
 'drivers/net/wireless/ath/ath10k/mac.c':None,
 'drivers/nvme/host/pci.c':{11},
 'fs/devpts/inode.c':None,
 'fs/f2fs/file.c':{3,8},
 'fs/f2fs/namei.c':{12},
 'kernel/cgroup/cgroup.c':{4,16},
 'kernel/trace/ftrace.c':{7},
 'mm/huge_memory.c':{1},
 'net/ipv4/tcp.c':None,
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='drivers/nvme/host/pci.c':return m[3]
        if p=='kernel/trace/ftrace.c':return m[3].replace(b'TRACE_LIST_START, TRACE_LIST_MAX',b'TRACE_LIST_START')
        return m[1]
    out=pat.sub(resolve,b)
    if p=='arch/mips/math-emu/dsemul.c':
        for a in (b'int mips_dsemul(struct pt_regs *regs, mips_instruction ir,',b'break_math = BREAK_MATH(isa16);',b'regs->cp0_epc = (unsigned long)&fr->emul | isa16;',b'bool do_dsemulret(struct pt_regs *xcp)',b'atomic_set(&current->thread.bd_emu_frame, fr_idx);'):assert out.count(a)==1,a
        assert b'unsigned long branch_pc, unsigned long cont_pc)' in out
    if p=='drivers/net/wireless/ath/ath10k/mac.c':
        for a in (b'static int ath10k_mac_tx(struct ath10k *ar,',b'ath10k_mac_tx_h_get_txpath(struct ath10k *ar,',b'static void ath10k_mac_tx_h_fill_cb(',b'ret = ath10k_htt_tx(htt, txmode, skb);'):assert out.count(a)==1,a
        assert out.count(b'ret = ath10k_mac_tx(ar, vif, sta, txmode, txpath, skb);')==3
        assert b'ath10k_mac_tx(ar, txmode, skb)' not in out and b'ar->fw_features' not in out
    if p=='drivers/nvme/host/pci.c':
        assert b'static void nvme_probe_work(struct work_struct *work)' not in out
        assert b'set_bit(NVME_CTRL_RESETTING, &dev->flags);\n\n\tresult = nvme_pci_enable(dev);' in out
    if p=='fs/devpts/inode.c':
        assert out.count(b'struct dentry *devpts_pty_new(')==1 and out.count(b'void devpts_pty_kill(struct dentry *dentry)')==1
        assert b'\tdentry->d_fsdata = NULL;\n\tdrop_nlink(dentry->d_inode);\n\td_delete(dentry);\n\tdput(dentry);' in out
        assert b'd_find_alias(inode)' not in out
    if p=='fs/f2fs/file.c':
        start=out.index(b'static int f2fs_file_mmap(');end=out.index(b'\n}\n',start)
        assert b'f2fs_cp_error' in out[start:end] and b'f2fs_get_encryption_info' not in out[start:end]
        assert b'sb_end_pagefault(inode->i_sb);\nerr:\n\treturn block_page_mkwrite_return(err);' in out
    if p=='fs/f2fs/namei.c':
        assert b'\tif (!dentry)\n\t\treturn ERR_PTR(-ECHILD);\n\n<<<<<<< HEAD\n\tpage = read_mapping_page' in out
    if p=='kernel/cgroup/cgroup.c':
        assert b'\treturn count;\n}\n\nstruct cgroup_subsys_state *of_css(' in out
        assert b'static int proc_cgroupstats_show(' not in out
    if p=='kernel/trace/ftrace.c':
        assert b'if ((op->flags & FTRACE_OPS_FL_RCU) && !rcu_is_watching())\n\t\treturn;\n\n\tbit = trace_test_and_set_recursion(TRACE_LIST_START);' in out
    if p=='mm/huge_memory.c':
        assert b'if (flags & FOLL_WRITE)\n\t\t\t_pmd = pmd_mkdirty(_pmd);' in out
    if p=='net/ipv4/tcp.c':
        assert out.count(b'int tcp_abort(struct sock *sk, int err)')==1 and b'\ttcp_write_queue_purge(sk);\n\trelease_sock(sk);\n\tsock_put(sk);' in out
        assert b'if (i >= sysctl_max_skb_frags || !sg)' in out and b'!sk_check_csum_caps(sk)' in out
    return out

before=index()
assert len(before)==143
assert b'#define BREAK_MATH(micromips)' in pathlib.Path('arch/mips/include/asm/dsemul.h').read_bytes()
assert b'WMI_SERVICE_MESH_11S' in pathlib.Path('drivers/net/wireless/ath/ath10k/wmi.h').read_bytes()
assert re.search(rb'int ath10k_htt_tx\(struct ath10k_htt \*htt,\s*enum ath10k_hw_txrx_mode txmode,',pathlib.Path('drivers/net/wireless/ath/ath10k/htt.h').read_bytes())
assert b'struct dentry *devpts_pty_new(' in pathlib.Path('include/linux/devpts_fs.h').read_bytes()
assert b'devpts_pty_kill(tty->link->driver_data)' in pathlib.Path('drivers/tty/pty.c').read_bytes()
assert b'const struct file_operations proc_cgroupstats_operations = {' in pathlib.Path('kernel/cgroup/cgroup-v1.c').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='434e8095b9b81e0e53c7f384af9bac285396e0980982bc4ee08ed05f069b87bb','R45ca aggregate source/index/output identity mismatch'
assert len(out)==10 and len(complete)==4 and blocks==36 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45ca.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==139 and remaining_blocks==655,(len(after),remaining_blocks)
summary=(f'R45ca_staged_files={len(complete)}\nR45ca_partial_files={len(out)-len(complete)}\nR45ca_reviewed_blocks={blocks}\nR45ca_clean_duplicate_files={len(clean_out)}\nR45ca_remaining_conflicted_files={len(after)}\nR45ca_remaining_text_blocks={remaining_blocks}\n')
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
