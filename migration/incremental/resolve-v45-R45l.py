#!/usr/bin/env python3
"""R45l: reconcile reviewed driver fixes and build paths."""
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
assert len(before)==716
rules=r"""arch/mips/math-emu/sp_fdp.c	ours	ca7fd2a3c8ac5e31aeae824abfa7ea7de904941bd31c6c7f0d2a3ff8547c7f01	f2e762cf2fd209a663d7435e088ff6a24d172d721a5f69f57391ae668d03be16	Existing fall-through conversion already matches upstream.
drivers/ata/pata_rb532_cf.c	ours	b6e0fc86d31bc743679e99110154ceff76712152a11b9dc18f1459df6452e8db	076bc38595c732e7c0d2373c329d2b0e3abfe0a09fcc0a57947833b80a512fc8	Platform data validation already cleanly merged immediately before conflict.
drivers/clk/clk-xgene.c	ours	163b449aa8047976cc6ae432d17611607ef47914459a97d64a513baaf077239a	98fb4b56a63f90251de4774417ee7e3d97872726d846ccbad7b58a262446d9cf	Correct shifted mask already implemented with correct parentheses.
drivers/gpu/drm/ast/ast_main.c	ours	b1ea82efcb424e358def858ef48e14578f1c84ce0c5bdd38908382d82450bc40	7ccf7a23a669cf801d929dad0fe4759d97a78ede3684fc4cc7a32b64ed61aeb4	Correct 0x40 mask already present in newer cached configuration.
drivers/md/bcache/super.c	ours	5b5e66a7f975d8628e28a74fcf6c74586aed12a60ddbb2fa1541035c54417dba	887a819caabf1e7110802fe1985fe54efe01c07c8064c99f9696cabcbe9c16a1	Retain notifier and mutex cleanup.
drivers/media/platform/xilinx/xilinx-vipp.c	ours	6e91bece749a5ca185f716872cb07e789e68e3fd0a2e784410613f698b2ef63b	8b00bf7d6dd77d1068b78d442f710ec935d5513ab65a712d1d4a0a9a229d2fd2	Retain node put on error in newer loop.
drivers/mmc/host/dw_mmc.c	ours	4291f0a1536a3c0ef479a53fc759c08557a269092be0ae1e5160c8ec4595f3c2	51e150fd229f4ad58c6b007268c0f8ff76ca84673b303dbf198c1298d3bdab13	Preserve zero initialization and corrected DMA address.
drivers/net/usb/cdc_ncm.c	ours	82fdcc71346a5f449fa64e3187e122d9b0bbe720ed1770aae45a9367c7ef2888	d265de71d7a1bc3472ce611ee13a00c6d2c74b33641f562f65e33bed879d35fa	Keep FLAG_ETHER with existing upstream FLAG_LINK_INTR.
drivers/net/wireless/ath/wil6210/interrupt.c	ours	290e5046a87d1cf9dee4b1f8748448a87addc0644dfba91a7e85804efc0504da	c76da6739211c0c7ddf0a2a71ff36538cd0f3c04e2d133540a68c63b515ea487	Retain general platform event notification API.
drivers/net/wireless/ath/wil6210/wmi.c	ours	3c141d8673b554750ecab2dfa40ec758238c76063af6a93fceb3af9da11b2be5	e999e608c83623e673d96b3b6a768fb963fd2b10fa4508a46efb8e7e95697dec	Keep error goto to release lock.
drivers/tty/pty.c	ours	0f0b81196211a1a49ac10ee7924792a2e94109d0f65c580c474d805e27b6fd82	04ed64b16a354c4d7ec485bb249eb8f463115ec2603c5f301808f513fb65bfbe	Preserve newer pts_fs_info lifetime API matching reconciled header.
drivers/tty/serial/sh-sci.c	ours	cbadb4043dfd2f6ebe6a69a86203a9f20a9ba54cc00e9b067c1b96dc0ec55bbd	3a700944ff3115e90ce0af942e551ec13597aba869afacd0e6e5ca25d19ae56b	Obsolete frequency notifier absent; retain autorts.
fs/ext4/crypto_key.c	ours	f825094e3fc97c828638fe3fa0133d1bd5595133fc0767f7e255f3b0c9307ac0	040b54c78e664b9786a595d2c081d4873e947ad49879b66b9ca70688c02ab568	Retain newer derivation helper and key semaphore release.
fs/f2fs/shrinker.c	ours	5fbaee1bc587b6cf4541aec3846678710c7d1b03e563c2f2915eb0b77bc15177	8cd6ff03af377d3ae2f250ba2d549a23106057f163ab35422cd5616317423e1c	Preserve per-extent-type counters with upstream zombie/node accounting.
include/net/addrconf.h	ours	a1eb8f317cfda0553b10594c1a5f7ac18cb1e3019cc75d5cdb3ca78642f7ac69	9429d1f6336c212df59c6da6a25119e31d69b7ff3b97906c19d6bc7332e0dbd3	Upstream match_wildcard declaration already present.
include/net/af_unix.h	ours	e6a22fbc5e3e29040f35138bac0a7a3abec3b50196c9a703abc8ad6892d7ace6	a3a9461ee8f5862a73b90cad151a89d7775ca7ba0f8971b161bcf4911b69a4c4	User accounting declarations already present; preserve destructor.
include/net/inet_ecn.h	ours	7f939d286e06fa9dc567fd67df373c6590fb55f22de96c002e0097aea9695a46	fb551bdb822c3bfbc25ef5a09e2ddc081793e06caaa32637841257ef2e78a14a	Keep explicit checksum type casts and equivalent upstream correction.
ipc/shm.c	ours	ded4549090c605e66d4114fcc2f7fbeebafa712823ed53a1a0e1537f17b69992	3fa7099589debe135515b00c333addac4154d641efff55c53daafe6d5f12a80f	Preserve error propagation and more complete comment.
kernel/time/timer_list.c	ours	46566182f0b6f85e86da5469343de3d5824b514a6284a849ef7842770bcb85d5	ee310b60ea1b914d21bd5f8284e544879d29350a78112b90488459e02e5fb0e6	Correct state format already present; timer stats removed.
lib/dump_stack.c	ours	1f46c4b9d0449d1e8a93d6f74a47a0696734937c369509eb51782b7e0c9de235	c7a63b88de873935d1f736b2cbd11b31cb5ed6f62a5c7371accba2892da6e330	Keep IRQ restore and lock wait improvement.
net/core/Makefile	ours	ad6b48cef59082d20be95ccbb85d7fcacf4c4bb16e14ddf83cda3ff12eea5234	32aadd9bcb47758c05b59c9b7e3090b5e2daff5aa3736bd4cc2c5e2f45799256	Reuseport object already present; preserve XDP.
net/core/sock.c	ours	e1f8596a754061377fc49901a85b5ff7d4bbd0ff5153f022effb0c1aa7aa4a3e	a5bd16f35127f0efb1cf00f17a46797d2276f78a560133118ce4187a6332927a	Preserve newer cgroup allocation and queue initialization.
net/dccp/ipv4.c	ours	dd316bda89bebe956e095853d36a30b958ad6d0b0427ff34a173dc62438be0ad	cb009b66902887e04d8c6ed4f7bc166d105e62d3c90680c28ab583b4e6e26016	Keep socket hold and refcounted tracking.
net/dccp/ipv6.c	ours	dd316bda89bebe956e095853d36a30b958ad6d0b0427ff34a173dc62438be0ad	0bdc8fc7e76db5f31413efd5429e6fea35e178f86f2f14b792bd4792090284cd	Keep socket hold and refcounted tracking.
net/ipv4/ipconfig.c	ours	9550e2782d43fca4a6c46a006473fd10a61818b5afd114d6d595669cf77c55c9	2278953c1f5f6f8786646ac282c07ee91a9213ea203cdba86adfe1b09eadb6c7	Keep newer null guard and upstream debug logging.
net/ipv4/ping.c	ours	a288edcbd90f0e71c1d42e53e6b2901b790ac4c4513afdaa0bfefc94942a2822	f1cd132cfce3f618a86fe93bdc1b54abffa706280c1c16b71f43540410233496	Preserve socket-based API and error cleanup.
net/ipv4/raw.c	ours	109edddaea1dc3601a9f62a632d1a50b24e10c4b2cbe9909eb2faccd522b5044	7d158e9ac4cade134d08a5744c88bb2ec31f4667f4e9b35db86aa6e7f70df037	Preserve socket-based API and error cleanup.
net/ipv6/ip6_output.c	ours	ae59f5ecf28111c4321ecd90b8623c314a3353e39a2d51cd314df465fa123e66	031bab38b0706df5818acae056f8788d11f2fbc3713c9ad499fcecdcf016fcb6	Exact upstream checksum guard already present.
net/netfilter/nfnetlink.c	ours	c9f1432b84aad890554d72ba1a72a53e47f3b3c98caf9914c9bf2b7619feef5b	79e7472d3e70253498b85528812ef00808868d3637ecc3f6b22c154090eb5c91	Exact upstream validation already present.
net/sctp/protocol.c	theirs	6b74e6179fb7f3e85b6a9caff9382b37e8bac0d3cb6f0d0b63a0cfdc5d96cdf7	6fdbdd3ee3ddf95c1c05177e31a5b7f29cc94ad6621c1e037c6800b34bf7c18b	Retain get_order; size cap already present immediately after conflict, avoid duplication.
scripts/ld-version.sh	theirs	6288911b152b99837d6666c337288720f868fb2279049ef91b9800d6679399c4	0eb8c902d3f9bcbd7092bfe75bc83820a677e21bd62b1bd041a97803d4ba898e	Retain escaped parenthesis and parse version suffix.
security/keys/trusted.c	concat	daac7ab51fa5d4cc8131a524ec0f4e51a4ddfb3519d0a424b7afaede47638127	e2f43cf51df646e0b58d3b4bc951dd662cbda91b046f43bd413ea6fd466c74a6	Independent crypto include additions.
tools/testing/selftests/net/Makefile	ours	10ac9dd12f11effac791989cbd8b1965601d1d7cbc4232371a86e2e9cd2bcd43	24ae4019114a3803e81e53ad7477e1fd370579362ac015918e9be0db5d850253	Reuseport test already present; keep CPU test.
fs/utimes.c	inode-lock	fb80f3509ce41559b2d43914e658d9ac63ce2d7e7c822a31a3f2840c2010836b	c66e68243f471880af8432d787974be9bdd4faad1d3805f84a7a3f81ec3bfe3c	Use upstream inode lock helpers while retaining notify_change2.
fs/pstore/inode.c	pstore-lock	a6def1309320d12c1fc8907dd58e7c1055bcc8d9c702726226ac2b14873aedad	f1086b92cf11223aaa5975ae31c49cc1cf70f71d000abb839ce6d6fc0a29eabb	Match inode_unlock on normal path while preserving vfree.
fs/exec.c	inode-unlock	3b03ce1a71f311ffd3df6e35dd9d8a01d1cf44b6d96204adf6b786742b2093c1	9997a50cbcc46663be312ce8c5a4937cb455cef5d32b59553e9f3be34505ff21	Preserve execution permission recheck and match inode_lock.
drivers/video/fbdev/core/fb_defio.c	inode-lock	a6256bb86e9d9ef38d108c5dfffee6cfc6b5e19186962bd8c43ab50ced9c8e5b	95424fae5882e9b1a5f2f81a3aecc84a2f45892a6659bca90fefc1aca28f3276	Retain synchronous flush and update lock wrappers.
drivers/bluetooth/hci_vhci.c	hci	e567579a4c002047adf8bb165258478d0b0eed1fc246ffe96dab14d1b0df855c	e9036846aa6c0eddb8cfa1b3bb3d37857b6fe4ac6d9a6783309c10c92f2912b9	Adopt packet type accessor while preserving queue mutex.
drivers/mmc/core/bus.c	ours	ed06f8ad1e6667aa5dd15563ca92ee3dc72f2ad352704c28b636e21d035f7f37	bcbfb45eabc876ac3b113e9a7ae23cde6cf7000d396cfa0a346bf2dbb9aa85b7	Retain SDIO wakeup; async suspend already present after registration.
drivers/power/Kconfig	power	a75e2988fd91a37837e79c5b6501c9a111941e0e5085d397d908b7d77a55b5f6	8547746844ca7e6352aa5dd24e18372daf4aae401d72f63db8cbeaf01c56243c	Keep supply Kconfig and avoid duplicate reset Kconfig already present outside POWER_SUPPLY.
scripts/Makefile.build	ours	77a29671542b024f20adfc02e15fda885635639b41b68fffcc57cf6720c84bd7	c84e38ad350f4b36e6ca9c7f11a685208a6cbe3850df644af77877c76db7375c	Preserve LTO symbol metadata; updated multi_depend already present below conflict.
net/netfilter/Makefile	theirs	8e45d2d5edb242d47f53514cff01462c4c72f22da2ded86c15d45f597ff7cd9a	4d0204e225d28cc58ae71c6e9988a7f47130ae7381400c7daec009b53b0f0fa4	Register new netdev nft objects."""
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
    elif kind=='inode-lock':
        v=o.replace(b'mutex_lock(&inode->i_mutex)',b'inode_lock(inode)').replace(b'mutex_unlock(&inode->i_mutex)',b'inode_unlock(inode)')
        assert v!=o
    elif kind=='inode-unlock':
        v=o.replace(b'mutex_unlock(&inode->i_mutex)',b'inode_unlock(inode)')
        assert v!=o
    elif kind=='pstore-lock':
        v=o.replace(b'mutex_unlock(&d_inode(root)->i_mutex)',b'inode_unlock(d_inode(root))')
        assert v!=o
    elif kind=='hci':
        v=o.replace(b'bt_cb(skb)->pkt_type',b'hci_skb_pkt_type(skb)')
        assert v!=o
    elif kind=='power':
        v=o.replace(b'source "drivers/power/reset/Kconfig"\n',b'')
        assert v!=o
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==42
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45l.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45l_staged_files={len(out)}\nR45l_reviewed_blocks={len(out)}\nR45l_remaining_conflicted_files={len(after)}\nR45l_remaining_text_blocks={remaining_blocks}\n')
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
