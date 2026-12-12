#!/usr/bin/env python3
"""R45cf: reconcile cgroup configuration, filesystem diagnostics and driver interfaces."""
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
 'init/Kconfig':None,
 'fs/overlayfs/super.c':None,
 'fs/namei.c':None,
 'fs/f2fs/debug.c':None,
 'fs/f2fs/f2fs.h':{19},
 'fs/f2fs/super.c':{21,22},
 'fs/ext4/inode.c':None,
 'kernel/events/core.c':{5,6,8},
 'arch/arc/kernel/setup.c':None,
 'arch/x86/mm/pgtable.c':None,
 'drivers/i2c/busses/i2c-imx.c':{1},
 'drivers/usb/dwc3/gadget.c':{1,8,11},
 'drivers/gpu/drm/i915/intel_pm.c':None,
 'sound/pci/hda/hda_intel.c':None,
 'net/batman-adv/hard-interface.c':None,
}
clean_paths=[]
def transform(p,b):
    ms=list(pat.finditer(b))
    def once(s,a,c):
        assert s.count(a)==1,(p,a)
        return s.replace(a,c)
    if p=='init/Kconfig':
        # Reconstruct the controller menu without duplicated definitions.
        assert len(ms)==4
        blk=ms[1][3].split(b'menuconfig CGROUP_SCHED\n',1)[0]
        assert blk.startswith(b'config BLK_CGROUP\n') and blk.endswith(b'\tdefault y\n\n')
        out=b[:ms[0].start()]+ms[0][1]+b'\n'+blk+ms[3][1]+b[ms[3].end():]
        area=out[out.index(b'menuconfig CGROUPS\n'):out.index(b'endif # CGROUPS\n')]
        names=re.findall(rb'(?m)^(?:menu)?config (\w+)\n',area)
        assert len(names)==len(set(names)),names
        for sym in (b'MEMCG_KMEM',b'MEMCG_FORCE_USE_VM_SWAPPINESS',b'CGROUP_WRITEBACK',b'CGROUP_SCHEDTUNE',b'UCLAMP_TASK_GROUP',b'CGROUP_RDMA',b'CGROUP_BPF',b'SOCK_CGROUP_DATA',b'PROC_PID_CPUSET'):
            assert sym in names,sym
        assert b'depends on !SCHED_WALT' in area
        assert hashlib.sha256(area).hexdigest()=='93ce0b0e456aaa760b27c156020a360cd5e5489b31ebcd85fb7319c1863264c6'
        return out
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p in ('fs/overlayfs/super.c','drivers/gpu/drm/i915/intel_pm.c'):return o+t
        if p=='fs/namei.c':
            if i==1:return o+t
            if i==2:return o.replace(b'inode, acc_mode)',b'inode, MAY_OPEN | acc_mode)')
            return o.replace(b'mutex_unlock(&path.dentry->d_inode->i_mutex);',b'inode_unlock(path.dentry->d_inode);')
        if p=='fs/f2fs/debug.c':
            if i==1:return b'\tif (IS_ERR_OR_NULL(f2fs_debugfs_root)) {\n\t\tf2fs_debugfs_root = NULL;\n\t\treturn -ENOMEM;\n\t}\n'
            return (b'\tfile = debugfs_create_file("status", S_IRUGO, f2fs_debugfs_root,\n\t\t\t\t   NULL, &stat_fops);\n\tif (IS_ERR_OR_NULL(file)) {\n\t\tdebugfs_remove(f2fs_debugfs_root);\n\t\tf2fs_debugfs_root = NULL;\n\t\treturn -ENOMEM;\n\t}\n#endif\n\tif (f2fs_proc_root)\n\t\tproc_create_data("status", S_IRUGO, f2fs_proc_root,\n\t\t\t\t&stat_fops, NULL);\n\treturn 0;\n')
        if p=='fs/f2fs/f2fs.h':return o.replace(b'void __init f2fs_create_root_stats(void);',b'int __init f2fs_create_root_stats(void);')
        if p=='fs/f2fs/super.c':
            if i==21:return o.replace(b'\tf2fs_create_root_stats();\n',b'\terr = f2fs_create_root_stats();\n\tif (err)\n\t\tgoto free_filesystem;\n')
            return o.replace(b'\tf2fs_destroy_root_stats();\n\tunregister_filesystem',b'\tf2fs_destroy_root_stats();\nfree_filesystem:\n\tunregister_filesystem')
        if p=='fs/ext4/inode.c':return o.replace(b'WARN_ON(!mutex_is_locked(&inode->i_mutex));',b'WARN_ON(!inode_is_locked(inode));')
        if p=='kernel/events/core.c':
            if i==6:return t
            if i==5:return t+o[o.index(b'\tif (event->attr.ksymbol)'):]
            return t.replace(b'\tif (inc) {',o[o.index(b'\tif (event->attr.ksymbol)'):]+b'\n\tif (inc) {')
        if p=='arch/arc/kernel/setup.c':return t
        if p=='arch/x86/mm/pgtable.c':
            if i==1:return o.replace(b'pte_update_defer(',b'pte_update(')
            return o.splitlines(keepends=True)[0]
        if p=='drivers/usb/dwc3/gadget.c' and i==11:return t+b'\t\tdep->dbg_ep_events.rxtxfifoevent++;\n'
        return o
    out=pat.sub(resolve,b)
    if p=='fs/overlayfs/super.c':
        inc=b'#include <linux/pagemap.h>\n'
        assert out.count(inc)==2
        z=out.rindex(inc);out=out[:z]+out[z+len(inc):]
        for a in (b'bool default_permissions;',b'bool override_creds;',b'case OPT_DEFAULT_PERMISSIONS:',b'case OPT_OVERRIDE_CREDS_ON:',b'case OPT_OVERRIDE_CREDS_OFF:',b'{OPT_DEFAULT_PERMISSIONS,',b'if (ufs->config.default_permissions)'):
            assert out.count(a)==1,a
    if p=='fs/namei.c':
        for a in (b'EXPORT_SYMBOL(lookup_one_len_unlocked);',b'int path_pts(struct path *path)',b'error = inode_permission2(mnt, inode, MAY_OPEN | acc_mode);'):
            assert out.count(a)==1,a
        assert out.count(b'inode_unlock(path.dentry->d_inode);\n\tif (path_buf && !error)')==2
    if p=='fs/f2fs/debug.c':
        out=once(out,b'#ifdef CONFIG_DEBUG_FS\n\tf2fs_debugfs_root = debugfs_create_dir',b'#ifdef CONFIG_DEBUG_FS\n\tstruct dentry *file;\n\n\tf2fs_debugfs_root = debugfs_create_dir')
        fn=out[out.index(b'int __init f2fs_create_root_stats(void)'):out.index(b'void f2fs_destroy_root_stats(void)')]
        assert fn.count(b'debugfs_create_file(')==1 and fn.count(b'return -ENOMEM;')==2 and fn.count(b'return 0;')==1
        assert fn.count(b'proc_create_data(')==1 and fn.index(b'#endif')<fn.index(b'proc_create_data(')
    if p=='fs/f2fs/f2fs.h':assert out.count(b'int __init f2fs_create_root_stats(void);')==1
    if p=='fs/f2fs/super.c':
        assert out.count(b'err = f2fs_create_root_stats();')==1 and out.count(b'free_filesystem:')==1
        assert b'err = f2fs_create_root_stats();\n\tif (err)\n\t\tgoto free_filesystem;' in out
        assert b'free_root_stats:\n\tf2fs_destroy_root_stats();\nfree_filesystem:\n\tunregister_filesystem' in out
    if p=='fs/ext4/inode.c':
        assert out.count(b'int ext4_update_disksize_before_punch(')==1
        assert b'if (offset + len < size)\n\t\tsize = offset + len;' in out
    if p=='kernel/events/core.c':
        start=out.index(b'static void _free_event(struct perf_event *event)\n{');end=out.index(b'\n}\n',start)+3
        fn=out[start:end]
        fn=once(fn,b'\tif (event->destroy)\n\t\tevent->destroy(event);\n',b'\tif (event->destroy)\n\t\tevent->destroy(event);\n\n\tif (event->pmu && event->pmu->free_drv_configs)\n\t\tevent->pmu->free_drv_configs(event);\n')
        fn=once(fn,b'\tif (event->ctx)\n\t\tput_ctx(event->ctx);\n',b'\tif (event->ctx)\n\t\tput_ctx(event->ctx);\n\n\tif (event->hw.target)\n\t\tput_task_struct(event->hw.target);\n')
        out=out[:start]+fn+out[end:]
        assert b'static void __free_event(' not in out
        for a in (b'atomic_inc(&nr_ksymbol_events);',b'atomic_dec(&nr_ksymbol_events);',b'atomic_inc(&nr_bpf_events);',b'atomic_dec(&nr_bpf_events);',b'atomic_inc_not_zero(&perf_sched_count)',b'atomic_add_unless(&perf_sched_count, -1, 1)'):
            assert out.count(a)==1,a
        assert out.index(b'atomic_inc(&nr_bpf_events);')<out.index(b'atomic_inc_not_zero(&perf_sched_count)')
    if p=='arch/arc/kernel/setup.c':assert b'IS_ENABLED(CONFIG_ARC_HAS_LLSC) &&\n\t    !IS_ENABLED(CONFIG_ARC_STAR_9000923308)' in out
    if p=='arch/x86/mm/pgtable.c':
        assert b'set_pte(ptep, entry);\n\t\tpte_update(vma->vm_mm, address, ptep);' in out
        assert b'set_pmd(pmdp, entry);\n\t\t/*' in out
    if p=='drivers/i2c/busses/i2c-imx.c':assert out.count(b'static void i2c_imx_clear_irq(')==1 and out.count(b'i2c_imx_clear_irq(i2c_imx, I2SR_IIF);')==1
    if p=='drivers/usb/dwc3/gadget.c':
        assert out.count(b'DWC3_GSBUSCFG1_PIPETRANSLIMIT(0xe)')==1
        assert out.count(b'dwc3_trace(trace_dwc3_gadget, "%s FIFO Overrun\\n", dep->name);')==1
        assert out.count(b'dep->dbg_ep_events.rxtxfifoevent++;')==1
    if p=='drivers/gpu/drm/i915/intel_pm.c':
        assert out.count(b'I915_WRITE(RM_TIMEOUT, MMIO_TIMEOUT_US(950));')==1 and out.count(b'PWM1_GATING_DIS | PWM2_GATING_DIS')==1
        assert b'i915_rc6_ctx_wa_cleanup(to_i915(dev));\n\n\tif (!i915.enable_rc6)\n\t\tintel_runtime_pm_put(dev_priv);' in out
    if p=='sound/pci/hda/hda_intel.c':assert b'#define AZX_DCAPS_PRESET_NVIDIA \\\n\t(AZX_DCAPS_NO_MSI | AZX_DCAPS_CORBRP_SELF_CLEAR |\\' in out
    if p=='net/batman-adv/hard-interface.c':
        assert out.count(b'netdev_master_upper_dev_link(hard_iface->net_dev, soft_iface);')==1 and b'bat_priv->num_ifaces >= UINT_MAX' in out
    return out

before=index()
assert len(before)==119
assert re.search(rb'int netdev_master_upper_dev_link\(struct net_device \*dev,\s*struct net_device \*upper_dev\);',pathlib.Path('include/linux/netdevice.h').read_bytes())
assert b'config ARC_HAS_LLSC' in pathlib.Path('arch/arc/Kconfig').read_bytes()
assert b'free_drv_configs' in pathlib.Path('include/linux/perf_event.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='27f95a4992551514cd5486e047931f473d64ae797c79eee7d899081d721b6324','R45cf aggregate source/index/output identity mismatch'
assert len(out)==15 and len(complete)==10 and blocks==33 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cf.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==109 and remaining_blocks==464,(len(after),remaining_blocks)
summary=(f'R45cf_staged_files={len(complete)}\nR45cf_partial_files={len(out)-len(complete)}\nR45cf_reviewed_blocks={blocks}\nR45cf_clean_duplicate_files={len(clean_out)}\nR45cf_remaining_conflicted_files={len(after)}\nR45cf_remaining_text_blocks={remaining_blocks}\n')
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
