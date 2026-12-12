#!/usr/bin/env python3
"""R45bi: reconcile hardened user copies, atomic tests, wireless and ACPI video."""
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
        if p=='lib/strncpy_from_user.c': return o
        if p=='lib/atomic64_test.c':
            if b'#include' in o:return o
            return t+o
        if p=='drivers/net/wireless/intel/iwlwifi/iwl-nvm-parse.c':
            return change(o,b'#define IWL_4165_DEVICE_ID 0x5501\n\n',b'')
        if p=='drivers/net/wireless/broadcom/brcm80211/brcmfmac/core.c':
            return o.replace(b'ifp->bssidx',b'ifp->bsscfgidx').replace(b'brcmf_ifname(drvr, ifp->bsscfgidx)',b'brcmf_ifname(ifp)')
        if p=='drivers/acpi/video_detect.c':return o+t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='lib/strncpy_from_user.c':
        out=change(out,b'\t\tchar c;\n\t\tint ret;\n\n\t\tret = __get_user(c, src + res);\n\t\tif (ret)\n\t\t\treturn -EFAULT;',b'\t\tchar c;\n\n\t\tunsafe_get_user(c, src + res, efault);')
        assert out.count(b'unsafe_get_user(')==3 and out.count(b'user_access_begin(src, max)')==1 and out.count(b'user_access_end();')==1 and b'check_object_size(dst, count, false);' in out
    if p=='lib/atomic64_test.c':
        for macro in (b'FAMILY_TEST',b'TEST_FETCH',b'TEST_RETURN',b'TEST_ARGS',b'FETCH_FAMILY_TEST',b'RETURN_FAMILY_TEST',b'XCHG_FAMILY_TEST',b'CMPXCHG_FAMILY_TEST',b'INC_RETURN_FAMILY_TEST',b'DEC_RETURN_FAMILY_TEST'):
            assert out.count(b'#define '+macro+b'(')==1,macro
        assert out.count(b'FETCH_FAMILY_TEST(, fetch_add,')==2 and out.count(b'RETURN_FAMILY_TEST(, add_return,')==2
    if p=='drivers/net/wireless/intel/iwlwifi/iwl-nvm-parse.c':
        assert b'IWL_4165_DEVICE_ID' not in out and out.count(b'iwl_nvm_no_wide_in_5ghz(')==2 and b'sku == 5 || sku == 9' in out
    if p=='drivers/net/wireless/broadcom/brcm80211/brcmfmac/core.c':
        out=change(out,b'\tstruct ethhdr *eh;\n\n\tbrcmf_dbg(DATA, "Enter, bsscfgidx=',b'\tstruct ethhdr *eh;\n\tunsigned int len;\n\n\tbrcmf_dbg(DATA, "Enter, bsscfgidx=')
        out=change(out,b'\tret = brcmf_fws_process_skb(ifp, skb);',b'\tlen = skb->len;\n\tret = brcmf_fws_process_skb(ifp, skb);')
        out=change(out,b'\t\tifp->stats.tx_bytes += skb->len;',b'\t\tifp->stats.tx_bytes += len;')
        assert b'ifp->bssidx' not in out and b'brcmf_ifname(drvr,' not in out and b'skb_realloc_headroom(' not in out and out.count(b'ret = skb_cow_head(skb, drvr->hdrlen);')==1
    if p=='drivers/acpi/video_detect.c':
        for name in (b'HP 635 Notebook PC',b'530U4E/540U4E',b'Vostro V131',b'Dell System XPS L702X',b'NL5xRU'):
            assert b'DMI_MATCH(' in out and name in out
        assert b'Inspiron 5737' not in out
    return out

rules=r"""lib/strncpy_from_user.c 3 0 100644 e0af6ff73d146cfa3356080ebcb1bbea36cd1f96 26e90eb497ccae82316c6c601e54441f11dea937 33840324138c21fc427c5c8dcbda66cb64ab3636 e8940657d672218b718b2223fb2e6c9baa9b9e8e81a2037834657d8e064b2ed5 f3f6bb73f7636b4165db54e6a0912ea96e721be38c6e0966ed98f7ac4ae8b09d 20502a34e74b02261dcce65febb41e2cf9a30f8ff843e6c6bcf8d1f292efd345 Preserve hardened user access API and object bounds checks; use fault-label access for alignment prefix.
lib/atomic64_test.c 3 0 100644 83c33a5bcffb1a33b44bb5872f94f44fe4d05352 4722e484389bc76f343d94140fab083ac93c3226 d62de8bf022d2534182fa2bcbdf31b4eb142a8a3 806b14c4143616e1fd35169060de69c0117abed3a12100d7116d88ebf0c06f8b b819ffdeee53a1cbbda64e074960e32b333a8b811754218f54e94361334db23c 3fd086d9dd1b473e0d15063614f8624a6ad1195de09768b03818b2cb333e653c Combine native ordered return and compare-exchange tests with vendor fetch-operation coverage.
drivers/net/wireless/intel/iwlwifi/iwl-nvm-parse.c 1 0 100644 d82984912e04367a2cacedd635438605fdcba397 3c3dad11ee46afb4097acd2e5e4e17d1d1180434 7b89bfc8c8ac3b1025b913e1dfd0bd017853dfa0 a979e557fa0129162b44df02ee61b53059ff052a28872f5cdaf81bcbc7f6b123 3ba91e2a70d7d5fd41ab953a273b88a2154dc9ee16f5e570ddf997bca89edcd0 0071b9e6457f2f09069dd8ff99c3fbd1bbfe93201c653b7e3a6db96515915cc2 Preserve vendor Indonesia SKU wide-channel workaround; remove unused device ID definition.
drivers/net/wireless/broadcom/brcm80211/brcmfmac/core.c 2 0 100644 b5ab98ee14455aea9774814128faa8b0177a0071 d2e0db005b9272df1426f9a7d0cd52efc73d236d ed9998b69709ace269c103c14605b4c18d45f472 ebc8e4ee95a1afd4064ff3123c8ec2d35bc1987704d00437ed4281cc2d343c81 4e9f356ef33698605cd829fcd378e5bec591efe852930baa2e65c58a9d4839c6 a66231525817da12c61db4e87f40ca16f2586b4890374f9dc5329776e1e73948 Retain writable skb headroom; update interface API and capture length before handing off skb.
drivers/acpi/video_detect.c 3 0 100644 daaf1c4e1e0f78657afb1f140b49e0cf3162d6df 122b8ce47bebe470566785132fd7c3945c310074 1316ddd92fac0f6c59f4be85759947a2d1643334 5204ee4c2c691aacd4434ecc317e8ba941d42e9b8a7d75114e461bb9836d5bf0 897e9e421446165a473e694f4a43d9228026f23092c51a9f0f9912f2000ca066 b3f3d7d9c154eef9a0f1fae2eb3f16c0686a3bcb4e4f996949a4d588eba0465c Combine independent backlight DMI quirks while preserving removal of obsolete Inspiron quirk."""

before=index()
assert len(before)==265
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
assert len(out)==5 and len(complete)==5 and blocks==12
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bi.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==260 and remaining_blocks==1239,(len(after),remaining_blocks)
summary=(f'R45bi_staged_files={len(complete)}\nR45bi_partial_files={len(out)-len(complete)}\nR45bi_reviewed_blocks={blocks}\nR45bi_remaining_conflicted_files={len(after)}\nR45bi_remaining_text_blocks={remaining_blocks}\n')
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
