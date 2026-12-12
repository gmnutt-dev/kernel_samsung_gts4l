#!/usr/bin/env python3
"""R45cq: reconcile DAX, pNFS, architecture interfaces and Renesas USB PHY."""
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
choices={p:None for p in ('fs/ext4/file.c','fs/nfs/pnfs.c','arch/powerpc/kernel/process.c','arch/s390/kernel/crash_dump.c','arch/s390/kernel/asm-offsets.c','arch/s390/kernel/reipl.S','arch/s390/include/uapi/asm/kvm.h','arch/x86/mm/gup.c','drivers/phy/phy-rcar-gen3-usb2.c','Documentation/devicetree/bindings/phy/rcar-gen3-phy-usb2.txt')}
clean_paths=[]
def transform(p,b):
    def resolve(m):
        if p=='Documentation/devicetree/bindings/phy/rcar-gen3-phy-usb2.txt':return m[1]
        if p=='arch/s390/include/uapi/asm/kvm.h':
            if b'KVM_SYNC_BPBC' in m[1]:return m[3]+m[1]
            return m[1]+m[3].replace(b'padding[52]',b'padding[51]')
        return m[3]
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='fs/ext4/file.c':
        assert out.count(b'static int ext4_dax_pfn_mkwrite(')==1 and b'ext4_dax_mkwrite' not in out
        assert b'ret = dax_pfn_mkwrite(vma, vmf);' in out
        assert b'.page_mkwrite\t= ext4_dax_fault,' in out
    if p=='fs/nfs/pnfs.c':
        once(b'pnfs_prepare_layoutreturn(struct pnfs_layout_hdr *lo)\n{\n',b'pnfs_prepare_layoutreturn(struct pnfs_layout_hdr *lo)\n{\n\t/* Serialise LAYOUTGET/LAYOUTRETURN */\n\tif (atomic_read(&lo->plh_outstanding) != 0)\n\t\treturn false;\n')
        assert out.count(b'pnfs_layout_need_return(struct pnfs_layout_hdr *lo)')==1
        assert out.count(b'pnfs_prepare_layoutreturn(struct pnfs_layout_hdr *lo)')==1
    if p=='arch/powerpc/kernel/process.c':
        # Keep vendor checks for FP/VMX ownership even when VSX is clear,
        # but use upstream's separate facility save helpers.
        start=out.index(b'void enable_kernel_vsx(void)');end=out.index(b'EXPORT_SYMBOL_GPL(flush_vsx_to_thread);',start)
        fn=out[start:end].replace(b'->msr & MSR_VSX)',b'->msr & (MSR_VSX|MSR_VEC|MSR_FP))')
        assert fn.count(b'->msr & (MSR_VSX|MSR_VEC|MSR_FP))')==2
        out=out[:start]+fn+out[end:]
        assert b'giveup_vsx(NULL)' not in out and b'giveup_vsx(last_task_used_vsx)' not in out
    if p=='arch/s390/kernel/crash_dump.c':
        # Preserve vendor ELF note names for the Linux-specific register sets.
        once(b'return nt_init_name(buf, type, desc, d_len, KEXEC_CORE_NOTE_NAME);',b'return nt_init_name(buf, type, desc, d_len,\n\t\t\t    type >= NT_S390_HIGH_GPRS && type <= NT_S390_VXRS_HIGH ?\n\t\t\t    LINUX_NOTE_NAME : KEXEC_CORE_NOTE_NAME);')
        assert b'nt_s390_vx_low(' not in out and b'sa->gp_regs' not in out
    if p=='arch/s390/kernel/asm-offsets.c':
        once(b'\tOFFSET(__LC_RETURN_PSW, lowcore, return_psw);',b'\tOFFSET(__LC_BR_R1, lowcore, br_r1_trampoline);\n\tOFFSET(__LC_RETURN_PSW, lowcore, return_psw);')
        assert b', _lowcore,' not in out and b'OFFSET(SAVE_AREA_BASE,' not in out
    if p=='arch/s390/kernel/reipl.S':
        once(b'\tGEN_BR_THUNK %r14',b'\tGEN_BR_THUNK %r1')
        once(b'\tbr\t%r1\n',b'\tBR_EX\t%r1\n')
        assert b'SAVE_AREA_BASE' not in out
    if p=='arch/s390/include/uapi/asm/kvm.h':
        assert b'KVM_SYNC_RICCB' in out and b'KVM_SYNC_BPBC' in out and b'padding[51]' in out
    if p=='arch/x86/mm/gup.c':
        # The device-map reference is separate from the page reference.
        # Do not reuse it on an ordinary PTE or leak it on a failed pin.
        once(b'\t\t} else if ((pte_flags(pte) & (mask | _PAGE_SPECIAL)) != mask) {\n\t\t\tpte_unmap(ptep);\n\t\t\treturn 0;\n\t\t}',b'\t\t} else {\n\t\t\tpgmap = NULL;\n\t\t\tif ((pte_flags(pte) & (mask | _PAGE_SPECIAL)) != mask) {\n\t\t\t\tpte_unmap(ptep);\n\t\t\t\treturn 0;\n\t\t\t}\n\t\t}')
        once(b'\t\tpage = pte_page(pte);\n\t\tget_page(page);',b'\t\tpage = pte_page(pte);\n\t\tif (WARN_ON_ONCE(page_count(page) <= 0)) {\n\t\t\tput_dev_pagemap(pgmap);\n\t\t\tpte_unmap(ptep);\n\t\t\treturn 0;\n\t\t}\n\t\tget_page(page);')
        assert b'try_get_page(page)' not in out
    if p=='drivers/phy/phy-rcar-gen3-usb2.c':
        once(b'#include <linux/of_address.h>\n',b'#include <linux/of_address.h>\n#include <linux/of_device.h>\n')
        once(b'\tstruct phy *phy;\n',b'\tstruct phy *phy;\n\tbool otg;\n')
        once(b'writel(USB2_INT_ENABLE_INIT, usb2_base + USB2_INT_ENABLE);',b'writel(channel->otg ? USB2_INT_ENABLE_INIT :\n\t       USB2_INT_ENABLE_INIT & ~USB2_INT_ENABLE_UCOM_INTEN,\n\t       usb2_base + USB2_INT_ENABLE);')
        once(b'HSUSB_UGCTRL2_USB0SEL_OTG;\n',b'(channel->otg ? HSUSB_UGCTRL2_USB0SEL_OTG :\n\t\t       HSUSB_UGCTRL2_USB0SEL_HOST);\n')
        once(b'\t\trcar_gen3_init_otg(channel);',b'\t\tif (channel->otg)\n\t\t\trcar_gen3_init_otg(channel);')
        once(b'static irqreturn_t rcar_gen3_phy_usb2_irq',b'static const struct phy_ops rz_g1c_phy_usb2_ops = {\n\t.init = rcar_gen3_phy_usb2_init,\n\t.exit = rcar_gen3_phy_usb2_exit,\n\t.owner = THIS_MODULE,\n};\n\nstatic irqreturn_t rcar_gen3_phy_usb2_irq')
        once(b'{ .compatible = "renesas,usb2-phy-r8a7795" },',b'{ .compatible = "renesas,usb2-phy-r8a77470", .data = &rz_g1c_phy_usb2_ops },\n\t{ .compatible = "renesas,usb2-phy-r8a7795", .data = &rcar_gen3_phy_usb2_ops },')
        once(b'\tstruct resource *res;\n',b'\tstruct resource *res;\n\tconst struct phy_ops *ops;\n')
        start=out.index(b'\t\t/* call request_irq for OTG */');end=out.index(b'\n\t}',start)
        out=out[:start]+out[end:]
        once(b'\t\tint irq;\n\n',b'')
        once(b'\tchannel->phy = devm_phy_create(dev, NULL, &rcar_gen3_phy_usb2_ops);',b'\tops = of_device_get_match_data(dev);\n\tif (!ops)\n\t\treturn -EINVAL;\n\tchannel->phy = devm_phy_create(dev, NULL, ops);')
        once(b'\tphy_set_drvdata(channel->phy, channel);',b'''\tphy_set_drvdata(channel->phy, channel);

\t/* Older DTs and RZ/G1C continue to operate in host mode. */
\tif (channel->hsusb.base && ops == &rcar_gen3_phy_usb2_ops) {
\t\tint irq = platform_get_irq(pdev, 0);

\t\tif (irq == -EPROBE_DEFER)
\t\t\treturn irq;
\t\tif (irq >= 0) {
\t\t\tint ret = devm_request_irq(dev, irq, rcar_gen3_phy_usb2_irq,
\t\t\t\t\t\t   IRQF_SHARED, dev_name(dev), channel);
\t\t\tif (!ret)
\t\t\t\tchannel->otg = true;
\t\t\telse
\t\t\t\tdev_warn(dev, "OTG IRQ unavailable: %d\\n", ret);
\t\t}
\t}''')
        assert out.count(b'devm_request_irq(')==1 and b'channel->otg = true;' in out
    if p=='Documentation/devicetree/bindings/phy/rcar-gen3-phy-usb2.txt':
        once(b'- reg-names: must be "hsusb".\n',b'- reg-names: must be "hsusb".\n- interrupts: optional interrupt specifier for OTG on R8A7795.\n')
        once(b'\t\treg-names = "usb2_host", "hsusb";\n',b'\t\treg-names = "usb2_host", "hsusb";\n\t\tinterrupts = <GIC_SPI 108 IRQ_TYPE_LEVEL_HIGH>;\n')
    return out

