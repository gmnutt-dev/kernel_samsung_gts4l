#!/usr/bin/env python3
"""R45bb: reconcile AF_ALG atomic lifetimes, message queues and NFS error classification."""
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
        if p in ('crypto/af_alg.c','include/crypto/if_alg.h','crypto/algif_skcipher.c'):
            return o
        if p=='ipc/mqueue.c':
            assert b'lookup_one_len2(' in o and b'inode_lock' in t
            return o.replace(b'mutex_lock(&d_inode(root)->i_mutex);',b'inode_lock(d_inode(root));').replace(b'mutex_lock_nested(&d_inode(mnt->mnt_root)->i_mutex, I_MUTEX_PARENT);',b'inode_lock_nested(d_inode(mnt->mnt_root), I_MUTEX_PARENT);')
        if p=='fs/nfs/pnfs.c':
            if b'nfs_error_is_fatal' in t:
                assert all(x in o for x in (b'-ERESTARTSYS',b'-EIO',b'-ENOSPC',b'-EROFS',b'-E2BIG'))
                return t
            return m.group()
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='crypto/af_alg.c':
        out=change(out,b'\talg_sk(sk2)->nokey_refcnt = nokey;\n',b'')
        assert out.count(b'void af_alg_release_parent(')==1 and out.count(b'atomic_inc_return_relaxed(&ask->refcnt)')==1
        assert out.count(b'atomic_set(&alg_sk(sk2)->nokey_refcnt, 1);')==1
        assert b'alg_sk(sk2)->nokey_refcnt = ' not in out
    if p=='include/crypto/if_alg.h':
        assert out.count(b'atomic_t refcnt;')==out.count(b'atomic_t nokey_refcnt;')==1
        assert out.count(b'int af_alg_accept(struct sock *sk, struct socket *newsock, bool kern);')==1
    if p=='crypto/algif_skcipher.c':
        assert out.count(b'static int skcipher_check_key(')==1 and out.count(b'static struct proto_ops algif_skcipher_ops_nokey = {')==1
        assert b'ZERO_OR_NULL_PTR(sreq->tsg)' in out and b'atomic_dec(&pask->nokey_refcnt);' in out
    if p=='ipc/mqueue.c':
        assert out.count(b'lookup_one_len2(')==2 and b'mutex_lock(&d_inode(root)->i_mutex)' not in out
        assert out.count(b'inode_lock(d_inode(root));')==out.count(b'inode_unlock(d_inode(root));')==1
        assert out.count(b'inode_lock_nested(d_inode(mnt->mnt_root), I_MUTEX_PARENT);')==out.count(b'inode_unlock(d_inode(mnt->mnt_root));')==1
    if p=='fs/nfs/pnfs.c':
        assert out.count(b'if (IS_ERR(lseg) && !nfs_error_is_fatal(PTR_ERR(lseg)))')==1
    return out

rules=r"""crypto/af_alg.c 4 0 100644 a8e7aa3e257bbc3c6254b82d2966b9fde3031184 368263a0bb39f473b36f3d622408179a24526302 f5e18c2a48527bb3f5bbdc5202b37577689710b3 5b0105d9f9860bbf22234cd2e9c9a861d3559612e2feb9e7e8a57329dd274ba1 c2e74abe3a795f45740a254c3a05d7ff930d8c47c72b27f095112e50d83c01c9 ce0311e967c80a94d9d78fc12113c5992fa93750be4c774ec5d731c69e13e061 Retain vendor atomic parent reference and key state accounting; remove obsolete scalar assignment after accept.
include/crypto/if_alg.h 2 0 100644 018afb264ac261ea5dea2f3afa547cf9a8f7a202 7cb2e3f24147d7a2c254416c4033bb1e04205793 a2bfd7843f18f6e79d8bc7e5743b031345153053 3007fe1ffd579dd593de491df44416fa06b8e91c9123334cbddba84f5d295c64 7438e93ae435d27fce3f49929b1c19f756d209d2c196c7cb15a71777cc0dd6d7 0eb0e6c4ce8386c35a248427e79e164035ceb40ebcdcdac4071e26f9b6167550 Match atomic counters and kern-aware accept ABI.
crypto/algif_skcipher.c 2 0 100644 634b4d1ab6817d56343d5b8b24b29cd34de422d1 0e200bf5aa82dec581ccacde8d39bbd628736839 28556fce42671e2f182d5239d3dc6468e5b1d970 7aa18a2baec6228622b22aafe5e9c1dbfb547a3052be28a804f0b9470f153d3d 3ae1212b449afdb8e7d3288399186a4837da240c484e34695169a869171b13f5 c49e0d299d4c407cc3793cd3913de68fc568d713b84a5f30fa3cba24eb48ea7a Preserve zero-allocation guard and atomic key transition consistent with AF_ALG core.
ipc/mqueue.c 2 0 100644 161a1807e6efb0fe8e773c41dafc8b4a76b38f71 0a1afa17bf5f21b6ba6baa4acfdc0cbb435d7ae7 781c1399c6a3b0fa0b81c9567dd3096276a17d65 f5887c5b067a746d1adeb3613cc572bc7d95439fd9777d46a1d1e6deecf8c74e c62127f2afaf59cfa350c228ae0f87bed1597282e01626e6b22d22221c01bc41 538813c07e798a5660c603026f599ba07e20b67a3d7b0db2dbc7f73337c3c3df Use native inode lock wrappers with mount-aware vendor lookup and matching unlock.
fs/nfs/pnfs.c 2 1 100644 bec0384499f76dd1acc8fb13bbf34c2ee17e6a9b c932cc648179e9d231d32c07b684850a814ce904 2fa483e6dbe2e4a0e4333bf2d76cfd861073232b 9cb6b466e0248ec05b6eabfa53a20e4d3d26e2a97cfcbd9d6b03b37d670db81f bc59684510bd4f4cd0f9408f2a0c1a3355ac693767592a2ae0d497b70031a6bd e8b0f166e34b417efcdfd1c6ec2d4f037f4ffe65b4ec0584ad55d1d8ff4b19e8 Use native fatal-error helper identical to vendor switch; defer coordinated layout-return serialization."""

before=index()
assert len(before)==306
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,mode,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',10)
    n,left=int(n),int(left)
    assert before[p]=={str(i):(mode,oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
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
assert len(out)==5 and len(complete)==4 and blocks==11
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bb.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==302 and remaining_blocks==1302,(len(after),remaining_blocks)
summary=(f'R45bb_staged_files={len(complete)}\nR45bb_partial_files={len(out)-len(complete)}\nR45bb_reviewed_blocks={blocks}\nR45bb_remaining_conflicted_files={len(after)}\nR45bb_remaining_text_blocks={remaining_blocks}\n')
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
