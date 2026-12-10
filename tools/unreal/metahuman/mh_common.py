"""Shared helpers of the MetaHuman pilot scripts (run inside UnrealEditor-Cmd; see mh.ps1)."""
import json
import os
import time

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
WORK = CFG["work"]
PLAYER = os.environ.get("MH_PLAYER", CFG["player"])
VARIANT = os.environ.get("MH_VARIANT", "")           # e.g. "B": a second candidate character MHC_<player>_B next to MHC_<player>
PV = PLAYER + ("_" + VARIANT if VARIANT else "")
ROOT = CFG["mh_root"]
EAL = unreal.EditorAssetLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()
T0 = time.time()


def log(*a):
    s = " ".join(str(x) for x in a)
    unreal.log("[MH] " + s)
    with open(os.path.join(CFG["logs"], "mh.log"), "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%m-%d %H:%M:%S')} {time.time() - T0:6.1f}s] {s}\n")


def subsystem():
    return unreal.get_editor_subsystem(unreal.MetaHumanCharacterEditorSubsystem)


def character(name=None, create=True):
    name = name or os.environ.get("MH_CHAR") or "MHC_" + PV
    path = f"{ROOT}/{name}"
    if EAL.does_asset_exist(path):
        return unreal.load_asset(path)
    if not create:
        raise RuntimeError("missing " + path)
    return TOOLS.create_asset(asset_name=name, package_path=ROOT, asset_class=unreal.MetaHumanCharacter,
                              factory=unreal.new_object(type=unreal.MetaHumanCharacterFactoryNew))


class Editing:
    """with Editing(character) as sub: ...   registers the character with the MetaHuman subsystem."""

    def __init__(self, ch):
        self.ch = ch

    def __enter__(self):
        s = subsystem()
        if not s.try_add_object_to_edit(self.ch):
            raise RuntimeError("cannot open the character for editing")
        return s

    def __exit__(self, *a):
        s = subsystem()
        if s.is_object_added_for_editing(self.ch):
            s.remove_object_to_edit(self.ch)
        return False


def export_fbx(asset, file):
    t = unreal.AssetExportTask()
    t.object = asset
    t.filename = file
    t.automated = True
    t.replace_identical = True
    t.prompt = False
    o = unreal.FbxExportOption()
    o.ascii = False
    o.level_of_detail = False
    o.vertex_color = False
    o.collision = False
    t.options = o
    t.exporter = unreal.SkeletalMeshExporterFBX()
    if not unreal.Exporter.run_asset_export_task(t):
        raise RuntimeError("fbx export failed " + file)


def export_geometry(ch, sub=None):
    """Head and body skeletal meshes of the character's current state -> /Game/MH/<pv>/geo and <work>/body/<pv>_mh_body|head.fbx"""
    g = unreal.MetaHumanGeometryExportParams()
    g.project_path = f"{ROOT}/{PV}/geo"
    g.head_skeletal_mesh = True
    g.body_skeletal_mesh = True
    g.overwrite_existing_assets = True
    unreal.MetaHumanCharacterExportBlueprintLibrary.export_geometry(ch, g)
    for part in ("Body", "Head"):
        a = unreal.load_asset(f"{ROOT}/{PV}/geo/{ch.get_name()}_{part}")
        export_fbx(a, f"{WORK}/body/{PV}_mh_{part.lower()}.fbx")


def apply_body(ch, s):
    """Body constraints from <work>/body/<player>_body.json."""
    f = f"{WORK}/body/{PLAYER}_body.json"
    want = json.load(open(f)).get("constraints", {}) if os.path.exists(f) else {}
    bc = list(s.get_body_constraints(ch))
    unknown = set(want) - {str(c.name) for c in bc}
    if unknown:
        raise RuntimeError(f"unknown constraints {unknown}")
    for c in bc:
        n = str(c.name)
        c.is_active = n in want
        if n in want:
            c.target_measurement = float(want[n])
    s.set_body_constraints(ch, bc)
    s.commit_body_state(ch)
    return {str(c.name): {"value": round(c.target_measurement, 2), "min": round(c.min_measurement, 2), "max": round(c.max_measurement, 2), "active": bool(c.is_active)}
            for c in s.get_body_constraints(ch)}


def ride_coach(actor, eas=None):
    """Round 4 (train motion): attach an actor to the coach's moving rig `CoachRig` (tools/unreal/ue_trainshake.py) if the level has one,
    keeping its world transform; makes its root Movable. Returns the rig or None (no train motion in this build).
    A level attachment of an ACTOR to the rig persists (the rig is a plain StaticMeshActor); only attachments TO the MetaHuman
    blueprint's own components are lost on save (they are re-created by its construction script)."""
    eas = eas or unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    rig = next((a for a in eas.get_all_level_actors() if a.get_actor_label() == "CoachRig"), None)
    if rig is None or actor is None:
        return None
    try:
        actor.get_editor_property("root_component").set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    except Exception:
        pass
    k = unreal.AttachmentRule.KEEP_WORLD
    actor.attach_to_actor(rig, "", k, k, k, False)
    return rig
