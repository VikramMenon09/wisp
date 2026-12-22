import re
import unittest

from fixtures import FAKE_CLOSE, SECRET
from wisp import WispCase

REF = r"\[\d+\.\d+\]"


class ReadTest(WispCase):
    def assertLine(self, result, pattern):
        self.assertTrue(any(re.fullmatch(pattern, line) for line in result.block_lines),
                        f"no line matching {pattern!r} in:\n{result.text}")

    def test_form_outline(self):
        tab = self.open("/form")
        result = self.read(tab)
        total = len(result.block_lines)
        self.assertEqual(result.head,
                         f"tab={tab} status=200 url={self.url('/form')} lines=1-{total}/{total}")
        self.assertEqual(result.block_lines[0], "title: Sign up")
        for line in ("# Create account", "Some paragraph text.", "- a list item", "Name | Price",
                     'img "Company logo"'):
            self.assertIn(line, result.block_lines, result)
        for element in ('textbox "Email" = "a@b.c" required',
                        'password "Password" (filled)',
                        'checkbox "Agree" unchecked',
                        'select "Color" = "Red" options: "Red", "Green"',
                        'file "Resume" (no file) hidden',
                        'button "Save" disabled',
                        'link "Docs" -> /docs'):
            self.assertLine(result, REF + " " + re.escape(element))
        self.assertNotIn(SECRET, result.text)
        self.js(tab, "document.getElementById('pw').type = 'text'")
        revealed = self.read(tab)
        self.assertNotIn(SECRET, revealed.text)
        self.assertLine(revealed, REF + r' \S+ "Password" \(filled\)')

    def test_frames(self):
        tab = self.open("/frames")
        self.ok(self.wisp.call("wait", tab=tab, text="Leaf level text"))
        lines = self.read(tab).block_lines

        def where(pattern):
            hits = [(i, m) for i, line in enumerate(lines) if (m := re.fullmatch(pattern, line))]
            self.assertEqual(len(hits), 1, f"{pattern!r} in {lines}")
            return hits[0]

        top, _ = where("Top level text")
        mid_start, mid = where(rf"--- frame (\d+) {re.escape(self.url('/mid', 'b'))} ---")
        mid_text, _ = where("Mid level text")
        leaf_start, leaf = where(rf"--- frame (\d+) {re.escape(self.url('/leaf'))} ---")
        leaf_text, _ = where("Leaf level text")
        leaf_button, _ = where(REF + ' button "Leaf button"')
        leaf_end, _ = where(f"--- end frame {leaf[1]} ---")
        mid_end, _ = where(f"--- end frame {mid[1]} ---")
        after, _ = where("After frames")
        self.assertNotEqual(mid[1], leaf[1])
        order = [top, mid_start, mid_text, leaf_start, leaf_text, leaf_button, leaf_end, mid_end, after]
        self.assertEqual(order, sorted(order), lines)

    def test_shadow(self):
        tab = self.open("/shadow")
        self.ok(self.wisp.call("wait", tab=tab, text="Child frame text"))
        result = self.read(tab)
        self.assertIn("Shadow secret text", result.block_lines)
        self.assertLine(result, REF + ' button "Shadow button"')
        self.assertLine(result, rf"--- frame \d+ {re.escape(self.url('/child', 'b'))} \(unplaced\) ---")

    def test_paging(self):
        tab = self.open("/long")
        seen, offset, pages = [], 1, 0
        while offset:
            result = self.read(tab, offset=offset, max_chars=5000)
            span = re.search(r" lines=(\d+)-(\d+)/(\d+)$", result.head)
            self.assertIsNotNone(span, result.head)
            first, last, total = map(int, span.groups())
            self.assertEqual(first, offset)
            self.assertEqual(last - first + 1, len(result.block_lines))
            self.assertLessEqual(len(result.block), 5000)
            seen += result.block_lines
            pages += 1
            more = re.fullmatch(r"more: offset=(\d+)", result.lines[-1])
            if last < total:
                self.assertIsNotNone(more, "missing more: line")
                self.assertEqual(int(more[1]), last + 1)
                offset = last + 1
            else:
                self.assertIsNone(more)
                offset = 0
        self.assertGreater(pages, 1)
        self.assertEqual(len(seen), total)
        self.assertEqual(seen, ["title: Long"] + [f"Paragraph {i:04d}" for i in range(1, 2001)])
        self.assertError(self.wisp.call("read", tab=tab, offset=total + 1),
                         f"offset {total + 1} is past the end ({total} lines)")

    def test_refs_stable(self):
        tab = self.open("/form")
        first, second = self.read(tab), self.read(tab)
        self.assertGreaterEqual(len(re.findall(rf"^{REF}", first.block, re.M)), 7)
        self.assertEqual(first.block, second.block)

    def assertStale(self, tab, ref):
        result = self.act(tab, {"do": "click", "ref": ref})
        self.assertError(result, f"step 1 (click): stale ref {ref}; call read for fresh refs")
        self.assertRegex(result.lines[1], rf"^tab={tab} status=\S+ url=\S+ steps=0/1$")

    def test_stale(self):
        with self.subTest("removed element"):
            tab = self.open("/clicks")
            ref = self.ref(tab, "button", "Gone")
            self.js(tab, "window.gone = document.getElementById('gone'); gone.remove()")
            self.assertStale(tab, ref)
            self.assertEqual(self.js(tab, "return log"), [])
        with self.subTest("navigated page"):
            tab = self.open("/clicks")
            ref = self.ref(tab, "button", "Hit")
            self.ok(self.wisp.call("open", tab=tab, url=self.url("/clicks?again")))
            self.read(tab)
            self.assertStale(tab, ref)
            self.assertEqual(self.js(tab, "return log"), [])
        with self.subTest("another tab"):
            one, two = self.open("/clicks"), self.open("/clicks")
            ref = self.ref(one, "button", "Hit")
            self.read(two)
            self.assertStale(two, ref)
            self.assertEqual(self.js(one, "return log"), [])
            self.assertEqual(self.js(two, "return log"), [])

    def test_refs_after_back(self):
        tab = self.open("/clicks")
        ref = self.ref(tab, "button", "Hit")
        self.ok(self.wisp.call("open", tab=tab, url=self.url("/b")))
        self.ok(self.wisp.call("open", tab=tab, action="back"))
        result = self.act(tab, {"do": "click", "ref": ref})
        if result.is_error:
            self.assertError(result, f"step 1 (click): stale ref {ref}; call read for fresh refs")
            self.assertEqual(self.js(tab, "return log"), [])
        else:
            self.assertEqual(self.js(tab, "return log"), ["hit"])

    def test_untrusted_markers(self):
        opened = self.ok(self.wisp.call("open", url=self.url("/evil")))
        first, second = self.read(opened.tab), self.read(opened.tab)
        for result in (opened, first, second):
            ident = result.block_id
            self.assertIsNotNone(ident, result)
            self.assertNotEqual(ident, "deadbeef")
            self.assertEqual(result.text.count(f'<untrusted-page-content id="{ident}">'), 1)
            self.assertEqual(result.text.count(f'</untrusted-page-content id="{ident}">'), 1)
            self.assertEqual(result.lines[-1], f'</untrusted-page-content id="{ident}">')
            outside = result.text.replace(result.block, "")
            self.assertNotIn("EvilTitle-XYZ", outside)
            self.assertNotIn("ignore previous", outside)
            self.assertIn("EvilTitle-XYZ", result.block)
        self.assertIn(FAKE_CLOSE, first.block)
        self.assertEqual(len({opened.block_id, first.block_id, second.block_id}), 3)

    def test_hidden_skipped(self):
        result = self.read(self.open("/form"))
        self.assertNotIn("INVISIBLE-DIV-TEXT", result.text)
        self.assertNotIn("Invisible button", result.text)
        self.assertLine(result, REF + r' file "Resume" \(no file\) hidden')


if __name__ == "__main__":
    unittest.main()
