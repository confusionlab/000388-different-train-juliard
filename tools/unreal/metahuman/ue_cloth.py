"""Garments into Unreal (after bl_cloth_export.py --abc): GeometryCache assets, cloth materials, the carriage scene.

  mh.ps1 ue_cloth.py [-Set "MH_CLOTH_STEPS=import,materials,scene;MH_CLOTH_CONV=..."]
import     <work>/cloth/abc/<p>_<group>.abc -> /Game/MH/<p>/cloth/GC_<p>_<group> (blouse, sleeves, skirt, tights, shoes); conversion
           (rotation / scale / flip_v) from MH_CLOTH_CONV or <work>/cloth/abc/abc.json; the result's bounds are logged against the body's
materials  M_cloth_fabric (Cloth shading: crepe jacquard / twill suiting), M_cloth_tulle (translucent, dots + view-dependent net cover),
           M_cloth_tights, M_cloth_leather, M_cloth_button; instance values from <work>/look/<p>_cloth_look.json
scene      DT_Main: GeometryCacheActors at the MH actor's transform + tracks in SEQ_MH_<p> (same play rate as the body animation)
List: <work>/cloth/cloth_ue.json.
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *
import mh_cloth as C

steps = os.environ.get("MH_CLOTH_STEPS", "import,materials,scene").split(",")
try:
    info = C.load_info() or {"caches": {}}
    conv = json.loads(os.environ["MH_CLOTH_CONV"]) if os.environ.get("MH_CLOTH_CONV") else \
        {"rotation": [90, 0, 0], "scale": [100, -100, 100], "flip_v": True}
    if "import" in steps:
        groups = os.environ.get("MH_CLOTH_GROUPS", ",".join(C.GROUPS)).split(",")
        for g in groups:
            gc = C.import_cache(g, conv)
            if gc is None: continue
            info["caches"][g] = gc.get_path_name()
            try:
                bb = gc.calculate_extended_bounds() if hasattr(gc, "calculate_extended_bounds") else None
            except Exception:
                bb = None
            fr = (gc.get_start_frame(), gc.get_end_frame()) if hasattr(gc, "get_start_frame") else None
            log("cache", g, gc.get_path_name(), "frames", fr, "bounds", bb, "slots", [str(m.get_name()) if m else None for m in gc.get_editor_property("materials")])
        info["conv"] = conv
        sh = C.import_shoes()
        if sh is not None:
            info["shoes"] = sh.get_path_name(); bb = sh.get_bounding_box(); log("shoes", info["shoes"], "bbox", bb.min, bb.max)
    if "materials" in steps:
        look = json.load(open(f"{WORK}/look/{PLAYER}_cloth_look.json"))
        mis = C.build_materials(look)
        for g, p in info["caches"].items():
            C.assign(unreal.load_asset(p), mis)
        if info.get("shoes"):
            sh = unreal.load_asset(info["shoes"])
            for k in range(len(sh.static_materials)):
                sh.set_material(k, mis["MI_cloth_leather"])
            EAL.save_asset(info["shoes"])
        info["materials"] = {k: v.get_path_name() for k, v in mis.items()}
    json.dump(info, open(C.INFO, "w"), indent=1)
    if "scene" in steps:
        LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        LES.load_level("/Game/DT/Maps/DT_Main")
        mh = next(a for a in C.EAS.get_all_level_actors() if a.get_actor_label() == "MH_" + PV)
        actors = C.spawn_actors(mh, info)
        C.spawn_shoes(mh, info)
        LES.save_current_level()
        seq = unreal.load_asset(f"{ROOT}/Seq/SEQ_MH_{PV}")
        n = seq.get_playback_end()
        # remove earlier cloth bindings
        for b in list(seq.get_possessables()):
            if "_cloth_" in str(b.get_display_name()) or any(isinstance(t, unreal.MovieSceneGeometryCacheTrack) for t in b.get_tracks()):
                b.remove()
        actors = [a for a in C.EAS.get_all_level_actors() if a.get_actor_label().startswith("MH_" + PV + "_cloth_") and isinstance(a, unreal.GeometryCacheActor)]
        C.add_tracks(seq, actors, n, (n / 30.0) / (n * 1001 / 30000))
        EAL.save_asset(seq.get_path_name())
        LES.save_current_level()
    log("CLOTH OK", list(info["caches"]))
except Exception:
    log("CLOTH FAILED\n" + traceback.format_exc())
