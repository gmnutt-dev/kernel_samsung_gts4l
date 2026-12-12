#!/usr/bin/env python3
"""R45ch: reconcile tracing, VRF, xHCI, HID and remaining platform interfaces."""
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
 'arch/arm64/Kconfig.platforms':None,
 'arch/x86/kvm/x86.c':None,
 'drivers/hid/hid-sony.c':None,
 'drivers/net/vrf.c':None,
 'drivers/usb/host/xhci-plat.c':None,
 'kernel/trace/ftrace.c':None,
 'net/ipv4/tcp_ipv4.c':None,
 'sound/soc/intel/Kconfig':None,
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if p=='arch/arm64/Kconfig.platforms':return o
        if p=='arch/x86/kvm/x86.c':return t.replace(b'\t\tkvm_ioapic_scan_entry(vcpu, vcpu->arch.ioapic_handled_vectors);',b'\t\tif (ioapic_in_kernel(vcpu->kvm))\n\t\t\tkvm_ioapic_scan_entry(vcpu, vcpu->arch.ioapic_handled_vectors);')
        if p=='drivers/hid/hid-sony.c':
            if i==1:return o.replace(b'\tu8 led_state[MAX_LEDS];',b'\tu8 led_state[MAX_LEDS];\n\tu8 resume_led_state[MAX_LEDS];')
            if i==4:
                return t.replace(b'if (SONY_LED_SUPPORT || SONY_FF_SUPPORT)',b'if (sc->quirks & (SONY_LED_SUPPORT | SONY_FF_SUPPORT))').replace(b'\t/*\n\t * On suspend',b'\tstruct sony_sc *sc = hid_get_drvdata(hdev);\n\n\t/*\n\t * On suspend').replace(b'\t\tstruct sony_sc *sc = hid_get_drvdata(hdev);\n\n#ifdef CONFIG_SONY_FF',b'#ifdef CONFIG_SONY_FF').replace(b'\t\tsc->left = sc->right = 0;',b'\t\tif (sc->quirks & SONY_FF_SUPPORT)\n\t\t\tsc->left = sc->right = 0;').replace(b'\t/* Restore the state of controller LEDs on resume */\n\tif (SONY_LED_SUPPORT) {\n\t\tstruct sony_sc *sc = hid_get_drvdata(hdev);',b'\tstruct sony_sc *sc = hid_get_drvdata(hdev);\n\n\t/* Restore the state of controller LEDs on resume */\n\tif (sc->quirks & SONY_LED_SUPPORT) {').replace(b'(sc->quirks & NAVIGATION_CONTROLLER_USB))\n\t\t\tsixaxis_set_operational_usb(sc->hdev);',b'(sc->quirks & NAVIGATION_CONTROLLER_USB)) {\n\t\t\tsixaxis_set_operational_usb(sc->hdev);\n\t\t\tsc->defer_initialization = 1;\n\t\t}')
            return o
        if p=='drivers/net/vrf.c':
            if i==1:return b''
            if i==2:return o.replace(b'\tstruct slave_queue      queue;\n',b'')
            if i==3:return o
            if i==4:return o.replace(b'netdev_master_upper_dev_link(port_dev, dev)',b'netdev_master_upper_dev_link(port_dev, dev, NULL, NULL)')
            return t
        if p=='drivers/usb/host/xhci-plat.c':
            if i==3:
                extra=b''.join(b'\t}, {\n\t\t.compatible = "renesas,xhci-r8a'+n+b'",\n\t\t.data = &xhci_plat_renesas_rcar_gen2,\n' for n in (b'7742',b'7743',b'7744'))
                return o+t.replace(b'\t}, {\n\t\t.compatible = "renesas,xhci-r8a7795",',extra+b'\t}, {\n\t\t.compatible = "renesas,xhci-r8a7795",')
            if i==4:return o[:o.index(b'\tif (of_device_is_compatible')]+t.replace(b'of_match_node(usb_xhci_of_match, node)',b'of_match_node(of_match_ptr(usb_xhci_of_match), pdev->dev.of_node)')
            return t
        if p=='kernel/trace/ftrace.c':
            if i==3:return o[o.index(b'\t\tif (rec->flags & FTRACE_FL_DIRECT)'):]
            if i==4:return b'static nokprobe_inline void\n'
            return t
        if p=='net/ipv4/tcp_ipv4.c':return b'\tnewsk->sk_bound_dev_if = ireq->ir_iif;\n'+o
        if p=='sound/soc/intel/Kconfig':return t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a)
        out=out.replace(a,c)
    if p=='arch/arm64/Kconfig.platforms':assert out.count(b'config ARCH_TEGRA_132_SOC\n')==1
    if p=='arch/x86/kvm/x86.c':
        assert b'if (vcpu->arch.apicv_active)\n\t\t\tkvm_x86_ops->sync_pir_to_irr(vcpu);\n\t\tif (ioapic_in_kernel(vcpu->kvm))\n\t\t\tkvm_ioapic_scan_entry(vcpu, vcpu->arch.ioapic_handled_vectors);' in out
        assert b'vcpu->arch.eoi_exit_bitmap' not in out
    if p=='drivers/hid/hid-sony.c':
        assert out.count(b'ret = sony_allocate_output_report(sc);')==1 and out.count(b'u8 resume_led_state[MAX_LEDS];')==1
        assert out.count(b'static int sony_suspend(')==1 and out.count(b'static int sony_resume(')==1
        assert b'if (sc->quirks & (SONY_LED_SUPPORT | SONY_FF_SUPPORT))' in out and b'memcpy(sc->led_state, sc->resume_led_state,' in out
        assert b'sixaxis_set_operational_usb(sc->hdev);\n\t\t\tsc->defer_initialization = 1;' in out
    if p=='drivers/net/vrf.c':
        once(b'\n\treturn 0;\n\nout_fail:\n\treturn ret;\n}\n\nstatic int vrf_add_slave',b'\n\treturn 0;\n}\n\nstatic int vrf_add_slave')
        once(b'\tstruct net_vrf *vrf = netdev_priv(dev);\n\tstruct slave_queue *queue = &vrf->queue;\n\tstruct list_head *all_slaves = &queue->all_slaves;\n\tstruct slave *slave, *next;\n\n\tlist_for_each_entry_safe(slave, next, all_slaves, list)\n\t\tvrf_del_slave(dev, slave->dev);',b'\tstruct net_device *port_dev;\n\tstruct list_head *iter;\n\n\tnetdev_for_each_lower_dev(dev, port_dev, iter)\n\t\tvrf_del_slave(dev, port_dev);')
        assert b'vrf->queue' not in out and b'struct slave_queue' not in out and b'vrf_handle_frame' not in out
        assert out.count(b'netdev_for_each_lower_dev(dev, port_dev, iter)')==2 and out.count(b'netdev_master_upper_dev_link(port_dev, dev, NULL, NULL)')==1
    if p=='drivers/usb/host/xhci-plat.c':
        if b'#include <linux/pm_runtime.h>' not in out:once(b'#include <linux/platform_device.h>\n',b'#include <linux/platform_device.h>\n#include <linux/pm_runtime.h>\n')
        assert out.count(b'static const struct of_device_id usb_xhci_of_match[]')==1
        for n in (b'7742',b'7743',b'7744',b'7790',b'7791',b'7793',b'7795'):assert out.count(b'renesas,xhci-r8a'+n+b'"')==1
        assert out.count(b'pm_runtime_get_noresume(&pdev->dev);')==1 and out.count(b'pm_runtime_put_autosuspend(&pdev->dev);')==1
        assert b'match = of_match_node(of_match_ptr(usb_xhci_of_match), pdev->dev.of_node);' in out
        assert out.count(b'xhci_plat_type_is(hcd, XHCI_PLAT_TYPE_RENESAS_RCAR_GEN3)')==2 and out.count(b'&dev_attr_config_imod')==2
    if p=='kernel/trace/ftrace.c':
        once(b'\t\tif (ops_references_rec(ops, rec))\n\t\t    cnt++;',b'\t\tif (ops_references_rec(ops, rec)) {\n\t\t\tcnt++;\n\t\t\tif (ops->flags & FTRACE_OPS_FL_SAVE_REGS)\n\t\t\t\trec->flags |= FTRACE_FL_REGS;\n\t\t}')
        once(b'\t\tif (ftrace_start_up)\n\t\t\tcnt += referenced_filters(rec);\n\n\t\t/* This clears FTRACE_FL_DISABLED */\n\t\trec->flags = cnt;',b'\t\t/* Clear FTRACE_FL_DISABLED before rebuilding the flags. */\n\t\trec->flags = 0;\n\t\tif (ftrace_start_up)\n\t\t\tcnt += referenced_filters(rec);\n\t\trec->flags |= cnt;')
        assert out.count(b'static int referenced_filters(')==1 and b'ftrace_control_list' not in out and b'ftrace_ops_control_func' not in out
        assert out.count(b'add_trampoline_func(m, ops, rec);')==1 and out.count(b'direct = find_rec_direct(rec->ip);')==1
        assert b'p->flags = rec_flags;' in out
    if p=='net/ipv4/tcp_ipv4.c':assert out.count(b'newsk->sk_bound_dev_if = ireq->ir_iif;')==1 and b'RCU_INIT_POINTER(newinet->inet_opt, inet_opt);' in out
    if p=='sound/soc/intel/Kconfig':assert b'config SND_SST_IPC_ACPI\n\ttristate\n\tselect SND_SST_IPC\n\tselect SND_SOC_INTEL_SST\n\tdepends on ACPI' in out
    return out

before=index()
assert len(before)==106
signature=rb'int netdev_master_upper_dev_link\(struct net_device \*dev,\s*struct net_device \*upper_dev,\s*void \*upper_priv, void \*upper_info\)'
assert re.search(signature+rb';',pathlib.Path('include/linux/netdevice.h').read_bytes())
assert re.search(signature+rb'\s*\{',pathlib.Path('net/core/dev.c').read_bytes())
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='bb074e24978769889513fa7c672cfa4258a04b0caa5d976dbe0ed51bf48491ec','R45ch aggregate source/index/output identity mismatch'
assert len(out)==8 and len(complete)==8 and blocks==23 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45ch.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==98 and remaining_blocks==417,(len(after),remaining_blocks)
summary=(f'R45ch_staged_files={len(complete)}\nR45ch_partial_files={len(out)-len(complete)}\nR45ch_reviewed_blocks={blocks}\nR45ch_clean_duplicate_files={len(clean_out)}\nR45ch_remaining_conflicted_files={len(after)}\nR45ch_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
