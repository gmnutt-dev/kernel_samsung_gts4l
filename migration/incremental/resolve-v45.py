#!/usr/bin/env python3
"""R45a: conservative, reproducible full-file resolution of v4.5 conflicts."""
import collections
import csv
import hashlib
import pathlib
import re
import subprocess
import sys
import zipfile

vendor, old, new = sys.argv[1:4]
stage, report = map(pathlib.Path, sys.argv[4:6])
def git(*args):
    return subprocess.check_output(['git', *args])

# Exact input IDs from corrected audit #4. All v4.4 -> v4.5 changes in
# these files were compared with the later architecture already in Samsung.
manual = {
    'arch/arm64/kernel/head.S': (
        ('23cfc08fc8ba88683600d7618acb9bdb400ae2b9','bef5ad786f79584906a92383190a6b46f9084f99','917d98108b3f05d9b1013020f9f576a3db776bc6'),
        'BSS memset; primary/secondary SP_EL0; guarded EL2 PMU probe already present. Preserve Samsung header, KASLR, relocation, thread-info-in-task and improved PMU handling.'),
    'arch/arm64/mm/proc.S': (
        ('cacecc4ad3e5bafc07ed0f6de5b2eda8da84a00c','3e8ffc8871f71880e3c96594bae4a711bf178f0c','c164d2cb35c05f12e7266592ee52a3b425483670'),
        'Both PMUSERENR reset calls present; old .text.init section replaced by later explicit .idmap.text placement, needed by native identity-mapped CPU setup.'),
    'arch/arm64/mm/init.c': (
        ('17bf39ac83ba073109118817c3ab72346ae3824b','8095e96eeb6ab9d0fde6f4f32489eb5678288da1','7802f216a67a588ab778b7d2b7649a2979e68b87'),
        '__init annotations, pfn_valid map-memory check plus overflow guard, VMEMMAP_START, and no active free_alternatives_memory call already present. Preserve RKP assignment and later memory layout.'),
    'arch/arm64/mm/mmu.c': (
        ('873e363048c6c661eda620bbd4f826ba568c5ba7','7734e2c008e1084286fbb2d62772c3132b3a924e','58faeaa7fbdc6c73a73319e15c18bbd2a0948f06'),
        'Alignment check and phys mask in init_pgd; raw virtual PGD index; NOMAP skip; empty_zero_page in BSS with head.S dsb ishst after memset. Preserve later mappings, Samsung RKP and DMA handling.'),
}
def index_conflicts():
    d = collections.defaultdict(dict)
    for entry in git('ls-files','-u','-z').split(b'\0'):
        if not entry: continue
        meta,path = entry.split(b'\t',1)
        mode,oid,slot = meta.decode().split()
        d[path.decode('utf-8','surrogateescape')][slot] = (mode,oid)
    return d

def tree(rev):
    d = {}
    for entry in git('ls-tree','-r','-z',rev).split(b'\0'):
        if not entry: continue
        meta,path = entry.split(b'\t',1)
        mode,kind,oid = meta.decode().split()
        d[path.decode('utf-8','surrogateescape')] = (mode,oid)
    return d

def blob(oid):
    return git('cat-file','blob',oid)

def unique_position(data, pattern):
    if not pattern: return None
    positions = []
    pos = data.find(pattern)
    while pos != -1:
        if pos == 0 or data[pos-1:pos] == b'\n':
            positions.append(pos)
            if len(positions) > 1: return None
        pos = data.find(pattern,pos+1)
    return positions[0] if len(positions) == 1 else None

