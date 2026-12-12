#!/usr/bin/env python3
"""R45ay: reconcile UBSAN, debug configuration, EFI, HFI1 and tags."""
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
        if p=='lib/ubsan.c':
            assert o.replace(b'address %p with insufficient space',b'address %pk with insufficient space')==t
            return t
        if p in ('lib/Kconfig.ubsan','scripts/Makefile.ubsan','drivers/firmware/efi/arm-init.c','scripts/tags.sh'):return o
        if p in ('lib/Kconfig.debug','drivers/staging/rdma/hfi1/user_pages.c'):return t
        raise AssertionError(p)
    out=pat.sub(resolve,b)
    if p=='lib/ubsan.c':
        assert out.count(b'address %pk with insufficient space')==1
    if p=='lib/Kconfig.ubsan':
        assert out.count(b'config UBSAN_SANITIZE_ALL\n')==1 and out.count(b'depends on !COMPILE_TEST')==1
    if p=='scripts/Makefile.ubsan':
        assert out.count(b'-Wno-maybe-uninitialized')==1 and out.count(b'ifdef CONFIG_UBSAN\n')==1
    if p=='lib/Kconfig.debug':
        assert out.count(b'source "lib/Kconfig.ubsan"')==1 and out.count(b'config STRICT_DEVMEM\n')==1 and out.count(b'config IO_STRICT_DEVMEM\n')==1
    if p=='drivers/firmware/efi/arm-init.c':
        assert out.count(b'if (IS_ENABLED(CONFIG_ARM))')==1 and out.count(b'memblock_reserve(params.mmap & PAGE_MASK,')==1
    if p=='drivers/staging/rdma/hfi1/user_pages.c':
        assert b'__hfi1_get_user_pages(' not in out and b'__hfi1_release_user_pages(' not in out
        assert out.count(b'int hfi1_acquire_user_pages(')==1 and out.count(b'void hfi1_release_user_pages(')==1
    if p=='scripts/tags.sh':
        a=b'# Basic regular expressions with an optional /kind-spec/ for ctags and\n'
        assert out.count(a)==2
        first=out.index(a); second=out.index(a,first+len(a)); end=out.index(b'exuberant()\n',second)
        s=out[first:second]; old=out[second:end]
        # Combine the C patterns without dropping upstream-only tags.
        def cregex(x):
            start=x.index(b'regex_c=(\n')+len(b'regex_c=(\n'); stop=x.index(b'\n)\n',start)
            return start,stop,x[start:stop].splitlines()
        i,j,patterns=cregex(s); _,_,oldpatterns=cregex(old)
        missing=[line for line in oldpatterns if line not in patterns]
        assert len(missing)==1 and b'DEFINE_PCI_DEVICE_TABLE' in missing[0]
        s=s[:j]+b'\n'+b'\n'.join(missing)+s[j:]
        out=out[:first]+s+out[end:]
        assert out.count(b'\nsetup_regex()\n')==1 and out.count(b'\nregex_c=(\n')==1 and out.count(b'DEFINE_PCI_DEVICE_TABLE')==1
    return out

