import re
import unittest

from wisp import WispCase

SECRET = "s3cret-typed-value"


class ActTest(WispCase):
    def value(self, tab, ident, prop="value"):
        return self.js(tab, f"return document.getElementById('{ident}').{prop}")

    def test_click_trusted(self):
        tab = self.open("/clicks")
        result = self.click(tab, "button", "Hit")
        self.assertEqual(result.head, f"tab={tab} status=200 url={self.url('/clicks')} steps=1/1")
        self.assertEqual(self.js(tab, "return [log, trusted]"), [["hit"], True])

    def test_click_has_reached_a_busy_page_when_act_returns(self):
        tab = self.open("/slow-press")
        self.click(tab, "button", "Slow")
        self.assertEqual(self.js(tab, "return log"), ["hit"])

    def test_type(self):
        tab = self.open("/type")

        def typed(role, name, text, expect_line, ident, expect_value, prop="value", **extra):
            with self.subTest(name=name, text=text, **extra):
                ref = self.ref(tab, role, name)
                result = self.ok(self.act(tab, {"do": "type", "ref": ref, "text": text, **extra}))
                self.assertIn(expect_line, result.block_lines, result)
                self.assertEqual(self.value(tab, ident, prop), expect_value)

        typed("textbox", "Name", "Ann", '1: value "Ann"', "name", "Ann")
        typed("textbox", "Name", "ie", '1: value "Annie"', "name", "Annie", append=True)
        typed("textbox", "Name", "", '1: value ""', "name", "")
        uni = "héllo ✓ 日本 😀"
        typed("textbox", "Name", uni, f'1: value "{uni}"', "name", uni)
        # The spec names no role for contenteditable.
        typed("textbox|clickable", "Notes", "final", '1: value "final"', "notes", "final",
              prop="textContent")
        typed("input-date", "When", "2026-12-21", '1: value "2026-12-21"', "when", "2026-12-21")
        with self.subTest("textarea newline"):
            ref = self.ref(tab, "textbox", "Bio")
            result = self.ok(self.act(tab, {"do": "type", "ref": ref, "text": "line1\nline2"}))
            self.assertTrue(any(line.startswith('1: value "line1') for line in result.block_lines), result)
            self.assertEqual(self.value(tab, "bio"), "line1\nline2")
        with self.subTest("password"):
            ref = self.ref(tab, "password", "Secret")
            result = self.ok(self.act(tab, {"do": "type", "ref": ref, "text": SECRET}))
            self.assertIn("1: value (filled)", result.block_lines, result)
            self.assertNotIn(SECRET, result.text)
            self.assertNotIn(SECRET, self.read(tab).text)
            self.assertEqual(self.value(tab, "secret"), SECRET)

    def test_keys(self):
        tab = self.open("/keys")
        first = self.ref(tab, "textbox", "First")
        second = self.ref(tab, "textbox", "Second")
        active = "return document.activeElement.id"
        with self.subTest("Enter submits"):
            self.ok(self.act(tab, {"do": "press", "ref": first, "key": "Enter"}))
            self.assertEqual(self.js(tab, "return window.submitted || 0"), 1)
        with self.subTest("Tab and Shift+Tab"):
            self.ok(self.act(tab, {"do": "press", "ref": first, "key": "Tab"}))
            self.assertEqual(self.js(tab, active), "second")
            self.ok(self.act(tab, {"do": "press", "key": "Shift+Tab"}))
            self.assertEqual(self.js(tab, active), "first")
        with self.subTest("Meta+a then a character replaces"):
            self.ok(self.act(tab, {"do": "type", "ref": second, "text": "hello"}))
            self.ok(self.act(tab, {"do": "press", "ref": second, "key": "Meta+a"},
                             {"do": "press", "key": "x"}))
            self.assertEqual(self.js(tab, "return document.getElementById('second').value"), "x")
        for key, message in (
                ("Meta+c", "clipboard keys are refused; the clipboard belongs to the user"),
                ("Meta+x", "clipboard keys are refused; the clipboard belongs to the user"),
                ("Meta+v", "clipboard keys are refused; the clipboard belongs to the user"),
                ("Foo", 'unknown key "Foo"')):
            with self.subTest(key=key):
                self.assertError(self.act(tab, {"do": "press", "key": key}), f"step 1 (press): {message}")

    def test_select(self):
        tab = self.open("/select")
        ref = self.ref(tab, "select", "Color")
        state = "const s=document.getElementById('color');return [s.value, window.changes||0]"
        for value, label, chosen, changes in (("g", "Green", "g", 1), ("Blue", "Blue", "b", 2)):
            with self.subTest(value=value):
                result = self.ok(self.act(tab, {"do": "select", "ref": ref, "value": value}))
                self.assertIn(f'1: selected "{label}"', result.block_lines, result)
                self.assertEqual(self.js(tab, state), [chosen, changes])
        self.assertError(self.act(tab, {"do": "click", "ref": ref}),
                         f"step 1 (click): element {ref} is a select; use a select step")
        self.assertError(self.act(tab, {"do": "select", "ref": ref, "value": "Purple"}),
                         "step 1 (select): no option matches that value")
        self.assertEqual(self.js(tab, state), ["b", 2])

    def test_nested_frame_click(self):
        tab = self.open("/frames")
        self.ok(self.wisp.call("wait", tab=tab, text="Leaf level text"))
        text = self.read(tab).text
        frame = int(re.search(rf"^--- frame (\d+) {re.escape(self.url('/leaf'))} ---$", text, re.M)[1])
        button = self.wisp.ref(text, "button", "Leaf button")
        box = self.wisp.ref(text, "textbox", "Leaf input")
        self.ok(self.act(tab, {"do": "click", "ref": button}))
        off = self.js(tab, "return window.off", frame=frame)
        self.assertIsNotNone(off, "the leaf button got no click")
        self.assertLessEqual(abs(off[0]), 3, off)
        self.assertLessEqual(abs(off[1]), 3, off)
        self.assertTrue(off[2], "click was not trusted")
        result = self.ok(self.act(tab, {"do": "type", "ref": box, "text": "deep"}))
        self.assertIn('1: value "deep"', result.block_lines, result)
        self.assertEqual(self.js(tab, "return document.getElementById('in').value", frame=frame), "deep")

    def test_covered_disabled_invisible(self):
        def refused(tab, ref, reason):
            self.assertError(self.act(tab, {"do": "click", "ref": ref}),
                             f"step 1 (click): element {ref} {reason}")
            self.assertEqual(self.js(tab, "return log"), [])

        with self.subTest("covered"):
            tab = self.open("/covered")
            refused(tab, self.ref(tab, "button", "Under"), "is covered by another element (div)")
        tab = self.open("/clicks")
        text = self.read(tab).text
        with self.subTest("disabled"):
            refused(tab, self.wisp.ref(text, "button", "Off"), "is disabled")
        with self.subTest("invisible"):
            self.js(tab, "document.getElementById('hide').style.display = 'none'")
            refused(tab, self.wisp.ref(text, "button", "Hide me"), "is not visible")

    def test_scroll_hover_double_xy(self):
        tab = self.open("/scroll")
        text = self.read(tab).text
        with self.subTest("hover"):
            self.ok(self.act(tab, {"do": "hover", "ref": self.wisp.ref(text, "button", "Hover me")}))
            colour = "return getComputedStyle(document.getElementById('hover')).color"
            self.poll(lambda: self.js(tab, colour) == "rgb(1, 2, 3)", "the :hover style")
        with self.subTest("double"):
            ref = self.wisp.ref(text, "button", "Twice")
            self.ok(self.act(tab, {"do": "click", "ref": ref, "double": True}))
            self.assertEqual(self.js(tab, "return log"), ["dbl"])
        with self.subTest("x,y"):
            x, y = self.js(tab, "const r=document.getElementById('xy').getBoundingClientRect();"
                                "return [Math.round(r.x+r.width/2), Math.round(r.y+r.height/2)]")
            self.ok(self.act(tab, {"do": "click", "x": x, "y": y}))
            self.assertEqual(self.js(tab, "return log"), ["dbl", "xy"])
        for x, y in ((2000, 10), (10, 900), (-1, 10)):
            with self.subTest("outside", x=x, y=y):
                self.assertError(self.act(tab, {"do": "click", "x": x, "y": y}),
                                 "step 1 (click): x,y is outside the 1280x800 viewport")
        with self.subTest("scroll"):
            self.assertEqual(self.js(tab, "return scrollY"), 0)
            self.ok(self.act(tab, {"do": "scroll", "dy": 400}))
            self.poll(lambda: self.js(tab, "return scrollY") > 0, "scrollY to change")

    def test_batch_stops(self):
        tab = self.open("/clicks")
        hit = self.ref(tab, "button", "Hit")
        result = self.act(tab, {"do": "click", "ref": hit}, {"do": "click", "ref": "999999.999"},
                          {"do": "click", "ref": hit})
        self.assertError(result, "step 2 (click): stale ref 999999.999; call read for fresh refs")
        self.assertEqual(result.lines[1], f"tab={tab} status=200 url={self.url('/clicks')} steps=1/3")
        self.assertEqual(self.js(tab, "return log"), ["hit"])

    def test_navigation_in_batch(self):
        tab = self.open("/clicks")
        text = self.read(tab).text
        link, hit = self.wisp.ref(text, "link", "Next"), self.wisp.ref(text, "button", "Hit")
        result = self.act(tab, {"do": "click", "ref": link}, {"do": "click", "ref": hit})
        self.assertError(result, f"step 2 (click): stale ref {hit}; call read for fresh refs")
        self.assertRegex(result.lines[1], rf"^tab={tab} status=200 url={self.url('/b')} steps=1/2")


if __name__ == "__main__":
    unittest.main()
