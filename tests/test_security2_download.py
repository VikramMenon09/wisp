"""SPEC.md section 9: a download saves what was asked for (amendments 2 and 4)."""
import os
import signal
import time
import unittest

from fixtures import FILE_BYTES, ZIP_BYTES
from wisp import WispCase

BLOCKED = "download blocked; use the download tool"


class DownloadRoundTwoTest(WispCase):
    def setUp(self):
        super().setUp()
        self.empty_folder()

    def empty_folder(self):
        for name in os.listdir(self.dir):
            os.unlink(os.path.join(self.dir, name))

    def hits(self, tab):
        return self.js(tab, "return hits")

    def open_ready(self, path):
        tab = self.open(path)
        self.poll(lambda: "ready" in self.hits(tab), "the child frame to load")
        return tab

    def download(self, tab, **args):
        return self.wisp.call("download", tab=tab, timeout=10, **args)

    def files(self):
        found = {}
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), "rb") as handle:
                found[name] = handle.read()
        return found

    def assertOnly(self, result, data):
        """Exactly the requested bytes were saved, once."""
        self.assertEqual(list(self.files().values()), [data], result)
        self.ok(result)

    def assertFrom(self, result, url):
        lines = result.block_lines
        self.assertEqual(len(lines), 2, result)
        self.assertEqual(lines[0], "file: " + os.path.join(self.dir, os.listdir(self.dir)[0]), result)
        self.assertEqual(lines[1], "from: " + url, result)

    # -- amendment 2: something moves under the pointer
    def trapped(self, kind, tag):
        tab = self.open(f"/download-trap?kind={kind}")
        ref = self.ref(tab, "button", "Own")
        result = self.download(tab, ref=ref)
        self.assertEqual(self.files(), {}, result)
        self.assertEqual(self.hits(tab), [], "the click landed")
        self.assertError(result, f"element {ref} is covered by another element ({tag})")

    def test_another_button_moved_under_the_pointer_is_not_clicked(self):
        self.trapped("button", "button")

    def test_a_cross_origin_frame_moved_under_the_pointer_is_not_clicked(self):
        self.trapped("frame", "iframe")

    def test_a_download_started_on_mousemove_is_not_accepted(self):
        """Nothing may be taken before the second check has passed."""
        tab = self.open("/click-on-move")
        result = self.download(tab, ref=self.ref(tab, "button", "Get"))
        self.assertOnly(result, b"REAL")

    # -- amendment 4: provenance
    def test_url_download_while_the_page_keeps_downloading(self):
        tab = self.open("/linkspam")
        for attempt in range(3):
            with self.subTest(attempt=attempt):
                self.empty_folder()
                url = self.url("/trusted.pdf", "b")
                result = self.download(tab, url=url)
                self.assertOnly(result, b"REAL")
                self.assertFrom(result, url)

    def test_direct_link_ref_download_while_the_page_keeps_downloading(self):
        tab = self.open("/linkspam")
        ref = self.ref(tab, "link", "Statement")
        for attempt in range(5):  # a narrow race; not every attempt can lose it
            with self.subTest(attempt=attempt):
                self.empty_folder()
                result = self.download(tab, ref=ref)
                self.assertOnly(result, b"REAL")
                self.assertFrom(result, self.url("/trusted.pdf"))

    def unrelated(self, path, mode="once"):
        tab = self.open_ready(path)
        if mode != "once":
            self.js(tab, f"window.mode='{mode}'")
        result = self.download(tab, ref=self.ref(tab, "button", "Get"))
        return tab, result

    def assert_evil_cancelled(self, tab, result):
        self.assertOnly(result, b"REAL")
        later = self.ok(self.wisp.call("wait", tab=tab, ms=1))
        self.assertIn(BLOCKED, result.events + later.events, f"{result}\n{later}")

    def test_click_download_ignores_another_frames_download(self):
        tab, result = self.unrelated("/click-other-frame")
        self.assert_evil_cancelled(tab, result)
        self.assertFrom(result, self.url("/trusted.pdf"))

    def test_click_download_ignores_another_frame_that_keeps_downloading(self):
        tab, result = self.unrelated("/click-other-frame", "spam")
        self.assert_evil_cancelled(tab, result)

    def test_click_download_in_a_frame_ignores_the_top_pages_download(self):
        tab, result = self.unrelated("/click-in-frame")
        self.assert_evil_cancelled(tab, result)
        self.assertFrom(result, self.url("/trusted.pdf", "b"))

    def test_click_download_ignores_a_popup_opened_before_the_click(self):
        tab = self.open("/old-popup")
        self.click(tab, "button", "Open")
        result = self.download(tab, ref=self.ref(tab, "button", "Get"))
        self.assertOnly(result, b"REAL")

    # -- the right thing still happens
    def test_target_blank_link(self):
        tab = self.open("/linkspam")
        self.js(tab, "for(let i=1;i<10000;i++)clearInterval(i)")
        result = self.download(tab, ref=self.ref(tab, "link", "New tab"))
        self.assertOnly(result, b"REAL")
        self.assertFrom(result, self.url("/trusted.pdf"))

    def test_popup_opened_by_the_clicked_button(self):
        tab = self.open("/click-downloads")
        result = self.download(tab, ref=self.ref(tab, "button", "Popup"))
        self.assertOnly(result, ZIP_BYTES)
        self.assertFrom(result, self.url("/zip"))

    def test_time_in_which_wisp_itself_was_stopped_does_not_count(self):
        """macOS can block Wisp for over 5 s while WebKit opens a popup. The download that then arrives is still accepted."""
        tab = self.open("/click-downloads")
        ref = self.ref(tab, "button", "Redirect")
        seen = len(self.fx.requests("/trusted.pdf"))
        pending = self.wisp.start("download", tab=tab, ref=ref, timeout=20)
        self.poll(lambda: len(self.fx.requests("/trusted.pdf")) > seen, "the click to reach the server")
        self.wisp.proc.send_signal(signal.SIGSTOP)  # our own child
        try:
            time.sleep(5.5)
        finally:
            self.wisp.proc.send_signal(signal.SIGCONT)
        self.assertOnly(pending.result(), b"REAL")

    def test_redirected_downloads_report_the_final_url(self):
        tab = self.open("/click-downloads")
        cases = (("url", {"url": self.url("/redir?to=" + self.url("/file.txt", "b"))}, self.url("/file.txt", "b"), FILE_BYTES),
                 ("direct link", {"ref": self.ref(tab, "link", "Moved")}, self.url("/file.txt"), FILE_BYTES),
                 ("click", {"ref": self.ref(tab, "button", "Redirect")}, self.url("/trusted.pdf"), b"REAL"))
        for label, args, final, data in cases:
            with self.subTest(label):
                self.empty_folder()
                result = self.download(tab, **args)
                self.assertOnly(result, data)
                self.assertFrom(result, final)

    def test_from_line_has_no_credentials(self):
        tab = self.open("/")
        plain = self.url("/file.txt")
        secret = plain.replace("://", "://someone:s3kretpass@")
        for label, url in (("requested url", secret), ("redirect target", self.url("/redir?to=" + secret))):
            with self.subTest(label):
                self.empty_folder()
                result = self.download(tab, url=url)
                self.assertOnly(result, FILE_BYTES)
                self.assertNotIn("s3kretpass", result.text)
                self.assertFrom(result, plain)

    def test_from_line_is_cut(self):
        tab = self.open("/")
        url = self.url("/file.txt?pad=" + "p" * 2000)
        result = self.download(tab, url=url)
        self.assertOnly(result, FILE_BYTES)
        line = result.block_lines[-1]
        self.assertTrue(line.startswith("from: " + url[:400]), line)
        self.assertLessEqual(len(line), len("from: ") + 500)


if __name__ == "__main__":
    unittest.main()
