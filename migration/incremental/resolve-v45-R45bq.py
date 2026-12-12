#!/usr/bin/env python3
"""R45bq: reconcile agreed security, networking, USB lifecycle and ARM64 KVM corrections."""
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
vendor_paths=(
 'arch/arm64/kvm/hyp.S',
 'arch/arm64/kvm/hyp/debug-sr.c',
 'arch/arm64/kvm/hyp/hyp-entry.S',
 'arch/arm64/kvm/hyp/switch.c',
 'arch/arm64/kvm/hyp/vgic-v3-sr.c',
 'arch/x86/include/asm/uaccess.h',
 'drivers/net/usb/r8152.c',
 'drivers/net/wireless/ath/wil6210/main.c',
 'drivers/usb/gadget/Kconfig',
 'include/linux/cgroup-defs.h',
 'kernel/trace/bpf_trace.c',
 'net/ipv4/inet_fragment.c',
 'security/selinux/hooks.c',
 'security/selinux/include/objsec.h',
)
choices={p:None for p in vendor_paths}
choices['drivers/usb/gadget/configfs.c']=None
clean_paths=['drivers/usb/gadget/udc/udc-core.c']
def blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def transform(p,b):
    ms=list(pat.finditer(b));out=pat.sub(lambda m:m[1],b)
    if p=='drivers/usb/gadget/configfs.c':
        # Restore the vendor's owning field and all automatically rewritten references.
        out=change(out,b'\tstruct list_head available_func;\n',b'\tstruct list_head available_func;\n\n\tconst char *udc_name;')
        assert out.count(b'composite.gadget_driver.udc_name')==7
        out=out.replace(b'composite.gadget_driver.udc_name',b'udc_name')
        out=change(out,b'\tchar *udc_name = to_gadget_info(item)->udc_name;\n\n\treturn sprintf(page, "%s\\n", udc_name ?: "");',b'\treturn sprintf(page, "%s\\n", to_gadget_info(item)->udc_name ?: "");')
    assert blob(out)==before[p]['2'][1],p
    if p=='drivers/usb/gadget/configfs.c':
        # Keep the name owned by gadget_info; the generic pending-list code
        # borrows it so controller removal cannot bind to another UDC.
        out=change(out,b'\tret = usb_gadget_unregister_driver(&gi->composite.gadget_driver);\n\tif (ret)\n\t\treturn ret;\n\tgi->unbinding = false;\n',b'\tret = usb_gadget_unregister_driver(&gi->composite.gadget_driver);\n\tgi->unbinding = false;\n\tif (ret)\n\t\treturn ret;\n\tgi->composite.gadget_driver.udc_name = NULL;\n')
        out=change(out,b'\t\tret = usb_udc_attach_driver(name, &gi->composite.gadget_driver);\n\t\tif (ret) {\n',b'\t\tgi->composite.gadget_driver.udc_name = name;\n\t\tret = usb_udc_attach_driver(name, &gi->composite.gadget_driver);\n\t\tif (ret) {\n\t\t\tgi->composite.gadget_driver.udc_name = NULL;\n')
        assert out.count(b'usb_udc_attach_driver(name,')==1 and out.count(b'kfree(gi->udc_name);')==1
    elif p=='drivers/usb/gadget/Kconfig':
        # These three additions are independent of the named UDC API.
        for m in ms:out=change(out,m[1],m[1]+m[3])
        for name in (b'USB_G_ANDROID',b'USB_ANDROID_SAMSUNG_COMPOSITE',b'U_SERIAL_CONSOLE',b'USB_F_TCM',b'USB_CONFIGFS_F_TCM'):
            assert out.count(b'config '+name+b'\n')==1,name
    elif p=='arch/x86/include/asm/uaccess.h':
        prefix=ms[0][3].split(b'/*\n * The "unsafe"',1)[0]
        assert b'#define __copy_from_user_nmi __copy_from_user_inatomic' in prefix
        out=change(out,ms[0][1],prefix+ms[0][1])
        assert out.count(b'#define unsafe_get_user(x, ptr, err_label)')==1
    elif p=='arch/arm64/kvm/hyp/switch.c':
        # These existing trap functions program non-E2H HCR values. Preserve
        # the separate VHE call dispatch in hyp.S, not VHE register semantics.
        out=change(out,b'\twrite_sysreg(CPTR_EL2_TTA | CPTR_EL2_TFP, cptr_el2);',b'\tval = CPTR_EL2_DEFAULT;\n\tval |= CPTR_EL2_TTA | CPTR_EL2_TFP;\n\twrite_sysreg(val, cptr_el2);')
        out=change(out,b'\twrite_sysreg(0, cptr_el2);',b'\twrite_sysreg(CPTR_EL2_DEFAULT, cptr_el2);')
    elif p=='arch/arm64/kvm/hyp/hyp-entry.S':
        # Preserve lr for the non-VHE exception call, leaving VHE path intact.
        out=change(out,b'\tkern_hyp_va\tx0\n\tdo_el2_call\n\n2:\teret',b'\tstp\tlr, xzr, [sp, #-16]!\n\tkern_hyp_va\tx0\n\tdo_el2_call\n\tldp\tlr, xzr, [sp], #16\n\n2:\teret')
    elif p=='arch/arm64/kvm/hyp/vgic-v3-sr.c':
        # Adopt native restore order only; retain vendor local assembler macros.
        rx=re.compile(rb'(\tswitch \(nr_pri_bits\) \{\n(?:(?!\n\t\}).)*vgic_ap1r\[0\].*?\n\t\})\s*(\tswitch \(nr_pri_bits\) \{\n(?:(?!\n\t\}).)*vgic_ap0r\[0\].*?\n\t\})',re.S)
        m=list(rx.finditer(out));assert len(m)==1,p
        out=out[:m[0].start()]+m[0][2]+b'\n\n'+m[0][1]+out[m[0].end():]
    elif p=='drivers/net/usb/r8152.c':
        # Register only after successful open; keep a separate ownership bit
        # for a successful runtime PM get. Unregister synchronously before
        # releasing any outstanding reference and shutting down the interface.
        out=change(out,b'\tstruct mutex control;\t/* use for hw setting */\n',b'\tstruct mutex control;\t/* use for hw setting */\n#ifdef CONFIG_PM_SLEEP\n\tstruct notifier_block pm_notifier;\n\tbool pm_notifier_registered;\n\tbool pm_ref_held;\n#endif\n')
        notifier=b'''#ifdef CONFIG_PM_SLEEP
static int rtl_notifier(struct notifier_block *nb, unsigned long action,
                        void *data)
{
\tstruct r8152 *tp = container_of(nb, struct r8152, pm_notifier);

\tswitch (action) {
\tcase PM_HIBERNATION_PREPARE:
\tcase PM_SUSPEND_PREPARE:
\t\tif (!tp->pm_ref_held && !usb_autopm_get_interface(tp->intf))
\t\t\ttp->pm_ref_held = true;
\t\tbreak;
\tcase PM_POST_HIBERNATION:
\tcase PM_POST_SUSPEND:
\t\tif (tp->pm_ref_held) {
\t\t\ttp->pm_ref_held = false;
\t\t\tusb_autopm_put_interface(tp->intf);
\t\t}
\t\tbreak;
\tdefault:
\t\tbreak;
\t}
\treturn NOTIFY_DONE;
}
#endif

'''
        out=change(out,b'static int rtl8152_open(struct net_device *netdev)\n',notifier+b'static int rtl8152_open(struct net_device *netdev)\n')
        out=change(out,b'\tusb_autopm_put_interface(tp->intf);\nout:\n\tpr_info("%s : end of function!\\n", __func__);',b'\tusb_autopm_put_interface(tp->intf);\n#ifdef CONFIG_PM_SLEEP\n\tif (!res) {\n\t\ttp->pm_notifier.notifier_call = rtl_notifier;\n\t\tif (!register_pm_notifier(&tp->pm_notifier))\n\t\t\ttp->pm_notifier_registered = true;\n\t\telse\n\t\t\tnetdev_warn(netdev, "failed to register PM notifier\\n");\n\t}\n#endif\nout:\n\tpr_info("%s : end of function!\\n", __func__);')
        out=change(out,b'\tint timeleft = -1;\n\n\tclear_bit(WORK_ENABLE, &tp->flags);',b'\tint timeleft = -1;\n\n#ifdef CONFIG_PM_SLEEP\n\tif (tp->pm_notifier_registered) {\n\t\tunregister_pm_notifier(&tp->pm_notifier);\n\t\ttp->pm_notifier_registered = false;\n\t\tif (tp->pm_ref_held) {\n\t\t\ttp->pm_ref_held = false;\n\t\t\tusb_autopm_put_interface(tp->intf);\n\t\t}\n\t}\n#endif\n\tclear_bit(WORK_ENABLE, &tp->flags);')
        assert out.count(b'static int rtl_notifier(')==1
    return out

