#!/usr/bin/env python3
"""R45s: coordinated block, crypto, networking and driver resolutions."""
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
def digest(b):
    b=re.sub(rb'(?m)^([|>]{7} (?:parent of )?)[0-9a-f]+( \(Cumulative upstream release delta v4\.4 to v4\.5\))',rb'\g<1>DELTA\g<2>',b)
    return hashlib.sha256(b).hexdigest()
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
def transform(b,kind):
    def once(data,x,y):
        assert data.count(x)==1,(x,data.count(x))
        return data.replace(x,y)
    def resolve(m):
        o,a,t=m.groups()
        if kind=='ours':return o
        if kind=='theirs':return t
        if kind=='concat':
            assert not a
            return o+t
        if kind=='bios':return t.rstrip(b'\n')+b'\n'+o.split(b'\n',1)[1]
        if kind=='storvsc':
            assert t.startswith(a) and not o
            return t[len(a):]
        if kind=='marvell':return t.splitlines(keepends=True)[0]+o
        if kind=='blk':return once(o,b'blk_queue_enter(q, __GFP_DIRECT_RECLAIM)',b'blk_queue_enter(q, false)')
        if kind=='skheader':return once(o,b'return tfm->keysize;',b'return tfm->has_setkey;') if o.count(b'return tfm->keysize;')==1 else o.replace(b'return tfm->keysize;',b'return tfm->has_setkey;',1)
        if kind=='skcipher':
            assert not a
            return o+t
        if kind=='rds':return o.replace(b'dev_attr->',b'device->attrs.')
        if kind=='tipc':return o.replace(b'b_ptr',b'b')
        if kind=='mdp':return o.split(b'\n#else\n',1)[0].rstrip(b'\n')+b'\n'
        if kind=='xhci':return once(o,b'"renesas,xhci-r8a7742"',b'"renesas,xhci-r8a7742",') .replace(b'    (deprecated:',b'    "renesas,xhci-r8a7793", "renesas,xhci-r8a7795"\n    (deprecated:')
        raise ValueError(kind)
    b=pat.sub(resolve,b)
    if kind=='skcipher':b=once(b,b'\tskcipher->keysize = alg->max_keysize;\n',b'\tskcipher->keysize = alg->max_keysize;\n\tskcipher->has_setkey = alg->max_keysize;\n')
    if kind=='tipc':b=once(b,b'case NETDEV_GOING_DOWN:\n\t\ttipc_reset_bearer(net, b_ptr);',b'case NETDEV_GOING_DOWN:\n\t\ttipc_reset_bearer(net, b);')
    if kind=='xhci':b=once(b,b'"renesas,xhci-r8a7744"\n',b'"renesas,xhci-r8a7744",\n')
    return b

