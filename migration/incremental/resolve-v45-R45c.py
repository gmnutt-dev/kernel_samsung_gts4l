#!/usr/bin/env python3
"""R45c: resolve reviewed diff3 blocks, retaining nonconflicting upstream edits."""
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
reviewed = r"""arch/arm64/Kconfig	a0f213714cedbedf917e15cc2208934147af51c59f73d2d6a87011dcb1d055b2	dedupe-smccc	Keep thread-info selection; remove duplicate SMCCC selection, satisfy upstream requirement.
arch/arm64/Kconfig	0a406fbc839c558f74d051a02ae69b5d70176222bb74f07551e63da92ae5c26d	ours	Obsolete ARCH_WANT_GENERAL_HUGETLB already absent; keep vendor PMU and SYS_SUPPORTS_HUGETLBFS settings.
arch/arm64/Kconfig.platforms	ba5edc0320acbafff8028764cfe2163be21c6f3a34457b59884b15ccced53bcd	concat	Independent upstream Berlin pinctrl selection alongside existing timer selection.
arch/arm64/include/asm/pgtable.h	2b201ee1fa62250efe214f22ffc895aafa2939b50313a360b49660687ccff4f9	ours	Preserve vendor present-PTE dirty-state handling including PROT_NONE and separate executable-user synchronization.
arch/arm64/include/asm/spinlock.h	7dbb6000560c9fa282fb2842482dbf43ec7e81637ef821e8c3238d5e41d2f514	ours	Later LL/SC and LSE CAS both serialize against concurrent lockers; retain strengthened implementation.
arch/arm64/kernel/cpufeature.c	6266b3d019007412d5b08d8e84336b0eb1332a7017e8adf69d7d1c758df75894	ours	__init already present; preserve non-static visibility used by later CPU feature code.
arch/arm64/kernel/debug-monitors.c	45330251bce451f41811c5729aa92d391cdbb7504b5ab89f48cb56f2859def22	step-trap	Use upstream merged send_user_sigtrap helper with vendor TRAP_TRACE and existing user step hook.
arch/arm64/kernel/debug-monitors.c	ff31634c148041364638c14ba4f7eeec6844cf7d3a3851d899a027e34cd5ac26	break-trap	Use upstream signal helper while preserving break hook and CONFIG_KPROBES branch.
arch/arm64/kernel/insn.c	b71ce30206dafc8489c9381e85d7f64ef21a9654c1d2f88eaf9fb3bbef5d1445	ours	The exact error-handling checks already exist in encode_register; this conflict is incorrectly placed inside decode_register which has no reg parameter.
arch/arm64/kernel/process.c	a65b2af12ad4daae3c719c86624b34afddd83ccfbf625115fd329c26e94ed942	ours	Graph index already initialized; newer stack lifetime handling replaces stack_page bounds calculation.
arch/arm64/kernel/process.c	7eed0c6113d9f4c34ba37f5ee7d72cd7d7ebb73e53c159d406947d5f4f0478ee	ours	Task-aware unwind already present; preserve goto out to put_task_stack.
arch/arm64/kernel/sleep.S	fe47cf75ab6c44c1a9f562d3adaff26a9a82a2a824f98f1205a0d806a0a354dd	ours	Later resume path already calls kasan_unpoison_task_stack_below; do not reintroduce obsolete MMU resume function.
arch/arm64/kernel/traps.c	999205a0f8bfdccd9fc9d80c12bd2e479b6d7046519ee5fe03d8fedc5b841e15	ours	IRQ stack selection already present with task lifetime guard.
arch/arm64/kernel/traps.c	1db23cc723d10887364707637007a2fc93006ec819b91fb5ae0c34d89923f7fa	ours	Identical skip flag and printk already present.
arch/arm64/kernel/traps.c	55ea62d86995566d50bc5d35184fd0808640e787761adee5051b3f1c2811f64f	ours	Preserve newer deferred dumping and task-aware unwind.
arch/arm64/kernel/traps.c	41ee0bd55a748fb7e1a124cd092d6a5654a19fd92e0c7188d9ea36f2197c6db1	ours	Retain matching two-argument dump_backtrace_entry and newer stack dump signature.
arch/arm64/kernel/vmlinux.lds.S	e74710b8640fcfdac70b6de6108ad3f39a3a6606aa4a95425d38e16ef3063b55	ours	Preserve text-only end and segment alignment; later RO_DATA EXCEPTION_TABLE and NOTES already follow.
arch/arm64/kernel/vmlinux.lds.S	1ebda89254bf543d3f3ef36e2550f761db60f078a991bc030ef8e0cdac5309e7	ours	Retain relocation metadata and segment-aligned init end used by Samsung KASLR.
mm/filemap.c	f79aa6570df2dfc1f40740b4cf9c83053046642df579d9417e467d1ec366b3a7	ours	Compound head lookup already implemented via newer common wait routine.
mm/filemap.c	9133abaeda2bd75f62fb814c7013a231f53cb6a0d906bd2b77331694e6ff96ff	ours	Killable wait already uses compound head with later common wait routine.
mm/mempool.c	d4dce2298ae10fdb7e73078e588bf8a4691b5e2847628f3f38aec916ae1f7505	ours	KASAN unpoison already precedes check; retain later flags parameter.
mm/kasan/kasan.c	14de109d66e3f7a39535f6c22a036f459d4e48945b40a455ab3a9082c0d31bea	ours	Later stack unpoison helpers avoid current during resume; preserve const and stack-above helper.
mm/mmap.c	5865f5890ca18ba798ed916824aac7fe89081a90f9e896eb2aeace48f69d45b8	concat	Preserve mm include and add moduleparam header for new core parameter.
mm/mmap.c	f663b88ad8126d63b802164322b0d3cbdc6e75e2543b4300244fdc02ef0edc3d	theirs	Randomization declarations already equivalent; accept upstream ignore_rlimit_data declaration used by clean merged accounting code.
mm/mmap.c	6010363c271e325e1a7817f03600d35a3b5999a85fa4d28081415889b1e77547	ours	Anon VMA locking already present; preserve later vm_end_gap used by guard-gap accounting.
mm/mmap.c	0216df498677f7ef837bd11994e0ef52810ca40460c9368c96aec7f2198b48b3	ours	Error initialization already present plus stack guard locals.
mm/mmap.c	7b7d7c1ee9e5740822050f22b3df8b406f23b9bc4e76de68d8f3a500c99bcef7	ours	Retain stronger address bounds and overflow-safe stack guard gap.
mm/mmap.c	91f7b70330d1f6a278eb715a1e1d52c327faac5b1bb83c8e8e2e3062d8b746b5	ours	Keep guard-gap locals and initialized error; anon_vma_prepare already moved below.
mm/mmap.c	314318a18500aab1e12e533444cedd00b8461f835c7bf6c4f3b2b6753f3913b9	ours	Upstream anon_vma_prepare ordering already present with newer stack guard.
mm/page_alloc.c	4499641ccf5d1ca8223486a0aad6a4cdc573d8f879fde1b9f6f3bc443c58d214	ours	Obsolete dirty_balance_reserve declaration already absent; preserve Samsung recovery boot-mode parameter.
mm/vmscan.c	61064f6e9a9da200d9d08f7311b6fcd8cfe7d631ae7f703cece678fe3800c33d	concat	Keep PSI and migrate headers; add DAX header required by merged dax_mapping check.
mm/vmscan.c	0fb9c4ce0e7b80296c10c3dad9f64b5c34fddf2af4994b5a1ac1d1272b19da8f	ours	Upstream inactive-file size and priority test already present; retain config gate.
mm/vmstat.c	d003350d7da2fe24d007e79d0b34eed922958f88199ac786dcfa3e0ae4b7e308	ours	Refresh true already present with CPU isolation check.
mm/vmstat.c	4461fb79980c2f84db034f91418272df656703f7e024ad99905cbe562661551e	ours	Cancellation and requeue logic already present; retain CPU isolation condition.
mm/zsmalloc.c	e1626a0df6821192e4c14fb159a94081825cdfa92157c73e11e43e00cac5aaf7	ours	Keep newer cached object count and pages_per_zspage arrangement.
mm/zsmalloc.c	87a4e6ab8e6f20d682ffab11bee55c883a46cd1b03e941fade98547794222bda	ours	Keep index and statistics; newer implementation sets huge-object page flag from cached counts instead of obsolete class huge field."""
rules={}
for line in reviewed.splitlines():
    path,h,kind,reason=line.split('\t',3)
    assert (path,h) not in rules
    rules[path,h]=(kind,reason)
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
before=index()
assert len(before)==846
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
            elif kind=='dedupe-smccc':
                line=b'\tselect HAVE_ARM_SMCCC\n'
                assert ours.count(line)==2
                pos=ours.rfind(line)
                value=ours[:pos]+ours[pos+len(line):]
            elif kind=='step-trap':
                prefix=b'\t\tif (call_step_hook(regs, esr) == DBG_HOOK_HANDLED)\n\t\t\treturn 0;\n\n'
                assert ours.startswith(prefix) and b'TRAP_TRACE' in ours
                value=prefix+b'\t\tsend_user_sigtrap(TRAP_TRACE);\n'
            elif kind=='break-trap':
                start=ours.index(b'\t\tinfo = (siginfo_t) {')
                end=ours.index(b'\t\tforce_sig_info(SIGTRAP, &info, current);\n',start)+len(b'\t\tforce_sig_info(SIGTRAP, &info, current);\n')
                value=ours[:start]+b'\t\tsend_user_sigtrap(TRAP_BRKPT);\n'+ours[end:]
            else: raise ValueError(kind)
            method='reviewed-'+kind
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
with (report/'resolved-blocks-R45c.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','block_sha256','method','reason'])
    w.writerows(records)
(report/'staged-R45c.txt').write_text(''.join(p+'\n' for p in staged))
(report/'partial-R45c.txt').write_text(''.join(p+'\n' for p in partial))
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():
        remaining_blocks+=len(re.findall(rb'(?m)^<{7} ',f.read_bytes()))
counts=collections.Counter(x[2] for x in records)
summary=(f'R45c_reviewed_blocks={len(seen)}\nR45c_staged_files={len(staged)}\nR45c_partial_files={len(partial)}\nR45c_remaining_conflicted_files={len(after)}\nR45c_remaining_text_blocks={remaining_blocks}\n')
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
