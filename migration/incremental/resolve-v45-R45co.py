#!/usr/bin/env python3
"""R45co: reconcile TIPC private link structures and ARM GIC per-controller irq chips."""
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
choices={p:None for p in ('net/tipc/link.c','net/tipc/link.h','net/tipc/node.c','net/tipc/bcast.c','drivers/irqchip/irq-gic.c')}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if p=='net/tipc/link.c':return m[1] if i==3 else m[3] if i!=2 else b''
        if p=='drivers/irqchip/irq-gic.c':
            if i==1:return m[3]
            return m[1].replace(b'#ifdef CONFIG_SMP\n\t.irq_set_affinity\t= gic_set_affinity,\n#endif\n',b'')
        return m[3]
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a,out.count(a))
        out=out.replace(a,c)
    if p=='net/tipc/link.c':
        # Link implementation is private after upstream's reorganization.
        # Retain the vendor's queue-and-send-after-unlock approach rather
        # than sending through the obsolete and uninitialized media_addr.
        once(b'\tstruct tipc_media_addr *media_addr;\n',b'')
        once(b' * @media_addr: media address to use when sending messages over link\n',b'')
        for name,arg,old,new in ((b'tolerance',b'tol',b'tol, 0',b'tol, 0'),(b'prio',b'prio',b'0, prio',b'0, prio')):
            once(b'void tipc_link_set_'+name+b'(struct tipc_link *l, u32 '+arg+b')',b'void tipc_link_set_'+name+b'(struct tipc_link *l, u32 '+arg+b',\n\t\t\t     struct sk_buff_head *xmitq)')
            once(b'tipc_link_proto_xmit(l, STATE_MSG, 0, 0, '+old+b');',b'tipc_link_build_proto_msg(l, STATE_MSG, 0, 0, '+new+b', xmitq);')
        once(b'\tif (nla_put_u32(msg->skb, TIPC_NLA_PROP_WIN,\n\t\t\tlink->window))\n\t\tgoto prop_msg_full;\n\tif (nla_put_u32(msg->skb, TIPC_NLA_PROP_PRIO, link->priority))\n\t\tgoto prop_msg_full;',b'\tif (nla_put_u32(msg->skb, TIPC_NLA_PROP_WIN,\n\t\t\tlink->window))\n\t\tgoto prop_msg_full;')
        assert b'tipc_link_proto_xmit(' not in out and b'tipc_nl_link_set(' not in out and b'tipc_nl_link_policy' not in out
        assert out.count(b'int tipc_nl_add_bc_link(')==1 and out.count(b'struct tipc_link {')==1 and out.count(b'struct tipc_stats {')==1
        assert b'if (skb_linearize(skb))\n\t\t\tgoto exit;' in out
    if p=='net/tipc/link.h':
        for name,arg in ((b'tolerance',b'tol'),(b'prio',b'prio')):
            once(b'void tipc_link_set_'+name+b'(struct tipc_link *l, u32 '+arg+b');',b'void tipc_link_set_'+name+b'(struct tipc_link *l, u32 '+arg+b',\n\t\t\t     struct sk_buff_head *xmitq);')
        assert b'struct tipc_link {' not in out and b'struct tipc_stats {' not in out
    if p=='net/tipc/bcast.c':
        assert b'int tipc_nl_add_bc_link(' not in out and b'__tipc_nl_add_bc_link_stat(' not in out
        assert out.count(b'const char tipc_bclink_name[] = "broadcast-link";')==1
    if p=='net/tipc/node.c':
        # Retain the vendor's NUL-terminated link name validation at the
        # new location. Give callers a reference acquired under RCU.
        once(b'\t\t.type = NLA_STRING,\n\t\t.len = TIPC_MAX_LINK_NAME',b'\t\t.type = NLA_NUL_STRING,\n\t\t.len = TIPC_MAX_LINK_NAME')
        once(b' * Returns pointer to node owning the link, or 0 if no matching link is found.',b' * Returns a referenced node owning the link, or NULL if none is found.')
        once(b'if (l && !strcmp(tipc_link_name(l), link_name)) {',b'if (l && !strcmp(tipc_link_name(l), link_name) &&\n\t\t\t    kref_get_unless_zero(&n->kref)) {')
        start=out.index(b'int tipc_nl_node_set_link(');end=out.index(b'\n}\n',start)+3
        fn=out[start:end]
        assert fn.count(b'\tint bearer_id;')==1
        fn=fn.replace(b'\tint bearer_id;',b'\tunsigned int bearer_id;')
        fn=fn.replace(b'\tstruct tipc_node *node;',b'\tstruct tipc_node *node;\n\tstruct tipc_link_entry *le;\n\tstruct tipc_media_addr maddr;\n\tstruct sk_buff_head xmitq;')
        fn=fn.replace(b'\ttipc_node_read_lock(node);\n\n\tlink = node->links[bearer_id].link;',b'\t__skb_queue_head_init(&xmitq);\n\tif (!node)\n\t\treturn -EINVAL;\n\tle = &node->links[bearer_id];\n\ttipc_node_read_lock(node);\n\tspin_lock_bh(&le->lock);\n\tlink = le->link;')
        # No second null test after taking the reference.
        fn=fn.replace(b'\t__skb_queue_head_init(&xmitq);\n\tif (!node)\n\t\treturn -EINVAL;',b'\t__skb_queue_head_init(&xmitq);')
        fn=fn.replace(b'if (!link) {',b'if (!link || strcmp(tipc_link_name(link), name)) {')
        fn=fn.replace(b'\t\t\ttipc_link_set_tolerance(link, tol);',b'\t\t\ttipc_link_set_tolerance(link, tol, &xmitq);').replace(b'\t\t\ttipc_link_set_prio(link, prio);',b'\t\t\ttipc_link_set_prio(link, prio, &xmitq);')
        fn=fn.replace(b'out:\n\ttipc_node_read_unlock(node);',b'out:\n\tmaddr = le->maddr;\n\tspin_unlock_bh(&le->lock);\n\ttipc_node_read_unlock(node);\n\tif (!skb_queue_empty(&xmitq))\n\t\ttipc_bearer_xmit(net, bearer_id, &xmitq, &maddr);\n\ttipc_node_put(node);')
        assert fn.count(b'tipc_node_put(node);')==1 and fn.count(b'spin_lock_bh(&le->lock);')==1 and fn.count(b'spin_unlock_bh(&le->lock);')==1
        assert fn.index(b'tipc_node_read_unlock(node);')<fn.index(b'tipc_bearer_xmit(net,')
        out=out[:start]+fn+out[end:]
        start=out.index(b'int tipc_nl_node_get_link(');end=out.index(b'\n}\n',start)+3
        fn=out[start:end].replace(b'\t\tint bearer_id;',b'\t\tunsigned int bearer_id;')
        fn=fn.replace(b'\t\tstruct tipc_link *link;',b'\t\tstruct tipc_link *link;\n\t\tstruct tipc_link_entry *le;')
        fn=fn.replace(b'\t\tif (!node)\n\t\t\treturn -EINVAL;',b'\t\tif (!node) {\n\t\t\tnlmsg_free(msg.skb);\n\t\t\treturn -EINVAL;\n\t\t}')
        fn=fn.replace(b'\t\ttipc_node_read_lock(node);\n\t\tlink = node->links[bearer_id].link;\n\t\tif (!link) {\n\t\t\ttipc_node_read_unlock(node);',b'\t\tle = &node->links[bearer_id];\n\t\ttipc_node_read_lock(node);\n\t\tspin_lock_bh(&le->lock);\n\t\tlink = le->link;\n\t\tif (!link || strcmp(tipc_link_name(link), name)) {\n\t\t\tspin_unlock_bh(&le->lock);\n\t\t\ttipc_node_read_unlock(node);\n\t\t\ttipc_node_put(node);')
        fn=fn.replace(b'\t\terr = __tipc_nl_add_link(net, &msg, link, 0);\n\t\ttipc_node_read_unlock(node);',b'\t\terr = __tipc_nl_add_link(net, &msg, link, 0);\n\t\tspin_unlock_bh(&le->lock);\n\t\ttipc_node_read_unlock(node);\n\t\ttipc_node_put(node);')
        assert fn.count(b'tipc_node_put(node);')==2 and fn.count(b'spin_unlock_bh(&le->lock);')==2
        out=out[:start]+fn+out[end:]
        start=out.index(b'int tipc_nl_node_reset_link_stats(');end=out.index(b'\n}\n',start)+3
        fn=out[start:end].replace(b'if (!link) {',b'if (!link || strcmp(tipc_link_name(link), link_name)) {')
        fn=fn.replace(b'\t\ttipc_node_read_unlock(node);\n\t\treturn -EINVAL;',b'\t\ttipc_node_read_unlock(node);\n\t\ttipc_node_put(node);\n\t\treturn -EINVAL;')
        fn=fn.replace(b'\ttipc_node_read_unlock(node);\n\treturn 0;',b'\ttipc_node_read_unlock(node);\n\ttipc_node_put(node);\n\treturn 0;')
        assert fn.count(b'tipc_node_put(node);')==2
        out=out[:start]+fn+out[end:]
        assert b'n_ptr->' not in out and out.count(b'rwlock_init(&n->lock);')==1
        assert out.count(b'spin_lock_init(&n->links[i].lock);')==1 and out.count(b'hlist_add_head_rcu(&n->hash,')==1
    if p=='drivers/irqchip/irq-gic.c':
        # The distributor bitmap is indexed by hardware interrupt number;
        # irq_find_mapping takes that number, not a legacy Linux IRQ offset.
        assert out.count(b'i + gic->irq_offset')==2
        out=out.replace(b'i + gic->irq_offset',b'i')
        once(b'gic_chip.flags |= gic_arch_extn.flags;',b'gic->chip.flags |= gic_arch_extn.flags;')
        assert b'irq_offset' not in out and out.count(b'struct irq_chip chip;')==1
        assert out.count(b'.irq_set_wake\t\t= gic_set_wake,')==1 and out.count(b'.irq_retrigger\t\t= gic_retrigger,')==1
        assert out.count(b'gic->chip.irq_set_affinity = gic_set_affinity;')==1
    return out

