#!/usr/bin/env python3
"""R45ba: reconcile USB gadget queues, ReiserFS xattrs, SR-IOV and documentation."""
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
        if p=='Documentation/device-mapper/verity.txt':
            assert b'check_at_most_once' in o and t.rstrip() in o
            return o
        if p=='Documentation/filesystems/f2fs.txt':
            assert not o and t==base.replace(b'greedy aproach',b'greedy approach')
            return o
        if p=='drivers/usb/gadget/function/f_sourcesink.c':
            if b'return alloc_ep_req(ep, len);' in o:return o
            assert b'for (i = 0; i < 8; i++)' in o
            return change(t,b'\t\tcase USB_SPEED_SUPER:\n',b'\t\tcase USB_SPEED_SUPER_PLUS:\n\t\tcase USB_SPEED_SUPER:\n')
        if p=='fs/reiserfs/xattr.c':
            if b'b->pos + size > b->size' in o:
                return b'\t\t\tif (b->pos > b->size || size > b->size - b->pos) {\n\t\t\t\tb->error = -ERANGE;\n\t\t\t\treturn -ERANGE;\n\t\t\t}\n'
            assert b'memcpy(b->buf + b->pos' in t
            return t
        if p=='drivers/net/ethernet/broadcom/bnxt/bnxt_sriov.c':
            assert b'bnxt_hwrm_func_qcaps(bp);' in t
            return o+b'\t/* Refresh firmware resource limits after releasing the VFs. */\n\tif (bnxt_hwrm_func_qcaps(bp))\n\t\tnetdev_warn(bp->dev, "Failed to refresh PF resource limits\\n");\n'
        if p=='tools/perf/MANIFEST':
            assert b'tools/lib/util/find_next_bit.c' in o and b'tools/include/asm/alternative-asm.h' in o
            return t+b'tools/include/asm/alternative-asm.h\n'
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/usb/gadget/function/f_sourcesink.c':
        out=change(out,b'\t\tqlen = ss->bulk_qlen;\n\t\tsize = 0;',b'\t\tqlen = ss->bulk_qlen;\n\t\tsize = ss->buflen;')
        s=out[out.index(b'static int source_sink_start_ep('):];s=s[:s.index(b'\n}\n')]
        assert s.count(b'for (i = 0; i < qlen; i++)')==1 and s.count(b'ss_alloc_ep_req(ep, size)')==1 and b'case USB_SPEED_SUPER_PLUS:' in s
    if p=='fs/reiserfs/xattr.c':
        # Directory iteration stops on actor failure without returning the actor errno.
        out=change(out,b'struct listxattr_buf {\n\tstruct dir_context ctx;',b'struct listxattr_buf {\n\tstruct dir_context ctx;\n\tint error;')
        out=change(out,b'\t\t\t}\n\t\t\t\treturn -ERANGE;\n\t\t\tmemcpy(b->buf',b'\t\t\t}\n\t\t\tmemcpy(b->buf')
        out=change(out,b'\tif (!err)\n\t\terr = buf.pos;',b'\tif (!err)\n\t\terr = buf.error ? buf.error : buf.pos;')
        # Avoid unsigned conversion of negative errno via ternary expression.
        out=change(out,b'\t\terr = buf.error ? buf.error : buf.pos;',b'\t\terr = buf.error;\n\tif (!err)\n\t\terr = buf.pos;')
        assert out.count(b'handler->list(b->dentry)')==1 and b'handler->list(handler,' not in out
    if p=='drivers/net/ethernet/broadcom/bnxt/bnxt_sriov.c':
        assert b'bp->pf.active_vfs = 0;' in out and out.count(b'if (bnxt_hwrm_func_qcaps(bp))')==1
    return out

