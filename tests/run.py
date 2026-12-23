#!/usr/bin/env python3
"""python3 tests/run.py [group ...]   e.g. `run.py nav act`

Each test_*.py runs as its own process, with at most four Wisp processes alive at once.
Run outside Claude's command sandbox: WebKit's helper processes cannot start inside it.
"""
import os
import pathlib
import signal
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

HERE = pathlib.Path(__file__).resolve().parent
MAX_WISP = 4  # Wisp processes alive at once, across all groups
# Groups that start extra processes; every other group runs exactly one.
WISPS = {"test_events": 2, "test_isolation": 3, "test_quit_exit": 2, "test_protocol": 2, "test_security_net": 2, "test_tools": 2}
GROUP_LIMIT = 300  # seconds; a stuck group fails instead of stalling the run


def run_group(path):
    started = time.monotonic()
    proc = subprocess.Popen(
        [sys.executable, "-B", str(path), "-v"], cwd=HERE, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
        start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=GROUP_LIMIT)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)  # our own session: the group and its Wisp processes
        out, _ = proc.communicate()
        out, code = out + f"\nGROUP TIMED OUT after {GROUP_LIMIT}s\n", 1
    return path.stem, code, out, time.monotonic() - started


def main(argv):
    names = [n.removesuffix(".py").removeprefix("test_") for n in argv]
    paths = sorted(HERE.glob("test_*.py"))
    if names:
        unknown = set(names) - {p.stem.removeprefix("test_") for p in paths}
        if unknown:
            print("unknown group(s):", ", ".join(sorted(unknown)))
            return 2
        paths = [p for p in paths if p.stem.removeprefix("test_") in names]
    started, failed = time.monotonic(), []
    waiting, running, free = list(paths), {}, MAX_WISP
    with ThreadPoolExecutor(max_workers=MAX_WISP) as pool:
        while waiting or running:
            for path in list(waiting):
                need = WISPS.get(path.stem, 1)
                if need <= free:
                    waiting.remove(path)
                    free -= need
                    running[pool.submit(run_group, path)] = need
            for done in wait(running, return_when=FIRST_COMPLETED)[0]:
                free += running.pop(done)
                name, code, out, took = done.result()
                print(f"===== {name}: {'PASS' if code == 0 else 'FAIL'} ({took:.1f}s) =====")
                print(out.rstrip(), flush=True)
                if code != 0:
                    failed.append(name)
    print(f"\n{len(paths) - len(failed)}/{len(paths)} groups passed"
          + (f"; failed: {', '.join(sorted(failed))}" if failed else ""))
    print(f"total time {time.monotonic() - started:.1f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
