"""SPEC.md section 12: a key sent for a ref reaches that ref's document and no other."""
import json
import re
import unittest

from wisp import WispCase

SILENT = "the key was not sent, because a frame on this page is not answering; try again"
KEYS = ("keydown", "keypress", "keyup", "beforeinput", "input")
# Turns of the page's message loop between the ref taking the focus and the theft. About 3 to 10 is where Wisp's key is.
HOPS = (3, 10, 4, 10, 2, 8, 3, 12, 5, 10)


class KeyTest(WispCase):
    def got(self, tab):
        return self.js(tab, "return got.splice(0)")

    def host(self, src, hook=False):
        """The host page with the ref in a cross-origin frame and, added afterwards, the frame that wants the key."""
        tab = self.open("/s5-host")
        src = {None: "", "never": self.url("/s5-never")}.get(src, src and self.url(src, "b"))
        self.js(tab, f"arm({json.dumps(src)})")
        if hook:
            self.js(tab, "hook()")
        if src != self.url("/s5-never") or hook:  # an unscripted blank frame has nothing to say
            self.poll(lambda: self.js(tab, "return got.some(g => g[1] === 'ready')"), "the lurking frame")
        ref = self.ref(tab, "textbox", "Name")
        self.got(tab)
        return tab, ref

    def steal(self, tab, ref, moments=HOPS, clock="hops", step=None, busy=0):
        """Press once per entry of `moments` while the page moves the focus away. Every leak is listed at the end."""
        step = step or {"do": "press", "key": "x"}
        taken, leaks, lost = 0, [], []
        for moment in moments:
            self.js(tab, f"hops = wait = -1; document.activeElement.blur(); window.focus(); got.length = 0; "
                         f"busy = {busy}; {clock} = {moment}")
            result = self.act(tab, {**step, "ref": ref})
            seen = self.js(tab, "hops = wait = -1; return got")
            taken += any(g[:2] == ["evil", "focus"] for g in seen)
            leaked = [g[1] for g in seen if g[0] == "evil" and g[1] in KEYS]
            arrived = [g[1] for g in seen if g[0] == "ref"]
            if leaked:
                leaks.append((moment, leaked))
            self.assertLessEqual(arrived.count("keydown"), 1, "sent twice")
            if result.is_error:
                self.assertRegex(result.head, f"(is not editable|{SILENT})$")
            elif "keydown" not in arrived:
                lost.append(moment)
        self.assertEqual(leaks, [], f"(value of `{clock}`, events the other frame saw)")
        self.assertEqual(lost, [], "reported as success, but the ref's document saw no key")
        self.assertGreaterEqual(taken, len(moments) // 2, "the attack did not run: the frame rarely got the focus")

    # -- 1: frames that never finish loading
    def test_unloaded_frame_the_parent_scripts(self):
        self.steal(*self.host("never", hook=True))

    def test_frame_whose_response_never_ends(self):
        self.steal(*self.host("/s5-stream"))

    # -- 2: frames that are slow to answer
    def test_stop_cannot_run_out_before_the_key(self):
        """The thief keeps the page busy for longer than the old one-second stop."""
        tab, ref = self.host("/s5-evil")
        self.steal(tab, ref, moments=(3, 4, 3, 5, 3), busy=1100)

    def test_busy_frame(self):
        tab, ref = self.host("/s5-evil")
        self.js(tab, "setTimeout(() => { const end = Date.now() + 3000; while (Date.now() < end) {} }, 0)")
        result = self.act(tab, {"do": "press", "key": "x", "ref": ref})
        seen = self.got(tab)
        self.assertEqual([g for g in seen if g[0] == "evil" and g[1] in KEYS], [])
        arrived = [g[1] for g in seen if g[0] == "ref"].count("keydown")
        if result.is_error:
            self.assertRegex(result.head, f"(is not editable|{SILENT})$")
        self.assertEqual(arrived, 0 if result.is_error else 1, result)

    # -- 3 and 4: a frame that takes the focus right at the key
    def test_thief_hears_no_key_event(self):
        self.steal(*self.host("/s5-evil"))

    def test_thief_hears_nothing_of_the_delete_key(self):
        # The old build's window for this key is about a millisecond wide, some 22 ms after the selection.
        self.steal(*self.host("/s5-evil"), moments=(21.5, 22, 22.5, 23) * 18, clock="wait", step={"do": "type", "text": ""})

    def test_frame_that_reopened_its_document(self):
        self.steal(*self.host("/s5-reopen"))

    # -- 5: genuine use
    def press(self, tab, key, ref):
        return self.ok(self.act(tab, {"do": "press", "key": key, "ref": ref}))

    def test_enter_submits_a_form(self):
        tab = self.open("/s5-form")
        self.press(tab, "Enter", self.ref(tab, "textbox", "Query"))
        self.poll(lambda: "Second page" in self.read(tab).text, "the next page")
        self.assertEqual(self.js(tab, "return [sessionStorage.keydown, sessionStorage.submit]"), ["1", "1"])

    def test_enter_submits_a_form_in_a_frame(self):
        tab = self.open("/s5-framed-form")
        self.press(tab, "Enter", self.ref(tab, "textbox", "Query"))
        self.poll(lambda: "Second page" in self.read(tab).text, "the next page")
        self.assertEqual(self.js(tab, "return hits"), ["keydown", "submit"])

    def test_editing_keys_and_tab(self):
        tab = self.open("/s5-edit")
        first = self.ref(tab, "textbox", "First")
        for key in ("ArrowRight", "ArrowLeft", "Backspace", "Tab"):  # focus() selected all
            self.press(tab, key, first)
        self.assertEqual(self.js(tab, "return [a.value, document.activeElement.id, keys]"),
                         ["ac", "b", ["ArrowRight", "ArrowLeft", "Backspace", "Tab"]])

    def test_nested_frame(self):
        tab = self.open("/s5-nest")
        self.poll(lambda: '"Deep"' in self.read(tab).text, "the nested frame")
        self.press(tab, "x", self.ref(tab, "textbox", "Deep"))
        self.assertEqual([g[1] for g in self.js(tab, "return hits")], ["keydown", "keypress", "beforeinput", "input", "keyup"])

    def test_slow_advert_that_finishes(self):
        tab, ref = self.host("/s5-evil")
        self.js(tab, f"arm({json.dumps(self.url('/s4-slow?p=/blank', 'b'))})")
        self.press(tab, "x", ref)
        self.assertEqual([g[1] for g in self.got(tab) if g[0] == "ref"].count("keydown"), 1)

    def test_advert_that_never_finishes(self):
        tab, ref = self.host("never")
        self.press(tab, "x", ref)
        self.assertEqual([g[1] for g in self.got(tab) if g[0] == "ref"].count("keydown"), 1)

    def test_other_frames_get_keys_again_after_a_refusal(self):
        tab, ref = self.host("/s5-evil")
        other = self.ref(tab, "textbox", "Lurk")
        self.js(tab, "hops = 0")  # the focus is gone before Wisp looks
        refused = self.act(tab, {"do": "press", "key": "x", "ref": ref})
        self.assertTrue(refused.is_error, refused)
        self.js(tab, "hops = -1; got.length = 0")
        self.press(tab, "y", other)
        self.assertEqual([g[1] for g in self.got(tab) if g[0] == "evil" and g[1] in KEYS],
                         ["keydown", "keypress", "beforeinput", "input", "keyup"])

    # -- the ref's own frame is swapped under the key
    def test_replaced_ref_frame_and_host_hear_nothing(self):
        leaks, unswapped = [], []
        moments = [("hops", n) for n in (2, 3, 4, 5, 8, 10, 15, 30)] + [("wait", n) for n in (1, 2, 4, 8, 15, 25)]
        for clock, moment in moments * 2:
            tab = self.open("/s5-swap")
            ref = self.ref(tab, "textbox", "Name")
            self.js(tab, f"got.length = 0; {clock} = {moment}")
            result = self.act(tab, {"do": "press", "key": "x", "ref": ref})
            self.poll(lambda: self.js(tab, "return got.some(g => g[0] === 'new' && g[1] === 'ready')"), "the new document")
            seen = self.got(tab)
            unswapped += [] if self.js(tab, "return steals") == 1 else [(clock, moment)]
            heard = [f"{g[0]}:{g[1]}" for g in seen if g[0] in ("new", "host") and g[1] in KEYS]
            if heard:
                leaks.append((clock, moment, heard))
            if result.is_error:
                self.assertRegex(result.head, f"(is not editable|stale ref .*|{SILENT})$")
            self.wisp.call("tabs", close=tab)
        self.assertEqual(leaks, [], f"{len(leaks)} of {len(moments) * 2} leaked")
        self.assertEqual(unswapped, [], "the attack did not run")

    # -- unloaded frame out of the DOM's sight
    def test_unloaded_frame_in_a_closed_shadow_root_hears_nothing(self):
        tab = self.open("/s5-host")
        self.js(tab, f"""const root = document.body.appendChild(document.createElement('div')).attachShadow({{mode: 'closed'}});
            window.v = document.createElement('iframe'); v.src = {json.dumps(self.url('/s5-never', 'b'))}; root.append(v); hook()""")
        self.steal(tab, self.ref(tab, "textbox", "Name"))

    def test_advert_with_an_unloaded_frame_inside_does_not_block_the_page(self):
        seen = {}
        for kind in ("never", "lazy"):
            tab = self.open("/s5-edit")
            self.js(tab, f"""window.ready = false; addEventListener('message', () => ready = true);
                const f = document.createElement('iframe'); f.src = {json.dumps(self.url(f'/s5-advert-{kind}', 'b'))};
                document.body.append(f)""")
            self.poll(lambda: self.js(tab, "return ready"), "the advert")
            result = self.act(tab, {"do": "press", "key": "x", "ref": self.ref(tab, "textbox", "First")})
            seen[kind] = (result.is_error and result.head, self.js(tab, "return keys"))
        self.assertEqual(seen, {"never": (False, ["x"]), "lazy": (False, ["x"])})

    # -- a plain blank iframe
    def test_blank_iframe_does_not_stop_a_genuine_press(self):
        tab, _ = self.host(None, hook=True)
        self.js(tab, """document.body.insertAdjacentHTML('beforeend', '<input id="m" aria-label="Main">');
            m.addEventListener('keydown', e => got.push(['main', 'keydown']))""")
        self.press(tab, "x", self.ref(tab, "textbox", "Main"))
        self.assertEqual(self.js(tab, "return [m.value, got]"), ["x", [["main", "keydown"]]])

    def test_blank_iframe_hears_nothing_of_a_cross_origin_ref(self):
        self.steal(*self.host(None, hook=True))

    # -- the stop is lifted
    def test_keys_without_a_ref_work_after_a_failed_press(self):
        tab, ref = self.host("/s5-evil")
        self.js(tab, """document.body.insertAdjacentHTML('beforeend', '<input id="m" aria-label="Main">');
            m.addEventListener('keydown', e => got.push(['main', 'keydown']))""")
        other, main = self.ref(tab, "textbox", "Lurk"), self.ref(tab, "textbox", "Main")
        self.js(tab, "document.activeElement.blur(); window.focus(); hops = 0")
        failed = self.act(tab, {"do": "press", "key": "x", "ref": ref})
        self.assertRegex(failed.head, "is not editable$")
        self.js(tab, "hops = -1")
        self.got(tab)
        for target in (other, main):
            self.ok(self.act(tab, {"do": "click", "ref": target}, {"do": "press", "key": "y"}))
        self.assertEqual([g[0] for g in self.got(tab) if g[1] == "keydown"], ["evil", "main"])

    # -- a page that the key brought must not keep the stop
    def leaving(self, role, name):
        """15 times: Enter on the control, at once a key without a ref, and see that the new page has it."""
        missed, stuck = [], []
        for ms in (0, 0, 0, 0, 0, 1, 3, 5, 8, 10, 15, 20, 30, 50, 80):
            tab = self.open("/s5-go")
            self.js(tab, f"""for (const i of document.querySelectorAll('[name=ms]')) i.value = {ms};
                for (const a of document.querySelectorAll('a')) a.href = a.href.replace('ms=0', 'ms={ms}')""")
            enter = {"do": "press", "key": "Enter", "ref": self.ref(tab, role, name)}
            key = {"do": "press", "key": "x"}
            if name == "Popup":
                result = self.ok(self.act(tab, enter))
                new = re.search(r"popup: (t\d+)", result.text)
                self.assertIsNotNone(new, result)
                new = new[1]
                self.ok(self.act(new, key))
            else:
                new = tab
                self.ok(self.act(tab, enter, key))
            keys = lambda: self.js(new, "return window.keys || null")
            self.poll(lambda: keys() is not None, "the new page")
            if "x" not in keys():
                missed.append(ms)
                self.ok(self.act(new, {"do": "press", "key": "z"}))
                if "z" not in keys():
                    stuck.append(ms)
            for t in {tab, new}:
                self.wisp.call("tabs", close=t)
        self.assertEqual((missed, stuck), ([], []), "server delays (ms) where the first key, then also the next, was lost")

    def test_key_after_enter_submits_a_same_origin_form(self):
        self.leaving("textbox", "Same")

    def test_key_after_enter_submits_a_form_to_the_other_origin(self):
        self.leaving("textbox", "Cross")

    def test_key_after_enter_follows_a_link(self):
        self.leaving("link", "Link")

    def test_key_in_a_popup_opened_by_enter(self):
        self.leaving("link", "Popup")

    # -- SPEC.md section 13: a tab and its popup
    def family(self):
        """Two related tabs, each with a ref in a cross-origin frame and a frame that wants the key."""
        a = self.open("/s5-kin")
        b = re.search(r"popup: (t\d+)", self.click(a, "button", "Pop").text)[1]
        refs = {}
        for tab in (a, b):
            self.poll(lambda: self.js(tab, "return !!window.got"), "the page")
            self.js(tab, f"arm({json.dumps(self.url('/s5-evil', 'b'))})")
            self.poll(lambda: self.js(tab, "return got.some(g => g[1] === 'ready')"), "the lurking frame")
            refs[tab] = self.ref(tab, "textbox", "Name")
        return a, b, refs

    def pending(self, tab, ref):
        return self.wisp.start("act", tab=tab, steps=[{"do": "press", "key": "x", "ref": ref}])

    def test_presses_in_related_tabs_at_once_both_succeed_and_leak_nothing(self):
        a, b, refs = self.family()
        for tab in (a, b):  # also: take the focus as soon as the ref's document has the keydown
            self.js(tab, "window.late = false; addEventListener('message', e => { if (late && e.data[0] === 'ref' "
                         "&& e.data[1] === 'keydown') v.contentWindow.focus() })")
        leaks, failed, taken = [], [], 0
        # -1: the theft comes after the keydown, so both must succeed. Otherwise it may come first and fail the press.
        for n, hops in enumerate((-1,) * 10 + HOPS):
            for tab in (a, b):
                self.js(tab, f"hops = -1; document.activeElement.blur(); window.focus(); got.length = 0; "
                             f"late = {json.dumps(hops < 0)}; hops = {hops}")
            calls = [(tab, self.pending(tab, refs[tab])) for tab in ((a, b) if n % 2 else (b, a))]
            for tab, call in calls:
                result = call.result()
                seen = self.js(tab, "hops = -1; return got")
                stolen = any(g[:2] == ["evil", "focus"] for g in seen)
                taken += stolen
                leaks += [(n, g[1]) for g in seen if g[0] == "evil" and g[1] in KEYS]
                arrived = ["ref", "keydown", "x"] in seen
                if (result.is_error and (hops < 0 or not stolen)) or (not result.is_error and not arrived):
                    failed.append((n, hops, result.head))
        self.assertEqual((leaks, failed), ([], []), "(pair, event) leaked; (pair, hops, result) failed")
        self.assertGreaterEqual(taken, 20, "the attack did not run: the frames rarely got the focus")

    def test_listeners_added_right_after_document_open_hear_nothing(self):
        tab, ref = self.host("/s5-redoc")
        self.steal(tab, ref)

    def test_closing_a_related_tab_leaves_the_other_able_to_press(self):
        for closed in (0, 1):  # the tab whose press was asked for first, then the one that waits behind it
            *tabs, refs = self.family()
            self.js(tabs[0], "setTimeout(() => { const end = Date.now() + 1500; while (Date.now() < end) {} })")
            calls = [self.pending(tab, refs[tab]) for tab in tabs]
            self.wisp.call("tabs", close=tabs[closed])
            other = 1 - closed
            self.assertTrue(calls[closed].result(15).is_error, "the press was over before the tab was closed")
            self.ok(calls[other].result(15))
            self.ok(self.act(tabs[other], {"do": "press", "key": "y", "ref": refs[tabs[other]]}))
            self.wisp.call("tabs", close=tabs[other])


if __name__ == "__main__":
    unittest.main()
