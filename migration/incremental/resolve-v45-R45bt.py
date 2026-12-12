#!/usr/bin/env python3
"""R45bt: reconcile DRM, EXT4, target abort lifetimes and watchdog configuration."""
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
# Explicit, individually reviewed conflict selections. All omitted blocks remain intact.
choices={
 'drivers/gpu/drm/drm_gem.c':None,
 'drivers/gpu/drm/drm_dp_mst_topology.c':None,
 'drivers/watchdog/Kconfig':None,
 'drivers/target/target_core_tmr.c':None,
 'fs/ext4/ioctl.c':None,
 'fs/ext4/file.c':{3,4,5},
 'sound/pci/hda/hda_intel.c':{2,3,4},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,base,t=m.groups()
        if choices[p] is not None and i not in choices[p]:return m.group()
        if p=='drivers/gpu/drm/drm_gem.c':return t
        if p=='drivers/gpu/drm/drm_dp_mst_topology.c':
            if i==2:
                # Warn and skip the invalid slot, rather than warn then write.
                return o.replace(b'WARN_ON((unsigned int)txmsg->seqno >\n\t\t\tARRAY_SIZE(txmsg->dst->tx_slots));\n\t\ttxmsg->dst->tx_slots[txmsg->seqno] = NULL;',b'if (!WARN_ON((unsigned int)txmsg->seqno >=\n\t\t\t     ARRAY_SIZE(txmsg->dst->tx_slots)))\n\t\t\ttxmsg->dst->tx_slots[txmsg->seqno] = NULL;')
            if i==3:return t
            if i==5:return t
            return o
        if p=='drivers/watchdog/Kconfig':
            assert not base
            return o+t
        if p=='drivers/target/target_core_tmr.c':return o
        if p=='fs/ext4/ioctl.c':
            if i==2:return t
            return o.replace(b'int err = EPERM, migrate = 0;',b'int err = -EPERM, migrate = 0;').replace(b'mutex_lock(&inode->i_mutex);',b'inode_lock(inode);').replace(b'mutex_unlock(&inode->i_mutex);',b'inode_unlock(inode);')
        if p=='fs/ext4/file.c':
            if i==3:return t+o
            return o.replace(b'mutex_unlock(&inode->i_mutex);',b'inode_unlock(inode);')
        return o
    out=pat.sub(resolve,b)
    if p=='drivers/gpu/drm/drm_gem.c':
        # Preserve vendor close callback ordering: driver releases private
        # mappings while the PRIME handles and VMA permission still exist.
        out=change(out,b'\tif (drm_core_check_feature(dev, DRIVER_PRIME))\n\t\tdrm_gem_remove_prime_handles(obj, file_priv);\n\tdrm_vma_node_revoke(&obj->vma_node, file_priv->filp);\n\n\tif (dev->driver->gem_close_object)\n\t\tdev->driver->gem_close_object(obj, file_priv);',b'\tif (dev->driver->gem_close_object)\n\t\tdev->driver->gem_close_object(obj, file_priv);\n\n\tif (drm_core_check_feature(dev, DRIVER_PRIME))\n\t\tdrm_gem_remove_prime_handles(obj, file_priv);\n\tdrm_vma_node_revoke(&obj->vma_node, file_priv->filp);')
        assert out.count(b'drm_gem_object_release_handle(int id,')==1
        assert out.count(b'*handlep = handle;')==1 and b'idr_remove(&file_priv->object_idr, handle);' in out
    if p=='drivers/gpu/drm/drm_dp_mst_topology.c':
        # Bound the decoded sink count before filling the native stack array.
        out=change(out,b'\tfor (i = 0; i < port->num_sdp_streams; i++)\n\t\tsinks[i] = i;',b'\tif (port->num_sdp_streams > ARRAY_SIZE(sinks)) {\n\t\tkfree(txmsg);\n\t\tret = -EINVAL;\n\t\tgoto fail_put;\n\t}\n\tfor (i = 0; i < port->num_sdp_streams; i++)\n\t\tsinks[i] = i;')
        assert b'if (!WARN_ON((unsigned int)txmsg->seqno >=' in out
        assert out.count(b'port_num = port->port_num;')==1
    if p=='fs/ext4/ioctl.c':
        assert out.count(b'static int ext4_ioctl_setflags(')==1
        assert out.count(b'case EXT4_IOC_FSGETXATTR:')==1
        assert out.count(b'case FS_IOC_ENABLE_VERITY:')==2
        assert b'int err = -EPERM, migrate = 0;' in out
        assert b'err = ext4_truncate(inode);\n\t\tif (err)' in out
    if p=='fs/ext4/file.c':
        assert out.count(b'if (offset < 0 || offset >= isize) {\n\t\tinode_unlock(inode);')==2
    if p=='drivers/target/target_core_tmr.c':
        assert out.count(b'static bool __target_check_io_state(')==1
        assert out.count(b'static int core_tmr_handle_tas_abort(')==1
    return out

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==174
# Check companion interfaces before touching the source.
assert re.search(rb'(?m)^#define\s+DRM_DP_MAX_SDP_STREAMS\s+16\b',pathlib.Path('include/drm/drm_dp_mst_helper.h').read_bytes())
assert re.search(rb'int\s+transport_cmd_finish_abort\(struct se_cmd \*, int\);',pathlib.Path('drivers/target/target_core_internal.h').read_bytes())
assert b'int ext4_is_child_context_consistent_with_parent(' in pathlib.Path('fs/ext4/crypto_policy.c').read_bytes()
watchdog_make=pathlib.Path('drivers/watchdog/Makefile').read_bytes()
assert b'CONFIG_RENESAS_WDT' in watchdog_make and b'CONFIG_ATLAS7_WATCHDOG' in watchdog_make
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='41d6d4292f87fddbde7dbfadf4b2eb5af28b1009728b3ffcf4c3a59870bc71bd','R45bt aggregate source/index/output identity mismatch'
assert len(out)==7 and len(complete)==5 and blocks==24 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bt.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==169 and remaining_blocks==763,(len(after),remaining_blocks)
summary=(f'R45bt_staged_files={len(complete)}\nR45bt_partial_files={len(out)-len(complete)}\nR45bt_reviewed_blocks={blocks}\nR45bt_clean_duplicate_files={len(clean_out)}\nR45bt_remaining_conflicted_files={len(after)}\nR45bt_remaining_text_blocks={remaining_blocks}\n')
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
