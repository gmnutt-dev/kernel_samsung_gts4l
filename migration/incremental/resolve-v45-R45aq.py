#!/usr/bin/env python3
"""R45aq: reconcile Adreno power parsing, IPv6 DAD, vhost, Samsung printk and XFS xattrs."""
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
        if p=='fs/xfs/xfs_xattr.c':
            if b'arraytop' in o:return t
            assert b'int\t\terror;' in o
            return o
        if p in ('drivers/gpu/drm/msm/adreno/adreno_device.c','net/ipv6/addrconf.c','drivers/vhost/vhost.c','kernel/printk/printk.c'):return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='fs/xfs/xfs_xattr.c':
        out=change(out,b'context->count = -1;\t/* insufficient space */\n\t\treturn 1;',b'context->count = -1;\t/* insufficient space */\n\t\tcontext->seen_enough = 1;\n\t\treturn 0;')
        a=b'\t\t\tif (ret)\n\t\t\t\treturn ret;'
        assert out.count(a)==2
        out=out.replace(a,b'\t\t\tif (ret || context->seen_enough)\n\t\t\t\treturn ret;')
        assert out.count(b'arraytop = context->count')==1 and out.count(b'if (!capable(CAP_SYS_ADMIN))')==1
        assert out.count(b'if (context.count < 0)\n\t\treturn -ERANGE;')==1
    if p=='drivers/gpu/drm/msm/adreno/adreno_device.c':
        assert b'config.fast_rate' not in out and out.count(b'"qcom,chipid"')==1
    if p=='net/ipv6/addrconf.c':
        a=out.index(b'static void addrconf_dad_stop('); e=out.index(b'static int addrconf_dad_end(',a); s=out[a:e]
        s=change(s,b'\tif (ifp->flags&IFA_F_TEMPORARY) {',b'\tif (dad_failed) {\n\t\tspin_lock_bh(&ifp->lock);\n\t\tifp->flags |= IFA_F_DADFAILED;\n\t\tspin_unlock_bh(&ifp->lock);\n\t}\n\n\tif (ifp->flags&IFA_F_TEMPORARY) {')
        s=change(s,b'\t\tif (dad_failed)\n\t\t\tifp->flags |= IFA_F_DADFAILED;\n',b'')
        assert s.count(b'ifp->flags |= IFA_F_DADFAILED;')==1 and b'IFA_F_PERMANENT || !dad_failed' in s
        out=out[:a]+s+out[e:]
        out=change(out,b'\t    (dev->type != ARPHRD_RAWIP) &&\n\t    (dev->type != ARPHRD_INFINIBAND)) {',b'\t    (dev->type != ARPHRD_RAWIP)) {')
    if p=='drivers/vhost/vhost.c':
        a=out.index(b'int vhost_vq_init_access('); e=out.index(b'EXPORT_SYMBOL_GPL(vhost_vq_init_access);',a); s=out[a:e]
        assert b'if (!vq->private_data)\n\t\treturn 0;' in s and s.count(b'vhost_get_user(')==1 and s.count(b'vq->is_le = is_le;')==1
    if p=='kernel/printk/printk.c':
        assert out.count(b'#define LOG_ALIGN __alignof__(struct printk_log)')==1 and out.count(b'__packed __aligned(4)')==1 and out.count(b'#define SEC_LOG_MAGIC')==1
    return out

rules=r"""drivers/gpu/drm/msm/adreno/adreno_device.c 2 0 1ea2df524face33946754a826e6a6857ed7567e8 4ecc3ad762ef1a412c2eb46c0769fe33951b6684 950d27d26b30e07aef548fa6f1ee416baa4ce4b9 e0ca6ae6bbfb7d74d4be012efc30902ee0b3f3bb355be77f2ef94833a34be650 f55ea0a41e1b9d5b6907a7bd2b4d7d9365cd0f7e5b397b5ba68c3b63ed1b66b2 1712b136a396fb5e73c53010bdaad4c508c0ecbfc35b750ad06eda0c38d128ab Retain vendor chip-ID-only bind; power levels and speed bins parsed in adreno_gpu.c rather than obsolete bind-time flat rates.
net/ipv6/addrconf.c 2 0 1f21087accab258e5be6cc104f8b8ced13fedd6d 93a30a9b14a0ca068d0a7ca9e783fd1e2a5c0390 bdd7eac4307a0802fb767e843c92dd81aa730d3a 700549b3706dc50f66c5ac8722b77b0276e35051a05f64d45ab3ff7ad9828642 7409d5a16c5a8b2da6c458f235a49ceed2842e45e369eaa095e260397636374c 8f068b3dd23be6576187ac80be374597df230323959dcb19b3f18ca35e88a9fc Mark duplicate-address failures before any deletion including temporary addresses under the address lock; retain vendor retry and RAWIP handling, remove redundant InfiniBand predicate.
drivers/vhost/vhost.c 2 0 ad2146a9ab2d4b19cca5469402c203ade61e8545 a69556744ae3c2495098d64776c52fe74592c5b5 236553e81027c15b089cdf2a0d4378f60e3f8d6a 5eb565fb2c51203d1979fcf0ae9a4a3085026521f9b91d46831b81ff733ecfd1 b725357858820cd5c02af836e62b6c60161947463aae012763deff1c10b654e2 1715831e2bb10e6069b5eb899ad8cb6d949125b25e9f90b9dedd0ce7c6ee71a3 Retain IOTLB-aware access, endian rollback on error and newer reset-time endian policy.
kernel/printk/printk.c 2 0 2ce8826f1053d801f0b003f5a3e67de0fdfe8e30 effa149b02eb1b55667d6557ab73aeed0e259837 c963ba534a784f456a5a2f1375025eaf1f27ccdd 9d7a9fdf00de34573c76b48e88a3b406dc9bac1b84bcd69d18ded041dd71f820 872a421f966060afeecb29e34304fe4ba286f241a20397d973f8458dc034c447 e50267988ba8e7fed4039326c52e30a698442ca539d0e86052ca427ac324c447 Preserve Samsung persistent log and process metadata; upstream packed alignment and LOG_ALIGN already implemented.
fs/xfs/xfs_xattr.c 2 0 839b35ca21c69320c736ac636ef681b1362402ce 9beaf192b4bb6aee050a786db6bd888332cfc86f 110f1d7d86b0b4ab5a0fa72d8f752d5b29ea9e5f cf106458516b44a21c1b61b9a264a261307f939e6bc7c5e94fdead6d5b70e2fc c23e6b473e3aa2931d8b66385d8d77a5f4a99dcd8592718543c59f7114554016 a386f53038ea09610c02d681f5edd33d0c0583d2e2e34f7bc4aebc7280178140 Integrate namespace selection and privilege check; retain seen_enough buffer exhaustion protocol in helper and ACL early exits plus final ERANGE handling."""

before=index()
assert len(before)==366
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
assert len(out)==5 and len(complete)==5 and blocks==10
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45aq.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==361 and remaining_blocks==1411,(len(after),remaining_blocks)
summary=(f'R45aq_staged_files={len(complete)}\nR45aq_partial_files={len(out)-len(complete)}\nR45aq_reviewed_blocks={blocks}\nR45aq_remaining_conflicted_files={len(after)}\nR45aq_remaining_text_blocks={remaining_blocks}\n')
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
