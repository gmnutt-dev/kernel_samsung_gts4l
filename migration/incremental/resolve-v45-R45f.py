#!/usr/bin/env python3
"""R45f: resolve reviewed diff3 blocks, retaining nonconflicting upstream edits."""
import collections,csv,hashlib,pathlib,re,subprocess,sys,zipfile
stage,report=map(pathlib.Path,sys.argv[1:3])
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
reviewed = r"""mm/page_alloc.c	7a3a717115b594b35680184aed50401b4c3ca44bd6b7192ff9d777d652af556e	remove-static-dtor	Adopt external free_compound_page declaration, retain migratetype_names.
mm/page_alloc.c	37e205e4bc3a16e5ba9988dac9211a82d22c9c16ae17c76865a7d353b3202092	rmqueue-cma	Preserve explicit CMA allocation route; match new three-argument __rmqueue.
mm/page_alloc.c	3de338fb95e3c0c326f7d23c8984e219233323c36725756fe9b2fa4c59195928	theirs	Use merged three-argument __rmqueue after existing CMA path.
mm/page_alloc.c	401d88f164fef9366bb0619bcc1a31c328952bee7a0830db18c341279a056da8	priority	Replace deleted retry helper with upstream one-shot allocation; preserve vendor zonelist policy.
mm/page_alloc.c	c9b16e59d242bf845954232efc2c1c33d094b94edf7c5b19e632585f3beb88bf	concat	Preserve Qualcomm CMA flag and upstream explanation of EBUSY handling.
mm/vmalloc.c	a0390ca7e8cbd316679c91667851e96e9fed5cec462522ecc3f2269fe3ac2039	ours	Old list traversal replaced by newer augmented free-area search; preserve new helper.
mm/vmalloc.c	733877c0ce7283b7b31fb37d5977cc26f88bfbe3b3f87a11ffba5d731fdb08ce	vmalloc-highmem	Use new kmem accounting API and retain highmem mask, matching merged free path.
mm/vmalloc.c	a6e8874b9635cba96557588ece168e600b4b6fe38a554f13aa3eb45fda52dd54	vmalloc-highmem	Use node-specific kmem accounting API and preserve highmem.
include/linux/memcontrol.h	59409df0c8b8a63162651d2e8051f732af0b73850eb64a853c4eb81a79cc0923	concat	Preserve vendor private memcg ID and define enum required by merged kmem fields.
include/linux/clk-provider.h	59a2f93144e5b20eb1bda52569d3c7963ded1a73ff88ef8f2bc57315649ac3c7	concat	Independent clock flag bit 10 alongside vendor bits 11 12 14.
include/linux/clk-provider.h	665ced320e3dc5d556051ca7976c5fc147513dc773e64b437ec9a17f502b5308	clock-stub	Preserve vendor critical-clock detection and replace no-op of_clk_init macro with typed inline.
include/linux/fs.h	71300e1fa2beab2350ea9f69f8b9105c450188f0d918f474b87292f4a792006f	concat	Preserve vendor get_lower_file and add independent upstream range-operation declarations.
include/linux/genhd.h	c3be664a9938b1c9c43c8b543319724eb5df878a082d2d53792a400a9894d5d0	concat	Preserve vendor USB storage fields and add upstream badblocks pointer.
include/linux/hrtimer.h	9e5cb6def617487bc8a345f7f5ee833d701675b18a6b1a620bfebe6dc07bdab2	ours	Relative timer documentation already present; vendor removed timer statistics.
include/linux/hrtimer.h	4750589befeae26f290553bc027433ae8a845509cda0b5ae720d8eb0ea47a308	ours	Upstream u8 state and is_rel already present; do not reintroduce obsolete timer statistics fields.
include/linux/if_vlan.h	885fb87122b02448760f837ffdf4d61d1f36452e8f7e89428739a39df1498c6e	ours	Vendor already uses NETIF_F_HW_CSUM rather than generic checksum mask and explicitly avoids feature expansion.
include/linux/of_address.h	6f3b6939440427003c44d23dfc57580ed616826ec971e626b1340797f6979a9f	concat	Retain vendor by-name mapping API and new request-and-map declaration.
include/linux/pagemap.h	62da8684817bd0700e6829b6a3f4cc08146feb0af1d9c6b940134a93316fd73d	pagemap-entries	Preserve newer range helper and declare merged find_get_entries_tag without duplicate prototype.
include/linux/pagemap.h	2ba849761e29ad1c621299489af244523ae991e1e1b4dbaa05d4f5c9d9152e9e	ours	Wait helper relocated below wake_up_page; page_waitqueue is private to filemap.c.
include/linux/pagemap.h	0a44d9b1ee7e58d695222f8a6024248194ddfd40792b00e78308343c4e904e40	ours	Retain both already corrected compound-head wait helpers.
include/linux/perf_event.h	e35271fdf7c7d7d05ac1991b27b25777e7e417c42549737459544101b604ff7c	ours	New file-returning perf_event_get already declared, plus newer perf_get_event.
include/linux/perf_event.h	fd20d8d7babb7ff1ea2c9bcf549b70af135d822ffd09eccbf4dce0e49e197e8c	ours	Preserve matching file-returning stub and extra accessor.
include/linux/ptrace.h	25abc1a5882c72a926f1e1d9a10ccd08c88da237400370a6146ab38fff3db8d2	ours	Upstream FSCREDS/REALCREDS selection and documentation already present, preserve later SCHED and IBPB flags.
include/linux/radix-tree.h	216ea1ec7572ec4518d4b006b8fe53810cd059f568c353a5b9b6b56b0771caeb	ours	Vendor retry helper already present and also clears cached tags.
include/linux/workqueue.h	6a05303559675a7099687be0cb8be26d8dbc811e121256285a35c76578be5d00	concat	Preserve explicit ordered flag bit 19 and add legacy bit 18 needed by merged macros."""
rules={}
for line in reviewed.splitlines():
    path,h,kind,reason=line.split('\t',3)
    assert (path,h) not in rules
    rules[path,h]=(kind,reason)
