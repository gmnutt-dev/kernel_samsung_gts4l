#!/usr/bin/env python3
"""R45ar: reconcile BPF map lifetimes, Qualcomm RCG, cpuset and NAPI busy polling."""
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
def transform(p,b):
    def resolve(m):
        o,base,t=m.groups()
        if p in ('kernel/bpf/arraymap.c','kernel/bpf/syscall.c','drivers/clk/qcom/clk-rcg2.c','kernel/cgroup/cpuset.c'):return o
        if p=='kernel/cgroup/cgroup.c':
            if b'cpuset_post_attach_flush();' in t:
                assert b'out_unlock_rcu:' in o
                return o
            return m.group()
        if p=='include/net/busy_poll.h':return t
        if p=='net/core/dev.c':
            if b'#include <linux/sctp.h>' in t:return o+t
            if b'NETIF_F_CSUM_MASK' in o:return o
            if b'napi_skb_free_stolen_head' in o:
                return b'\t\tif (NAPI_GRO_CB(skb)->free == NAPI_GRO_FREE_STOLEN_HEAD) {\n\t\t\tnapi_skb_free_stolen_head(skb);\n\t\t} else {\n'
            if b'NAPI_STATE_NO_BUSY_POLL' in t:return t
            if b'napi_hash_add(napi);' in t:return o+t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='net/core/dev.c':
        out=change(out,b'\tbusy_poll = napi->dev->netdev_ops->ndo_busy_poll;',b'\tif (!napi->dev->netdev_ops)\n\t\tgoto out;\n\tbusy_poll = napi->dev->netdev_ops->ndo_busy_poll;')
        assert out.count(b'bool sk_busy_loop(struct sock *sk, int nonblock)')==1
        assert out.count(b'\tnapi_hash_add(napi);')==1
    if p=='kernel/bpf/arraymap.c':
        assert out.count(b'static void *perf_event_fd_array_get_ptr(')==1 and out.count(b'const struct bpf_map_ops cgroup_array_map_ops = {')==1
    if p=='kernel/bpf/syscall.c':
        assert out.count(b'static void bpf_map_show_fdinfo(')==1 and out.count(b'const struct file_operations bpf_map_fops = {')==1
    if p=='drivers/clk/qcom/clk-rcg2.c':
        assert out.count(b'static int clk_gfx3d_determine_rate(')==1 and out.count(b'const struct clk_ops clk_gfx3d_ops = {')==1 and b'update_config(rcg);' not in out
    if p=='kernel/cgroup/cgroup.c':assert b'cpuset_post_attach_flush();' not in out and b'ss->post_attach();' in out
    return out

