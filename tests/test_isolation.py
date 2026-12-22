import os
import secrets
import subprocess
import time
import unittest

from wisp import BINARY, WispCase

STORE = "document.cookie = 'mark=%s; path=/; max-age=3600'; localStorage.setItem('mark', '%s')"
LOAD = "return [document.cookie, localStorage.getItem('mark')]"


class IsolationTest(WispCase):
    def stored(self, tab, wisp=None):
        return self.js(tab, LOAD, wisp=wisp)

    def test_private_by_default(self):
        one = self.open("/")
        self.js(one, STORE % ("p1", "p1"))
        self.assertEqual(self.stored(one), ["mark=p1", "p1"])
        self.assertEqual(self.stored(self.open("/")), ["", None])

    def test_session_shared(self):
        one = self.open("/", session="alpha")
        self.js(one, STORE % ("s1", "s1"))
        self.assertEqual(self.stored(self.open("/", session="alpha")), ["mark=s1", "s1"])
        self.assertEqual(self.stored(self.open("/", session="beta")), ["", None])
        self.assertEqual(self.stored(self.open("/")), ["", None])

    def test_parallel(self):
        waiting, loading, reading = self.open("/"), self.open("/"), self.open("/b")
        wait = self.wisp.start("wait", tab=waiting, ms=5000)
        load = self.wisp.start("open", tab=loading, url=self.url("/slow?ms=5000"))
        started = time.monotonic()
        for _ in range(10):
            self.read(reading)
        self.assertLess(time.monotonic() - started, 3)
        self.assertFalse(wait.done(), "the wait ended early")
        self.assertFalse(load.done(), "the slow load ended early")
        self.ok(wait.result())
        self.ok(load.result())

    def test_parallel_typing(self):
        texts = ["abcdefghij" * 20, "0123456789" * 20]
        tabs = [self.open("/type"), self.open("/type")]
        refs = [self.ref(tab, "textbox", "Long") for tab in tabs]
        pending = [self.wisp.start("act", tab=tab, steps=[{"do": "type", "ref": ref, "text": text}])
                   for tab, ref, text in zip(tabs, refs, texts)]
        for call in pending:
            self.ok(call.result())
        for tab, text in zip(tabs, texts):
            self.assertEqual(self.js(tab, "return document.getElementById('long').value"), text)

    def delete_profile(self, name):
        return subprocess.run([BINARY, "--delete-profile", name], capture_output=True, text=True,
                              timeout=30, env={**os.environ, "WISP_DIR": self.dir})

    def test_profile(self):
        name = f"test-{os.getpid()}-{secrets.token_hex(4)}"
        # Registered first, so it runs after every Wisp of this test has exited.
        self.addCleanup(self.delete_profile, name)
        first = self.spawn()
        tab = self.open("/", wisp=first, profile=name)
        self.js(tab, STORE % ("kept", "kept"), wisp=first)
        twin = self.open("/", wisp=first, profile=name)  # one process may use it twice
        self.assertEqual(self.stored(twin, first), ["mark=kept", "kept"])

        second = self.spawn()
        self.assertError(second.call("open", url=self.url("/"), profile=name),
                         f'profile "{name}" is in use by another Wisp process')
        first.close()

        restarted = self.spawn()
        again = self.open("/", wisp=restarted, profile=name)
        self.assertEqual(self.stored(again, restarted), ["mark=kept", "kept"])
        restarted.close()

        deleted = self.delete_profile(name)
        self.assertEqual((deleted.returncode, deleted.stdout.strip()),
                         (0, f"deleted profile {name}"), deleted.stderr)
        after = self.spawn()
        empty = self.open("/", wisp=after, profile=name)
        self.assertEqual(self.stored(empty, after), ["", None])


if __name__ == "__main__":
    unittest.main()
