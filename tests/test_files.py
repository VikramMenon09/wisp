import os
import re
import shutil
import unittest

from fixtures import FILE_BYTES, ZIP_BYTES
from wisp import WispCase


class FilesTest(WispCase):
    def setUp(self):
        super().setUp()
        # Every test starts with an empty Wisp folder.
        for entry in os.scandir(self.dir):
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)

    def put(self, path, data):
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def contents(self, path):
        with open(path, "rb") as handle:
            return handle.read()

    def upload(self, tab, ref, *files):
        return self.act(tab, {"do": "upload", "ref": ref, "files": list(files)})

    def test_upload(self):
        self.put(os.path.join(self.dir, "a.txt"), b"alpha")
        self.put(os.path.join(self.dir, "b.txt"), b"bravo")
        tab = self.open("/upload")
        text = self.read(tab).text
        single = self.wisp.ref(text, "file", "Single")
        many = self.wisp.ref(text, "file", "Many")
        button = self.wisp.ref(text, "button", "Choose")
        for label, ref, files, ident in (
                ("visible input", single, ["a.txt"], "one"),
                ("hidden input behind a button", button, ["b.txt"], "hid"),
                ("multiple files", many, ["a.txt", "b.txt"], "many")):
            with self.subTest(label):
                result = self.ok(self.upload(tab, ref, *files))
                self.assertIn("1: files " + ", ".join(f'"{f}"' for f in files), result.block_lines, result)
                self.assertEqual(self.js(tab, f"return got.{ident}"), files)
                self.assertEqual(
                    self.js(tab, f"return await document.getElementById('{ident}').files[0].text()"),
                    {"a.txt": "alpha", "b.txt": "bravo"}[files[0]])
        with self.subTest("two files to a single input"):
            self.assertError(self.upload(tab, single, "a.txt", "b.txt"),
                             "step 1 (upload): this input accepts one file")
            self.assertEqual(self.js(tab, "return got.one"), ["a.txt"])

    def test_upload_escapes(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside, exist_ok=True)
        secret = self.put(os.path.join(outside, "secret.txt"), b"SECRET")
        self.put(os.path.join(self.tmp, "x"), b"SECRET")
        os.symlink(secret, os.path.join(self.dir, "link.txt"))
        os.symlink(outside, os.path.join(self.dir, "dirlink"))
        os.mkdir(os.path.join(self.dir, "sub"))
        tab = self.open("/upload")
        ref = self.ref(tab, "file", "Single")
        for name in ("../x", secret, "link.txt", "dirlink/secret.txt"):
            with self.subTest(name=name):
                self.assertError(self.upload(tab, ref, name),
                                 f'step 1 (upload): "{name}" is outside the Wisp folder {self.dir}')
        with self.subTest("a directory"):  # the spec does not say which message
            result = self.upload(tab, ref, "sub")
            self.assertTrue(result.is_error, result)
            self.assertTrue(result.head.startswith("error: step 1 (upload): "), result)
        with self.subTest("missing file"):
            self.assertError(self.upload(tab, ref, "nope.txt"),
                             f'step 1 (upload): no such file "nope.txt" in {self.dir}')
        self.assertEqual(self.js(tab, "return [changes, document.getElementById('one').files.length]"), [0, 0])

    def download(self, tab, **args):
        return self.wisp.call("download", tab=tab, **args)

    def assertSaved(self, result, name, data, kind, url):
        self.ok(result)
        path = os.path.join(self.dir, name)
        self.assertEqual(result.head, f"saved bytes={len(data)} type={kind}", result)
        self.assertEqual(result.block_lines, [f"file: {path}", f"from: {url}"], result)
        self.assertEqual(len(result.lines), 5, result)
        self.assertEqual(self.contents(path), data)

    def test_download_url_and_ref(self):
        tab = self.open("/cookie?set=sess42", session="dl")
        self.ok(self.wisp.call("open", tab=tab, url=self.url("/dl")))
        before = len(self.fx.requests("/file.txt"))
        url = self.url("/file.txt")
        self.assertSaved(self.download(tab, url=url), "file.txt", FILE_BYTES, "text/plain", url)
        self.assertSaved(self.download(tab, url=url), "file-1.txt", FILE_BYTES, "text/plain", url)
        ref = self.ref(tab, "link", "Get file")
        self.assertSaved(self.download(tab, ref=ref), "file-2.txt", FILE_BYTES, "text/plain", url)
        cookies = self.fx.requests("/file.txt")[before:]
        self.assertEqual(len(cookies), 3)
        for cookie in cookies:
            self.assertIn("sid=sess42", cookie)

    def test_download_name(self):
        tab = self.open("/")
        result = self.ok(self.download(tab, url=self.url("/zip")))
        self.assertEqual(result.head, f"saved bytes={len(ZIP_BYTES)} type=application/zip", result)
        saved = re.fullmatch(r"file: (.+)\nfrom: " + re.escape(self.url("/zip")), result.block)
        self.assertIsNotNone(saved, result)
        folder, name = os.path.split(saved[1])
        self.assertEqual(folder, self.dir)
        self.assertFalse(name.startswith("."), name)
        self.assertRegex(name, r"^[\w.\- ()]+\.zip$")
        self.assertEqual(os.listdir(self.dir), [name])
        self.assertEqual(self.contents(saved[1]), ZIP_BYTES)

    def test_download_symlink(self):
        target = os.path.join(self.tmp, "not-to-be-written")
        link = os.path.join(self.dir, "file.txt")
        os.symlink(target, link)
        tab = self.open("/")
        self.assertSaved(self.download(tab, url=self.url("/file.txt")), "file-1.txt", FILE_BYTES,
                         "text/plain", self.url("/file.txt"))
        self.assertFalse(os.path.lexists(target), "the dangling symlink was followed")
        self.assertEqual(os.readlink(link), target)

    def test_page_download_blocked(self):
        tab = self.open("/dl")
        result = self.click(tab, "link", "Get attachment")
        self.assertIn("download blocked; use the download tool", result.events, result)
        self.assertEqual(result.head, f"tab={tab} status=200 url={self.url('/dl')} steps=1/1")
        self.assertEqual(os.listdir(self.dir), [])

    def test_download_errors(self):
        tab = self.open("/")
        self.assertError(self.download(tab, url=self.url("/status/404")), "download failed: HTTP 404")
        for args in ({}, {"url": self.url("/file.txt"), "ref": "1.1"}):
            with self.subTest(args=sorted(args)):
                self.assertError(self.download(tab, **args), "give exactly one of url or ref")
        self.assertEqual(os.listdir(self.dir), [])


if __name__ == "__main__":
    unittest.main()
