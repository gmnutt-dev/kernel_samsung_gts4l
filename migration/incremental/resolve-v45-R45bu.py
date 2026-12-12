#!/usr/bin/env python3
"""R45bu: reconcile fragment and inode lifetimes, wireless parsing, PMEM and audio synchronization."""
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
# Explicit, individually reviewed conflict selections. All omitted blocks remain intact.
choices={
 'arch/arm/Kconfig':None,
 'arch/x86/include/asm/pmem.h':None,
 'arch/x86/net/bpf_jit_comp.c':None,
 'drivers/net/wireless/marvell/mwifiex/sta_ioctl.c':None,
 'fs/btrfs/inode.c':None,
 'net/ipv6/netfilter/nf_conntrack_reasm.c':None,
 'sound/core/pcm_native.c':None,
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if p=='arch/arm/Kconfig':
            if i==1:return t+b'\tselect HAVE_ARCH_HARDENED_USERCOPY\n'
            return o
        if p=='arch/x86/include/asm/pmem.h':
            if i==1:return b' * instruction. Note that the cache range is rounded to cache lines.\n * This function requires explicit ordering with an arch_wmb_pmem() call.\n'
            return o.replace(b'__arch_wb_cache_pmem(',b'arch_wb_cache_pmem(')
        if p=='arch/x86/net/bpf_jit_comp.c':return t
        if p=='drivers/net/wireless/marvell/mwifiex/sta_ioctl.c':return o if i==1 else t
        if p=='fs/btrfs/inode.c':return t
        if p=='net/ipv6/netfilter/nf_conntrack_reasm.c':
            if i==1:return b''
            return t.replace(b'inet_frag_put(&fq->q, &nf_frags)',b'inet_frag_put(&fq->q)')
        if p=='sound/core/pcm_native.c':return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='arch/arm/Kconfig':
        assert out.count(b'select HAVE_ARCH_JUMP_LABEL')==1 and out.count(b'select HAVE_ARCH_KGDB')==1
        assert out.count(b'select HAVE_CBPF_JIT')==1 and b'select HAVE_BPF_JIT' not in out
    if p=='arch/x86/include/asm/pmem.h':
        # A short copy can end at a different alignment than the requested size.
        # Conservatively flush the requested range, as the caller supplied it.
        out=change(out,b'\tif (iter_is_iovec(i)) {',b'\tif (len != bytes) {\n\t\tarch_wb_cache_pmem(addr, bytes);\n\t\treturn len;\n\t}\n\tif (iter_is_iovec(i)) {')
        assert b'__arch_wb_cache_pmem' not in out and out.count(b'static inline void arch_wb_cache_pmem(')==1
    if p=='arch/x86/net/bpf_jit_comp.c':
        assert out.count(b'pr_err("invalid BPF_LD_IMM64 insn\\n");')==1
        assert out.count(b'if (insn[0].imm == 0 && insn[1].imm == 0)')==1
    if p=='drivers/net/wireless/marvell/mwifiex/sta_ioctl.c':
        # Validate every element before accessing its header or OUI. Avoid
        # unsigned underflow in the native multi-element walker.
        out=change(out,b'\twhile (pvendor_ie) {\n\t\tif (pvendor_ie->element_id == WLAN_EID_VENDOR_SPECIFIC) {',b'\twhile (pvendor_ie) {\n\t\tif (unparsed_len < sizeof(struct ieee_types_header) ||\n\t\t    pvendor_ie->len > unparsed_len - sizeof(struct ieee_types_header))\n\t\t\treturn -EINVAL;\n\t\tif (pvendor_ie->element_id == WLAN_EID_VENDOR_SPECIFIC &&\n\t\t    pvendor_ie->len >= sizeof(wpa_oui)) {')
        assert out.count(b'while (pvendor_ie) {')==1
    if p=='fs/btrfs/inode.c':
        start=out.index(b'void btrfs_run_delayed_iputs(');end=out.index(b'\n}\n',start)+3
        body=out[start:end]
        assert b'list_splice_init' not in body and b'kfree(delayed)' not in body
        assert body.count(b'spin_lock(&fs_info->delayed_iput_lock);')==body.count(b'spin_unlock(&fs_info->delayed_iput_lock);')==2
    if p=='net/ipv6/netfilter/nf_conntrack_reasm.c':
        assert b'NFCT_FRAG6_CB(skb)->orig' not in out and b'nf_hash_frag(' not in out
        assert b'inet_frag_put(&fq->q, &nf_frags)' not in out and b'nf_ct_frag6_queue(fq, clone,' not in out
        assert out.count(b'inet_frag_put(&fq->q);')==1 and b'return ret;' in out
        assert b'NFCT_FRAG6_CB(skb)->offset = offset;' in out and b'nf_frags.rhash_params = ip6_rhash_params;' in out
    if p=='sound/core/pcm_native.c':
        assert out.count(b'down_write_nonfifo(&snd_pcm_link_rwsem);')==2 and b'down_write_nonblock' not in out
    return out

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==169
# Check the complementary APIs from the cleanly merged source.
assert b'config HAVE_CBPF_JIT' in pathlib.Path('net/Kconfig').read_bytes()
frag=pathlib.Path('include/net/inet_frag.h').read_bytes()
assert re.search(rb'inet_frag_put\(struct inet_frag_queue \*q\)',frag)
assert b'int nf_ct_frag6_gather(' in pathlib.Path('include/net/netfilter/ipv6/nf_defrag_ipv6.h').read_bytes()
assert b'err = nf_ct_frag6_gather(' in pathlib.Path('net/ipv6/netfilter/nf_defrag_ipv6_hooks.c').read_bytes()
inode=pathlib.Path('fs/btrfs/btrfs_inode.h').read_bytes()
assert re.search(rb'struct list_head\s+delayed_iput;',inode)
assert re.search(rb'long\s+delayed_iput_count;',inode)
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='68e6b9918dcb15fa2a051eb0a41212f83b718866aee8ec629107971fa5ce0ce4','R45bu aggregate source/index/output identity mismatch'
assert len(out)==7 and len(complete)==7 and blocks==16 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bu.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==162 and remaining_blocks==747,(len(after),remaining_blocks)
summary=(f'R45bu_staged_files={len(complete)}\nR45bu_partial_files={len(out)-len(complete)}\nR45bu_reviewed_blocks={blocks}\nR45bu_clean_duplicate_files={len(clean_out)}\nR45bu_remaining_conflicted_files={len(after)}\nR45bu_remaining_text_blocks={remaining_blocks}\n')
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
