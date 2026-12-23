/// Runs in the private "wisp" world at document start in every frame. The page cannot see or call it.
let helperJS = #"""
(() => {
  if (window.__wisp) return __wisp.listen();  // document.open() removed every listener
  const token = Array.from(crypto.getRandomValues(new Uint32Array(3)), n => n.toString(36)).join('');
  // Frame indexes can be read across origins, so the path works for any nesting.
  const where = () => {
    const path = [];
    for (let w = window; w !== w.parent; w = w.parent) {
      let k = -1;
      for (let i = 0; i < w.parent.length; i++) if (w.parent[i] === w) { k = i; break; }
      path.unshift(k);
    }
    return path;
  };
  const post = persisted => webkit.messageHandlers.wisp.postMessage({token, path: where(), persisted});
  post(false);
  // Hands the token to identityJS. Either script may run first, but both run before any page code.
  const tell = () => dispatchEvent(new StorageEvent('wisp-token', {key: token, cancelable: true}));
  if (tell()) addEventListener('wisp-ask', tell, {once: true});

  // A page can shadow a form's or the document's members with named elements (<input name=getAttribute>),
  // so DOM members are always looked up on the prototype.
  const G = (o, k) => Reflect.get(Object.getPrototypeOf(o), k, o);
  const M = (o, k, ...a) => Reflect.apply(G(o, k), o, a);

  const refs = new Map(), ids = new WeakMap(), passwords = new WeakSet(), watched = new WeakSet();
  let next = 1;
  const note = list => { for (const m of list) if ((m.oldValue || '').toLowerCase() === 'password') passwords.add(m.target); };
  const observer = new MutationObserver(note);
  const watch = root => {
    if (watched.has(root)) return;
    watched.add(root);
    observer.observe(root, {subtree: true, attributes: true, attributeFilter: ['type'], attributeOldValue: true});
    for (const e of M(root, 'querySelectorAll', 'input[type=password i]')) passwords.add(e);
  };
  watch(document);
  const entered = e => { const t = e.composedPath()[0]; if (t && G(t, 'type') === 'password') passwords.add(t); };
  let chooser;  // the last file input clicked since the upload step's check, and that click
  const clicked = e => { const el = e.composedPath()[0]; if (isFile(el)) chooser = {el, e}; };
  // What the real pointer last hit in this document, and where. Leaving sends only a mouseout.
  let pointer = null;
  const moved = e => { if (e.isTrusted) pointer = e.type === 'mouseout' ? null : {path: e.composedPath(), x: e.clientX, y: e.clientY}; };
  // While a press step is meant for another document, keys that arrive here are stopped.
  let hushed = 0, stopped = false, heard = '';
  const keyed = e => {
    if (!e.isTrusted) return;
    if (performance.now() >= hushed) { heard = e.type === 'keyup' ? 'keyup' : 'keydown'; return; }
    if (e.type !== 'keyup') stopped = true;
    e.preventDefault();
    e.stopImmediatePropagation();
  };
  // The page can forge or flood the console event, so the limits are here: the last 200 lines of at most 1000
  // characters, in at most 41 messages per half second.
  let lines = [], dropped = 0, quick = 40, timer = 0;
  const spill = () => {
    if (lines.length || dropped) webkit.messageHandlers.wisp.postMessage({lines, dropped});
    lines = []; dropped = 0;
  };
  const logged = e => {
    if (!['debug','log','info','warn','error'].includes(e.key)) return;
    lines.push([e.key, String(e.newValue).slice(0, 1000)]);
    if (lines.length > 200) { lines.shift(); dropped++; }
    if (quick > 0) { quick--; spill(); }
    timer = timer || setTimeout(() => { timer = 0; quick = 40; spill(); }, 500);
  };
  const listen = () => {
    addEventListener('focusin', entered, true);
    addEventListener('click', clicked, true);
    for (const n of ['mouseover','mousemove','mouseout']) addEventListener(n, moved, true);
    for (const n of ['keydown','keypress','keyup']) addEventListener(n, keyed, true);
    addEventListener('wisp-console', logged, true);
    addEventListener('pagehide', left, true);
    if (window === window.parent) addEventListener('pageshow', shown);
  };
  const left = e => { if (e.isTrusted) { hushed = 0; spill(); } };
  const shown = e => { if (e.persisted) post(true); };
  listen();
  const shadowOf = e => { const r = G(e, 'shadowRoot'); if (r) watch(r); return r; };

  const ARIA = ['link','button','textbox','checkbox','radio','slider','tab','menuitem','option','switch','combobox','treeitem'];
  const DIRECT = ['date','time','datetime-local','month','week','color','range'];
  const SKIP = ['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','HEAD','META','LINK','TITLE'];
  // Only the outline's own text buffer, which is limited where it is filled, may be longer.
  const clean = (s, n = 20000) => String(s ?? '').slice(0, n).replace(/[\u061c\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u{e0000}-\u{e007f}]/gu, '')
    .replace(/[\s\u0085]+/g, ' ').replace(/[\u0000-\u001f\u007f-\u009f]/g, '').trim();
  const cap = (s, n) => s.length > n ? s.slice(0, n) + '…' : s;
  const q = (s, n) => '"' + cap(clean(s), n).replace(/"/g, "'") + '"';
  const style = el => getComputedStyle(el);
  const parentOf = el => G(el, 'assignedSlot') || G(el, 'parentElement') || (G(el, 'parentNode') && G(G(el, 'parentNode'), 'host')) || null;
  const visible = el => {
    const r = M(el, 'getBoundingClientRect');
    return M(el, 'getClientRects').length > 0 && (r.width > 0 || r.height > 0) && style(el).visibility === 'visible';
  };
  const attr = (el, k) => M(el, 'getAttribute', k);
  const SECRET = /passw|passcode|card.?(number|no\b)|cc.?num|cvv|cvc|csc|security.?code|\botp\b|one.?time|verification.?code/i;
  const NOT_TEXT = ['button','submit','reset','image','checkbox','radio','file','hidden','range','color'];
  const textField = el => G(el, 'tagName') === 'TEXTAREA' || G(el, 'isContentEditable') || (G(el, 'tagName') === 'INPUT' && !NOT_TEXT.includes(G(el, 'type')));
  const labelledBy = el => (attr(el, 'aria-labelledby') || '').split(/\s+/).map(i => {
    const e = i && M(M(el, 'getRootNode'), 'getElementById', i);
    return e && G(e, 'tagName') !== 'TEXTAREA' ? G(e, 'textContent') : '';
  }).join(' ');
  const labels = el => Array.from(G(el, 'labels') || [], l => textOf(l)).join(' ');
  const masked = el => {
    note(observer.takeRecords());
    if (G(el, 'type') === 'password') passwords.add(el);
    if (passwords.has(el) || /password|cc-number|cc-csc|one-time-code/i.test(attr(el, 'autocomplete') || '')) return true;
    if (!['', 'none'].includes(style(el).getPropertyValue('-webkit-text-security'))) return true;
    return textField(el) && [attr(el, 'name'), attr(el, 'id'), attr(el, 'autocomplete'), attr(el, 'placeholder'),
      attr(el, 'aria-label'), labels(el), labelledBy(el)].some(s => s && SECRET.test(s));
  };
  const isFile = el => G(el, 'tagName') === 'INPUT' && G(el, 'type') === 'file';
  const editHost = el => G(el, 'isContentEditable') && !(G(el, 'parentElement') && G(G(el, 'parentElement'), 'isContentEditable'));
  const disabled = el => M(el, 'matches', ':disabled') || attr(el, 'aria-disabled') === 'true';

  function role(el, inside) {
    const tag = G(el, 'tagName'), type = G(el, 'type'), a = (attr(el, 'role') || '').toLowerCase();
    if (tag === 'INPUT' && type === 'hidden') return null;
    if (isFile(el)) return 'file';
    if (tag === 'INPUT' && type === 'password') return 'password';
    if (ARIA.includes(a)) return a;
    if (tag === 'A' && M(el, 'hasAttribute', 'href')) return 'link';
    if (tag === 'BUTTON' || tag === 'SUMMARY') return 'button';
    if (tag === 'SELECT') return 'select';
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'INPUT') {
      if (['button','submit','reset','image'].includes(type)) return 'button';
      if (type === 'checkbox' || type === 'radio') return type;
      if (type === 'range') return 'slider';
      return DIRECT.includes(type) ? 'input-' + type : 'textbox';
    }
    if (editHost(el)) return 'textbox';
    if (inside || el === G(document, 'body') || el === G(document, 'documentElement')) return null;
    if (tag === 'LABEL' && G(el, 'control') && visible(G(el, 'control'))) return null;
    if (M(el, 'hasAttribute', 'onclick') || (M(el, 'hasAttribute', 'tabindex') && G(el, 'tabIndex') >= 0)) return 'clickable';
    const p = parentOf(el);
    return style(el).cursor === 'pointer' && !(p && style(p).cursor === 'pointer') ? 'clickable' : null;
  }

  function textOf(node, alts) {
    let out = '';
    for (const c of G(shadowOf(node) || node, 'childNodes')) {
      const type = G(c, 'nodeType');
      if (type === 3) out += c.data.slice(0, 20000);
      else if (type === 1 && !SKIP.includes(G(c, 'tagName')) && !['SELECT','TEXTAREA','INPUT'].includes(G(c, 'tagName'))) {
        const d = style(c).display;
        if (d === 'none') continue;
        const t = G(c, 'tagName') === 'IMG' ? (alts ? c.alt : '') : textOf(c, alts);
        out += d.startsWith('inline') ? t : ' ' + t + ' ';
      }
      if (out.length > 1000) break;
    }
    return out;
  }
  function nameOf(el, r) {
    const tries = [
      () => labelledBy(el),
      () => attr(el, 'aria-label'),
      () => labels(el),
      // A button that was once a password field still holds the password as its value.
      () => G(el, 'tagName') === 'INPUT' && ['button','submit','reset'].includes(G(el, 'type')) && !masked(el) ? G(el, 'value') : '',
      () => ['textbox','password','select','file','slider','combobox'].includes(r) || r.startsWith('input-') ? '' : textOf(el),
      () => G(el, 'alt') || Array.from(M(el, 'querySelectorAll', 'img[alt]'), i => i.alt).join(' '),
      () => attr(el, 'placeholder'),
      () => attr(el, 'title'),
      () => attr(el, 'name')];
    for (const f of tries) { const s = clean(f()); if (s) return s; }
    return '';
  }
  const refFor = el => {
    let n = ids.get(el);
    if (!n) { n = next++; ids.set(el, n); refs.set(n, new WeakRef(el)); }
    return n;
  };
  const holds = el => {
    if (!M(document, 'hasFocus')) return false;  // activeElement stays set when another frame takes the focus
    if (inFrame()) return false;
    for (let a = deepActive(); a; a = parentOf(a)) if (a === el) return true;
    return false;
  };
  // A document with a focused child frame also says that it has the focus.
  const inFrame = () => !!deepActive() && isFrame(deepActive());
  const here = () => M(document, 'hasFocus') && !inFrame();
  const focus = el => ({yes: holds(el), here: here()});
  const deepActive = () => {
    let a = G(document, 'activeElement');
    while (a && shadowOf(a) && shadowOf(a).activeElement) a = shadowOf(a).activeElement;
    return a;
  };
  const optionLabel = o => clean(o.label || o.text);

  function describe(el, r, doc, shown) {
    let s = '[' + doc + '.' + refFor(el) + '] ' + r + ' ' + q(nameOf(el, r), 300);
    const tag = G(el, 'tagName'), type = G(el, 'type');
    const field = tag === 'TEXTAREA' || tag === 'SELECT' || editHost(el) ||
      (tag === 'INPUT' && !['checkbox','radio','file','button','submit','reset','image'].includes(type));
    if (field) {
      const v = tag === 'SELECT' ? Array.from(el.selectedOptions, optionLabel).join(', ') : editHost(el) && tag !== 'INPUT' ? G(el, 'innerText') : G(el, 'value');
      if (masked(el)) s += v ? ' (filled)' : ' (empty)';
      else if (clean(v) || tag === 'SELECT') s += ' = ' + q(v, 200);
    }
    if (r === 'file') s += el.files.length ? ' = ' + q(Array.from(el.files, f => f.name).join(', '), 200) : ' (no file)';
    if (['checkbox','radio','switch'].includes(r)) s += (tag === 'INPUT' ? el.checked : attr(el, 'aria-checked') === 'true') ? ' checked' : ' unchecked';
    if (tag === 'SELECT') {
      const all = Array.from(el.options);
      s += ' options: ' + all.slice(0, 20).map(o => q(optionLabel(o), 200)).join(', ') + (all.length > 20 ? ' +' + (all.length - 20) + ' more' : '');
    }
    if (tag === 'A' && el.href) s += ' -> ' + cap(clean(el.origin === location.origin ? el.pathname + el.search + el.hash : el.href), 200);
    if (disabled(el)) s += ' disabled';
    if (G(el, 'readOnly')) s += ' readonly';
    if (G(el, 'required')) s += ' required';
    const x = attr(el, 'aria-expanded');
    if (x === 'true' || x === 'false') s += x === 'true' ? ' expanded' : ' collapsed';
    if (attr(el, 'aria-selected') === 'true') s += ' selected';
    if (deepActive() === el) s += ' focused';
    if (!shown) s += ' hidden';
    return s;
  }

  // room: how many characters of outline may still be sent to Wisp.
  function outline(doc, room) {
    const items = [];
    let buf = '', prefix = '', count = 0, full = false, raw = room * 4;
    const put = s => {
      if (room < 0) return;
      items.push(s);
      room -= s.length + 1;
      if (room < 0) { full = true; items.push('(truncated: page too large)'); }
    };
    const flush = () => {
      let t = clean(buf, Infinity).replace(/^(\| ?)+|( ?\|)+$/g, '').trim();
      buf = '';
      if (!t) return;
      t = prefix + t; prefix = '';
      for (let i = 0; i < t.length && room >= 0; i += 1000) {
        const part = t.slice(i, i + 1000);
        // Page text must not pass for a ref or a frame marker.
        put(part.startsWith('[') || part.startsWith('---') ? '\\' + part : part);
      }
    };
    const line = s => { flush(); put(s); };
    const stop = () => { full = true; line('(truncated: page too large)'); };
    // gone: inside a display:none subtree, where only file inputs still count.
    function walk(node, inside, gone) {
      if (full) return;
      const kind = G(node, 'nodeType');
      if (kind === 3) {
        if (!gone && !inside && node.parentNode) {
          const p = node.parentElement || G(node.parentNode, 'host');
          if (!p || style(p).visibility === 'visible') {
            buf += node.data.slice(0, raw);
            raw -= node.data.length;
            if (raw < 0) stop();
          }
        }
        return;
      }
      if (kind !== 1 || SKIP.includes(G(node, 'tagName'))) return;
      if (++count > 20000) return stop();
      const st = style(node), tag = G(node, 'tagName');
      if (isFile(node)) { line(describe(node, 'file', doc, !gone && visible(node))); return; }
      gone = gone || st.display === 'none' || st.contentVisibility === 'hidden';
      const root = shadowOf(node);
      let kids = G(root || node, 'childNodes');
      if (tag === 'SLOT' && node.assignedNodes().length) kids = node.assignedNodes();
      if (tag === 'DETAILS' && !node.open) kids = Array.from(node.children).filter(c => G(c, 'tagName') === 'SUMMARY');
      const each = i => { for (const c of kids) walk(c, i, gone); };
      if (gone) return each(inside);
      if (tag === 'IFRAME' || tag === 'FRAME') {
        if (visible(node)) for (let k = 0; k < window.length; k++) if (window[k] === node.contentWindow) { flush(); items.push({frame: k}); break; }
        return;
      }
      if (tag === 'BR') return flush();
      const r = role(node, inside);
      if (r && visible(node)) {
        line(describe(node, r, doc, true));
        const nests = ['clickable','treeitem','combobox','tab','menuitem','option','switch'].includes(r) &&
          M(node, 'querySelector', 'a[href],button,input,select,textarea,[role]');
        if (nests) { each(true); flush(); }
        return;
      }
      // An unlisted textarea's text is its value, which may be a secret.
      if (tag === 'TEXTAREA') return;
      if (tag === 'IMG') { if (!inside && st.visibility === 'visible' && clean(node.alt)) line('img ' + q(node.alt, 300)); return; }
      const d = st.display, block = !d.startsWith('inline') && d !== 'contents' && d !== 'table-cell';
      if (d === 'table-cell' && G(node, 'previousElementSibling')) buf += ' | ';
      if (block) { flush(); prefix = /^H[1-6]$/.test(tag) ? '#'.repeat(+tag[1]) + ' ' : tag === 'LI' ? '- ' : ''; }
      each(inside);
      if (block) { flush(); prefix = ''; }
    }
    const top = G(document, 'documentElement');
    if (top) walk(top, false, false);
    flush();
    return {url: cap(location.href, 2000), items};
  }

  const tagName = e => e ? G(e, 'tagName').slice(0, 200).toLowerCase() : 'nothing';
  const deepHit = (x, y) => {
    let e = M(document, 'elementFromPoint', x, y);
    while (e && shadowOf(e)) {
      const i = shadowOf(e).elementFromPoint(x, y);
      if (!i || i === e) break;
      e = i;
    }
    return e;
  };
  const isFrame = e => ['IFRAME','FRAME','OBJECT','EMBED'].includes(G(e, 'tagName'));
  const within = (el, hit) => {
    const all = Array.from(G(el, 'labels') || []);
    for (let e = hit; e; e = parentOf(e)) if (e === el || all.includes(e)) return true;
    return false;
  };
  // Every ref call checks the token: a WKFrameInfo names a frame, not a document.
  const get = (t, n) => {
    const el = t === token && refs.get(n) && refs.get(n).deref();
    return el && G(el, 'isConnected') ? el : null;
  };
  const stale = {error: 'stale'};

  // under: the pointer has been sent to its place, and the press may follow only if it is on the element.
  function prep(t, n, op, scroll, under) {
    const el = get(t, n);
    if (!el) return stale;
    const tag = G(el, 'tagName'), type = tag === 'INPUT' ? G(el, 'type') : '';
    masked(el);
    if (op === 'upload') chooser = null;
    if (['click','type','upload','download'].includes(op) && tag === 'SELECT') return {error: 'select'};
    if (['click','type','download'].includes(op) && type === 'file') return {error: 'file'};
    const direct = op === 'type' && DIRECT.includes(type);
    if (op === 'type' && (G(el, 'readOnly') || !(tag === 'TEXTAREA' || G(el, 'isContentEditable') ||
        (tag === 'INPUT' && !['button','submit','reset','image','checkbox','radio','hidden'].includes(type))))) return {error: 'noteditable'};
    if (op === 'select' && tag !== 'SELECT') return {error: 'notselect'};
    if (!['hover','scroll','over'].includes(op) && disabled(el)) return {error: 'disabled'};
    if (!visible(el)) return op === 'upload' && type === 'file' ? {hiddenFile: true} : {error: 'invisible'};
    const out = {direct, checkable: ['checkbox','radio'].includes(type) || ['checkbox','radio','switch'].includes(attr(el, 'role'))};
    let r = M(el, 'getBoundingClientRect');
    const outside = () => { const x = r.x + r.width / 2, y = r.y + r.height / 2; return x < 0 || y < 0 || x >= innerWidth || y >= innerHeight; };
    if (scroll && (outside() || (op === 'scroll'))) { M(el, 'scrollIntoView', {block: 'center', inline: 'center', behavior: 'instant'}); r = M(el, 'getBoundingClientRect'); }
    const l = Math.max(r.left, 0), tp = Math.max(r.top, 0);
    const w = Math.min(r.right, innerWidth) - l, h = Math.min(r.bottom, innerHeight) - tp;
    if (w <= 0 || h <= 0) return {error: 'invisible'};
    out.x = l + w / 2; out.y = tp + h / 2;
    if (direct || ['press','select','scroll','over'].includes(op)) return out;
    const over = pointer && pointer.path[0];
    if (!(over && over !== window && over !== document && isFrame(over) && within(el, over))) {
      // Moving on inside a child frame tells this document nothing, so only then does an older event count.
      if (!under) pointer = null;
      else {
        if (!pointer || ![el, ...(G(el, 'labels') || [])].some(e => pointer.path.includes(e))) return {error: 'covered', by: tagName(over instanceof Element ? over : null)};
        const hit = deepHit(pointer.x, pointer.y);
        return hit && within(el, hit) ? {...out, x: pointer.x, y: pointer.y} : {error: 'covered', by: tagName(hit)};
      }
    }
    let blocker = null;
    for (const [fx, fy] of [[.5,.5],[.17,.17],[.5,.17],[.83,.17],[.17,.5],[.83,.5],[.17,.83],[.5,.83],[.83,.83]]) {
      const x = l + w * fx, y = tp + h * fy, hit = deepHit(x, y);
      if (hit && within(el, hit)) { out.x = x; out.y = y; return out; }
      blocker = blocker || hit;
    }
    return {error: 'covered', by: tagName(blocker)};
  }

  const frames = () => Array.from(M(document, 'querySelectorAll', 'iframe,frame'));
  const inset = e => { const r = e.getBoundingClientRect(), s = style(e); return {r, kx: r.width / e.offsetWidth, ky: r.height / e.offsetHeight,
    left: e.clientLeft + parseFloat(s.paddingLeft), top: e.clientTop + parseFloat(s.paddingTop)}; };

  // Maps a point in child frame k into this document.
  function mapFrame(t, k, x, y, scroll) {
    if (t !== token) return stale;
    const e = frames().find(f => f.contentWindow === window[k]);
    if (!e) return stale;
    if (scroll) e.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
    const map = () => { const i = inset(e); return [i.r.x + (i.left + x) * i.kx, i.r.y + (i.top + y) * i.ky, Math.max(i.kx, i.ky)]; };
    let [X, Y, k1] = map();
    if (scroll && (X < 0 || Y < 0 || X >= innerWidth || Y >= innerHeight)) {
      scrollBy({left: X - innerWidth / 2, top: Y - innerHeight / 2, behavior: 'instant'});
      [X, Y, k1] = map();
    }
    const hit = deepHit(X, Y);
    return hit === e ? {x: X, y: Y, k: k1} : {error: 'covered', by: tagName(hit)};
  }

  // What a click at (x, y) would reach: a select, or a child frame and the point inside it.
  function at(t, x, y) {
    if (t !== token) return stale;
    const e = deepHit(x, y);
    if (!e) return {};
    if (G(e, 'tagName') === 'SELECT') return {select: true};
    for (let k = 0; k < window.length; k++) {
      if (e.contentWindow && window[k] === e.contentWindow) { const i = inset(e); return {frame: k, x: (x - i.r.x) / i.kx - i.left, y: (y - i.r.y) / i.ky - i.top}; }
    }
    return {};
  }

  const fire = (el, ...names) => { for (const n of names) el.dispatchEvent(new Event(n, {bubbles: true, composed: true})); };
  const setNative = (el, proto, v) => Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, v);
  const value = el => G(el, G(el, 'tagName') === 'INPUT' || G(el, 'tagName') === 'TEXTAREA' ? 'value' : 'innerText');

  function roots(node, out) {
    for (const e of M(node, 'querySelectorAll', '*')) { const r = shadowOf(e); if (r) { out.push(r); roots(r, out); } }
    return out;
  }

  window.__wisp = {
    token, listen,
    where: t => t === token ? where() : null,
    at,
    title: () => String(G(document, 'title') ?? '').slice(0, 1200),
    outline: (t, doc, room) => t === token ? outline(doc, room) : stale,
    spill: t => { if (t === token) spill(); },
    prep, mapFrame,
    focus: (t, n) => {
      const el = get(t, n);
      if (!el) return stale;
      M(el, 'focus');
      // An element that cannot take the focus leaves it in another frame.
      if (!M(document, 'hasFocus') || inFrame()) window.focus();
      return focus(el);
    },
    focused: (t, n) => { const el = get(t, n); return el ? focus(el) : stale; },
    // Stops keys here until lift(), unless this is the document they are meant for. The limit is for a Wisp that dies.
    hush: own => {
      listen();
      hushed = own === token ? 0 : performance.now() + 60000;
      heard = '';
      return token;
    },
    // Says whether a key was stopped.
    lift: () => { const was = stopped; hushed = 0; stopped = false; return was; },
    heard: t => t === token ? {last: heard, here: here()} : null,
    // Answers at once, and then keeps the page busy: none of its code runs before the key that is sent meanwhile.
    hold: (answer, ms) => {
      webkit.messageHandlers.wisp.postMessage({token, answer});
      const end = performance.now() + ms;
      while (performance.now() < end);
    },
    choose: (t, n, append) => {
      const el = get(t, n);
      if (!el) return stale;
      if (!holds(el)) return focus(el);
      if (!append) M(document, 'execCommand', 'selectAll');
      else if (G(el, 'isContentEditable')) {
        const r = M(document, 'createRange'); r.selectNodeContents(el); r.collapse(false);
        const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      } else {
        try { M(el, 'setSelectionRange', value(el).length, value(el).length); }
        catch { getSelection().modify('move', 'forward', 'documentboundary'); }  // email and number fields
      }
      return focus(el);
    },
    // The check and the edit share one turn, and the edit works on this document's own selection.
    insert: (t, n, text) => {
      const el = get(t, n);
      if (!el) return stale;
      const f = focus(el);
      if (f.yes && window.TextEvent) {  // WebKit's own first step for typed text; editors listen for it, and its default action inserts
        const e = M(document, 'createEvent', 'TextEvent');
        e.initTextEvent('textInput', true, true, window, text);
        M(deepActive(), 'dispatchEvent', e);
      } else if (f.yes) M(document, 'execCommand', 'insertText', false, text);
      return f;
    },
    read: (t, n) => { const el = get(t, n); return el ? {masked: masked(el), value: cap(value(el), 200)} : stale; },
    setValue: (t, n, text) => {
      const el = get(t, n);
      if (!el) return stale;
      setNative(el, HTMLInputElement, text);
      fire(el, 'input', 'change');
      const same = el.value === text || (el.type === 'color' && el.value === text.toLowerCase()) || (el.type === 'range' && +el.value === +text);
      return text === '' || same ? {masked: masked(el), value: cap(el.value, 200)} : {error: 'rejected'};
    },
    select: (t, n, v) => {
      const el = get(t, n);
      if (!el) return stale;
      const all = Array.from(el.options);
      const o = all.find(o => o.value === v) || all.find(o => optionLabel(o) === v.trim());
      if (!o) return {error: 'nooption'};
      if (el.multiple) for (const x of all) x.selected = x === o; else setNative(el, HTMLSelectElement, o.value);
      if (!o.selected) o.selected = true;
      fire(el, 'input', 'change');
      return {label: cap(optionLabel(o), 200)};
    },
    checked: (t, n) => { const el = get(t, n); return el ? {on: G(el, 'tagName') === 'INPUT' ? el.checked : attr(el, 'aria-checked') === 'true'} : stale; },
    click: (t, n) => { const el = get(t, n); if (!el) return stale; M(el, 'click'); return {}; },
    asked: t => !!(t === token && chooser && !chooser.e.defaultPrevented && isFile(chooser.el)),
    // Asks again for a chooser that WebKit dropped, without a second click event. Any other input type would open a real menu.
    reopen: t => { if (__wisp.asked(t)) M(chooser.el, 'showPicker'); },
    link: (t, n) => {
      const el = get(t, n);
      if (!el) return stale;
      if (disabled(el)) return {error: 'disabled'};
      const a = M(el, 'closest', 'a[href],area[href]');
      return {href: a ? a.href : ''};
    },
    onSelect: () => ({yes: M(document, 'hasFocus') && !!deepActive() && G(deepActive(), 'tagName') === 'SELECT'}),
    isSelect: (t, n) => { const el = get(t, n); return el ? {yes: G(el, 'tagName') === 'SELECT'} : stale; },
    hasText: needle => {
      const norm = s => (s || '').replace(/\s+/g, ' ').toLowerCase();
      const body = G(document, 'body');
      const parts = [body ? G(body, 'innerText') : ''];
      for (const r of roots(document, [])) for (const c of r.children) if (G(c, 'tagName') !== 'STYLE' && G(c, 'tagName') !== 'SCRIPT') parts.push(G(c, 'innerText'));
      return norm(parts.join(' ')).includes(norm(needle));
    },
    has: selector => {
      try { M(document, 'createDocumentFragment').querySelector(selector); } catch { return {error: 'selector'}; }
      return {yes: [document, ...roots(document, [])].some(r => M(r, 'querySelector', selector))};
    }
  };
})();
"""#

/// Page world, every frame: lets a js call ask, in the same turn as it runs, whether this is the document it was meant for.
/// The page cannot replace the function or change its answer, and knowing one document's token does not help another.
let identityJS = #"""
(() => {
  if (window.__wispIs) return;
  let mine;
  addEventListener('wisp-token', e => { mine = e.key; e.preventDefault(); }, {once: true});
  dispatchEvent(new Event('wisp-ask'));
  Object.defineProperty(window, '__wispIs', {value: token => token === mine});
})();
"""#

/// Runs in the page's own world so it can wrap the page's console. It only fires an event; helperJS does the rest.
let consoleJS = #"""
(() => {
  const fire = dispatchEvent.bind(window), Event = StorageEvent;
  const str = v => {
    try {
      if (v instanceof Error) return v.name + ': ' + v.message;
      return typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v);
    } catch { return '[unprintable]'; }
  };
  const send = (level, text) => { try { fire(new Event('wisp-console', {key: level, newValue: text.slice(0, 1000)})); } catch {} };
  for (const level of ['debug','log','info','warn','error']) {
    const real = console[level];
    console[level] = function (...a) { send(level, a.map(str).join(' ')); return real.apply(this, a); };
  }
  addEventListener('error', e => send('error', 'Uncaught ' + str(e.error || e.message)));
  addEventListener('unhandledrejection', e => send('error', 'Unhandled rejection: ' + str(e.reason)));
})();
"""#

/// Page world, every frame: a page must not be able to raise the system Paste menu or read the clipboard.
let clipboardJS = #"""
(() => {
  if (window.Clipboard) { delete Clipboard.prototype.read; delete Clipboard.prototype.readText; }
  const exec = Document.prototype.execCommand, apply = Reflect.apply, text = String;
  const lower = Function.prototype.call.bind(String.prototype.toLowerCase);
  const starts = Function.prototype.call.bind(String.prototype.startsWith);
  // No spread or rest here: they would run the page's own Array iterator.
  Object.defineProperty(Document.prototype, 'execCommand', {value: function execCommand(command, ui, value) {
    const name = text(command);  // converted once, so an object cannot answer differently the second time
    return starts(lower(name), 'paste') ? false : apply(exec, this, [name, ui, value]);
  }});
})();
"""#
