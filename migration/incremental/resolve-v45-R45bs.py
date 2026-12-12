#!/usr/bin/env python3
"""R45bs: reconcile wireless configuration, USB modem and host PM, EDAC, FPU, and xattr allocation."""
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
 'arch/x86/kernel/fpu/init.c':None,
 'drivers/usb/serial/option.c':None,
 'drivers/usb/core/hub.c':None,
 'drivers/edac/edac_device.c':None,
 'drivers/net/wireless/Kconfig':None,
 'drivers/net/wireless/Makefile':None,
 'net/wireless/util.c':None,
 'drivers/net/ethernet/intel/i40evf/i40e_txrx.c':None,
 'fs/xattr.c':{1},
}
clean_paths=[]
def transform(p,b):
    ms=list(pat.finditer(b));i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if p=='drivers/usb/core/hub.c':return t if i==3 else o
        if p=='drivers/edac/edac_device.c':return t.replace(b'== 1000',b'== DEFAULT_POLL_INTERVAL')
        if p=='drivers/net/wireless/Kconfig':
            configs=re.findall(rb'(?ms)^config (\w+)\n.*?(?=^config |^source |\Z)',o)
            keep=(b'VIRT_WIFI',b'WIFI_CONTROL_FUNC',b'WCNSS_CORE',b'WCNSS_CORE_PRONTO',b'WCNSS_REGISTER_DUMP_ON_BITE',b'WCNSS_MEM_PRE_ALLOC',b'CNSS_CRYPTO',b'CNSS_QCA6290')
            assert set(configs)==set(keep)|{b'ADM8211',b'MAC80211_HWSIM',b'MWL8K'}
            parts=re.findall(rb'(?ms)^config (\w+)\n(.*?)(?=^config |^source |\Z)',o)
            sources=re.findall(rb'(?m)^source "drivers/net/wireless/(?:bcmdhd[^/]+|cnss[^/]*)/Kconfig"\n',o)
            assert len(sources)==6
            return b''.join(b'config '+n+b'\n'+body for n,body in parts if n in keep)+b''.join(sources)
        if p=='drivers/net/wireless/Makefile':
            for line in (b'obj-$(CONFIG_WL_TI)\t+= ti/\n',b'obj-$(CONFIG_MWIFIEX)\t+= mwifiex/\n',b'obj-$(CONFIG_BRCMFMAC)\t+= brcm80211/\n',b'obj-$(CONFIG_BRCMSMAC)\t+= brcm80211/\n',b'obj-$(CONFIG_CW1200)\t+= cw1200/\n',b'obj-$(CONFIG_RSI_91X)\t+= rsi/\n'):
                o=change(o,line,b'')
            return o
        if p=='drivers/net/ethernet/intel/i40evf/i40e_txrx.c':
            if i==1:return o
            assert re.sub(rb'(?s)/\*.*?\*/',b'',o)==re.sub(rb'(?s)/\*.*?\*/',b'',t)
            return t
        if p=='fs/xattr.c':return o.replace(b'vvalue',b'kvalue') if i==1 else m.group()
        return o
    out=pat.sub(resolve,b)
    if p=='arch/x86/kernel/fpu/init.c':
        marker=b'/*\n * We parse fpu parameters early because fpu__init_system() is executed\n * before parse_early_param().\n */\nstatic void __init fpu__init_parse_early_param(void)\n'
        assert out.count(marker)==2
        first=out.index(marker);second=out.index(marker,first+len(marker));end=out.index(b'\n}\n',second)+3
        out=out[:second]+out[end+1:]
    if p=='drivers/usb/serial/option.c':
        for token in (b'telit_le922_blacklist_usbcfg0',b'telit_le922_blacklist_usbcfg3'):
            rx=re.compile(rb'(?m)^static const struct option_blacklist_info '+token+rb' = \{\n.*?^\};\n\n',re.S|re.M)
            assert len(rx.findall(out))==1
            out=rx.sub(b'',out)
        assert b'option_blacklist_info' not in out and b'(kernel_ulong_t)&' not in out
        assert out.count(b'USB_DEVICE(ALINK_VENDOR_ID, SIMCOM_PRODUCT_SIM7100E)')==1
        for n in (b'0',b'3',b'5'):assert len(re.findall(rb'USB_DEVICE(?:_INTERFACE_CLASS)?\(TELIT_VENDOR_ID, TELIT_PRODUCT_LE922_USBCFG'+n+rb'\b',out))==1
    if p=='drivers/usb/core/hub.c':
        assert out.count(b'if (port_dev->usb3_lpm_u1_permit)')==out.count(b'if (port_dev->usb3_lpm_u2_permit)')==1
        assert b'usb_device_may_initiate_lpm(udev, state)' in out
    if p=='drivers/edac/edac_device.c':
        assert out.count(b'edac_queue_work(&edac_dev->work, round_jiffies_relative(edac_dev->delay));')==2
        assert b'edac_stop_work(&edac_dev->work);' in out and b'edac_workqueue' not in out
    if p=='drivers/net/wireless/Kconfig':
        assert out.count(b'config MAC80211_HWSIM\n')==1
        sources=re.findall(rb'(?m)^source "([^"\n]+)"',out);assert len(sources)==len(set(sources))
    if p=='net/wireless/util.c':assert out.count(b'int cfg80211_can_use_iftype_chan(')==1
    if p=='fs/xattr.c':assert b'kvalue = vzalloc(size);' in out and b'kvfree(kvalue);' in out
    return out

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==182
# Verify cleanly merged dependencies of the reviewed interface changes.
hub=pathlib.Path('drivers/usb/core/hub.h').read_bytes()
assert b'usb3_lpm_u1_permit' in hub and b'usb3_lpm_u2_permit' in hub
assert b'cfg80211_get_chan_state(' in pathlib.Path('net/wireless/chan.c').read_bytes()
assert b'cfg80211_get_chan_state(' in pathlib.Path('net/wireless/core.h').read_bytes()
wq=pathlib.Path('drivers/edac/wq.c').read_bytes()
assert b'edac_queue_work(' in wq and b'edac_stop_work(' in wq
assert b'cancel_delayed_work_sync(work)' in wq and b'flush_workqueue(wq)' in wq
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='5eed865be70b516c7a25a8b2e7b50fbc12079dc9c815dd5f4d7dc6c4033e4549','R45bs aggregate source/index/output identity mismatch'
assert len(out)==9 and len(complete)==8 and blocks==24 and len(clean_out)==0
for source in re.findall(rb'(?m)^source "([^"\n]+)"',out['drivers/net/wireless/Kconfig']):
    assert pathlib.Path(source.decode()).is_file(),source
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bs.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==174 and remaining_blocks==787,(len(after),remaining_blocks)
summary=(f'R45bs_staged_files={len(complete)}\nR45bs_partial_files={len(out)-len(complete)}\nR45bs_reviewed_blocks={blocks}\nR45bs_clean_duplicate_files={len(clean_out)}\nR45bs_remaining_conflicted_files={len(after)}\nR45bs_remaining_text_blocks={remaining_blocks}\n')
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
