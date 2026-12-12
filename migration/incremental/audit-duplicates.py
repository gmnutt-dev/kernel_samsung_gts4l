#!/usr/bin/env python3
"""Report potential merge-introduced duplicate definitions; never edit source."""
import collections,csv,hashlib,itertools,pathlib,re,subprocess,sys,zipfile
PAT=re.compile(rb'^<<<<<<<[^\n]*\n(.*?)^\|{7}[^\n]*\n(.*?)^=======$\n(.*?)^>>>>>>>[^\n]*\n',re.M|re.S)
LEX=re.compile(rb'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',re.S)
# This intentionally matches ordinary C definitions only; macros and generated
# declarations are audited separately, not parsed as C functions.
FUN=re.compile(rb'(?m)^(?![\s#]|if\b|else\b|while\b|for\b|switch\b|return\b|case\b|typedef\b)(?:[\w* \t]+\n)?[\w* \t]*?\b([a-zA-Z_]\w*)\s*\([^;{}]*?\)[^;{}\n]*\n\{')
PP=re.compile(rb'^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b')
MAC=re.compile(rb'^\s*#\s*define\s+([A-Za-z_]\w*)\b')
INC=re.compile(rb'^\s*#\s*include\s+([<"][^>"\n]+[>"])')
CFG=re.compile(rb'^\s*(?:menu)?config\s+([A-Za-z_]\w*)\b')

def blank(m):
    return re.sub(rb'[^\n]',b' ',m.group())

def audit_source(p,b):
    matches=list(PAT.finditer(b)); clean=PAT.sub(blank,b)
    overlap=[]; text=PAT.sub(b'',b)
    for i,m in enumerate(matches,1):
        o,base,t=m.groups();tags=[]
        if o==t:tags.append('equal')
        if o==base:tags.append('ours-base')
        if t==base:tags.append('theirs-base')
        for a,z,label in ((o,t,'ours'),(t,o,'theirs')):
            if a.strip() and a in z:tags.append(label+'-contained')
            if a.strip() and a in text:tags.append(label+'-elsewhere')
        if o.strip() and t.strip() and re.sub(rb'\s+',b'',o)==re.sub(rb'\s+',b'',t):tags.append('whitespace-equivalent')
        if tags:overlap.append((p,i,b.count(b'\n',0,m.start())+1,','.join(tags),len(o),len(t),hashlib.sha256(b'\0'.join(m.groups())).hexdigest()))
    definitions=collections.defaultdict(list);stack=[];scopes=[];lex=LEX.sub(blank,clean);scan=[];continuation=False
    is_c=p.endswith(('.c','.h'));is_cfg='Kconfig' in pathlib.PurePosixPath(p).name
    if not(is_c or is_cfg):return overlap,[]
    for i,(line,raw) in enumerate(zip(lex.splitlines(keepends=True),clean.splitlines(keepends=True)),1):
        directive=bool(re.match(rb'^\s*#',line)) or continuation
        if is_c and not continuation:
            m=PP.match(line)
            if m:
                op=m[1]
                if op in (b'if',b'ifdef',b'ifndef'):stack.append((i,0))
                elif op in (b'elif',b'else') and stack:stack[-1]=(stack[-1][0],stack[-1][1]+1)
                elif op==b'endif' and stack:stack.pop()
            for kind,rx in (('macro',MAC),('include',INC)):
                m=rx.match(raw if kind=='include' else line)
                if m:definitions[(kind,m[1])].append((i,tuple(stack),raw.strip()))
        if is_cfg:
            m=CFG.match(line)
            if m:definitions[('kconfig',m[1])].append((i,(),line.strip()))
        scopes.append(tuple(stack));scan.append(re.sub(rb'[^\n]',b' ',line) if directive else line)
        continuation=directive and line.rstrip(b'\r\n').endswith(b'\\')
    if is_c:
        code=b''.join(scan)
        import bisect
        offsets=[0]+[m.end() for m in re.finditer(b'\n',code)]
        for m in FUN.finditer(code):
            name=m[1]
            if name.isupper() or name in (b'__attribute__',b'__printf',b'__scanf',b'__aligned',b'__section'):continue
            line=bisect.bisect_right(offsets,m.start())
            depth=1;end=m.end()
            for brace in re.compile(rb'[{}]').finditer(code,end):
                depth+=1 if brace.group()==b'{' else -1
                if depth==0:
                    end=brace.end();break
            if depth or b'<<<<<<<' in b[m.start():end]:continue
            definitions[('function',name)].append((line,scopes[line-1],re.sub(rb'\s+',b' ',b[m.start():end])))
    rows=[]
    for (kind,name),items in definitions.items():
        if len(items)<2:continue
        for (l1,s1,c1),(l2,s2,c2) in itertools.combinations(items,2):
            if any(dict(s2).get(k,v)!=v for k,v in s1):continue
            priority='same-branch' if s1==s2 else 'possibly-overlapping-branches'
            comparison=('same-text' if c1==c2 else 'different-text') if kind=='function' else ('same-header' if c1==c2 else 'different-header')
            rows.append((p,'conflicted' if matches else 'clean',kind,name.decode('utf-8','replace'),l1,l2,priority,comparison))
    return overlap,rows

