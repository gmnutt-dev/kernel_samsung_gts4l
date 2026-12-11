#!/usr/bin/env python3
"""R45ab: reviewed wireless, mount propagation, tracing and firmware selftest resolutions."""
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
def transform(b,k):
    def resolve(m):
        o,base,t=m.groups()
        if k=='ours':return o
        if k=='theirs':return t
        if k=='sta':return t+o if b'Copyright' in o else o
        if k=='firmware':return t.replace(b'/trigger_request;',b'/trigger_request 2> /dev/null;').replace(b'/trigger_async_request;',b'/trigger_async_request 2> /dev/null;')
        raise ValueError(k)
    return pat.sub(resolve,b)

before=index()
assert len(before)==454
rules=r"""arch/x86/kernel/cpu/perf_event_intel_lbr.c	theirs	2	03eae635a24186c6041dbbdd8ccba665a155058a4fe73340887ffdec3ed2bcde	e3bc569816bddf110213afafe0af4b626f039659f933649c6c155c10db1945c3	Mask software-only bits before programming MSR and honor LBR_NO_INFO in reader.
arch/x86/mm/fault.c	ours	3	e4839d1da6683062ab1e767096f3fc9a7274e38880fbc64924e7761172f1dc19	aa0062d201b22822937b31479dbe827184720dee49a0acc25077c251fb233508	Preserve later pmd_large and pud_large guards; both helpers exist in vendor header.
tools/testing/selftests/firmware/fw_filesystem.sh	firmware	2	0ba01ea0a7261cc0f69b238243db1bf93daaf313b20e2ab9c2d4d77670a3d202	5ba04ea846a06f91ba92ea8e08bb7731ec8af3d8a910009a3613ef74fff7f0ae	Add upstream async empty-name rejection test while retaining stderr suppression.
drivers/net/ethernet/intel/fm10k/fm10k_pci.c	theirs	2	4a5087b1dfc8c74a2298233ac23c0746bdc529b8ef8c334248a8bfcfaaf8679b	67214df8cd156c51bef1b69aa9ff0de4834a8986afb3ffa89af03fc9aae5ce9b	Both sides implement identical queue initialization and error paths; adopt upstream formatting.
net/mac80211/sta_info.c	sta	2	95a419ad2ed705175c6280d4318586db4b26c5161d07ce1063010661a8251196	0a0087a0479047cc2558718657890580f6d2ed59e4c6e1fcba62c4db2d6648af	Preserve newer insertion ownership and locking; retain both copyright notices.
kernel/trace/trace.c	ours	1	2cb33806cc04b4f90baa64be427417f6729427abedc62c957f5bc6c4e25dfe77	8931d089954a78d9b42d87b29db4efb6c035da9c5203bc4092463a624147ab3f	Preserve newer stack skip count dependent on regs and trace array argument.
fs/pnode.c	ours	1	955959b874ff796db827280e981a155c1bf384897f8276a8f8303c8c66f44f0a	0d517a8d615b69a328d479e8ee51d36d4af5d104f16faf923043305d9b51ea61	Preserve newer mount propagation traversal; upstream peer check already implemented below.
drivers/net/wireless/ath/ath10k/txrx.c	ours	3	d9b8985cc0e9076f72eb0b77e462f9e46cf57ff03659149df17a3a7ccb0da354	ba002ec033375296e6d30dacec6dc5c3ee3227b62305f9927ead728ae23a58c2	Preserve later TX queue accounting; obsolete limit_mgmt_desc has no remaining consumers."""
out={}
records=[]
blocks=0
for line in rules.splitlines():
    path,kind,n,expected,result,reason=line.split('\t',5)
    assert set(before[path])=={'1','2','3'},path
    b=pathlib.Path(path).read_bytes()
    ms=list(pat.finditer(b))
    assert len(ms)==int(n),path
    assert hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest()==expected,path
    b=transform(b,kind)
    assert not re.search(rb'(?m)^(?:<{7,}|\|{7,}|>{7,})(?=[: ]|$)',b),path
    assert hashlib.sha256(b).hexdigest()==result,path
    out[path]=b
    blocks+=len(ms)
    records.append((path,kind,n,expected,result,reason))
assert len(out)==8 and blocks==16
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45ab.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45ab_staged_files={len(out)}\nR45ab_reviewed_blocks={blocks}\nR45ab_remaining_conflicted_files={len(after)}\nR45ab_remaining_text_blocks={remaining_blocks}\n')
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
