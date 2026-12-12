#!/usr/bin/env python3
"""R45bj: reconcile user string lengths, wireless tracepoints, RDMA and FC."""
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
        if p=='lib/strnlen_user.c':
            assert b'unsafe_get_user(' in o or b'user_access_begin(str, max)' in o
            return o
        if p=='net/wireless/rdev-ops.h':
            assert b'rdev_external_auth(' in o and b'rdev_start_radar_detection(' in t
            return o+t.replace(b'IEEE80211_NUM_BANDS',b'NUM_NL80211_BANDS')
        if p=='net/wireless/trace.h':
            a=b'DEFINE_EVENT(wiphy_wdev_evt, rdev_abort_scan,\n\tTP_PROTO(struct wiphy *wiphy, struct wireless_dev *wdev),\n\tTP_ARGS(wiphy, wdev)\n);\n'
            assert b'TRACE_EVENT(rdev_update_owe_info,' in o and b'TRACE_EVENT(rdev_start_radar_detection,' in t
            return o+change(t,a,b'').replace(b'IEEE80211_NUM_BANDS',b'NUM_NL80211_BANDS').replace(b'IEEE80211_BAND_',b'NL80211_BAND_')
        if p=='drivers/infiniband/core/cm.c':
            assert b'cm_id_priv);' in o and b'gid_attr.gid_type' in t
            return change(t,b'ret = cm_init_av_by_path(&work->path[0], &cm_id_priv->av);',b'ret = cm_init_av_by_path(&work->path[0], &cm_id_priv->av,\n\t\t\t\t\t cm_id_priv);')
        if p=='drivers/scsi/lpfc/lpfc_els.c':
            if b'valid_vendor_ver_level' in o:return o
            assert not o and b'LPFC_LINK_SPEED_32GHZ' in t
            return t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='lib/strnlen_user.c':
        assert out.count(b'unsafe_get_user(')==2 and out.count(b'user_access_begin(str, max)')==out.count(b'user_access_end();')==2 and out.count(b'\nefault:')==1
    if p=='net/wireless/rdev-ops.h':
        for name in (b'rdev_external_auth',b'rdev_update_owe_info',b'rdev_start_radar_detection',b'rdev_set_mcast_rate',b'rdev_set_coalesce',b'rdev_abort_scan'):
            assert len(re.findall(rb'(?<![\w])'+name+rb'\(',out))==1,name
        assert b'IEEE80211_NUM_BANDS' not in out
    if p=='net/wireless/trace.h':
        for name in (b'rdev_external_auth',b'rdev_update_owe_info',b'rdev_start_radar_detection',b'rdev_set_mcast_rate',b'rdev_set_coalesce'):
            assert out.count(b'TRACE_EVENT('+name+b',')==1,name
        assert out.count(b'DEFINE_EVENT(wiphy_wdev_evt, rdev_abort_scan,')==1 and b'IEEE80211_NUM_BANDS' not in out and b'IEEE80211_BAND_' not in out
    if p=='drivers/infiniband/core/cm.c':
        # ib_get_cached_gid can fail without initializing gid_attr.
        out=change(out,b'\t\twork->path[0].gid_type = gid_attr.gid_type;\n\t\tib_send_cm_rej',b'\t\tif (!err)\n\t\t\twork->path[0].gid_type = gid_attr.gid_type;\n\t\tib_send_cm_rej')
        assert out.count(b'work->path[0].hop_limit = cm_id_priv->av.ah_attr.grh.hop_limit;')==1 and b'cm_init_av_by_path(&work->path[0], &cm_id_priv->av);' not in out
    if p=='drivers/scsi/lpfc/lpfc_els.c':
        assert out.count(b'case LPFC_LINK_SPEED_32GHZ:')==1 and b'case LPFC_FC_LA_SPEED_32G:' not in out and b'sp->cmn.valid_vendor_ver_level = 0;' in out
    return out

