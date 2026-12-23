"""SPEC.md section 11, item 7: page-sized work is capped."""
import re
import time
import unittest

from wisp import WispCase

TRUNCATED = "(truncated: page too large)"


class CapsTest(WispCase):
    def whole(self, path):
        """Every line of the outline's last page, the line count and how long the first read took."""
        tab = self.open(path, timeout=30)
        began = time.monotonic()
        first = self.read(tab)
        took = time.monotonic() - began
        total = int(re.search(r" lines=\d+-\d+/(\d+)", first.head)[1])
        last = self.read(tab, offset=max(1, total - 40), max_chars=50000)
        return last.block_lines, total, took

    def test_one_huge_text_node(self):
        lines, total, took = self.whole("/s4-huge")
        self.assertIn(TRUNCATED, lines, f"{total} lines")
        self.assertLess(took, 5)

    def test_many_frames_of_big_text(self):
        lines, total, took = self.whole("/s4-many")
        self.assertIn(TRUNCATED, lines, f"{total} lines")
        self.assertLess(took, 5)

    def test_long_article_is_read_whole(self):
        lines, total, _ = self.whole("/s4-article")
        self.assertIn("the-very-end", lines, f"{total} lines")
        self.assertNotIn(TRUNCATED, lines)

    def test_huge_exception_message(self):
        tab = self.open("/")
        began = time.monotonic()
        result = self.wisp.call("js", tab=tab, code="throw new Error('z'.repeat(30000000))")
        took = time.monotonic() - began
        self.assertEqual(result.head, "error: JavaScript exception", result.head)
        self.assertLess(len(result.text), 25000)
        self.assertLess(took, 3)

    def test_ordinary_exception_message(self):
        tab = self.open("/")
        for code in ("throw new Error('boom-xyz')", "throw 'boom-xyz'", "await Promise.reject(new Error('boom-xyz'))"):
            with self.subTest(code=code):
                result = self.wisp.call("js", tab=tab, code=code)
                self.assertError(result, "JavaScript exception")
                self.assertIn("boom-xyz", result.block)


if __name__ == "__main__":
    unittest.main()
