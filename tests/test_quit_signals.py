"""SPEC.md section 10, amendment 1: SIGTERM and SIGINT keep a profile's data too."""
import signal
import unittest

from test_quit import QuitCase


class SignalTest(QuitCase):
    def test_storage_survives_sigterm(self):
        self.survives(signal.SIGTERM)

    def test_storage_survives_sigint(self):
        self.survives(signal.SIGINT)


if __name__ == "__main__":
    unittest.main()
