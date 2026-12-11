#!/usr/bin/env python3
"""R45n: reconcile reviewed driver fixes and build paths."""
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
assert len(before)==649
rules=r"""arch/xtensa/Kconfig	drop-dma-attrs	4c278157a9c5cfb41c2b634ef1a056963e4566425ac239abda3a02fcae14aecc	9b0425ebb31849ea9621e9d8c3a3dcaf02fa7162c6ec7b6149c2031dfbabbc1a	Remove obsolete DMA attribute select while retaining exit-thread support.
drivers/mtd/nand/sharpsl.c	ours	bc0700ed838c75ff81860668f4e5fb3ace4c456f6c8787fee52e15c21b7bf92b	74bc6a552cd7734cae87184b1d4461bd475a0a704620822062575b0d2e89d8dc	Preserve newer NAND cleanup for failed registration, distinct from removal.
drivers/mtd/nand/plat_nand.c	ours	db6c8b14212f4679b17c17fb8fdc1bb23b64dfa7b30bcc5563b7a3d4aa6d074f	b268a95a297bc1a860f6b24c86af6899a47f2870d2e24e474f4ac11c3079a6aa	Preserve newer NAND cleanup for failed registration, distinct from removal.
net/ipv6/route.c	concat	949a0eb7eb55ade3f59c0e05d06fec07cddfc74d489625bd518fabc9ec1a3bab	249da4732bae5ae11654989a7a3d4e039d8a8d7b7f0253717e71923b42b2624d	Add independent expiration attribute alongside UID and table policies.
drivers/usb/musb/musb_core.h	concat	6abcf805b9619b141c75a316d8e89fe3930a8a878541119b952b1eb17e2c1470	2df70952c300e569cce7e7c60a55a7bfa735990a6a1a4fe93fb0e1d8b150c885	Add independent PHY callback alongside vendor endpoint IRQ callback.
drivers/iio/accel/kxcjk-1013.c	iio	078a45d718c83cd92b7a0658048b3fed106bab53acad7eaab3531e97a2fb6f79	6d043ef33bd40182503e0bd0e342afa17713b8329d10769a3fe5130410b3cd17	Avoid duplicate unregister; retain buffer cleanup.
arch/s390/kvm/kvm-s390.c	concat	5925817c019a1b649d9616c2e0f3224818a0322b5bed5f4a38daaa6d89fc8bff	7659de2794fcf2cde65576f0ae72dccce7478d393fd0fce760ccb146f121b57e	Add independent runtime instrumentation capability alongside BPB.
drivers/usb/dwc3/trace.h	trace	68a10cc3dbe53b783999fd47330e9b3cf9d83b958c9e1e1108c9f3ce3e2cb228	1d63554f46d2aebcc1089800fa37bfe53e66ea821a79f07d9b2f4a6337843f33	Keep pointer masking and match three newly merged format arguments.
drivers/usb/dwc3/core.c	trace	b3b26a9c57809c32d0ef9b14db3aaa2f6ce5726c7770dbf8cc8cd139bf1d880c	85ef9174ee06ff807cb381f7d133a58198c9a2131caab4710d890f587e666896	Use upstream trace interface while preserving pointer masking.
drivers/usb/dwc3/Makefile	dwc3	ee334b367d2acc5a10d26496c9b0d06c8ec9232db6453eb363729348f24a8283	d1f0eb70e5a310ce88b2ee00ea3b5f0af4906f0e2e41ae9ac972e2d6b1e6ccdb	Preserve Qualcomm glue and DBM; add upstream simple OF glue.
drivers/mmc/host/dw_mmc-pltfm.c	ours	8bb6aceee90fd11785ac39cc05c96dd4e17d4e5ba31c10c12a72b288eecfd34f	e69dad0812346294102a5200b5fec61a63760905518b512382ad96c310ac8e48	Physical register assignment already occurs after mapping.
drivers/net/wireless/ti/wl18xx/main.c	ti	e5e4e59a6c59177b55d2abd631dffc7f53cdf21f77db45303a041e1bc8914acf	ca8d026a374893a4b23996d3a94029c61321a56847ef29623492ed77a2268907	Add firmware logger event alongside RX BA window change.
drivers/net/wireless/ti/wlcore/spi.c	ours	881d0d4ac6f42af8451a9dec847d106189589f0b78f36ac8432a4d7430931ee8	fe51b76db917ae9aac4382ecc9a98f92244b6dbbc1bcbfe3dd22583b896233d5	Correct chunk count already defined directly above conflict.
drivers/gpu/drm/msm/dsi/dsi_manager.c	dsi	fd542237a29b229ba4e7b1d5590a192a1f19fc339bbef894615e97d95deb9431	242b7379cb12cf50b95d02f5a275d835f9d2b3ede7e08a01976ac8d463a280d1	Retain 64-bit IOVA width and rename parameter to match merged body.
drivers/mfd/vexpress-sysreg.c	vexpress	38b391ea470f48fd896c652cbdc148f2e1c0837efe6d3325950bebf34f24a92e	5ed92616975d80fecccea18db20bfc6b0cae05cda38ef7d7e4c3b0456b251b89	Adopt gpio_chip member layout while retaining registration error handling.
drivers/net/bonding/bond_main.c	theirs	d51d70c8591b3d18e2083fbb9fff993f7232a75072d4505035d6bc01f341f679	06d65310d0f128907d908a08e3ae7f6459dab98adbe6e1394a2ffdbd1f85ab16	Use slave device member in scope rather than undefined slave_dev.
drivers/gpu/drm/amd/amdgpu/amdgpu_vm.c	theirs	545510bb0c9bdd57f16e5cd9c26c5502f3ab69736ba0ac8cf55715e7f2b28c91	8ecc9d037f18c513bef6ae878f4656e1171e9ddf9ca422501059350363838a92	Use merged entry.robj layout and retain drm_free_large matching allocation.
drivers/net/ethernet/marvell/mvneta.c	theirs	6588004ea00523b58c6522877d1f2d1d571a08cc2afe2db5224bf088edb0c000	03fe1a8e964b75449be7e1ab1086951be8f338ae10c2aa695366de4b9a18df01	Release held spinlock after notifier removal before disabling per-CPU interrupts.
fs/block_dev.c	theirs	1aea0049fd8cf1e0c52caa8fa220df66c3afaa56d4216db4e5f0fe80a3b33e32	061543a5e25b21f065b480aa069a508523520c91f69f6e9623bf66b5bda5f8a4	Gate block device DAX flag on upstream configuration.
net/ipv4/ip_output.c	ours	e9ac7c0c5f20def59c94c127fec1bde94f163387b7f4d4ebed45340966a60f6a	48da594d738ce398b484256498915bb71d17793c1adcf7635f2dc86f203aa058	Keep existing no-checksum guard and matching parentheses for newer condition.
include/target/target_core_base.h	target	c2380973570fc2ed96d7552345ada349d9d36621b1750835dfea7dd8a007bc2c	def5cc38e9b927588a49c41333ac2f5f7d627a72da04bf09569cf7b99ad0764b	Combine independent command flag values without duplicate ACK_KREF.
drivers/pinctrl/qcom/pinctrl-msm.c	ours	53d958fe5dd54e14aa93ced12dbba2183111c24d8279de1f939ade738092a215	3cb954b689ffe465b2350bd19f7b55acec177653c2ded1a3b527a008bc90ecd9	Keep vendor global and helper still referenced in this file.
drivers/net/wireless/broadcom/brcm80211/brcmfmac/pcie.c	ours	e5dbb3ca72b29b224848f29a895100825b02b26ae900e3488904c5e31a331ff7	91b14edeb5fe8f4e0e82c20b7db4b00b6eeb68662a2425546f8a1cd4f2097dae	Preserve later negative EIO error on firmware activation failure.
fs/cifs/cifsglob.h	concat	f58dcd860e5a4955c48cca336d4bb7b72c0237fdd4ad54d3238730bd4f160518	5b5cbded21aa7c343ce2bdf2e6018e2c4d0163baddf2cfa450d166429101f446	Preserve reconnect state and integrate independent SMB preauth hash."""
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
    elif kind in ('drop-dma-attrs','iio'):
        assert a and a in o and not t
        v=o.replace(a,b'')
    elif kind=='trace':
        assert b'%p ' in t
        v=t.replace(b'%p ',b'%pK ')
    elif kind=='dwc3':
        assert o==a.rstrip(b'\n')+b' dwc3-msm.o dbm.o\n'
        assert t==b'obj-$(CONFIG_USB_DWC3_OF_SIMPLE)\t+= dwc3-of-simple.o\n'
        v=o+t
    elif kind=='ti':
        v=o.replace(b'RX_BA_WIN_SIZE_CHANGE_EVENT_ID;',b'RX_BA_WIN_SIZE_CHANGE_EVENT_ID |\n\t\tFW_LOGGER_INDICATION;')
    elif kind=='dsi':
        v=o.replace(b'u64 iova',b'u64 dma_base')
    elif kind=='vexpress':
        v=o.replace(b'mmc_gpio_chip->gc.ngpio',b'mmc_gpio_chip->ngpio').replace(b'&mmc_gpio_chip->gc',b'mmc_gpio_chip')
    elif kind=='target':
        assert not a and o.splitlines(keepends=True)[0]==t.splitlines(keepends=True)[0]
        v=t+o.splitlines(keepends=True)[1]
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==24
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45n.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45n_staged_files={len(out)}\nR45n_reviewed_blocks={len(out)}\nR45n_remaining_conflicted_files={len(after)}\nR45n_remaining_text_blocks={remaining_blocks}\n')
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
