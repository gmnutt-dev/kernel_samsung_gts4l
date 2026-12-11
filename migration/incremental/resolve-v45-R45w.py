#!/usr/bin/env python3
"""R45w: reviewed epoll, process locking, storage and network resolutions."""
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
    def once(data,x,y):
        assert data.count(x)==1,(x,data.count(x))
        return data.replace(x,y)
    def resolve(m):
        o,base,t=m.groups()
        if k=='ours':return o
        if k=='theirs':return t
        if k=='timestamp':return once(o,b'\t\t\tkfree_skb(skb);',b'\t\t\tskb_complete_tx_timestamp(skb, NULL);')
        if k=='epoll':return b'\tif (!(epi->event.events & EPOLLEXCLUSIVE))\n\t\tewake = 1;\n'+o
        if k=='can':return once(o,b'\tclk_disable_unprepare(priv->bus_clk);\n\tclk_disable_unprepare(priv->can_clk);',b'\tpm_runtime_put(&pdev->dev);\n')
        if k=='l2tp':
            if b'MODULE_ALIAS' in o:return once(o,b'MODULE_ALIAS_L2TP_PWTYPE(7);',b'MODULE_ALIAS_NET_PF_PROTO(PF_PPPOX, PX_PROTO_OL2TP);\nMODULE_ALIAS_L2TP_PWTYPE(7);')
            return o
        raise ValueError(k)
    b=pat.sub(resolve,b)
    if k=='timestamp':b=once(b,b'\tu8 overflow;\n\tu64 ns;\n\tu8 overflow;',b'\tu8 overflow;\n\tu64 ns;')
    if k=='epoll':b=once(b,b'\t\tsmp_store_release(&ep_pwq_from_wait(wait)->whead, NULL);\n\t}\n\n\treturn 1;',b'\t\tsmp_store_release(&ep_pwq_from_wait(wait)->whead, NULL);\n\t}\n\n\treturn ewake;')
    return b

before=index()
assert len(before)==501
rules=r"""arch/s390/kernel/head64.S	theirs	1	8106f49e5d56ffc34666b074302f31a9bf8cdaecdc39b308b81076e32077e132	8aef8f7f4ad64b631905dd362e6401b01480e9a389821c2a9d909ed5801391b3	Use extended facility list with corrected LPP byte offset; both offset definitions present.
drivers/mtd/nand/denali.c	theirs	1	b282eeac700e33a63643c4b33df89e9f3b4b3e8a13dcb914741d38502fa82e9e	9a3fd9aa43422aa4731a87c8887bd6269e3cca210cddb491567a50b19244fc2e	Match embedded MTD interface already used by denali_init.
net/core/sock_diag.c	theirs	2	d2d0569a6bceb9b18dbc9d1864871146c2ffcd972b2b6706efbbe5ea80c0b0ba	0859226a428355a5404916fc88787505ae8c113ce38e025efc4e237e192eb1c6	Use native socket destroy ABI name; earlier resolution preserves equivalent vendor alias.
drivers/net/phy/dp83640.c	timestamp	1	3e5d784ac3deed299a0d44dd197535671fb22a07be04a3231f8338648227cdf3	53c6e25a6e11e788756b4fad32b8431526237d6ddc3ce624135738d6bf44f0e0	Complete overflowed TX timestamps with NULL, preserve timeout handling, remove duplicate overflow local.
fs/eventpoll.c	epoll	1	f0588b501325980d9496b3eea0063958307abb2486a049dd753b6e6994134902	d44dfe8cc784f17e5a2c709204359e33e7406efca326a9226091dab5fe99315e	Preserve POLLFREE lifetime protection, calculate exclusive wake result before releasing wait-head reference.
fs/proc/base.c	ours	2	784c8d194f6167d0292756e93b1639b7a014238e28e8cbf4e16629823bc3c9ee	a9fd70c39da200304a7785a1e0e14bc0f3aa309efdcd5b6051fe583b072446a8	Preserve arg_lock snapshot and FOLL_ANON access restrictions.
kernel/sys.c	ours	2	6f9710ebcb5dc3984ab9c0a118d6c792178a26b91b38dbafc447fd3e7e8443d7	bd278f8ee0c10117271027ad284802a4a890762cb7f60821d30a8a4479a8d625	Preserve arg_lock serialization and paired mmap read lock.
fs/posix_acl.c	ours	1	033a16110e344d15558c4bc0b425e21bef843ed0383db7d4302a504cb0d328a0	e7b6b8004f04db93d9e5c37deaaef38855795c20485ee212b9eac2ab99449fbf	Preserve empty-name guard; relocated set_posix_acl already checks ACL permissions and inode support.
drivers/net/can/xilinx_can.c	can	1	7646b0798e12b8486139f8abaece62d7c90ec1da58cf56d3b822efa1b6e36bb8	5e2099d7138c6774a8ee076d61d5c5fad1dadc2b868e9f3bbe56c617da7cfe81	Balance runtime-PM probe reference instead of disabling clocks directly; keep expanded FIFO diagnostics.
net/l2tp/l2tp_ppp.c	l2tp	2	31d79d5ffe5b1767c82374147c01d611cfdedea222dbee76837cc0e66d3d0a50	f5f5ab592f58005e5d951dd60bb6ce3d486d04bfd65389c8959964d9d31d074c	Retain corrected PPP pseudowire value 7 and newer log flag; add native module alias while preserving legacy alias."""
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
assert len(out)==10 and blocks==14
for path,b in out.items():
    pathlib.Path(path).write_bytes(b)
    subprocess.run(['git','add','--',path],check=True)
after=index()
assert set(after)==set(before)-set(out)
with (report/'resolved-files-R45w.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','method','blocks','block_sha256','output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for path in after:
    f=pathlib.Path(path)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
summary=(f'R45w_staged_files={len(out)}\nR45w_reviewed_blocks={blocks}\nR45w_remaining_conflicted_files={len(after)}\nR45w_remaining_text_blocks={remaining_blocks}\n')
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
