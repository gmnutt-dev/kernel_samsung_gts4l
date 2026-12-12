#!/usr/bin/env python3
"""R45cv: preserve Qualcomm clock/display and camera-flash ABI, adopt native NVMe PCI and firmware attribution."""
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
# Keep paired Qualcomm provider and binding IDs, vendor display build
# architecture and Samsung camera-flash ABI. NVMe PCI is not a target
# controller; retain exact v4.5 PCI/header blobs and firmware attribution.
vendor_paths={
 'drivers/clk/qcom/gcc-msm8996.c':'51c85e08372c74da5adf72465ca8ff7ec0adc544',
 'drivers/clk/qcom/mmcc-msm8996.c':'51faccc7c26cd20f75ce999945598a69436a5e1b',
 'include/dt-bindings/clock/qcom,gcc-msm8996.h':'efed312fe9140548df9e3466dd2ef2358136ee72',
 'include/dt-bindings/clock/qcom,mmcc-msm8996.h':'436badbaad7d22fe8aff9b5fc6c1021df0c98a6e',
 'drivers/gpu/drm/msm/Kconfig':'d2240c53edd38cb686b12c36b280592e260d8da0',
 'drivers/gpu/drm/msm/Makefile':'828151b7987b113163f14ca52cf832b7f9b927d1',
 'drivers/leds/leds-ktd2692.c':'00600aedb2171104b1600debafbb22c9664c0337',
}
upstream={
 'drivers/nvme/host/nvme.h':'fb15ba5f5d19f5650fd2cb76643b2217b06891b0',
 'drivers/nvme/host/pci.c':'680f5780750cffa45efc93101fb60eb744fdd04c',
 'firmware/WHENCE':'de6f22e008f1fbe428282e4e157378d9a6132fd3',
}
expected_blobs={**vendor_paths,**upstream}
choices={p:None for p in expected_blobs}
clean_paths=[]
delete_paths=set()
def blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def transform(p,b):
    if p in vendor_paths:
        expected=vendor_paths[p]
        assert before[p]['2']==('100644',expected),p
        out=pat.sub(lambda m:m[1],b)
    else:
        expected=upstream[p]
        assert before[p]['3']==('100644',expected),p
        assert git('rev-parse',new+':'+p).decode().strip()==expected,p
        out=git('cat-file','blob',expected)
    assert blob(out)==expected,p
    assert not pat.search(out),p
    return out

before=index()
assert len(before)==30
assert new=='b562e44f507e863c6792946e4e1b1449fbbac85d',new
assert vendor=='a6ddd116ae518389c81811fdde7e134a448c2548',vendor
for p,oid in vendor_paths.items():
    assert git('rev-parse',vendor+':'+p).decode().strip()==oid,p
records=[];out={};complete=set();clean_out={};blocks=0
for p in sorted(choices):
    b=pathlib.Path(p).read_bytes();ms=list(pat.finditer(b))
    o=transform(p,b);left=len(list(pat.finditer(o)))
    assert b!=o or (p=='firmware/WHENCE' and set(before[p])=={'1','3'}),p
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
# Pin the local artifact inputs and the independently verified upstream Git blob IDs.
identity='\n'.join('\t'.join(map(str,(p,n,idx,blockhash,inputhash,expected_blobs[p]))) for p,n,left,idx,blockhash,inputhash,outputhash in records)+'\n'
assert hashlib.sha256(identity.encode()).hexdigest()=='bf2cf67f1fe1b862ff388578a881363fe76d3b5119a757346dd9de7339e2cd78','R45cv input/index/replacement identity mismatch'
assert len(out)==10 and len(complete)==10 and blocks==26 and len(clean_out)==0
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
for p,oid in expected_blobs.items():
    assert git('ls-files','-s','--',p).decode().split()[:3]==['100644',oid,'0'],p
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cv.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==20 and remaining_blocks==79,(len(after),remaining_blocks)
summary=(f'R45cv_staged_files={len(complete)}\nR45cv_partial_files={len(out)-len(complete)}\nR45cv_reviewed_blocks={blocks}\nR45cv_clean_duplicate_files={len(clean_out)}\nR45cv_remaining_conflicted_files={len(after)}\nR45cv_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','sound/core/compress_offload.c','sound/soc/soc-compress.c','drivers/leds/Kconfig','drivers/nvme/host/Makefile','drivers/nvme/host/core.c','drivers/nvme/host/scsi.c','drivers/iommu/Makefile','drivers/iommu/Kconfig','firmware/Makefile','kernel/Makefile','arch/arm64/include/asm/dma-mapping.h','arch/arm/include/asm/dma-mapping.h','include/linux/dma-mapping.h','drivers/gpu/drm/msm/dsi/dsi.h','drivers/gpu/drm/msm/dsi/dsi_cfg.c','drivers/gpu/drm/msm/msm_drv.h','drivers/gpu/drm/msm/hdmi/hdmi.h','arch/powerpc/include/asm/exception-64s.h','arch/powerpc/include/asm/ppc-opcode.h','arch/powerpc/mm/hash_utils_64.c','sound/soc/sh/rcar/core.c','sound/soc/sh/rcar/rsnd.h','sound/soc/sh/rcar/src.c','drivers/isdn/Makefile','drivers/staging/rdma/Makefile','drivers/iommu/Makefile','drivers/iommu/Kconfig','drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','drivers/soc/qcom/smem.c','include/linux/soc/qcom/smem.h','include/linux/soc/qcom/smem_state.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
