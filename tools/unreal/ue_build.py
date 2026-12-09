"""Builds the Unreal project content from the exported sources. Headless:

  UnrealEditor-Cmd.exe <DifferentTrains.uproject> -run=pythonscript -script="<repo>/tools/unreal/ue_build.py" -unattended -nullrhi
  (stages from the environment variable DT_STAGES, default "import,materials,scene,sequences"; tools/unreal/dt.ps1 wraps this)

Stages (each can be rerun on its own; finished imports are skipped by file time):
  import     textures, coach meshes, players (skeletal mesh + animation), audio    (ue_import.py)
  materials  parent materials, instances, assignment to the meshes                 (ue_materials.py)
  scene      DT_Main (coach, players, cameras) and one sublevel per look           (ue_scene.py, looks.json)
  sequences  one Level Sequence per look and camera                                (ue_scene.py)
"""
import importlib
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dt_common
importlib.reload(dt_common)
from dt_common import log

stages = [s for s in os.environ.get("DT_STAGES", "import,materials,scene,sequences").split(",") if s]
ok = True
for s in stages:
    try:
        log("=== stage", s)
        if s == "import":
            import ue_import
            importlib.reload(ue_import).run()
        elif s == "materials":
            import ue_materials
            importlib.reload(ue_materials).run()
        elif s in ("scene", "sequences"):
            import ue_scene
            m = importlib.reload(ue_scene)
            (m.build_scene if s == "scene" else m.build_sequences)()
        else:
            raise RuntimeError("unknown stage " + s)
        log("=== stage", s, "done")
    except Exception:
        ok = False
        log("!!! stage", s, "FAILED\n" + traceback.format_exc())
        break
log("BUILD OK" if ok else "BUILD FAILED")
