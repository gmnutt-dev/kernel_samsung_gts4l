#!/usr/bin/env python3
"""R45cw: reconcile Qualcomm DSI/HDMI/SDE and compressed audio interfaces, retire obsolete DMA paths."""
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
choices={p:None for p in ('drivers/gpu/drm/msm/dsi/dsi_host.c','drivers/gpu/drm/msm/hdmi/hdmi.c','drivers/gpu/drm/msm/msm_drv.c','include/sound/compress_driver.h','include/uapi/sound/compress_params.h','drivers/iommu/msm_iommu_dev.c','include/asm-generic/dma-mapping-common.h')}
clean_paths=[]
delete_hashes={'drivers/iommu/msm_iommu_dev.c':'4b09e815accf650c290d5fa53a66c1384ec992ee','include/asm-generic/dma-mapping-common.h':'3bee2e334ad4d787d15055acea2b7c1beef150a7'}
delete_paths=set(delete_hashes)
def blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def transform(p,b):
    if p in delete_paths:
        assert not pat.search(b) and blob(b)==delete_hashes[p],p
        return b''
    out=pat.sub(lambda m:m[1],b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='drivers/gpu/drm/msm/dsi/dsi_host.c':
        start=out.index(b'static int dsi_tx_buf_alloc(');end=out.index(b'\n/*\n * prepare cmd buffer',start)
        out=out[:start]+b'''static int dsi_tx_buf_alloc(struct msm_dsi_host *msm_host, int size)
{
	struct drm_device *dev = msm_host->dev;
	const struct msm_dsi_cfg_handler *cfg_hnd = msm_host->cfg_hnd;
	int ret;
	u64 iova;

	if (cfg_hnd->major == MSM_DSI_VER_MAJOR_6G) {
		msm_host->tx_gem_obj = msm_gem_new(dev, size, MSM_BO_UNCACHED);
		if (IS_ERR(msm_host->tx_gem_obj)) {
			ret = PTR_ERR(msm_host->tx_gem_obj);
			msm_host->tx_gem_obj = NULL;
			return ret;
		}
		ret = msm_gem_get_iova(msm_host->tx_gem_obj, NULL, &iova);
		if (ret)
			goto free_gem;
		if ((iova & 7) || upper_32_bits(iova)) {
			ret = -EINVAL;
			goto put_iova;
		}
		msm_host->tx_size = msm_host->tx_gem_obj->size;
	} else {
		msm_host->tx_buf = dma_alloc_coherent(dev->dev, size,
					&msm_host->tx_buf_paddr, GFP_KERNEL);
		if (!msm_host->tx_buf)
			return -ENOMEM;
		if ((msm_host->tx_buf_paddr & 7) ||
		    upper_32_bits((u64)msm_host->tx_buf_paddr)) {
			dma_free_coherent(dev->dev, size, msm_host->tx_buf,
					  msm_host->tx_buf_paddr);
			msm_host->tx_buf = NULL;
			return -EINVAL;
		}
		msm_host->tx_size = size;
	}
	return 0;

put_iova:
	msm_gem_put_iova(msm_host->tx_gem_obj, NULL);
free_gem:
	mutex_lock(&dev->struct_mutex);
	msm_gem_free_object(msm_host->tx_gem_obj);
	msm_host->tx_gem_obj = NULL;
	mutex_unlock(&dev->struct_mutex);
	return ret;
}

static void dsi_tx_buf_free(struct msm_dsi_host *msm_host)
{
	struct drm_device *dev = msm_host->dev;

	if (msm_host->tx_gem_obj) {
		msm_gem_put_iova(msm_host->tx_gem_obj, NULL);
		mutex_lock(&dev->struct_mutex);
		msm_gem_free_object(msm_host->tx_gem_obj);
		msm_host->tx_gem_obj = NULL;
		mutex_unlock(&dev->struct_mutex);
	}

	if (msm_host->tx_buf) {
		dma_free_coherent(dev->dev, msm_host->tx_size, msm_host->tx_buf,
				  msm_host->tx_buf_paddr);
		msm_host->tx_buf = NULL;
	}
	msm_host->tx_size = 0;
}
'''+out[end:]
        once(b'\tdata = msm_gem_vaddr(tx_gem);\n\n\tif (IS_ERR_OR_NULL(data)) {\n\t\tret = PTR_ERR(data);',b'\tif (cfg_hnd->major == MSM_DSI_VER_MAJOR_6G)\n\t\tdata = msm_gem_vaddr(msm_host->tx_gem_obj);\n\telse\n\t\tdata = msm_host->tx_buf;\n\n\tif (IS_ERR_OR_NULL(data)) {\n\t\tret = data ? PTR_ERR(data) : -ENOMEM;')
        once(b'msm_gem_get_iova(msm_host->tx_gem_obj, 0, &dma_base)',b'msm_gem_get_iova(msm_host->tx_gem_obj, NULL, &iova)')
        once(b'\t\tdma_base = msm_host->tx_buf_paddr;\n\t}\n\n\treinit_completion',b'\t\tiova = msm_host->tx_buf_paddr;\n\t}\n\tif ((iova & 7) || upper_32_bits(iova))\n\t\treturn -EINVAL;\n\n\treinit_completion')
        once(b'msm_host->id, dma_base, len);',b'msm_host->id, iova, len);')
        assert not re.search(rb'\b(?:dma_base|tx_gem)\b',out)
        assert b'void msm_dsi_host_cmd_xfer_commit(struct mipi_dsi_host *host, u64 iova, u32 len)' in out
    if p=='drivers/gpu/drm/msm/hdmi/hdmi.c':
        once(b'\treturn gpio;\n}\n\nstatic int hdmi_bind',b'\treturn gpio;\n}\n#endif\n\nstatic int hdmi_bind')
        once(b'\tstruct hdmi *hdmi;\n\tstruct device_node *of_node = dev->of_node;',b'\tstruct hdmi *hdmi;\n#ifdef CONFIG_OF\n\tstruct device_node *of_node = dev->of_node;')
        a=out.index(b'static const struct of_device_id dt_match[] = {');z=out.index(b'static const struct of_device_id dt_match[] = {',a+1);e=out.index(b'\n};\n',z)+4
        out=out[:z]+out[e:]
        assert out.count(b'static const struct of_device_id dt_match[]')==1 and out.count(b'"qcom,hdmi-tx-8998"')==1
    if p=='drivers/gpu/drm/msm/msm_drv.c':
        once(b'static int compare_of(struct device *dev, void *data)',b'#ifdef CONFIG_OF\nstatic int compare_of(struct device *dev, void *data)')
        assert out.count(b'"qcom,sde-kms"')==2 and b'msm_add_master_component(&pdev->dev, match)' in out
    if p=='include/sound/compress_driver.h':
        once(b'int type, struct snd_compr *compr);',b'int type, const char *id, struct snd_compr *compr);')
        assert b'void snd_compress_free(' in out and b'char id[64];' in out
    if p=='include/uapi/sound/compress_params.h':
        # Preserve the vendor ABI. Upstream uses 0x0e for BESPOKE, already
        # assigned to DTS pass-through here. Do not introduce a colliding ID.
        once(b'__s32 reserved[15];\t/* Can be used for SND_AUDIOCODEC_BESPOKE */',b'__s32 reserved[15];')
        assert out.count(b'#define SND_AUDIOCODEC_MAX')==1 and b'SND_AUDIOCODEC_BESPOKE' not in out
        assert b'#define SND_AUDIOCODEC_DTS_PASS_THROUGH      ((__u32) 0x0000000E)' in out
    if p.endswith('.c'):
        depth=0
        for line in out.splitlines():
            if re.match(rb'^\s*#\s*if(?:def|ndef)?\b',line):depth+=1
            if re.match(rb'^\s*#\s*(?:else|elif)\b',line):assert depth>0,(p,line)
            if re.match(rb'^\s*#\s*endif\b',line):depth-=1;assert depth>=0,(p,line)
        assert depth==0,p
    return out

before=index()
assert len(before)==20
assert set(before['drivers/iommu/msm_iommu_dev.c'])=={'1','3'}
assert set(before['include/asm-generic/dma-mapping-common.h'])=={'1','2'}
assert b'msm_iommu_dev.o' not in pathlib.Path('drivers/iommu/Makefile').read_bytes()
assert b'config MSM_IOMMU\n' not in pathlib.Path('drivers/iommu/Kconfig').read_bytes()
for p in ('arch/arm/include/asm/dma-mapping.h','arch/arm64/include/asm/dma-mapping.h','include/linux/dma-mapping.h'):
    assert b'asm-generic/dma-mapping-common.h' not in pathlib.Path(p).read_bytes(),p
assert b'static inline dma_addr_t dma_map_single_attrs(' in pathlib.Path('include/linux/dma-mapping.h').read_bytes()
assert b'struct msm_gem_address_space *aspace, uint64_t *iova);' in pathlib.Path('drivers/gpu/drm/msm/msm_drv.h').read_bytes()
assert b'msm_dsi_manager_cmd_xfer_trigger(int id, u64 dma_base, u32 len)' in pathlib.Path('drivers/gpu/drm/msm/dsi/dsi.h').read_bytes()
assert b'int dirn, const char *id, struct snd_compr *compr)' in pathlib.Path('sound/core/compress_offload.c').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='f1f0785c12e3a118894180f94bea042a4b7d0c6e0a4066e2d32edd3a88b33902','R45cw aggregate source/index/output identity mismatch'
assert len(out)==7 and len(complete)==7 and blocks==17 and len(clean_out)==0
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
(report/'resolved-files-R45cw.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==13 and remaining_blocks==62,(len(after),remaining_blocks)
summary=(f'R45cw_staged_files={len(complete)}\nR45cw_partial_files={len(out)-len(complete)}\nR45cw_reviewed_blocks={blocks}\nR45cw_clean_duplicate_files={len(clean_out)}\nR45cw_remaining_conflicted_files={len(after)}\nR45cw_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/cgroup.h','include/linux/cgroup-defs.h','include/linux/rcupdate.h','kernel/cgroup/cgroup-internal.h','kernel/cgroup/cgroup-v1.c','kernel/cgroup/Makefile','kernel/locking/rtmutex.c','kernel/locking/rtmutex_common.h','include/linux/rtmutex.h','include/linux/futex.h','include/linux/page_ref.h','mm/swap.c','mm/rmap.c','mm/migrate.c','mm/compaction.c','mm/memory_hotplug.c','include/linux/memremap.h','include/linux/mmzone.h','include/target/target_core_base.h','include/target/target_core_fabric.h','drivers/target/target_core_internal.h','drivers/gpu/drm/msm/msm_gem.c','drivers/gpu/drm/msm/dsi/dsi_manager.c','sound/core/compress_offload.c','sound/soc/soc-compress.c','drivers/leds/Kconfig','drivers/nvme/host/Makefile','drivers/nvme/host/core.c','drivers/nvme/host/scsi.c','drivers/iommu/Makefile','drivers/iommu/Kconfig','firmware/Makefile','kernel/Makefile','arch/arm64/include/asm/dma-mapping.h','arch/arm/include/asm/dma-mapping.h','include/linux/dma-mapping.h','drivers/gpu/drm/msm/dsi/dsi.h','drivers/gpu/drm/msm/dsi/dsi_cfg.c','drivers/gpu/drm/msm/msm_drv.h','drivers/gpu/drm/msm/hdmi/hdmi.h','arch/powerpc/include/asm/exception-64s.h','arch/powerpc/include/asm/ppc-opcode.h','arch/powerpc/mm/hash_utils_64.c','sound/soc/sh/rcar/core.c','sound/soc/sh/rcar/rsnd.h','sound/soc/sh/rcar/src.c','drivers/isdn/Makefile','drivers/staging/rdma/Makefile','drivers/iommu/Makefile','drivers/iommu/Kconfig','drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','drivers/soc/qcom/smem.c','include/linux/soc/qcom/smem.h','include/linux/soc/qcom/smem_state.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
