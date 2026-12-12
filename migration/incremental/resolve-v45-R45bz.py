#!/usr/bin/env python3
"""R45bz: larger duplicate-first reconciliation and header cleanup."""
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
 'arch/powerpc/kernel/entry_64.S':None,
 'arch/powerpc/kvm/book3s_hv_rmhandlers.S':None,
 'drivers/clk/tegra/clk-tegra30.c':None,
 'drivers/i2c/busses/i2c-rcar.c':{8,9,10},
 'fs/ext4/ext4.h':None,
 'net/core/filter.c':{6},
 'net/ipv4/tcp.c':{3,4,5,6},
 'net/batman-adv/originator.c':{6},
 'tools/lib/bpf/libbpf.c':{6,10},
 'fs/f2fs/dir.c':{6,7},
 'sound/core/timer.c':{6},
 'sound/core/oss/pcm_oss.c':{4},
}
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='drivers/i2c/busses/i2c-rcar.c':return m[3]
        if p=='arch/powerpc/kernel/entry_64.S':return b'\tFLUSH_COUNT_CACHE\n\n'
        if p=='arch/powerpc/kvm/book3s_hv_rmhandlers.S':return m[3].replace(b'\tmtspr\tSPRN_IAMR, r0\n',b'\tmtspr\tSPRN_IAMR, r0\n\tmtspr\tSPRN_PSPB, r0\n')
        return m[1]
    out=pat.sub(resolve,b)
    if p=='drivers/i2c/busses/i2c-rcar.c':
        assert out.count(b'ret = rcar_i2c_clock_calculate(priv, &i2c_t);')==1 and b'rcar_i2c_clock_calculate(priv, bus_speed, dev)' not in out
        assert out.count(b'irq = platform_get_irq(pdev, 0);')==1 and out.count(b'ret = devm_request_irq(dev, irq, rcar_i2c_irq,')==1
    if p=='net/ipv4/tcp.c':
        for a in (b'u64 rate64;',b'put_unaligned(rate64, &info->tcpi_pacing_rate);',b'put_unaligned(rate64, &info->tcpi_max_pacing_rate);',b'put_unaligned(tp->bytes_acked, &info->tcpi_bytes_acked);'):assert out.count(a)==1,a
    if p=='net/core/filter.c':assert b'inet_proto_csum_replace_by_diff(ptr, skb, to, is_pseudo);' in out
    if p=='tools/lib/bpf/libbpf.c':assert out.count(b'bpf_program__reloc_text(struct bpf_program *prog, struct bpf_object *obj,')==1
    if p=='net/batman-adv/originator.c':assert b'\tbatadv_hardif_free_ref(neigh_node->if_incoming);\n\n\tkfree_rcu(neigh_node, rcu);' in out
    if p=='fs/f2fs/dir.c':assert b'err = f2fs_fill_dentries(ctx, &d,' in out
    if p=='arch/powerpc/kernel/entry_64.S':
        assert out.count(b'\tFLUSH_COUNT_CACHE\n')==1 and b'THREAD_BESCR(r3)' not in out
    if p=='arch/powerpc/kvm/book3s_hv_rmhandlers.S':
        for reg in (b'CIABR',b'DAWRX',b'PSPB'):
            assert out.count(b'\tmtspr\tSPRN_'+reg+b', r0\n')==1
    if p=='drivers/clk/tegra/clk-tegra30.c':
        assert b'{ 12000000, 480000000, 960, 12, 2, 12 },' in out and b'.pdiv = 2, .hw_val = 0' in out
    return out

