#!/usr/bin/env python3
"""R45v: reviewed USB, NAND, EDAC, locking and network resolutions."""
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
    def resolve(m):
        o,a,t=m.groups()
        if kind in ('ours','scsi'):return o
        if kind=='theirs':return t
        if kind=='entry':
            assert b'jmp\t2f' in o
            return t.rstrip(b'\n')+b'\n\tjmp\t2f\n'
        if kind=='nand':
            if b'int chipnr' in o:return o.replace(b'mtd->priv',b'mtd_to_nand(mtd)')
            assert not o
            return o
        if kind=='ehci':return t.replace(b'%p',b'%pK')
        if kind=='fuse':return o.replace(b'mutex_lock(&inode->i_mutex)',b'inode_lock(inode)').replace(b'mutex_unlock(&inode->i_mutex)',b'inode_unlock(inode)')
        if kind=='security':return o.replace(b'mutex_lock(&dir->i_mutex)',b'inode_lock(dir)').replace(b'mutex_unlock(&dir->i_mutex)',b'inode_unlock(dir)')
        if kind=='perf':return t.replace(b'process_event_auxtrace_error_stub',b'process_event_op2_stub')
        if kind=='uas':return o.replace(b'uas_submit_urbs(cmnd, devinfo, GFP_ATOMIC)',b'uas_submit_urbs(cmnd, devinfo)')
        if kind=='batman':return o.replace(b'\tbatadv_ogm_packet->flags = BATADV_PRIMARIES_FIRST_HOP;\n',b'')
        raise ValueError(kind)
    out=pat.sub(resolve,b)
    if kind=='scsi':
        x=b'struct scsi_target *starget, *last_target = NULL;'
        assert out.count(x)==1
        out=out.replace(x,b'struct scsi_target *starget;')
    return out

before=index()
assert len(before)==516
rules=r"""arch/x86/entry/entry_64.S	entry	1	aca566275b41e38cc097948a6ced7fbc00111ae7ed8b282803f934d3d62244e4	7c529dbb70a1778fa6f18065ab74e4d099779e4e2299e996b94035ce7318af43	Use upstream entry macro while retaining vendor jump over kernel-entry fence.
drivers/mtd/nand/nand_base.c	nand	2	9753f0201fa428b99ebee03ee8dde1f8e5ee5f9e61d5fe64c520d01a246896d0	0557431401eca9996e2e0f6d790c54fdce783d80d324348f05ddcfa95e0051bb	Convert panic NAND write to embedded MTD helper; keep cleanup argument and avoid redeclaration.
drivers/usb/host/ehci-dbg.c	ehci	2	b014b01aa5fe95c5c0a091323d6fae3c9fbeacfaaa5729fe084d694cc9dec454	61ac6aa26669e9362257a3e96f348ba9d8a9c8407cea270d1b7784358afc14b7	Retain masked pointers and include new format specifiers for already merged arguments.
fs/fuse/file.c	fuse	2	e2544a7dc2cfd6f846398a29b6cd46219200ede156b23dff703760ed68df40eb	7e0bf887aed27e416a1f3074a97e93ab6cf76488b8f8a8299c742415576cde27	Use inode lock helpers while preserving paired writeback truncate exclusion.
security/inode.c	security	2	00427278e3a0791825e6ee7a6888c55622ab56e5b920613a5d8c023308c556f0	73c1aeb9cf952a2b1601d76f928f22131b8d05a8aefd9f003cd219e97151af80	Use inode lock helpers while retaining vendor mount-aware lookup and dentry ownership.
sound/core/seq/seq_virmidi.c	ours	2	eb8af54f9805a1bb5d2668f4817147f7eaee8a0e5982eea06876c77a27b2c942	b02db11ca815f9442df7279439c70515388db2f3a8106f34267837d48973200c	Preserve paired filelist semaphore and IRQ lock; parser freed after removal.
lib/iov_iter.c	ours	2	2042f241c1b03d22e306391f4dc4e459a51f1e55ec407690adab6743deda8f3a	8f25f08a5e63a1998b9636ea1c5d269907a93cf75ac67ecc650f964705123442	Retain later pipe iterator helpers; const-correct copy_to_iter already exists downstream.
tools/perf/util/session.c	perf	1	059767e10ef5d9c61c4f0422e7383ee75964086afa916e8811f2f5861b2f0065	d6e689dca842b6355512414631b8877c90e74adcd8928b1a31805a19c18c473e	Use existing generic op2 error stub; initialize upstream stat and map stubs.
drivers/hv/hv_utils_transport.c	theirs	1	59612bf055f50fe44dd57acf1b28e47588ffc64b65c3be49dd12d6d78ed615b5	717f15679fb1a8a994b1c002568775f6e716b2decfb4f3e7fefbc506a34f401c	Handle destroyed transport, preserve memdup_user, free buffer and initialize return value.
net/mac80211/ieee80211_i.h	ours	1	f8c206ac69958ee6f1d923f75b851ca305071c9352bb53feb321ead6e87f18d7	ba125b82a25fa82e079ad08e37439a7588c278247ef75250ab66f1f77570926f	Fragment entry moved to sta_info.h with newer PN and key-color checks; avoid duplicate type.
drivers/edac/edac_pci.c	theirs	1	018aacb50523573053b1876f7da24c562824e526f7b764d086a3487f4b9253cb	127f193edc5c45eef1ac4dafe47a3f89d46763c0953714285f2e5d05666c4bab	Use new edac_stop_work helper with equivalent synchronous cancellation and flush.
drivers/edac/edac_mc.c	theirs	1	8778c5c1f3d0930beff9515014f048e2315d7bac35175e192b2c9a5d38f51504	9d5b616928d691e012d0b38f963b8281833cd193fb5f5d342dd4607417e41e65	Use new edac_stop_work helper; retain preceding OFFLINE transition.
drivers/usb/storage/uas.c	uas	1	cf4da4f80a7f43620bc1d36fa9a71283ac2ec76f4d31ccf8e6b8f4deccff6ebd	bbe80f1ad90fcd031e2a2b0a74d1de7fed963b23659b2aed058a9bc731a71cc2	Adopt two-argument submission API while preserving fatal-disconnect handling.
drivers/scsi/scsi_sysfs.c	scsi	2	2ea297c1513955711f97434e119bbd75b71fcfe1b93185a304be5662f6e69acb	3e70010883a68c30a72bd0bfa6e0b65d16a1c70a911415afdd74d5a76f4a5004	Keep newer target removal state transitions; eliminate unused old last_target variable.
net/batman-adv/bat_iv_ogm.c	batman	1	0949a544d8b5701c165f45b12e3cd9ccefd15e1a663311fb602a826f4cfea40b	a8019140112c9e83f21f281efb82087d87bc6704cd478768370cfce9af4cd98d	Preserve mutex and null guard; remove obsolete first-hop flag assignment."""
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
assert len(out)==15 and blocks==22
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45v.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45v_staged_files={len(out)}\nR45v_reviewed_blocks={blocks}\nR45v_remaining_conflicted_files={len(after)}\nR45v_remaining_text_blocks={remaining_blocks}\n')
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
