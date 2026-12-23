"""SPEC.md section 11, item 3: the console input is bounded and no page code reaches a native handler."""
import re
import time
import unittest

from wisp import WispCase

REACH = """return ['wisp', 'wispConsole'].filter(name => {
  try { window.webkit.messageHandlers[name].postMessage({level: 'log', text: 'x'.repeat(5000)}); return true } catch { return false }
})"""


class ConsoleTest(WispCase):
    def console(self, tab):
        result = self.ok(self.wisp.call("console", tab=tab))
        count, dropped = map(int, re.match(r"messages=(\d+) dropped=(\d+)", result.head).groups())
        return count, dropped, result.block_lines

    def test_no_page_code_reaches_a_native_handler(self):
        tab = self.open("/")
        self.assertEqual(self.js(tab, REACH), [])
        frames = self.js(tab, f"""const reach = new Function({REACH!r});
            const f = document.createElement('iframe'); document.body.append(f);
            return f.contentWindow.Function({REACH!r})()""")
        self.assertEqual(frames, [])
        self.assertEqual([line for line in self.console(tab)[2] if len(line) > 1010], [])

    def flood(self, path):
        """Another tab's tools stay quick while the flooding tab floods."""
        other = self.open("/b")
        tab = self.open(path)
        self.js(tab, "setTimeout(go, 100)")
        took = []
        for _ in range(8):
            began = time.monotonic()
            self.read(other)
            took.append(time.monotonic() - began)
            time.sleep(0.1)  # the reads have to span the flood; there is no state to wait for
        self.assertLess(max(took), 1.0, [round(t, 2) for t in took])
        self.poll(lambda: self.wisp.call("js", tab=tab, code="return window.done === true", timeout=15).block_lines == ["true"],
                  "the flood to end", timeout=30)
        count, dropped, lines = self.console(tab)
        self.assertLessEqual(count, 200)
        self.assertEqual([len(line) for line in lines if len(line) > 1010], [])
        self.assertTrue(dropped or any("dropped" in line for line in lines), f"messages={count} dropped={dropped}")
        self.assertEqual(self.console(tab)[:2], (0, 0))

    def test_console_flood_does_not_slow_other_tabs(self):
        self.flood("/s4-flood-console")

    def test_flood_with_huge_messages_does_not_slow_other_tabs(self):
        self.flood("/s4-flood-handler")

    def test_ordinary_output_and_errors_still_appear(self):
        tab = self.open("/s4-console")
        self.js(tab, "for (let i = 0; i < 30; i++) console.log('burst-' + i + '.')")
        seen = []

        def all_there():
            seen.extend(self.console(tab)[2])
            text = "\n".join(seen)
            wanted = ["[debug] d-one", '[log] l-two {"a":1}', "[info] i-three", "[warn] w-four", "[error] e-five",
                      "nobody-caught", "boom-uncaught", "from-frame", "from-srcdoc"] + [f"burst-{i}." for i in range(30)]
            all_there.missing = [w for w in wanted if w not in text]
            return not all_there.missing

        try:
            self.poll(all_there, "the console", timeout=4)
        except AssertionError:
            self.fail(f"missing {all_there.missing} from {seen}")


if __name__ == "__main__":
    unittest.main()