rules=r"""lib/ubsan.c 1 0 100644 - fb0409df1bcf8474969ab5bf28f2c9623a77e041 8799ae5e2e42bb4f7142419a2b34e5bd4caf9f3b 99219c9e0d4ab91c138e68d9036612d7993a2bb325914e237542d8c37eb31e77 5bc6928e221c6d88f217a8420b64cfc8dffa9f7790526350f0c1599d3139eb33 8ec0c305f39b7cc80fa6bff024f9e9ee252c7011ad492d44fa99aa4740b96e1a Use upstream restricted pointer formatting; runtime otherwise identical.
lib/Kconfig.ubsan 1 0 100644 - 39494af9a84ac89e6fbbc1f25d9407c70d19e66f e07c1ba9ba1339a80dac79d59255d80d600b096e 8bf0acaf62aa546e265c8c64677645770e60f9951c1256502715abe7509fb14c 5a6d527a154b48b6c59b5bec5adb54af9d0c26d8b4cd2cc8be889c8da70c200e 7410b6e12095972e86d028e0e66f212be0ac5a0b774dc73f28405a2fee495472 Keep vendor COMPILE_TEST exclusion paired with sanitizer compiler warning policy.
scripts/Makefile.ubsan 1 0 100644 - 77ce538268b5d7c4ebee9b598d17dadcd4dfd189 8ab68679cfb5b65cebd5f05d5d5054812bd4c651 7e309ae44c66bb2bfddd2e07fe28127d8d3671108b849b2d249af66b85017fcf b12ec14f687c0b526f601e66d6369b757c996e57be35a8ff565c495dfdaa5dc2 9af3518f54b39e198537bdf4eb77510172032cc25e946e7590ee7a9e6a040ff4 Preserve vendor maybe-uninitialized warning suppression when instrumenting.
lib/Kconfig.debug 1 0 100644 8c15b29d5adc64214880cf7c066fb83349f612aa c336e71aea3d6d7738787e42f03afe1f211c06f6 8bfd1aca7a3d01a9887700b3f90d1d5697a9dab4 fab06058b762bc9d7dd8bcb32702d8e35e15ea305b67bb477ddcb6ecb2a1f72d e2993ed1425e986f01b1b685a9c1f9ab563d0b8a92c76eb010ab339dd0089825 7f11d217b8d6b7576d88a993af82eb955534bf856f638d07291ccdc4a0d34bc7 Include UBSAN once and integrate relocated generic STRICT_DEVMEM and IO_STRICT_DEVMEM definitions.
drivers/firmware/efi/arm-init.c 1 0 100644 - a76c35fc0b927f45782f25607032b7724dd62138 9e15d571b53c2bd759e1b0e6c0d0bda0795740a9 49ae45bf1935ed9d3df6bd5b44868fc4bec55f27aa63cd073e02165091c8769a 25d199170535104832a7767f0c42a78a23c2488fb5cdb6bf349a08f5a8ef41a7 da9670fe6f0b449b23797c06cd5d9003dc99646fc42429e50806505ab91cad19 Preserve vendor ARM-only nomap and ARM64 memory map reservation.
drivers/staging/rdma/hfi1/user_pages.c 1 0 100644 9071afbd7bf44d271aef8072074af869df77fa5c b776b74d3d1465e5a436ff145eab30980ff38590 692de658f0dce6dcb4b2a34a65aa0eab1873f409 d885fb8cd554affa9cfaa3f84bed59a13e9694e03fc26a3d27888346876554b8 9620acd59274b6bba32fabc5d0cc9e711ab417fc7137eac83fbe98657278a077 1ae6ac2b2af0cfdfaeb6ae286f8ce72720361d7f35064738609334592f351df8 Delete obsolete private helpers replaced by merged fast GUP and release functions.
scripts/tags.sh 1 0 100755 262889046703ea02055fcec52cfc6b3e2ebf1dd0 870db1f0df21a70c3a5fedc93d4d623033794cf8 23ba1c6a0a5936f5d3ca1194e92934a05b423644 d40cfa799dc4c96ceba6e477d9868f83f4b676da65831f5fed9da6d0ea2d6d7e 60472703c380107684f37caa8373b3a85616ede74743445ddf5cc49f1a417470 09d07b8bbbaee0fceb87bcd6c1fa0e28996a9fdabefdbf4df138049d484d5070 Preserve enhanced vendor tags and combine duplicate regex definitions with upstream PCI device table tag."""

before=index()
assert len(before)==323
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
assert len(out)==7 and len(complete)==7 and blocks==7
for p,b in out.items():
    pathlib.Path(p).write_bytes(b)
    if p in complete:subprocess.run(['git','add','--',p],check=True)
after=index()
assert set(after)==set(before)-complete
assert all(after[p]==before[p] for p in after)
with (report/'resolved-files-R45ay.tsv').open('w',newline='') as f:
    w=csv.writer(f,delimiter='\t',lineterminator='\n')
    w.writerow(['path','input_blocks','remaining_blocks','block_sha256','normalized_input_sha256','normalized_output_sha256','rationale'])
    w.writerows(records)
remaining_blocks=0
for p in after:
    f=pathlib.Path(p)
    if f.is_file() and not f.is_symlink():remaining_blocks+=len(re.findall(rb'(?m)^<{7,}(?= |$)',f.read_bytes()))
assert len(after)==316 and remaining_blocks==1337,(len(after),remaining_blocks)
summary=(f'R45ay_staged_files={len(complete)}\nR45ay_partial_files={len(out)-len(complete)}\nR45ay_reviewed_blocks={blocks}\nR45ay_remaining_conflicted_files={len(after)}\nR45ay_remaining_text_blocks={remaining_blocks}\n')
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
