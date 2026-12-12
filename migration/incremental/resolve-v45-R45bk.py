#!/usr/bin/env python3
"""R45bk: reconcile block request flags, filesystem validation, V4L2 compat and PowerPC relocation."""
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
        if p=='include/linux/blk_types.h':
            assert b'__REQ_NO_TIMEOUT,' in o and b'__REQ_URGENT,' in o and b'__REQ_BYPASS,' in o and not t
            return o
        if p=='fs/ext4/ialloc.c':
            assert not o
            return o
        if p=='fs/btrfs/volumes.c':
            if b'BTRFS_MAX_DATA_CHUNK_SIZE' in o:
                return change(o,b'1024 * 1024 * 1024',b'SZ_1G')
            assert b'btrfs_check_chunk_valid' in o
            return o
        if p=='drivers/media/v4l2-core/v4l2-compat-ioctl32.c':
            assert b'assign_in_user' in o and b'ctrl_class' in o and b'which' in t
            return o.replace(b'->ctrl_class',b'->which')
        if p=='arch/powerpc/kernel/module_64.c':
            assert o.replace(b'addi  r2,  r2,',b'addi r2, r12,')==t
            return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='include/linux/blk_types.h':
        out=change(out,b'#define REQ_MQ_INFLIGHT\t\t(1ULL << __REQ_MQ_INFLIGHT)\n',b'#define REQ_MQ_INFLIGHT\t\t(1ULL << __REQ_MQ_INFLIGHT)\n#define REQ_NO_TIMEOUT\t\t(1ULL << __REQ_NO_TIMEOUT)\n')
        for name in (b'NO_TIMEOUT',b'URGENT',b'BYPASS'):
            assert out.count(b'__REQ_'+name+b',')==1 and out.count(b'#define REQ_'+name+b'\t')==1
    if p=='fs/ext4/ialloc.c':
        assert b'ext4_init_inode_bitmap(' not in out and b'Inode bitmap for bg 0 marked ' in out
        assert b'Failed to init inode bitmap for group' not in out and b'ext4_validate_inode_bitmap(sb, desc, block_group, bh)' in out
    if p=='fs/btrfs/volumes.c':
        assert out.count(b'max_chunk_size = BTRFS_MAX_DATA_CHUNK_SIZE;')==1 and out.count(b'ret = btrfs_check_chunk_valid(root, leaf, chunk, logical);')==1
        assert out.count(b'invalid chunk num_stripes: %u')==1
    if p=='drivers/media/v4l2-core/v4l2-compat-ioctl32.c':
        assert b'->ctrl_class' not in out and out.count(b'assign_in_user(&kp->which, &up->which)')==1 and out.count(b'assign_in_user(&up->which, &kp->which)')==1
        assert out.count(b'count > V4L2_CID_MAX_CTRLS')==2 and b'if (aux_space < count * sizeof(*kcontrols))' in out
    if p=='arch/powerpc/kernel/module_64.c':
        assert out.count(b'case R_PPC64_ENTRY:')==1 and b'addi  r2,  r2, (.TOC.-func)@l' in out
    return out

rules=r"""include/linux/blk_types.h 1 0 100644 0fb65843ec1e8522461dfe2d308c06e6fe33e2af 6e951f2a26d59d7b2a1f76ee294eb92e70c1dff5 86a38ea1823f3307caec422941fcb15dcf7c4e25 9824521572ceef1102a316270e8eb8531406889430f73908971a3b316cea071c 216f60437a2660fd1bdc220b04534e75ea6445946c2ced7cd65f776622cf9d6f dda7379399d3de5759f432b87eda0e08ad5d5a15f964567102ef1a7c67267939 Restore vendor no-timeout request flag and missing macro; retain urgent and encryption-bypass flags.
fs/ext4/ialloc.c 2 0 100644 1b8024d26f654c5458c7e84db5a2c439adc6500e 5dc77cb4b292f94ea332d51c99b6578336f6a8b1 acc0ad56bf2f43c5c3a95502342e83a28f8b4148 993140b93fb38204d836596bf6f6fe556150aefc0e71d9ae3b12f70095a7037c c208e3f7f24d3e1588827952f73b46bb207bebd141063c16fb2204df7d479561 0ca99fcd1ae37ecf05fe9697d34374258097b2a86df4a43f1bd8a10104bb875d Retain vendor inline bitmap initialization and group-zero corruption guard; do not resurrect obsolete helper or uninitialized error check.
fs/btrfs/volumes.c 2 0 100644 a23399e8e3aba2f63d4c0cee90932d073d3bd113 dd5e5482593a1f39f1fb6d5cb0df5a21207892e5 366b335946fae763e380ed884792df5efe07a2c9 7b9857daf2a818fe8efab1746f51b8c574b9af4da9baf24e2d40c7477e00c91c b84a88b10e8db6336060b133ba496e7cb276be67a43ec1f10182e908989f6f2e 065b43ce4683cb1bf3f5c10539c4643efd3af63fd70d5d9e61b8dd6a5093a659 Retain newer centralized chunk validation and 64-bit maximum data chunk size; use native SZ_1G.
drivers/media/v4l2-core/v4l2-compat-ioctl32.c 2 0 100644 327e83ac2469ecad9d7e86aa9ca3c5c0c72cf572 5d2ca8b003fd3952710f69efb9d9900824fd5496 8fd84a67478a77423cc6bc051e0654276561502c be7aa82b9db60904ca5602cf17d456d997013d22ebe9bcc1c7681bf08f3c3a30 eb2279c5136fca269c34c63743e06f8e203add751c4390a634c55f422d325a7d 95d0adab2e874f7a44a4c7b8b4c32de0a96084aaf51434577cc747b4bdbcebf8 Preserve hardened userspace-to-userspace copying and count bounds; adopt native which member.
arch/powerpc/kernel/module_64.c 1 0 100644 68384514506b7725346d4b1cefd61048459efa24 0a96b19413976aa8241bf934de25ba6e36bc99eb 08b7a40de5f85ab1c6f7e5ed205ca52edd5ab12c 10d5ed7917b18201ce3ee25553977a09b8352f4ec4da7298d27732d957bfd09e 8ecced7364f3039e62caaa42b30f7c7939cdcf2f01905ba2ada7e239bacb63f2 366e57ec221214f43525993abb85cf336478ad423e339b4735111422367de58f Retain correct addi register comment matching actual encoded instruction."""

before=index()
assert len(before)==255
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
assert len(out)==5 and len(complete)==5 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bk.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==250 and remaining_blocks==1222,(len(after),remaining_blocks)
summary=(f'R45bk_staged_files={len(complete)}\nR45bk_partial_files={len(out)-len(complete)}\nR45bk_reviewed_blocks={blocks}\nR45bk_remaining_conflicted_files={len(after)}\nR45bk_remaining_text_blocks={remaining_blocks}\n')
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
