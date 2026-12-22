"""MCP stdio client for Wisp, plus the shared TestCase base."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future

from fixtures import Fixtures

ROOT = pathlib.Path(__file__).resolve().parent.parent
BINARY = os.environ.get("WISP_BIN") or str(ROOT / "build" / "wisp")
LIMIT = 30
MODERN = "2026-07-28"
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
BLOCK = re.compile(
    r'^<untrusted-page-content id="([0-9a-f]{8})">\n(.*?)\n</untrusted-page-content id="\1">$',
    re.M | re.S)


class Result:
    def __init__(self, text, is_error=False, image=None):
        self.text, self.is_error, self.image = text, is_error, image
        self.lines = text.split("\n")
        self.head = self.lines[0]
        found = BLOCK.search(text)
        self.block_id = found.group(1) if found else None
        self.block = found.group(2) if found else ""
        self.block_lines = self.block.split("\n") if found else []
        before = text[:found.start()] if found else text
        self.events = [ln for ln in before.rstrip("\n").split("\n")[1:] if ln]

    @property
    def tab(self):
        found = re.match(r"tab=(t\d+) ", self.head + " ")
        assert found, f"no state line in:\n{self.text}"
        return found.group(1)

    def __repr__(self):
        return f"Result(is_error={self.is_error}):\n{self.text}"


def parse_result(message):
    assert "result" in message, f"expected a result, got {message}"
    content = message["result"]["content"]
    text = "\n".join(c["text"] for c in content if c["type"] == "text")
    image = next((c for c in content if c["type"] == "image"), None)
    return Result(text, message["result"].get("isError", False), image)


class Pending:
    def __init__(self, future, ident):
        self.future, self.id = future, ident

    def done(self):
        return self.future.done()

    def response(self, timeout=LIMIT):
        return self.future.result(timeout)

    def result(self, timeout=LIMIT):
        return parse_result(self.response(timeout))


class Wisp:
    def __init__(self, env=None, cmd=None):
        env = dict(env or {})
        self._own_dir = None
        if "WISP_DIR" not in env:  # never touch the real ~/Wisp
            self._own_dir = env["WISP_DIR"] = tempfile.mkdtemp(prefix="wisp-test-")
        self.proc = subprocess.Popen(
            cmd or [BINARY], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, **env}, bufsize=0)
        self.stdout_lines, self.stderr_lines = [], []
        self.idless = []  # messages without an id (parse errors)
        self._pending, self._next = {}, 0
        self._lock, self._write_lock = threading.Lock(), threading.Lock()
        self._arrived = threading.Condition()
        self._eof = False
        self._readers = [threading.Thread(target=t, daemon=True)
                         for t in (self._read_stdout, self._read_stderr)]
        for t in self._readers:
            t.start()

    # -- reading
    def _read_stdout(self):
        for raw in self.proc.stdout:
            self.stdout_lines.append(raw)
            try:
                message = json.loads(raw)
                if "id" in message:
                    self._future(message["id"]).set_result(message)
                else:
                    with self._arrived:
                        self.idless.append(message)
                        self._arrived.notify_all()
            except Exception:  # bad line: kept in stdout_lines for test_stdout_clean
                pass
        with self._lock:
            self._eof = True
            waiting = [f for f in self._pending.values() if not f.done()]
        for future in waiting:
            future.set_exception(self._gone())
        with self._arrived:
            self._arrived.notify_all()

    def _read_stderr(self):
        for raw in self.proc.stderr:
            self.stderr_lines.append(raw.decode("utf-8", "replace").rstrip("\n"))

    def _gone(self):
        tail = "\n".join(self.stderr_lines[-10:])
        return ConnectionError(f"Wisp closed stdout (exit {self.proc.poll()}); stderr:\n{tail}")

    def _future(self, ident):
        key = (type(ident).__name__, ident)
        with self._lock:
            future = self._pending.get(key)
            if future is None:
                future = self._pending[key] = Future()
                if self._eof:
                    future.set_exception(self._gone())
            return future

    def next_idless(self, index, timeout=LIMIT):
        with self._arrived:
            self._arrived.wait_for(lambda: len(self.idless) > index or self._eof, timeout)
            assert len(self.idless) > index, "no id-less response arrived"
            return self.idless[index]

    # -- writing
    def send_raw(self, data):
        with self._write_lock:
            view = memoryview(data)
            while view:
                view = view[os.write(self.proc.stdin.fileno(), view):]

    def send(self, message):
        self.send_raw(json.dumps(message).encode() + b"\n")

    def message(self, method, params=None, modern=False, ident=None):
        if ident is None:
            with self._lock:
                self._next += 1
                ident = self._next
        params = dict(params or {})
        if modern:
            params["_meta"] = {VERSION_KEY: MODERN if modern is True else modern}
        return {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}

    def post(self, method, params=None, modern=False, ident=None):
        message = self.message(method, params, modern, ident)
        pending = Pending(self._future(message["id"]), message["id"])
        self.send(message)
        return pending

    def request(self, method, params=None, modern=False, ident=None, timeout=LIMIT):
        return self.post(method, params, modern, ident).response(timeout)

    def notify(self, method, params=None):
        self.send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def start(self, tool, **args):
        return self.post("tools/call", {"name": tool, "arguments": args})

    def call(self, tool, **args):
        return self.start(tool, **args).result()

    def ref(self, text, role, name):
        found = re.search(rf'^\[(\d+\.\d+)\] (?:{role}) "{re.escape(name)}"', text, re.M)
        assert found, f'no ref for {role} "{name}" in:\n{text}'
        return found.group(1)

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(3)
        except subprocess.TimeoutExpired:
            self.proc.kill()  # our own child
            self.proc.wait(5)
        for t in self._readers:
            t.join(2)
        for stream in (self.proc.stdout, self.proc.stderr):
            stream.close()
        if self._own_dir:
            shutil.rmtree(self._own_dir, ignore_errors=True)


class WispCase(unittest.TestCase):
    """One fixture-server pair, one WISP_DIR and one Wisp per group."""
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        assert os.path.exists(BINARY), f"{BINARY} not found; run ./build.sh first"
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wisp-test-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.dir = os.path.join(cls.tmp, "wisp")
        os.mkdir(cls.dir, 0o700)
        cls.fx = Fixtures()
        cls.addClassCleanup(cls.fx.close)
        cls.wisp = None
        cls.addClassCleanup(lambda: cls.wisp and cls.wisp.close())
        cls.wisp = Wisp({"WISP_DIR": cls.dir})

    def setUp(self):
        if self.wisp.proc.poll() is not None:  # one crash must not fail the whole group
            type(self).wisp = Wisp({"WISP_DIR": self.dir})
        self.addCleanup(self.close_tabs)

    def close_tabs(self):
        try:
            listing = self.wisp.start("tabs").result(10)
            for tab in re.findall(r"^(t\d+) ", listing.text, re.M):
                self.wisp.start("tabs", close=tab).result(10)
        except Exception:  # Wisp is dead or stuck: replace it
            self.wisp.proc.kill()
            self.wisp.close()

    def spawn(self, **env):
        """An extra Wisp that is closed after the test."""
        other = Wisp({"WISP_DIR": self.dir, **env})
        self.addCleanup(other.close)
        return other

    def url(self, path, origin="a"):
        return (self.fx.a if origin == "a" else self.fx.b) + path

    # -- tool shorthands
    def open(self, path, wisp=None, **args):
        url = path if "://" in path else self.url(path)
        result = (wisp or self.wisp).call("open", url=url, **args)
        self.assertFalse(result.is_error, result)
        return result.tab

    def ok(self, result):
        self.assertFalse(result.is_error, result)
        return result

    def assertError(self, result, message):
        self.assertTrue(result.is_error, result)
        self.assertEqual(result.head, "error: " + message, result)

    def js(self, tab, code, wisp=None, **args):
        result = self.ok((wisp or self.wisp).call("js", tab=tab, code=code, **args))
        self.assertEqual(result.head, "ok", result)
        raw = "".join(result.block_lines)
        return None if raw == "undefined" else json.loads(raw)

    def read(self, tab, wisp=None, **args):
        return self.ok((wisp or self.wisp).call("read", tab=tab, **args))

    def ref(self, tab, role, name, wisp=None):
        return (wisp or self.wisp).ref(self.read(tab, wisp).text, role, name)

    def act(self, tab, *steps, wisp=None, **args):
        return (wisp or self.wisp).call("act", tab=tab, steps=list(steps), **args)

    def click(self, tab, role, name, **args):
        return self.ok(self.act(tab, {"do": "click", "ref": self.ref(tab, role, name)}, **args))

    def poll(self, probe, what, timeout=10):
        """Call probe until it returns something truthy."""
        deadline = time.monotonic() + timeout
        pause = threading.Event()
        while True:
            value = probe()
            if value:
                return value
            if time.monotonic() > deadline:
                self.fail(f"timed out waiting for {what}")
            pause.wait(0.05)
