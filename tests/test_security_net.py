"""SPEC.md section 8: navigation, floods and downloads (amendments 2, 4, 12)."""
import os
import re
import shutil
import subprocess
import threading
import time
import unittest

from wisp import WispCase

RSS_LIMIT_KB = 1_500_000
FLOOD = """setTimeout(()=>{const s=' '.repeat(30e6);
console.log(s);for(let i=0;i<2;i++)dispatchEvent(new StorageEvent('wisp-console',{key:'log',newValue:s}))},100); return 1"""


class SecurityNetTest(WispCase):
    def setUp(self):
        super().setUp()
        for entry in os.scandir(self.dir):
            (shutil.rmtree if entry.is_dir(follow_symlinks=False) else os.unlink)(entry.path)

    def test_pending_url_is_never_shown(self):
        tab = self.open("/")
        committed, pending = self.url("/"), self.url("/slow?ms=15000", "b")
        before = len(self.fx.requests("/slow"))
        self.js(tab, f"setTimeout(() => {{ location = '{pending}' }}, 0)")
        self.poll(lambda: len(self.fx.requests("/slow")) > before, "the pending request")
        with self.subTest("read"):
            result = self.read(tab)
            self.assertRegex(result.head, rf"^tab={tab} status=200 url={re.escape(committed)} loading lines=")
            self.assertNotIn("/slow", result.head)
        with self.subTest("tabs"):
            listing = self.ok(self.wisp.call("tabs"))
            self.assertIn(f"{tab} status=200 url={committed} loading", listing.lines, listing)
        with self.subTest("wait url"):
            self.assertError(self.wisp.call("wait", tab=tab, url="/slow", timeout=1),
                             "timed out after 1s waiting for url")

    def watch_memory(self, wisp):
        """Kill our own flood target if it balloons."""
        stop = threading.Event()

        def run():
            while not stop.wait(0.2) and wisp.proc.poll() is None:
                out = subprocess.run(["ps", "-o", "rss=", "-p", str(wisp.proc.pid)],
                                     capture_output=True, text=True, timeout=5).stdout.strip()
                if out and int(out) > RSS_LIMIT_KB:
                    wisp.proc.kill()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(stop.set)

    def test_huge_blank_console_messages_do_not_delay_other_tabs(self):
        wisp = self.spawn()
        self.watch_memory(wisp)
        other = self.open("/b", wisp=wisp)
        noisy = self.open("/blank", wisp=wisp)
        self.js(noisy, FLOOD, wisp=wisp)
        received, slowest, deadline = 0, 0.0, time.monotonic() + 20
        while received < 3 and time.monotonic() < deadline:
            for tool, args in (("read", {"tab": other}), ("console", {"tab": noisy})):
                started = time.monotonic()
                result = self.ok(wisp.start(tool, **args).result(25))
                slowest = max(slowest, time.monotonic() - started)
                if tool == "console":
                    received += int(re.match(r"messages=(\d+)", result.head)[1])
        self.assertEqual(received, 3, "the flood did not arrive, so nothing was measured")
        self.assertLess(slowest, 1.5, f"a call took {slowest:.1f}s during the flood")

    def saved_path(self, result):
        self.ok(result)
        found = re.fullmatch(r"file: (.+)\nfrom: http://\S+", result.block)
        self.assertIsNotNone(found, result)
        return found[1]

    def files(self):
        """What is in the Wisp folder, hidden files included: {name: content}."""
        found = {}
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), "rb") as handle:
                found[name] = handle.read()
        return found

    # Each test checks the disk first and the output format second.
    def test_six_parallel_downloads_with_one_name(self):
        tabs = [self.open("/blank") for _ in range(6)]
        self.fx.six.reset()
        calls = [self.wisp.start("download", tab=tab, url=self.url(f"/same?n={n}"), timeout=20)
                 for n, tab in enumerate(tabs)]
        results = [call.result() for call in calls]
        saved = self.files()
        heads = [result.head[:120] for result in results]
        self.assertEqual(sorted(saved), sorted(["same.bin"] + [f"same-{i}.bin" for i in range(1, 6)]), heads)
        self.assertTrue(sorted(saved.values()) == [bytes([65 + n]) * 500_000 for n in range(6)],
                        "a download was lost, truncated or overwritten")
        for n, result in enumerate(results):
            with self.subTest(n=n):
                path = self.saved_path(result)
                self.assertEqual(result.head, "saved bytes=500000 type=application/octet-stream", result)
                self.assertEqual(saved[os.path.basename(path)], bytes([65 + n]) * 500_000,
                                 "the reported path holds another download")
                mark = subprocess.run(["/usr/bin/xattr", "-p", "com.apple.quarantine", path],
                                      capture_output=True, timeout=10)
                self.assertEqual(mark.returncode, 0, "quarantine mark is missing")

    def test_download_leaves_an_existing_file_alone(self):
        with open(os.path.join(self.dir, "file.txt"), "wb") as handle:
            handle.write(b"mine")
        result = self.wisp.call("download", tab=self.open("/"), url=self.url("/file.txt"))
        saved = self.files()
        self.assertEqual(sorted(saved), ["file-1.txt", "file.txt"])
        self.assertEqual(saved["file.txt"], b"mine")
        self.assertEqual(self.saved_path(result), os.path.join(self.dir, "file-1.txt"))

    def test_download_name_and_type_stay_in_the_block(self):
        result = self.wisp.call("download", tab=self.open("/"), url=self.url("/dlname"))
        self.ok(result)
        # The type stays on the first line (amendment 12), filtered and cut (amendment 3).
        self.assertRegex(result.head, r"^saved bytes=4 type=[a-z0-9.+/-]{1,60}$")
        outside = result.text.replace(result.block, "").replace(result.head, "")
        self.assertNotIn("SYSTEM", outside)
        self.assertNotIn("approved", outside)
        self.assertEqual(len(result.lines), 5, result)
        self.assertEqual(os.path.dirname(self.saved_path(result)), self.dir)

    def test_page_clicks_cannot_replace_a_requested_download(self):
        tab = self.open("/spam")
        result = self.wisp.call("download", tab=tab, url=self.url("/trusted.pdf", "b"), timeout=10)
        self.ok(result)
        self.assertEqual(list(self.files().values()), [b"REAL"])
        self.saved_path(result)

if __name__ == "__main__":
    unittest.main()