pat=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
before=index()
assert len(before)==820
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
            elif kind=='remove-static-dtor':
                assert ours.startswith(base) and not theirs
                value=ours[len(base):]
            elif kind=='rmqueue-cma':
                assert ours.count(b'__rmqueue(zone, order, migratetype, 0)')==1
                value=ours.replace(b'__rmqueue(zone, order, migratetype, 0)',b'__rmqueue(zone, order, migratetype)')
            elif kind=='priority':
                assert ours==b'\t\tpage = __alloc_pages_high_priority(gfp_mask, order, ac);\n\n\t\tif (page) {\n'
                prefix=b'\t\tac->zonelist = node_zonelist(numa_node_id(), gfp_mask);\n'
                assert theirs.startswith(prefix)
                value=theirs[len(prefix):]
            elif kind=='vmalloc-highmem':
                assert theirs.count(b'alloc_mask, order')==1
                value=theirs.replace(b'alloc_mask, order',b'alloc_mask|highmem_mask, order')
            elif kind=='clock-stub':
                assert ours.endswith(base)
                value=ours[:-len(base)]+theirs
            elif kind=='pagemap-entries':
                assert theirs.startswith(base)
                value=ours+theirs[len(base):]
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
with (report/'resolved-blocks-R45f.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','block_sha256','method','reason'])
    w.writerows(records)
(report/'staged-R45f.txt').write_text(''.join(p+'\n' for p in staged))
(report/'partial-R45f.txt').write_text(''.join(p+'\n' for p in partial))
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():
        remaining_blocks+=len(re.findall(rb'(?m)^<{7} ',f.read_bytes()))
counts=collections.Counter(x[2] for x in records)
summary=(f'R45f_reviewed_blocks={len(seen)}\nR45f_staged_files={len(staged)}\nR45f_partial_files={len(partial)}\nR45f_remaining_conflicted_files={len(after)}\nR45f_remaining_text_blocks={remaining_blocks}\n')
with (report/'result.txt').open('a') as f: f.write(summary)
# Correct the stale slow-path comment: this vendor intentionally retains
# its allocation zonelist. Upstream now performs only one reserve attempt.
p=pathlib.Path('mm/page_alloc.c')
data=p.read_bytes()
old_comment=b'\t\t/*\n\t\t * Ignore mempolicies if ALLOC_NO_WATERMARKS on the grounds\n\t\t * the allocation is high priority and these type of\n\t\t * allocations are system rather than user orientated\n\t\t */\n'
assert data.count(old_comment)==1
data=data.replace(old_comment,b'\t\t/* One reserve allocation attempt, retaining the allocation zonelist. */\n')
assert b'__alloc_pages_high_priority(' not in data
assert b'__rmqueue(zone, order, migratetype, 0)' not in data
assert b'__rmqueue(zone, order, migratetype, gfp_flags)' not in data
assert b'ALLOC_NO_WATERMARKS|ALLOC_CPUSET' in data
assert b'void free_compound_page(struct page *page)' in data
p.write_bytes(data)
assert str(p) in staged
subprocess.run(['git','add','--',str(p)],check=True)
p=pathlib.Path('mm/vmalloc.c')
data=p.read_bytes()
assert b'__free_kmem_pages(page, 0)' in data
assert b'alloc_kmem_pages(alloc_mask|highmem_mask, order)' in data
assert b'alloc_kmem_pages_node(node, alloc_mask|highmem_mask, order)' in data
assert str(p) in staged
p=pathlib.Path('include/linux/pagemap.h')
data=p.read_bytes()
assert data.count(b'unsigned find_get_entries_tag(')==1
assert data.count(b'static inline int wait_on_page_locked_killable(')==1
assert b'extern wait_queue_head_t *page_waitqueue(' not in data
assert str(p) in staged
# Preserve remaining source/header dependency cluster.
old,vendor,new=sys.argv[3:6]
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