def git(*args):return subprocess.check_output(['git',*args])
def write_tsv(path,header,rows):
    with path.open('w',newline='') as f:
        w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerow(header);w.writerows(rows)
def main(report,vendor):
    changed={p.decode('utf-8','surrogateescape') for p in git('diff','--name-only','--no-renames','-z',vendor,'--').split(b'\0') if p}
    unmerged={x.split(b'\t',1)[1].decode('utf-8','surrogateescape') for x in git('ls-files','-u','-z').split(b'\0') if x}
    paths=changed|unmerged; overlaps=[];duplicates=[];scanned=0;skipped=[]
    for p in sorted(paths):
        f=pathlib.Path(p)
        if not f.is_file() or f.is_symlink():continue
        if not(p in unmerged or p.endswith(('.c','.h')) or 'Kconfig' in f.name):continue
        if f.stat().st_size>8*1024*1024:skipped.append((p,'oversize'));continue
        b=f.read_bytes()
        if b'\0' in b:skipped.append((p,'binary'));continue
        a,d=audit_source(p,b);overlaps.extend(a);duplicates.extend(d);scanned+=1
    # Prioritize actual same-branch duplicate function definitions in clean merge results.
    duplicates.sort(key=lambda r:(r[1]!='clean',r[2]!='function',r[6]!='same-branch',r[7]!='same-text',r[0],r[4]))
    write_tsv(report/'duplicate-conflict-overlaps.tsv',('path','block','line','categories','ours_bytes','theirs_bytes','block_sha256'),overlaps)
    write_tsv(report/'duplicate-definitions.tsv',('path','merge_status','kind','symbol','line1','line2','conditional_scope','body_comparison'),duplicates)
    write_tsv(report/'duplicate-audit-skipped.tsv',('path','reason'),skipped)
    included=set();used=0;coverage=[]
    with zipfile.ZipFile(report/'duplicate-clean-review.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for r in duplicates:
            p,status=r[:2]
            if status!='clean' or p in included:continue
            included.add(p);b=pathlib.Path(p).read_bytes()
            digest=hashlib.sha256(b).hexdigest()
            if used+len(b)>16*1024*1024:coverage.append((p,'budget-excluded',len(b),digest));continue
            z.writestr('merged/'+p,b);used+=len(b);coverage.append((p,'included',len(b),digest))
    write_tsv(report/'duplicate-clean-coverage.tsv',('path','coverage','bytes','sha256'),coverage)
    summary=(f'duplicate_audit_changed_paths={len(paths)}\nduplicate_audit_scanned_files={scanned}\n'
             f'duplicate_audit_overlap_blocks={len(overlaps)}\nduplicate_audit_definition_pairs={len(duplicates)}\n'
             f'duplicate_audit_clean_same_branch_function_pairs={sum(r[1]=="clean" and r[2]=="function" and r[6]=="same-branch" for r in duplicates)}\n'
             f'duplicate_audit_skipped_files={len(skipped)}\n')
    (report/'duplicate-audit-summary.txt').write_text(summary)
    with (report/'result.txt').open('a') as f:f.write(summary)
    print(summary)
if __name__=='__main__':main(pathlib.Path(sys.argv[1]),sys.argv[2])
