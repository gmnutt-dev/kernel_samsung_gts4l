#!/usr/bin/env python3
"""R45j: reviewed independent registrations and ABI declarations."""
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
assert len(before)==782
rules=r"""Documentation/devicetree/bindings/arm/omap/omap.txt	concat	c616095be28ba31d23a4f177fdb9af37175f50a93decf85c2334dd274d064a92	e700743cfda313e193d4aff546614f1322b855da3430b0d4f88444f04f946c83
Documentation/devicetree/bindings/ata/sata_rcar.txt	prepend	2d177028d757fca86ecdd0208231a5d982af17eeff96de54edfd55f5caf9a79c	a4ca4b5efd0c320547737e7da46d605d38c0365334b1043d4866c083dc84d603
Documentation/devicetree/bindings/spi/sh-msiof.txt	prepend	f7f2320d3d2f1b5a9012019124c2ec361bd4af8523f912e3402715acb31e9408	2f67f20d40e318cd2d3be1446c32199174eb8c56a484bb87fa248616da24cfd0
arch/Kconfig	concat	27d709dc49276ed334eb81e954c2becaed53e20a0b4df6fbe4929290f6aca197	297543d00506ae11e5a561593fb94486f1b18a8338b7923d50a4e4fb0b4e0c24
arch/arm/boot/dts/Makefile	prepend	91d2683eae3f42da3f10b390294db3c9c654b07f0e9852e8d522e3700e111c0b	13346abf8d409ccc05d2e51068561194dbc23b2c7517642a5cb8f0c26ec439af
arch/arm/configs/multi_v7_defconfig	concat	88fe4c511ba39112caea11a9c1ad537fd884c564976c19a53784853290b26c24	957f258d5b461a931bb50f983e9f3669c4d70b1feeed8a569c605257a209f262
arch/arm/configs/shmobile_defconfig	theirs	77949481127daf9d66402645a290c07d4899fc23229744087dd06599361448f9	b188bad33b0b963441b061310441a1b17cb09d01b2bace8e24572ee3dede1de9
arch/x86/entry/calling.h	concat	d5d70aa25d2325dde73ac90dcde57a3814f1c49b6e20c7dfa4f401308f6b5697	f6ea62ff21debab0b1aa94cf8faa144380805e761869eefb7d803b8d083be714
arch/x86/entry/syscalls/syscall_32.tbl	prepend	127328d60f991fa6a992c6a43e8ab099193a62f34c69ca19f616ffc99237302c	bb7187facd09fd75ba7bdd364c5d86a770b215a50c1c896e35009a0a01058267
arch/x86/entry/syscalls/syscall_64.tbl	prepend	4dbca95fedb3d021b7269178c9bf5c152aaf9e4665e8b9aea180172f317c2bd5	0684cfcd878ade8c2378ab2812a3eb4f8bef5afdd90775181ef6a767d93b8675
arch/x86/kernel/nmi.c	concat	2f8170fa4de746c6a1ee614d98710cc8c503f7479c4fba9e29ed79b0d2b8c311	e305f3234fdc49d486568d22162de79ca35841ce1f8f9f47e1d1338a5aa79f06
arch/x86/kvm/hyperv.c	concat	b46f9b4d82a0257a06997f19843d027c891b4e0b26f50420fff53da9b8e940f3	b3b6867718010f98292f6fd2d310e36f99f4d1e9fefa0e985506c6f91536dab3
drivers/ata/sata_rcar.c	prepend	99c1eed3f5149243067dc13a6b6ea25f2025c042d88e3aba9ac401f625430990	1c824211020251d696beb4dacb7f7605ff99daa957606857b2174f4ccdd35864
drivers/crypto/Kconfig	concat	de8d2cb95ebbd98c5bb9803dcb2ad816fd8f182565bf931de201d266904cbc6d	e57aede271774ea08719525508fe21b6177004001aadf8270b6c17df8f022c48
drivers/crypto/Makefile	concat	ad597aef73f31ef18445cfec690fa5d94f605407ade6dc08c71bab242675ab15	4601cabff84736403c0cd6a0f2dd5c0b7e79f8519dea216619ac8b86a90aae2d
drivers/firmware/efi/Makefile	efi	005dd5ee4efc35a0f87328977a66a57aede2aca33d592bb850dcb5f6521c262f	ba5f41921437a1b9bd222b0b79f4cd8cb927ac508f2c78c666c7d24f706e7867
drivers/firmware/efi/libstub/Makefile	ours	e085f7c871822e35e8b3de25194a00411cc4ebd4385a42cd62712f6a1c4ffa8c	21100b75f5abd7abdb5fbbd53f9d10ce1368bbc961ebc109c3ba8cb52bce6657
drivers/gpu/drm/Kconfig	concat	1d654c0748101a92d5727dbc75c50c7ed087869f0d0c751c186923f76729b579	b2d21102db6b32ceebb82da8a03fb854bc55e3a8a864fe41cc2e5a68adc58fee
drivers/gpu/drm/msm/msm_gem.c	concat	512911ed395f7df18d2295bfb14593d2ccd10a9280a017029e040a84d2f6348a	afe9ab3d8902d57614987237f90da95f25f99027d940f74a978a43962dae8d5c
drivers/hwspinlock/hwspinlock_core.c	ours	bda3177b0e6f4a645387c15eec304ed08e3b7b6a0ea77c433a66ed023f3e0476	d3ecc642b4efb25b37d49421a4ca557eb38e6d3260ed25e4b28b50e24b0c3ed4
drivers/irqchip/Kconfig	concat	27d0ecde6b73634ee804782374b2bf7a7fd0b0e8e86293ffa993c86a55f736d8	46d990093f2d070fc2ab879b8ffd30970027286f93c04a33e411dc67899be3f9
drivers/irqchip/Makefile	concat	abcfb7a76c167a648ff8741784814ecde6eeba0d6bbeca616c1dbcce6f28a787	855f393370a82ab425edd42b3e7cbf5eb73f91bfebda5a856c273e44fcbd63ee
drivers/md/Makefile	ours	74eb15ee2bd0f981d540c15db8bdd26a3d666f539ff15248191894d7d529e01a	45fd9d252f757f3e9735e8aa1c9200e332bbd6fd5284008c0c87cc0207509bf1
drivers/net/ethernet/mellanox/mlx5/core/Kconfig	concat	ab95f88c2405ebea4cfe1015e80c22bdb765e7975d8f29e8fd825ac819c0f025	812b5f26b3642b5c1f6e0540eec577c7b7b898c4e922b78ca4403448ebe1c650
drivers/nfc/Makefile	concat	1b804107addc069cc53b43f44705e6522dbdaeaf38aca568dc2bfeb0e0d5d506	11dd2a96633cf157f2deaaed96e246b91cf978d7a4d5f78a8d8bb600ed1f6497
drivers/scsi/scsi_devinfo.c	theirs	f94851819f7a84d36cb1d16f08c78f19636918ade936e1d160cd9547e5fdb5be	5dcdcb0bcb14656134fb007e3b365e6f885ba562cc547ec0f120af0227d46ece
drivers/soc/Makefile	concat	715da4784782b7eb59b7dd2f4462d24d0a5e1e3673a09ea06afd975439c35de6	5e5dd426d1e529126f558179f2fc0e2ae948442fef77749daa0c386f826485aa
drivers/staging/android/ion/Kconfig	concat	5f766d0eb154ede4c35ffe02b1576b032bb73685b47f4a8614a3f413cb5b7306	6227cb6704016a73a999ec281ff15eae4a2c9a1fe3d7482a0e3cf4ee9c2c3e02
drivers/watchdog/Makefile	concat	7ef1380eedb21923719c1296fcf7d52e5765dc35fd5aea3d25e4c7cd236f438e	a3a40cbd72e85b33cab81b375a45ae0270b24439c0597bc4de71cf2f03d5de38
fs/Kconfig	concat	22d3d52eabcb66eb3c15ba7234b49e42ef460847b0938eab408f061bf4904397	dc69c93cad3158bb2479494d6a74b99d08f6804220025993b5e16f4e078b679e
fs/coredump.c	concat	48faf042301de7f8e4ad5d60aa633708723cd2223ee04b8a22b1815bee34c830	c113f2d0aef196a158f282b5b401ad4330b7ef4673929b9761704b4907ebfea7
fs/fuse/fuse_i.h	concat	b95f640fd0a8ba2ccf3763b64b32a275bc7628e1e23f451e393563677f4e192e	5f1d7958d6b39f8ce020e7f372125d443e0f828964ec7c2d59bbaa422a88e5dd
fs/internal.h	concat	5c52005cdc6e28eaa7050fa155be2ae31b921f9272f221fdd30ed615034282e2	d86a033bfd47f07fdb16fe1238f7aaa206bbc1eb93b14400f0e1263955c8e4b9
include/drm/drm_cache.h	ours	532e79b06c74a6c18f415ccee6bdb04e1f571f79d944c34916307ce24e923b86	cf132ccb3dda256fa4f4c02e687b84f1859d26e503c289049536bc752ad310fd
include/net/netns/ipv4.h	concat	1949c2cb403edf4717385329ee528e348eb80f75d2fd02f9bdbe4d2d461ba6c2	7aa3ec5f7e02f426b3a7ad4fad36ce1ba01052068e2f83b76a3d8c44cfee3141
include/uapi/linux/eventpoll.h	ours	eb8894b4bec9f16f0398c68d940a03cfa78c9657dc36ee0672615a8e025ce735	7be0b1556ffd08cd0c967c0060f9fe36329d6514460b5b752aac46e7aac5a417
include/uapi/linux/fuse.h	prepend	a2bf89911c5da46e55107d04fe39a87f3c3f43db80aa0be28322f22158a09d2f	9138dfa86bdcf3d4d2af4c8d89bea5998d18a1fd10ebc663e46b9e3778bafcbf
kernel/sched/cputime.c	concat	7dfad04811031dac290199caa3f254cc46eca51fbe336066b071899786b05495	057ba28d2f2445b878236f8ddc3f5f97f35742dbfff7cfe9acbfecfd0fb0f829
net/Kconfig	concat	2366956f13c957bab8aa9c64d76e42f50e67dce6841771cb34c15cf851ca98b9	d126ac64b6aadc00863719336deaaaf65177d744596119222ee40db7fe2fe64d
net/ipv4/sysctl_net_ipv4.c	concat	bfd3c41a91ec2e729eaf1f8e3bd2248249f27a8f06c139b47f287b0fc7e218c1	c31fcf6e6686bdea3e3ec4c90e17b1ecc55343d1a18218949e220287331731ee"""
out={}
records=[]
for line in rules.splitlines():
    path,kind,expected,result=line.split('\t')
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==1,path
    m=ms[0]
    o,a,t=m.groups()
    assert hashlib.sha256(b'\0'.join(m.groups())).hexdigest()==expected,path
    if kind in ('concat','prepend'):
        assert not a,path
        v=o+t if kind=='concat' else t+o
    elif kind=='ours':v=o
    elif kind=='theirs':v=t
    elif kind=='efi':
        v=o.replace(b'obj-$(CONFIG_ARM64)',b'obj-$(CONFIG_ARM)\t\t\t+= $(arm-obj-y)\nobj-$(CONFIG_ARM64)')
        assert v!=o
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,} |\|{7,} |>{7,} )',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result))
assert len(out)==40
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45j.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45j_staged_files={len(out)}\nR45j_reviewed_blocks={len(out)}\nR45j_remaining_conflicted_files={len(after)}\nR45j_remaining_text_blocks={remaining_blocks}\n')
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