def clean_transform(p,b):
    assert p==clean_paths[0]
    # A named attach never enters the pending list on initial failure.
    # Only delete a pending entry proven present under udc_lock.
    out=change(b,b'\tif (ret) {\n\t\tlist_del(&driver->pending);\n\t\tret = 0;\n\t}\n\tmutex_unlock(&udc_lock);',b'\tif (ret) {\n\t\tstruct usb_gadget_driver *pending;\n\n\t\tlist_for_each_entry(pending, &gadget_driver_pending_list, pending) {\n\t\t\tif (pending == driver) {\n\t\t\t\tlist_del_init(&driver->pending);\n\t\t\t\tret = 0;\n\t\t\t\tbreak;\n\t\t\t}\n\t\t}\n\t}\n\tmutex_unlock(&udc_lock);')
    return out

# Verify one aggregate SHA-256 of the ordered per-file manifest, including
# the exact unmerged index identities, block hashes and before/after hashes.
# All transformations are validated in memory before any file is written.
before=index()
assert len(before)==208
# Verify cleanly merged dependent interfaces before staging.
assert re.search(rb'(?m)^#define\s+CPTR_EL2_DEFAULT\s+0x000033ff\b',pathlib.Path('arch/arm64/include/asm/kvm_arm.h').read_bytes())
assert b'CONFIG_U_SERIAL_CONSOLE' in pathlib.Path('drivers/usb/gadget/function/u_serial.c').read_bytes()
assert b'obj-$(CONFIG_USB_F_TCM)' in pathlib.Path('drivers/usb/gadget/function/Makefile').read_bytes()
assert pathlib.Path('drivers/usb/gadget/function/f_tcm.c').is_file()
assert re.search(rb'char\s*\*udc_name;',pathlib.Path('include/linux/usb/gadget.h').read_bytes())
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='d89ed14fa1f10734a5f8e8cde0c8fa588cbfd7dc343aa96fc4165bd9b1843ce1','R45bq aggregate source/index/output identity mismatch'
assert len(out)==15 and len(complete)==15 and blocks==53 and len(clean_out)==1
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45bq.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==193 and remaining_blocks==838,(len(after),remaining_blocks)
summary=(f'R45bq_staged_files={len(complete)}\nR45bq_partial_files={len(out)-len(complete)}\nR45bq_reviewed_blocks={blocks}\nR45bq_clean_duplicate_files={len(clean_out)}\nR45bq_remaining_conflicted_files={len(after)}\nR45bq_remaining_text_blocks={remaining_blocks}\n')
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
