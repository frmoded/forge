"""2026-12-30-1334: compare.py <before.json,...> <after.json,...> (from record.py): exit 1 and a list when anything but a REPEATED time signature differs."""
import json,sys
from collections import Counter,defaultdict
a,b=[{k:v for f in sys.argv[i].split(',') for k,v in json.load(open(f)).items()} for i in (1,2)]
print("only on one side:",len(set(a)^set(b)),sorted(set(a)^set(b))[:4]); a={k:a[k] for k in a if k in b}; bad=[]; T=defaultdict(Counter)
def once(before):                     # the rule: a staff keeps a sign only where the time really changes
    out=[]
    for part in before:
        cur=None; p=[]
        for m in part:
            keep=[]
            for t in m:
                if t!=cur: keep.append(t); cur=t
            p.append(keep)
        out.append(p)
    return out
for k in sorted(a):
    v,kind=k.split('/')[0],k.split('#')[1]; kind='bar' if kind=='bar' else 'note' if kind=='note' else 'note repeated or joined' if kind.startswith('note-') else 'bar repeated or extended'
    if kind=='note' and k.split('/')[1] in('phrases','compositions','arrangements','bars'): kind={'phrases':'phrase','compositions':'composition','arrangements':'arrangement','bars':'bar'}[k.split('/')[1]]
    x,y=a[k],b[k]
    if 'error' in x or 'error' in y:
        T[v]['no score in either']+=1
        if x!=y: bad.append((k,'error differs',x,y))
        continue
    T[v][kind]+=1; T[v]['scores']+=1; changed=False
    if set(x)!=set(y): bad.append((k,'fields')); continue
    for f in x:
        if x[f][0]!=y[f][0]: bad.append((k,f,'something other than the time signs differs'))
        if 'midi' in f: T[v]['MIDI files']+=1; continue
        n=lambda s:sum(len(m) for p in s for m in p)
        if x[f][1]!=y[f][1]:
            changed=True
            if y[f][1]!=once(x[f][1]): bad.append((k,f,'a sign other than a repeated one went'))
        if 'multi' in f: T[v]['signs before']+=n(x[f][1]); T[v]['signs after']+=n(y[f][1])
    T[v]['changed']+=changed
cols=['scores','bar','phrase','composition','arrangement','note','bar repeated or extended','note repeated or joined','changed','MIDI files','signs before','signs after','no score in either']; tot=Counter()
print('| vault | '+' | '.join(cols)+' |')
for v in T: print('|',v,'|',' | '.join(str(T[v][c]) for c in cols),'|'); tot.update(T[v])
print('| all |',' | '.join(str(tot[c]) for c in cols),'|'); print('differences:',len(bad)); [print(' ',*map(str,i)) for i in bad[:20]]
sys.exit(bool(bad))
