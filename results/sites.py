"""10 public sites: open, read, type or click, read again, screenshot. python3 results/sites.py"""
import base64,re,sys,time,pathlib
from concurrent.futures import ThreadPoolExecutor
H=pathlib.Path(__file__).resolve().parent; sys.path.insert(0,str(H.parent/"tests"))
from wisp import Wisp
# name, url, query for the first text box (or None), link text to click (or None), text expected afterwards
S=[("wikipedia","https://en.wikipedia.org/wiki/Main_Page","WebKit",None,"browser engine"),
("hackernews","https://news.ycombinator.com/",None,"past","url:/front"),
("todomvc-react","https://todomvc.com/examples/react/dist/","buy milk",None,"buy milk"),
("mdn","https://developer.mozilla.org/en-US/docs/Web/HTML",None,"CSS","url:/CSS"),
("github","https://github.com/WebKit/WebKit",None,"Pull requests","url:/pulls"),
("python-docs","https://docs.python.org/3/","asyncio",None,"asyncio"),
("npr","https://www.npr.org/",None,"Politics","url:/politics"),
("arxiv","https://arxiv.org/search/","attention is all you need",None,"results for"),
("excalidraw","https://excalidraw.com/",None,None,"Excalidraw"),
("duckduckgo","https://duckduckgo.com/","webkit engine",None,"webkit")]
def one(w,s):
    n,u,q,l,want=s; t=time.time(); o=dict(site=n)
    try:
        r=w.call("open",url=u); o["status"]=r.head.split("url=")[0]
        if r.is_error: o["fail"]=r.head; return o
        tab=r.tab; r=w.call("read",tab=tab,max_chars=50000); o["read"]=r.head.split()[-1]; refs=re.findall(r'^\[(\d+\.\d+)\] (\w+) "([^"]*)"',r.block,re.M); o["refs"]=len(refs)
        step=None
        if q:
            b=[x for x in refs if x[1] in("textbox","combobox") and x[2]]; step=[{"do":"type","ref":b[0][0],"text":q},{"do":"press","key":"Enter"}] if b else None
        elif l:
            b=[x for x in refs if x[1]=="link" and x[2].strip()==l] or [x for x in refs if x[1]=="link" and l in x[2]]; step=[{"do":"click","ref":b[0][0]}] if b else None
        if (q or l) and not step: o["fail"]="target not found"
        if step:
            a=w.call("act",tab=tab,steps=step); o["act"]=a.head[:150]
            if a.is_error and "covered by another element (iframe)" in a.head:  # consent box: decline it, then retry
                r=w.call("read",tab=tab,max_chars=50000); o["consent"]=[x for x in re.findall(r'^\[(\d+\.\d+)\] button "([^"]*)"',r.block,re.M) if re.search("reject|decline|do not|refuse|opt.?out",x[1],re.I)]
                if o["consent"]:
                    o["declined"]=w.call("act",tab=tab,steps=[{"do":"click","ref":o["consent"][0][0]}]).head[:60]; w.call("wait",tab=tab,ms=1500)
                    a=w.call("act",tab=tab,steps=step); o["act"]=a.head[:150]
                else: o["buttons"]=re.findall(r'^\[\d+\.\d+\] button "([^"]*)"',r.block[r.block.find("--- frame"):],re.M)[:12]
            if a.is_error: o["fail"]=a.head
        x=w.call("wait",tab=tab,timeout=15,**({"url":want[4:]} if want.startswith("url:") else {"text":want}))
        if x.is_error: o["fail"]=o.get("fail") or x.head
        o["url"]=x.head[-90:]
        p=w.call("screenshot",tab=tab)
        if p.image: (H/"shots"/(n+".png")).write_bytes(base64.b64decode(p.image["data"]))
        else: o["fail"]=p.head
    except Exception as e: o["fail"]=repr(e)[:200]
    o["s"]=round(time.time()-t,1); return o
w=Wisp()
try:
    with ThreadPoolExecutor(5) as e:
        for o in e.map(lambda s:one(w,s),S): print("FAIL" if "fail" in o else "ok  ",o,flush=True)
finally: w.close()
