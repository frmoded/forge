"""2026-12-30-1334: record what the engine draws and plays for every note of a vault COPY (it writes .forge there), with the time signatures apart. Run it once per engine, each on its own copy, then compare.py."""
# scores.py <engine checkout> <out.json> <vault copy...>: every bar, phrase, composition, arrangement, rhythm note and every other note with a Score, run by the engine as the plugin runs it; what it draws and plays, with the time signs apart
import sys,os,json,re,random,signal,hashlib,base64,io,warnings,traceback
eng,out=sys.argv[1:3]; sys.path.insert(0,eng); warnings.filterwarnings('ignore')
for k in ('ANTHROPIC_API_KEY','OPENAI_API_KEY'): os.environ.pop(k,None)
import forge; assert os.path.realpath(forge.__file__).startswith(os.path.realpath(eng)), forge.__file__
import socket
def no(*a,**k): raise OSError('no network in this check')
socket.socket.connect=no
from forge.core import executor as X
from forge.core.snippet_registry import SnippetRegistry
from forge.core.graph_resolver import GraphResolver
from forge.core.serialization import serialize_result
from forge.music import lib
from music21 import midi, stream, meter
def xml(x):
    ids={}; x=re.sub(r'\b(id|ref)="([^"]+)"',lambda m:'%s="%d"'%(m[1],ids.setdefault(m[2],len(ids))),x)
    x=re.sub(r'<encoding-date>.*?</encoding-date>','',x)
    signs=[]
    for part in re.findall(r'<part [^>]*>.*?</part>',x,flags=re.S):
        p=[]
        for m in re.findall(r'<measure[^>]*>.*?</measure>',part,flags=re.S):
            t=re.findall(r'<time[ >].*?</time>',m,flags=re.S); p.append([re.sub(r'\s+','',i) for i in t])
        signs.append(p)
    y=re.sub(r'\s*<time[ >].*?</time>','',x,flags=re.S)
    y=re.sub(r'\s*<attributes>\s*(<divisions>\d+</divisions>\s*)?</attributes>',lambda m:'',y)
    return hashlib.sha256(y.encode()).hexdigest(),signs
def mid(b):
    f=midi.MidiFile(); f.openFileLike(io.BytesIO(base64.b64decode(b))); f.read(); f.close(); r=[]; ts=0; length=0
    for t in f.tracks:
        now=0; o=[]
        for e in t.events:
            if e.isDeltaTime(): now+=e.time; continue
            if str(e.type) in ('88','MetaEvents.TIME_SIGNATURE') or getattr(e.type,'name','')=='TIME_SIGNATURE': ts+=1; continue
            o.append((now,str(e.type),e.channel,e.pitch,e.velocity,repr(e.data)))
        length=max(length,now)
        if all(e[2] is None for e in o): o=o[:-1]                       # 1344: a track of signs only (tempo, time) ends where its last sign stands: its end mark moves with a repeated time sign; the length of the whole file is compared below
        r.append(o)
    return hashlib.sha256(json.dumps([r,length]).encode()).hexdigest(),ts
def record(score):
    p=serialize_result(score,{"snippet_id":"x","meta":{"title":"x"}}); r={}
    if not isinstance(p,dict): return None
    for k,v in p.items():
        if isinstance(v,str) and '<score-partwise' in v: r[k]=xml(v)
        elif 'midi' in k and isinstance(v,str): r[k]=mid(v)
    return r or None
_dg=X._domain_globals_for
X._domain_globals_for=lambda d:{**{k:f for k,f in vars(lib).items() if callable(f) and not k.startswith('_') and getattr(f,'__module__','')==lib.__name__},**_dg(d)}      # the plugin's glue has these for a tab (combine_tracks, compose_sections, thin_out_bars)
_rd=X.read_data_snippet
def played(snip):                      # a phrase used by another tab gives the bars its own Python makes (in the plugin the tab's code does this)
    d=_rd(snip)
    if isinstance(d,dict) and 'kind' in d and 'channels' not in d:
        c=X.extract_python(snip.get('body') or '')
        if c and 'def compute' in c: return X.exec_python(c,{},NOW['R'],vault_path=NOW['v'],registry=NOW['reg'],snippet_id=snip['snippet_id'])[1]
    return d
