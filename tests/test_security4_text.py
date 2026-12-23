"""SPEC.md section 11, item 2: typed text goes to the ref's document or nowhere."""
import re
import unittest

from wisp import WispCase

TEXT = "typed-SECRET-text"


class TextTest(WispCase):
    def fields(self, path):
        tab = self.open(path)
        self.poll(lambda: '"Elsewhere"' in self.read(tab).text, "the frame")
        text = self.read(tab).text
        return tab, text, int(re.search(r"^--- frame (\d+) ", text, re.M)[1])

    def thief_gets_nothing(self, path, append, delays):
        tab, text, frame = self.fields(path)
        ref = self.wisp.ref(text, "textbox", "Name")
        for delay in delays:
            self.js(tab, f"delay = {delay}")
            result = self.act(tab, {"do": "type", "ref": ref, "text": TEXT, "append": append})
            self.assertEqual(self.js(tab, "return p.value"), "", f"delay {delay}: {result}")
            got = self.js(tab, "const v = document.getElementById('name').value; "
                               "document.getElementById('name').value = ''; return v", frame=frame)
            if result.is_error:
                self.assertIn("is not editable", result.head)
                self.assertEqual(got, "", result)
            else:
                self.assertEqual(got, TEXT, result)

    # The delays are where the old build leaked about one time in four.
    def test_parent_that_steals_focus_on_blur(self):
        for append in (False, True):
            with self.subTest(append=append):
                self.thief_gets_nothing("/s4-thief-blur", append, (0, 30, 30, 28, 30, 32))

    def test_parent_that_steals_focus_on_a_timer(self):
        for append in (False, True):
            with self.subTest(append=append):
                self.thief_gets_nothing("/s4-thief-timer", append, (3, 3, 1, 3, 2, 3))


if __name__ == "__main__":
    unittest.main()
