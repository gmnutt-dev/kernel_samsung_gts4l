#!/usr/bin/env python3
"""R45aw: reconcile tunnel statistics, block requests, VXLAN, RNG and key flags."""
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
        if p=='include/net/ip_tunnels.h':
            assert o.endswith(base) and b'iptunnel_pull_offloads' in o
            return o[:-len(base)]+t
        if p=='net/ipv4/ip_vti.c':
            return change(o,b'iptunnel_xmit_stats(err, &dev->stats, dev->tstats);',b'iptunnel_xmit_stats(dev, err);')
        if p=='drivers/block/mtip32xx/mtip32xx.c':
            return change(o,b'blk_mq_alloc_request(dd->queue, 0, __GFP_RECLAIM, true)',b'blk_mq_alloc_request(dd->queue, 0, BLK_MQ_REQ_RESERVED)')
        if p=='drivers/net/vxlan.c':
            return change(o,b'\t\t\t\t\trcu_read_unlock();',b'\t\t\t\t\tcb->args[1] = err;\n\t\t\t\t\trcu_read_unlock();')
        if p=='drivers/char/random.c':return o
        if p=='include/linux/key.h':
            assert t.startswith(base)
            return o+t[len(base):]
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='include/linux/key.h':
        bits=re.findall(rb'(?m)^#define KEY_FLAG_\w+\s+(\d+)\s',out)
        assert len(bits)==len(set(bits)) and out.count(b'#define KEY_FLAG_KEEP')==1
    if p=='drivers/char/random.c':assert out.count(b'unsigned long get_random_long(void)')==1
    if p=='net/ipv4/ip_vti.c':assert out.count(b'iptunnel_xmit_stats(dev, err);')==1 and out.index(b'int pkt_len = skb->len;')<out.index(b'err = dst_output(')
    return out

rules=r"""include/net/ip_tunnels.h 1 0 62a750a6a8f8cb32c9eb5d8d160aa94a20898473 077c6ee966ec286d4a7a1646c5e362c7ade4e230 dda9abf6b89c14afddf71562c763bdd6bb7d85c3 fe923677687efb3d5e9557a17696e42e613c312211188da4b2f47a491918baf9 1c9da13a2a5e2e13089e2c412174e1b3c3d431561db0186bf5275487e8d82073 12b787afccca1dc0b716e160b09becfd7dc18a7ef7d4a53fe54be9d9e78edd73 Preserve vendor offload helper and adopt upstream device-based statistics signature matching merged body.
net/ipv4/ip_vti.c 1 0 4d8f0b6987777ab6c096fadbce538c53cbcad24b 0c0cfbf9e53e47e0c6a35e26f337f21d2a5fc498 5cf10b777b7e4bb8b1037201a2c8bfeeb031c7cc e79cc8802f96cd194ddd24f80bc8101b0bb20d6f53e61bbb056f01142b104e48 a66b84d8f854528719eb3db478ecdc026135765f92aeeea7d8c0d557df4f4b04 cea64c12405cbaa6b89719fd2d40d1f88f08c8cf9d65f375c4de79af3b422ff5 Use new stats signature while retaining packet length captured before dst_output consumes skb.
drivers/block/mtip32xx/mtip32xx.c 1 0 3457ac8c03e2f3cfe10c8a2ccc26f9a706039831 55d3d1da72dee7aa071eaf8dd9dcb2d31b76892e 9b180dbbd03cc822c776e636183614bf59a76d3d 2542c67a95cb9af708a77d318aa7081834176d1241492c742e2dbfc4eb9f82e0 8b2a7922c7643ad0be37e103264436dc5d7a249747ace386dd5e4a37645a5eb5 c23ef3dc81aca69f371281629bd1ae27caf37d5942459559c5a5ce6ed2c1c799 Use native reserved request flag with three-argument allocator; preserve removal and ERR_PTR checks.
drivers/net/vxlan.c 1 0 ba363cedef80820feb11b5ce6f5f347f8a575d12 e9d158e57cfffb23c552f24746db868ee7cd3054 1c32bd10479730a73f2832fa7f15ef3d845941db 888c75a3755ef2e62b09795d7207beea7b0d33d36f9be3d02fc76f908a465d63 1ba823a3eb9cc668ed176f60abaf8edc92bf7d93d0a9092e26c15d0259120ad0 1ce193aa4796b6b21e05afb09aa338704764358bb843d1d2189307fda3d4a3d9 Propagate dump failure via callback argument while retaining RCU unlock on early exit.
drivers/char/random.c 1 0 d0da5d852d41e5588bb9bd192431a403a9696848 08d96d58f1f2f03f991a6bb97c8e5b9120e77cb4 b583e53366306db870a0d61918156f41985f075e bb64291dd98b5e8728da1f3c08dbc6e488bb8bbf58e61c996172e041f7f18970 dab13ac2d212ed532624fc9dfb0c6954fff474e2c3b217b717fda4734e150612 e91d292c21d9f26ff62887442a00e5f258883bcd3a791e16a4e1ea10c58d82f7 Preserve vendor software-mixed random word policy without restoring architecture RNG shortcut.
include/linux/key.h 1 0 66f70524398594598fb721cf284ebdf1403d8566 af071ca73079dd328ca8e8ef9036c7f6c43c1132 7321ab8ef949c8fb73da592e75c3dacddf723b6f 643e5d12f4e450a6d34d25d330d46e085be95619dd698a33b24e6bfa9d89ebe4 5c1193e77547de7141ee7587c3d0a3ee9b2c19c6cc9d19d37724b294d7f59447 310726f0022f9b338a7f1c3681da95172e1ca9a47f17f35ff4e4a358911a1176 Preserve vendor key state flags and add native KEEP bit at unused position 12."""

before=index()
assert len(before)==334
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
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
assert len(out)==6 and len(complete)==6 and blocks==6
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45aw.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==328 and remaining_blocks==1356,(len(after),remaining_blocks)
summary=(f'R45aw_staged_files={len(complete)}\nR45aw_partial_files={len(out)-len(complete)}\nR45aw_reviewed_blocks={blocks}\nR45aw_remaining_conflicted_files={len(after)}\nR45aw_remaining_text_blocks={remaining_blocks}\n')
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
