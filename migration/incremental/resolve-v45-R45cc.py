#!/usr/bin/env python3
"""R45cc: reconcile duplicate Ethernet and F2FS implementations and preserve vendor interfaces."""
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
 'drivers/net/ethernet/renesas/sh_eth.c':None,
 'kernel/cgroup/cgroup.c':{1,2},
 'drivers/mmc/host/sdhci.c':{1,2,4,5,6,7},
 'fs/locks.c':None,
 'fs/f2fs/debug.c':{1,2,3,4,5,6,7},
 'net/ipv4/tcp_ipv4.c':{1,2,3,4,6,7,8},
 'net/ipv6/tcp_ipv6.c':None,
 'include/net/sock.h':{5},
 'kernel/events/core.c':{1},
 'drivers/usb/gadget/function/f_midi.c':{1,4},
 'drivers/watchdog/watchdog_dev.c':{1,2},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='drivers/net/ethernet/renesas/sh_eth.c':
            if i==1:return t
            return o.replace(b'cpu_to_edmac(mdp, ',b'cpu_to_le32(')
        if p=='kernel/cgroup/cgroup.c':return o+t if i==1 else o
        if p=='drivers/usb/gadget/function/f_midi.c':return o if i==1 else t
        if p=='drivers/watchdog/watchdog_dev.c':
            return o.splitlines(keepends=True)[0 if i==1 else 1]
        return o
    out=pat.sub(resolve,b)
    if p=='drivers/net/ethernet/renesas/sh_eth.c':
        start=out.index(b'static struct sh_eth_cpu_data r8a7740_data = {');end=out.index(b'\n};',start)+3
        table=out[start:end]
        assert b'.hw_crc' not in table and table.count(b'\t.no_ade\t\t= 1,\n')==1
        table=table.replace(b'\t.no_ade\t\t= 1,\n',b'\t.no_ade\t\t= 1,\n\t.hw_crc\t\t= 1,\n')
        out=out[:start]+table+out[end:]
        for a in (b'static struct sh_eth_cpu_data r7s72100_data = {',b'static struct sh_eth_cpu_data r8a7740_data = {',b'static void sh_eth_chip_reset_r8a7740('):assert out.count(a)==1,a
        assert b'cpu_to_edmac(' not in out and b'rxdesc->len = cpu_to_le32(buf_len << 16);' in out
        assert b'if (rxdesc)\n\t\trxdesc->status |= cpu_to_le32(RD_RDLE);' in out
    if p=='kernel/cgroup/cgroup.c':
        for h in (b'cpuset.h',b'delay.h',b'psi.h',b'nsproxy.h',b'proc_ns.h'):assert out.count(b'#include <linux/'+h+b'>')==1,h
        assert out.count(b'#include <net/sock.h>')==1
    if p=='drivers/mmc/host/sdhci.c':
        for a in (b'Controller never released inhibit bit(s)\\n',b'Timeout waiting for h/w interrupt\\n',b'Got command interrupt 0x%08x even though no command operation was in progress.\\n',b'Got data interrupt 0x%08x even though no data operation was in progress.\\n'):assert out.count(a)==1,a
        assert b'pr_debug(DRIVER_NAME ": Timeout waiting for "' in out
    if p=='fs/locks.c':
        assert out.count(b'locks_remove_posix(filp, current->files);')==2
        assert out.count(b' * Detect close/fcntl races and recover by zapping all POSIX locks')==2
    if p=='fs/f2fs/debug.c':
        assert out.count(b'static void update_general_status(')==1
        assert out.count(b'static struct dentry *f2fs_debugfs_root;')==1
        assert b'blks_per_sec = BLKS_PER_SEC(sbi);' in out
        assert b'for (i = 0; i < NR_EXTENT_CACHES; i++)' in out and b'si->ext_mem[i] += atomic_read(&eti->total_ext_node)' in out
        assert b'quota datas:' in out and b'Extent Cache (Block Age):' in out
    if p=='net/ipv4/tcp_ipv4.c':
        assert out.count(b'static void tcp_v4_send_ack(const struct sock *sk,')==1
        assert out.count(b'tcp_v4_send_ack(sk, skb,')==2
        assert b'crypto_memneq(hash_location, newhash, 16)' in out and b'req->rsk_rcv_wnd >> inet_rsk(req)->rcv_wscale' in out
        assert b'if (tcp_checksum_complete(skb)) {\n\t\t\treqsk_put(req);' in out
        assert b'.diag_destroy\t\t= tcp_abort,' in out and b'.proto_cgroup\t\t= tcp_proto_cgroup,' in out
    if p=='net/ipv6/tcp_ipv6.c':
        assert b'crypto_memneq(hash_location, newhash, 16)' in out and b'AF_INET6, 128, key->key, key->keylen,' in out
        assert b'if (!tcp_filter(sk, skb))\n\t\t\tnsk = tcp_check_req(sk, skb, req, false);' in out
    if p=='include/net/sock.h':
        assert out.count(b'(*diag_destroy)(struct sock *sk, int err);')==1
        assert b'(*proto_cgroup)(struct mem_cgroup *memcg);' in out
    if p=='kernel/events/core.c':
        assert out.count(b'static inline int __pmu_filter_match(')==1 and out.count(b'static inline int pmu_filter_match(')==1
        assert out.count(b'core_initcall(perf_workqueue_init);')==1
    if p=='drivers/usb/gadget/function/f_midi.c':
        assert out.count(b'return alloc_ep_req(ep, length);')==1
        assert b'free_ep_req(midi->out_ep, req);\n\t\t\treturn err;' in out
    if p=='drivers/watchdog/watchdog_dev.c':
        for h in (b'jiffies.h',b'kernel.h',b'watchdog.h',b'workqueue.h',b'miscdevice.h'):assert out.count(b'#include <linux/'+h+b'>')==1,h
    return out

before=index()
assert len(before)==135
assert b'struct usb_request *alloc_ep_req(struct usb_ep *ep, size_t len);' in pathlib.Path('drivers/usb/gadget/u_f.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='6f67e3515e2a8e3315915b2c27e455f436d65ffbbc9975ed1718edc2029f1330','R45cc aggregate source/index/output identity mismatch'
assert len(out)==11 and len(complete)==3 and blocks==38 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cc.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==132 and remaining_blocks==578,(len(after),remaining_blocks)
summary=(f'R45cc_staged_files={len(complete)}\nR45cc_partial_files={len(out)-len(complete)}\nR45cc_reviewed_blocks={blocks}\nR45cc_clean_duplicate_files={len(clean_out)}\nR45cc_remaining_conflicted_files={len(after)}\nR45cc_remaining_text_blocks={remaining_blocks}\n')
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
