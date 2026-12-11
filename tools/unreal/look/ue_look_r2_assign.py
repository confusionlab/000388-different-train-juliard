"""[look] round 2: put the round-2 materials on the DT_Main actors (component overrides, saved in the map; the coach meshes, the garment
caches and the build's /Game/DT/Mat instances stay as they are).

    mh.ps1 ../look/ue_look_r2_assign.py -Cmd [-Set "LK_UNDO=<undo json>"]

coach  StaticMeshActors of the coach: slots using /Game/DT/Mat/MI_<WallCream|WallOlive|PaintGreige|Ceiling|Floor|Glass>
       -> /Game/Look/Coach/MI_LK_<same> (M_LK_Paint / M_LK_Floor / M_LK_Glass)
cloth  GeometryCache components (the garments): every M_cloth_fabric / M_cloth_tweed instance -> its MI_LK_* copy on M_LK_Fabric(Tweed)
       (map T:/unreal/musician/look/r2/fabric_map.json from ue_look_r2_assets.py)
Every replaced slot is logged to T:/unreal/musician/look/apply_log/r2_assign_<stamp>.json; LK_UNDO=<that file> puts the old materials
back. Rerun after a coach rebuild (ue_scene.py) or a garment re-dress (ue_cloth.py / mh_cloth.py), which re-create the actors."""
import json, os, sys, time, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log

COACH = {f"/Game/DT/Mat/MI_{n}.MI_{n}": f"/Game/Look/Coach/MI_LK_{n}" for n in ("WallCream", "WallOlive", "PaintGreige", "Ceiling", "Floor", "Glass")}
FAB = {k: v["new"] for k, v in json.load(open("T:/unreal/musician/look/r2/fabric_map.json")).items()}
UNDO = os.environ.get("LK_UNDO")
OUT = "T:/unreal/musician/look/apply_log"; os.makedirs(OUT, exist_ok=True)
LOG = []
try:
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    acts = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    n = {"coach": 0, "cloth": 0, "undo": 0}
    if UNDO:
        for e in json.load(open(UNDO)):
            a = acts.get(e["actor"])
            if not a: continue
            for c in a.get_components_by_class(unreal.MeshComponent):
                if c.get_name() == e["comp"]:
                    c.set_material(e["slot"], unreal.load_asset(e["old"]) if e["old"] else None); n["undo"] += 1
    else:
        cache = {}
        def mat(p):
            if p not in cache: cache[p] = unreal.load_asset(p)
            return cache[p]
        for lab, a in acts.items():
            for c in a.get_components_by_class(unreal.MeshComponent):
                gc = isinstance(c, unreal.GeometryCacheComponent)
                if not gc and not isinstance(c, unreal.StaticMeshComponent): continue
                for i in range(c.get_num_materials()):
                    m = c.get_material(i)
                    if m is None: continue
                    p = m.get_path_name()
                    new = (FAB.get(p) if gc else COACH.get(p))
                    if not new: continue
                    c.set_material(i, mat(new)); n["cloth" if gc else "coach"] += 1
                    LOG.append({"actor": lab, "comp": c.get_name(), "slot": i, "old": p, "new": new})
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    fn = f"{OUT}/r2_assign_{time.strftime('%m%d_%H%M%S')}.json"; json.dump(LOG, open(fn, "w"), indent=0)
    log("LOOK R2 ASSIGN OK", n, fn)
except Exception:
    log("LOOK R2 ASSIGN FAILED", traceback.format_exc()[-1500:])
