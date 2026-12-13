#!/usr/bin/env python3
"""List every unique blob reachable from all refs that Git classifies as binary
(NUL byte in the first 8000 bytes, Git's own heuristic). Output TSV: blob, size, sha256, first_path."""
import subprocess, sys, hashlib
repo = sys.argv[1]
objs = subprocess.run(['git','-C',repo,'rev-list','--all','--objects'],capture_output=True,text=True,check=True).stdout.splitlines()
paths = {}
for l in objs:
    p = l.split(' ',1)
    if len(p)==2: paths.setdefault(p[0], p[1])
batch = subprocess.run(['git','-C',repo,'cat-file','--batch-check=%(objectname) %(objecttype) %(objectsize)'],
    input='\n'.join(paths)+'\n',capture_output=True,text=True,check=True).stdout.splitlines()
blobs = [l.split() for l in batch if l.split()[1]=='blob']
for oid,_,size in sorted(blobs):
    data = subprocess.run(['git','-C',repo,'cat-file','blob',oid],capture_output=True,check=True).stdout
    if b'\0' in data[:8000]:
        print(f"{oid}\t{size}\t{hashlib.sha256(data).hexdigest()}\t{paths[oid]}")
