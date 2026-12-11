#!/usr/bin/env python3
"""R45m: reconcile reviewed driver fixes and build paths."""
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
assert len(before)==674
rules=r"""Documentation/devicetree/bindings/dma/renesas,rcar-dmac.txt	ours	c45b02a60b9dfe49a9cac0ace19abe0e00120e69cc506028e9b92b922d213240	12985f7478855fad88a59de1a642d04a8ca3cece5ee90726af87505b293b7252	All upstream SoC IDs already included alongside RZ support.
Documentation/devicetree/bindings/pci/pci-rcar-gen2.txt	theirs	9a5e24e5f38621a5260b090e9856b10361647e36b1b032f29fe8bac78b440115	fe77b6efc2a9d8245fea24ad38022085845d960922c948aeb9891bbaaba84782	Add missing R8A7793 binding; retain fallback rules.
MAINTAINERS	maintainer	c11be7934c08055e066b9341cc36ee20cf1bee85e62fba93947227a76fcfd779	1a52374854689d7b51baaee8ef1f8da6af520c60ef9d7c98153c952f11f854e6	Update maintainer and status while preserving newer mailing list.
arch/arm/include/asm/arch_gicv3.h	ours	a1a1858c14a103415399b79178c41100bb7905cf3c177d294c5111947cb46269	8465bfefc234175c9b28b631bbaf3d72901b2d2539414dee6424c5fc33ba32e6	Read via sysreg and dsb already immediately precede conflict.
arch/arm/kernel/smp.c	ours	15ddfc8a4126a61ddbf66498e512a47916178d41c02da3ca65114564a3772e94	94c7ed3435826acb5a8a9ec7ba3de3c33a65685cd22a7cb6cf5eca88b7464f03	IPI send functions already defined elsewhere with newer common routing.
arch/arm/mm/pageattr.c	zero-pages	eae3dcfe14aa855023917b40d440b20a04377851aa8d2c4a0272aabb7e0b87f8	a36fb6a74815f77051b8b24751dcc946ac470edb217f350dfdb9222b5eb5d7aa	Add zero-page early return without removing FORCE_PAGES validation.
drivers/base/power/runtime.c	runtime	3a8d4c450a22d8327252c05f63614d7757c6e6b28d00b580e6908c086f95bb92	a8432aa603d638087e0da7b8310d42a510a4a534b9999228e43dc701f5e70827	Preserve vendor flush and invoke already merged reinitialization helper.
drivers/block/drbd/drbd_main.c	drbd	0172c672e1c8c670aa8882c99404c13216fb38b0718ff88595c70e9b104e8b6d	3bffa33d0390c308f368d074a510ca5daaf4202cfe643879da4cd4e93a15309e	Remove obsolete comment but preserve shrinking iov length on partial send.
drivers/block/floppy.c	ours	dacfd17b4cfbe1c5e8c3a15c6ab6ae33a218218a662f3ae71fa5f2685cc664d1	a8c026c9b63765d191e701f0014158b7ddd97dbfee5b76e22448f3de01f5d86b	Existing helper uses one-argument lock_fdc; keep refactor.
drivers/gpio/gpio-timberdale.c	gpio-data	3a3ea028a946ec48946cb7db727e2e86fe3dbee915226e3e656c73d0edcb2b6c	bc3b520eb329c9771697cd23275e1a73ee4ccf5a1b3b2f500b85a1c9ccf0106d	Match gpiochip_add_data and other accessors while retaining IRQ flags.
drivers/gpio/gpio-vf610.c	gpio-parent	6dc1c94a616eb5cf50351e135964260a50517fc31592bc1e36e206815d1e3e38	f3c8a81f83d0a30fbf64afc30fa9953aafa019605133c97e461fe1813da6c8bc	Use new parent field and preserve device-specific label.
include/linux/mtd/nand.h	ours	928a0037ce5855c1e5382620b02c65f37aa491ee289950380f93b17633a7d404	b9ddd9cb5cc33c6adaa714dbbb668f979f1d8fcf401a7d674d7d81d5f843fbcf	Keep separate t_adl member already present above; preserve t_ald and corrected reserved length.
include/uapi/linux/kvm.h	prepend	8c39816f97ab114ee4ec3f4e98d28d78669f7f2bf17af17ab1a1aa04b8c52f35	de96c3a7101675a6673c35bb218db6ce8b564e6a11333c8d37bd63157d1c94b2	Add independent capability numbers 123 and 124, preserve vendor 152.
kernel/bpf/core.c	ours	dd746ab2ce18d25cbcdd0b9463b0b91a0dadd2e98875438239a0c67c66bee553	162e89dea60af9642c9beb31a6ff2509bdf5d8eab40587e55cb85b4571efc2ee	Registers now initialized in interpreter wrappers; avoid duplicate initialization.
kernel/seccomp.c	ours	6bd67d606aa16d880b73abb41383ef099ebd1a281098ecd68cb746581ebbb3cd	52233249f1f5432d2889644b86fc252fc2a1313bd5b10b8036fa2512b1c0f619	Preserve flags argument and already relocated no_new_privs propagation.
kernel/time/hrtimer.c	ours	44c9633e909e72b535fd4ff77d0fbbc289040095d36cf61601f018bd5bc7154b	5091afd53e3e7b83c21983325456a62e455834629bcedd4e8cae5f1044949c05	u8 state already declared in narrower scope.
lib/string_helpers.c	ours	2c5821a6d199e2118c53d8f1fc3f8f945858fc21ecf11708b27f18b83fb937a0	27dc01355f4ec73e0c93ff1a76314b85d647487362ffa2664ab75c1099a54800	Preserve larger temporary buffer and already merged rounding table.
lib/test_hexdump.c	hexdump	ab13fabca520191ec4039e93833c82b083e87957bd5e53750e358efe5d41ce4c	efed6638ababda92e026e0acb5704422588024ee2fd8a03c05808728eabc59cf	Preserve memcpy and explicitly write separating space as upstream requires.
net/mac80211/key.c	ours	ce307054c57a109c7bd36afcf8bb0ed14978fe004eb6fa07cef976bce1646b4a	309114e6ad6271e78abe05f44f670ed9ab5ba02441fd7d4f24c6ff8216647c72	Preserve newer copyright year.
net/netlink/af_netlink.c	ours	4b4854e7ab027f3419e289dea6f5d3d6e8accdf7ecd032fd838b0eaa0cc5bcaa	6d9485e0375e88c957c9f3181558ee5958d9e073441a28cdc065ef0b621582f3	Vendor removed netlink mmap API; preserve header reset preventing uninitialized reads.
net/socket.c	concat	cea31350729f239c602dd2f459ddbf90eaca7fec65145cf12a848b6ad2a8db6e	b5a67e3dfac57d5940b80a6e6bcc42596a76371116924dd4b9eda02aa06cf233	Keep partial-send termination and upstream voluntary reschedule.
sound/hda/hdac_i915.c	ours	f3a0c95063b15a106b0164676043f9d674d0e969f5402dee0f2f5bcd348a960b	083cac22d3311e59ec1c943fd9cff5c8c5858009cc4ebcfbff7ddd5797874f75	Already logs at info level; preserve global pointer reset.
sound/soc/samsung/pcm.c	theirs	15634bb162c039c0e526afe31c74fb1d00298ec8824d3941d500510005a47e36	6cabff7aec7527a56efbffe100c9a0d748eaf7f0f31e810f2aca419e424e9d84	Initialize filter and obtain platform DMA filter; registration already consumes it.
sound/soc/samsung/spdif.c	spdif	4d3af52fe70105995c4d03a349065a76345a1e23b6c8947052cfd87bbbdf3e51	7847831e738a78c0d08f09a0a7f0e16c8250adaed9d436bd23b71ed230d680c9	Initialize filter and preserve explicit null slave when platform data absent.
tools/perf/Makefile.perf	concat	e62ff919fa093a839162bdbb0370a6c8398fa435f227500b6766d0a5db7e816f	0288196efc15b1cd6a39585a5e0537b93dd186a4453d1eeb416d5cc14900caf1	Preserve both independent build-option descriptions."""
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
    elif kind=='maintainer':
        v=t.replace(b'lm-sensors@lm-sensors.org',b'linux-hwmon@vger.kernel.org')
    elif kind=='zero-pages':
        v=b'\tif (!numpages)\n\t\treturn 0;\n\n'+o
    elif kind=='runtime':
        v=b'\tflush_work(&dev->power.work);\n'+t
    elif kind=='drbd':
        v=t.replace(b', size);',b', iov.iov_len);')
    elif kind=='gpio-data':
        v=o.replace(b'container_of(gpio, struct timbgpio, gpio)',b'gpiochip_get_data(gpio)')
    elif kind=='gpio-parent':
        v=o.replace(b'gc->dev =',b'gc->parent =')
    elif kind=='hexdump':
        v=t.replace(b'strncpy(p, q, amount)',b'memcpy(p, q, amount)')
    elif kind=='spdif':
        v=b'\tfilter = spdif_pdata ? spdif_pdata->dma_filter : NULL;\n'+o
    else:raise ValueError(kind)
    b=b[:m.start()]+v+b[m.end():]
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,kind,expected,result,reason))
assert len(out)==25
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45m.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45m_staged_files={len(out)}\nR45m_reviewed_blocks={len(out)}\nR45m_remaining_conflicted_files={len(after)}\nR45m_remaining_text_blocks={remaining_blocks}\n')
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
