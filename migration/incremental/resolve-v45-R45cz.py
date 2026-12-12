#!/usr/bin/env python3
"""R45cz: reconcile compound page references, CMA pinning, device mappings and futex."""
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
choices={p:None for p in ('include/linux/mm.h','include/linux/page-flags.h','kernel/memremap.c','mm/gup.c','mm/huge_memory.c','mm/internal.h','mm/memory.c')}
clean_paths=['kernel/futex.c']
delete_paths=set()
def transform(p,b):
    out=pat.sub(lambda m:m[3],b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='include/linux/page-flags.h':
        once(b'\t/* Compound pages. Stored in first tail page\'s flags */',b'\t/* non-lru isolated movable page */\n\tPG_isolated = PG_reclaim,\n\n\t/* Compound pages. Stored in first tail page\'s flags */')
        once(b' * PF_NO_TAIL:\n',b' * PF_ONLY_HEAD:\n *     callers must operate on a small page or a compound head.\n *\n * PF_NO_TAIL:\n')
        once(b'#define PF_NO_TAIL(page, enforce)',b'#define PF_ONLY_HEAD(page, enforce) ({\t\t\t\t\t\\\n\t\tVM_BUG_ON_PGFLAGS(PageTail(page), page);\t\t\\\n\t\tpage;})\n#define PF_NO_TAIL(page, enforce)')
        once(b'__PAGEFLAG(Locked, locked, PF_NO_TAIL)\n',b'__PAGEFLAG(Locked, locked, PF_NO_TAIL)\nPAGEFLAG(Waiters, waiters, PF_ONLY_HEAD) __CLEARPAGEFLAG(Waiters, waiters, PF_ONLY_HEAD)\nPAGEFLAG(Workingset, workingset, PF_HEAD)\n\tTESTCLEARFLAG(Workingset, workingset, PF_HEAD)\n#ifdef CONFIG_ZCACHE\nPAGEFLAG(WasActive, was_active, PF_HEAD)\n#else\nPAGEFLAG_FALSE(WasActive)\n#endif\n')
        once(b'TESTSCFLAG(Mlocked, mlocked, PF_NO_TAIL)\n',b'TESTSCFLAG(Mlocked, mlocked, PF_NO_TAIL)\n\t__TESTCLEARFLAG(Mlocked, mlocked, PF_NO_TAIL)\n')
        once(b'#undef PF_HEAD\n',b'#undef PF_HEAD\n#undef PF_ONLY_HEAD\n')
    if p=='include/linux/mm.h':
        once(b'static inline int page_count(struct page *page)\n',b'''/* Raw refcount accessor: tail refcounts remain zero until split. */
static inline int page_ref_count(struct page *page)
{
	return atomic_read(&page->_count);
}

/* Preserve the vendor overflow guard, applied to the compound head. */
#define page_ref_zero_or_close_to_overflow(page) \\
	((unsigned int)atomic_read(&(page)->_count) + 127u <= 127u)

static inline int page_count(struct page *page)
''')
        once(b'VM_BUG_ON_PAGE(atomic_read(&page->_count) <= 0, page);\n\tatomic_inc(&page->_count);',b'VM_BUG_ON_PAGE(page_ref_zero_or_close_to_overflow(page), page);\n\tatomic_inc(&page->_count);')
        once(b'static inline void put_page(struct page *page)\n',b'''/* Callers must stabilize the page (including compound membership). */
static inline __must_check bool try_get_page(struct page *page)
{
	page = compound_head(page);
	if (WARN_ON_ONCE(page_ref_zero_or_close_to_overflow(page)))
		return false;
	if (!atomic_inc_not_zero(&page->_count))
		return false;
	if (unlikely(is_zone_device_page(page)))
		get_zone_device_page(page);
	return true;
}

static inline void put_page(struct page *page)
''')
        assert out.count(b'static inline void get_page(struct page *page)')==1
        assert not re.search(rb'\b(?:__get_page_tail|compound_tail_refcounted|get_huge_page_tail)\b',out)
    if p=='mm/internal.h':
        assert not re.search(rb'\b(?:get_page_foll|try_get_page_foll|__get_page_tail_foll)\b',out)
    if p=='mm/memory.c':
        once(b'if (pmd_protnone(orig_pmd))',b'if (pmd_protnone(orig_pmd) && vma_is_accessible(vma))')
        assert b'pmd_trans_splitting(orig_pmd)' not in out
    if p=='mm/huge_memory.c':
        once(b'\tptl = __pmd_trans_huge_lock(pmd, vma);\n\tif (ptl) {\n\t\tpmd_t entry;\n\t\tbool preserve_write = prot_numa && pmd_write(*pmd);\n\t\tret = 1;\n',b'\tptl = __pmd_trans_huge_lock(pmd, vma);\n\tif (!ptl)\n\t\treturn 0;\n')
        once(b'\tif (flags & FOLL_GET)\n\t\tget_page(page);\n\nout:',b'\tif ((flags & FOLL_GET) && !try_get_page(page))\n\t\treturn ERR_PTR(-ENOMEM);\n\nout:')
        once(b'((1L << PG_referenced) |\n\t\t\t (1L << PG_swapbacked)',b'((1L << PG_referenced) |\n\t\t\t (1L << PG_workingset) |\n#ifdef CONFIG_ZCACHE\n\t\t\t (1L << PG_was_active) |\n#endif\n\t\t\t (1L << PG_swapbacked)')
        assert out.count(b'int split_huge_page_to_list(')==1 and out.count(b'static void __split_huge_page(')==1
        assert b'compound_lock(page)' not in out and b'__split_huge_page_refcount(' not in out
    if p=='mm/gup.c':
        # A CMA migration needs its own isolation ref, and the PTE must be
        # walked again after dropping its lock. Do not keep a stale page.
        a=out.index(b'static bool __need_migrate_cma_page(');z=out.index(b'\n#endif\n',a)
        out=out[:a]+b'''static bool __need_migrate_cma_page(struct page *page,
				struct vm_area_struct *vma,
				unsigned int flags)
{
	return (flags & FOLL_CMA) && (flags & FOLL_GET) &&
		!is_zone_device_page(page) && !PageReserved(page) &&
		!is_huge_zero_page(page) && is_cma_pageblock(page) &&
		(vma->vm_flags & VM_STACK_INCOMPLETE_SETUP) !=
			VM_STACK_INCOMPLETE_SETUP;
}

/* Consumes the caller's temporary reference on every return path. */
static int __migrate_cma_pinpage(struct page *page)
{
	struct zone *zone = page_zone(page);
	LIST_HEAD(migratepages);
	struct lruvec *lruvec;
	int tries = 0;
	int ret;

	if (!PageLRU(page))
		migrate_prep_local();
	spin_lock_irq(&zone->lru_lock);
	ret = __isolate_lru_page(page, 0);
	if (ret) {
		spin_unlock_irq(&zone->lru_lock);
		put_page(page);
		return ret;
	}
	lruvec = mem_cgroup_page_lruvec(page, zone);
	del_page_from_lru_list(page, lruvec, page_lru(page));
	spin_unlock_irq(&zone->lru_lock);
	list_add(&page->lru, &migratepages);
	inc_zone_page_state(page, NR_ISOLATED_ANON + page_is_file_cache(page));
	/* Isolation holds a reference; release the temporary GUP pin. */
	put_page(page);
	while (!list_empty(&migratepages) && tries++ < 5) {
		ret = migrate_pages(&migratepages, __alloc_nonmovable_userpage,
				    NULL, 0, MIGRATE_SYNC, MR_CMA);
		if (ret < 0)
			break;
	}
	if (!list_empty(&migratepages)) {
		putback_movable_pages(&migratepages);
		return ret < 0 ? ret : -EBUSY;
	}
	return 0;
}
'''+out[z:]
        once(b'\tstruct page *failed_page = NULL;\n\tstruct page *old_page = NULL;\n\tint retry_cnt = 0;',b'\tint retry_cnt = 0;')
        once(b'\tif (flags & FOLL_SPLIT && PageTransCompound(page)) {',b'''#ifdef CONFIG_CMA_PINPAGE_MIGRATION
	if (PageTransCompound(page) &&
	    __need_migrate_cma_page(compound_head(page), vma, flags))
		flags |= FOLL_SPLIT;
#endif
	if (flags & FOLL_SPLIT && PageTransCompound(page)) {''')
        once(b'\tif (flags & FOLL_GET) {\n\t\tget_page(page);',b'''#ifdef CONFIG_CMA_PINPAGE_MIGRATION
	if (!PageCompound(page) && __need_migrate_cma_page(page, vma, flags)) {
		int ret;

		if (retry_cnt++ >= 5) {
			page = ERR_PTR(-EBUSY);
			goto out;
		}
		if (!try_get_page(page)) {
			page = ERR_PTR(-ENOMEM);
			goto out;
		}
		pte_unmap_unlock(ptep, ptl);
		ret = __migrate_cma_pinpage(page);
		if (ret)
			msleep_interruptible(20);
		goto retry;
	}
#endif
	if (flags & FOLL_GET) {
		if (!try_get_page(page)) {
			page = ERR_PTR(-ENOMEM);
			goto out;
		}''')
        once(b'out:\n\tpte_unmap_unlock(ptep, ptl);\n\treturn page;\nno_page:\n\tpte_unmap_unlock(ptep, ptl);\n#ifdef CONFIG_CMA_PINPAGE_MIGRATION\n\tif (failed_page)\n\t\tpr_warn("cma: isolation failed page %p[%#lx] , it was reclaimed (retry %d)\\n",\n\t\t\tfailed_page, page_to_pfn(failed_page), retry_cnt);\n#endif',b'out:\n\tput_dev_pagemap(pgmap);\n\tpte_unmap_unlock(ptep, ptl);\n\treturn page;\nno_page:\n\tput_dev_pagemap(pgmap);\n\tpte_unmap_unlock(ptep, ptl);')
        once(b'\tif (flags & FOLL_SPLIT) {\n\t\tint ret;\n\t\tpage = pmd_page(*pmd);',b'''#ifdef CONFIG_CMA_PINPAGE_MIGRATION
	if (__need_migrate_cma_page(pmd_page(*pmd), vma, flags))
		flags |= FOLL_SPLIT;
#endif
	if (flags & FOLL_SPLIT) {
		int ret;
		page = pmd_page(*pmd);''')
        once(b'\t\tif (!page_cache_get_speculative(head))',b'\t\tif (WARN_ON_ONCE(page_ref_count(head) < 0))\n\t\t\tgoto pte_unmap;\n\t\tif (!page_cache_get_speculative(head))')
        assert not re.search(rb'\b(?:get_page_foll|try_get_page_foll|failed_page|old_page)\b',out)
    if p=='kernel/memremap.c':
        a=out.index(b'static void pgmap_radix_release(');z=out.index(b'\nstatic unsigned long pfn_first(',a)
        out=out[:a]+b'''static void pgmap_radix_release(struct page_map *page_map)
{
	const struct resource *res = &page_map->res;
	resource_size_t key, align_start, align_end;

	align_start = res->start & SECTION_MASK;
	align_end = res->end & SECTION_MASK;
	mutex_lock(&pgmap_lock);
	for (key = align_start; ; key += SECTION_SIZE) {
		/* Do not erase a pre-existing mapping on insertion failure. */
		if (radix_tree_lookup(&pgmap_radix, key >> PA_SECTION_SHIFT) == page_map)
			radix_tree_delete(&pgmap_radix, key >> PA_SECTION_SHIFT);
		if (key == align_end)
			break;
	}
	mutex_unlock(&pgmap_lock);
	synchronize_rcu();
}
'''+out[z:]
        once(b'\talign_size = ALIGN(resource_size(res), SECTION_SIZE);\n\tarch_remove_memory(align_start, align_size);\n\tpgmap_radix_release(res);',b'\talign_size = ALIGN(res->start + resource_size(res), SECTION_SIZE)\n\t\t- align_start;\n\tmem_hotplug_begin();\n\tarch_remove_memory(align_start, align_size);\n\tmem_hotplug_done();\n\tpgmap_radix_release(page_map);')
        once(b'\tif (is_ram == REGION_INTERSECTS)\n\t\treturn __va(res->start);\n\n',b'')
        once(b'\terror = arch_add_memory(nid, align_start, align_size, true);',b'\tmem_hotplug_begin();\n\terror = arch_add_memory(nid, align_start, align_size, true);\n\tmem_hotplug_done();')
        once(b' err_radix:\n\tpgmap_radix_release(res);',b' err_radix:\n\tpgmap_radix_release(page_map);')
        once(b'EXPORT_SYMBOL(devm_memremap_pages);',b'EXPORT_SYMBOL_GPL(devm_memremap_pages);')
        assert out.count(b'pgmap_radix_release(page_map);')==2
    return out

def clean_transform(p,b):
    assert p=='kernel/futex.c'
    a=b.index(b'#ifdef CONFIG_TRANSPARENT_HUGEPAGE\n\tpage_head = page;');z=b.index(b'\n\t/*\n\t * The treatment of mapping',a)
    return b[:a]+b'''	/* The GUP reference now pins the compound head directly. */
	page_head = compound_head(page);
'''+b[z:]

before=index()
assert len(before)==7
assert b'atomic_t compound_mapcount;' in pathlib.Path('include/linux/mm_types.h').read_bytes()
assert b'atomic_set(compound_mapcount_ptr(page), -1);' in pathlib.Path('mm/page_alloc.c').read_bytes()
assert b'void deferred_split_huge_page(' in pathlib.Path('include/linux/huge_mm.h').read_bytes()
assert b'void mem_hotplug_done(void);' in pathlib.Path('include/linux/memory_hotplug.h').read_bytes()
assert b'percpu_ref_tryget_live(pgmap->ref)' in pathlib.Path('include/linux/memremap.h').read_bytes()
assert b'int __isolate_lru_page(' in pathlib.Path('mm/vmscan.c').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='ccca1f9afed14af519cf51af4e842e4bff6292a157b842c828d53fabee017898','R45cz aggregate source/index/output identity mismatch'
assert len(out)==7 and len(complete)==7 and blocks==27 and len(clean_out)==1
for p,b in out.items():
    if p in delete_paths:
        assert p in complete and not b
        subprocess.run(['git','rm','-f','--',p],check=True)
    else:
        pathlib.Path(p).write_bytes(b)
        if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cz.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==0 and remaining_blocks==0,(len(after),remaining_blocks)
summary=(f'R45cz_staged_files={len(complete)}\nR45cz_partial_files={len(out)-len(complete)}\nR45cz_reviewed_blocks={blocks}\nR45cz_clean_duplicate_files={len(clean_out)}\nR45cz_remaining_conflicted_files={len(after)}\nR45cz_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm_types.h','include/linux/page-flags-layout.h','include/linux/mm_inline.h','include/linux/migrate.h','include/linux/mmzone.h','include/linux/huge_mm.h','include/linux/hugetlb.h','include/linux/swapops.h','include/linux/page_ref.h','include/linux/pfn_t.h','include/linux/memory_hotplug.h','include/linux/memremap.h','mm/page_alloc.c','mm/swap.c','mm/rmap.c','mm/migrate.c','mm/memory_hotplug.c','mm/hugetlb.c','mm/mempolicy.c','arch/arm64/mm/mmu.c','arch/arm64/mm/gup.c','arch/arm64/include/asm/pgtable.h','arch/arm64/include/asm/pgtable-hwdef.h','kernel/memremap.c','kernel/futex.c','mm/memcontrol.c','drivers/target/target_core_tmr.c','drivers/target/target_core_sbc.c','drivers/target/target_core_device.c','kernel/futex.c','include/linux/hugetlb.h','include/linux/pagemap.h','mm/page_alloc.c','mm/mempolicy.c','mm/hugetlb.c','mm/vmscan.c','mm/memory-failure.c','mm/memremap.c','drivers/media/v4l2-core/v4l2-device.c','drivers/media/v4l2-core/v4l2-dev.c','drivers/media/v4l2-core/v4l2-subdev.c','include/linux/cgroup.h','include/linux/cgroup-defs.h','include/linux/rcupdate.h','kernel/cgroup/cgroup-internal.h','kernel/cgroup/cgroup-v1.c','kernel/cgroup/Makefile','kernel/locking/rtmutex.c','kernel/locking/rtmutex_common.h','include/linux/rtmutex.h','include/linux/futex.h','include/linux/page_ref.h','mm/swap.c','mm/rmap.c','mm/migrate.c','mm/compaction.c','mm/memory_hotplug.c','include/linux/memremap.h','include/linux/mmzone.h','include/target/target_core_base.h','include/target/target_core_fabric.h','drivers/target/target_core_internal.h','drivers/gpu/drm/msm/msm_gem.c','drivers/gpu/drm/msm/dsi/dsi_manager.c','sound/core/compress_offload.c','sound/soc/soc-compress.c','drivers/leds/Kconfig','drivers/nvme/host/Makefile','drivers/nvme/host/core.c','drivers/nvme/host/scsi.c','drivers/iommu/Makefile','drivers/iommu/Kconfig','firmware/Makefile','kernel/Makefile','arch/arm64/include/asm/dma-mapping.h','arch/arm/include/asm/dma-mapping.h','include/linux/dma-mapping.h','drivers/gpu/drm/msm/dsi/dsi.h','drivers/gpu/drm/msm/dsi/dsi_cfg.c','drivers/gpu/drm/msm/msm_drv.h','drivers/gpu/drm/msm/hdmi/hdmi.h','arch/powerpc/include/asm/exception-64s.h','arch/powerpc/include/asm/ppc-opcode.h','arch/powerpc/mm/hash_utils_64.c','sound/soc/sh/rcar/core.c','sound/soc/sh/rcar/rsnd.h','sound/soc/sh/rcar/src.c','drivers/isdn/Makefile','drivers/staging/rdma/Makefile','drivers/iommu/Makefile','drivers/iommu/Kconfig','drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','drivers/soc/qcom/smem.c','include/linux/soc/qcom/smem.h','include/linux/soc/qcom/smem_state.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
