"""SPEC.md section 10, amendment 3: "starting soon" pages that the click led to still download."""
import unittest

from fixtures import ZIP_BYTES
import test_security3_download as refusals
from wisp import WispCase


class InterimTest(WispCase):
    empty_folder = refusals.DownloadRoundThreeTest.empty_folder
    hits = refusals.DownloadRoundThreeTest.hits
    files = refusals.DownloadRoundThreeTest.files

    def setUp(self):
        super().setUp()
        self.empty_folder()

    def saved(self, tab, name, data):
        self.empty_folder()
        result = self.wisp.call("download", tab=tab, ref=self.ref(tab, "button", name), timeout=10)
        self.assertEqual(list(self.files().values()), [data], result)
        self.ok(result)

    def test_interim_pages_the_click_led_to(self):
        tab = self.open("/interim")
        for name, data in (("Response", ZIP_BYTES), ("Link", b"REAL"), ("Meta", b"REAL"),
                           ("Chain", ZIP_BYTES), ("Popup", ZIP_BYTES)):
            with self.subTest(name):
                if name != "Popup":
                    self.ok(self.wisp.call("open", tab=tab, url=self.url("/interim")))
                else:
                    tab = self.open("/interim")
                self.saved(tab, name, data)

    def test_interim_pages_inside_a_frame(self):
        for path, data in (("/interim-framed-response", ZIP_BYTES), ("/interim-framed-link", b"REAL")):
            with self.subTest(path):
                tab = self.open(path)
                self.poll(lambda: "ready" in self.hits(tab), "the frame")
                self.saved(tab, "Get", data)


if __name__ == "__main__":
    unittest.main()