before=index()
assert len(before)==76
assert b'extern const char tipc_bclink_name[];' in pathlib.Path('net/tipc/bcast.h').read_bytes()
assert b'kref_get_unless_zero(' in pathlib.Path('include/linux/kref.h').read_bytes()
assert re.search(rb'struct tipc_link \*bcl;',pathlib.Path('net/tipc/core.h').read_bytes())
records=[];out={};complete=set();clean_out={};blocks=0
for p in sorted(choices):
    b=pathlib.Path(p).read_bytes();ms=list(pat.finditer(b))
    o=transform(p,b);left=len(list(pat.finditer(o)))
    assert b!=o,p
    for marker in (b'<',b'|',b'>'):
        assert len(re.findall(rb'(?m)^'+re.escape(marker)+rb'{7,}(?= |$)',o))==left,p
    assert len(ms)-left==(len(ms) if choices[p] is None else len(choices[p])),p
    records.append((p,len(ms),left,','.join(':'.join((s,*v)) for s,v in sorted(before[p].items())),hashlib.sha256(b'\0'.join(x for m in ms for x in m.groups())).hexdigest(),digest(b),digest(o)))
    blocks+=len(ms)-left;out[p]=o
    if left==0:complete.add(p)
for p in sorted(clean_paths):
    b=pathlib.Path(p).read_bytes();o=clean_transform(p,b)
    assert b!=o and p not in before and not pat.search(b) and not pat.search(o),p
    entry=git('ls-files','-s','--',p).decode().strip().split()
    assert len(entry)==4 and entry[0]=='100644' and entry[2]=='0' and entry[3]==p,p
    assert git('hash-object',p).decode().strip()==entry[1],p
    records.append((p,0,0,'clean','-',digest(b),digest(o)))
    clean_out[p]=o
