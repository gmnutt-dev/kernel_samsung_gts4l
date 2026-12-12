#!/usr/bin/env python3
"""R45ct: reconcile Qualcomm SMP2P, R-Car audio, relocated PowerPC PTE helpers and retired drivers."""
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
choices={p:None for p in ('sound/soc/sh/rcar/src.c','arch/powerpc/include/asm/pgtable.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','drivers/soc/qcom/smp2p.c','drivers/isdn/sc/init.c','drivers/staging/rdma/ehca/ehca_mrmw.c','drivers/staging/rdma/ipath/ipath_file_ops.c','drivers/staging/rdma/ipath/ipath_init_chip.c','drivers/staging/rdma/ipath/ipath_user_pages.c')}
clean_paths=['arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/nohash/pgtable.h']
delete_hashes={
 'drivers/isdn/sc/init.c':'09fc129ef2faf74b0b7ab127ab6025af5182c5d4',
 'drivers/staging/rdma/ehca/ehca_mrmw.c':'4d52ca42644a04130f21f4113d25e8601e750b28',
 'drivers/staging/rdma/ipath/ipath_file_ops.c':'05d30f433b19439b335f0d4bfd37a6760373055a',
 'drivers/staging/rdma/ipath/ipath_init_chip.c':'f8338f0e9d3f85bac2a759b442a7c43269fad7f4',
 'drivers/staging/rdma/ipath/ipath_user_pages.c':'f69ec728e0de8f6751b4cd6b350e7026f955ef59',
}
delete_paths=set(delete_hashes)
def blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
def transform(p,b):
    if p in delete_paths:
        assert not pat.search(b) and blob(b)==delete_hashes[p],p
        return b''
    def resolve(m):
        o,t=m[1],m[3]
        if p=='drivers/soc/qcom/smp2p.c':
            assert blob(o)=='71ebe9e885d881be4b3e9734580807a455c39a53'
            assert blob(t)=='f1eed7f9dd67de574a4d6099591145700a9a3f54'
            # The two implementations use different SMEM and client APIs
            # and the same DT compatible. Only compile one at a time.
            return b'/* Select the SMP2P implementation for the configured SMEM stack. */\n#ifdef CONFIG_MSM_SMP2P\n'+o+b'#else /* CONFIG_QCOM_SMP2P */\n'+t+b'#endif\n'
        if p in ('drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile'):return o+t
        return t
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='drivers/soc/qcom/Kconfig':
        once(b'config QCOM_SMP2P\n\ttristate "Qualcomm Shared Memory Point to Point support"\n\tdepends on QCOM_SMEM\n',b'config QCOM_SMP2P\n\ttristate "Qualcomm Shared Memory Point to Point support"\n\tdepends on QCOM_SMEM && !MSM_SMP2P\n')
        for sym in (b'MSM_SMP2P',b'QCOM_SMP2P',b'QCOM_SMEM_STATE',b'QCOM_SMSM',b'QCOM_WCNSS_CTRL'):
            assert len(re.findall(rb'(?m)^config '+sym+rb'$',out))==1
        assert b'config QCOM_PM\n\tbool "Qualcomm Power Management"\n\tdepends on ARCH_QCOM && !ARM64\n\tselect ARM_CPU_SUSPEND\n' in out
    if p=='drivers/soc/qcom/Makefile':
        for line in (b'CFLAGS_scm.o :=$(call as-instr,.arch_extension sec,-DREQUIRES_SEC=1)\n',b'obj-$(CONFIG_QCOM_WATCHDOG_V2) += watchdog_v2.o\n'):
            assert out.count(line)==2
            a=out.index(line);out=out[:a+len(line)]+out[a+len(line):].replace(line,b'',1)
        assert out.count(b'obj-$(CONFIG_MSM_SMP2P)\t+=\tsmp2p.o')==1
        assert out.count(b'obj-$(CONFIG_QCOM_SMP2P)\t+= smp2p.o')==1
    if p=='arch/powerpc/include/asm/pgtable.h':
        assert blob(out)=='ac9fb114e25d4301e439c212b469270edc7ce6d5'
    if p=='sound/soc/sh/rcar/src.c':
        assert blob(out)=='5eda056d9f20ed8ef3137da612c63ae9d2cba067'
        # Preserve vendor's disabled hardware slots and don't compact IDs.
        once(b'\tstruct device_node *np;\n',b'\tstruct device_node *np = NULL;\n')
        once(b'\tfor_each_child_of_node(node, np) {\n\t\tsrc = rsnd_src_get(priv, i);',b'\tfor_each_child_of_node(node, np) {\n\t\tif (!of_device_is_available(np)) {\n\t\t\ti++;\n\t\t\tcontinue;\n\t\t}\n\t\tsrc = rsnd_src_get(priv, i);')
        once(b'rsnd_src_probe_done:\n\tof_node_put(node);',b'rsnd_src_probe_done:\n\tof_node_put(np);\n\tof_node_put(node);')
        once(b'\tint irq = src->irq;\n\tint ret;',b'\tint irq = src->irq;\n\tint ret = 0;')
        assert b'int rsnd_src_probe(struct rsnd_priv *priv)' in out and b'void rsnd_src_remove(struct rsnd_priv *priv)' in out
        assert out.count(b'rsnd_mod_write(mod, SRC_SWRSR, 0);')==2
    return out

