"""Memory of the finished Wisp against full Chromium (Playwright's build, new headless mode). Run alone: overlap spoils it."""
import glob,json,os,sys,time,threading,statistics as st
from http.server import BaseHTTPRequestHandler,HTTPServer
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0]=[R+'/tests',R+'/probe']
import mem
from mem import CR,ps,foot,LIB
from wisp import Wisp
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s): s.send_response(200); s.send_header('Content-Type','text/html'); s.end_headers(); s.wfile.write(b'<title>s</title><h1>Hello</h1><p>static page</p>')
srv=HTTPServer(('127.0.0.1',0),H); threading.Thread(target=srv.serve_forever,daemon=True).start()
PAGES={'static':(f'http://127.0.0.1:{srv.server_port}/',1),'wikipedia':('https://en.wikipedia.org/wiki/WebKit',2),'excalidraw':('https://excalidraw.com/',2)}
mem.CS=glob.glob(os.path.expanduser('~/Library/Caches/ms-playwright/chromium-1255/*/*.app/Contents/MacOS/*'))[0]
resp=LIB.responsibility_get_pid_responsible_for_pid
class Full(CR):
    flags=['--use-mock-keychain','--force-device-scale-factor=1','--headless=new','--password-store=basic']
    def __init__(s,urls): s.urls=urls; super().__init__('')
    def ready(s):
        first=[t for t in s.send('Target.getTargets')['targetInfos'] if t['type']=='page'][0]['targetId']
        for u in s.urls:
            c=s.send('Target.createBrowserContext')['browserContextId']
            t=s.send('Target.createTarget',{'url':'about:blank','browserContextId':c})['targetId']
            sid=s.send('Target.attachToTarget',{'targetId':t,'flatten':True})['sessionId']; s.send('Page.enable',sid=sid)
            s.send('Page.navigate',{'url':u},sid=sid,wait=False); s.msg(lambda m:m.get('method')=='Page.loadEventFired' and m.get('sessionId')==sid)
        s.send('Target.closeTarget',{'targetId':first})
class W:
    def __init__(s,urls): s.urls=urls; s.w=Wisp()
    before=set()
    def ready(s):
        for u in s.urls: assert 'status=200' in s.w.call('open',url=u).head
    def pids(s):  # helpers belong to whichever app launched us, so count the new ones under that app; run() checks the number
        me=s.w.proc.pid
        return [me]+[p for p in mem.wk(ps())-W.before if resp(p)==resp(me)]
    def stop(s): s.w.close()
def run(cls,url,copies,tabs):
    W.before=mem.wk(ps()); b=[cls([url]*tabs) for _ in range(copies)]
    try:
        for x in b: x.ready()
        time.sleep(5); pids=list({p for x in b for p in x.pids()}); f=foot(pids)
        if cls is W: assert len(pids)>=copies*(tabs+3),('missing helpers',len(pids))  # app, network, GPU, one per page
        assert not set(pids)-set(f),'unmeasured process'
        return round(sum(v[1] for v in f.values())),len(f)
    finally:
        for x in b: x.stop()
        time.sleep(1)
ws=[Wisp() for _ in range(5)]
try:
    u=PAGES['static'][0]; ts=[w.call('open',url=u,session='same').tab for w in ws]
    for i,(w,t) in enumerate(zip(ws,ts)): w.call('js',tab=t,code=f"document.cookie='who={i}';localStorage.who={i};return 1")
    got=[w.call('js',tab=t,code="return document.cookie+' '+localStorage.who").block.strip() for w,t in zip(ws,ts)]
    print('5 copies, same session name, each sees:',got,'APART' if got==[f'"who={i} {i}"' for i in range(5)] else 'LEAK',flush=True)
finally:
    for w in ws: w.close()
CFG=[('wisp 1 page',W,1,1),('chromium 1 page',Full,1,1),('wisp 5 tabs',W,1,5),('wisp 5 copies',W,5,1),('chromium 5 pages',Full,1,5),('chromium 5 copies',Full,5,1)]
for page,(url,reps) in PAGES.items():
    out={}
    for r in range(reps):
        for name,cls,c,t in CFG:
            try: out.setdefault(name,[]).append(run(cls,url,c,t))
            except Exception as e: print(page,name,'FAILED',repr(e)[:300],flush=True)
    for name,v in ((n,v) for n,v in out.items() if v): print(f'{page:11}{name:19}{st.mean(x[0] for x in v):6.0f} MB  runs={v}',flush=True)