before=index()
assert len(before)==556
rules=r"""arch/s390/kernel/entry.S	concat	1	7583589196ac61056d0430ee0dfb5d98a9305671a56f05e2c14738949bdabe33	5a77debdbe02e61a9cf148324409233e631c137f6a45d7613ccd6da38b42415d	Preserve BPON and add enabled-wait flag paired with cleanup.
net/ipv6/sit.c	theirs	1	5b72f892517c0e1dfda84cd42058ee21abda76d1af8b7bcf8566cce8b211a6cd	05c750168ef35ec69de52237f2e7de6f3445dfbaffc729c80c68ddea068d68ff	Restore device reference paired with tunnel uninit; link ops already assigned before registration.
drivers/gpu/drm/i915/i915_drv.h	bios	1	fb86975a49621915e4d8fae936ce3f5cfaea9503e55d09b2c3eef9111d8cae79	f9d0f99a3573bbccb80250ac91e1b18ce6f7a885987bdbc0e8b16901edbb6819	Combine BIOS prototypes under one comment.
arch/x86/kvm/svm.c	concat	1	f8c9ec0890df253cf8f6f58b53616194c1a630df433aa7a8ec40977f4a223dc4	cfb572770fcb29c1be5be49b27b09ec55b97fbde0d7491d65b53bfa6b07427ef	Preserve branch prediction barrier; restore guest TSC_AUX on entry, host saved/restored separately.
drivers/scsi/storvsc_drv.c	storvsc	1	c113138af353b9f2cb08a76536bfc073f65e05e5c42c72244ef795c68e8de340	e2c33c5fd7d3f7a452f73b201b0caf452bfbd35cdde38706ecd53d6ae85ad0d5	Add FC transport declaration used by merged code; avoid resurrecting unused blacklist flags.
drivers/net/phy/marvell.c	marvell	1	e33c6b774491f5120f42db77f391b4c2ccf4e9352f0a7765c2e920e42e0cf6e4	b9371572626a8969b0aeec8767700dc5c0082f5a4d60fb25d04c319264b952cc	Add DT register initialization while preserving PHY-specific autonegotiation erratum.
block/blk-core.c	blk	1	a132b16968b9dcf10b3fd96c801804eeadfdc983ec92f9fd0757b53084b35d70	95f7b0fe79592144e97ca4050b4510f9e12fbdb7a942d9eaefc031091b1313e0	Use blocking queue-entry Boolean false, preserve lower/same-level bio ordering.
net/ipv4/tcp_output.c	ours	1	1e47b742e483223cdce2ffdefe6ff01764ce5cd036c9ff3b58292d817a552113	d45a842bd09026c3252db8dc192199093f0c2cbd77b26ba67737cdd5d73533a4	Newer ACK helper passes zero GFP and transmit path sets timestamp from tp.
net/ipv4/udp_diag.c	ours	2	3516187d6203532e8bb2b9c08815492839345f9ff8eb4788741e0eb5c14cbf19	421cbf5569c2ed32bf422388982da0c9257fca47089f6bb338f279e134ef2e0c	Preserve additional interface argument matching already merged UDP destroy calls.
include/crypto/skcipher.h	skheader	1	4344ba38ed88ac3d0365846192c70745e222a3a627606d5b9cc9b18aff967f5b	91a19f3d197f090611485d0dfcc8ee4fe91eb25dc280b51ab19369da131f2be0	Preserve numeric default key size and use native has_setkey accessor.
crypto/skcipher.c	skcipher	2	4479fea1a194c95fc24e420d855d603e1a6d74a253b62c5f68956c5565137a4e	672ce52bfbdc08ae92eeceb6769a5a4ce0355ba3b624a6385dd6eafd9f3668b9	Initialize both default key size and native boolean in all three initialization paths.
block/genhd.c	concat	2	ea92a97843b641d06fe2162d4122a0943749f582e98cb5190e0aae3c160da855	496129a5811c24d21d3fccaa2234c9f66f02ad1b18fbe3139dd0a8b3f7b6c749	Keep Samsung diskios and add badblocks attribute and matching registration.
kernel/time/alarmtimer.c	ours	1	debf7e1c31273f09c2b12618fb147314af68ab49b437df076a87c3aa84ee17ce	9a33b8f51249ea438858dac60004f92b7e36fda3708824b7c22583d15635d44e	Preserve inner QPNP conditional closure and existing equivalent resume implementation.
net/rds/ib.c	rds	1	924f74c162dc333229ef1a2ff0c46158dfc5e39ea632b8e17bb85f6783d2724c	708c376745646bf3cec4a695dcf1de620ce5ff3d699fd92fc3a61efe1a26e5e6	Preserve list initialization; update removed dev_attr references to device attrs.
net/tipc/bearer.c	tipc	2	8638031afb2aaa55d702ac78a966f5a2838767a178faf10a59aa1720e8446fdf	9b6bf409cd71e102c28e371107647d2d63a544c2eef1f921f8ae9b0f4f7e3304	Keep MTU validation and update local pointer references consistently to b.
drivers/gpu/drm/msm/mdp/mdp4/mdp4_kms.c	mdp	1	c7f1946eec9d35bf6faaa1dbf60e0fc76eb223fdc8eb28c7106167b150ff50e3	404b25b84700b01eb8b6a5e9830d08d066c49bf6406ff3e2ffeac3013c754d30	Remove orphaned preprocessor branch while preserving vendor IOMMU bus selection.
Documentation/devicetree/bindings/arm/cpus.txt	concat	2	12f29b343ecc0c3e7deffaa636219c232002f8d8d2cdce1bffd6f33bc575c1e6	2008643130587f7ccd4fedd1d59d82f6862ee83b405590e93ef3cdbd9cb84d97	Retain vendor CPU enable methods and add independent upstream entries.
Documentation/devicetree/bindings/usb/usb-xhci.txt	xhci	1	2e70d2c920291c79c2e47b18042f9f89e0c812e45813fe4b0e49c7dfd3350ea4	be1f5ffe54276360a0ec2e615ba3b718f3880e148c7c093b9113af1c3db6994b	Document both vendor RZ bindings and upstream Renesas additions."""
out={}
records=[]
blocks=0
for line in rules.splitlines():
    path,kind,n,expected,result,reason=line.split('\t',5)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==int(n),path
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==expected,path
    b=transform(b,kind)
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    blocks+=len(ms)
    records.append((path,kind,n,expected,result,reason))
assert len(out)==18 and blocks==23
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45s.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45s_staged_files={len(out)}\nR45s_reviewed_blocks={blocks}\nR45s_remaining_conflicted_files={len(after)}\nR45s_remaining_text_blocks={remaining_blocks}\n')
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
