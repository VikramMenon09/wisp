#!/usr/bin/env python3
"""Q4. Interleaved WebKit-host vs Chromium headless shell. phys_footprint via /usr/bin/footprint, all processes per browser."""
import ctypes,struct,subprocess,os,sys,time,json,re,tempfile,shutil,select,statistics as st
HOST='/tmp/claude-501/probebin/host'
CS=os.path.expanduser('~/Library/Caches/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-mac-arm64/chrome-headless-shell')
PAGES={'static':'http://127.0.0.1:18765/static.html','wikipedia':'https://en.wikipedia.org/wiki/WebKit','excalidraw':'https://excalidraw.com/'}
SETTLE=6
def ps():
    o=subprocess.run(['ps','-axo','pid=,ppid=,command='],capture_output=True,text=True).stdout
    return {int(l.split(None,2)[0]):(int(l.split(None,2)[1]),l.split(None,2)[2]) for l in o.splitlines()}
def wk(p): return {k for k,v in p.items() if 'com.apple.WebKit.' in v[1]}
class WK:
    mode='offscreen+lie+key'
    def __init__(s,url):
        s.t=time.time(); s.p=subprocess.Popen([HOST,url,s.mode],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    def ready(s):
        r,_,_=select.select([s.p.stdout],[],[],60); s.line=s.p.stdout.readline().strip() if r else 'TIMEOUT'; s.dt=time.time()-s.t
    def pids(s): return [s.p.pid]+[int(x) for x in re.findall(r'(?:web|gpu|net)=(\d+)',s.line)]
    def stop(s): s.p.stdin.close(); s.p.wait(10)
class WKdpr1(WK): mode='offscreen+lie+key+dpr1'
class WKnowindow(WK): mode='nowindow'
class CR:
    flags=[]
    def __init__(s,url):
        s.url=url; s.d=tempfile.mkdtemp(prefix='crprof'); r1,w1=os.pipe(); r2,w2=os.pipe(); s.w=w1; s.r=r2; s.buf=b''; s.n=0
        a,b=os.dup(r1),os.dup(w2)
        def pre():
            x=os.dup2(a,50); y=os.dup2(b,51); os.dup2(50,3); os.dup2(51,4)
        s.t=time.time()
        s.p=subprocess.Popen([CS,'--remote-debugging-pipe','--user-data-dir='+s.d,'--no-first-run','--window-size=1000,700',*s.flags,'about:blank'],preexec_fn=pre,close_fds=False,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for f in (a,b,r1,w2): os.close(f)
    def msg(s,until,timeout=60):
        end=time.time()+timeout
        while time.time()<end:
            while b'\0' in s.buf:
                m,s.buf=s.buf.split(b'\0',1); m=json.loads(m)
                if until(m): return m
            if select.select([s.r],[],[],1)[0]: s.buf+=os.read(s.r,1<<20)
        raise TimeoutError
    def send(s,meth,params={},sid=None,wait=True):
        s.n+=1; n=s.n; m={'id':n,'method':meth,'params':params}
        if sid: m['sessionId']=sid
        os.write(s.w,json.dumps(m).encode()+b'\0')
        if wait: return s.msg(lambda m:m.get('id')==n).get('result',{})
    def ready(s):
        t=[x for x in s.send('Target.getTargets')['targetInfos'] if x['type']=='page'][0]['targetId']
        sid=s.send('Target.attachToTarget',{'targetId':t,'flatten':True})['sessionId']; s.send('Page.enable',sid=sid)
        s.send('Page.navigate',{'url':s.url},sid=sid,wait=False); s.msg(lambda m:m.get('method')=='Page.loadEventFired'); s.dt=time.time()-s.t
        s.line='dpr='+str(s.send('Runtime.evaluate',{'expression':'devicePixelRatio'},sid=sid)['result'].get('value'))+' title='+str(s.send('Runtime.evaluate',{'expression':'document.title'},sid=sid).get('result',{}).get('value'))
    def pids(s):
        p=ps(); out=[s.p.pid]
        for k in out:
            out+= [c for c,v in p.items() if v[0]==k and c not in out]
        return out
    def stop(s): s.p.terminate(); s.p.wait(10); os.close(s.w); os.close(s.r); shutil.rmtree(s.d,ignore_errors=True)
LIB=ctypes.CDLL(None)
def rusage(p): # independent kernel counter: (resident, phys_footprint) MB from proc_pid_rusage
    b=ctypes.create_string_buffer(512)
    return tuple(x/1048576 for x in struct.unpack_from('<2Q',b.raw,64)) if LIB.proc_pid_rusage(p,0,b)==0 else (0,0)
class CRdpr2(CR): flags=['--force-device-scale-factor=2']
def foot(pids):
    o=subprocess.run(['footprint','-f','bytes',*map(str,pids)],capture_output=True,text=True).stdout; res={}; cur=None
    for l in o.splitlines():
        m=re.match(r'^(.+?) \[(\d+)\]: .*Footprint: (\d+) B',l)
        if m: res[int(m[2])]=(m[1],int(m[3])/1048576)
    return res
def run(cls,url,n):
    before=wk(ps()); b=[cls(url) for _ in range(n)]
    extra=[]
    try:
        for x in b: x.ready()
        time.sleep(SETTLE); pids=[p for x in b for p in x.pids()]
        extra=sorted((wk(ps())-before)-set(pids)) if issubclass(cls,WK) else []
        f=foot(pids+extra); miss=[p for p in pids+extra if p not in f]; ru=[rusage(p) for p in pids+extra]
        kinds={}
        for p,(name,mb) in f.items():
            k=name.replace('com.apple.WebKit.','').replace('chrome-headless-shell','cr'); k+='(extra)' if p in extra else ''
            kinds.setdefault(k,[]).append(round(mb,1))
        d=dict(total=round(sum(v[1] for v in f.values()),1),t=[round(x.dt,2) for x in b],procs=len(f),rusage_total=round(sum(x[1] for x in ru),1),rss_total=round(sum(x[0] for x in ru)),extra=extra,kinds=kinds,missing=miss,line=b[0].line[-70:])
        return d
    finally:
        for x in b:
            try: x.stop()
            except Exception as e: print('stop',e)
        time.sleep(1.5)
        if issubclass(cls,WK) and extra: d['extra_outlived_host']=[p for p in extra if p in ps()]
if __name__=='__main__':
    pages=sys.argv[1].split(','); reps={1:int(sys.argv[2]),5:int(sys.argv[3])}
    for pg in pages:
        for n in (1,5):
            for r in range(reps[n]):
                for c in [globals()[k] for k in (sys.argv[4] if len(sys.argv)>4 else 'WK,CR').split(',')]:
                    d=run(c,PAGES[pg],n); print(json.dumps(dict(page=pg,browser=c.__name__,n=n,rep=r,load=round(os.getloadavg()[0]),**d)),flush=True)
