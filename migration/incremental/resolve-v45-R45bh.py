#!/usr/bin/env python3
"""R45bh: reconcile x86 vDSO, microcode, Atmel DMA, libbpf and pinctrl bindings."""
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
        if p=='arch/x86/entry/vdso/vclock_gettime.c':
            assert b'get_pvti0(void)' in o and not t
            return t
        if p=='arch/x86/entry/vdso/vdso-layout.lds.S':
            assert o==b'\tpvclock_page = vvar_start + PAGE_SIZE;\n'
            return o
        if p=='arch/x86/kernel/cpu/microcode/intel.c':
            assert not o and b'matching_model_microcode(' in t
            return o
        if p in ('drivers/dma/at_xdmac.c','tools/lib/bpf/libbpf.h'):return o
        if p=='Documentation/devicetree/bindings/pinctrl/qcom,msm8996-pinctrl.txt':
            return t.replace(b'sdc1_data sdc2_clk',b'sdc1_data, sdc2_clk').replace(b'sdc2_data sdc1_rclk',b'sdc2_data, sdc1_rclk')
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='arch/x86/entry/vdso/vclock_gettime.c':
        decl=b'#ifdef CONFIG_PARAVIRT_CLOCK\nextern u8 pvclock_page\n\t__attribute__((visibility("hidden")));\n#endif\n'
        out=change(out,decl+b'\n'+decl,decl)
        assert out.count(b'get_pvti0(void)')==1 and out.count(b'cycle_t vread_pvclock(')==1
        assert out.count(b'extern u8 pvclock_page')==1 and b'version = pvti->version;\n\n\t\tsmp_rmb();' in out
    if p=='arch/x86/entry/vdso/vdso-layout.lds.S':
        out=change(out,b'vvar_start = . - 3 * PAGE_SIZE;',b'vvar_start = . - 2 * PAGE_SIZE;')
        assert b'hpet_page =' not in out and out.count(b'pvclock_page =')==1
    if p=='arch/x86/kernel/cpu/microcode/intel.c':
        assert not re.search(rb'(?<!\w)matching_model_microcode\(',out) and b'find_matching_signature(' in out
    if p=='drivers/dma/at_xdmac.c':
        assert out.count(b'free_irq(atxdmac->irq, atxdmac);')==2 and b'free_irq(atxdmac->irq, atxdmac->dma.dev)' not in out
        assert b'request_irq(atxdmac->irq, at_xdmac_interrupt, 0, "at_xdmac", atxdmac);' in out
        assert out.count(b'for (retry = 0; retry < AT_XDMAC_RESIDUE_MAX_RETRIES; retry++)')==1 and b'(check_nda == cur_nda) && initd' in out
    if p=='tools/lib/bpf/libbpf.h':
        assert out.count(b'int bpf_map__fd(')==1 and out.count(b'int bpf_map__set_priv(')==1 and b'bpf_map__get_fd(' not in out
    return out

rules=r"""arch/x86/entry/vdso/vclock_gettime.c 1 0 100644 ca94fa6492516b0b1d669b6f52b09e968e3ae5cf 6badfe41dbe02873817dbf18cd349b5fc1770ede 1a50e09c945bd41564a0ef94e43e3f19d8d05b88 0fe3930d82cee8cca51c0d3f6159831d1799ea266cf9faac2259d4d51fd10daf 501c80828b330b36c532ee8ebc493b856d7be8134b3a600217963df488bcd670 49b9309463179403631d63d74891611f3be1187fd19ccc75d540f06ce97fe27e Remove duplicate clock reader and declaration; retain merged version-ordered stable TSC reader.
arch/x86/entry/vdso/vdso-layout.lds.S 1 0 100644 de2c921025f5870e9105f5598abc20cc2a7df80a a708aa90b507fce048e05676f073f7b9f3347e59 4158acc17df07c355f0d86e19fd3b4f9b43e590e cbdd57571873bc106aab3c39c85af30e364aaece97d36a672a530f342f0b91f3 fdf9de9bd6e5406cb31729a92886d0185cd3362d9f8469d64ea2c5d93d6dad42 9041689d5c92dfc55021c147da2d6106defb010d02f7e8142e0a111fe9506261 Preserve vendor two-page VVAR layout without restoring HPET userspace mapping.
arch/x86/kernel/cpu/microcode/intel.c 1 0 100644 ce47402eb2f90a70f44b9902687133da3acbad47 8b99972308547b16e7f026c201b3744d6abf43d3 ee81c544ee0daa8f6d8f35569463ba3b9f444f06 5bd9277c1ffb1cfa266f3799aea88ed23e7abaa60d46b0f93f31e0aa2c5d2b82 fc1787939ffc80aa954a733e310ccd4777b254b5d5536626c85db62c920a2203 762b6c262a9afc6ffc2dc567c1a874cb4c2327de17cf58dd3af00aa45fa13420 Keep obsolete matching helper removed; current readers use find_matching_signature.
drivers/dma/at_xdmac.c 2 0 100644 370c661c7d7b25c237a3376dd18da79fbd44eadd f936c9489f6e13233c3c9e44db57edef849c9a4f 8e304b1befc56385b8fc34d7697a529289d8ae3b 1a4d35103731fc178a472f26b31b3519082239fdc54e16c0ef7bcb5643c1d12c 6eb326984197b0d2254ebd6430c2e0847e346688bfa8eaff4ce5ae36435135c3 3fd18a0e8369ef4177423f3a6f4343d1f68026534e1b4f2dfea4616904a490e3 Retain descriptor initialization check and FIFO flush plus correct IRQ ownership token.
tools/lib/bpf/libbpf.h 1 0 100644 c9a9aef2806cbfbef033668920ab8cae02ca2e8d 96c55fac54c314167bb81f248c67107e77becf5f a51594c7b51865140f6e6b42c8d1400b951bea82 57d3317937a75c18b5e4edb829bccce6abc23d4c65f12aa27c9f61ddcd76770c 0d5e4b65ccfe6401723ac0ae2c862a2be7915b740339894d1bbde732032dc9f0 5e174b97ef1338c8ea8814d2bc920312a4ebc89f702d64e71819198465fd82af Preserve newer vendor map API, BTF metadata and offload declarations; implementation audit remains.
Documentation/devicetree/bindings/pinctrl/qcom,msm8996-pinctrl.txt 1 0 100644 - d343b9242ca07df4062b24bd673d8658e443f143 e312a71b2f94fcab78cdbcfeba3ea27c6c5798dc 6989a106589c8ef99767fb677123bf3bd077a75b58f077e06f9bf1cb209ee3ee db94b81976f2f735d00b296f5d1be961bd1de647dccd58ee0d34620861b30302 c63ff241d23a1928de8b85b9f40b5b66083c0007831100d3faf24d08a70bd307 Correct platform and compatible identifier and clarify pin capabilities."""

before=index()
assert len(before)==271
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
assert len(out)==6 and len(complete)==6 and blocks==7
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bh.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==265 and remaining_blocks==1251,(len(after),remaining_blocks)
summary=(f'R45bh_staged_files={len(complete)}\nR45bh_partial_files={len(out)-len(complete)}\nR45bh_reviewed_blocks={blocks}\nR45bh_remaining_conflicted_files={len(after)}\nR45bh_remaining_text_blocks={remaining_blocks}\n')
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
