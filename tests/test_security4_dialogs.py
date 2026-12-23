"""SPEC.md section 11, item 4: a dialog answer belongs to the document the step acts on."""
import json
import unittest

from wisp import WispCase

ACCEPTED, DISMISSED = [True, "sesame"], [False, None]


class DialogTest(WispCase):
    def answered(self, tab, *steps):
        """Act with accept, and return what the page was told."""
        self.ok(self.act(tab, *steps, dialog="accept", prompt_text="sesame"))
        self.poll(lambda: self.js(tab, "return hits.length"), "the answers")
        return [json.loads(h) for h in self.js(tab, "return hits.splice(0)")]

    def step(self, tab, name):
        self.poll(lambda: f'"{name}"' in self.read(tab).text, name)
        return {"do": "click", "ref": self.ref(tab, "button", name)}

    def test_top_page_asking_while_the_step_acts_in_a_frame(self):
        tab = self.open("/s4-dialogs")
        self.assertEqual(self.answered(tab, self.step(tab, "Ask parent")), [DISMISSED])

    def test_document_the_step_did_not_start_with(self):
        for origin in ("same", "cross"):
            with self.subTest(origin=origin):
                tab = self.open("/s4-dialog-leave")
                if origin == "same":
                    self.js(tab, "document.querySelector('button').onclick = () => location.href = '/s4-dialog-arrived'")
                self.ok(self.act(tab, self.step(tab, "Go"), dialog="accept", prompt_text="sesame"))
                got = self.poll(lambda: self.js(tab, "return window.answers || null"), "the new page")
                self.assertEqual(got, DISMISSED)

    def test_frame_that_navigates_and_then_asks(self):
        tab = self.open("/s4-dialogs")
        self.assertEqual(self.answered(tab, self.step(tab, "Move")), [DISMISSED])

    def test_answer_for_the_document_acted_on(self):
        tab = self.open("/s4-dialogs")
        for name in ("Main", "Later", "Own"):
            with self.subTest(button=name):
                self.assertEqual(self.answered(tab, self.step(tab, name)), [ACCEPTED])
        with self.subTest("a frame step, then a main step"):
            self.assertEqual(self.answered(tab, self.step(tab, "Own"), self.step(tab, "Main")), [ACCEPTED, ACCEPTED])
        with self.subTest("key press without a ref"):
            self.js(tab, "document.querySelector('button').focus()")
            self.assertEqual(self.answered(tab, {"do": "press", "key": "Enter"}), [ACCEPTED])
        with self.subTest("x,y click"):
            x, y = self.js(tab, "const r = document.querySelector('button').getBoundingClientRect();"
                                "return [Math.round(r.x + r.width / 2), Math.round(r.y + r.height / 2)]")
            self.assertEqual(self.answered(tab, {"do": "click", "x": x, "y": y}), [ACCEPTED])

    def test_leaving_a_page_with_beforeunload(self):
        tab = self.open("/s4-unload")
        self.ok(self.act(tab, {"do": "click", "ref": self.ref(tab, "link", "Next")}, dialog="accept"))
        self.poll(lambda: "Second page" in self.read(tab).text, "the next page")


if __name__ == "__main__":
    unittest.main()
