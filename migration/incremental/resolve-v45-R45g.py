#!/usr/bin/env python3
"""R45g: reconcile page-cache exceptional-entry accounting as one cluster."""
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
assert len(before)==806
# Entire input and output were checked against workflow #11's source bundle.
rules={
 'mm/filemap.c':(
    '395b6d37eb4e4987ce597140749db8324ef02b86fde73fd71749b5420f5f02a0',
    'ee848e1f37ca291eed9bbf91249269b5027cd29089c2c52d9970fab877d3bdb2',
    ('bf09c1ee26336993280d9f83f59bd424d211ca0982d63df537a1e07678b65137','08600677fb5d6bf230c5c02a97f2ba17dde9f9256ae1b84723b719d6174d53ce'),
    (1,3),
    'Apply native DAX guard to relocated vendor page_cache_tree_insert; avoid duplicate function; adopt nrexceptional and upstream GFP_KERNEL constraint.'),
 'mm/truncate.c':(
    '470dd7ecce07c2052f243b9c8cadf47ba0c77e36f27d22a16e959eae2056dacc',
    '313d1212da818c3fb4a36a622fad12dfb839510927ed57ed009dabca5cddd027',
    ('a55dc503f01d5b9599fdfdf6440dd2a672b637fcd12da7ad8e47e81541596cba',),
    (1,),
    'Update actual shared truncation helper rather than restoring duplicated upstream body; preserve vendor fill_zero behavior.'),
 'mm/workingset.c':(
    'eb6e36343a011981847cc3d89418b393cf9d09716089281b011943b073905045',
    '474c9fdbb4cfa1cd305b622e9c497252b5ce3fc44f8c27e78eaaf81fd5d92a7b',
    ('649c631f743365680e5c4815d4e91f49929dd54b866abc080c317554f45821d3',),
    (1,),
    'Preserve vendor shadow-node helper, adopt native nrexceptional assertion and decrement.')
}
fs=pathlib.Path('include/linux/fs.h').read_bytes()
assert digest(fs)=='0657035faa51327ae7681ae801835f79556bae36e0023eb5dbba92cf030dc1b4'
assert 'include/linux/fs.h' not in before
assert re.search(rb'unsigned long\s+nrexceptional;',fs) and b'nrshadows' not in fs
out={}
for p,(expected,result,ids,choices,reason) in rules.items():
    assert set(before[p])=={'1','2','3'},p
    b=pathlib.Path(p).read_bytes()
    assert digest(b)==expected,(p,digest(b))
    ms=list(pat.finditer(b))
    assert tuple(hashlib.sha256(b'\0'.join(m.groups())).hexdigest() for m in ms)==ids,p
    for m,c in reversed(list(zip(ms,choices))):
        b=b[:m.start()]+m[c]+b[m.end():]
    if p=='mm/filemap.c':
        a=b'\t\tif (!radix_tree_exceptional_entry(p))\n\t\t\treturn -EEXIST;\n\t\tif (shadowp)'
        assert b.count(a)==1
        b=b.replace(a,a.replace(b'\t\tif (shadowp)',b'\n\t\tif (WARN_ON(dax_mapping(mapping)))\n\t\t\treturn -EINVAL;\n\n\t\tif (shadowp)'))
        assert b.count(b'static int page_cache_tree_insert(')==1
        assert b'add_to_page_cache_lru(page, mapping, offset, gfp_mask & GFP_KERNEL)' in b
    assert b.count(b'nrshadows')==(2 if p=='mm/workingset.c' else 1),p
    b=b.replace(b'nrshadows',b'nrexceptional')
    assert not re.search(rb'(?m)^(?:<{7,} |\|{7,} |>{7,} )',b),p
    assert hashlib.sha256(b).hexdigest()==result,p
    out[p]=b
# Validate every input and proposed output before staging any of the cluster.
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45g.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','normalized_input_sha256','output_sha256','rationale'])
    for p,(a,b,ids,choices,reason) in rules.items():w.writerow([p,a,b,reason])
# Report stale counter names in remaining paths, without indiscriminate replacement.
q=subprocess.run(['git','grep','-n','-w','nrshadows','--','*.c','*.h'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
assert q.returncode in (0,1),q.stderr
(report/'remaining-nrshadows-R45g.txt').write_bytes(q.stdout)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45g_staged_files={len(out)}\nR45g_remaining_conflicted_files={len(after)}\nR45g_remaining_text_blocks={remaining_blocks}\nR45g_stale_counter_matches={len(q.stdout.splitlines())}\n')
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
