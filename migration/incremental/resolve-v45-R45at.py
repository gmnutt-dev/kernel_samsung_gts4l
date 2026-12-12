#!/usr/bin/env python3
"""R45at: reconcile CPU mask representation, AF_ALG, RCU, uprobes and multicast routing."""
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
        if p=='include/linux/cpumask.h':
            if b'extern const struct cpumask *const cpu_isolated_mask;' in o:
                return t+b'extern struct cpumask __cpu_isolated_mask;\nextern const struct cpumask *const cpu_isolated_mask;\n'
            assert b'void set_cpu_isolated(unsigned int cpu, bool isolated);' in o and not t
            return b'void set_cpu_isolated(unsigned int cpu, bool isolated);\n'
        if p=='kernel/cpu.c':
            assert b'EXPORT_SYMBOL(cpu_isolated_mask);' in o
            return t+b'\nstruct cpumask __cpu_isolated_mask __read_mostly;\nconst struct cpumask *const cpu_isolated_mask = &__cpu_isolated_mask;\nEXPORT_SYMBOL(cpu_isolated_mask);\n'
        if p=='drivers/base/cpu.c':
            assert b'core_ctl_isolated' in o
            return t+b'\t_CPU_ATTR(core_ctl_isolated, &__cpu_isolated_mask),\n'
        if p=='crypto/algif_hash.c':return o
        if p=='kernel/rcu/tree_plugin.h':return t
        if p=='kernel/events/uprobes.c':
            assert not o and b'mem_cgroup_cancel_charge' in t
            return o
        if p=='net/ipv4/ipmr.c':
            assert b'#include <linux/nospec.h>' in o and t==b'#include <net/nexthop.h>\n'
            return b'#include <linux/nospec.h>\n'+t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='kernel/cpu.c':
        assert out.count(b'to_cpumask(cpu_isolated_bits)')==3
        out=out.replace(b'to_cpumask(cpu_isolated_bits)',b'&__cpu_isolated_mask')
        assert not re.search(rb'\bcpu_(possible|present|online|active|isolated)_bits\b',out)
        assert out.count(b'EXPORT_SYMBOL(cpu_isolated_mask);')==1
        assert all(out.count(b'EXPORT_SYMBOL(__cpu_'+s+b'_mask);')==1 for s in (b'possible',b'present',b'online',b'active'))
        assert not re.search(rb'(?m)^void set_cpu_(possible|present|online|active)\(',out)
    if p=='include/linux/cpumask.h':
        assert all(out.count(b'extern struct cpumask __cpu_'+s+b'_mask;')==1 for s in (b'possible',b'present',b'online',b'active',b'isolated'))
        assert out.count(b'extern const struct cpumask *const cpu_isolated_mask;')==1
        assert out.count(b'void set_cpu_isolated(unsigned int cpu, bool isolated);')==1
    if p=='drivers/base/cpu.c':
        assert b'&cpu_isolated_mask' not in out and out.count(b'_CPU_ATTR(core_ctl_isolated, &__cpu_isolated_mask)')==1
    if p=='crypto/algif_hash.c':
        assert out.count(b'static int hash_check_key(')==1 and out.count(b'static struct proto_ops algif_hash_ops_nokey = {')==1
        assert b'atomic_dec(&pask->nokey_refcnt);' in out and b'hash_accept(sock, newsock, flags, kern)' in out
    if p=='kernel/events/uprobes.c':
        out=change(out,b'mem_cgroup_cancel_charge(kpage, memcg);',b'mem_cgroup_cancel_charge(kpage, memcg, false);')
        a=out.index(b'static int __replace_page(');e=out.index(b'/**\n * is_swbp_insn',a)
        s=out[a:e]
        assert s.count(b'mem_cgroup_cancel_charge(')==1 and s.count(b'mem_cgroup_commit_charge(')==1
        assert s.index(b'mem_cgroup_cancel_charge(')<s.index(b'mem_cgroup_commit_charge(')
    if p=='net/ipv4/ipmr.c':
        assert b'struct mr_table {' not in out and out.count(b'#include <net/nexthop.h>')==1 and out.count(b'#include <linux/nospec.h>')==1
    return out

