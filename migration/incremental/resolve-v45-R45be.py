#!/usr/bin/env python3
"""R45be: reconcile architecture barriers, ARM pin groups and Renesas GPIO/clock support."""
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
        if p=='arch/powerpc/include/asm/barrier.h':
            if b'smp_store_mb' in o:
                return o[o.index(b'/* The sub-arch'):]
            return o+t
        if p=='arch/s390/include/asm/barrier.h':
            if b'smp_store_release' in o:return t
            return o+t.replace(b'atomic()\tbarrier()',b'atomic()\t__smp_mb()')
        if p=='arch/arm/boot/dts/am335x-bone-common.dtsi':
            return t+o[o.index(b'\t\t\t/* Added'):].replace(b'0x168 (',b'AM33XX_IOPAD(0x968, ')
        if p=='arch/arm/boot/dts/logicpd-torpedo-som.dtsi':return o+t
        if p=='drivers/gpio/gpio-rcar.c':
            if b'raw_spinlock_t' in o:return b'\traw_spinlock_t lock;\n'
            return t
        if p=='drivers/clk/shmobile/Makefile':
            extra=[line.replace(b'clk-rcar-gen2.o',b'clk-rcar-gen2.o clk-mstp.o clk-div6.o') for line in o.splitlines(keepends=True) if re.search(rb'CONFIG_ARCH_R8A774(?:2|3|4|5|70)\)',line)]
            assert len(extra)==5
            pos=t.index(b'obj-$(CONFIG_ARCH_R8A7778)')
            return t[:pos]+b''.join(extra)+t[pos:]
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p in ('arch/powerpc/include/asm/barrier.h','arch/s390/include/asm/barrier.h'):
        assert out.count(b'#include <asm-generic/barrier.h>')==1 and b'#define smp_store_mb' not in out
        assert out.count(b'#define __smp_store_release')==1 and out.count(b'#define __smp_load_acquire')==1
    if p=='arch/s390/include/asm/barrier.h':
        assert out.count(b'atomic()\t__smp_mb()')==2 and out.count(b'static __always_inline unsigned long array_index_mask_nospec(')==1
    if p=='arch/powerpc/include/asm/barrier.h':
        assert out.count(b'#if defined(__powerpc64__) || defined(CONFIG_PPC_E500MC)')==1 and out.count(b'#define barrier_nospec_asm NOSPEC_BARRIER_FIXUP_SECTION; NOSPEC_BARRIER_SLOT')==1
    if p=='arch/arm/boot/dts/am335x-bone-common.dtsi':assert out.count(b'AM33XX_IOPAD(0x968,')==2 and b'0x168 (' not in out
    if p=='arch/arm/boot/dts/logicpd-torpedo-som.dtsi':
        assert all(out.count(x)==1 for x in (b'i2c1_pins: ',b'mcbsp2_pins: ',b'uart2_pins: ')) and out.count(b'{')==out.count(b'}')
    if p=='drivers/gpio/gpio-rcar.c':
        assert b'struct gpio_rcar_config config;' not in out and b'raw_spinlock_t lock;' in out and b'raw_spin_lock_init(&p->lock);' in out and b'gpiochip_add_data(gpio_chip, p)' in out
        assert b'container_of(gc, struct gpio_rcar_priv' not in out
    if p=='drivers/clk/shmobile/Makefile':
        assert b'CONFIG_ARCH_SHMOBILE_MULTI' not in out and out.count(b'clk-rcar-gen2.o clk-mstp.o clk-div6.o')==9
    return out

