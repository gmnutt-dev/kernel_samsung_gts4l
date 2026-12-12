#!/usr/bin/env python3
"""R45cg: reconcile libbpf duplicates, USB gadget interfaces and mesh linking."""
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
 'tools/lib/bpf/libbpf.c':None,
 'net/batman-adv/hard-interface.c':None,
 'drivers/usb/gadget/function/f_midi.c':None,
 'drivers/usb/dwc3/gadget.c':None,
 'net/unix/af_unix.c':{3,6},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        o,t=m[1],m[3]
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p=='net/batman-adv/hard-interface.c':
            return o.replace(m[2],t)
        if p=='drivers/usb/gadget/function/f_midi.c':
            if i==1:return b'\tif (midi->gadget->speed == USB_SPEED_SUPER)\n\t\tmidi->buflen = 1024;\n\n'+t
            return t
        if p=='drivers/usb/dwc3/gadget.c':
            if i==1:return o+b'\t\treturn 0;\n\t}\n'
            if i==3:return t+o
            if i==4:return o.replace(b'dev_dbg(dwc->dev,',b'dwc3_trace(trace_dwc3_gadget,')
            return o
        return o
    out=pat.sub(resolve,b)
    def once(a,c):
        nonlocal out
        assert out.count(a)==1,(p,a)
        out=out.replace(a,c)
    if p=='tools/lib/bpf/libbpf.c':
        once(b'int idx = 0, err = 0, maps_shndx = -1;',b'int idx = 0, err = 0;')
        once(b'struct bpf_map {\n\tint fd;\n\tchar *name;\n\tstruct bpf_map_def def;\n\tvoid *priv;\n\tbpf_map_clear_priv_t clear_priv;\n};\n\n',b'')
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()=='3b356c3ecf617cf3bb0f288146fb0a0c045e0f43'
    if p=='net/batman-adv/hard-interface.c':
        assert out.count(b'netdev_master_upper_dev_link(hard_iface->net_dev,\n\t\t\t\t\t   soft_iface, NULL, NULL);')==1
        assert b'bat_priv->num_ifaces >= UINT_MAX' in out
    if p=='drivers/usb/gadget/function/f_midi.c':
        fn=out[out.index(b'static int f_midi_set_alt('):out.index(b'static void f_midi_disable(')]
        assert fn.count(b'f_midi_start_ep(')==2 and b'usb_ep_enable(' not in fn and b'usb_ep_disable(' not in fn
        assert fn.count(b'while (kfifo_avail(&midi->in_req_fifo))')==1
        assert fn.index(b'midi->buflen = 1024;')<fn.index(b'while (kfifo_avail')
        assert b'free_ep_req(midi->out_ep, req);' in fn
    if p=='drivers/usb/dwc3/gadget.c':
        # The upstream no-braces return remains immediately after the conflict.
        once(b'dbg_event(dep->number, "ALRDY DISABLED", dep->flags);\n\t\treturn 0;\n\t}\n\t\treturn 0;',b'dbg_event(dep->number, "ALRDY DISABLED", dep->flags);\n\t\treturn 0;\n\t}')
        fn=out[out.index(b'static int __dwc3_gadget_ep_queue('):out.index(b'static int dwc3_gadget_wakeup(',out.index(b'static int __dwc3_gadget_ep_queue('))]
        assert b'if (!dep->endpoint.desc)' in fn and b'if (WARN(req->dep != dep,' in fn and b'req->request.status == -EINPROGRESS' in fn
        assert fn.index(b'if (!dep->endpoint.desc)')<fn.index(b'req->request.actual\t= 0;')
        assert b'if (dep->endpoint.endless)' in out and b'dwc3_gadget_is_suspended(dwc)' in out
        assert b'dbg_event(dep->number, "QUEUE err", ret);\n\t\tdwc3_trace(trace_dwc3_gadget,' in out
        assert b'if (req->trb->ctrl & DWC3_TRB_CTRL_HWO)' in out
    if p=='net/unix/af_unix.c':
        assert b'unix_recvq_full_lockless(other)' in out and b'if (unlikely(READ_ONCE(sk->sk_state) != TCP_ESTABLISHED))' in out
    return out

before=index()
assert len(before)==110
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='f2b46cb3210d1ad730aad02ecf113e72f9b8845ca0e8fe7da2b5cc470a44bbca','R45cg aggregate source/index/output identity mismatch'
assert len(out)==5 and len(complete)==4 and blocks==25 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cg.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==106 and remaining_blocks==440,(len(after),remaining_blocks)
summary=(f'R45cg_staged_files={len(complete)}\nR45cg_partial_files={len(out)-len(complete)}\nR45cg_reviewed_blocks={blocks}\nR45cg_clean_duplicate_files={len(clean_out)}\nR45cg_remaining_conflicted_files={len(after)}\nR45cg_remaining_text_blocks={remaining_blocks}\n')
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
