#!/usr/bin/env python3
"""R45au: reconcile namespace allocation, BPF names and verifier, and fork lifecycle."""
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
        if p=='kernel/user_namespace.c':
            if b'unsigned long page;' in o:
                assert b'char *kbuf = NULL' in t
                return b'\tchar *kbuf, *pos, *next_line;\n\tssize_t ret;\n\n\t/* Only allow < page size writes at the beginning of the file */\n\tif ((*ppos != 0) || (count >= PAGE_SIZE))\n\t\treturn -EINVAL;\n\n\t/* Copy userspace data before taking the namespace mutex. */\n\tkbuf = memdup_user_nul(buf, count);\n\tif (IS_ERR(kbuf))\n\t\treturn PTR_ERR(kbuf);\n'
            assert not o and b'memdup_user_nul' in t
            return o
        if p=='kernel/bpf/verifier.c':return o
        if p=='kernel/bpf/inode.c':
            if b'bpf_lookup' in o:
                assert b'static int bpf_rename(' in t
                helper=b'static bool bpf_dname_reserved(struct inode *dir, struct dentry *dentry)\n{\n\treturn (dir->i_mode & S_IALLUGO) && strchr(dentry->d_name.name, \'.\');\n}\n\n'
                o=change(o,b"if ((dir->i_mode & S_IALLUGO) &&\n\t    strchr(dentry->d_name.name, '.'))",b'if (bpf_dname_reserved(dir, dentry))')
                assert t.count(b'bpf_dname_reserved(new_dentry)')==2
                t=t.replace(b'bpf_dname_reserved(new_dentry)',b'bpf_dname_reserved(dir, new_dentry)',1)
                t=change(t,b'bpf_dname_reserved(new_dentry)',b'bpf_dname_reserved(new_dir, new_dentry)')
                t=change(t,b'struct inode *new_dir, struct dentry *new_dentry)',b'struct inode *new_dir, struct dentry *new_dentry,\n\t\t      unsigned int flags)')
                t=change(t,b'simple_rename(old_dir, old_dentry, new_dir, new_dentry);',b'simple_rename(old_dir, old_dentry, new_dir, new_dentry, flags);')
                return helper+o+t
            assert b'.rename2' in o
            return b'\t.rename2\t= bpf_rename,\n\t.link\t\t= bpf_link,\n'
        if p=='kernel/fork.c':
            if b'cgroup_post_fork' in o or b'cgroup_cancel_fork' in o:return o
            return m.group()
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='kernel/user_namespace.c':
        a=out.index(b'static ssize_t map_write(');e=out.index(b'ssize_t proc_uid_map_write(',a);s=out[a:e]
        assert s.count(b'memdup_user_nul(')==1 and s.count(b'kfree(kbuf);')==1 and b'free_page(' not in s
        assert s.index(b'memdup_user_nul(')<s.index(b'mutex_lock(&userns_state_mutex)')
    if p=='kernel/bpf/inode.c':
        assert out.count(b'bpf_dname_reserved(')==4 and out.count(b'.rename2\t= bpf_rename,')==1
        assert out.count(b'simple_rename(old_dir, old_dentry, new_dir, new_dentry, flags);')==1
    if p=='kernel/bpf/verifier.c':
        assert out.count(b'verbose(env, "invalid shift %d\\n", insn->imm);')==1 and out.count(b'static void adjust_subprog_starts(')==1
        assert b'new_prog = bpf_patch_insn_single(env->prog, off, patch, len);' in out
    if p=='kernel/fork.c':
        assert out.count(b'cgroup_post_fork(p);')==1 and out.count(b'sched_post_fork(p);')==1 and out.count(b'cgroup_cancel_fork(p);')==1
    return out

rules=r"""kernel/user_namespace.c 2 0 88fefa68c5164c88e5ec2487c942b15e3914666b 281ce51e43b48d36fa8373470f11d94e857328eb 9bafc211930c79fac444a77f6f075a04ccc7f980 52ceb87c306011362fd7be29dedd3f8e10a872b3c68825ed8dcb633be86359ed bc9d42a3c4210c6e4f4e631b82d2a52aea9f3bc3a284b610c6908bd1c37892ba 33c0431b97436abbb727e741fe297420a3f60ba54c571a4759c44133a1ccbea9 Use upstream memdup_user_nul and kfree pairing while preserving vendor copy before namespace mutex; eliminate duplicate allocation.
kernel/bpf/inode.c 2 0 5a8a797d50b74a8bb698760856c1849ff9bcc084 2b0159ddfa5ae30c653b7548c4d8ff2b09f7bc5b f2ece3c174a5b540b40492833048d6c8bd9f3f1c 4a0ccaabffb5f6130174675bcae24cb03cf0dc9ec67af28bcaa75b9b756b19d1 d09ff42837557a8951786688d825622d5c3e9249c9bbf775af6c1c4df6ef13a8 4961943d26b740dbd026b0e8115622cf4b5e3360fafa4a56ceca735ba92fa20e Share vendor directory-mode dot-name policy across lookup, link and rename; retain symlink and flags-aware rename2.
kernel/bpf/verifier.c 2 0 a7945d10b378bed8eb7243bd52923d232b1f49de ec7e5487fec7fb19ed3c5ff9a9bdc9cb92afc8f6 2e7f7ab739e41c46072a69e787bf4e44f560ae55 d6e34c608072571497d35720255efcbea921acaec5d7568bf0a437c21db290df 09891119780d8bb878dd0941164275097b0f433faff9a0fbd05a6c485416dc4b 8566ff03e364522c7be1428bf1b0009a23fb32fb4ef0d6e1d015262562795d26 Retain newer shift validation and auxiliary data/subprogram updates; branch relocation and range checks already implemented in vendor bpf core.
kernel/fork.c 3 1 1155eac616878b5494ae94f2f1d0294812ddda72 902ef6cac6306b413adacc103430ffb46de11b33 2e391c754ae730bd2d8520c2ab497c403220c6e3 5e4e7be766d0ca99d343944035d9a265368aaf6a680a36f910c5d3382e7c0c7c 77cbf83ebd8a615659898defeb7f082bc0d37ec21c907cdc139ba93919bf040b 49ed3ac00a0f30611b8f9b96611e770a49a135dfec65f92a69e9ce9d698a51af Preserve vendor post-fork scheduler hook and cgroup/PIDFD error unwind; defer slab accounting."""

before=index()
assert len(before)==343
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
assert len(out)==4 and len(complete)==3 and blocks==8
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45au.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==340 and remaining_blocks==1378,(len(after),remaining_blocks)
summary=(f'R45au_staged_files={len(complete)}\nR45au_partial_files={len(out)-len(complete)}\nR45au_reviewed_blocks={blocks}\nR45au_remaining_conflicted_files={len(after)}\nR45au_remaining_text_blocks={remaining_blocks}\n')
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
