#!/usr/bin/env python3
"""R45ci: reconcile F2FS node, inode and pathname backports."""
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
 'fs/f2fs/node.c':None,
 'fs/f2fs/inode.c':None,
 'fs/f2fs/namei.c':{1,2,3,4,5,6,7,8,9},
 'fs/f2fs/f2fs.h':{13,14,20},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if choices[p] is not None and i not in choices[p]:return m[0]
        return m[1]
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    def blob(data):
        return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    if p=='fs/f2fs/node.c':
        a=b'\tnew = __alloc_nat_entry(nid, false);\n\tif (!new)\n\t\treturn;\n\n\te = __lookup_nat_cache(nm_i, nid);'
        once(a,a.replace(b'\n\te =',b'\n\tdown_write(&nm_i->nat_tree_lock);\n\te ='))
        # The newer implementation checks checkpoint errors at the common
        # exit after submitting pending node writes. Do not bypass that exit.
        start=out.index(b'int f2fs_sync_node_pages(');end=out.index(b'\n}\n',start)+3
        fn=out[start:end]
        a=b'\t\t\tif (unlikely(f2fs_cp_error(sbi))) {\n\t\t\t\tpagevec_release(&pvec);\n\t\t\t\treturn -EIO;\n\t\t\t}\n\n'
        assert fn.count(a)==1
        fn=fn.replace(a,b'')
        assert b'if (nwritten)\n\t\tf2fs_submit_merged_write(sbi, NODE);\n\n\tif (unlikely(f2fs_cp_error(sbi)))\n\t\treturn -EIO;' in fn
        out=out[:start]+fn+out[end:]
        assert blob(out)=='6255925c9be7de3fed07df5a8c3fd9e8dc8e19ae'
    if p=='fs/f2fs/inode.c':
        start=out.index(b'void f2fs_update_inode_page(');end=out.index(b'\n}\n',start)+3
        fn=out[start:end]
        for a,c in ((b'\tint ret = 0;\n',b''),(b'\t\treturn 0;',b'\t\treturn;'),(b'\treturn ret;\n',b'')):
            assert fn.count(a)==1
            fn=fn.replace(a,c)
        out=out[:start]+fn+out[end:]
        assert blob(out)=='bea9140154f3d3c6956cf78028cad8bc27a9b1cc'
    if p=='fs/f2fs/namei.c':
        # Retain the newer placement of balance operations. The vendor
        # source already balances on completion of create/symlink/mknod/tmpfile.
        for a in (b'\tino = inode->i_ino;\n\n',b'\tinode_nohighmem(inode);\n\tinode->i_mapping->a_ops = &f2fs_dblock_aops;\n\n',b'\tinode->i_op = &f2fs_special_inode_operations;\n\n',b'\t\tinode->i_mapping->a_ops = &f2fs_dblock_aops;\n\t}\n\n'):
            once(a+b'\tf2fs_balance_fs(sbi, true);\n\n\tf2fs_lock_op(sbi);',a+b'\tf2fs_lock_op(sbi);')
        for tabs in (b'\t',b'\t\t'):
            a=tabs+b'f2fs_balance_fs(sbi, true);\n\n'
            once(a+a,a)
        # Verify the reviewed hypothetical vendor-side reconstruction.
        # Its already integrated plain symlink VFS API differs from the vendor.
        # Keep the five unresolved encrypted-symlink conflicts for API review.
        hypothetical=pat.sub(lambda m:m[1],out)
        assert blob(hypothetical)=='afbf78d6cc85c41cf99a7d716f70f1805b3ef29a'
        assert hypothetical.count(b'f2fs_balance_fs(sbi, true);')==11
    if p=='fs/f2fs/f2fs.h':
        assert b'void f2fs_update_inode_page(struct inode *inode);' in out
        assert b'void f2fs_balance_fs(struct f2fs_sb_info *sbi, bool need);' in out
        assert out.count(b'void f2fs_init_extent_tree(struct inode *inode);')==1
        assert b'f2fs_init_extent_tree(struct inode *,' not in out
        assert b'void f2fs_init_read_extent_tree(struct inode *inode, struct page *ipage);' in out
        assert b'void f2fs_init_age_extent_tree(struct inode *inode);' in out
    return out

before=index()
assert len(before)==98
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='823c6b6f720c8e0ec6262461d127ee22a733f0bc788e600900ee27f34df09602','R45ci aggregate source/index/output identity mismatch'
assert len(out)==4 and len(complete)==2 and blocks==41 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45ci.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==96 and remaining_blocks==376,(len(after),remaining_blocks)
summary=(f'R45ci_staged_files={len(complete)}\nR45ci_partial_files={len(out)-len(complete)}\nR45ci_reviewed_blocks={blocks}\nR45ci_clean_duplicate_files={len(clean_out)}\nR45ci_remaining_conflicted_files={len(after)}\nR45ci_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