rules=r"""kernel/bpf/arraymap.c 1 0 b0799bced518691bd847a16973be74184bcdcbaf 0dc0d8d757af210129640a0029132254ce15bb84 89ebbc4d1164fea26bdcb62561bd15838be6a2db 09a84e6920ac7fc799fc772fbcb68bc50525d3281aea5228c4346b0d93728a8a 90247ac8e4c7ad633fbb1afa124f424015180f36481b9df751e832f4a390f73d 01172bd8573b31c9a0e5dfa698b745ea36a51fd55d63a42c3e604292458b517e Preserve newer perf-file ownership and RCU release; retain cgroup array operations rather than duplicate obsolete perf helpers.
kernel/bpf/syscall.c 1 0 3b39550d84856494d43aefe926457add41d2a435 d71b2873fcc16e97951a47ef162c3fccdfc41795 637397059f763564b535cfda2e4eaa9bf1d34fad 308d1877735b7984fcc11afb6670ecb8e220efd99b48bea967c1c91a2e0557b4 99f468874e028a7a1dc6ef048d2528fbf73979f4d0294627c02ea0dd463f8fa6 ba0537dc25b3ec2fa371fba7868e066a056b9bda30edae2702173172f80ba725 Preserve newer map fdinfo, freeze, mmap and poll operations; avoid duplicate map file operations.
drivers/clk/qcom/clk-rcg2.c 1 0 b544bb302f79894c0d3c6599858c7f0c8b113433 728391bdac230c459b1492dd07822d704f0c7a7d a071bba8018c40424d4d7f02ea80c9622c4d1b26 b9d83a737faec1d690240d3d51679b0111c28559ff2a11ee3842daf179c2de81 096a64b4411ee7af545b5a4acf572392bc88f8754eaf550c01853dfdf7386f1e 9e7a1376ca518ae9da61f7ea68876ca8e74d0393f4e87a9139b975c6f25cc379 Preserve vendor GPU and display RCG operations, clock enable and failure diagnostics; upstream GPU rate selection is already present.
kernel/cgroup/cpuset.c 1 0 02a8ea5c99632907b2ae887015c59bd4ad35da9d 6ed866c15c9f037f89a80310b015ba0520f85588 41989ab4db571cbf93d1a12738bc9afc3411e019 0c70270a79ed3909e15c39d5706bca43cc112a1abf873b01a82195eb6e30e845 decfc4a50e3f2af7d5e83d91acf20caf3d3196a8e4b83975fac897b47274376d 1b99cedcd655f790dd5c1afc1792ea7f0174f9b559f7679a8abe3c7fe7082a51 Preserve vendor subsystem post_attach callback and migration workqueue flush.
kernel/cgroup/cgroup.c 21 20 470f6536b9e8cfb029eedb5ecdb3c3e8c3c341be de5a875c3f16a1af9d258a9717434ab6847453d7 d27904c193daa1d8a8680522093254cfde376177 bd4056543b5be827102fd4b7c3f86de5816984d4bb59f245e6963494df0148ad 0429c077869c8007e111d0291fe1d25fb7f83aed64c5c6556ddfd039c2f6ae7c 73de7cac1900d27b69e2080be70c19fd7662bda91061b1b83c655262d64b9d72 Resolve only write-start error path; vendor post_attach flush already occurs after releasing threadgroup lock in write_finish.
include/net/busy_poll.h 1 0 1d67fb6b23a04a88a8bcd85422f5f97df9024a05 5677cbaebcbe836070e641b068ee68902707de7e 2fbeb1313c0f4f78ac82ddf6c18d1016a901f99a 2a0c36b8962fd24008f19c72ea5d6bea9c442e71c06e8c6db473980fb3defab2 f978ed9050ee916f7686d9db19adf365609584d65b6f97e308572137326c44a1 d5bcff7cc33179997fd28251f3e71c786bf5dc1ea6d520a77508ea037f3ec518 Use upstream out-of-line busy poll interface matching merged net/core/dev.c.
net/core/dev.c 5 0 ae00b894e67555257b1ba81dd57cecec72eed161 1cc710d1175ebedb8384e5a69ae23619964a416f 0ef061b2badcd1334d2146735c30e32b7b39998c c1bb3794822cebf0b448661c4a731f01498300f5eb13db5b850a3788c1d04b16 fbf7e46a7c02f1a354a892e668ca2538b4ec9c4baa4d6393238813622f9f7228 a806aeb8c88c554d7fe1ca5d2b16bb03120ce50659ef5ea625c60df63b3b34f7 Integrate NAPI hash registration and exclusion, preserve vendor NPSVC and RCU lists, SCTP and TCP headers, highdma and stolen-head cleanup; retain null netdev ops check."""

before=index()
assert len(before)==361
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1)},p
    b=pathlib.Path(p).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==n and digest(b)==inputhash,p
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==blockhash,p
    b=transform(p,b)
    assert digest(b)==outputhash,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',b))==left,p
    assert len(list(pat.finditer(b)))==left,p
    out[p]=b
    if left==0:complete.add(p)
    blocks+=n-left
    records.append((p,n,left,blockhash,inputhash,outputhash,reason))
assert len(out)==7 and len(complete)==6 and blocks==11
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ar.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==355 and remaining_blocks==1400,(len(after),remaining_blocks)
summary=(f'R45ar_staged_files={len(complete)}\nR45ar_partial_files={len(out)-len(complete)}\nR45ar_reviewed_blocks={blocks}\nR45ar_remaining_conflicted_files={len(after)}\nR45ar_remaining_text_blocks={remaining_blocks}\n')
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
