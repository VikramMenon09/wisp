"""SPEC.md section 11, item 1: a press lands on the ref, whatever the page does to its iframes."""
import os
import unittest

from fixtures import FILE_BYTES
from wisp import WispCase

ATTACKS = ("rotate", "mirror", "ancestor", "property")


class ClickPointTest(WispCase):
    def hits(self, tab):
        return self.js(tab, "return hits")

    def one_step(self, turn, kind, role, step):
        """Run `step` on the Safe control. Returns the tab, the result and what the page saw."""
        tab = self.open(f"/s4-{turn}-{kind}")
        result = self.act(tab, {**step, "ref": self.ref(tab, role, "Safe")})
        if not result.is_error:
            self.poll(lambda: self.hits(tab), "a control to report")
        return tab, result, self.hits(tab)

    def never_danger(self, kind, role, step):
        for turn in ATTACKS:
            with self.subTest(turn=turn):
                _, result, hits = self.one_step(turn, kind, role, step)
                if result.is_error:
                    self.assertIn("is covered by another element", result.head)
                    self.assertEqual(hits, [], result)
                else:
                    self.assertEqual(set(hits), {"safe"}, result)

    def test_click_in_a_turned_frame(self):
        self.never_danger("button", "button", {"do": "click"})

    def test_type_in_a_turned_frame(self):
        self.never_danger("input", "textbox", {"do": "type", "text": "secret"})

    def test_upload_in_a_turned_frame(self):
        with open(os.path.join(self.dir, "up.txt"), "w") as f:
            f.write("x")
        self.never_danger("file", "file", {"do": "upload", "files": ["up.txt"]})

    def test_download_in_a_turned_frame(self):
        for turn in ATTACKS:
            with self.subTest(turn=turn):
                for name in os.listdir(self.dir):
                    os.unlink(os.path.join(self.dir, name))
                tab = self.open(f"/s4-{turn}-download")
                result = self.wisp.call("download", tab=tab, ref=self.ref(tab, "button", "Safe"), timeout=6)
                saved = []
                for name in os.listdir(self.dir):
                    with open(os.path.join(self.dir, name), "rb") as f:
                        saved.append(f.read())
                self.assertNotIn("danger", self.hits(tab), result)
                if result.is_error:
                    self.assertIn("is covered by another element", result.head)
                    self.assertEqual(saved, [])
                else:
                    self.assertEqual(saved, [b"REAL"], result)

    def test_every_step_works_in_a_scaled_frame(self):
        with open(os.path.join(self.dir, "up.txt"), "w") as f:
            f.write("x")
        for kind, role, step in (("button", "button", {"do": "click"}),
                                 ("input", "textbox", {"do": "type", "text": "abc"}),
                                 ("file", "file", {"do": "upload", "files": ["up.txt"]})):
            with self.subTest(kind=kind):
                _, result, hits = self.one_step("scaled", kind, role, step)
                self.ok(result)
                self.assertEqual(set(hits), {"safe"})
        with self.subTest(kind="download"):
            tab = self.open("/s4-scaled-download")
            self.ok(self.wisp.call("download", tab=tab, ref=self.ref(tab, "button", "Safe"), timeout=6))
            self.assertEqual(self.hits(tab), ["safe"])

    def test_nested_scrolled_frames_and_the_same_spot_twice(self):
        tab = self.open("/s4-geometry")
        for name, word in (("Main", "main"), ("Leaf", "leaf")):
            with self.subTest(button=name):
                self.js(tab, "hits.length = 0; scrollTo(0, 0)")
                ref = self.ref(tab, "button", name)
                for _ in range(2):  # the second time the pointer does not have to move
                    self.ok(self.act(tab, {"do": "click", "ref": ref}))
                self.poll(lambda: len(self.hits(tab)) >= 2, "two clicks")
                self.assertEqual(self.hits(tab), [word, word])
        ref = self.ref(tab, "button", "Leaf")
        self.ok(self.act(tab, {"do": "click", "ref": ref}, {"do": "click", "ref": ref}))
        self.poll(lambda: len(self.hits(tab)) >= 4, "two more clicks")


if __name__ == "__main__":
    unittest.main()
