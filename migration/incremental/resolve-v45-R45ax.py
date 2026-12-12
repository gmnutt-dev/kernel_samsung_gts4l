#!/usr/bin/env python3
"""R45ax: reconcile PHY registration, USB Ethernet, mlx4 and ALSA sequencer lifetimes."""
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
        if p=='drivers/net/phy/bcm63xx.c':
            assert b'bcm63xx_config_intr' in o and b'.owner = THIS_MODULE' in o
            return o.splitlines(keepends=True)[0]
        if p=='drivers/net/phy/micrel.c':
            if b'dev_walker = &phydev->mdio.dev;' in t:return t
            if b'kszphy_get_sset_count' in t:
                assert t.endswith(o)
                return change(t,b'\tu64 val;\n\n\tval = phy_read(phydev, stat.reg);\n\tif (val < 0) {\n\t\tval = UINT64_MAX;',b'\tint val;\n\n\tval = phy_read(phydev, stat.reg);\n\tif (val < 0) {\n\t\treturn UINT64_MAX;').replace(b'\t\tval = priv->stats[i];',b'\t\treturn priv->stats[i];').replace(b'\n\treturn val;\n}',b'\n}')
            assert b'.resume\t\t= kszphy_resume' in t
            return t
        if p=='drivers/net/usb/lan78xx.c':
            assert t==b'\t\tphy_mac_interrupt(phydev, 1);\n'
            return t+b'\n\t\ttasklet_schedule(&dev->bh);\n'
        if p=='drivers/net/ethernet/mellanox/mlx4/en_netdev.c':
            assert o.startswith(base) and not t and b'__mlx4_en_setup_tc' in o
            return o[len(base):]
        if p=='sound/core/seq/seq_ports.c':return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/net/phy/bcm63xx.c':assert out.count(b'.config_intr\t= bcm63xx_config_intr,')==2 and b'.driver\t\t=' not in out
    if p=='drivers/net/phy/micrel.c':
        assert out.count(b'static u64 kszphy_get_stat(')==1 and out.count(b'static int kszphy_resume(')==1
        assert b'phydev->dev;' not in out and b'.owner = THIS_MODULE' not in out
        assert b'return priv->stats[i];' in out and b'return UINT64_MAX;' in out
    if p=='drivers/net/usb/lan78xx.c':assert out.count(b'phy_mac_interrupt(phydev, 1);')==1 and out.count(b'phy_mac_interrupt(phydev, 0);')==1
    if p=='drivers/net/ethernet/mellanox/mlx4/en_netdev.c':assert b'mlx4_en_low_latency_recv' not in out and out.count(b'static int __mlx4_en_setup_tc(')==1
    if p=='sound/core/seq/seq_ports.c':
        s=out[out.index(b'int snd_seq_port_disconnect('):];s=s[:s.index(b'\n}\n')]
        assert s.count(b'down_write(&dest->list_mutex);')==1 and s.count(b'up_write(&dest->list_mutex);')==1 and s.count(b'kfree(subs);')==1
    return out

rules=r"""drivers/net/phy/bcm63xx.c 2 0 86b28052bf06e4228674085edbc4eeb599276617 9b709f78bb030c500f03593e8886a26638de96aa e741bf614c4eeca4f4c041bff53880a5ca8c7439 785184b6af4ce8c90fadd57222a88b0ddf3ecf93723a37b2a651db5116c7d8ea 13c8de693b3e814d879e591085ceac0463c5d86dedce49e0d7e2003fb1f0f181 5b8a8d4c6b9fa815bfb0eca49fc29d63d40ae33e15d6260211cb5199436baec6 Preserve vendor-specific interrupt configuration; use native MDIO registration owner handling.
drivers/net/phy/micrel.c 3 0 e13ad6cdcc2216ca1d43b78bb41cac12933fe2b4 d31e944b9c24f3b49439310d9c0d40df885c9821 dc85f7095e51038c0ebbb1182ba0d169ec0b2dd7 0f561751bb0d86f52946ac036fee192c328790e5264a29a2ecb3083e82048bd3 b991856ab643405cc156b68f21a53cad87fea85405c3c7f260efdb7086250979 3a5c5ef899847cf6af98d0e23cb5b1a9347cf59188ecb68e04fdd981c5b7d521 Use native MDIO layout and hardware statistics; detect signed register read failures and preserve full 64-bit accumulated counters.
drivers/net/usb/lan78xx.c 1 0 226668ead0d8c1ba9e6a0edf906a2122a5e74d2e b10fbfa5b4293e7578d0b37f5f2f01899f25e33e 1c299b8a162d7243c5ae94b96618c3763083e91e a95dbd57e48af160fa6efe8f31e258aeaead3b07dc32c23abd20782cd34ab7d5 0169bb154745a4a54afb3ac072d4a55fa5b50ed0d9297a620418da5d15fa425d 4f79383a7f11594d6f9da326cf970841b160d3beb6b52cd850b9aa849e2e93be Use native PHY link-change notification while retaining vendor bottom-half scheduling.
drivers/net/ethernet/mellanox/mlx4/en_netdev.c 1 0 7869f97de5daf94cb99554c51a28a610aca76348 2a83f4ce6b3a157d91f89a925021dad320fcbc4b 21e2c09602716351a21dc2762f1631a298bf05eb 8cb73c8b230cbf2828965371e68e7cb87e69d383584ef7ebbfde576dd68de286 33e27addfc93337674e7b68cc924eb5bfc613b58f532d541e94375a40ce5aac0 ac4c623fb5a26294b48365da437ccf17ecd56e852dbccecd1b41f8b99a998832 Remove obsolete custom busy-poll callback no longer registered; preserve vendor traffic-class adapter.
sound/core/seq/seq_ports.c 5 0 55170a20ae7237246f5560e14c5b5066bb52ba35 8f694438ecddb6c96d0c1f8fb75f6cc304e24cd3 fe686ee41c6da064ad4e1aa43ce172e359da1184 8d70892cecc14f407f75a53e60818614ad129440c75ed33079100e0fac8d0704 04e5688311a4acb41114c8a34ff4fda613670448afd72dfd21e6c9d817c9d66e 13c65e2b962d3f3171a5acd06529850b00968624aaf0960eb57692777d75bfca Preserve newer destination-first unsubscribe locking and vendor subscription deletion helpers."""

before=index()
assert len(before)==328
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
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
assert len(out)==5 and len(complete)==5 and blocks==12
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ax.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==323 and remaining_blocks==1344,(len(after),remaining_blocks)
summary=(f'R45ax_staged_files={len(complete)}\nR45ax_partial_files={len(out)-len(complete)}\nR45ax_reviewed_blocks={blocks}\nR45ax_remaining_conflicted_files={len(after)}\nR45ax_remaining_text_blocks={remaining_blocks}\n')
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
