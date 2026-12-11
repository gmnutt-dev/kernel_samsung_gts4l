#!/usr/bin/env python3
"""R45o: reconcile reviewed driver fixes and build paths."""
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
assert len(before)==625
rules=r"""arch/arm/plat-samsung/devs.c	theirs	999ae31258cacc9168895a44c7c231f047de1662793ae2ba16632d22f6028848	79782b5e78d9396a3a91e352bb043c370a9042cc63965aa34ad7393a8207a3cb	Add DMA filter to existing Samsung AC97 platform data.
arch/mips/math-emu/ieee754dp.c	ours	23911730d9b1afd5436337b58a8c014c16cc6570277c7f4ece613ad5d6cf662d	874186e7fd57994e5cce37a6361f619d3906b12ab814c37d4105b7d6ad87d653	Preserve newer NaN payload handling for legacy and 2008 formats.
arch/mips/math-emu/ieee754sp.c	ours	002c876094971771dec0fbbf85a6cbeef632dcb4782a400d67d8fe0134e44d30	204cfd6c48a5b0c5d9c4494ffb028a5334357cd86945c202a00acc3f268f2dc2	Preserve newer NaN payload handling for legacy and 2008 formats.
arch/powerpc/Kconfig	prepend	575054039ee836ddb43f202caecbad94e7f0fddbbf166a07c65720485faee092	9c03460f01707049cb074155d1510f9258c76e6d539233cb0e6e06b9eba7c0c7	Add UBSAN select before separate vendor barrier config.
arch/x86/include/asm/suspend_32.h	ours	a135244bec7fae07e5e6dd37df20fea1c8a74c258c611de776ce2eb8ccf2951b	d7d3d07154464c8d79809b3584ca9e435ddb5d283392cdc3cc00675f6333963a	misc_enable_saved already exists at end of packed structure.
arch/x86/include/asm/suspend_64.h	ours	a135244bec7fae07e5e6dd37df20fea1c8a74c258c611de776ce2eb8ccf2951b	8d1e8336a49e5b9ca2f319282362bc4a77e08a60e49b9099bf9762132c3dee83	misc_enable_saved already exists at end of packed structure.
arch/s390/mm/pgtable.c	ours	67f4ebf7312f0ae5cde5b882fc034b5b35c64253f76ef4e5b6742f74e8d26338	615ea8b0d28a8d495e1538546147e4519178f6808df826dc16d2534670d6acf2	Newer fixed 3-to-4-level upgrade no longer has limit or repeat variables.
crypto/crypto_user.c	ours	a6a3319f674d6060ef3f7024bdcc8fb04353a0ae48fb5775c806b7cdcc7d3423	9656e181160d6a661ed1089a1a00228020dae6b9d4425ba7f561fef88f7ddc08	Semaphore released before netlink_dump_start; avoid second up_read.
drivers/bluetooth/btusb.c	btusb	c0eb425a3be26c59799e4b3c79d49c82f7e6fd106f7c08f93821e12ee3666bfa	20e74b99a64dc9e0c416dc3eb5cb6e6681c49c669fd7b2a6b6a8512db829ce3f	Use local struct member syntax and keep supported 0x0c variant.
drivers/iommu/arm-smmu.c	ours	e64e2c9eaf1aa6255cb3cf93b35990a52a13c40518d9434bb11110e89505ce33	ee8bf678a975dc8ad94c67f6ad26a01711128e0009eac02c6c78b5e8cace3121	Earlier cleanup already releases page table; preserve secure-domain and context reset.
drivers/of/irq.c	theirs	de600106e00ae88b44fa741c6ff29e310091a09c803f4e71b668738adb0210ef	1343e80dbac18f10463067cf6cfa690353cd53ac003ca31807075ee8d4c453e7	Callback checked when descriptor is populated; no redundant match lookup.
drivers/usb/host/xhci.h	concat	8d9f70051bc206a1c567899b3f8117a059338d9438d7432cc114ee41f86eed55	ffc15ddf740d2d4f1cb289abf1d645eb2dc8715ebb94b47c67a3ff9a5c7db138	Add independent quirk bits 21 and 22 while retaining vendor bits 24 and 25.
drivers/misc/cxl/Makefile	theirs	ca6edd1439c9fe3ec9627bc0f36076d85234c77652ef83885056a9fb1b54cd2f	f7a6e725eb03c3f39fba26439412b4cf628d0b03bd511f10572caca98e10e566	Gate Werror on PPC_WERROR while preserving warning detection.
drivers/usb/musb/omap2430.c	concat	e942d6100b31ec5d7f2dff5bfea1d7f2d9acc1d9c7bc4d2008c471053447f52d	5674ebf4d9200039ac1f5c565346da41b509d9936a7f0518f18199869cc7c065	Keep control device put and balance runtime PM get.
drivers/media/dvb-core/dvbdev.c	dvb	868ca8eeedc03c688210ac8fdb718efd8b90aa5c5d990f9f4bcf62918e78f8e6	2eb5838438f4814667d679ed3b14878e953014bd98e3f23da7d7a9dc4f7a3071	Preserve entity cleanup and return ENOMEM from int function.
drivers/net/xen-netfront.c	concat	6f155e2b5249ac4002b2347fbebf3f44504345cb0d779a1f16c4beed31cd58f5	5d5b5430732d5bc4391153548b203448c8169e8d199b3240a1b0fe4263b1392d	Add more_to_do local required by merged ring loop; preserve validation and work_done.
fs/ext4/symlink.c	theirs	84ec38a22699a7e3761395646a67df976f8263a63636737eb9e0ddb4ae7bfad5	97ef1270ff9e80c67900596ccd45b874acdae17e23f787b873c1ea9460bf3746	Match get_link delayed_call signature; remove undefined cookie reference.
fs/f2fs/node.h	ours	4048178371ae3e17caa3c07f49de2a5e8c7b86558acb76226c41937aa81065a1	e961d6897115eb1d584b3b810024fefec806b02257cbb18aec576fd4347ec10d	Equivalent simplified NAT block calculation already uses blocks_per_seg.
fs/nfs/pagelist.c	theirs	f0222b510fae7980a02c290df10334c48fe2f92f545101e52c247b95d2b9ae38	eb15a8d57ac20ad8596172c79ae92e4e4aa1edd1f7b96025fdc15be52b1eb221	Use existing error cleanup label after mirroring setup fails.
include/drm/drm_fixed.h	ours	070c9c84e3ba10d1e72356cdd32ce3cb08460327eaf50df36c4e3455db3b2261	fd2d2a224061806a9b0b1bc938862f58ff3c60ce80a782f0d8dda73910439d6e	Retain corrected zero handling and s64 parameter types.
net/ipv4/ip_gre.c	ours	6a0adfc6112171b31b901b402b85359f1f14143d11a9aadc82162f296791e888	7fe606e859f0b087284a1e33e465d45bdee15138394737c8d3b5e06e11d472df	MTU already configured immediately above, avoid duplicate call.
net/ipv4/tcp_input.c	ours	ae393fd611708730e52f4f9c50d55b4cd02cc8cf96af68ecb27a352a9cc47496	d22f1588e1c6d3df513571a035a34b88efb8e4a41c1b7fe24ee6bc386b84c3ac	Newer minmax helper already uses jiffies_to_usecs fallback.
scripts/Makefile.lib	ours	f3bdb4450378bce5d56362f00c98e03a82c688503c1c041e89a48e656ca9157d	44617c5ea6ab63f10dec03cd6aa5c68cfaf84c45cbb8cdba30f6dfdea6642607	Module -m components already accounted for using newer real-obj variables.
scripts/link-vmlinux.sh	ours	8c2b49681a5062c091f437e66c3fdf659baf63f5eb930a830ea7fb12e8c5c001	d820944bb96a13b3be33e4c9ecee85b93cbbe66a593a0992803444ef2dbec518	UML linker already links pthread and uses newer archive layout.
tools/perf/util/stat.c	ours	7cc50824c79205b239a4ff4a561b43d9fe25cbf54a0e2b1cb671dfb9af9c1e51	f67a855783d91ef27668ce9bd03e7048db101dc0dde0aaf6bece69761d522f12	Reset all three interval statistics instead of only first.
tools/perf/util/symbol.c	symbol	25202762aabb5f4eb7a1f007d63e5426c498940422cd28b11c00a60ff4152894	77a8850cf67f8d2c14cb6da746b66d2697c6f7ce064afb31aee2c04ce18a9da5	Use long_name for build ID while preserving has_build_id guard.
tools/testing/selftests/x86/Makefile	selftest	e2f6c822443a9117beef31f6bcdd943cc8275672dbd599f300d6686da96f5cc4	53b47d24e39af24f8c8aab29e12ae0b560ed7feeef2ff68609a81373de6ad717	ldt_gdt already listed in 32-bit-only tests; retain test_vsyscall."""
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
    elif kind=='prepend':
        assert not a
        v=t+o
    elif kind=='btusb':
        assert o.count(b'ver->')==2
        v=o.replace(b'ver->',b'ver.')
    elif kind=='dvb':
        assert o.count(b'return;')==1
        v=o.replace(b'return;',b'return -ENOMEM;')
    elif kind=='symbol':
        assert o.count(b'dso->name')==1
        v=o.replace(b'dso->name',b'dso->long_name')
    elif kind=='selftest':
        assert o.count(b' ldt_gdt')==1
        v=o.replace(b' ldt_gdt',b'')
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==27
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45o.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45o_staged_files={len(out)}\nR45o_reviewed_blocks={len(out)}\nR45o_remaining_conflicted_files={len(after)}\nR45o_remaining_text_blocks={remaining_blocks}\n')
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