rules=r"""lib/strnlen_user.c 4 0 100644 3a5f2b366d84ed209a012cf62491ca30f6a8bca8 822b39e5c1bc497ab27cf10c2193379670634ccc 2625943625d7fb229e6e2cf104e5d84c95246ffa 2267abe1aadaf4297638d18d90bff6a4fbfdbd13ed9ea9b59cf640719df94fde 88c494237ab88ef88abe3da5ce626202ec02c4b701d13fb87497be91d4ab4639 8df0ce013d77c5c365dfc8c7968fbcb51ca86404557cc434bed0c98a77fb6b50 Preserve newer range-validated user access and fault-label API, matching R45bi.
net/wireless/rdev-ops.h 1 0 100644 c23516d0f80794c7277812dd25dac250da4e5f0c a7afd4be29e88aac22d34e522329fe57397c7c12 8ae0c04f9fc7d476919be7dc3b4e6c8e9a528496 c97ec0d93628e9d1bb3b89c46a8c4398a5654a55d7cea3ece48f870e6d917c0d b3deacaf5d86b10596b5753bcd1b85607047d7bdc91a61a2ee7d1dfdbde5924c 877d9677e0e516faa5abdef9e6b3d01d758a9422ab59e8af42f6065cbdf07af1 Combine native radar, multicast and coalescing callbacks with vendor external authentication and OWE; use current band enum.
net/wireless/trace.h 1 0 100644 0c392d36781b3915abee149399da4f2978ddef1f 32e01f60d6b9c697f7444473b7edb5cb52009e60 09b242b09bed841650466abcd4604a7af3c1a9e1 9c913744fd34aa75bfe863c01ee72b438b06dcca2987701fa112f91432139043 b64a3bbcd10eda72b670bf48a2e7a5f7b04592b3f4732813f708ca1023430b60 c5ba32e2c736e62fa6556c481c2c9e49d2ec66fe01d733c14cbec0ffdc4133ba Match wrapper tracepoints to current band enum and remove duplicate scan-abort event.
drivers/infiniband/core/cm.c 1 0 100644 0a26dd6d9b19f96d97c9b3b244509892afae7023 ba713bc27c5f90a298881f807886541835a1db33 1d92e091e22ef0bdb64ee7433eb2cf5fbba9600c 949a5661b46c7ef683fec5727a42a792ea191918d541394e53dbfbef4f59b1a5 7c72bd684fc9d0f16d6746a051bba7dfb3bdedf051529b15728bf7073271ec54 787372843c0f2672c2b6e44ef6b79549ef83157f2b09f601b6cbcc5c4ab8d3d0 Integrate native cached GID path metadata with vendor connection list tracking; guard failed GID lookup.
drivers/scsi/lpfc/lpfc_els.c 2 0 100644 b6fa257ea3e0ba802e65f57d46c45944318bef7b b66b1ed6d2af5c17d4de7997a1e931bf1e49f370 7f5abb8f52bc82d1380e9c0dbd12a0ad7fca814a a69d90f4d3ba1e9da54decef8715cef4e0b88386296395151c12c232d6517425 6ceca5d4e9322a044526855741f36a23e725ccbafd66101e544f8cd953d59818 0c530b261a6579d5d742354850b7945188c10f72cc3ec4ea3784e1317cc9f3dc Preserve vendor service-parameter sanitization and restore native 32G speed reporting using correct link-speed constant."""

before=index()
assert len(before)==260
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
assert len(out)==5 and len(complete)==5 and blocks==9
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45bj.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==255 and remaining_blocks==1230,(len(after),remaining_blocks)
summary=(f'R45bj_staged_files={len(complete)}\nR45bj_partial_files={len(out)-len(complete)}\nR45bj_reviewed_blocks={blocks}\nR45bj_remaining_conflicted_files={len(after)}\nR45bj_remaining_text_blocks={remaining_blocks}\n')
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