before=index()
assert len(before)==66
assert b'dax_pfn_mkwrite(' in pathlib.Path('include/linux/dax.h').read_bytes()
assert b'ext4_dax_mmap_get_block(' in pathlib.Path('fs/ext4/ext4.h').read_bytes()
lowcore=pathlib.Path('arch/s390/include/asm/lowcore.h').read_bytes()
assert re.search(rb'struct lowcore\s*\{',lowcore)
assert b'br_r1_trampoline' in lowcore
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='e274877d592751d548420e0340fdc2a8fabec9d7aa28e0ab892e0e7ade44fe6f','R45cq aggregate source/index/output identity mismatch'
assert len(out)==10 and len(complete)==10 and blocks==14 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cq.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==56 and remaining_blocks==207,(len(after),remaining_blocks)
summary=(f'R45cq_staged_files={len(complete)}\nR45cq_partial_files={len(out)-len(complete)}\nR45cq_reviewed_blocks={blocks}\nR45cq_clean_duplicate_files={len(clean_out)}\nR45cq_remaining_conflicted_files={len(after)}\nR45cq_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','arch/s390/include/asm/lowcore.h','arch/s390/include/asm/nospec-insn.h','arch/powerpc/include/asm/switch_to.h','fs/ext4/ext4.h','fs/ext4/inode.c','fs/nfs/pnfs.h','drivers/watchdog/watchdog_core.c','include/linux/kref.h','include/linux/memremap.h','include/linux/module.h','include/linux/idr.h','include/linux/kallsyms.h','mm/memcontrol.c','mm/vmpressure.c','block/blk-core.c','include/linux/blkdev.h','include/linux/blk_types.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
