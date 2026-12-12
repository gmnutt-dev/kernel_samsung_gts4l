#!/usr/bin/env python3
"""R45as: reconcile clock ungating and voltage votes, CIFS, SCTP, XFS and Btrfs."""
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
        if p=='drivers/clk/clk.c':
            assert not base and b'clk_vote_rate_vdd' in o and b'CLK_SET_RATE_UNGATE' in t
            t=change(t,b'\t\tclk_core_prepare(core);',b'\t\trc = clk_core_prepare(core);\n\t\tif (rc)\n\t\t\tgoto out;')
            t=change(t,b'\t\tclk_core_enable(core);\n\t\tclk_enable_unlock(flags);',b'\t\trc = clk_core_enable(core);\n\t\tclk_enable_unlock(flags);\n\t\tif (rc) {\n\t\t\tclk_core_unprepare(core);\n\t\t\tgoto out;\n\t\t}')
            trace=b'\ttrace_clk_set_rate(core, core->new_rate);\n\n'
            assert o.startswith(trace)
            return trace+t+change(o[len(trace):],b'\t\t\tgoto out;',b'\t\t\tgoto err_ungate;')
        if p=='fs/cifs/connect.c':
            if b'unsigned long echo_interval;' in o:return o
            return o.replace(b'SMB_ECHO_INTERVAL',b'server->echo_interval').replace(b'%d seconds',b'%lu seconds')
        if p=='net/sctp/sm_sideeffect.c':return change(o,b'if ((transport->state',b'if (net->sctp.pf_enable &&\n\t   (transport->state')
        if p=='fs/xfs/xfs_buf.c':return t
        if p=='fs/btrfs/extent_io.h':
            for name in (b'extent_range_clear_dirty_for_io',b'extent_range_redirty_for_io',b'extent_clear_unlock_delalloc'):
                o=change(o,b'int '+name,b'void '+name)
            return o
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='drivers/clk/clk.c':
        a=out.index(b'static int clk_change_rate(struct clk_core *core)');e=out.index(b'static int clk_core_set_rate_nolock(',a);s=out[a:e]
        s=change(s,b'err_set_rate:\n\tif (core->prepare_count)\n\t\tclk_unvote_rate_vdd(core, core->new_rate);\nout:',b'err_set_rate:\n\tif (core->prepare_count)\n\t\tclk_unvote_rate_vdd(core, core->new_rate);\nerr_ungate:\n\tif (core->flags & CLK_SET_RATE_UNGATE) {\n\t\tunsigned long flags;\n\n\t\tflags = clk_enable_lock();\n\t\tclk_core_disable(core);\n\t\tclk_enable_unlock(flags);\n\t\tclk_core_unprepare(core);\n\t}\nout:')
        assert s.index(b'rc = clk_core_prepare(core);')<s.index(b'rc = clk_vote_rate_vdd(core, core->new_rate);')
        assert s.count(b'clk_core_disable(core);')==2 and s.count(b'clk_core_unprepare(core);')==3
        out=out[:a]+s+out[e:]
    if p=='fs/cifs/connect.c':
        out=change(out,b'echo_interval = SMB_ECHO_INTERVAL;',b'echo_interval = server->echo_interval;')
        out=change(out,b'if (server->echo_interval != vol->echo_interval)',b'if (server->echo_interval !=\n\t    ((vol->echo_interval >= SMB_ECHO_INTERVAL_MIN &&\n\t      vol->echo_interval <= SMB_ECHO_INTERVAL_MAX) ?\n\t     vol->echo_interval : SMB_ECHO_INTERVAL_DEFAULT) * HZ)')
        assert not re.search(rb'\bSMB_ECHO_INTERVAL\b',out)
    return out

rules=r"""drivers/clk/clk.c 1 0 f13c3f4228d4d51d5649c3705fd565b4aac82913 64875a70512d53e0c37bce7630dd7525fe23c5db b4db67a446c81ad961d8ab3e027f1ff955483efb 73b173216fb916aef64a1a76cd5fca21fcaed502f258a465f2bcab4ef766d0ce 3004c6ee476c1831f8d9c9b6458ca465923ef801ed5859cb1d8b1a23b6abad88 6d64c33ea1d3ca53c356fb8acdbb4610cdfb64e986c7acba677c4f7f0ce5d2b4 Acquire ungate references before new-rate voltage vote; handle prepare, enable, vote and set-rate failures with balanced cleanup.
fs/cifs/connect.c 2 0 ecb0803bdb0e50479f50b0e874a4e87cb064e2d0 fa7f4a0ff576fafb3e8f63fdd828db2f808a20ba a763cd3d9e7c80589df30ddaa9515906c6fa6138 67b2fb4609c651e6947fdb967972b1212ef76725b74b0e7589b3ef521b1cd6ac a7c8c174403c70ca72f97dc08d6aee65c2da7b8302306c739ea2e97d7d1b79f1 cdc0d874e98a1fae1b2b6e4bbfad951a26bf22867233ad2472d3e0d3b70873bd Use configured echo interval in jiffies with vendor renegotiation and three-interval timeout; normalize volume seconds when matching existing connections.
net/sctp/sm_sideeffect.c 1 0 6098d4c42fa91287d3cde36ac05d860f76d4fe32 1f6aff626a438bc7f2fe194ae65ba3e599761799 b5327bb77458f3ae68e0098c45d00307a56ed2c5 690284412aecb5541781b64ee570a94de33da6db83b53b5cd521edac2bd3606a 7cd2307a181318b6edf7429d34cc1fd6aafa7ed154ade20bc1dfde86981e2924 d3046b15b555077267201dbf3378c9eb03f4bb77915a8d23639388321ed59225 Apply native namespace PF enable guard while preserving vendor per-transport retransmission thresholds.
fs/xfs/xfs_buf.c 1 0 3243cdf97f33f2998de6d8207d1128093a0ec587 44d65939ed18732bb4886c2739b6755c5c4ca8f5 435c7de42e5f322a82845382ad7e1fa54dfe3d0b 1378679653a2145d686acf43aea184352bc22abd3191845291b344c945eba27b 3ebcf04a04d0dc222a9bf773657ed61bcd7383e7709de81d4305d0df5c36d231 4df934ed0d2ccd9d0cc3e032f89b495f66fa95887c337efbefeb19e909745ec6 Drain rather than flush completion workqueue before walking buffer LRU; wait for chained work.
fs/btrfs/extent_io.h 1 0 f4c1ae11855f0b613894ea44026faf143021b613 9631be7fc9e24be27fdbfc0ad77b47d38be6b4a1 880d5292e9721f6f2c59dfd0f85d3f6fd2cde3bb df7ffd9bd141772ee902f64c2cc2586bb2fbd492416304f0866140d5d1cfb111 2c6ed743d08e3eb27b6c1330e99779c880f507304d09743f44b5fa5541921cd5 b038a03b424303e35463f90b3d262b7619883a634a50bd735789e4cef33777a1 Preserve const extent buffer signature and match upstream void return conversions in cleanly merged extent_io.c."""

before=index()
assert len(before)==355
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1)},p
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
assert len(out)==5 and len(complete)==5 and blocks==6
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45as.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==350 and remaining_blocks==1394,(len(after),remaining_blocks)
summary=(f'R45as_staged_files={len(complete)}\nR45as_partial_files={len(out)-len(complete)}\nR45as_reviewed_blocks={blocks}\nR45as_remaining_conflicted_files={len(after)}\nR45as_remaining_text_blocks={remaining_blocks}\n')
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
