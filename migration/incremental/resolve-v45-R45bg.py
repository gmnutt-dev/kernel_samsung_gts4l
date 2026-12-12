#!/usr/bin/env python3
"""R45bg: reconcile Radeon link selection and Renesas device-tree binding documentation."""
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
def change(b,a,c):
    assert b.count(a)==1,a
    return b.replace(a,c)
def transform(p,b):
    def resolve(m):
        o,base,t=m.groups()
        if p in ('drivers/gpu/drm/radeon/radeon_mode.h','drivers/gpu/drm/radeon/atombios_dp.c','drivers/gpu/drm/radeon/radeon_dp_mst.c'):
            return o
        if p=='Documentation/devicetree/bindings/net/renesas,ravb.txt':
            a=b'      - "renesas,etheravb-r8a7790" for the R8A7790 SoC.\n'
            return change(o,a,a+b''.join(a.replace(b'7790',x) for x in (b'7791',b'7792',b'7793')))
        if p=='Documentation/devicetree/bindings/pci/rcar-pci.txt':
            a=b'\t    "renesas,pcie-r8a7791" for the R8A7791 SoC;\n'
            return change(o,a,a+b''.join(a.replace(b'7791',x) for x in (b'7793',b'7795')))
        if p=='Documentation/devicetree/bindings/usb/renesas_usbhs.txt':
            a=b'\t- "renesas,usbhs-r8a7791" for r8a7791 (R-Car M2-W) compatible device\n'
            return change(o,a,a+b''.join(l for l in t.splitlines(keepends=True) if b'usbhs-r8a7792' in l or b'usbhs-r8a7793' in l))
        if p=='Documentation/devicetree/bindings/sound/renesas,rsnd.txt':
            assert t.startswith(o)
            return t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/gpu/drm/radeon/atombios_dp.c':
        assert out.count(b'static int radeon_dp_get_dp_link_config(')==1 and b'radeon_dp_get_max_link_rate(' not in out
        assert out.count(b'for (i = 0; i < ARRAY_SIZE(link_rates) && link_rates[i] <= max_link_rate; i++)')==1
    if p=='drivers/gpu/drm/radeon/radeon_mode.h':
        assert b'radeon_dp_get_dp_link_config(' not in out and b'radeon_dp_get_max_link_rate(' not in out
    if p=='drivers/gpu/drm/radeon/radeon_dp_mst.c':
        assert b'radeon_dp_get_dp_link_config(' not in out and b'radeon_dp_get_max_link_rate(' not in out
        assert out.count(b'dig_connector->dp_lane_count = drm_dp_max_lane_count(dig_connector->dpcd);')==1 and out.count(b'dig_connector->dp_clock = drm_dp_max_link_rate(dig_connector->dpcd);')==1
    return out

