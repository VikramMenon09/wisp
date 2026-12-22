import os
import re
import signal
import subprocess
import time
import unittest

from wisp import WispCase

CRASHED = "page crashed; open a URL in this tab to restart it"
HUNG = "page is not responding; open a URL in this tab to restart it"


class EventsTest(WispCase):
    def ask(self, **args):
        tab = self.open("/dialogs")
        ref = self.ref(tab, "button", "Ask")
        started = time.monotonic()
        result = self.ok(self.act(tab, {"do": "click", "ref": ref}, **args))
        self.assertLess(time.monotonic() - started, 3)
        for line in ("dialog alert: hi", "dialog confirm: Delete it?", "dialog prompt: Name?"):
            self.assertIn(line, result.block_lines, result)
        return tab, result

    def test_dialogs(self):
        with self.subTest("default dismisses"):
            tab, result = self.ask()
            self.assertEqual(result.events, ["dialog alert -> ok", "dialog confirm -> dismissed",
                                             "dialog prompt -> dismissed"])
            self.assertEqual(self.js(tab, "return window.results"), {"c": False, "p": None})
        with self.subTest("accept with prompt_text"):
            tab, result = self.ask(dialog="accept", prompt_text="zed")
            self.assertEqual(result.events, ["dialog alert -> ok", "dialog confirm -> accepted",
                                             "dialog prompt -> accepted"])
            self.assertEqual(self.js(tab, "return window.results"), {"c": True, "p": "zed"})

    def test_beforeunload(self):
        tab = self.open("/beforeunload")
        self.click(tab, "button", "Touch")
        started = time.monotonic()
        result = self.ok(self.wisp.call("open", tab=tab, url=self.url("/b")))
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(result.head, f"tab={tab} status=200 url={self.url('/b')}")

    def test_popup(self):
        opener = self.open("/popup")
        for role, name in (("link", "Blank target"), ("button", "Window open")):
            with self.subTest(name=name):
                result = self.click(opener, role, name)
                popups = [m[1] for line in result.events if (m := re.fullmatch(r"popup: (t\d+)", line))]
                self.assertEqual(len(popups), 1, result)
                popup = popups[0]
                self.assertNotEqual(popup, opener)
                self.ok(self.wisp.call("wait", tab=popup, text="Popped page"))
                self.assertIn("# Popped page", self.read(popup).block_lines)
                listing = self.ok(self.wisp.call("tabs"))
                line = next(ln for ln in listing.lines if ln.startswith(popup + " "))
                self.assertEqual(line, f"{popup} status=200 url={self.url('/popped')} popup-of={opener}")
                self.assertIn("pop=yes", self.js(popup, "return document.cookie"))
                self.js(popup, f"document.cookie = 'back{popup}=1; path=/'")
                self.poll(lambda: f"back{popup}=1" in self.js(opener, "return document.cookie"),
                          "the popup's cookie to reach the opener")

    def test_popup_limit(self):
        self.close_tabs()
        opener = self.open("/popup")
        for pending in [self.wisp.start("open", url=self.url("/blank")) for _ in range(19)]:
            self.ok(pending.result())
        self.assertEqual(self.ok(self.wisp.call("tabs")).head, "tabs=20")
        self.assertError(self.wisp.call("open", url=self.url("/blank")),
                         "too many tabs (20); close one first")
        result = self.click(opener, "button", "Window open")
        self.assertIn("popup blocked: too many tabs", result.events, result)
        self.assertEqual(self.ok(self.wisp.call("tabs")).head, "tabs=20")

    def test_permissions(self):
        tab = self.open("/perm")
        started = time.monotonic()
        camera = self.js(tab, """
            if (!navigator.mediaDevices) return 'missing';
            try { await navigator.mediaDevices.getUserMedia({video: true}); return 'granted' }
            catch (e) { return e.name }""")
        self.assertIn(camera, ("NotAllowedError", "missing"))
        position = self.js(tab, """return await new Promise(done => navigator.geolocation.getCurrentPosition(
            () => done('granted'), e => done(e.code)))""")
        self.assertEqual(position, 1)
        self.assertLess(time.monotonic() - started, 8)

    def test_console(self):
        tab = self.open("/console")
        self.ok(self.wisp.call("wait", tab=tab, text="console ready"))
        result = self.ok(self.wisp.call("console", tab=tab))
        self.assertEqual(result.head, "messages=7 dropped=0", result)
        for line in ("[debug] d-msg", "[log] l-msg", "[info] i-msg", "[warn] w-msg", "[error] e-msg"):
            self.assertIn(line, result.block_lines, result)
        for needle in ("boom-uncaught", "boom-reject"):
            self.assertTrue(any(line.startswith("[error] ") and needle in line
                                for line in result.block_lines), result)
        self.assertEqual(self.ok(self.wisp.call("console", tab=tab)).head, "messages=0 dropped=0")

    def page_pid(self, wisp, tab):
        def latest():
            found = [m[1] for line in list(wisp.stderr_lines)
                     if (m := re.fullmatch(rf"wisp: tab {tab} pid (\d+)", line))]
            return int(found[-1]) if found else 0

        return self.poll(latest, f"the pid line for {tab} on stderr")

    def test_crash(self):
        wisp = self.spawn()  # its own stderr, so the pid can only be for our tab
        tab = self.open("/", wisp=wisp)
        pid = self.page_pid(wisp, tab)
        # Never kill anything that is not demonstrably a page process.
        self.assertGreater(pid, 1)
        command = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True,
                                 text=True, timeout=10).stdout.strip()
        self.assertIn("WebKit.WebContent", command)
        os.kill(pid, signal.SIGKILL)

        def crashed():
            result = wisp.call("read", tab=tab)
            return result if result.is_error else None

        self.assertError(self.poll(crashed, "read to report the crash"), CRASHED)
        listing = wisp.call("tabs")
        self.assertTrue(any(ln.startswith(tab + " ") and ln.endswith(" crashed") for ln in listing.lines),
                        listing)
        recovered = self.ok(wisp.call("open", tab=tab, url=self.url("/b")))
        self.assertEqual(recovered.head, f"tab={tab} status=200 url={self.url('/b')}")
        self.assertIn("page crashed", recovered.events, recovered)
        self.assertIn("# Second page", self.read(tab, wisp).block_lines)

    def test_hang(self):
        other = self.open("/")
        tab = self.open("/hang")

        def timed_out():  # the loop starts 200 ms after load, so an early call can still succeed
            result = self.wisp.call("js", tab=tab, code="return 1", timeout=1)
            return result if result.is_error else None

        self.assertError(self.poll(timed_out, "js to time out", timeout=20), "timed out after 1s")

        def read_fails():
            result = self.wisp.call("read", tab=tab)
            return result if result.is_error else None

        self.assertError(self.poll(read_fails, "read to fail", timeout=20), HUNG)
        started = time.monotonic()
        self.read(other)
        self.assertLess(time.monotonic() - started, 2)
        recovered = self.ok(self.wisp.call("open", tab=tab, url=self.url("/b")))
        self.assertEqual(recovered.head, f"tab={tab} status=200 url={self.url('/b')}")
        self.assertIn("# Second page", self.read(tab).block_lines)


if __name__ == "__main__":
    unittest.main()
