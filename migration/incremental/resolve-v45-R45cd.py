#!/usr/bin/env python3
"""R45cd: reconcile overlapping BPF helpers and architecture, storage and driver interfaces."""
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
choices={
 'net/core/filter.c':None,
 'drivers/crypto/vmx/aes_cbc.c':None,
 'drivers/crypto/vmx/ghash.c':None,
 'arch/x86/kvm/vmx.c':None,
 'fs/dcache.c':None,
 'fs/ext4/inode.c':{2,3},
 'drivers/staging/wilc1000/wilc_wfi_cfgoperations.c':None,
 'sound/pci/fm801.c':None,
 'drivers/mmc/host/sdhci.c':None,
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='drivers/staging/wilc1000/wilc_wfi_cfgoperations.c':return t if i<=2 else o
        if p=='sound/pci/fm801.c':return t if i in (1,4) else o
        return o
    out=pat.sub(resolve,b)
    def replace(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a)
        out=out.replace(a,c)
    if p=='net/core/filter.c':
        a=b'\tif (unlikely(flags & ~(BPF_F_INGRESS)))\n\t\treturn -EINVAL;\n\n'
        replace(a+a,a)
        a=b'\tif (unlikely(size != sizeof(struct bpf_tunnel_key))) {\n\t\tswitch (size) {\n\t\tcase offsetof(struct bpf_tunnel_key, remote_ipv6[1]):\n\t\t\t/* Fixup deprecated structure layouts here, so we have\n\t\t\t * a common path later on.\n\t\t\t */\n\t\t\tmemcpy(compat, from, size);\n\t\t\tmemset(compat + size, 0, sizeof(compat) - size);\n\t\t\tfrom = (struct bpf_tunnel_key *)compat;\n\t\t\tbreak;\n\t\tdefault:\n\t\t\treturn -EINVAL;\n\t\t}\n\t}\n'
        replace(a,b'')
        for a in (b'BPF_CALL_4(bpf_skb_load_bytes,',b'BPF_CALL_5(bpf_l4_csum_replace,',b'BPF_CALL_3(bpf_clone_redirect,',b'BPF_CALL_2(bpf_redirect,',b'static unsigned short bpf_tunnel_key_af(',b'BPF_CALL_4(bpf_skb_get_tunnel_key,',b'BPF_CALL_4(bpf_skb_set_tunnel_key,',b'static int bpf_skb_generic_pop('):assert out.count(a)==1,a
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()=='9c77ae77fa0ce489ec0f13dbe623434d95bf0640'
        assert b'BPF_F_DONT_FRAGMENT' in out and b'ARG_PTR_TO_UNINIT_MEM' in out and b'BPF_F_MARK_MANGLED_0' in out
    if p=='drivers/crypto/vmx/aes_cbc.c':
        a=b'\t\t\tpagefault_enable();\n\t\t\tpreempt_enable();'
        assert out.count(a)==2
        out=out.replace(a,b'\t\t\tdisable_kernel_vsx();\n'+a)
        assert out.count(b'enable_kernel_vsx();')==out.count(b'disable_kernel_vsx();')==3
    if p=='drivers/crypto/vmx/ghash.c':
        a=b'\t\tpagefault_enable();\n\t\tpreempt_enable();'
        assert out.count(a)==2
        out=out.replace(a,b'\t\tdisable_kernel_vsx();\n'+a)
        assert out.count(b'enable_kernel_vsx();')==out.count(b'disable_kernel_vsx();')==3
        assert out.count(b'__ghash_block(ctx, dctx);')==2
    if p=='arch/x86/kvm/vmx.c':
        assert out.count(b'vmx_disable_intercept_for_msr(msr_bitmap, MSR_FS_BASE, MSR_TYPE_RW);')==1
        assert b'vmx_msr_bitmap_legacy_x2apic' not in out and b'kvm_x86_ops->sync_pir_to_irr = vmx_sync_pir_to_irr_dummy;' in out
    if p=='fs/dcache.c':
        replace(b'bool is_subdir(struct dentry *new_dentry, struct dentry *old_dentry)\n{\n\tint subdir;',b'bool is_subdir(struct dentry *new_dentry, struct dentry *old_dentry)\n{\n\tbool subdir;')
        assert out.count(b'void take_dentry_name_snapshot(')==1 and out.count(b'void release_dentry_name_snapshot(')==1
        assert b'read_seqlock_excl(&rename_lock);' in out
    if p=='fs/ext4/inode.c':
        assert out.count(b'struct inode *__ext4_iget(')==1 and out.count(b'int ext4_get_projid(')==1
        assert b'rc = ext4_truncate(inode);\n\t\t\tif (rc)\n\t\t\t\terror = rc;' in out
    if p=='drivers/staging/wilc1000/wilc_wfi_cfgoperations.c':
        out=out.replace(b'IEEE80211_BAND_2GHZ',b'NL80211_BAND_2GHZ')
        assert b'freq = ieee80211_channel_to_frequency((s32)network_info->u8channel, NL80211_BAND_2GHZ);' in out
        assert b'rssi = get_rssi_avg(network_info);' in out and b'||\n\t\t\t\t    direct_scan)' in out
    if p=='sound/pci/fm801.c':
        assert b'chip->pci' not in out and out.count(b'devm_free_irq(chip->dev, chip->irq, chip);')==1
        assert out.count(b'snd_fm801_chip_init(chip);')==3
        assert b'\t\tsnd_ac97_resume(chip->ac97);\n\t\tsnd_ac97_resume(chip->ac97_sec);' in out
    if p=='drivers/mmc/host/sdhci.c':
        a=b'\tpresent = sdhci_do_get_cd(host);\n\tif (present < 0) {'
        # Use the native callback while keeping Samsung's DAT0 polling and fallback.
        replace(a,b'\tpresent = mmc->ops->get_cd(mmc);\n\tif (present < 0) {')
        assert out.count(b'while (sdhci_card_busy(mmc) && --tries)')==1
    return out

before=index()
assert len(before)==132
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='cf3cd0d7fe1c6b82ccee4fd7be0adc856e362ea3ad5a046f352a64603c93bcdb','R45cd aggregate source/index/output identity mismatch'
assert len(out)==9 and len(complete)==8 and blocks==36 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cd.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==124 and remaining_blocks==542,(len(after),remaining_blocks)
summary=(f'R45cd_staged_files={len(complete)}\nR45cd_partial_files={len(out)-len(complete)}\nR45cd_reviewed_blocks={blocks}\nR45cd_clean_duplicate_files={len(clean_out)}\nR45cd_remaining_conflicted_files={len(after)}\nR45cd_remaining_text_blocks={remaining_blocks}\n')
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
