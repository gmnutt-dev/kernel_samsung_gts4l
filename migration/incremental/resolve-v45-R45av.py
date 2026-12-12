#!/usr/bin/env python3
"""R45av: reconcile reuseport, callers, barriers and HDA interrupt handling."""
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
        if p in ('net/core/sock_reuseport.c','include/net/sock_reuseport.h','tools/testing/selftests/net/reuseport_bpf.c','include/asm-generic/barrier.h'):return o
        if p=='arch/x86/include/asm/barrier.h':
            assert o.startswith(b'#define smp_mb__before_atomic()') and b'weak_wrmsr_fence' in o
            return t+o[o.index(b'\n/*\n'):]
        if p=='sound/pci/hda/hda_controller.c':return t
        if p=='net/ipv4/udp.c':
            if b'static int udp_reuseport_add_sock(' in o or b'udp_reuseport_add_sock(sk, hslot, saddr_comp)' in o or b'int ipv4_rcv_saddr_equal(' in o:return o
            return m.group()
        if p=='net/core/filter.c':
            if any(x in o for x in (b'static int __reuseport_attach_prog(',b'err = __reuseport_attach_prog(prog, sk);',b'static struct bpf_prog *__get_bpf(',b'int sk_reuseport_attach_bpf(',b'struct bpf_prog *prog = __get_bpf(ufd, sk);',b'if (IS_ERR(prog))\n\t\treturn PTR_ERR(prog);')) and any(x in t for x in (b'__reuseport_attach_prog(',b'__get_bpf(',b'int sk_attach_bpf(',b'bpf_skb_store_bytes(',b'char buf[BPF_LDST_LEN]',b'flags & ~(BPF_F_RECOMPUTE_CSUM)')):return o
            if not o and b'skb_postpush_rcsum(skb, ptr, len);' in t:return o
            return m.group()
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='net/core/filter.c':
        s=out[out.index(b'static int __reuseport_attach_prog('):out.index(b'struct bpf_scratchpad {')]
        assert not pat.search(s) and s.count(b'reuseport_alloc(sk, false)')==1 and s.count(b'int sk_reuseport_attach_bpf(')==1 and b'bpf_skb_store_bytes(' not in s
    if p=='net/ipv4/udp.c':
        s=out[out.index(b'static int udp_reuseport_add_sock('):out.index(b'EXPORT_SYMBOL(udp_lib_get_port);')]
        assert not pat.search(s) and s.count(b'reuseport_alloc(sk, inet_rcv_saddr_any(sk))')==1 and s.count(b'sk_add_node_rcu(sk, &hslot->head);')==1
    if p=='arch/x86/include/asm/barrier.h':assert out.count(b'#include <asm-generic/barrier.h>')==1 and out.count(b'weak_wrmsr_fence(')==1 and b'#define smp_mb__before_atomic()' not in out
    if p=='sound/pci/hda/hda_controller.c':
        s=out[out.index(b'irqreturn_t azx_interrupt('):out.index(b'EXPORT_SYMBOL_GPL(azx_interrupt);')]
        assert s.count(b'azx_writeb(chip, RIRBSTS, RIRB_INT_MASK);')==1 and s.count(b'snd_hdac_bus_update_rirb(bus);')==1
    return out

