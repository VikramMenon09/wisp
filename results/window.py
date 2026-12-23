"""Hand check of the visible sign-in window. A person fills in a practice page; needs someone at the screen."""
import os,sys,time,threading,json
from http.server import BaseHTTPRequestHandler,HTTPServer
R=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0,R+'/tests')
from wisp import Wisp
PAGE='''<!doctype html><meta charset=utf-8><title>Practice sign-in</title><style>body{font:17px system-ui;max-width:620px;margin:40px auto;line-height:1.5}input,select,button{font:inherit;padding:6px}li{margin:14px 0}</style>
<h2>Practice sign-in for Wisp</h2><p>Nothing here is sent anywhere. Use a <b>made-up</b> password.</p><ol>
<li>Name <input id=u> &nbsp;Made-up password <input id=p type=password></li>
<li>Pick a colour. Does the menu open and stay open? <select id=c><option>none<option>Red<option>Blue<option>menu would not stay open</select></li>
<li>Copy this word: <b>banana</b>, then paste it here <input id=v size=10></li>
<li>Does this window's title bar start with <b id=o></b>? <label><input type=radio name=t value=yes> Yes</label> <label><input type=radio name=t value=no> No</label></li></ol>
<p>Then <b>close this window with the red button</b>.</p><script>o.textContent=location.origin</script>'''.encode()
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s): s.send_response(200); s.send_header('Content-Type','text/html'); s.end_headers(); s.wfile.write(PAGE)
srv=HTTPServer(('127.0.0.1',0),H); threading.Thread(target=srv.serve_forever,daemon=True).start()
w=Wisp()
try:
    t=w.call('open',url=f'http://127.0.0.1:{srv.server_port}/').tab
    print('show:',w.call('window',tab=t,show=True).head,flush=True); start=time.time()
    tries={'read':{},'screenshot':{},'js':{'code':'return 1'},'console':{},'wait':{'ms':1},'act':{'steps':[{'do':'press','key':'a'}]},'open':{'url':f'http://127.0.0.1:{srv.server_port}/'},'download':{'url':f'http://127.0.0.1:{srv.server_port}/x'}}
    def refused(): return {k:(lambda r:r.is_error and 'is shown to the user' in r.text)(w.call(k,tab=t,**a)) for k,a in tries.items()}
    a=refused(); r=w.call('tabs',close=t); a['close']=r.is_error and 'is shown to the user' in r.text
    print('refused while shown:',a,flush=True)
    while time.time()-start<240 and any(l.startswith(t+' ') and ' shown' in l for l in w.call('tabs').lines): time.sleep(.5)
    by='timeout' if time.time()-start>=240 else 'person'
    if by=='timeout': w.call('window',tab=t,show=False)
    print(f'closed by {by} after {time.time()-start:.0f}s',flush=True)
    print('answers:',w.call('js',tab=t,code="const q=s=>document.querySelector(s);return {nameTyped:!!q('#u').value,passwordTyped:q('#p').value.length>0,menu:q('#c').value,pasted:q('#v').value.trim()==='banana',titleOk:(q('input[name=t]:checked')||{}).value||'not answered',size:innerWidth+'x'+innerHeight}").block,flush=True)
    body=w.call('read',tab=t).block; line=next((l for l in body.split('\n') if '] password' in l),'?')
    print('password in read:','hidden' if '(filled)' in line and '=' not in line else 'CHECK THIS (empty or not masked)',flush=True)
    print('usable afterwards:',not w.call('screenshot',tab=t).is_error,flush=True)
finally: w.close()
