#!/usr/bin/env python3
"""R45cj: reconcile remaining F2FS file, directory, header and encrypted symlink interfaces."""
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
choices={p:None for p in ('fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/f2fs.h','fs/f2fs/namei.c')}
clean_paths=[]
def transform(p,b):
    def once(data,a,c):
        assert data.count(a)==1,(p,a,data.count(a))
        return data.replace(a,c)
    def blob(data):
        return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    out=pat.sub(lambda m:m[1],b)
    if p=='fs/f2fs/dir.c':
        out=once(out,b'fail:\n\tup_write(&F2FS_I(inode)->i_sem);\n\tf2fs_update_time(F2FS_I_SB(inode), REQ_TIME);\n',b'fail:\n\tup_write(&F2FS_I(inode)->i_sem);\n')
        assert blob(out)=='a1f52e7fb4c65636a665aaf80beb237d60c67ff1',blob(out)
        assert b'max_depth = MAX_DIR_HASH_DEPTH;\n\t\tf2fs_i_depth_write(dir, max_depth);' in out
    if p=='fs/f2fs/file.c':
        out=once(out,b'\tatomic_dec(&sbi->wb_sync_req[NODE]);\n\tif (ret)\n\t\tgoto out;\n\t}\n',b'\tatomic_dec(&sbi->wb_sync_req[NODE]);\n\tif (ret)\n\t\tgoto out;\n')
        assert blob(out)=='b59dc8dc7e176ad04a992fff9ffb1b10f6c775ef',blob(out)
    if p=='fs/f2fs/f2fs.h':
        out=once(out,b'enum inode_type {\n\tDIR_INODE,\t\t\t/* for dirty dir inode */\n\tFILE_INODE,\t\t\t/* for dirty regular/symlink inode */\n\tNR_INODE_TYPE,\n};\n\n',b'')
        orig=once(out,b'int __init f2fs_create_root_stats(void);',b'void __init f2fs_create_root_stats(void);')
        orig=once(orig,b'static inline int __init f2fs_create_root_stats(void) { return 0; }',b'static inline void __init f2fs_create_root_stats(void) { }')
        assert blob(orig)=='0135fc4d4c14618f964429d28f869e24fd3ea9fa',blob(orig)
        assert out.count(b'enum inode_type {')==1
    if p=='fs/f2fs/namei.c':
        assert blob(out)=='afbf78d6cc85c41cf99a7d716f70f1805b3ef29a'
        out=once(out,b'static const char *f2fs_encrypted_follow_link(struct dentry *dentry, void **cookie)\n{\n\tstruct inode *inode = d_inode(dentry);',b'static const char *f2fs_encrypted_get_link(struct dentry *dentry,\n\t\t\t\t\t   struct inode *inode,\n\t\t\t\t\t   struct delayed_call *done)\n{')
        out=once(out,b'\tput_page(page);\n\treturn *cookie = target;',b'\tput_page(page);\n\tif (!IS_ERR(target))\n\t\tset_delayed_call(done, kfree_link, target);\n\treturn target;')
        out=once(out,b'\t.follow_link\t= f2fs_encrypted_follow_link,\n\t.put_link\t= kfree_put_link,',b'\t.get_link\t= f2fs_encrypted_get_link,')
        assert out.count(b'.get_link')==2 and b'.follow_link' not in out and b'.put_link' not in out
    return out

before=index()
assert len(before)==96
signature=rb'void \*fscrypt_get_symlink\(struct inode \*inode, const void \*caddr,\s*unsigned int max_size\)'
assert re.search(signature,pathlib.Path('include/linux/fscrypt_supp.h').read_bytes())
assert re.search(signature,pathlib.Path('fs/crypto/hooks.c').read_bytes())
fs=pathlib.Path('include/linux/fs.h').read_bytes()
assert b'(*get_link) (struct dentry *, struct inode *, struct delayed_call *);' in fs
assert b'extern void kfree_link(void *);' in fs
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='c3eabe5692a8aee3a4626fc4a257b535c06ba1d5134ce79e5e10e2f29dc9b30a','R45cj aggregate source/index/output identity mismatch'
assert len(out)==4 and len(complete)==4 and blocks==46 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cj.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==92 and remaining_blocks==330,(len(after),remaining_blocks)
summary=(f'R45cj_staged_files={len(complete)}\nR45cj_partial_files={len(out)-len(complete)}\nR45cj_reviewed_blocks={blocks}\nR45cj_clean_duplicate_files={len(clean_out)}\nR45cj_remaining_conflicted_files={len(after)}\nR45cj_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
