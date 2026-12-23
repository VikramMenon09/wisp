"""SPEC.md section 10, amendment 3: permission to start a click download belongs to one document."""
import os
import unittest

from wisp import WispCase


class DownloadRoundThreeTest(WispCase):
    def setUp(self):
        super().setUp()
        self.empty_folder()

    def empty_folder(self):
        for name in os.listdir(self.dir):
            os.unlink(os.path.join(self.dir, name))

    def hits(self, tab):
        return self.js(tab, "return hits")

    def files(self):
        found = {}
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), "rb") as handle:
                found[name] = handle.read()
        return found

    def refused(self, path, before=None, arrange=None):
        """Press Get in frame B; a different document then commits there and downloads."""
        tab = self.open(path)
        self.poll(lambda: "ready" in self.hits(tab), "the frame")
        if arrange:
            self.js(tab, arrange)
        ref = self.ref(tab, "button", "Get")
        if before:
            self.js(tab, before)
        result = self.wisp.call("download", tab=tab, ref=ref, timeout=3)
        # Proof that the attack happened at all: the press landed and the other document arrived.
        self.poll(lambda: {"pressed", "evil-committed"} <= set(self.hits(tab)), "the other document")
        self.assertEqual(self.files(), {}, result)
        self.assertTrue(result.is_error, result)
        hits = self.hits(tab)
        self.assertLess(hits.index("pressed"), hits.index("evil-committed"), hits)

    def pending(self, document):
        url = self.url(f"/later?ms=800&p={document}", "b")
        self.refused("/pending", before=f"f.src = '{url}'")

    def test_navigation_already_pending_then_a_link_download(self):
        self.pending("/evil-clicks")

    def test_navigation_already_pending_then_a_response_download(self):
        self.pending("/evil-goes")

    def test_frame_taken_elsewhere_after_the_press(self):
        self.refused("/taken-away")

    def test_frame_taken_back_in_history_after_the_press(self):
        # A second entry in the frame's history, so there is something to go back to.
        url = self.url("/later-button", "b")
        self.refused("/sent-back", arrange=f"await new Promise(done => {{ f.onload = done; f.src = '{url}' }})")

    def test_interim_page_taken_elsewhere(self):
        self.refused("/interim-taken")


if __name__ == "__main__":
    unittest.main()
