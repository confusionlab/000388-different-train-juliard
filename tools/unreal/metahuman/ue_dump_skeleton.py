"""Reference pose of the fitted MetaHuman body and head skeletal meshes -> <work>/body/<player>_mh_refpose.json
(per bone: parent, component-space location in cm and rotation quaternion xyzw, Unreal axes). The mesh's own reference pose is read
from a spawned component (the skeleton asset only has the archetype's proportions).   mh.ps1 ue_dump_skeleton.py"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    out = {}
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for part in ("Body", "Head"):
        mesh = unreal.load_asset(f"{ROOT}/{PLAYER}/geo/MHC_{PLAYER}_{part}")
        actor = eas.spawn_actor_from_class(unreal.SkeletalMeshActor, unreal.Vector(0, 0, 0))
        comp = actor.skeletal_mesh_component
        comp.set_skinned_asset_and_update(mesh)
        bones = {}
        for i in range(comp.get_num_bones()):
            n = comp.get_bone_name(i)
            t = comp.get_socket_transform(n, unreal.RelativeTransformSpace.RTS_COMPONENT)
            p = comp.get_parent_bone(n)
            bones[str(n)] = {"parent": None if str(p) == "None" else str(p), "p": [t.translation.x, t.translation.y, t.translation.z],
                             "q": [t.rotation.x, t.rotation.y, t.rotation.z, t.rotation.w]}
        out[part] = {"skeleton": mesh.skeleton.get_path_name(), "bones": bones}
        log(part, len(bones), "bones; pelvis", bones["pelvis"]["p"], "head", bones["head"]["p"], "hand_l", bones["hand_l"]["p"] if "hand_l" in bones else "")
        eas.destroy_actor(actor)
    json.dump(out, open(f"{WORK}/body/{PLAYER}_mh_refpose.json", "w"))
    log("SKELETON OK")
except Exception:
    log("SKELETON FAILED\n" + traceback.format_exc())
