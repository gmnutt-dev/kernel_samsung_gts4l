#!/usr/bin/env python3
"""R45bc: reconcile socket diagnostics, route exceptions, ACL cleanup and perf interfaces."""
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
        if p=='net/ipv4/inet_diag.c':return o
        if p=='net/ipv4/route.c':return o
        if p=='drivers/target/target_core_tpg.c':
            assert b'list_del_init(' in o and b'num_node_acls--;' in o
            return o.splitlines(keepends=True)[0]
        if p in ('tools/perf/util/evsel.c','tools/perf/util/evsel.h'):
            assert b'perf_evsel__apply_drv_configs' in o
            return change(o,b'perf_evsel__enable(struct perf_evsel *evsel, int ncpus, int nthreads)',b'perf_evsel__enable(struct perf_evsel *evsel)')
        if p=='Documentation/filesystems/proc.txt':return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='net/ipv4/inet_diag.c':
        assert out.count(b'EXPORT_SYMBOL_GPL(inet_diag_find_one_icsk);')==1 and out.count(b'cmd == SOCK_DESTROY_BACKPORT')==1
    if p=='net/ipv4/route.c':
        assert out.count(b'static void ip_del_fnhe(')==1 and b'fnhe->fnhe_daddr = 0;' in out and b'0, false,\n\t\t\t\t\t\tjiffies + ip_rt_gc_timeout);' in out
    if p=='drivers/target/target_core_tpg.c':
        assert b'num_node_acls' not in out and out.count(b'list_del_init(&acl->acl_list);')==1 and out.count(b'list_del_init(&nacl->acl_list);')==1
    if p in ('tools/perf/util/evsel.c','tools/perf/util/evsel.h'):
        assert out.count(b'int perf_evsel__enable(struct perf_evsel *evsel)')==1 and out.count(b'int perf_evsel__disable(struct perf_evsel *evsel)')==1 and out.count(b'int perf_evsel__apply_drv_configs(')==1
    return out

rules=r"""net/ipv4/inet_diag.c 2 0 100644 ab9f8a66615d0872b586a0c2745196c58f6026be 6189cb1ebecc4add5f32c53bcf65e153b07f6504 6029157a19ed1632fbf642416c0199829bf6d7ff 75d41fd80fe8ae81858ff8c20347f584147f60ba030ae9ecfe05712a30f41d5d a7184291747f8e06ed4d5f19267ac9b51eddb7d0a21220ef1261619c9b3c118b ee57de0c2d5af0a8c52d22526039b3dc43776f687295e1f8f251b455a49c6a5f Retain vendor RCU-protected lookup with skb and offset arguments and existing SOCK_DESTROY_BACKPORT command 21.
net/ipv4/route.c 2 0 100644 85f184e429c63c8c426f58c779dc3544cf2e2a54 f30c5bbc43ba7b5f297fed676659fb0a9f5aca0a 02c62299d717b9f6c38a5227e3b3ae376e0015b6 a12cb46b20b6147d288bb0be27233983c22d2432368fc051f41ff594a80f1dfb 0c63beb7138f8291346d00671569977da021c1062449b02a116102feead88d3b 50277844d1760a8fcdd42fc15a45ec342889487d8fed3d9f4930df7de5b46820 Retain PMTU lock argument and invalidate exception destination before route flush and RCU free.
drivers/target/target_core_tpg.c 2 0 100644 5fb9dd7f08bb030d6970f05a5600af41b37257a6 ee16a45f1607ad0d84e314072d201472ab8891db 3608b1b5ecf7994d6dbff2afd52a8fa5c7a68e55 73be64acfbd98ae9c2804cb0eedc5ff9d70fa3c4539bf2db44c332dd133af462 a2b3870581e2e585d2de9aea23ef556344f059a5c5d7680deb66d3d002e09254 0cc5f427bbcbbdef585adb261c6868f7463a88870da411c7fff0d6eb05d30cb7 Preserve list_del_init but remove obsolete ACL counter matching native header.
tools/perf/util/evsel.c 1 0 100644 397fb4ed3c97b6deffeffd8f69bbceb886ac58ea 448b43ca72348ea9ba53add3bd5a37432ed0d57b cdbaf9b51e428ad4537a38ded24ee07bec54e90c ae3b53257d761922076e1d68a3d877fbe269608e82df2ff697d8c57faf5de6c9 57eaf29308b0e519d9b12037521b494223989c22e91bf49f737a96519a8f406f 3c307bb68d9201ebf65425517c613cdb12c121ad295e15d0100e1f7c718c3ff9 Preserve driver configuration ioctl and adopt native enable signature matching existing body and callers.
tools/perf/util/evsel.h 1 0 100644 0e49bd742c639c02d1aef18f421c0204faa95823 b649143ac16b0fc9e1b0753267cf6dbbbf4ca308 8e75434bd01c671a8ed2e0c0b03a139212d7001c f0bbfa94a22bbb6195069f2cc158dbe03b773d4ddbe743dbd2c146b8260c717b af5370393a5f70a21b57731ae14449a0ab8ffe2c4dd2b94ca4d8d39e260ad0ec 84d84f16b6d20b318d0ca9e45d68a5dca389ba4f2e845076569ae34c621f3767 Match native enable and disable signatures while retaining vendor configuration declaration.
Documentation/filesystems/proc.txt 1 0 100644 402ab99e409fabb1c8ec8d4ba8b6fd248e295f14 d4f8be8f63e1a8c1d8301ff1e122e53eb07966c8 843b045b4069a62c154bdf6c2723b3061bd81abd 57dd805a209d92ed0132ecee82d1e1718bec90c9e12644cff6c0359e80784641 3cf4a6f36bcf41e25f0e4e84e2b1342094fbe986c621137618d5e684553b7a83 7d0dcbc05b4e6004bdce27dde1733a5cb1d8dccf549cff8aec47597fcd170695 Preserve vendor removal of obsolete per-thread stack mapping example."""

before=index()
assert len(before)==302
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
assert len(out)==6 and len(complete)==6 and blocks==9
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bc.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==296 and remaining_blocks==1293,(len(after),remaining_blocks)
summary=(f'R45bc_staged_files={len(complete)}\nR45bc_partial_files={len(out)-len(complete)}\nR45bc_reviewed_blocks={blocks}\nR45bc_remaining_conflicted_files={len(after)}\nR45bc_remaining_text_blocks={remaining_blocks}\n')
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
