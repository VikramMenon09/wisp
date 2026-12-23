"""SPEC.md section 10, amendment 1: what a profile holds survives quitting."""
import json
import os
import secrets
import signal
import subprocess
import time
import unittest

from fixtures import Fixtures
from wisp import BINARY, Wisp

# 8 rounds miss a 50% loss less than 1% of the time.
ROUNDS = 8

# Returns only once all three writes are done, so "a tool call has returned" holds for each.
STORE = """const v = '%s';
document.cookie = 'mark=' + v + '; path=/; max-age=3600';
await new Promise((done, fail) => { const open = indexedDB.open('wisp-test', 1);
  open.onupgradeneeded = () => open.result.createObjectStore('s');
  open.onerror = () => fail(open.error);
  open.onsuccess = () => { const t = open.result.transaction('s', 'readwrite'); t.objectStore('s').put(v, 'mark');
    t.oncomplete = done; t.onerror = () => fail(t.error); }; });
// Written last, with nothing awaited after it, and large: a small write after a slow one is usually
// flushed in time, and the old build then loses only a few rounds in 20. This one it loses nearly always.
for (let i = 0; i < 300; i++) localStorage.setItem('fill' + i, v + 'x'.repeat(2000));
localStorage.setItem('mark', v);
return 1"""
LOAD = """const idb = await new Promise(done => { const open = indexedDB.open('wisp-test', 1);
  open.onupgradeneeded = () => open.result.createObjectStore('s');
  open.onsuccess = () => { const get = open.result.transaction('s').objectStore('s').get('mark');
    get.onsuccess = () => done(get.result ?? null); }; });
return [document.cookie, localStorage.getItem('mark'), idb]"""


def stored(value):
    return ["mark=" + value, value, value]


class QuitCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixtures()
        cls.addClassCleanup(cls.fx.close)

    def setUp(self):
        self.profile = f"test-{os.getpid()}-{secrets.token_hex(4)}"
        # Registered first, so it runs after every Wisp of this test has exited, pass or fail.
        self.addCleanup(self.delete_profile)

    def delete_profile(self):
        done = subprocess.run([BINARY, "--delete-profile", self.profile], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)

    def spawn(self):
        wisp = Wisp()
        self.addCleanup(wisp.close)
        return wisp

    def open(self, wisp, profile=True, path="/blank"):
        result = wisp.call("open", url=self.fx.a + path, **({"profile": self.profile} if profile else {}))
        self.assertFalse(result.is_error, result)
        return result.tab

    def js(self, wisp, tab, code):
        result = wisp.call("js", tab=tab, code=code)
        self.assertFalse(result.is_error, result)
        return result.block

    def load(self, wisp, tab):
        return json.loads(self.js(wisp, tab, LOAD))

    def quit(self, wisp, how):
        """Ask Wisp to quit and return how long it took; it must be within 3 s."""
        started = time.monotonic()
        if how == "stdin":
            wisp.proc.stdin.close()
        else:
            wisp.proc.send_signal(how)  # our own child, by its pid
        try:
            wisp.proc.wait(3)
        except subprocess.TimeoutExpired:
            self.fail(f"Wisp was still running 3 s after {getattr(how, 'name', how)}")
        return time.monotonic() - started

    def survives(self, how):
        """Save, quit at once, reopen, over and over; every round must find the round before."""
        lost, previous = [], None
        for number in range(ROUNDS + 1):
            wisp = self.spawn()
            tab = self.open(wisp)  # straight after the last one exited: the profile must be free
            if previous:
                found = self.load(wisp, tab)
                lost += [f"round {number}: {kind} lost ({got!r}, saved {want!r})" for kind, got, want
                         in zip(("cookie", "localStorage", "IndexedDB"), found, stored(previous)) if got != want]
            if number == ROUNDS:
                break
            previous = f"r{number}"
            self.js(wisp, tab, STORE % previous)
            self.quit(wisp, how)
        self.assertEqual(lost, [], f"{len(lost)} losses in {ROUNDS} rounds")


class ClosedStdinTest(QuitCase):
    def test_storage_survives_closing_stdin(self):
        self.survives("stdin")


if __name__ == "__main__":
    unittest.main()
