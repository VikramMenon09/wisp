"""SPEC.md section 11, items 5 and 8: about:blank inherits no permission; a save error names no file."""
import os
import unittest

from wisp import WispCase


class DownloadFourTest(WispCase):
    def setUp(self):
        super().setUp()
        for name in os.listdir(self.dir):
            os.unlink(os.path.join(self.dir, name))

    def files(self):
        out = {}
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), "rb") as f:
                out[name] = f.read()
        return out

    def click_download(self, path, timeout):
        tab = self.open(path)
        self.poll(lambda: '"Get"' in self.read(tab).text, "the button")
        result = self.wisp.call("download", tab=tab, ref=self.ref(tab, "button", "Get"), timeout=timeout)
        return result, self.js(tab, "return hits")

    def test_about_blank_set_before_the_slow_page_commits(self):
        result, hits = self.click_download("/s4-landing", 4)
        self.assertIn("blank", hits, result)
        self.assertNotIn("slow-committed", hits, "the slow page committed first, so this run proved nothing")
        self.assertEqual(self.files(), {}, result)
        self.assertTrue(result.is_error, result)

    def test_slow_page_the_click_led_to(self):
        result, _ = self.click_download("/s4-slow-genuine", 10)
        self.ok(result)
        self.assertEqual(list(self.files().values()), [b"REAL"], result)

    def test_save_error_names_no_file(self):
        tab = self.open("/")
        pending = self.wisp.start("download", tab=tab, url=self.url("/s4-half.pdf"), timeout=10)
        self.poll(lambda: os.listdir(self.dir), "the download to start")
        os.chmod(self.dir, 0o500)  # our own temporary folder: the finished file cannot be renamed
        try:
            result = pending.result(15)
        finally:
            os.chmod(self.dir, 0o700)
        self.assertTrue(result.is_error, result)
        outside = result.text.replace(result.block, "") if result.block else result.text
        self.assertNotIn("s4-private-name", outside)

    def test_downloads_are_saved_under_free_names(self):
        tab = self.open("/")
        for _ in range(2):
            self.ok(self.wisp.call("download", tab=tab, url=self.url("/s4-half.pdf"), timeout=10))
        self.assertEqual(sorted(self.files()), ["s4-private-name-1.pdf", "s4-private-name.pdf"])


if __name__ == "__main__":
    unittest.main()
