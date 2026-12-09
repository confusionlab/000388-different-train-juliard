"""Run a command while holding the shared GPU lock (the other pipelines use the same file):
  python tools/unreal/gpu_run.py <lockfile> <exe> [args...]
"""
import subprocess
import sys

from filelock import FileLock

lock, cmd = sys.argv[1], sys.argv[2:]
with FileLock(lock):
    sys.exit(subprocess.call(cmd))
