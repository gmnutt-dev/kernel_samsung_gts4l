#!/usr/bin/env python3
"""R45k: reconcile reviewed driver fixes and build paths."""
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
assert len(before)==742
rules=r"""arch/mips/kernel/elf.c	ours	af64f8cd3182c9a708f40a86b965551d56ad78d25926cf7af97e0e97ee091382	a1cf008c95931d5a0a58cc52702ddc5f0440279c8396f7020765bfc539b34480	Already implements ELF class and flags refactor.
arch/mips/kernel/process.c	ours	fc7a8c21f453dbd15a8611a707db1d4679d4b2943bda0325d7e0c1d2c08f898a	76ee9c24059c4e1445ecc89726b985ac4af39256e7e37f4a61f0835319d2798e	Preserve branch-delay emulation reset alongside new math and DSP reset.
arch/mips/kvm/tlb.c	kvm-pfn	3b2573929dd137bcf3f7e588c9fbbe0f430a0776c80abbba02021c65cfc08756	5dbf78e4f9ce9e94f42837ac8c790da29c5bea1cde852f884a60a6ecb68da933	Update PFN type without dropping other local variables.
arch/x86/kernel/cpu/perf_event.h	concat	af5cbdf09dfa3e0be40e8a7a7b0200be7cc7ffd77238aefbf54f1b1e8c6c95c9	3acbf08df75dc6fd6cdd0cb047401fb771c1202b96aa99961c21f69392d4ca38	Independent PMU declarations.
drivers/android/binder.c	ours	e261229fa1e6272f3ccff89ea6aaaad5110ba81d1d0a381b06eb75d3fc4fd711	a835938d38eb5766b3757bb46c276458bb3790cbbe4eb72a3e03c7135509170d	Correct cookie size already present; retain inner process lock and matching unlock.
drivers/base/firmware_class.c	ours	e237f95121d35cd60b3db472a5149acc4b4cd1fe642e84afc87516accf6b09d1	370a15ec7662eb82950ae6ef24f1eed8623749b50963214a05803a562b32b135	Preserve corrected error cleanup using newer fw_desc interface.
drivers/dma/acpi-dma.c	ours	560cfa096b67c0197322b0979663833c0379d8cf44633f0d52b4187975dbf61d	695f4ba9c657bbf4cbd6bd7388e00ca7c9896e7044570aea9cd64416f2d43710	64-bit MMIO fix present; preserve Linux IRQ translation.
drivers/gpu/drm/i915/i915_drv.c	theirs	8cb9f9602c8616f4ca48c29aa0e601c52875cc1ee04dbe60f4c37d37d98fe2a0	03ce0289eab1ec0a94c8e59377120a906340bcec2c7364d0d9afb07b74af6ed8	Integrate Kaby Lake condition while keeping QEMU matching.
drivers/gpu/drm/omapdrm/Makefile	omap	4f54ea7ffa621cdf3e4ac801d2d2f13b43ba063011b11962254bf57575583346	27726f6255512c6e02b4cff68ceed64b0b9155eafea58e0c612e536d8eac4cac	Build new DSS and displays while preserving source-tree include path.
drivers/misc/cxl/file.c	ours	b19f0f6a4434e9fc9350758143bb32591c745efae426136806386c8fb4b53412	a2c08216131bfe0fb0e04aaf5aed8a2b40365f61688eb84dd6975c62af56c83e	Correct PID acquisition already present; retain context-use accounting.
drivers/mmc/host/pxamci.c	ours	bc7638f4450ca79e3e1b259cb3de7ccc6142350bb0c9360ce061c8d4b4248792	8b35f262b66939df32420cc0c9c3fbc7666fad60ae0afbcf88f4b84b05299261	Correct caps2 read-only flag already present.
drivers/mmc/host/sdhci-pci-core.c	ours	6bd63feb5967461d755d07328cd2022dd5ecdace711fddd6fae0a4c076b50ccd	b2391ab1882f67762e4fc5126b83cf959a25de79c4f5315dcad711857ca6cb84	Retain additional BXTM PCI ID alongside upstream IDs.
drivers/net/hyperv/netvsc_drv.c	theirs	cf8a11d4ddf2867d176545813c3f860e40ea48ac6959a4df394d03913b0e9972	df6f71f10d3fbcdbec642db9620fab69b35ec17c01f781822a4e2d3335051846	Add missing channel fallback to existing hash-based queue selection.
drivers/net/usb/usbnet.c	ours	75f0c5ff46d51672e76c90f1e2fffb3b5ff3a580d3273a35a9efd71383831b81	143cf85957b29ce0a3ab4b075860eca12b0b8832a3a7cd54cadd3548df83ffc8	Protocol override guard already present.
drivers/net/wireless/ath/ath10k/pci.c	ours	47e9ab0e055d062cec3afb5390d32ed57e450c39727dc4ce07adce0b1cdedf77	6b23aefd714f3be4c9bf425401c52a44134be65dabd33909924a5e86e128214f	Force wake already unconditional; preserve device removal check.
drivers/net/wireless/ath/ath9k/htc_hst.c	ours	6cba2c465bbc53d2277adf4a69e874f83090b5c89fffa64ff99a7f2a87864763	ec6d6bedaef2f1c8ad1dab9c4d65219602343b4c94c7111f453ddae73b1cd266	Endpoint bounds fix present; retain error label.
drivers/net/wireless/ath/wil6210/pcie_bus.c	ours	8fa8381386169b9a52b0c3ef5c7e9bc950645b060dc6a2237d2a2467f5761122	4f942b3fc94d7f503f83622b016779d19a7128a9dcaf7f23135b0260780bd7cc	Preserve newer copyright year.
drivers/net/wireless/broadcom/brcm80211/brcmfmac/Makefile	brcm	31864432d5863428d8d4940cdc676e9364d860478a09e2d9ebd8898cc7d7adcd	a2fd923bccf8a17d2bea58cb9e2b81c8439f16b74641f8899fc876662e60de98	Update relocated directory while preserving srctree prefix.
drivers/net/wireless/broadcom/brcm80211/brcmsmac/Makefile	brcm	9d41fb0f62f2297490acf1df3db83b2bb1980aa353ad0f2a4e5aa4f95047bc55	57709025d2001ce08d1fd798b45483b79d485ba52be4b56114acc8b702a2b4a4	Update relocated directory while preserving srctree prefix.
drivers/net/wireless/broadcom/brcm80211/brcmutil/Makefile	brcm	d077e57b8b54b55154558a4f128d2f95b4f2423566fd1addfde8339499e8b9d7	837880070f6f0a9bffa8fadae919470b37950b0c33de091e938f6cb7d3e7b505	Update relocated directory while preserving srctree prefix.
drivers/scsi/ufs/ufshcd-pltfrm.c	spelling	f87fbcce3ebff23bfc6ca91405568609e2b747fb5ec75b5236d058da31cac834	077eade18692e74b091d3dadac47d9344451447b2fd5dad4b875ba138e06b606	Correct message; preserve vendor deallocation before runtime PM is enabled.
drivers/staging/android/ion/Makefile	concat	a6901a3986063a1c9ef6d17ee4adce0c5c2b78b550ca2295d2b31fe3077debf0	bab84995571f5a143138ca30153b3723c3c30c9cea76f9aa2a051f838caf194d	Build HiSilicon independently of MSM and secure heap.
fs/btrfs/Makefile	btrfs	c8455a94c342510b1a6eef0d9455f582f7b13f7a5685809527ea01fe7fc4d059	414e3a6b73dec34ac8cc5500d77bd6aa903db30e1e91c758ad9ef53eae32aff5	Add free-space tree while retaining tree checker.
fs/cifs/inode.c	ours	7d65b72d64f1f734da391c83c6703ef43f9d3b2f0c9b63a007b82eeb18deb0d1	71269fb7f1a6cf6a659a6c29b65bfd9c1133b05867a838f98055e6e00c7ef8fd	Stale unique-ID detection already present plus forced revalidation.
fs/efivarfs/super.c	ours	60aa7945d3243f66f4397a06a060eb22214818258645e77b6c87d8ea6bd91620	e54b104c52fd30ef9fe60ce7cc32e4a80e2f395839237d2a7f91bf5f0070596b	Removability flag already present; retain name sanitization.
fs/f2fs/inline.c	ours	6b373d4e805432331e8bdfbbcea64578b458162c82d8f6ce9cf71e324b8c3d3e	f460a12550122776c230b2621fa2fb93783b74402682640f6d9bfb0b32e9bf71	Inline-data guard already present; retain filesystem-specific cache-page helper."""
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
    elif kind=='kvm-pfn':
        v=o.replace(b'pfn_t pfn0',b'kvm_pfn_t pfn0')
        assert v!=o
    elif kind=='omap':
        v=t.replace(b'-Iinclude/drm',b'-I $(srctree)/include/drm')
        assert v!=t
    elif kind=='brcm':
        v=o.replace(b'drivers/net/wireless/brcm80211/',b'drivers/net/wireless/broadcom/brcm80211/')
        assert v!=o
    elif kind=='spelling':
        v=o.replace(b'Intialization',b'Initialization')
        assert v!=o
    elif kind=='btrfs':
        v=o.replace(b'tree-checker.o',b'tree-checker.o free-space-tree.o')
        assert v!=o
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==26
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45k.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45k_staged_files={len(out)}\nR45k_reviewed_blocks={len(out)}\nR45k_remaining_conflicted_files={len(after)}\nR45k_remaining_text_blocks={remaining_blocks}\n')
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