rules=r"""net/core/sock_reuseport.c 1 0 - 5b790e7a14db1891c023440cb947e0fd1e55ec9d e92b759d906c1bbcad5ff3ecc977d6393df90361 ee3c2c535b5c6389edc2b6dd322593183ea0c6b74ce566a8cbbd37d72dad760d ce856a899b3ac02b7f486e9767831929f6c3a598a84cf5f850a44999b44973cc 4f7418316e2d26fb85694965c4c0ed619742f5aea14c61e6c50d46d9ad9c7a3c Retain newer race-safe allocation, group ID lifetime, RCU release and bind-inany policy.
include/net/sock_reuseport.h 1 0 - fca7fd1fa92cb681a5639a74cbc804216c73174f aecd30308d500b53a1b46902f2b3d254bcbc39b6 6ae8887c2c3243d2a2cbddce7d80033bf90b98579752e2ae809736b436ca20f6 6b421f69ec355f2715d2de86105c957ab192abe2a2043e0909bb95a66e3eae6c 6743343d20c91d1ea0c2d62e2f2549fae435923da41fa78692bdb51f1e41ec56 Match vendor implementation and two/three argument allocation and add APIs.
tools/testing/selftests/net/reuseport_bpf.c 1 0 - b5277106df1fd156b5e7c0b30b55952c369b6bd1 bec1b5dd2530591543e688785674c4bd4178024a 1ce58f5ef53fe2c0f56146e82a45b13ab0ed928f51d1ef799c3a1c4370ffd9d0 d6a529d9682fe68b1fcb9019cb5c5fd70e9edb66ff77f6081000aa81981e59b0 a03699d1bd5f05eb840133b5a8eb929e900df131d340bcbe3bdec2d4280f7d76 Retain superset of upstream tests including TCP Fast Open and memory lock handling.
include/asm-generic/barrier.h 1 0 b42afada1280e08534d6e98fbf9364b3dcae9d8a 305e03b19a26e3aa992c7439fa663658d5221b4f 1cceca146905013dbe2c346020ad73fe3df68ce5 4d0162f67967ae40468a9654e53ee7f8559ad83e599384ab2788669b22de6b2f 3c4bdaf406ec08f64d15613ea1642bfd0aea5a23d7b203fbeca4a30c6367fc81 f8e3aed5f329a05fa1eeb6ff5530e8edd729a0884706eedd6bd69b3b099ac150 Retain native guest barriers and newer control dependency and conditional-load helpers.
arch/x86/include/asm/barrier.h 1 0 0681d2532527f6027a4dada67d1d18156a4cebd2 134d7ffc662e806e86dc56b7eea3d548719b7b07 a584e1c50918406a0398cf4a013432e47abf143e c42a98b0d95605411f729387bde95f016999fe5326f44c6648b16e7a5ec042b3 ce6d6d60120cc7856525deb32b6168fd832f8bbe8819e7030f014ff4eaf91017 68ed7650c616f06febe1a650df23371c215707f1c80ab728541a5c4661055e46 Use native internal compiler barriers and generic wrapper while preserving WRMSR ordering safeguard.
sound/pci/hda/hda_controller.c 1 0 22dbfa563919fca4ace4d3d50b7c822008c7bb34 a25e34b2f82a62e8a7585f54dd12dbc7f3d24b1c 27de8015717d95fdf45ac512a77c60eb32202d67 046aaff652749931d26b6691f3dd9b26dbb497f3d93b2591bceb350cdb44c4e1 9161ee2f87937559f8a377cda6d7da8f198c1165b70929e5d8d4da87c3af5df7 df92997b2967991c6b72c91b605c9df7bde4026265fc560a4edaec437eb20c17 Integrate native bounded interrupt loop with active flag and RIRB interrupt acknowledge; retain vendor workaround capability.
net/ipv4/udp.c 18 15 c43890848641948b1e9c55244614ac9a48756753 5dbe1ccd9a93680605e226fbae104a81f5acd407 95d2f198017ef1a6db687ddfe405a13830a37f3f 6cee1836dd51149383e176f20b51d714b4b2d58f439035957419a6ca42f2f1be 5d682a2216279bcb4ac7a15b4479b316028a4cad84cd53284ce657265d3804fd 6e68ed444cd3403378bf9f0478af0d7fde6f273295a3e6c41d2f1785b271fed3 Retain newer reuseport allocation and rollback, hlist insertion and exported address equality; defer other lookup changes.
net/core/filter.c 24 17 672eefbfbe99fff2ade1bd2a095fb2366a2d2c0b 9c77ae77fa0ce489ec0f13dbe623434d95bf0640 bba502f7cd575692a9ed795f83d2fdedf2428ed6 41330d415e3864dc807aba04c91bc03a10970e92b2e2dcfa0d913f7ffcc63eac f07dd784f901a92af0fd6e3a07d2a6785f809ec9eacc18ec1547e2dd7eb9b0d4 f77e6dcddc5153f04ff5748232661ba05741ec70aa19c17e1ab3e87452bfe0ac Preserve newer reuseport attach and typed program lookup; avoid duplicate obsolete skb store helper while leaving unrelated conflicts."""

before=index()
assert len(before)==340
out={}
complete=set()
records=[]
blocks=0
for line in rules.splitlines():
    p,n,left,a,c,d,blockhash,inputhash,outputhash,reason=line.split(' ',9)
    n,left=int(n),int(left)
    assert before[p]=={str(i):('100644',oid) for i,oid in enumerate((a,c,d),1) if oid!='-'},p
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
assert len(out)==8 and len(complete)==6 and blocks==16
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45av.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==334 and remaining_blocks==1362,(len(after),remaining_blocks)
summary=(f'R45av_staged_files={len(complete)}\nR45av_partial_files={len(out)-len(complete)}\nR45av_reviewed_blocks={blocks}\nR45av_remaining_conflicted_files={len(after)}\nR45av_remaining_text_blocks={remaining_blocks}\n')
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