def clean_transform(p,b):
    assert p in clean_paths
    a=b'stw%U0%X0 %2,%0';c=b'stw%U0%X0 %L2,%1'
    assert b.count(a)==1 and b.count(c)==1
    return b.replace(a,b'stw%X0 %2,%0').replace(c,b'stw%X1 %L2,%1')

before=index()
assert len(before)==47
for p in delete_paths:
    assert set(before[p])=={'1','2'} and before[p]['2'][1]==delete_hashes[p]
# Upstream removed these driver directories; never discard a still-built file.
assert b'CONFIG_ISDN_DRV_SC' not in pathlib.Path('drivers/isdn/Makefile').read_bytes()
rdma_mk=pathlib.Path('drivers/staging/rdma/Makefile').read_bytes()
assert b'CONFIG_INFINIBAND_IPATH' not in rdma_mk and b'CONFIG_INFINIBAND_EHCA' not in rdma_mk
for p in ('drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','include/linux/soc/qcom/smem_state.h'):
    assert pathlib.Path(p).is_file(),p
assert b'int rsnd_src_probe(struct rsnd_priv *priv);' in pathlib.Path('sound/soc/sh/rcar/rsnd.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='aacb55b5cd57d2f5c53f85b40957592695d185debad81e090da277ce4bcc9618','R45ct aggregate source/index/output identity mismatch'
assert len(out)==10 and len(complete)==10 and blocks==14 and len(clean_out)==2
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
(report/'resolved-files-R45ct.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==37 and remaining_blocks==154,(len(after),remaining_blocks)
summary=(f'R45ct_staged_files={len(complete)}\nR45ct_partial_files={len(out)-len(complete)}\nR45ct_reviewed_blocks={blocks}\nR45ct_clean_duplicate_files={len(clean_out)}\nR45ct_remaining_conflicted_files={len(after)}\nR45ct_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','arch/powerpc/include/asm/exception-64s.h','arch/powerpc/include/asm/ppc-opcode.h','arch/powerpc/mm/hash_utils_64.c','sound/soc/sh/rcar/core.c','sound/soc/sh/rcar/rsnd.h','sound/soc/sh/rcar/src.c','drivers/isdn/Makefile','drivers/staging/rdma/Makefile','drivers/iommu/Makefile','drivers/iommu/Kconfig','drivers/soc/qcom/smem_state.c','drivers/soc/qcom/smsm.c','drivers/soc/qcom/wcnss_ctrl.c','drivers/soc/qcom/smem.c','include/linux/soc/qcom/smem.h','include/linux/soc/qcom/smem_state.h','drivers/soc/qcom/Kconfig','drivers/soc/qcom/Makefile','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','drivers/watchdog/watchdog_dev.c','drivers/watchdog/watchdog_core.h','net/core/sock.c','net/ipv4/tcp.c','net/ipv4/tcp_memcontrol.c','net/ipv4/Makefile','drivers/char/tpm/tpm.h','drivers/char/tpm/tpm-chip.c','arch/arm/tools/syscall.tbl','arch/arm/tools/syscallhdr.sh','arch/arm/tools/syscalltbl.sh','arch/arm/tools/syscallnr.sh','kernel/events/core.c','include/linux/perf_event.h','kernel/cpu.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
