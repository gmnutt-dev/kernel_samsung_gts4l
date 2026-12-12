#!/usr/bin/env python3
"""R45cm: reconcile ARM IOMMU, pinctrl, UNIX sockets, scheduler and HCI interfaces."""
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
 'drivers/iommu/io-pgtable-arm.c':None,
 'drivers/pinctrl/qcom/pinctrl-msm8996.c':None,
 'kernel/sched/fair.c':None,
 'net/bluetooth/hci_core.c':None,
 'net/unix/af_unix.c':None,
}
clean_paths=[]
def transform(p,b):
    ms=list(pat.finditer(b))
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if p=='net/bluetooth/hci_core.c':return m[3]
        if p=='kernel/sched/fair.c':return m[1].replace(b'\tidle_enter_fair(this_rq);\n\n',b'')
        if p=='net/unix/af_unix.c':
            if i==2:
                # Keep the peek/GC barrier, then restore the descriptor
                # transfer helpers with upstream per-user inflight accounting.
                return m[1]+b'}\n\nstatic void unix_detach_fds(struct scm_cookie *scm, struct sk_buff *skb)\n{\n'+ms[0][3]+b'\n'+m[3]
            if i==3:return m[3]
            if i==4:return m[1].replace(b'out_unlock:\n',b'')
        return m[1]
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='drivers/iommu/io-pgtable-arm.c':
        # Keep vendor cookie-aware allocation and table metadata masking;
        # use upstream's equivalent granule helper. Vendor unmap uses a
        # full TLB flush at its common exit rather than range callbacks.
        once(b'& ~((1ULL << (d)->pg_shift) - 1)))',b'& ~(ARM_LPAE_GRANULE(d) - 1ULL)))')
        once(b'cptep = __arm_lpae_alloc_pages(1UL << data->pg_shift,',b'cptep = __arm_lpae_alloc_pages(ARM_LPAE_GRANULE(data),')
        assert b'iopte_val(pte)' in out and b'if (unmapped)\n\t\tiop->cfg.tlb->tlb_flush_all(iop->cookie);' in out
        assert b'tlb->tlb_add_flush(' not in out and out.count(b'#define iopte_deref(')==1
    if p=='drivers/pinctrl/qcom/pinctrl-msm8996.c':
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()=='3f3ffc22b49ac2d407e4cff29e5118096160fd3f'
        # Upstream reorders enumerators and tables but has the same pin
        # groups, function names and mux slots. Preserve vendor ordering.
        for token in (b'msm_mux_',b'PINGROUP(',b'FUNCTION('):
            assert {l.strip() for l in ms[0][1].splitlines() if token in l}=={l.strip() for l in ms[0][3].splitlines() if token in l}
    if p=='net/bluetooth/hci_core.c':
        assert b'static void hci_req_sync_complete(' not in out and b'static int __hci_req_sync(' not in out
        assert out.count(b'static int hci_reset_req(')==1 and b'__hci_req_sync(hdev, hci_reset_req, 0, HCI_CMD_TIMEOUT, NULL)' in out
    if p=='kernel/sched/fair.c':
        assert b'if (cpu_isolated(this_cpu))\n\t\treturn 0;' in out and b'idle_enter_fair(' not in out
    if p=='net/unix/af_unix.c':
        # The vendor already moved to iolock. Apply the upstream datagram
        # wait loop without holding it while waiting for incoming packets.
        out=out.replace(b'&u->readlock',b'&u->iolock').replace(b'implies readlock unlocked',b'implies iolock unlocked')
        once(b'\tint unix_sock_count = 0;\n',b'')
        once(b'\t\t\tunix_sock_count++;\n',b'')
        assert out.count(b'static void unix_detach_fds(')==1 and out.count(b'static int unix_attach_fds(')==1 and out.count(b'static void unix_destruct_scm(')==1
        assert out.count(b'unix_notinflight(scm->fp->user, scm->fp->fp[i]);')==1
        assert out.count(b'unix_inflight(scm->fp->user, scm->fp->fp[i]);')==1
        start=out.index(b'static int unix_dgram_recvmsg(struct socket *sock,');end=out.index(b'\n}\n',start)+3
        fn=out[start:end]
        assert fn.count(b'mutex_lock(&u->iolock);')==1 and fn.count(b'mutex_unlock(&u->iolock);')==2
        assert b'out_unlock:' not in fn and b'noblock' not in fn and b'__skb_wait_for_more_packets(sk, &err, &timeo, last)' in fn
        assert b'&u->readlock' not in out and b'spin_lock(&unix_gc_lock);\n\tspin_unlock(&unix_gc_lock);' in out
    return out

before=index()
assert len(before)==86
# Verify the real merged declarations before changing dependent source.
unix_h=pathlib.Path('include/net/af_unix.h').read_bytes()
assert re.search(rb'void unix_inflight\(struct user_struct \*user, struct file \*fp\);',unix_h)
assert re.search(rb'void unix_notinflight\(struct user_struct \*user, struct file \*fp\);',unix_h)
assert b'iolock, bindlock' in unix_h
hci=pathlib.Path('net/bluetooth/hci_request.c').read_bytes()
assert b'int __hci_req_sync(struct hci_dev *hdev, int (*func)' in hci
assert b'int hci_req_sync(struct hci_dev *hdev, int (*req)' in hci
assert b'idle_enter_fair' not in pathlib.Path('kernel/sched/sched.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='bd27c7bdc3f5863fa6b9f8c50daa732b100f951a797f0abf0444b86cf03558fd','R45cm aggregate source/index/output identity mismatch'
assert len(out)==5 and len(complete)==5 and blocks==14 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cm.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==81 and remaining_blocks==270,(len(after),remaining_blocks)
summary=(f'R45cm_staged_files={len(complete)}\nR45cm_partial_files={len(out)-len(complete)}\nR45cm_reviewed_blocks={blocks}\nR45cm_clean_duplicate_files={len(clean_out)}\nR45cm_remaining_conflicted_files={len(after)}\nR45cm_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
