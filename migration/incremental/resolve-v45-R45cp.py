#!/usr/bin/env python3
"""R45cp: reconcile memory cgroup lifecycle, module layout, media devnodes and relocated wireless debug code."""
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
choices={p:None for p in ('mm/memcontrol.c','kernel/module.c','drivers/net/wireless/intel/iwlwifi/mvm/fw.c','drivers/media/media-devnode.c','include/media/media-devnode.h')}
clean_paths=['drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c']
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if p=='kernel/module.c':
            if i==6:return m[1].replace(b'mod->module_core',b'mod->core_layout.base')
            return m[1] if i in (4,5) else m[3]
        if p=='mm/memcontrol.c':
            if i==5:return b'\tmemcg->low = 0;\n\n'+m[3]
            return m[3]
        if p=='drivers/net/wireless/intel/iwlwifi/mvm/fw.c':return m[3]
        return m[1]
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='kernel/module.c':
        once(b'kmemleak_no_scan(mod->module_core);',b'kmemleak_no_scan(mod->core_layout.base);')
        assert not re.search(rb'mod->(?:module_core|module_init|core_size|init_size|core_text_size|init_text_size|core_ro_size|init_ro_size)\b',out)
        assert b'value = m->private ? 0 : (unsigned long)mod->core_layout.base;' in out
        assert b'kallsyms->symtab[i].st_shndx != SHN_UNDEF' in out
    if p=='mm/memcontrol.c':
        # Retain the upstream kmem lifecycle and vendor RCU protection on the
        # descendant walk: css_free can run without cgroup_mutex.
        once(b'\tcss_for_each_descendant_pre(css, &memcg->css) {\n\t\tchild = mem_cgroup_from_css(css);',b'\trcu_read_lock();\n\tcss_for_each_descendant_pre(css, &memcg->css) {\n\t\tchild = mem_cgroup_from_css(css);')
        once(b'\t\tif (!memcg->use_hierarchy)\n\t\t\tbreak;\n\t}\n\tmemcg_drain_all_list_lrus(kmemcg_id, parent->kmemcg_id);',b'\t\tif (!memcg->use_hierarchy)\n\t\t\tbreak;\n\t}\n\trcu_read_unlock();\n\tmemcg_drain_all_list_lrus(kmemcg_id, parent->kmemcg_id);')
        # The private IDR has writers from both CSS and swap lifetimes.
        once(b'static DEFINE_IDR(mem_cgroup_idr);',b'''static DEFINE_IDR(mem_cgroup_idr);
static DEFINE_SPINLOCK(mem_cgroup_idr_lock);

static int mem_cgroup_id_alloc(void)
{
	unsigned long flags;
	int id;

	idr_preload(GFP_KERNEL);
	spin_lock_irqsave(&mem_cgroup_idr_lock, flags);
	id = idr_alloc(&mem_cgroup_idr, NULL, 1, MEM_CGROUP_ID_MAX,
		       GFP_NOWAIT);
	spin_unlock_irqrestore(&mem_cgroup_idr_lock, flags);
	idr_preload_end();
	return id;
}

static void mem_cgroup_id_remove(struct mem_cgroup *memcg)
{
	unsigned long flags;

	spin_lock_irqsave(&mem_cgroup_idr_lock, flags);
	idr_remove(&mem_cgroup_idr, memcg->id.id);
	memcg->id.id = 0;
	spin_unlock_irqrestore(&mem_cgroup_idr_lock, flags);
}''')
        once(b'\t\tidr_remove(&mem_cgroup_idr, memcg->id.id);\n\t\tmemcg->id.id = 0;',b'\t\tmem_cgroup_id_remove(memcg);')
        # Allocate nodes and initialise writeback once. Error paths only
        # release resources which were successfully initialized.
        start=out.index(b'static struct mem_cgroup *mem_cgroup_alloc(void)\n');end=out.index(b'\nstatic struct cgroup_subsys_state * __ref\nmem_cgroup_css_alloc',start)
        fn=out[start:end]
        assert fn.count(b'memcg_wb_domain_init(memcg, GFP_KERNEL)')==1
        a=b'\tif (memcg_wb_domain_init(memcg, GFP_KERNEL))\n\t\tgoto fail;'
        assert fn.count(a)==1
        fn=fn.replace(a,a+b'\n\n\tmemcg->id.id = mem_cgroup_id_alloc();\n\tif (memcg->id.id < 0)\n\t\tgoto fail_wb;')
        a=b'fail:\n\tmem_cgroup_free(memcg);\n\treturn NULL;'
        assert fn.count(a)==1
        fn=fn.replace(a,b'fail_wb:\n\tmemcg_wb_domain_exit(memcg);\nfail:\n\tfor_each_node(node)\n\t\tfree_mem_cgroup_per_zone_info(memcg, node);\n\tfree_percpu(memcg->stat);\n\tkfree(memcg);\n\treturn NULL;')
        out=out[:start]+fn+out[end:]
        # css_alloc failure occurs before online and no swap can hold the ID.
        once(b'\treturn &memcg->css;\nfail:\n\tmem_cgroup_free(memcg);\n\treturn NULL;',b'\treturn &memcg->css;\nfail:\n\tmem_cgroup_id_remove(memcg);\n\tvmpressure_cleanup(&memcg->vmpressure);\n\tmem_cgroup_free(memcg);\n\treturn ERR_PTR(error);')
        once(b'''mem_cgroup_css_online(struct cgroup_subsys_state *css)
{
	if (css->id > MEM_CGROUP_ID_MAX)
		return -ENOSPC;

	return 0;
}''',b'''mem_cgroup_css_online(struct cgroup_subsys_state *css)
{
	struct mem_cgroup *memcg = mem_cgroup_from_css(css);
	unsigned long flags;

	/* Online state pins the private ID; the ID pins the CSS. */
	css_get(css);
	mem_cgroup_id_get(memcg);
	spin_lock_irqsave(&mem_cgroup_idr_lock, flags);
	idr_replace(&mem_cgroup_idr, memcg, memcg->id.id);
	spin_unlock_irqrestore(&mem_cgroup_idr_lock, flags);
	return 0;
}''')
        # css_free can also run if cgroup core failed before css_online.
        once(b'\tmemcg_free_kmem(memcg);\n\tmem_cgroup_free(memcg);',b'\tmemcg_free_kmem(memcg);\n\tif (memcg->id.id) {\n\t\tWARN_ON_ONCE(atomic_read(&memcg->id.ref));\n\t\tmem_cgroup_id_remove(memcg);\n\t}\n\tmem_cgroup_free(memcg);')
        # New v2 swap path must pin the private ID, not just the CSS.
        once(b'''\tif (!mem_cgroup_is_root(memcg) &&
\t    !page_counter_try_charge(&memcg->swap, 1, &counter))
\t\treturn -ENOMEM;

\toldid = swap_cgroup_record(entry, mem_cgroup_id(memcg));
\tVM_BUG_ON_PAGE(oldid, page);
\tmem_cgroup_swap_statistics(memcg, true);

\tcss_get(&memcg->css);
\treturn 0;''',b'''\tmemcg = mem_cgroup_id_get_online(memcg);
\tif (!mem_cgroup_is_root(memcg) &&
\t    !page_counter_try_charge(&memcg->swap, 1, &counter)) {
\t\tmem_cgroup_id_put(memcg);
\t\treturn -ENOMEM;
\t}

\toldid = swap_cgroup_record(entry, mem_cgroup_id(memcg));
\tVM_BUG_ON_PAGE(oldid, page);
\tmem_cgroup_swap_statistics(memcg, true);
\treturn 0;''')
        assert out.count(b'mem_cgroup_css_alloc(struct cgroup_subsys_state *parent_css)')==1
        assert out.count(b'memcg_wb_domain_init(memcg, GFP_KERNEL)')==1
        assert b'memcg_deactivate_kmem(' not in out and b'memcg_init_kmem(' not in out
        assert b'EXPORT_SYMBOL(parent_mem_cgroup)' not in out
        assert out.count(b'mem_cgroup_id_get_online(memcg);')==2
    if p=='drivers/net/wireless/intel/iwlwifi/mvm/fw.c':
        for n in (b'int iwl_mvm_fw_dbg_collect_desc(',b'int iwl_mvm_fw_dbg_collect(',b'int iwl_mvm_fw_dbg_collect_trig(',b'int iwl_mvm_start_fw_dbg_conf('):assert n not in out
    if p=='drivers/media/media-devnode.c':
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()=='c3f595bef74b01b4a540010058bd804334c79280'
        # The final release owns the minor. Do not release it early on
        # device_add failure: another registration could reuse it before
        # the release callback clears the bit a second time.
        once(b'\tmutex_lock(&media_devnode_lock);\n\tclear_bit(devnode->minor, media_devnode_nums);\n\tdevnode->media_dev = NULL;\n\tmutex_unlock(&media_devnode_lock);',b'\tmutex_lock(&media_devnode_lock);\n\tdevnode->media_dev = NULL;\n\tmutex_unlock(&media_devnode_lock);')
    if p=='include/media/media-devnode.h':
        assert b'media_devnode_register(struct media_device *mdev,' in out and b'void media_devnode_unregister_prepare(struct media_devnode *devnode);' in out
        assert b'if (!devnode)\n\t\treturn false;' in out
    return out

