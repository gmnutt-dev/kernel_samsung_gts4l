#!/usr/bin/env python3
"""R45cb: reconcile BPF bucket architecture, I2C message flags and overlapping driver backports."""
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
 'kernel/bpf/hashtab.c':None,
 'drivers/i2c/busses/i2c-rcar.c':None,
 'drivers/input/joystick/xpad.c':None,
 'sound/core/oss/pcm_oss.c':None,
 'drivers/nvme/host/pci.c':{10},
 'kernel/trace/ftrace.c':{1,2},
}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if choices[p] is not None and i not in choices[p]:return m[0]
        if p in ('drivers/i2c/busses/i2c-rcar.c','drivers/nvme/host/pci.c'):return m[3]
        if p=='kernel/trace/ftrace.c':return m[1].replace(b'dynamic or control ops',b'dynamic or per-CPU ops').replace(b'FTRACE_OPS_FL_CONTROL',b'FTRACE_OPS_FL_PER_CPU')
        return m[1]
    out=pat.sub(resolve,b)
    if p=='kernel/bpf/hashtab.c':
        obsolete=b'struct bucket {\n\tstruct hlist_head head;\n\traw_spinlock_t lock;\n};\n\n'
        assert out.count(obsolete)==1
        out=out.replace(obsolete,b'')
        assert out.count(b'struct bucket {')==1
        assert hashlib.sha1(b'blob '+str(len(out)).encode()+b'\0'+out).hexdigest()=='c08ed9731425b86dcfdd58cb78d9395aea85dc67'
    if p=='drivers/i2c/busses/i2c-rcar.c':
        assert b'rcar_i2c_flags_' not in out and out.count(b'#define ID_FIRST_MSG\t(1 << 1)')==1
        assert out.count(b'priv->flags = (priv->flags & ID_P_MASK) | ID_FIRST_MSG;')==1
        assert out.count(b'priv->flags &= ID_P_MASK;')==1
        assert out.count(b'rcar_i2c_prepare_msg(priv);')==2
        assert b'if (priv->flags & ID_FIRST_MSG) {' in out
        assert b'wait_event_timeout(priv->wait, priv->flags & ID_DONE,' in out
        assert out.count(b'rcar_i2c_clock_calculate(priv, &i2c_t);')==1
        assert out.count(b'devm_request_irq(dev, irq, rcar_i2c_irq,')==1
        # Balance the PM reference held by the multi-master path if probe fails.
        a=b' out_pm_disable:\n\tpm_runtime_disable(dev);'
        assert out.count(a)==1
        out=out.replace(a,b' out_pm_disable:\n\tif (priv->flags & ID_P_PM_BLOCKED)\n\t\tpm_runtime_put(dev);\n\tpm_runtime_disable(dev);')
    if p=='drivers/input/joystick/xpad.c':
        for a in (b'static bool xpad_prepare_next_init_packet(',b'static bool xpad_prepare_next_out_packet(',b'static int xpad_try_sending_next_out_packet(',b'static int xpad_start_input(',b'static int xpad_suspend(',b'static int xpad_resume(',b'packet->pending = false;',b'if (auto_poweroff && xpad->pad_present)'):
            assert out.count(a)==1,a
        assert b'if (xpad_prepare_next_init_packet(xpad))' in out
        assert b'packet->data[12] = 0xFF; /* repeat count */' in out
        assert b'.reset_resume\t= xpad_resume,' in out
    if p=='sound/core/oss/pcm_oss.c':
        assert out.count(b'static int snd_pcm_oss_change_params_locked(')==1
        assert out.count(b'static int snd_pcm_oss_change_params(')==1
        assert out.count(b'err = snd_pcm_oss_period_size(substream, params, sparams);')==1
        assert out.count(b'err = snd_pcm_kernel_ioctl(substream, SNDRV_PCM_IOCTL_HW_PARAMS, sparams);')==1
        assert b'if (atomic_read(&runtime->oss.rw_ref))' in out
        assert b'err = snd_pcm_oss_change_params_locked(substream);\n\tmutex_unlock(&runtime->oss.params_lock);' in out
    if p=='drivers/nvme/host/pci.c':
        assert b'static void nvme_remove_namespaces(struct nvme_dev *dev)' not in out
        assert out.count(b'nvme_remove_namespaces(&dev->ctrl);')==2
        assert b'\tmutex_unlock(&dev->shutdown_lock);\n}\n\nstatic int nvme_setup_prp_pools(' in out
    if p=='kernel/trace/ftrace.c':
        assert out.count(b'if (ops->flags & (FTRACE_OPS_FL_DYNAMIC | FTRACE_OPS_FL_PER_CPU))')==2
        assert out.count(b'goto free_ops;')==1 and out.count(b'free_ops:')==1
        assert out.count(b'per_cpu_ops_free(ops);')==1
        assert b'arch_ftrace_trampoline_free(ops);' in out
    return out

before=index()
assert len(before)==139
assert b'void nvme_remove_namespaces(struct nvme_ctrl *ctrl);' in pathlib.Path('drivers/nvme/host/nvme.h').read_bytes()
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='621439bd9f2c82221d9ddfa883bfc4cfedd3110a839b2a096cf73a12ca097df9','R45cb aggregate source/index/output identity mismatch'
assert len(out)==6 and len(complete)==4 and blocks==39 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45cb.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==135 and remaining_blocks==616,(len(after),remaining_blocks)
summary=(f'R45cb_staged_files={len(complete)}\nR45cb_partial_files={len(out)-len(complete)}\nR45cb_reviewed_blocks={blocks}\nR45cb_clean_duplicate_files={len(clean_out)}\nR45cb_remaining_conflicted_files={len(after)}\nR45cb_remaining_text_blocks={remaining_blocks}\n')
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
