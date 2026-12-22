"""SPEC.md section 9: js runs only in the document it was numbered for; paste stays off (amendments 5 and 6)."""
import re
import unittest

from wisp import WispCase

# Marks whatever document it runs in and tells the top page.
MARK_IT = "window.ran=1; top.postMessage('ran','*'); return location.href"

# A third argument that throws when it is converted. The native execCommand converts its arguments
# before doing anything, so a throw proves the command reached WebKit; nothing is ever pasted.
PROBE = """const trap = {toString() { throw new Error('reached-native') }};
const probe = c => { try { return document.execCommand(c, false, trap) } catch (e) { return e.message } };"""

PASTES = ["paste", "Paste", "pAsTe", "PasteAndMatchStyle", "pasteAndMatchStyle", "PASTEANDMATCHSTYLE",
          "pasteAsPlainText", "PasteAsPlainText", "pasteGlobalSelection"]


class FrameScriptTest(WispCase):
    def frame_number(self, tab, url):
        text = self.read(tab).text
        found = re.search(rf"^--- frame (\d+) {re.escape(url)} ---$", text, re.M)
        self.assertIsNotNone(found, text)
        return int(found[1])

    def start(self):
        tab = self.open("/swapframe")
        old = self.url("/reporting?v=old", "b")
        self.ok(self.wisp.call("wait", tab=tab, text="reporting"))
        return tab, self.frame_number(tab, old)

    def stale_after(self, change, url):
        tab, number = self.start()
        # No read in between: the number must be checked by js itself.
        self.js(tab, f"await new Promise(done => {{ {change} }})")
        result = self.wisp.call("js", tab=tab, code=MARK_IT, frame=number)
        self.assertError(result, f"no such frame {number}; call read for current frames")
        fresh = self.frame_number(tab, url)
        self.assertNotEqual(fresh, number)
        self.assertEqual(self.js(tab, "return [location.href, window.ran || 0]", frame=fresh), [url, 0])
        self.assertEqual(self.js(tab, "return hits"), [], "the code ran somewhere")

    def navigate(self, url):
        return f"f.onload = done; f.src = '{url}'"

    def test_frame_navigated_within_its_origin(self):
        url = self.url("/reporting?v=new", "b")
        self.stale_after(self.navigate(url), url)

    def test_frame_navigated_to_another_origin(self):
        url = self.url("/reporting?v=new", "a")
        self.stale_after(self.navigate(url), url)

    def test_frame_element_replaced(self):
        url = self.url("/reporting?v=new", "a")
        self.stale_after(f"const n = document.createElement('iframe'); n.onload = done; n.src = '{url}';"
                         "f.replaceWith(n)", url)

    def test_unchanged_frame_still_runs(self):
        tab, number = self.start()
        self.assertEqual(self.js(tab, MARK_IT, frame=number), self.url("/reporting?v=old", "b"))


class PasteTest(WispCase):
    def test_every_paste_command_is_refused_before_reaching_webkit(self):
        tab = self.open("/paste")
        names = ", ".join(f"'{n}'" for n in PASTES)
        got = self.js(tab, f"{PROBE} e.focus(); return [{names}].map(c => [c, probe(c)])")
        self.assertEqual(got, [[n, False] for n in PASTES])

    def test_probe_does_see_a_command_that_reaches_webkit(self):
        tab = self.open("/paste")
        self.assertEqual(self.js(tab, f"{PROBE} return probe('bold')"), "reached-native")

    def test_object_whose_name_changes(self):
        tab = self.open("/paste")
        got = self.js(tab, f"""{PROBE} e.focus();
            const answers = (...list) => {{ let i = 0; return {{toString: () => list[Math.min(i++, list.length - 1)]}} }};
            return [probe(answers('PasteAndMatchStyle', 'bold')), probe(answers('pasteAsPlainText', 'bold'))];""")
        self.assertEqual(got, [False, False])

    def test_tampered_prototypes_do_not_get_a_paste_through(self):
        tab = self.open("/paste")
        got = self.js(tab, f"""{PROBE} e.focus();
            const S = String.prototype, A = Array.prototype, saved = [];
            const swap = (o, k, v) => {{ saved.push([o, k, o[k]]); o[k] = v; }};
            for (const k of ['toLowerCase', 'toUpperCase', 'slice', 'substring', 'substr', 'charAt', 'at'])
              swap(S, k, () => 'x');
            for (const k of ['startsWith', 'includes']) swap(S, k, () => false);
            swap(S, 'indexOf', () => -1); swap(S, 'charCodeAt', () => 0); swap(S, 'codePointAt', () => 0);
            swap(S, 'match', () => null); swap(RegExp.prototype, 'test', () => false); swap(RegExp.prototype, 'exec', () => null);
            swap(A, 'includes', () => false); swap(A, 'indexOf', () => -1); swap(A, 'some', () => false);
            // a spread of the remaining arguments must not lose the probe, or the test proves nothing
            swap(A, Symbol.iterator, function* () {{ yield false; yield trap; }});
            swap(window, 'String', () => 'x'); swap(Reflect, 'apply', () => 'tampered');
            swap(Function.prototype, 'call', () => 'x'); swap(Function.prototype, 'apply', () => 'x');
            const out = [];
            try {{ for (let i = 0; i < 4; i++)
                     out[i] = probe(i == 0 ? 'paste' : i == 1 ? 'Paste' : i == 2 ? 'PasteAndMatchStyle' : 'pasteAsPlainText'); }}
            finally {{ for (let i = saved.length - 1; i >= 0; i--) saved[i][0][saved[i][1]] = saved[i][2]; }}
            return out;""")
        self.assertEqual(got, [False] * 4)

    def test_harmless_commands_still_work(self):
        tab = self.open("/paste")
        got = self.js(tab, """e.focus(); getSelection().selectAllChildren(e);
            const bold = document.execCommand('Bold'), html = e.innerHTML;
            getSelection().selectAllChildren(e);
            const typed = document.execCommand('insertText', false, 'typed');
            return [bold, /<b>word<\\/b>/.test(html), typed, e.textContent];""")
        self.assertEqual(got, [True, True, True, "typed"])


if __name__ == "__main__":
    unittest.main()
