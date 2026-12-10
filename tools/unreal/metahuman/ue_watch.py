"""Watchdog for Unreal runs of the MetaHuman pilot: optional GPU lock, a wall-clock timeout and a log-size cap; kills the whole process tree.
  python ue_watch.py --log <file> [--timeout 1800] [--max-mb 200] [--lock <gpu.lock>] [--status <file.json>] -- <exe> [args...]
Why: an -ExecutePythonScript run once looped on "RegisterComponentWithWorld ... invalid or cleaned up world" and wrote a 9 GB log.
Exit code: the child's, or 124 (timeout) / 125 (log cap). The reason is printed and written to --status (if given) and to <log>.watch.
"""
import argparse
import json
import os
import subprocess
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--log", required=True)
ap.add_argument("--timeout", type=float, default=1800)
ap.add_argument("--max-mb", type=float, default=200)
ap.add_argument("--lock", default="")
ap.add_argument("--status", default="")
ap.add_argument("cmd", nargs=argparse.REMAINDER)
a = ap.parse_args()
cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd


def kill_tree(p):
    subprocess.call(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run():
    t0 = time.time()
    p = subprocess.Popen(cmd)
    reason, code = "exit", None
    while True:
        code = p.poll()
        if code is not None:
            break
        el = time.time() - t0
        try:
            mb = os.path.getsize(a.log) / 1e6
        except OSError:
            mb = 0.0
        if el > a.timeout:
            reason, code = f"timeout after {el:.0f} s", 124
        elif mb > a.max_mb:
            reason, code = f"log cap: {mb:.0f} MB > {a.max_mb:.0f} MB after {el:.0f} s", 125
        if reason != "exit":
            kill_tree(p)
            try:
                p.wait(30)
            except Exception:
                pass
            break
        time.sleep(3)
    st = {"reason": reason, "code": code, "seconds": round(time.time() - t0, 1), "log": a.log, "cmd": cmd[:3]}
    msg = json.dumps(st)
    print("[ue_watch]", msg, flush=True)
    for f in filter(None, [a.status, a.log + ".watch"]):
        try:
            open(f, "w").write(msg)
        except OSError:
            pass
    return code


if a.lock:
    from filelock import FileLock
    with FileLock(a.lock):
        rc = run()
else:
    rc = run()
sys.exit(rc)
