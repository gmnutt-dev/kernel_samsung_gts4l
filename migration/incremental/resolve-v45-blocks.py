#!/usr/bin/env python3
"""R45b: resolve reviewed diff3 blocks, retaining nonconflicting upstream edits."""
import collections,csv,hashlib,pathlib,re,subprocess,sys,zipfile
stage,report=map(pathlib.Path,sys.argv[1:])
def git(*args):
    return subprocess.check_output(['git',*args])
def index():
    d=collections.defaultdict(dict)
    for e in git('ls-files','-u','-z').split(b'\0'):
        if not e: continue
        m,p=e.split(b'\t',1)
        mode,oid,slot=m.decode().split()
        d[p.decode('utf-8','surrogateescape')][slot]=(mode,oid)
    return d
# Hashes cover the exact vendor, base and upstream blocks in the R45a artifact.
# All other source, including automatically merged lines, stays unchanged.
reviewed = r"""Makefile	1b5177ba746b7e42290f9b64bc5e3935d4b41ac80e3e68d93e95ecce921a9f59	theirs	Set candidate version 4.5.0; preserve old stable fixes
Makefile	91f777024226e313bb71b2c821da58fd42bf136a1a290f7ccff6c706df37da0a	ours	UBSAN export already present; retain KASAN_NOSANITIZE
Makefile	08a8f1eaa938daa4685931f4403e5560eb70804c5b9f80cb2936ac444c2454b6	ours	Updated help already present plus LLVM support
arch/arm64/Makefile	8a831f327f062dbadf34e451dd87b157e255ece3b53855eb7ddf7682b5a26934	ours	Both new compiler flags already present; preserve Clang and compat vDSO
arch/arm64/boot/Makefile	2dc29e281cee359a11c52fec8e257a8469b36b22de91d29aca2287e6d2c6d8ed	boot-install	Keep Samsung appended DTB target; accept upstream install target dependency change
arch/arm64/kernel/Makefile	76a1d2c53506a3e3ee528db3e40247414baf76babffbe8cce2b37454e69a4c85	concat	Keep Samsung KASLR and ACPI objects; include upstream paravirt object
arch/arm64/include/asm/barrier.h	030b78d7d0e91527fd15c1a0048ba7931a2b1636701fab3959130fde4b0113b3	ours	New __smp macros occur in next vendor block
arch/arm64/include/asm/barrier.h	0f1920dbe1d4e4829ae3ec634e58a069496392468a9771a1660f9df338c8a6ce	ours	Keep __smp macros and speculation barrier
arch/arm64/include/asm/barrier.h	c7a3ae7a6c657263c6c9ffdc78c17a4b599ddb79a67a52eb703df1e2b5902f23	ours	Generic barrier include already present plus newer conditional loads
arch/arm64/include/asm/arch_gicv3.h	1191f181a9cd60ebaae3614a1775926ff6ef93b06ba8fdfc95c8e3695d42ab22	ours	Vendor mb expands to dsb(sy); preserve local MRS assembler definitions
arch/arm64/include/asm/futex.h	31bd2c8b231f3c895d8db4e4fda9aaf0800c44f27ffebe04f6aa93c544825fdc	ours	Vendor uaccess_disable after assembly restores PAN; retain relative exception tables
arch/arm64/include/asm/efi.h	f5e7201425956a89a1957cf87c01daa0fcc11e1288b3addc525f15cf1589313e	ours	Newer __switch_mm and TTBR0 PAN restoration replace older switch_mm
arch/arm64/include/asm/stacktrace.h	cba7c0911401bf4d1d193fe8f8a883872dd25406065c536fd503464b486c699b	ours	Signed graph index needed by existing negative sentinel and FTRACE_NOTRACE_DEPTH
arch/arm64/kernel/stacktrace.c	10afd63f94793c5417f31caa57c1224bafe8296fde563fcb0380e2a8d496a908	ours	Task-aware unwind_frame signature already present
arch/arm64/kernel/time.c	e0103217438fa9f9cec6ba9f37d51db845052e78ed479e34928322737e606af1	ours	Preserve current task graph index for vendor task-aware unwinder
arch/arm64/kernel/module.c	7c33cc21a6b478cfb281d3a72e32284661bb8e7a9ec9ae752ce18e292a837779	ours	Obsolete macro definitions replaced by vendor enum; preserve Samsung relocation branch
arch/arm64/mm/flush.c	35be601f0927b54315e1a8ef39ebf6aaf68c9fb964385b02925dc394e0863a16	ours	Exported cache alias helper already implemented
arch/arm64/mm/flush.c	2461509f59a229cb5faa1d68976e43c09aaf55341ac57b9f6da50aefbabdae09	ours	Newer executable page sync supersedes old anonymous-page skip
arch/arm64/mm/pageattr.c	5c94ddb8c51173dc9cb07f7cfe1db476e704a830627786ae3c9ffde0f805264e	ours	Vendor split helpers already validate VM_ALLOC area; conflict landed in wrong helper
arch/arm64/mm/dma-mapping.c	aeee79c3d3b0a70bdba742c11721bc9612742b2fc0f54b5c3c88bda14e29bb2c	ours	__initdata already present; preserve Qualcomm 2MiB atomic pool and coherence handling
arch/arm64/mm/dump.c	f8ddd486afd3f94c151dc9ff649f46d96a04a80e97ebec90e5b1c13dcb0f83a0	ours	Correct enum name already defined with explicit value elsewhere
arch/arm64/mm/kasan_init.c	3fe279cbc9e392b929a9bb89ddc50fd8a15d7b741d2c9e91dd46b7f26a983a9b	ours	Read-only zero shadow already present using relocation-aware sym_to_pfn
arch/arm64/include/asm/sysreg.h	ba283a3abd08aae192eab1610fd8061a508b83953db5509282498924fb9ef9f8	ours	Keep stringify include; later local MRS definitions no longer need opcodes.h here
arch/arm64/include/asm/sysreg.h	0aec08e7c9d870d0b2808f435ac2e5e8e49b88cb543eb29ff3aba73511d900a1	ours	Types include present; retain scoped assembler macros
arch/arm64/include/asm/sysreg.h	31c73d0e417624aa46801723d38118d60dac5ee7de30b308b3c5f61a28b90903	ours	Read/write sysreg helpers already present with additional raw register support
arch/arm64/include/asm/pgtable.h	c200ff36e91a9f7c5ee3b32e67cbb95f618509979fe272e9e829acf912bb03c9	ours	Dirty/write flags already present plus newer KPTI mapping flags"""
rules={}
for line in reviewed.splitlines():
    path,h,kind,reason=line.split('\t',3)
    assert (path,h) not in rules
    rules[path,h]=(kind,reason)
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
before=index()
assert len(before)==909
seen=set()
records=[]
staged=[]
partial=[]
for p,d in sorted(before.items()):
    f=pathlib.Path(p)
    if set(d)!={'1','2','3'} or len({m for m,o in d.values()})!=1 or d['2'][0] not in ('100644','100755') or not f.is_file() or f.is_symlink():
        continue
    data=f.read_bytes()
    if b'\0' in data: continue
    matches=list(pat.finditer(data))
    if not matches: continue
    # Skip malformed/nested marker syntax, rather than guessing.
    if len(re.findall(rb'(?m)^<{7} ',data))!=len(matches): continue
    edits=[]
    for m in matches:
        ours,base,theirs=m.groups()
        h=hashlib.sha256(b'\0'.join((ours,base,theirs))).hexdigest()
        key=(p,h)
        if key in rules:
            assert key not in seen,key
            seen.add(key)
            kind,reason=rules[key]
            if kind=='ours': value=ours
            elif kind=='theirs': value=theirs
            elif kind=='concat':
                assert not base and ours and theirs and theirs not in ours
                value=ours+theirs
            elif kind=='boot-install':
                assert ours.endswith(base) and base==b'install: $(obj)/Image\n' and theirs==b'install:\n'
                value=ours[:-len(base)]+theirs
            else: raise ValueError(kind)
            method='reviewed-'+kind
        # Exact duplicate addition only: zero base, full unique upstream
        # text at a line boundary inside the vendor block. No fuzzy matching.
        elif not base and theirs.strip() and ours.count(theirs)==1 and (ours.startswith(theirs) or b'\n'+theirs in ours):
            value=ours
            method='exact-duplicate-addition'
            reason='Complete upstream addition already occurs exactly once in vendor block; preserve surrounding vendor additions.'
        else: continue
        edits.append((m.start(),m.end(),value))
        records.append((p,h,method,reason))
    if not edits: continue
    for a,b,value in reversed(edits):
        data=data[:a]+value+data[b:]
    f.write_bytes(data)
    if len(edits)==len(matches):
        assert not re.search(rb'(?m)^(?:<{7} |\|{7} |>{7} )',data),p
        subprocess.run(['git','add','--',p],check=True)
        staged.append(p)
    else:
        partial.append(p)
