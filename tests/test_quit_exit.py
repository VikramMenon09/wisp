"""SPEC.md section 10, amendment 1: quitting stays fast, and the profile is held until written."""
import signal
import statistics
import time
import unittest

from test_quit import STORE, QuitCase, stored

WAYS = ("stdin", signal.SIGTERM, signal.SIGINT)

class ExitTest(QuitCase):
    def test_quitting_without_a_profile_stays_fast(self):
        for how in WAYS:
            with self.subTest(how=getattr(how, "name", how)):
                took = []
                for _ in range(3):
                    wisp = self.spawn()
                    self.js(wisp, self.open(wisp, profile=False), "localStorage.setItem('a', 'b')")
                    took.append(self.quit(wisp, how))
                self.assertLess(statistics.median(took), 0.5, took)

    def test_profile_is_held_until_its_data_is_written(self):
        """A second Wisp that is already waiting gets the profile only once the data is there."""
        first = self.spawn()
        for number in range(4):
            second = self.spawn()
            self.js(first, self.open(first), STORE % f"h{number}")
            first.proc.stdin.close()
            deadline = time.monotonic() + 5
            while True:
                result = second.call("open", url=self.fx.a + "/blank", profile=self.profile)
                if not result.is_error:
                    break
                self.assertEqual(result.head, f'error: profile "{self.profile}" is in use by another Wisp process')
                self.assertLess(time.monotonic(), deadline, "the profile was never released")
                time.sleep(0.02)
            self.assertEqual(self.load(second, result.tab), stored(f"h{number}"), f"round {number}")
            first = second


if __name__ == "__main__":
    unittest.main()
