"""SPEC.md section 10, amendment 1: Wisp exits within 3 s even with a hung page."""
import signal
import time
import unittest

from test_quit import STORE, QuitCase, stored

WAYS = ("stdin", signal.SIGTERM, signal.SIGINT)
# Spins for a bounded time. It starts a little later: with no delay the loop runs before the
# call that set it up has returned.
HANG = "setTimeout(() => { const end = Date.now() + 8000; while (Date.now() < end) {} }, 200)"


class HungExitTest(QuitCase):
    def hang(self, wisp, tab):
        self.js(wisp, tab, HANG)
        # The page cannot report that it is spinning, so prove it: a call into it goes unanswered.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            probe = wisp.start("js", tab=tab, code="return 1", timeout=10)
            try:
                probe.response(0.5)
            except TimeoutError:
                return
            time.sleep(0.02)
        self.fail("the page never hung")

    def test_exits_within_3s_with_a_hung_page_and_keeps_the_data(self):
        previous = None
        for how in WAYS:
            with self.subTest(how=getattr(how, "name", how)):
                wisp = self.spawn()
                keeper, hung = self.open(wisp), self.open(wisp)
                previous = "hung-" + getattr(how, "name", how)
                try:
                    self.js(wisp, keeper, STORE % previous)
                    self.hang(wisp, hung)
                    self.quit(wisp, how)
                finally:
                    wisp.close()  # a failed round must not leave the profile locked for the next
                after = self.spawn()
                self.assertEqual(self.load(after, self.open(after)), stored(previous))
                self.quit(after, "stdin")

    def test_exits_within_3s_with_a_hung_page_and_no_profile(self):
        for how in WAYS:
            with self.subTest(how=getattr(how, "name", how)):
                wisp = self.spawn()
                try:
                    self.hang(wisp, self.open(wisp, profile=False))
                    self.quit(wisp, how)
                finally:
                    wisp.close()


if __name__ == "__main__":
    unittest.main()