rules=r"""Documentation/device-mapper/verity.txt 1 0 100644 e15bc1a0fb98ab23563681210cc6ed1865234816 b3d2e4a422559a571008a9f85c43f01c79e41aa1 89fd8f9a259f69b9c9423da9bb16771ed0596cad 45e8b8c3ec47361fa29dd1749b1767b742237f998ff5ad7668a1affc3e7b3959 2c84a10cff1c9c4e3f22f9eeba6ff67ed8e5677689d18875351f4353fdc737c3 b3913ae2965da8250f5acf42e4bdff50f8a8703492a33381212c06351c0efba3 Preserve vendor check_at_most_once documentation alongside native FEC options.
Documentation/filesystems/f2fs.txt 1 0 100644 b102b436563ebd60fa194df5be1a34c4365c688a 8481a9af0fe698ac09d089cfbea82930e0374bee e1c9f0849da6d99ebcf03b6d6fec56f09c205e67 3e932d5af1f7fdc83043a53c4000b4c3b1b64e65dd6bb1081836fc2d31b15d2b a3aead8f0ed5362d28cfbddf8dac9d6622bdb6ab0036db9d760d5760f3f2bdc1 903d36368aa33c294db882fccdb87eeea8cdb1c15f638ace4ffa4f3ee7ebbc7a Retain newer relocation of sysfs documentation to ABI testing file.
drivers/usb/gadget/function/f_sourcesink.c 2 0 100644 9f3ced62d9162c991c03b0db68d10fd0cbe06ea9 151643c378ad406f5927166f042f3a91b4321e6c 242ba5caffe5898a2f4922c848d8ae1f2e264cad 4afc746e584979889414e83ecd8196fdc560efa8112c87bf55348db74ee98b8d 378f5c43b680da72ee9d5e0ab266834c6ca5ec943cfe3dff8a403804d0f57384 234c0aba73c0109a5e22521a6f61cdfe695a225ae986a9da12143e83fee1f982 Use configured queue depth and explicit buffer length with vendor two-argument allocator; retain SuperSpeed Plus sizing.
fs/reiserfs/xattr.c 2 0 100644 66b26fdfff8d6de51082b48b0f9a61fba9567466 92d39cbc2d64d1a2574c576681a75a4f1fc47008 57e0b23105327b298d17db42d44c2ebf8bd31715 4640fb44c4c2f76569890b5121600e98ef1e3302059bbfdd33e0c10313a09a04 ecfbe124790c1e35c9656eec616c1ea8090a181b0d970dbb93b6e63a5282993e 81bb3758d6d1acaac55fbf52e0b586d2874f5de3c6a509ec830027f4ac8363b2 Use boolean visibility and bounded name copy; retain explicit actor error propagation across directory iteration.
drivers/net/ethernet/broadcom/bnxt/bnxt_sriov.c 1 0 100644 ea044bbcd384886413cea2e2415aea8d25d28cf1 dd2c64e2db5c109b4c472062be397e04cf3e5afd c1cc83d7e38c69362d00038feb2294aee2ab636c 7009566c2acf567a098ae5bef25f701c17bf739452a570db1d2fb9a032b772a9 22c64994c84ec4320c842dcf6a33e16f1092dc35a444a6fdb98143353e8ab940 0ef5fb808efef4ff9352cca06274959cd8aef9b10c21afa199254d57f29d21ab Refresh firmware resource limits after VF release while preserving cached vendor limits on failure.
tools/perf/MANIFEST 1 0 100644 39c38cb45b00f8e3e478bfebab6a47a9bf4c3dd7 0b657702aede0a5c5f9fdc0b398b3450f3118698 2e1fa2357528a01d293fa00a8c61c9f0ec29bad6 be0e0a538f569cca43f95281a90dbfc59a9364b9652ec178d02da236d16b334f df003f149bd9963ce54b9fd3bbc351860872c8f331ead272ba369c88fc965e2b 7554229658f968cf3f328209c616f457493d75ea398912fa5e4c641956248677 Include relocated find-bit and bitmap sources plus vendor alternative-asm header."""

before=index()
assert len(before)==312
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
assert len(out)==6 and len(complete)==6 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ba.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==306 and remaining_blocks==1313,(len(after),remaining_blocks)
summary=(f'R45ba_staged_files={len(complete)}\nR45ba_partial_files={len(out)-len(complete)}\nR45ba_reviewed_blocks={blocks}\nR45ba_remaining_conflicted_files={len(after)}\nR45ba_remaining_text_blocks={remaining_blocks}\n')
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