manifest='\n'.join('\t'.join(map(str,r)) for r in records)+'\n'
assert hashlib.sha256(manifest.encode()).hexdigest()=='2925653d12e38a38b582450118b722e9ef1b4242cfa32bce4c4ddf589d84a8a2','R45co aggregate source/index/output identity mismatch'
assert len(out)==5 and len(complete)==5 and blocks==10 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45co.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==71 and remaining_blocks==238,(len(after),remaining_blocks)
summary=(f'R45co_staged_files={len(complete)}\nR45co_partial_files={len(out)-len(complete)}\nR45co_reviewed_blocks={blocks}\nR45co_clean_duplicate_files={len(clean_out)}\nR45co_remaining_conflicted_files={len(after)}\nR45co_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','include/net/af_unix.h','net/unix/garbage.c','include/net/scm.h','net/core/scm.c','drivers/iommu/io-pgtable.h','drivers/iommu/io-pgtable-arm.c','drivers/iommu/arm-smmu.c','drivers/iommu/arm-smmu-v3.c','include/linux/memremap.h','arch/arm/tools/syscall.tbl','arch/arm/tools/Makefile','arch/arm/kernel/entry-common.S','fs/read_write.c','include/linux/syscalls.h','include/linux/shmem_fs.h','mm/shmem.c','fs/proc/task_mmu.c','include/linux/dax.h','fs/dax.c','include/media/media-device.h','drivers/media/media-device.c','drivers/media/media-entity.c','drivers/media/media-devnode.c','include/media/media-devnode.h','net/tipc/core.h','net/tipc/bcast.h','net/tipc/netlink.c','net/tipc/node.h','net/tipc/bearer.c','net/tipc/bearer.h','drivers/net/wireless/intel/iwlwifi/mvm/fw-dbg.c','drivers/net/wireless/intel/iwlwifi/mvm/Makefile','drivers/gpu/drm/msm/dsi/phy/dsi_phy.c','drivers/gpu/drm/msm/dsi/phy/dsi_phy.h','drivers/gpu/drm/msm/dsi/pll/dsi_pll.c','drivers/gpu/drm/msm/dsi/pll/dsi_pll.h','arch/powerpc/include/asm/nohash/pgtable.h','arch/powerpc/include/asm/book3s/32/pgtable.h','arch/powerpc/include/asm/book3s/64/pgtable.h','include/media/media-entity.h','include/linux/device.h','include/linux/pm_domain.h','drivers/base/power/common.c','kernel/sched/sched.h','kernel/sched/core.c','net/bluetooth/hci_request.c','net/bluetooth/hci_request.h','include/net/bluetooth/hci_core.h','include/net/bluetooth/bluetooth.h','include/linux/xattr.h','include/net/udp_tunnel.h','net/ipv6/ip6_udp_tunnel.c','drivers/clk/qcom/clk-alpha-pll.c','drivers/clk/qcom/clk-alpha-pll.h','drivers/clk/qcom/Makefile','drivers/clk/qcom/Kconfig','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