def clean_transform(p,b):
    assert p=='drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c'
    a=b'\tmvm->fw_dbg_conf = conf_id;\n\treturn ret;'
    assert b.count(a)==1
    return b.replace(a,b'\tmvm->fw_dbg_conf = conf_id;\n\treturn 0;')

before=index()
assert len(before)==71
assert b'struct module_layout' in pathlib.Path('include/linux/module.h').read_bytes()
assert b'static inline struct mem_cgroup *parent_mem_cgroup(' in pathlib.Path('include/linux/memcontrol.h').read_bytes()
assert b'KMEM_ONLINE,' in pathlib.Path('include/linux/memcontrol.h').read_bytes()
assert b'fw-dbg.o' in pathlib.Path('drivers/net/wireless/intel/iwlwifi/mvm/Makefile').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='efbc84320d9d87fddda6303299368f7b114d9a6b52b62ebd90babf79a3d0e0bd','R45cp aggregate source/index/output identity mismatch'
assert len(out)==5 and len(complete)==5 and blocks==17 and len(clean_out)==1
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cp.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==66 and remaining_blocks==221,(len(after),remaining_blocks)
summary=(f'R45cp_staged_files={len(complete)}\nR45cp_partial_files={len(out)-len(complete)}\nR45cp_reviewed_blocks={blocks}\nR45cp_clean_duplicate_files={len(clean_out)}\nR45cp_remaining_conflicted_files={len(after)}\nR45cp_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
