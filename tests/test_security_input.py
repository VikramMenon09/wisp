"""SPEC.md section 8: where input goes (amendments 1, 6, 7, 9) and the document token."""
import re
import unittest

from wisp import WispCase

SETTLE = "await new Promise(done => setTimeout(done, 300)); "
ADD_FRAME = ("const f=document.createElement('iframe');f.src='/blank';f.style.cssText='display:block;height:20px';"
             "await new Promise(done => {f.onload=done;document.body.prepend(f)})")


class SecurityInputTest(WispCase):
    def hits(self, tab):
        return self.js(tab, SETTLE + "return hits")

    def stack(self, names):
        tab = self.open("/stack?f=" + names)
        for text in ("Continue", "Delete"):
            if {"Continue": "safe", "Delete": "victim"}[text] in names:
                self.ok(self.wisp.call("wait", tab=tab, text=text))
        return tab

    def assertNeverWrongFrame(self, tab, ref):
        """An older ref either acts on its own frame or fails; never on another one."""
        result = self.act(tab, {"do": "click", "ref": ref})
        hits = self.hits(tab)
        self.assertNotIn("victim", hits, "the click reached the other origin")
        if result.is_error:
            self.assertRegex(result.head, rf"^error: step 1 \(click\): (stale ref {ref}; call read for fresh "
                                          rf"refs|element {ref} is covered by another element \([a-z0-9-]+\))$")
            self.assertEqual(hits, [])
        else:
            self.assertEqual(hits, ["safe"])

    def assertClickWorks(self, tab, name, expected):
        self.click(tab, "button", name)
        self.assertEqual(self.hits(tab), [expected], "the click reached the wrong frame")
        self.js(tab, "hits.length = 0")

    def test_ref_after_a_frame_is_removed(self):
        tab = self.stack("ad,safe,victim")
        ref = self.ref(tab, "button", "Continue")
        self.js(tab, "document.getElementById('ad').remove()")
        self.assertNeverWrongFrame(tab, ref)

    def test_fresh_read_after_a_frame_is_removed(self):
        tab = self.stack("ad,safe,victim")
        self.read(tab)
        self.js(tab, "document.getElementById('ad').remove()")
        self.assertClickWorks(tab, "Continue", "safe")
        self.assertClickWorks(tab, "Delete", "victim")  # and the recording itself works

    def test_ref_after_a_frame_is_added(self):
        tab = self.stack("victim,safe")
        ref = self.ref(tab, "button", "Continue")
        self.js(tab, ADD_FRAME)
        self.assertNeverWrongFrame(tab, ref)

    def test_fresh_read_after_a_frame_is_added(self):
        tab = self.stack("victim,safe")
        self.read(tab)
        self.js(tab, ADD_FRAME)
        self.assertClickWorks(tab, "Continue", "safe")
        self.assertClickWorks(tab, "Delete", "victim")

    def test_new_frame_does_not_evict_a_live_one(self):
        tab = self.stack("ad,ad2,victim")
        self.read(tab)
        self.js(tab, f"""document.getElementById('ad').remove();
            const f=document.createElement('iframe');f.style.cssText='display:block;width:300px;height:150px;border:0';
            await new Promise(done => {{f.onload=done;f.src='{self.url('/hitbox?id=safe&label=Continue')}';
                document.body.append(f)}})""")
        self.assertClickWorks(tab, "Delete", "victim")
        self.assertClickWorks(tab, "Continue", "safe")

    def test_ref_from_a_replaced_frame_document(self):
        """The document token: same frame, new document, same element numbers."""
        tab = self.open("/swap")
        self.ok(self.wisp.call("wait", tab=tab, text="Old"))
        old = self.ref(tab, "button", "Old")
        replacement = self.url("/hitbox?id=new&label=New", "b")
        self.js(tab, f"await new Promise(done => {{f.onload=done;f.src='{replacement}'}})")
        self.ok(self.wisp.call("wait", tab=tab, text="New"))
        self.read(tab)  # numbers the new document's elements from 1 again
        result = self.act(tab, {"do": "click", "ref": old})
        self.assertError(result, f"step 1 (click): stale ref {old}; call read for fresh refs")
        self.assertEqual(self.hits(tab), [])

    def trapped(self, kind, role, step):
        tab = self.open(f"/trap?kind={kind}")
        self.ok(self.wisp.call("wait", tab=tab, ms=300))  # let the off-screen frame load
        ref = self.ref(tab, role, "Own")
        result = self.act(tab, {**step, "ref": ref})
        hits = self.hits(tab)
        self.assertNotIn("victim", hits, "input reached the frame moved under the pointer")
        self.assertError(result, f"step 1 ({step['do']}): element {ref} is covered by another element (iframe)")
        self.assertEqual(hits, [], "nothing may be pressed when the second check fails")

    def test_click_when_a_frame_moves_under_the_pointer(self):
        self.trapped("button", "button", {"do": "click"})

    def test_type_when_a_frame_moves_under_the_pointer(self):
        self.trapped("input", "textbox", {"do": "type", "text": "private words"})

    def test_xy_click_on_a_select(self):
        tab = self.open("/selects")
        self.ok(self.wisp.call("wait", tab=tab, ms=300))
        for label, y in (("top document", 50), ("cross-origin frame", 150), ("shadow root", 250)):
            with self.subTest(label):
                self.assertError(self.act(tab, {"do": "click", "x": 100, "y": y}),
                                 "step 1 (click): x,y is on a select; use a select step with its ref")
        self.assertEqual(self.js(tab, "return window.changed || 0"), 0)

    def test_popup_storm_on_load(self):
        tab = self.open("/storm")
        self.js(tab, SETTLE + "return 1")
        self.assertEqual(self.ok(self.wisp.call("tabs")).head, "tabs=1")
        self.open("/")  # other work still gets a tab

    def test_at_most_three_popups_per_tab(self):
        opener = self.open("/popup")
        ref = self.ref(opener, "button", "Window open")
        popups = []
        for attempt in range(1, 6):
            with self.subTest(click=attempt):
                result = self.ok(self.act(opener, {"do": "click", "ref": ref}))
                opened = [ln.split()[1] for ln in result.events if ln.startswith("popup: ")]
                if attempt <= 3:
                    self.assertEqual(len(opened), 1, result)
                    popups += opened
                else:
                    self.assertEqual(result.events, ["popup blocked: too many popups"], result)
        self.assertEqual(self.ok(self.wisp.call("tabs")).head, "tabs=4")
        self.ok(self.wisp.call("tabs", close=popups[0]))  # the limit is on open popups
        result = self.ok(self.act(opener, {"do": "click", "ref": ref}))
        self.assertRegex(result.events[0], r"^popup: t\d+$", result)

    # Only presence and the return value are checked: calling paste from a real click would
    # raise a native Paste menu on an unfixed build and involve the user's clipboard.
    def test_clipboard_read_and_paste_are_refused(self):
        tab = self.open("/clip")
        self.assertEqual(self.js(tab, "return window.early"), ["undefined", "undefined"])
        self.poll(lambda: self.js(tab, "return hits.length"), "the child frame's report")
        self.assertEqual(self.js(tab, "return hits[0]"), ["undefined"] * 4 + [False])
        self.assertEqual(self.js(tab, """return [typeof navigator.clipboard.read, typeof navigator.clipboard.readText,
            document.execCommand('paste'), document.execCommand('Paste'), document.execCommand('selectAll')]"""),
                         ["undefined", "undefined", False, False, True])


if __name__ == "__main__":
    unittest.main()