assert seen==set(rules), f'Missing reviewed block hashes: {set(rules)-seen}'
after=index()
assert set(after)==set(before)-set(staged)
with (report/'resolved-blocks-R45b.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','block_sha256','method','reason'])
    w.writerows(records)
(report/'staged-R45b.txt').write_text(''.join(p+'\n' for p in staged))
(report/'partial-R45b.txt').write_text(''.join(p+'\n' for p in partial))
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():
        remaining_blocks+=len(re.findall(rb'(?m)^<{7} ',f.read_bytes()))
counts=collections.Counter(x[2] for x in records)
summary=(f'R45b_reviewed_blocks={len(seen)}\nR45b_exact_duplicate_additions={counts["exact-duplicate-addition"]}\nR45b_staged_files={len(staged)}\nR45b_partial_files={len(partial)}\nR45b_remaining_conflicted_files={len(after)}\nR45b_remaining_text_blocks={remaining_blocks}\n')
with (report/'result.txt').open('a') as f: f.write(summary)
# Replace R45a source bundle with current unresolved sources and partially
# resolved working copies. Continue to retain full diagnostics on runner.
budget=16*1024*1024
used=0
with zipfile.ZipFile(report/'next-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in sorted(after,key=lambda p:(0 if p=='Makefile' else 1 if p.startswith('arch/arm64/') else 2 if p.startswith('mm/') else 3,p)):
        if not (p=='Makefile' or p.startswith(('arch/arm64/','mm/'))): continue
        d=after[p]
        if any(m not in ('100644','100755') for m,o in d.values()): continue
        data=[(f'{slot}/{p}',git('cat-file','blob',oid)) for slot,(mode,oid) in sorted(d.items())]
        if pathlib.Path(p).is_file() and not pathlib.Path(p).is_symlink():
            data.append((f'merged/{p}',pathlib.Path(p).read_bytes()))
        n=sum(len(v) for _,v in data)
        if used+n>budget: continue
        for name,value in data: z.writestr(name,value)
        used+=n
print(summary)
