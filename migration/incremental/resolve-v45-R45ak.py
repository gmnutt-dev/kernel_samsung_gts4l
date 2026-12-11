#!/usr/bin/env python3
"""R45ak: reconcile encrypted dentry validation, USB and network conflicts."""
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
        if p=='fs/ext4/crypto.c':
            a=b'\tci = EXT4_I(d_inode(dir))->i_crypt_info;\n'
            assert o.count(a)==1
            check=t[t.index(b'\tif (ci && ci->ci_keyring_key'):t.index(b'\t/* this should eventually')]
            return o.replace(a,a+b'\n'+check.rstrip(b'\n')+b'\n')
        return o
    out=pat.sub(resolve,b)
    if p=='fs/ext4/crypto.c':
        assert out.count(b'ci->ci_keyring_key->flags')==1 and out.count(b'static int ext4_d_revalidate(')==1
    return out

rules=r"""fs/ext4/crypto.c 1 0 1a0835073663ff3f1dad1f376328de5e2b1332ce f5099a3386ecbdca54629a7909b3286fc0bbab39 38f7562489bbb0ccdea3085bbfcbcf4098210203 c8bddd0f2b17a402fcf6597ccc55e0a450fb5cb79362757d747c63a312eefa09 911d09881c3dfe0ebf3a8080575b6b9cee8e30812cb64914c1ca73897d0b97c3 c881782cdb84fe7be501a01048a87570dabf95ad01a5d7eb9c8ecd3607eb13bf Integrate key revocation invalidation and dead-key checks while retaining LOOKUP_RCU fallback and referenced parent dentry.
net/sctp/ipv6.c 1 0 ec529121f38a03c4b3e2317249cd0694fd619d3f 4c5c49f11f096358874d75d04a1b5a9210ddd95f ce46f1c7f133ad5b114e4c2cd571d26c2b9ee901 13ddb9cfb9dfdcac06948bf7a6aeb551d2e62a3968bf6935d2de39bd164fdd0d 1221164876aa85b58e3f2d88ac2d18463a1b51334f319ea36114696c25d9a675 c48a14723caf343d16eb8a0e950f8f6f910fbfc27dd7af6f6356d353a28e62b2 Retain address comparison helper with explicit port equality and IPv4 mapped and link-local scope checks.
drivers/usb/serial/qcserial.c 1 0 9919d2a9faf278177aacf32c149fda22b00a1d83 ddd4fd3f42f44952d2e0b0d3d4086d23df127902 1bc6089b90083a05e0ef3e4ff71c0ef752e3831a 828c60f97ad5b0f7a34bfdd7d725b9543d547cee87a22c3a1d35c24d971b5e34 446008828982a3459b4188beba6c8c1c006f7b427432cf8e9f26241f5d13bf36 46dcf9d2d225f1d8c6eb52231c098eef7ff76dab50df8a1f338b1a8fc905bcb7 Retain newer Sierra Wireless IDs including all upstream additions.
drivers/usb/gadget/u_f.h 1 0 1d5f0eb685521c3a3ce6942571b78413161c54ef 2f03334c68741fc1bedcb4590fc61ff2d456db62 4247cc098a8915c49286ff4c57978f77d89f1125 fba389c21067eedd4e16442d033a38c962ab9669d2d02c571ac12aea6760db0a 0a5a43dc611c46bbc3e652d976c0099cdddca25eca3c5287433cd34d9e930377 6a9032678ad1c6f01cf5f8a7b32c9f9e9de558b58740096b7ab235317e41f1e2 Retain size_t two-argument allocator matching vendor implementation and buffer nulling on free.
drivers/net/ethernet/mellanox/mlx4/en_clock.c 1 0 038f9ce391e626f02d3fe2f51a19fbd4b08a2711 1e27b3a52845c3de3ecf6989ae3c814898b52adc 1494997c4f7e3bef36141ea439d812ca9bb1a335 1b7a2c42e4bda820a0b594b0ef4f38a8cb356964330643d651f3d12fe60351d8 54c9d2735ab67177460c5b07ee36528395437588995279248ae5133f71c98481 db257f562e8b349eba2fe31fa43f4ea7567fecf3c4bb36db839c775772e0e98d Retain wider multiplication and guarded rounding; avoid duplicate wrap period definition."""

before=index()
assert len(before)==397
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
assert len(out)==5 and len(complete)==5 and blocks==5
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ak.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==392 and remaining_blocks==1459,(len(after),remaining_blocks)
summary=(f'R45ak_staged_files={len(complete)}\nR45ak_partial_files={len(out)-len(complete)}\nR45ak_reviewed_blocks={blocks}\nR45ak_remaining_conflicted_files={len(after)}\nR45ak_remaining_text_blocks={remaining_blocks}\n')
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
