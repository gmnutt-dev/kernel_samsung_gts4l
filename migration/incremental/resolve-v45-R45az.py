#!/usr/bin/env python3
"""R45az: reconcile Android dm-verity, FEC and AVB interfaces."""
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
    out=pat.sub(lambda m:m[1],b)
    if p=='drivers/md/dm-verity-target.c':
        a=b'static int verity_alloc_zero_digest(struct dm_verity *v)\n'
        assert out.count(a)==2
        first=out.index(a); second=out.index(a,first+len(a)); end=out.index(b'/*\n * Target parameters:',second)
        out=out[:second]+out[end:]
        out=change(out,b'#define DM_VERITY_OPTS_MAX\t\t(2 + DM_VERITY_OPTS_FEC)',b'#define DM_VERITY_OPTS_MAX\t\t(3 + DM_VERITY_OPTS_FEC)')
        assert out.count(a)==1 and out.count(b'static int verity_parse_opt_args(')==1
        assert b'DM_VERITY_OPT_AT_MOST_ONCE' in out and b'io->io_retry < IO_RETRY_MAX' in out
        assert b'if (v->validated_blocks)\n\t\t\targs++;' in out
    if p=='drivers/md/dm-verity-fec.c':
        out=change(out,b'\tstruct kobject *kobj = &f->kobj_holder.kobj;\n\n\tif (!verity_fec_is_enabled(v))',b'\tstruct kobject *kobj;\n\n\tif (!f)\n\t\treturn;\n\tkobj = &f->kobj_holder.kobj;\n\n\tif (!verity_fec_is_enabled(v))')
        out=change(out,b'\tmempool_destroy(f->extra_pool);\n\tkmem_cache_destroy(f->cache);',b'\tmempool_destroy(f->extra_pool);\n\tmempool_destroy(f->output_pool);\n\tkmem_cache_destroy(f->cache);')
        for name in (b'data_bufio',b'bufio'):
            out=change(out,b'\tif (f->'+name+b')\n\t\tdm_bufio_client_destroy(f->'+name+b');',b'\tif (!IS_ERR_OR_NULL(f->'+name+b'))\n\t\tdm_bufio_client_destroy(f->'+name+b');')
        assert b'block = block - v->hash_start + v->data_blocks;' in out
        assert b'res = div64_u64(offset,' in out and out.count(b'fio->level++;')==out.count(b'fio->level--;')==1
        assert b'if (is_zero)\n\t\t\t\tgoto done;' in out
    if p=='drivers/md/dm-verity-fec.h':
        assert b'DM_VERITY_FEC_MAX_RECURSION\t4' in out and b'unsigned level;' in out and b'atomic_t corrected;' in out
    if p=='drivers/md/dm-verity.h':
        assert b'unsigned long *validated_blocks;' in out and b'int io_retry;' in out
    return out

rules=r"""drivers/md/dm-verity-target.c 13 0 100644 ccf41886ebcf49790fe7fddb4aa7f9e581f0bbe3 5990ea1c8f0725d0df39394ba05924a6037aaf4b 5c5d30cb6ec59bba067fa3f97808353004ea8aec d60ff46b89c8769c56f9e5e46f30d4fe1911c77f1d6fc2558dd315d7479e33a7 4a36b0a6019a8b497031bf42270a31c71d91b60a003806f2dbebc5906d8438bb 099023a29eb9254c181ef53870cd8e92daba4f65d904b7e9b541fdacaf44275c Preserve newer vendor verification and AVB diagnostics; remove duplicate feature parsers and count all three non-FEC options.
drivers/md/dm-verity-fec.c 1 0 100644 - ca61404c404c2d1c1010a12f51edf71497f394d6 1cc10c4de70101ace370a7716c2a0d5f42887ce2 641451d4bd4804729b22284b2c563aad05d798c85e0e6ca62c6c5704ac35a316 61c2a8e4216f4aa99ef94cad3da8ae2452a8bff669a83cff1987e81cd105d98d 5eb2148adff49b81481424aebf250b5e600e486329af3586cb412546fc5bd46b Preserve vendor recursion, metadata offset, division, buffer release and counters; fix missing output pool cleanup and invalid bufio destruction.
drivers/md/dm-verity-fec.h 1 0 100644 - b8e21cef3ad1937ccdac3a042e498a8995812057 7fa0298b995e9e3f1ac25c2356c758fad8b65d34 47cb109136cb39610f6f06e3420f7b74cb977bbd8264f5a9ab987a9795e81584 6c55f47c9b3806018a2f728e8fb63ec2648fcd062212a88386ff51acacc6698a 65aa4e0a299d406232aa2c95f7444b250c87ed800e966dd91bc164025c1f69d6 Match vendor FEC recursion state and corrected-error sysfs lifetime.
drivers/md/dm-verity.h 1 0 100644 - d1527b7d185166a7cef2909abeda9e2bc1a4e949 fb419f422d7316f4e4e120cdb275e5222b3972f5 3ef3666be1d9c516ea927ed99a3bc12299a6621559ad894629a683ae6441803b e59a6336405487d9472aeb40746a51b4513564788e497ad757ffd95ef2a13cf1 3364ac558af28c6697a014445b1109eaa3f987df67b24f518d541f0baf252a40 Preserve vendor validated block bitmap, retry state and exported AVB interfaces."""

before=index()
assert len(before)==316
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
assert len(out)==4 and len(complete)==4 and blocks==16
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45az.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==312 and remaining_blocks==1321,(len(after),remaining_blocks)
summary=(f'R45az_staged_files={len(complete)}\nR45az_partial_files={len(out)-len(complete)}\nR45az_reviewed_blocks={blocks}\nR45az_remaining_conflicted_files={len(after)}\nR45az_remaining_text_blocks={remaining_blocks}\n')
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
