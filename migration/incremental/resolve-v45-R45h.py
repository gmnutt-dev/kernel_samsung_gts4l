#!/usr/bin/env python3
"""R45h: reconcile reviewed independent headers and relocated declarations."""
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
assert len(before)==803
# All twelve transformations tested locally against the R45g artifact.
rules=r"""include/linux/cgroup.h	6f17adcecce98a2f9fbce13aea7c4bbb850bae7c4b9697da1c206652c4915ab8	0a204abd8d0b20e4c9185af24b40a61d89866eb8ddcaab87615ae787498895b8	ae4ca15901200a266c067c7b6d63c60fdef3be750ce0530b226faaf821aaf1ef:ours,f8bbb5de913733d094ad682de9d2f9f27416719a2396d1b9eb7a4be5171c8929:ours	Preserve existing ancestry helper, cgroup namespaces, freezer and BPF; socket-cgroup helpers already present at relocated location with newer clone support and two-bit flag mask.
include/linux/cgroup_subsys.h	73d9c436ac2b493d90ea5629701058218ec6382b433ae59bbdc60a84b0c753ca	dcc7f106b24e240acfe7edb54be5bd4d60ea87b302d2889d271018a69496bd36	b32d147af87ffdbc5cd868b762e7e59cbdc4c6b597a131273d3934aac908a942:ours	Obsolete CANFORK_END already absent; keep RDMA subsystem.
include/linux/kasan.h	0e618abf97c525c95739c7234828d96369842a0cc0fb2d2e25b4194bf6c1acaf	cb64c78fad0e8e34968aa1ff8cdfba444300dcb63c431cf9b819848b6786676d	c5279de7d037e6c68bbd367ede32a2a2ec86c7960214ed8de85a2fd5fe1b733f:ours,8f55a6a965aba05132f16fe86ec2d84ededb01b5a8ffd7c0409bd1378f2d25d5:ours	Already includes upstream stack unpoison declarations and stubs; preserve newer stack watermark helpers.
include/linux/mmzone.h	40482218cb93d15357aebed62a6fa72bb7bd57aa3328b09e08beae7ce98391d4	f4aa4e5de197b8552ac27d8e03529c36848f8f1a2627308f7222317ca1421b93	6d4c78dac1185f616031a1b88e92f19f6c7287817e4cb872af8662ff6d115d62:ours	Upstream totalreserve_pages already present; preserve vendor CMA allocation flag.
include/linux/namei.h	59753c6049eaabc5d8e7be6ec18329820ae42c4744af97b0d2fcaa5627f089ae	77eed109ace2491f3ef3189a3f921434730e31fd4bebd3082a117553a9d51f02	b335112934afb3a076d40c354d27baf9da1b25268a1e08919aef2b2a7d767941:concat	Preserve vendor lookup_one_len2 and add independent unlocked lookup declaration.
include/linux/netdevice.h	cb1ecee63e0a540379c3b8fe908ce8d2acfd3f96fc4e8bc84fdedb6702c56d37	0965f6e72138dbc2448a9f936f3d8aabd674890f349bc0eae86648d3644f07c4	7576f09603c4ca8b36271edad5e941e77d0bca23dfd0fb611341f97cf4467379:concat,5de1899be9bf9fd415a2d3c1d4f30f50b425fd90ca0968d29205839a1f751f68:theirs	Independent notifier constants; retain identical checksum handling and add upstream protocol helper.
include/linux/perf/arm_pmu.h	13a96dcc75e3e6fbde21424144ea09303153ae92ee6742029a2ea960b925b3c9	b0b3691179aed832cee672f0560da474f3a5745743865550072a92c842c4d832	2926d4bac11f87239fe8075d223631ae9175067aa418fb780b8c668b766c558f:ours	Obsolete armpmu_register declaration already absent; preserve vendor event maps.
include/linux/platform_data/asoc-s3c.h	1b7bb654083e45432bfe4245728c4329e1b3cf07041e83d00e2dfd293ff35a79	a554fdbf9c6c9ad7761edc338bec8dd3272e17762798aee76492894d9273d47a	154897b77fbe20cb9698db32de86963e414aadc46b4d45efb75f1967886032ba:theirs	Upstream adds DMA filter while retaining all four platform data members.
include/linux/sched_clock.h	d8c24c449205f8dad3c469c96545c05f2bbc41c87457663f7c8cd2c3ef0f8232	d0f3214e4b460cc411befb7252c5e695143f39a27eab4cf389ef0213ab940622	88a36ab82e219c803341c05cef0b7b76b2839fc0024efc9b1d74204f20562423:sched	Consolidate CONFIG_GENERIC_SCHED_CLOCK branch; retain vendor suspend/resume and new upstream register stub.
include/linux/spi/spi.h	c86c0f5d32cfd0e8540783a4b71be8c6f0e2344bd530c2dac51f1bdacc3c1682	0ce538e9de757d341293da314bb709b6356a5dcfd76329d7bb273fca96c96a65	f5d7e1de6f6c32e52e4a2a2a31fe365449dc9f88e40524ad5dcc130c45cdbb17:concat	Independent transfer limit callback with newer SPI slave/devres fields.
include/linux/tty.h	6d6bc6bd466c24a227f8504aea1b8bcb3575e32d99e7e30cac078065b243122d	a74f4c44f68f1254e6d99fb79552922f1486496ea92c732243fed1a36994f91d	908eb705b0d9ab32a00cafdf0f697ab1ab2f6c583d3bbe1f18a0f6ee1d11f902:tty	Keep vendor paranoia-check declaration, add driver-name helper, avoid duplicate tty_name declaration.
include/linux/usb.h	86b4ddc49facf9211f4c704b72dff7d22d0d9681abe123bd0b92324e1f45c4eb	7376ee6b8be81fad17cc2f8237d904f9bbb1b7f5d58495ede3ff226d1c6f045e	204e3bcd4a68d90dd66cf358d3209d11c683304970c71a1c8497c77e28d0ac92:ours,3f55d5561d0e04f7add2d68be96b1c882d1264a1ea84bda1eeb73a74027915dc:ours	Vendor already implements separate USB3 U1/U2 flags; retain legacy combined flag pending USB driver review."""
out={}
records=[]
blocks=0
for line in rules.splitlines():
    path,expected,result,raw,reason=line.split('\t',4)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    assert digest(b)==expected,(path,digest(b))
    choices=[tuple(x.split(':',1)) for x in raw.split(',')]
    ms=list(pat.finditer(b))
    assert len(ms)==len(choices),path
    for m,(h,k) in reversed(list(zip(ms,choices))):
        o,a,t=m.groups()
        assert hashlib.sha256(b'\0'.join(m.groups())).hexdigest()==h,path
        if k=='ours':v=o
        elif k=='theirs':v=t
        elif k=='concat':
            assert not a and o and t
            v=o+t
        elif k=='sched':
            assert o.startswith(b'extern int sched_clock_suspend(void);\nextern void sched_clock_resume(void);\n')
            v=o.split(b'#else\n')[0]
        elif k=='tty':
            v=o+b'extern const char *tty_driver_name(const struct tty_struct *tty);\n'
        else:raise ValueError(k)
        b=b[:m.start()]+v+b[m.end():]
    if path=='include/linux/sched_clock.h':
        a=b'#else\nstatic inline void sched_clock_postinit(void) { }\n'
        assert b.count(a)==1
        b=b.replace(a,b'#else\nstatic inline int sched_clock_suspend(void) { return 0; }\nstatic inline void sched_clock_resume(void) { }\nstatic inline void sched_clock_postinit(void) { }\n')
    assert not re.search(rb'(?m)^(?:<{7,} |\|{7,} |>{7,} )',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    records.append((path,expected,result,len(choices),reason))
    blocks+=len(choices)
assert len(out)==12 and blocks==16
# Validate all resulting hashes before writing any resolved files.
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45h.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','normalized_input_sha256','output_sha256','reviewed_blocks','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45h_staged_files={len(out)}\nR45h_reviewed_blocks={blocks}\nR45h_remaining_conflicted_files={len(after)}\nR45h_remaining_text_blocks={remaining_blocks}\n')
with (report/'result.txt').open('a') as f:f.write(summary)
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