X.read_data_snippet=played; NOW={}
class Late(Exception): pass
def late(*a): raise Late('over 20 s')
signal.signal(signal.SIGALRM,late)
res={}
def one(name,make):
    random.seed(7); lib.random.seed(7) if hasattr(lib,'random') else None; signal.alarm(20)
    try: r=make()
    except BaseException as e: signal.alarm(0); res[name]={'error':type(e).__name__+': '+str(e).split('\n')[0][:120]}; return
    signal.alarm(0)
    if r: res[name]=r
WALTZ={'time_signature':'3/4','steps':12,'group_size':4,'tempo_bpm':100,'channels':{'kick':[i==0 for i in range(12)],'hihat':[i%4==0 for i in range(12)]}}
isbar=lambda d:isinstance(d,dict) and ('channels' in d or 'notes' in d) and 'steps' in d
for v in sys.argv[3:]:
    V=os.path.basename(v.rstrip('/')); reg=SnippetRegistry(); reg.scan(v); reg.set_resolution_order([*[x for x in reg.resolution_order() if x!='forge'],*[x for x in reg.loaded_vaults() if x not in reg.resolution_order()]]); R=GraphResolver(reg); NOW.update(R=R,reg=reg,v=v)
    for root,ds,fs in os.walk(v):
        ds[:]=sorted(d for d in ds if d!='.forge')
        for f in sorted(fs):
            if not f.endswith('.md') or f=='README.md': continue
            rel=os.path.relpath(os.path.join(root,f),v); text=open(os.path.join(root,f),encoding='utf-8',errors='replace').read(); tag=V+'/'+rel
            code=X.extract_python(text)
            for i,b in enumerate(re.findall(r'```json\n(.*?)```',text,flags=re.S)):
                try: d=json.loads(b)
                except Exception: continue
                if not isbar(d): continue
                one(f'{tag}#bar',lambda:record(lib.rhythm_data_to_stream(d)))
                for n in (2,4,8): one(f'{tag}#x{n}',lambda:record(lib.rhythm_bars_to_stream([d]*n)))
                one(f'{tag}#r3',lambda:record(lib.repeat(lib.rhythm_data_to_stream(d),3)))          # 1344: repeat(), sequence(), sequence_list(), with another time in between
                one(f'{tag}#s',lambda:record(lib.sequence_list(sections=[lib.rhythm_data_to_stream(x) for x in (d,d,WALTZ,WALTZ,d)])))
                if 'channels' in d:
                    for s in ('repeat_with_fills','building','ghost_notes'): one(f'{tag}#{s}',lambda:record(lib.rhythm_bars_to_stream(lib.extend_rhythm(d,bars=4,style=s,tempo_change_pct=-20))))
            if code and 'def compute' in code and re.search(r'^(type: *(action|data))',text,flags=re.M):
                sid=rel[:-3]
                def run():
                    so,val=X.exec_python(code,{},R,vault_path=v,registry=reg,snippet_id=sid)
                    if isinstance(val,list) and val and all(isbar(b) for b in val): val=lib.rhythm_bars_to_stream(val)
                    LAST[:]=[val] if isinstance(val,(stream.Stream,)) else []
                    return record(val) if LAST else None
                LAST=[]; one(f'{tag}#note',run)
                if LAST:                                                       # 1344: the note's own score, repeated and joined
                    score=LAST[0]; one(f'{tag}#note-r2',lambda:record(lib.repeat(score,2))); one(f'{tag}#note-s',lambda:record(lib.sequence(score,lib.rhythm_data_to_stream(WALTZ),score)))
json.dump(res,open(out,'w')); print(len(res),'recorded,',sum('error' in r for r in res.values()),'errors')
