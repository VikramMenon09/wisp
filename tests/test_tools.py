import base64
import json
import re
import struct
import time
import unittest
import zlib

from wisp import WispCase


def png_size(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", "not a PNG"
    return struct.unpack(">II", data[16:24])


def has_two_colours(data):
    """Unfilter rows of an 8-bit RGB/RGBA PNG until a second colour appears."""
    width, height = png_size(data)
    depth, colour, _, _, interlace = data[24:29]
    assert depth == 8 and colour in (2, 6) and interlace == 0, "unexpected PNG format"
    bpp = 3 if colour == 2 else 4
    stream, position = b"", 8
    while position < len(data):
        size, kind = struct.unpack(">I4s", data[position:position + 8])
        if kind == b"IDAT":
            stream += data[position + 8:position + 8 + size]
        position += 12 + size
    raw, stride = zlib.decompress(stream), width * bpp
    previous, first = bytearray(stride), None
    for row in range(height):
        start = row * (stride + 1)
        method, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = previous[i], previous[i - bpp] if i >= bpp else 0
            if method == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                add = a if pa <= pb and pa <= pc else b if pb <= pc else c
            else:
                add = (0, a, b, (a + b) // 2)[method]
            line[i] = (line[i] + add) & 255
        first = first or bytes(line[:bpp])
        if any(bytes(line[i:i + bpp]) != first for i in range(0, stride, bpp)):
            return True
        previous = line
    return False


class ToolsTest(WispCase):
    def shot(self, tab):
        result = self.ok(self.wisp.call("screenshot", tab=tab))
        self.assertEqual(result.image["mimeType"], "image/png")
        data = base64.b64decode(result.image["data"], validate=True)
        self.assertLessEqual(len(data), 1_000_000)
        width, height = png_size(data)
        self.assertEqual(result.text, f"tab={tab} image={width}x{height} viewport=1280x800")
        return data, width, height

    def test_screenshot(self):
        with self.subTest("plain page"):
            data, width, height = self.shot(self.open("/color"))
            self.assertEqual((width, height), (1280, 800))
            self.assertTrue(has_two_colours(data), "screenshot is a single colour")
        with self.subTest("noise is scaled down"):
            _, width, height = self.shot(self.open("/noise"))
            self.assertLess(width, 1280)
            self.assertGreaterEqual(width, 320)
            self.assertAlmostEqual(height, width * 800 / 1280, delta=1)

    def js_raw(self, tab, code, **args):
        return self.wisp.call("js", tab=tab, code=code, **args)

    def test_js(self):
        tab = self.open("/frames")
        for code, expected in (
                ("return {a: 1}", '{"a":1}'),
                ("return await Promise.resolve([1, 'x', null])", '[1,"x",null]'),
                ("window.z = 1", "undefined"),
                ("return 1 // done", "1")):
            with self.subTest(code=code):
                result = self.ok(self.js_raw(tab, code))
                self.assertEqual(result.head, "ok")
                self.assertEqual(result.block, expected, result)
        with self.subTest("thrown error"):
            result = self.js_raw(tab, "throw new Error('kaboom-7')")
            self.assertError(result, "JavaScript exception")
            self.assertIn("kaboom-7", result.block)
            self.assertNotIn("kaboom-7", result.text.replace(result.block, ""))
        with self.subTest("never settles"):
            self.assertError(self.js_raw(tab, "return new Promise(() => {})", timeout=1),
                             "timed out after 1s")
        with self.subTest("frame"):
            self.ok(self.wisp.call("wait", tab=tab, text="Leaf level text"))
            text = self.read(tab).text
            number = int(re.search(rf"^--- frame (\d+) {re.escape(self.url('/leaf'))} ---$", text, re.M)[1])
            self.assertEqual(self.js(tab, "return location.href", frame=number), self.url("/leaf"))
        with self.subTest("unknown frame"):
            self.assertError(self.js_raw(tab, "return 1", frame=999999),
                             "no such frame 999999; call read for current frames")
        with self.subTest("long result is cut"):
            result = self.ok(self.js_raw(tab, "return 'x'.repeat(30000)"))
            self.assertEqual("".join(result.block_lines), '"' + "x" * 19999 + "…(cut)")

    def test_wait(self):
        tab = self.open("/spa")

        def waits(change, **condition):
            """The condition becomes true 800 ms from now, so wait really has to wait."""
            started = time.monotonic()
            self.js(tab, f"setTimeout(() => {{ {change} }}, 800)")
            result = self.ok(self.wisp.call("wait", tab=tab, **condition))
            self.assertGreaterEqual(time.monotonic() - started, 0.7, "wait returned too early")
            self.assertRegex(result.head, rf"^tab={tab} status=200 url={self.url('/spa')}")

        with self.subTest("text, ignoring case"):
            waits("document.body.insertAdjacentHTML('beforeend', '<p>Late Arrival</p>')",
                  text="late ARRIVAL")
        with self.subTest("text_gone"):
            waits("document.getElementById('s').remove()", text_gone="Loading")
        with self.subTest("selector"):
            waits("document.body.insertAdjacentHTML('beforeend', '<i id=late>i</i>')", selector="#late")
        with self.subTest("url"):
            waits("history.pushState(null, '', '/spa/done')", url="/spa/done")
            self.assertTrue(self.js(tab, "return location.pathname === '/spa/done'"))
        with self.subTest("ms"):
            started = time.monotonic()
            self.ok(self.wisp.call("wait", tab=tab, ms=700))
            self.assertTrue(0.65 <= time.monotonic() - started < 5)
        with self.subTest("cross-origin frame text"):
            framed = self.open("/frames")
            self.ok(self.wisp.call("wait", tab=framed, text="leaf level TEXT"))
        with self.subTest("shadow root text"):
            self.ok(self.wisp.call("wait", tab=self.open("/shadow"), text="shadow secret"))
        for condition, name in (({"text": "never there"}, "text"), ({"text_gone": "Late"}, "text_gone"),
                                ({"selector": "#never"}, "selector"), ({"url": "/never"}, "url")):
            with self.subTest("timeout", name=name):
                self.assertError(self.wisp.call("wait", tab=tab, timeout=1, **condition),
                                 f"timed out after 1s waiting for {name}")
        for condition in ({"text": "a", "ms": 1}, {}):
            with self.subTest("not exactly one", condition=condition):
                self.assertError(self.wisp.call("wait", tab=tab, **condition),
                                 "give exactly one of text, text_gone, selector, url, ms")
        with self.subTest("invalid selector"):
            self.assertError(self.wisp.call("wait", tab=tab, selector="###"), "invalid selector")

    def test_animation_frames(self):
        tab = self.open("/")
        seen = self.js(tab, """
            let n = 0, on = true;
            (function tick() { if (on) { n++; requestAnimationFrame(tick) } })();
            await new Promise(done => setTimeout(done, 500));
            on = false;
            return {n: n, state: document.visibilityState}""")
        self.assertGreater(seen["n"], 20)
        self.assertEqual(seen["state"], "visible")

    def test_tabs(self):
        wisp = self.spawn()  # a fresh process, so ids start at t1
        self.assertEqual(wisp.call("tabs").text, "tabs=0")
        self.assertEqual(self.open("/", wisp=wisp), "t1")
        self.assertEqual(self.open("/b", wisp=wisp, session="work"), "t2")
        listing = self.ok(wisp.call("tabs"))
        self.assertEqual(listing.lines[:3], [
            "tabs=2",
            f"t1 status=200 url={self.url('/')}",
            f"t2 status=200 url={self.url('/b')} session=work"])
        self.assertEqual(listing.block_lines, ["t1: Home", "t2: Second"])
        self.assertEqual(self.ok(wisp.call("tabs", close="t1")).text, "closed t1")
        self.assertEqual(wisp.call("tabs").head, "tabs=1")
        self.assertError(wisp.call("read", tab="t1"), "no such tab t1")
        self.assertError(wisp.call("tabs", close="t1"), "no such tab t1")
        self.assertEqual(self.open("/", wisp=wisp), "t3")


if __name__ == "__main__":
    unittest.main()