includes={
 'arch/arm/mm/mmu.c':[b'#include <asm/sections.h>\n', b'#include <asm/fixmap.h>\n'],
 'arch/mips/mm/init.c':[b'#include <asm/maar.h>\n'],
 'arch/x86/kernel/smpboot.c':[b'#include <asm/realmode.h>\n'],
 'drivers/gpu/drm/amd/amdgpu/gfx_v8_0.c':[b'#include "gca/gfx_8_0_enum.h"\n'],
 'drivers/gpu/drm/amd/powerplay/hwmgr/cz_hwmgr.c':[b'#include "pp_debug.h"\n'],
 'drivers/gpu/drm/amd/powerplay/hwmgr/fiji_hwmgr.c':[b'#include "atombios.h"\n'],
 'drivers/gpu/drm/amd/powerplay/inc/hwmgr.h':[b'#include "hwmgr_ppt.h"\n'],
 'drivers/gpu/drm/etnaviv/etnaviv_drv.c':[b'#include "etnaviv_gem.h"\n'],
 'drivers/gpu/drm/i915/intel_dsi_panel_vbt.c':[b'#include <video/mipi_display.h>\n'],
 'drivers/iio/gyro/bmg160_core.c':[b'#include <linux/delay.h>\n'],
 'drivers/iommu/s390-iommu.c':[b'#include <linux/pci.h>\n'],
 'drivers/mtd/spi-nor/mtk-quadspi.c':[b'#include <linux/mtd/mtd.h>\n'],
 'drivers/net/ethernet/chelsio/cxgb4/cxgb4_main.c':[b'#include <net/addrconf.h>\n'],
 'drivers/net/ethernet/ibm/ibmvnic.c':[b'#include <linux/seq_file.h>\n'],
 'drivers/net/ethernet/mellanox/mlx5/core/main.c':[b'#include <linux/delay.h>\n'],
 'drivers/net/ethernet/synopsys/dwc_eth_qos.c':[b'#include <linux/types.h>\n', b'#include <linux/delay.h>\n'],
 'drivers/net/ieee802154/adf7242.c':[b'#include <linux/delay.h>\n'],
 'drivers/net/vxlan.c':[b'#include <net/udp_tunnel.h>\n'],
 'drivers/net/wireless/intel/iwlwifi/mvm/ops.c':[b'#include "fw-api-scan.h"\n'],
 'drivers/net/wireless/intel/iwlwifi/pcie/tx.c':[b'#include <net/ip6_checksum.h>\n'],
 'drivers/nvdimm/nd-core.h':[b'#include <linux/libnvdimm.h>\n'],
 'drivers/of/overlay.c':[b'#include <linux/string.h>\n'],
 'drivers/of/unittest.c':[b'#include <linux/of_platform.h>\n'],
 'drivers/staging/emxx_udc/emxx_udc.c':[b'#include <linux/init.h>\n'],
 'drivers/staging/rdma/hfi1/user_sdma.c':[b'#include "sdma.h"\n'],
 'drivers/staging/sm750fb/sm750.c':[b'#include <linux/vmalloc.h>\n', b'#include <linux/pagemap.h>\n'],
 'drivers/staging/wilc1000/linux_wlan.c':[b'#include <linux/delay.h>\n'],
 'drivers/staging/wilc1000/wilc_wfi_netdevice.h':[b'#include <linux/ieee80211.h>\n', b'#include <net/cfg80211.h>\n'],
 'drivers/thermal/of-thermal.c':[b'#include <linux/thermal.h>\n'],
 'drivers/usb/dwc3/ep0.c':[b'#include "debug.h"\n'],
 'fs/ioctl.c':[b'#include "internal.h"\n'],
 'include/linux/fs.h':[b'#include <linux/percpu-rwsem.h>\n'],
 'include/linux/perf_event.h':[b'#include <linux/workqueue.h>\n'],
 'include/linux/qed/qed_if.h':[b'#include <linux/types.h>\n'],
 'include/rdma/ib_addr.h':[b'#include <net/ipv6.h>\n'],
 'kernel/time/ntp.c':[b'#include <linux/math64.h>\n'],
 'kernel/trace/trace.h':[b'#include <linux/trace_seq.h>\n'],
 'net/netfilter/nf_conntrack_netlink.c':[b'#include <net/netfilter/nf_conntrack_seqadj.h>\n'],
 'tools/perf/tests/parse-events.c':[b'#include <api/fs/fs.h>\n'],
 'tools/perf/util/bpf-loader.c':[b'#include "llvm-utils.h"\n'],
 'tools/perf/util/scripting-engines/trace-event-python.c':[b'#include "../machine.h"\n'],
 'tools/perf/util/util.h':[b'#include <termios.h>\n'],
}
clean_paths=sorted(includes)
def clean_transform(p,b):
    for inc in includes[p]:
        assert b.count(inc)==2,(p,inc)
        a,z=b.index(inc),b.rindex(inc)
        assert all(not l.strip() or l.startswith(b'#include ') for l in b[a:z+len(inc)].splitlines()),p
        b=b[:z]+b[z+len(inc):]
        assert b.count(inc)==1
    return b

before=index()
assert len(before)==147
assert b't->bescr = mfspr(SPRN_BESCR);' in pathlib.Path('arch/powerpc/kernel/process.c').read_bytes()
assert b'mtspr(SPRN_BESCR, new_thread->bescr);' in pathlib.Path('arch/powerpc/kernel/process.c').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='abbf4ed0f18bb4e994e8ad75725bd6b0c46d8bb5f29e10ed6218f001b8d2209b','R45bz aggregate source/index/output identity mismatch'
assert len(out)==12 and len(complete)==4 and blocks==21 and len(clean_out)==42
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bz.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==143 and remaining_blocks==691,(len(after),remaining_blocks)
summary=(f'R45bz_staged_files={len(complete)}\nR45bz_partial_files={len(out)-len(complete)}\nR45bz_reviewed_blocks={blocks}\nR45bz_clean_duplicate_files={len(clean_out)}\nR45bz_remaining_conflicted_files={len(after)}\nR45bz_remaining_text_blocks={remaining_blocks}\n')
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
