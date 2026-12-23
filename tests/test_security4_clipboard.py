"""SPEC.md section 11, item 9: a blank frame gives the page no clipboard read and no paste."""
import unittest

from wisp import WispCase

# The probe never pastes: see CLIP_PROBE in fixtures.py.
CLOSED = {"paste": False, "other": "reached-native", "read": ["undefined"] * 4}


class BlankClipboardTest(WispCase):
    def test_blank_frames_and_popups(self):
        tab = self.open("/s4-blank-clip")
        self.click(tab, "button", "Pop")
        wanted = ["fresh", "loaded", "srcEarly", "srcdocEarly", "srcdoc", "srcdocOwn", "opened", "written", "closed",
                  "popup", "popupOpened"]
        got = self.poll(lambda: (r := self.js(tab, "return r")) and set(wanted) <= set(r) and r, "every frame to report")
        for name in wanted:
            with self.subTest(frame=name):
                # Before a frame has loaded the functions still exist; the test below shows that they are refused.
                if not name.endswith("Early"):
                    self.assertEqual(got[name], CLOSED)

    def test_functions_borrowed_from_a_loading_frame_are_refused(self):
        tab = self.open("/s4-borrow")
        for _ in range(3):
            self.js(tab, "window.r = null")
            self.click(tab, "button", "Go")
            got = self.poll(lambda: self.js(tab, "return r"), "the page to finish")
            self.assertEqual(got["had"], "function", "nothing was borrowed, so nothing was tried")
            self.assertEqual([got["paste"], got["pasted"], got["text"][0], got["read"][0]], [False, 0, "NotAllowedError", "NotAllowedError"])

    def test_editors_in_blank_frames_still_work(self):
        tab = self.open("/s4-editor")
        got = self.js(tab, """const d = f.contentDocument; d.designMode = 'on';
            f.contentWindow.focus(); d.body.focus();
            const typed = d.execCommand('insertText', false, 'hello');
            d.execCommand('selectAll'); const bold = d.execCommand('bold');
            return [typed, bold, d.body.textContent, typeof f.contentWindow.navigator.clipboard?.writeText]""")
        self.assertEqual(got, [True, True, "hello", "function"])


if __name__ == "__main__":
    unittest.main()
