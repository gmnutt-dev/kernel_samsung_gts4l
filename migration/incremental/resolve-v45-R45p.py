#!/usr/bin/env python3
"""R45p: reconcile reviewed driver fixes and build paths."""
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
before=index()
assert len(before)==598
rules=r"""block/blk-timeout.c	theirs	38929a3d517d94444468c43874828d2023194f8a84e0760bbaf8289040f6c707	deccdf208a17bb087665f40c5d316baf7ece0b0958a72914b06d8645795ff7ac	Match the bool nowait interface in the current blk-core.c candidate.
net/ipv4/tcp_minisocks.c	ours	46bd3dc6aafff1339a6f857ad8d1222656d8cc2d3b8d9159e3591502e9cf7ff4	db9138f7da0454b96503523930e93918d06930253e9017e494b9226392e71607	Vendor tcp_segs_in includes the upstream GSO segment count plus data-segment tracking.
arch/arm/mach-shmobile/platsmp-apmu.c	ours	a424dcee93ea054fe006ae4f84bb98f07adbe4f0fbb0006a4d0e061898154a6e	ba6f65e34bd0b8fa0055872f4ce3d6105a72fd0137e37e0d86dcacccfcd39027	The relocated setup_boot helper already sets shmobile_boot_fn without the obsolete boot argument.
drivers/perf/arm_pmu.c	ours	6dfecaef9136e89e0c90bf25eaa5bdbfbd27201aab13b57968c474532e8cba53	b0cebcfdaf9555a4e146e44ac4e5c271b84e29cfc9f151e5af140e5ac4474e43	cpu_pmu_init already called before probing; avoid a second initialization.
drivers/regulator/core.c	ours	753c70bd078dd734fc1bbb2827774251597907b6b52c4d2860b8ac4f66656136	9ea3b98a4ff3c33d27910ac56bab11619b6b3bc6efb423e3cea3151567964cce	Preserve delayed work modification under mutex and avoid scheduling it twice.
drivers/mmc/host/sdhci-of-at91.c	concat	dac935c4561db4493f57537b714cfd059efa4a0111dbfb0eea8c6349b0ab3a9e	b10a8397fcf7a4dc2f61204be29affc0ba999babc05502a68b0eead93abc2cd9	Preserve BROKEN_HS200 quirk and add PM setup matching cleanup labels and remove path.
drivers/gpu/drm/i2c/adv7511.c	ours	0d5debe2bffc0beb858b5b1d47843941ca2b15246f39f7dad01d1ab9cb70c751	d79258866bddfd9c9eac83ff3271a50deca9a3282adfdf46a50635f202ad5626	Upstream unchanged IRQ callback; retain vendor deferred work and process_hpd condition.
include/linux/mroute.h	ours	5a774c26e714269aacdbc41f3d90320e95aaa9f6d5723b85c74f3af2f5f3b508	bf5418a1fce3b8e665cfa7e386827589101aff2f78416cc27ba34cd75668657d	Preserve vendor portid argument; upstream merely removes extern.
fs/ext4/balloc.c	ours	a068f51275dcc8fb94c2e9ee8269c899b6d4ce73ee6aed58873a9e73c0e32ccd	8815a3149a249bcc23bc5871d0f399d840256a2c2acdddc732a6a0618af986d4	Retain group descriptor checksum guard and corruption detection; upstream removes blank line only.
fs/btrfs/acl.c	acl	fc68d1d6414d3b4df981376ad6b1fb09ccd5f91ffb79543c929c6f4a79e13c50	7b1ef3b0e6602a1c84beb0f84d21d23b37f7fbd02a12db751e4e95768d843621	Retain newer ACL handling and update xattr name to match other callers.
fs/reiserfs/xattr_acl.c	acl	77645481efbfa8f3876423ceb2f985297264b98aa051ae3e37ba6090d823f786	df5374353b8ed48aaa2f38bb8aec2716cb793950a4f48b5c477e97ad59b13872	Retain newer ACL handling and update xattr name to match other callers.
kernel/ptrace.c	ours	fd1241b4d835bd4320a9f35a979a2c97c6dac58d1810716704a2889d651143ea	68f364e918bb2cbe9d600fdceee4a880e2a765add1d1790dd7c401ccc2d34a2d	Preserve credential checks and existing task_still_dumpable helper instead of obsolete local dumpable.
include/sound/soc.h	concat	394cb104e0b9a0e3d6d6e99bebfd881456bb652591e6602fda968029d342ff63	e151af20e5cbd51e18333b4ade8396ad3552da2c7d56aefaf3eedb1e2ba3e095	Independent async_ops and topology fields in snd_soc_dai_link.
net/core/pktgen.c	ours	86bb51e15c7a5f296ac6c4866a6a4af31d96e7457b77239bad54c6942f78da84	abe4ef1f740fd357156e23df5c5eac063878d719027fd0272d943e890f50f9c9	Existing skb allocation null guard; preserve newer headroom calculation.
drivers/hwmon/dell-smm-hwmon.c	ours	afbc64dead2299618fb095b75760f15ebf2807d9c8787fdd6d7baabd5ca15d3e	542c3005aae936a97a708b0e9ccb8b1effcbf1463cb32df9667c274c0ed8f8e7	XPS 8000 already present before conflict; avoid duplicate blacklist entry.
drivers/net/wireless/ath/ath10k/wmi-tlv.c	ours	aaa0e8c1e3750855ec376f72a2fbf4de78be6572ba59696fdc9dbda69a428b48	3dad06f1d6b1e14f60b212056ca8cfae22ae1c6b24d30dc8336a5e27455fa162	Identical peer flags map already defined immediately above conflict.
drivers/mmc/card/block.c	ours	c7aaf9956b576a17c7161e44f7094b5328de9a7e69a3dd8335951d90005a5272	9278101f6ae6ee26dfccb06bdc7977da9553509297294638055905b8d493ffa2	Remove obsolete KERNEL guard while keeping Samsung STLOG and CPRM support.
drivers/mtd/nand/diskonchip.c	nand	681ae39dcf3b2364299d23515c6e1046a103822cd3ac420657ee61527b9eee2f	87e662cbb09066d42d519256495b1a845bad1f2493b59f78abaffaa89ed99f59	Retain nand_cleanup on failed registration; free the actual nand allocation rather than embedded mtd.
drivers/infiniband/core/cma.c	theirs	01dc44e1edfdf4ea0d95148653b446ddf6a5eac335af41f2cf8fd8d490268439	034795403a0f2148c1268da39c90a5e589b7447152cb418e1c9573ce6a884768	Preserve equivalent RoCE conditional and opening brace matching merged else.
arch/arm/mach-qcom/Kconfig	ours	5be7ec36f57d67f66f58d4a8a782bb15393269347139c3570bc02237ca65afeb	3280b6cfb06dd05199380eb217e88805a654e99c887c696f9338daee3e5af7f3	Retain Samsung non-multiplatform ARCH_QCOM declaration in arch/arm/Kconfig; avoid duplicate conflicting platform dependency.
drivers/gpu/drm/amd/amdgpu/Makefile	amdgpu	0c5f046e6c378550cb03cfc02c6d08485bb7a4bc8cf5972bab7f078c68b356ed	c5aaf03f85b550569659b9a22689b1242c97073db1e9d57675b86efa632d1325	Add FULL_AMD_PATH used by merged powerplay include; preserve source-tree-relative include directories.
net/batman-adv/hard-interface.h	ours	9768ea2ed596a87b6a16b4f750b773f9476b33ec79bbc5d7bd9e868bd5d4c646	b3c56b4655365fb280b86257a5995c491106e29f06fa97cedd27d90eaf2c400f	Preserve newer refcount release helper; removed obsolete free_ref_now already absent.
drivers/usb/host/ohci-hcd.c	ours	9851d6b026c3f77edd1535b3b50f7e0dcce40ad2424a4dd6bd4a7fb69d344611	28b6b52a71de8030221cc92cef0917bfd7b2b81b9b454714a50bc75b6204614e	Upstream only changes integer literal to true; preserve vendor default."""
out={}
records=[]
for line in rules.splitlines():
    path,kind,expected,result,reason=line.split('\t',4)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==1,path
    m=ms[0]
    o,a,t=m.groups()
    assert hashlib.sha256(b'\0'.join(m.groups())).hexdigest()==expected,path
    if kind=='ours':v=o
    elif kind=='theirs':v=t
    elif kind=='concat':
        assert not a.strip(),path
        v=o+t
    elif kind=='acl':
        assert o.count(b'POSIX_ACL_XATTR_ACCESS')==1
        v=o.replace(b'POSIX_ACL_XATTR_ACCESS',b'XATTR_NAME_POSIX_ACL_ACCESS')
    elif kind=='nand':
        assert o.count(b'kfree(mtd)')==1
        v=o.replace(b'kfree(mtd)',b'kfree(nand)')
    elif kind=='amdgpu':
        assert o.endswith(b'\t-I $(srctree)/drivers/gpu/drm/amd/scheduler\n')
        v=b'FULL_AMD_PATH=$(src)/..\n\n'+o[:-1]+b' \\\n\t-I $(srctree)/drivers/gpu/drm/amd/powerplay/inc\n'
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==23
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45p.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45p_staged_files={len(out)}\nR45p_reviewed_blocks={len(out)}\nR45p_remaining_conflicted_files={len(after)}\nR45p_remaining_text_blocks={remaining_blocks}\n')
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