def exact_postimages(path, contents):
    # Require all upstream hunks, not just the conflicted portions, to
    # have unique, exact postimages (including context) and no old image
    # in that location. No fuzzy matching, whitespace normalization,
    # mode changes, renames, deletes, add/add, or binary resolutions.
    diff = git('diff','--no-renames','--no-ext-diff','--no-textconv','--unified=3',old,new,'--',path)
    if b'\x00' in contents or b'\\ No newline at end of file' in diff:
        return None
    hunks = []
    for line in diff.splitlines(keepends=True):
        if line.startswith(b'@@ '):
            hunks.append([])
        elif hunks:
            if not line.startswith((b' ',b'+',b'-')): return None
            hunks[-1].append(line)
    if not hunks: return None
    spans = []
    for h in hunks:
        if sum(l.startswith(b' ') for l in h)<3: return None
        pre = b''.join(l[1:] for l in h if l[:1] in (b' ',b'-'))
        post = b''.join(l[1:] for l in h if l[:1] in (b' ',b'+'))
        if not pre or not post or pre == post: return None
        pos = unique_position(contents,post)
        if pos is None: return None
        # Refuse even ambiguous preimage occurrence elsewhere.
        if any(m.start()==0 or contents[m.start()-1:m.start()]==b'\n' for m in re.finditer(re.escape(pre),contents)):
            return None
        spans.append((pos,pos+len(post)))
    if any(a[1]>b[0] for a,b in zip(sorted(spans),sorted(spans)[1:])): return None
    return len(hunks)

conflicts = index_conflicts()
assert len(conflicts)==913, f'Unexpected conflict inventory: {len(conflicts)}'
trees = [tree(x) for x in (old,vendor,new)]
resolved = []
remaining = []
for path,d in sorted(conflicts.items()):
    if path in manual:
        ids, reason = manual[path]
        assert set(d)=={'1','2','3'} and tuple(d[str(i)][1] for i in (1,2,3))==ids, path
        kind = 'reviewed-superseding-backport'
    elif set(d)=={'1','2','3'} and all(d[str(i)]==trees[i-1].get(path) for i in (1,2,3)) and len({m for m,o in d.values()})==1 and d['2'][0] in ('100644','100755'):
        n = exact_postimages(path,blob(d['2'][1]))
        if n is None:
            remaining.append(path)
            continue
        kind = 'exact-context-existing-upstream'
        reason = f'All {n} complete upstream hunks have unique exact postimages with context; no upstream preimage remains.'
    else:
        remaining.append(path)
        continue
    subprocess.run(['git','checkout','--ours','--',path],check=True,stdout=subprocess.DEVNULL)
    subprocess.run(['git','add','--',path],check=True)
    assert git('rev-parse',':'+path).decode().strip()==d['2'][1], path
    resolved.append((path,kind,reason,d['1'][1],d['2'][1],d['3'][1]))

assert set(index_conflicts())==set(remaining)
assert len(resolved)+len(remaining)==len(conflicts)
with (report/'resolved.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','rationale','base_blob','vendor_blob','upstream_blob'])
    w.writerows(resolved)
counts=collections.Counter(x[1] for x in resolved)
(report/'result.txt').write_text('stage=R45a\ninitial_conflicts='+str(len(conflicts))+'\nresolved='+str(len(resolved))+'\n'+''.join(f'{k}={v}\n' for k,v in sorted(counts.items()))+'status=partial-resolution-not-compiled\n')
# Small, focused source bundle for next review; full conflict index and
# staged patch stay on the RAM disk. Limit uncompressed payload to 16 MiB.
# Bundle all remaining ARM64 and MM files that fit, in priority order.
budget=16*1024*1024
used=0
with zipfile.ZipFile(report/'next-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in sorted(remaining,key=lambda p:(0 if p=='Makefile' else 1 if p.startswith('arch/arm64/') else 2 if p.startswith('mm/') else 3,p)):
        if not (p=='Makefile' or p.startswith(('arch/arm64/','mm/'))): continue
        d=conflicts[p]
        if any(m not in ('100644','100755') for m,o in d.values()): continue
        data=[(f'{slot}/{p}',blob(oid)) for slot,(mode,oid) in sorted(d.items())]
        if pathlib.Path(p).is_file() and not pathlib.Path(p).is_symlink():
            data.append((f'merged/{p}',pathlib.Path(p).read_bytes()))
        n=sum(len(v) for _,v in data)
        if used+n>budget: continue
        for name,value in data: z.writestr(name,value)
        used+=n
print((report/'result.txt').read_text())
