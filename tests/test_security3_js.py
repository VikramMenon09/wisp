"""SPEC.md section 10, amendment 2: js runs in the numbered document or not at all."""
import json
import re
import time
import unittest

from wisp import WispCase

RAN_ENOUGH = 2500  # the old build ran about 1 call in 40 of this kind in the wrong document


class FrameRaceTest(WispCase):
    def test_code_never_runs_in_a_document_other_than_the_numbered_one(self):
        tab = self.open("/hopper")
        ran, refused, deadline = 0, 0, time.monotonic() + 10
        while (ran < RAN_ENOUGH or not refused) and time.monotonic() < deadline:
            text = self.wisp.call("read", tab=tab).text
            found = re.search(r"^--- frame (\d+) \S+/hop\?(n=\d+) ---$", text, re.M)
            if not found:
                continue  # read caught the frame between two documents
            number, meant = int(found[1]), "?" + found[2]
            # Each run records which document it was meant for and which one it landed in.
            code = f"top.postMessage(['{meant}', location.search], '*'); return 1"
            calls = [self.wisp.start("js", tab=tab, frame=number, code=code) for _ in range(10)]
            for call in calls:
                result = call.result()
                if result.is_error:
                    self.assertError(result, f"no such frame {number}; call read for current frames")
                    refused += 1
                else:
                    ran += 1
        hits = self.js(tab, "return hits.filter(h => h[0] !== h[1]).slice(0, 5)")
        self.assertGreater(ran, 200, "too few calls ran to say anything")
        self.assertGreater(refused, 0, "the frame never moved under a call")
        self.assertEqual(hits, [], f"[meant for, ran in], out of {ran} runs")

    def spied_frame(self):
        tab = self.open("/spied")
        self.ok(self.wisp.call("wait", tab=tab, text="spy"))
        found = re.search(r"^--- frame (\d+) \S+/spy ---$", self.read(tab).text, re.M)
        return tab, int(found[1])

    def test_the_frame_check_shows_the_page_nothing(self):
        """Whatever ties the check to the run must not pass through anything the page can watch."""
        tab, number = self.spied_frame()
        watched = "spy.start(); return 1"
        self.js(tab, "spy.snapshot()", frame=number)
        logs = []
        for _ in range(2):
            self.js(tab, watched, frame=number)
            log = self.js(tab, "return spy.stop()", frame=number)
            logs.append([re.sub(r"^clearTimeout:\d+$", "clearTimeout:id", entry) for entry in log])  # a timer id
        self.assertTrue(logs[0], "the spy saw nothing, so it cannot prove anything")
        # Two identical calls must show the page identical values: a fresh secret would differ, and
        # a fixed one would show up as a value that the agent's code did not produce.
        self.assertEqual(logs[0], logs[1])
        unexpected = [entry for entry in logs[0]
                      if not re.fullmatch(r"(stringify|slice|setTimeout):[\d.]{1,20}|clearTimeout:id", entry)]
        self.assertEqual(unexpected, [], "values reached the page that came from neither the code nor its result")
        self.assertEqual(self.js(tab, "return spy.added()", frame=number), [],
                         "a call left something new on the page's objects")

    def test_the_page_cannot_get_the_token_or_replace_the_check(self):
        tab, number = self.spied_frame()
        self.assertEqual(self.js(tab, "return spy.attack()", frame=number), {"told": 0, "weak": []})
        self.assertEqual(self.js(tab, "return location.pathname", frame=number), "/spy")  # still the same document


if __name__ == "__main__":
    unittest.main()
