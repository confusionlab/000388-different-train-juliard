"""hl_build.py for the separate hands-lab project (handslab.ps1 -Project lab). The same script; only the file name differs, because mh.ps1
names the engine log after the script (T:/unreal/metahuman/logs/hl_build_lab.log), so a lab build and an MH-project build never write
the same log."""
import os
import runpy

runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hl_build.py"), run_name="__main__")
