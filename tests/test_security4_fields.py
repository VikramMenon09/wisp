"""SPEC.md section 11, item 2: typing into real fields in a frame keeps working."""
import re
import unittest

from wisp import WispCase


class FieldsTest(WispCase):
    def fields(self, path):
        tab = self.open(path)
        self.poll(lambda: '"Elsewhere"' in self.read(tab).text, "the frame")
        text = self.read(tab).text
        return tab, text, int(re.search(r"^--- frame (\d+) ", text, re.M)[1])

    def test_real_fields_in_a_frame_keep_working(self):
        tab, text, frame = self.fields("/s4-calm")

        def put(name, value, role="textbox", **extra):
            return self.ok(self.act(tab, {"do": "type", "ref": self.wisp.ref(text, role, name), "text": value, **extra}))

        def got(expression):
            return self.js(tab, "return " + expression, frame=frame)

        with self.subTest("textarea"):
            put("Lines", "one\ntwo\nthree")
            self.assertEqual(got("lines.value"), "one\ntwo\nthree")
        with self.subTest("contenteditable"):
            put("Rich", "first\nsecond")
            self.assertEqual(got("rich.innerText.trim()"), "first\nsecond")
            put("Rich", " more", append=True)
            self.assertEqual(got("rich.innerText.trim()"), "first\nsecond more")
        with self.subTest("controlled input"):
            result = put("Upper", "abc")
            self.assertEqual(got("upper.value"), "ABC")
            self.assertIn('1: value "ABC"', result.text)
            self.assertIn("input", got("seen"))
        with self.subTest("maxlength, and change on leaving"):
            put("Short", "abcdefgh")
            self.assertEqual(got("document.getElementById('short').value"), "abcde")
            self.ok(self.act(tab, {"do": "click", "ref": self.wisp.ref(text, "button", "Elsewhere")}))
            self.assertIn("change", got("seen"))
        with self.subTest("append"):
            put("Grow", "er", append=True)
            self.assertEqual(got("grow.value"), "older")
        with self.subTest("password"):
            result = put("Secret", "s3cr3t-word", role="password")
            self.assertIn("1: value (filled)", result.text)
            self.assertNotIn("s3cr3t-word", result.text)
            self.assertEqual(got("secret.value"), "s3cr3t-word")


if __name__ == "__main__":
    unittest.main()