rules=r"""arch/powerpc/include/asm/barrier.h 2 0 100644 0eca6efc0631d52adcdd3bd66ad88bb7d33f830d a8670869dfc8e291c42b9235cbecdf6e42a5a729 c0deafc212b8b9856bcb923a1bf07c439452d1e9 fa0b7bf2125bb623e416aaacd4ce4eb87a8405c616754a9a461b615b2bd83658 d7c36c853e514c5394014336740bf2f2d8300d4caa98704ecbd62484fbf40519 2c8ba1a6aa88fd93148791aeb94d4c61f987515e4cd6592fd84dda5f4aaeadce Adopt native generic SMP wrappers while retaining vendor subarchitecture test and speculation barriers.
arch/s390/include/asm/barrier.h 2 0 100644 d68e11e0df5eada7e600f58529e8cbe60fab41c7 c5a778e595c9581f11f15f1a823db7f0a470a34b 5c8db3ce61c8e34009a5f236a378e81783c57e98 680263ec2724b3dfeb6fe918b35b854c2a38237fd693370b40e25cec1a5788a1 179d6f2fe483def0a3829f76e1bec2b8f1f73b94e2b02a5e1a66f7f9fcc5b67f 9be1b83ff778cfc6e40d7eefccde746703351ca097377772d81cc962455dd412 Adopt generic wrappers while retaining vendor full atomic ordering and bounds speculation mitigation.
arch/arm/boot/dts/am335x-bone-common.dtsi 2 0 100644 5d370d54bd30e18a42c675341ba57d9d82cf8783 360f004eeced5e8ec4b90bffc367838804376e4a 0cc150b87b86271a7b177afbbc5da952f70aa636 a5449fcfbf3fa5aa0f2afda2a87fb0649b650436d2013ada21e5553e0d5916f7 ad6b11067917396257af2de0076fd8f8675e060e7c94990ca9a0455fdb4637db d33dea404cf3acb125da0f9c79ba21e998b27c37d40550cfae577206d704358d Convert vendor PHY reset pin to native absolute pad macro in active and sleep pin groups.
arch/arm/boot/dts/logicpd-torpedo-som.dtsi 1 0 100644 36387b11451d4b342873cdadc888723e6bbd208c a6c59bf698b31da80c6913ec6341a0eb97905c12 00805322367e7eb73bcc4ba5bda124eee5372467 edd8cdbc5ef07d3100d20576565ef759eae8fe6a8fcf2634addc9bc35aa79840 7965b8b1f84a22bf7b2a1ae8777188c3c944ddde10d9801bc5648c6d84a0ea9f 725a2404c0acbe3653accff1e56fa7d1c17fadb579320b5cdc42fff85920b151 Preserve I2C pin group alongside native audio and UART pin groups.
drivers/gpio/gpio-rcar.c 2 0 100644 2a81224446145d62dcbd5befa1ad9e4f82ce66a7 ecbed711fddfe177ede9c0a12dd1527880e1e4a6 d9ab0cd1d205963528d7022d66213c26bf8304e5 319e8d73db49a35d8c9530df30f7e4956228bebe13bccb168401a51b749e2b24 e3386d3fb3245df426106abf15dd5072cf28e22955d5ce7221c51ef208aa736e aa9a60876959b72b09304f5159d5d0b8b40424a766491aa3e14033e068754fa6 Retain raw spinlock and adopt gpiochip_get_data callbacks and native device configuration layout.
drivers/clk/shmobile/Makefile 1 0 100644 97c71c885e4f38c5714971818f0fb8d700e7a984 2f9fb407aa326d4cf65963be4e5db83a2b55b668 7e2579b303267d8badc1feb9d242af08b6260318 098289e3414307d7bc4a6ec15a9aa57f574d80d9b7bd1c2ad4212e05464b8aab ffb93145ad300781cd061386912eb4655a1c4ff30875129fb037859e34d02f6c c920c16de8b6a670ec40b0af35b3eb567c988649c29c23614f90de1a2830a6bc Preserve vendor R8A774x support with native per-SoC clock object dependencies."""

before=index()
assert len(before)==291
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
assert len(out)==6 and len(complete)==6 and blocks==10
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45be.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==285 and remaining_blocks==1275,(len(after),remaining_blocks)
summary=(f'R45be_staged_files={len(complete)}\nR45be_partial_files={len(out)-len(complete)}\nR45be_reviewed_blocks={blocks}\nR45be_remaining_conflicted_files={len(after)}\nR45be_remaining_text_blocks={remaining_blocks}\n')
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
