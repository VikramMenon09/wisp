"""SPEC.md section 9: uploads go where the step said (amendments 1 and 3)."""
import os
import unittest

from wisp import WispCase

OTHER_FRAME = "file chooser dismissed; another frame opened it"


class UploadRoundTwoTest(WispCase):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.dir, "a.txt"), "w") as handle:
            handle.write("alpha")

    def hits(self, tab):
        return self.js(tab, "return hits")

    def open_ready(self, path):
        """Open a fixture and wait until its child frame has loaded."""
        tab = self.open(path)
        self.poll(lambda: "ready" in self.hits(tab), "the child frame to load")
        return tab

    def upload(self, tab, ref, *before):
        return self.act(tab, *before, {"do": "upload", "ref": ref, "files": ["a.txt"]})

    # -- amendment 1: something moves under the pointer
    def trapped(self, kind, tag):
        tab = self.open(f"/upload-trap?kind={kind}")
        if kind == "frame":
            self.poll(lambda: "ready" in self.hits(tab), "the child frame to load")
        ref = self.ref(tab, "file", "Own")
        result = self.upload(tab, ref)
        # Disk side first: neither place may have a file, and nothing may have been pressed.
        self.assertEqual([h for h in self.hits(tab) if h != "ready"], [], result)
        self.assertEqual(self.js(tab, "return own.files.length"), 0)
        self.assertError(result, f"step 1 (upload): element {ref} is covered by another element ({tag})")

    def test_another_input_moved_under_the_pointer_gets_no_file(self):
        self.trapped("input", "input")

    def test_a_cross_origin_frame_moved_under_the_pointer_gets_no_file(self):
        self.trapped("frame", "iframe")

    # -- amendment 3: another frame opens a chooser while the step runs
    def assert_only_own_input_got_the_file(self, tab, result):
        self.ok(result)
        self.poll(lambda: {"own-got", "ad-got"} & set(self.hits(tab)), "a file to arrive")
        hits = self.hits(tab)
        self.assertNotIn("ad-got", hits, f"the other frame received the file\n{result.text}")
        self.assertIn("own-got", hits)
        self.assertIn(OTHER_FRAME, result.events, result)
        self.assertIn('files "a.txt"', result.block, result)

    def test_frame_retrying_after_an_earlier_click_in_it_gets_no_file(self):
        """Frame B holds a user gesture from a click in the step before and keeps asking."""
        tab = self.open_ready("/two-choosers")
        text = self.read(tab).text
        result = self.upload(tab, self.wisp.ref(text, "button", "Choose"),
                             {"do": "click", "ref": self.wisp.ref(text, "button", "Ad")})
        self.assert_only_own_input_got_the_file(tab, result)

    def test_frame_asked_to_open_inside_the_upload_gesture_gets_no_file(self):
        tab = self.open_ready("/relay-chooser")
        result = self.upload(tab, self.ref(tab, "button", "Choose"))
        self.assert_only_own_input_got_the_file(tab, result)

    def test_chooser_asked_for_while_another_frames_is_open_still_gets_the_file(self):
        tab = self.open_ready("/chooser-race")
        result = self.upload(tab, self.ref(tab, "button", "Choose"))
        self.assert_only_own_input_got_the_file(tab, result)
        self.assertEqual(self.hits(tab).count("own-clicked"), 1, "the page saw a second click")

    # -- the right thing still happens
    def test_visible_input_label_hidden_input_and_frame_input(self):
        tab = self.open_ready("/upload-places")
        text = self.read(tab).text
        hidden = [ln.split("]")[0][1:] for ln in text.split("\n") if ln.endswith(" hidden") and " file " in ln]
        self.assertEqual(len(hidden), 1, text)
        places = (("visible input", self.wisp.ref(text, "file", "Visible"), "vis-got:1"),
                  ("label", self.wisp.ref(text, "clickable", "Pick a file"), "lab-got:1"),
                  ("hidden input", hidden[0], "lab-got:1"),
                  ("input in a cross-origin frame", self.wisp.ref(text, "file", "In frame"), "frame-got:1"))
        for label, ref, expected in places:
            with self.subTest(label):
                self.js(tab, "hits.length=0; lab.value=''")
                self.ok(self.upload(tab, ref))
                self.poll(lambda: expected in self.hits(tab), expected)


if __name__ == "__main__":
    unittest.main()
