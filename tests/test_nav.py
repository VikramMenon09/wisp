import socket
import time
import unittest

from wisp import WispCase


class NavTest(WispCase):
    def nav(self, **args):
        return self.wisp.call("open", **args)

    def assertPage(self, result, path, title):
        self.ok(result)
        self.assertRegex(result.head, rf"^tab=t\d+ status=(200|-) url={self.url(path)}$")
        self.assertEqual(result.block_lines[0], f"title: {title}", result)

    def test_open_and_history(self):
        first = self.ok(self.nav(url=self.url("/")))
        tab = first.tab
        self.assertEqual(first.head, f"tab={tab} status=200 url={self.url('/')}")
        self.assertPage(self.nav(tab=tab, url=self.url("/b")), "/b", "Second")
        self.assertPage(self.nav(tab=tab, action="back"), "/", "Home")
        self.assertPage(self.nav(tab=tab, action="forward"), "/b", "Second")
        reloaded = self.nav(tab=tab, action="reload")
        self.assertPage(reloaded, "/b", "Second")
        self.assertIn(" status=200 ", reloaded.head)
        self.assertError(self.nav(tab=tab, action="forward"), "cannot go forward")

    def test_status_and_types(self):
        with self.subTest("404"):
            result = self.ok(self.nav(url=self.url("/status/404")))
            self.assertEqual(result.head, f"tab={result.tab} status=404 url={self.url('/status/404')}")
            self.assertEqual(result.block_lines[0], "title: Not here")
        with self.subTest("json"):
            result = self.ok(self.nav(url=self.url("/json")))
            self.assertEqual(result.head,
                             f"tab={result.tab} status=200 url={self.url('/json')} type=application/json")
        with self.subTest("pdf"):
            result = self.ok(self.nav(url=self.url("/pdf")))
            self.assertEqual(result.head,
                             f"tab={result.tab} status=200 url={self.url('/pdf')} type=application/pdf")
            self.assertIn("note: read cannot see PDF text; use screenshot or download", result.events)
        with self.subTest("auth"):
            started = time.monotonic()
            result = self.ok(self.nav(url=self.url("/auth")))
            self.assertLess(time.monotonic() - started, 8)
            self.assertEqual(result.head, f"tab={result.tab} status=401 url={self.url('/auth')}")

    def test_failures(self):
        with self.subTest("closed port"):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            result = self.nav(url=f"http://127.0.0.1:{port}/")
            self.assertTrue(result.is_error, result)
            self.assertTrue(result.head.startswith("error: load failed: NSURLErrorDomain -1004: "), result)
        with self.subTest("timeout"):
            self.assertError(self.nav(url=self.url("/slow?ms=5000"), timeout=1),
                             "timed out after 1s waiting for a response")
        with self.subTest("self-signed"):
            secure = self.fx.https()
            if secure is None:
                self.skipTest("/usr/bin/openssl is missing")
            self.assertError(self.nav(url=secure + "/"),
                             "TLS error: NSURLErrorDomain -1202: certificate not trusted; "
                             "Wisp does not bypass this")

    def test_failed_new_tab_is_closed(self):
        result = self.nav(url=self.url("/slow?ms=5000"), timeout=1)
        self.assertTrue(result.is_error, result)
        self.assertEqual(self.ok(self.wisp.call("tabs")).text, "tabs=0")

    def test_blocked_schemes(self):
        for url, scheme in (("file:///etc/hosts", "file"), ("javascript:1", "javascript"),
                            ("data:text/html,x", "data"), ("ftp://x", "ftp")):
            with self.subTest(url=url):
                self.assertError(self.nav(url=url),
                                 f'blocked scheme "{scheme}"; only http and https are allowed')
        with self.subTest(url="not a url"):
            self.assertError(self.nav(url="not a url"), "invalid URL")

    def test_external_links_blocked(self):
        tab = self.open("/links")
        for name, scheme in (("Mail", "mailto"), ("Custom", "wisp-custom")):
            with self.subTest(scheme=scheme):
                result = self.click(tab, "link", name)
                self.assertIn(f"navigation blocked: {scheme}", result.events, result)
                self.assertEqual(result.head,
                                 f"tab={tab} status=200 url={self.url('/links')} steps=1/1")

    def test_slow_subresource(self):
        started = time.monotonic()
        result = self.ok(self.nav(url=self.url("/slowsub")))
        took = time.monotonic() - started
        self.assertTrue(4 <= took <= 8, f"returned after {took:.1f}s")
        self.assertEqual(result.head, f"tab={result.tab} status=200 url={self.url('/slowsub')} loading")

    def test_fragment_navigation(self):
        tab = self.open("/b")
        self.js(tab, "window.marker = 1")
        for fragment in ("sec", "other", "other"):
            with self.subTest(fragment=fragment):
                started = time.monotonic()
                result = self.ok(self.nav(tab=tab, url=self.url("/b#" + fragment), timeout=10))
                self.assertLess(time.monotonic() - started, 5)
                self.assertRegex(result.head, rf" url={self.url('/b')}#{fragment}$")
                if fragment == "sec":
                    self.assertEqual(self.js(tab, "return window.marker"), 1, "the page was reloaded")

    def test_user_agent(self):
        tab = self.open("/")
        agent = self.js(tab, "return navigator.userAgent")
        self.assertRegex(agent, r"Version/\d+ Safari/605\.1\.15 Wisp/1\.0$")
        self.assertNotIn("Chrome", agent)


if __name__ == "__main__":
    unittest.main()
