#!/usr/bin/env python3
"""R45ck: reconcile F2FS superblock and ALSA timer implementations."""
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
choices={'fs/f2fs/super.c':None,'sound/core/timer.c':None}
clean_paths=[]
def transform(p,b):
    i=0
    def resolve(m):
        nonlocal i
        i+=1
        if p=='fs/f2fs/super.c' and i==20:return m[3]
        if p=='sound/core/timer.c' and i==9:return m[3]
        return m[1]
    out=pat.sub(resolve,b)
    def once(data,a,c):
        assert data.count(a)==1,(p,a,data.count(a))
        return data.replace(a,c)
    def blob(data):
        return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    if p=='fs/f2fs/super.c':
        out=once(out,b'\t/* check log blocks per segment */\n\tif (le32_to_cpu(raw_super->log_blocks_per_seg) != 9) {\n\t\tf2fs_msg(sb, KERN_INFO,\n\t\t\t"Invalid log blocks per segment (%u)\\n",\n\t\t\tle32_to_cpu(raw_super->log_blocks_per_seg));\n\t\treturn 1;\n\t}\n\n',b'')
        start=out.index(b'static int __f2fs_commit_super(struct f2fs_sb_info *sbi, int block)\n');end=out.index(b'\nint f2fs_commit_super(',start)
        assert b'sb_getblk(sbi->sb, block)' in out[start:end]
        out=out[:start]+out[end+1:]
        orig=once(out,b'\terr = f2fs_create_root_stats();\n\tif (err)\n\t\tgoto free_filesystem;\n',b'\tf2fs_create_root_stats();\n')
        orig=once(orig,b'free_filesystem:\n',b'')
        orig=once(orig,b'SLAB_RECLAIM_ACCOUNT|SLAB_ACCOUNT, NULL);',b'SLAB_RECLAIM_ACCOUNT, NULL);')
        assert blob(orig)=='6b63c3102ff7884a9d54ff9ead5528a28c7391a3',blob(orig)
        assert out.count(b'static int __f2fs_commit_super(')==1 and b'f2fs_msg(sb,' not in out
        assert b'f2fs_crc_valid(sbi, crc, raw_super, crc_offset)' in out
    if p=='sound/core/timer.c':
        # Keep upstream early state check, system timer teardown and generic disconnect.
        # Remove the second identical state check after list deletion.
        a=b'\tif (!(timeri->flags & (SNDRV_TIMER_IFLG_RUNNING |\n\t\t\t       SNDRV_TIMER_IFLG_START))) {\n\t\tresult = -EBUSY;\n\t\tgoto unlock;\n\t}\n'
        out=once(out,a,b'')
        # Retain vendor NULL card protection for card/PCM timers but allow global timers.
        a=b'\t\tif (timer->card == NULL) {\n\t\t\tpr_debug("%s: timer->card is NULL\\n", __func__);\n\t\t\tcontinue;\n\t\t}\n\t\tif (timer->card->shutdown)\n\t\t\tcontinue;'
        out=once(out,a,b'\t\tif (timer->card && timer->card->shutdown)\n\t\t\tcontinue;\n\t\tif (!timer->card && (timer->tmr_class == SNDRV_TIMER_CLASS_CARD ||\n\t\t\t\t     timer->tmr_class == SNDRV_TIMER_CLASS_PCM))\n\t\t\tcontinue;')
        # Compare the hypothetical vendor-only file before the intentional additions.
        orig=pat.sub(lambda m:m[1],b)
        orig=once(orig,b'\tif (!(timeri->flags & (SNDRV_TIMER_IFLG_RUNNING |\n\t\t\t       SNDRV_TIMER_IFLG_START))) {\n\t\tspin_unlock_irqrestore(&timer->lock, flags);\n\t\treturn -EBUSY;\n\t}\n',b'')
        start=orig.index(b'static int snd_timer_s_close(');end=orig.index(b'static struct snd_timer_hardware snd_timer_system',start)
        orig=orig[:start]+orig[end:]
        orig=once(orig,b'\t.close =\tsnd_timer_s_close,\n',b'')
        start=orig.index(b'static void snd_timer_user_disconnect(');end=orig.index(b'static void snd_timer_user_tinterrupt(',start)
        orig=orig[:start]+orig[end:]
        orig=once(orig,b'\t\ttu->timeri->disconnect = snd_timer_user_disconnect;\n',b'')
        assert blob(orig)=='8692c52692c0f7bb57c3a0ae740091a8c9794b38',blob(orig)
        assert out.count(b'tu->qused--;')==1
        assert out.count(b'if (ti->disconnect)')==1 and out.count(b'tu->timeri->disconnect = snd_timer_user_disconnect;')==1
        assert b'.close =\tsnd_timer_s_close,' in out
    return out

before=index()
assert len(before)==92
assert re.search(rb'(?m)^#\s*define SLAB_ACCOUNT\s+',pathlib.Path('include/linux/slab.h').read_bytes())
assert re.search(rb'void\s*\(\*disconnect\)\(struct snd_timer_instance \*timeri\);',pathlib.Path('include/sound/timer.h').read_bytes())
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
assert hashlib.sha256(manifest.encode()).hexdigest()=='12106172de499d9d9b8270195674029c2224f499b9b8d91148a078da2a3d183e','R45ck aggregate source/index/output identity mismatch'
assert len(out)==2 and len(complete)==2 and blocks==31 and len(clean_out)==0
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
for p,b in clean_out.items():
    pathlib.Path(p).write_bytes(b)
    subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
(report/'resolved-files-R45ck.tsv').write_text('path\tinput_blocks\tremaining_blocks\tindex_identity\tblock_sha256\tnormalized_input_sha256\tnormalized_output_sha256\n'+manifest)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==90 and remaining_blocks==299,(len(after),remaining_blocks)
summary=(f'R45ck_staged_files={len(complete)}\nR45ck_partial_files={len(out)-len(complete)}\nR45ck_reviewed_blocks={blocks}\nR45ck_clean_duplicate_files={len(clean_out)}\nR45ck_remaining_conflicted_files={len(after)}\nR45ck_remaining_text_blocks={remaining_blocks}\n')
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
    for p in sorted({'include/linux/memcontrol.h','include/linux/mm.h','include/linux/mm_types.h','include/linux/rmap.h','include/linux/swap.h','include/linux/huge_mm.h','include/linux/page-flags.h','include/linux/fs.h','include/linux/radix-tree.h','include/linux/mempolicy.h','include/linux/netdevice.h','net/core/dev.c','include/linux/perf_event.h','arch/arc/Kconfig','fs/f2fs/f2fs.h','fs/f2fs/node.c','fs/f2fs/inode.c','fs/f2fs/namei.c','fs/f2fs/dir.c','fs/f2fs/file.c','fs/f2fs/super.c','include/linux/slab.h','include/sound/timer.h','fs/f2fs/sysfs.c','fs/f2fs/checkpoint.c','fs/f2fs/segment.c','fs/f2fs/extent_cache.c','fs/crypto/hooks.c','fs/crypto/fname.c','include/linux/fscrypt.h','include/linux/fscrypt_supp.h','include/linux/fscrypt_notsupp.h','include/linux/namei.h'}):
        for i,rev in enumerate((old,vendor,new),1):
            item=original_trees[rev].get(p)
            if item and item[0] in ('100644','100755'):add(f'original/{i}/{p}',git('cat-file','blob',item[1]))
        f=pathlib.Path(p)
        if f.is_file() and not f.is_symlink():add('merged/'+p,f.read_bytes())
print(summary)
