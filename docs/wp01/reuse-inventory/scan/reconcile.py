import subprocess,sys,json
def git(r,*a): return subprocess.run(['git','-C',r]+list(a),capture_output=True,text=True,check=True).stdout
for r in ['CryptoPulseV2.git','PulseWorkerV2.git']:
    allc=git(r,'rev-list','--all').split()
    merges=set(git(r,'rev-list','--all','--merges').split())
    nonm=[c for c in allc if c not in merges]
    cats={}
    for c in nonm:
        ns=git(r,'show','--format=','--numstat','--no-renames',c).strip().splitlines()
        if not ns: cat='EMPTY (no file change)'
        else:
            st=git(r,'show','--format=','--name-status','--no-renames',c).split()
            kinds={l.split('\t')[0][0] for l in git(r,'show','--format=','--name-status','--no-renames',c).strip().splitlines()}
            added=[l for l in ns if not l.startswith('-\t-')]
            addlines=sum(int(l.split('\t')[0]) for l in added if l.split('\t')[0]!='-')
            if kinds<= {'D'}: cat='DELETION-ONLY'
            elif not added: cat='BINARY-ONLY'
            elif addlines==0: cat='NO-ADDED-LINES (deletions/mode only in text files)'
            else: cat='TEXT-ADDITIONS'
        cats.setdefault(cat,[]).append(c)
    print('==',r,'all',len(allc),'merges',len(merges),'nonmerge',len(nonm))
    for k,v in sorted(cats.items()): print(f'  {k}: {len(v)}')
    json.dump(cats,open(r.replace('.git','')+'-cats.json','w'))
