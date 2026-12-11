"""[look] Reimport the instrument static meshes IN PLACE from the smoothed-normal FBX (bl_inst_smooth_normals.py; vertex positions
identical to the [instrument] build) and put the wood material on the body slot. References (DT_Main actors, sequences) are kept;
every slot's material is restored by slot name, then <Kind>_Body -> /Game/Look/Instruments/MI_LK_Wood_<Kind>.

    mh.ps1 ../look/ue_look_inst_mesh.py -Cmd [-Set "LK_KINDS=cello,violin,viola;LK_FBX_DIR=T:/unreal/musician/look/instrument;LK_WOOD=1"]
Undo: reimport from T:/unreal/musician/instrument/<kind>/SM_<Kind>.fbx with LK_FBX_DIR pointing there and LK_WOOD=0 (restores the old
body material MI_MI_Body_<Kind>), or copy the backed-up .uasset files back with the editor closed."""
import json, os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log, EAL, TOOLS
KINDS = os.environ.get("LK_KINDS", "cello,violin,viola").split(",")
FD = os.environ.get("LK_FBX_DIR", "T:/unreal/musician/look/instrument")
WOOD = os.environ.get("LK_WOOD", "1") == "1"
DEST = "/Game/Musician/Instruments"
R = {}
def bounds(sm):
    b = sm.get_bounding_box(); return [round(b.min.x, 4), round(b.min.y, 4), round(b.min.z, 4), round(b.max.x, 4), round(b.max.y, 4), round(b.max.z, 4)]
try:
    for kind in KINDS:
        KC = kind.capitalize(); path = f"{DEST}/SM_{KC}"
        sm = unreal.load_asset(path)
        mats = {str(s.material_slot_name): s.material_interface for s in sm.static_materials}
        b0 = bounds(sm); tri0 = sm.get_num_triangles(0)
        t = unreal.AssetImportTask(); t.filename = f"{FD}/SM_{KC}.fbx"; t.destination_path = DEST; t.destination_name = f"SM_{KC}"
        t.replace_existing = True; t.automated = True; t.save = True
        o = unreal.FbxImportUI()
        o.import_mesh = True; o.import_as_skeletal = False; o.import_animations = False; o.import_materials = False; o.import_textures = False
        o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
        s_ = o.static_mesh_import_data
        s_.combine_meshes = True; s_.auto_generate_collision = False; s_.generate_lightmap_u_vs = False; s_.remove_degenerates = False
        s_.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
        try: s_.set_editor_property("build_nanite", False)
        except Exception: pass
        t.options = o
        TOOLS.import_asset_tasks([t])
        sm = unreal.load_asset(path)
        miss = []
        for i, s in enumerate(sm.static_materials):
            nm = str(s.material_slot_name)
            m = mats.get(nm)
            if WOOD and nm.endswith("_Body"):
                m = unreal.load_asset(f"/Game/Look/Instruments/MI_LK_Wood_{KC}")
            if m is None:          # round-2 slots of the re-meshed bodies (bl_inst_remesh.py): borrow the instrument's own materials
                src = next((k for k in mats if ("Ebony" in k) and nm.endswith("_Chinrest")), None) or \
                      next((k for k in mats if ("Tuner" in k or "Metal" in k) and nm.endswith("_ChinrestMetal")), None)
                if src: m = mats[src]
                elif nm.endswith("_FHole"): m = unreal.load_asset("/Game/DT/Mat/MI_Black")
            if m is not None: sm.set_material(i, m)
            else: miss.append(nm)
        EAL.save_asset(path, only_if_is_dirty=False)
        R[kind] = {"bounds_before": b0, "bounds_after": bounds(sm), "tris_before": tri0, "tris_after": sm.get_num_triangles(0),
                   "slots": len(sm.static_materials), "missing": miss, "body_was": mats.get(f"{KC}_Body").get_path_name() if mats.get(f"M_{KC}_Body") is None and mats.get(f"{KC}_Body") else str(mats.get(f"M_{KC}_Body").get_path_name() if mats.get(f"M_{KC}_Body") else None)}
        log("inst mesh", kind, R[kind])
    json.dump(R, open("T:/unreal/musician/look/instrument/ue_inst_mesh.json", "w"), indent=1)
    log("LOOK INST MESH OK")
except Exception:
    log("LOOK INST MESH FAILED", traceback.format_exc())