rules=r"""drivers/gpu/drm/radeon/radeon_mode.h 1 0 100644 bba112628b478476b0685dc8416ef4badc170d46 afc69c18d351b53025b295bbbc893162fa6c32de bb75201a24ba923fd124c39fedbe860bdcbe3e07 65622ee1595dc805e77676ccfba6a9209640ef5a96627962d310f4dbcc1d9f2d fed21e7ef07245121d1c4a72fbfddcecaf16ffa989d11405e16f9d3f59a820e5 bf7200ba9ce4703daacb1f050b5bd3adfb7973e88a0cfe108ead77f633b82727 Retain vendor private link selection helper and omit obsolete public declaration.
drivers/gpu/drm/radeon/atombios_dp.c 2 0 100644 bd73b4069069b900b01e4858bc38bb42dfc3ac10 7212320ae032c52aabf5e154be1c2105ed783dd7 6af832545bc5b76b44e836553e72005f01012bbe b6339d812efdfd9c471e7e3c92261c7af408f796b97f983243719e51491b5114 a542f08fb2734b5d6a6e5f5225a81fd2f5cc64835afd1afd51db45865da7b26d f0287aad3a9218c5f63263dce83ab666e6c57c8ed78b71f044d7bad2ad1e3910 Preserve vendor private link selection and rate-first selection policy.
drivers/gpu/drm/radeon/radeon_dp_mst.c 2 0 100644 744f5c49c66463c56187dbc2130a77539a264130 6dd39bdedb97e42a29688b102eff524eb85eca38 df7a1719c84136186fca3dc42a236a66079bcc6c 029ff7447d7e280acd36449fd503164f95ef59101742029761c07ead5895523e fafa56c91d745094062287c4c633194a61c698aee6657495decbc3a6b96dbcd7 322adc7d22a3fa75a5eb6a8ea0bd96972d9a13e1286e51a777a9399d0cc2e656 Preserve vendor maximum physical link configuration for shared MST rather than per-mode link sizing.
Documentation/devicetree/bindings/net/renesas,ravb.txt 1 0 100644 b486f3f5f6a3264037c07d05d335b1737e8d455e 132d6c72c4d36199ee0d55c30ee17acf14f8904f c8ac222eac67a0c330bec3d641d0ed65cc399281 903042f791787c65bbc2f53b96cf9de8a81fbcac51d6a9283b8173b4e5cb28d1 9f7ece719b37c7a358ce0acb08fbc367a3e8af3af91e7ed1d5a4a24c9e34a174 b5c8eb5ea286eea0876ded75b59bee423fb74a89eaa68b0e2c9df763128b940b Combine native R8A7791/2/3 binding names with vendor RZ/G1 and generic fallback documentation.
Documentation/devicetree/bindings/pci/rcar-pci.txt 1 0 100644 29d3b989d3b0c607f9f11a16e00e92cbbd056cf9 8a3d8b5be515ba27dd52ad497ee894d851463766 6cf99690eef94fa4ed033fb91e08c2aa010395bf 5a5290d0008a0a1c8e5257bb7807dac843f5b36e5cf9cb828aa11882efb5f430 c5a90a24321bd01064f5735da13899d8d6008b6efe3fed1b617cd396c30c35c6 1f398c62ed8b48b543040630252325d300254bce054cefc629b25d7f1381af87 Preserve vendor RZ/G1 binding names and add native R8A7793 and R8A7795.
Documentation/devicetree/bindings/usb/renesas_usbhs.txt 1 0 100644 7d48f63db44ec9b9c0aa68ea0a54a70fc1a7014e d0516953b9d22679b38b6afea748b1f8e460304f b6040563e51a36de00900c2b5c0192cdd4b5d540 60504ce879fa59f9c6e1050f185bd87bd2defc8062d44108e646346b172b1888 98e5c9244bfea071c5d0d75e5a0b3ceebed17010acbd6bbb65eeed095b5eafd7 ab9ff8e9436e031c69680953e105887b62d5946d94a6e2df6366ca4d417d871f Combine native R8A7792/3 binding names with vendor RZ/G1 and generic fallback documentation.
Documentation/devicetree/bindings/sound/renesas,rsnd.txt 1 0 100644 c57cbd65736cfaf4bd67c0801fcd86dca19ef106 bf07aa156a6a4542f16cdc656df56b9bc34c3be6 8ee0fa91e4a067e622435d937378bee5288f6c53 5229bc983225992ca9e0c305f3788fbae70605816ed78705986533eef22a9a14 4fed46c0e7d09bb1654249ae0c62453d42aeb353ba51f9c2d893e1a036866e19 07b0ab4175f5a9820173f509a2b5b789833f00f9b74ea86fa17b2c48a4cc51ac Preserve common examples and add native multichannel example."""

before=index()
assert len(before)==278
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,mode,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',10)
    n,left=int(n),int(left)
    assert before[p]=={str(i):(mode,oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
    b=pathlib.Path(p).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==n and digest(b)==inputhash,p
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==blockhash,p
    b=transform(p,b)
    assert digest(b)==outputhash,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',b))==left,p
    assert len(list(pat.finditer(b)))==left,p
    out[p]=b
    if left==0:complete.add(p)
    blocks+=n-left
    records.append((p,n,left,blockhash,inputhash,outputhash,reason))
assert len(out)==7 and len(complete)==7 and blocks==9
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bg.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==271 and remaining_blocks==1258,(len(after),remaining_blocks)
summary=(f'R45bg_staged_files={len(complete)}\nR45bg_partial_files={len(out)-len(complete)}\nR45bg_reviewed_blocks={blocks}\nR45bg_remaining_conflicted_files={len(after)}\nR45bg_remaining_text_blocks={remaining_blocks}\n')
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