rules=r"""include/linux/cpumask.h 2 0 59915ea5373ca798dca185070e11af88cc7745d9 50f16bd149c0d200d5c63dbdbe60e2e5dae78383 fc14275ff34e49390a6dab06b023b6c2488c9bdc 5d96ef6c2c8febcf64dbd8b3d08c79bff37ae835a17ec10cc6a59a3cfa4b6630 ec90ff2e93776c8d59917e68c7f7765708266afab440ab98062992b884207941 13ef416501b8737900ec93fdbc5f2642aa66fc5f36a7592bdd382bdcca2bc53f Integrate native direct standard masks and inline setters; retain isolated mask pointer and setter; declare isolated storage for sysfs initializer.
kernel/cpu.c 1 0 85ff5e26e23b45b34201120c758082599f995b7e e20481fcf340913824a96d15c003443710d8f788 5b9d39633ce9d9c01bac677f3575e9b301dcb394 ba0912deac7d112f803b1aea47df03ab31742c2f9ad585e9f676341d41aa8896 d46e95b8e45f0cd62c5eb385c97fbdc27af7f6984594b8f23a1b2e1890a9fb03 17e867a26722c6f461cadcdbab0c1ef2b2a6ec327ee15363b0edd24cc958c1b5 Keep native standard masks and remove obsolete setters; retain vendor isolation via concrete mask storage and exported original pointer.
drivers/base/cpu.c 1 0 91bbb1959d8d0a831b7a7f0dc6472f2e5d4937b1 4d6c3a2cba52ece5ca94c14115ffed055ea5e49c 691eeea2f19a027fe01f720dbf3b139784ea4ffc 5dd36b8feebebe3eca2f093883e8f8c934171f128c5821fba45540e23643e1cc f4a57df28d3518edc55ca8764c7205715858351336430b91b67e1b5b5b5e15fb 674c51f54596415d89611d9e7a546b461c8ac885e609f1106d733d203e14dcca Match direct CPU mask sysfs representation including vendor isolated mask attribute.
crypto/algif_hash.c 1 0 b4c24fe3dcfb5ed575350406c9dd7ece3c006aef 0c32ce5954afcfb7fbf585687089286b2139b77b 68a5ceaa04c81072f453a7b2ca2605bed39bd5a1 cfd2d990c9b2ad43f0d8d8e75ed2f3ee5242dc4f39ec25c19b193bbdd29c23a4 3eed767f05931422484bc60358da1a3d5505cb18ff1f4d8a66e5242e03fbbec5 6dcc7b93c698ac79f4719d130378c35e55f4e9ece242c9aa943a86645e5e222d Preserve vendor atomic AF_ALG key transition reference accounting and kern accept signature; avoid duplicate nokey operations.
kernel/rcu/tree_plugin.h 1 0 630c19772630cc0c2cac42e2cf751dec002e81e2 c6fc11d626f8515e7d6b20a15be5c0083e6486a7 9467a8b7e756173bc9a94cc5b9828066a9f50e16 41506825c6792f7cd5943a16e9b240d791247937e8e8f305cdab81f191298e80 dd36e31632623e93d9d9a2a5151688ec97e92dd0d0915873e42c98ce18f8ffe3 14bf718f20c314ac4e6379c62dec2a48772b601890f6a77ed7c285bbef27b85c Use native RCU lock helper with barrier while preserving vendor caller interrupt-disabled contract.
kernel/events/uprobes.c 1 0 7dad84913abfb06df2495fae555e7f8bcac2b104 190e77413006013bdd88305e767bd55f29febdfb 0167679182c08dae79cf54e0b3830fc626866ee2 883e3c102f65c7171dda3cac0f4860e07cb9a6248664a8b7d34e073847cb0f31 c841b721a2f4969cf8c8ea41f3eaec32c9fd50c9faa9b221983c82fec763504d e2a90da66436c791391136fb39643081048452d87a6fbf68ef0a7dfc549b95b0 Cancel failed page charge exactly once using compound-aware signature; never cancel after successful commit.
net/ipv4/ipmr.c 1 0 c3a38353f5dc8094de5c1dcec06ae54ab0b29a9e c4c2815b4f9b956f1ba9d5fbe73b0a44f574f000 395e2814a46d9995b63b6bc703e28433ecc26c2b fb22dd7c616552ef9824072b7d63651dea011c386ba1e4d39d8613e23566f7e1 90aa3d9583aab171742d6f393fbb426478ff329f910b324fa655a30b65274fdd 56c77e007e734d0affa3bedd66b1e1de6a38646b7caa59f7697f08fd47b8a1f9 Preserve nospec header; use moved multicast routing table declaration and native nexthop include."""

before=index()
assert len(before)==350
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1)},p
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
assert len(out)==7 and len(complete)==7 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45at.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==343 and remaining_blocks==1386,(len(after),remaining_blocks)
summary=(f'R45at_staged_files={len(complete)}\nR45at_partial_files={len(out)-len(complete)}\nR45at_reviewed_blocks={blocks}\nR45at_remaining_conflicted_files={len(after)}\nR45at_remaining_text_blocks={remaining_blocks}\n')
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
