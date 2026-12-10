"""Train motion in the Unreal build (called from ue_scene.py; nothing here runs unless the bake exists).

The physics is NOT reimplemented here: tools/train3d/trainshake_bake.mjs runs the web's model (src/train/trainshake.js) in Node
and writes <src>/trainshake/car_body.json (per-frame car-body transform about its centre of mass, and the operator shake of the
coach-mounted cameras). This module only puts it into the level and the sequences:

  scene      rig_scene(spawn): an actor `CoachRig` at the car body's centre of mass; the coach meshes (made Movable), the four
             players and the coach-mounted cameras (Default, Aisle, Close: inside the coach) are attached to it. The land
             outside, the sky, the sun and the camera outside the coach (Window) stay in the world, so the coach visibly
             moves past them.
  sequences  key_sequence(seq, actors, n, cam, cam_binding): a transform track on CoachRig with one key per frame (0..n, key n =
             key 0: seamless loop), and for a coach-mounted camera its operator shake as relative keys on its own binding.

Switch off: delete <src>/trainshake/car_body.json and rebuild (scene, sequences). The MetaHuman project builds from its own
src copy (DT_SRC); since round 4 that copy has the same car_body.json (its MetaHuman, garments and hand cameras ride CoachRig through
tools/unreal/metahuman/mh_common.ride_coach).
"""
import json
import os

import unreal

from dt_common import SRC, log

FILE = SRC + "/trainshake/car_body.json"
RIG = "CoachRig"
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
V = unreal.Vector
_cache = {}


def data():
    if not os.path.exists(FILE):
        return None
    m = os.path.getmtime(FILE)
    if _cache.get("m") != m:
        _cache["d"] = json.load(open(FILE))
        _cache["m"] = m
    return _cache["d"]


def _rot(R):
    """row-major 3x3 (Unreal axes, columns = images of the basis vectors) -> Rotator"""
    return unreal.MathLibrary.make_rot_from_xz(V(R[0], R[3], R[6]), V(R[2], R[5], R[8]))


def _mul(R, v):
    return V(R[0] * v.x + R[1] * v.y + R[2] * v.z, R[3] * v.x + R[4] * v.y + R[5] * v.z, R[6] * v.x + R[7] * v.y + R[8] * v.z)


def rig_scene(spawn):
    d = data()
    if not d:
        log("train motion: off (no " + FILE + ")")
        return None
    actors = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    rig = spawn(unreal.StaticMeshActor, V(*d["pivot_cm"]), unreal.Rotator(0, 0, 0), label=RIG, folder="Coach")
    rig.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    n = 0
    for label, a in actors.items():
        folder = str(a.get_folder_path())
        mounted_cam = label.startswith("Cam_") and label[4:] in d["cameras"]
        if not (folder.startswith("Coach") or folder == "Players" or mounted_cam):
            continue
        root = a.get_editor_property("root_component")
        try:
            root.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        except Exception:
            pass
        a.attach_to_actor(rig, "", unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, unreal.AttachmentRule.KEEP_WORLD, False)
        n += 1
    log("train motion: %s at %s cm carries %d actors (coach, players, cameras %s); speed %.1f m/s, %d keys"
        % (RIG, d["pivot_cm"], n, list(d["cameras"]), d["speed"], d["keys"]))
    return rig


def _keys(section, values, n):
    ch = section.get_all_channels()[:9]
    for k in range(n):
        f = unreal.FrameNumber(k)
        for c, v in zip(ch[:6], values[k]):
            c.add_key(f, float(v), interpolation=unreal.MovieSceneKeyInterpolation.AUTO)
    for c in ch[6:9]:
        c.set_default(1.0)


def key_sequence(seq, actors, n, cam=None, cam_binding=None):
    d = data()
    rig = actors.get(RIG)
    if not d or rig is None:
        return
    keys = min(d["keys"], n + 1)
    base = rig.get_actor_location()
    vals = []
    for k in range(keys):
        L, r = d["rig"]["loc"][k], _rot(d["rig"]["rot"][k])
        vals.append((base.x + L[0], base.y + L[1], base.z + L[2], r.roll, r.pitch, r.yaw))
    b = seq.add_possessable(rig)
    sec = b.add_track(unreal.MovieScene3DTransformTrack).add_section()
    sec.set_range(0, n)
    _keys(sec, vals, keys)
    c = d["cameras"].get(cam) if cam else None
    if c and cam_binding is not None:
        a = actors["Cam_" + cam]
        root = a.get_editor_property("root_component")
        rl, rr = root.get_editor_property("relative_location"), root.get_editor_property("relative_rotation")
        fwd, up = unreal.MathLibrary.get_forward_vector(rr), unreal.MathLibrary.get_up_vector(rr)
        cv = []
        for k in range(keys):
            L, R = c["loc"][k], c["rot"][k]
            r = unreal.MathLibrary.make_rot_from_xz(_mul(R, fwd), _mul(R, up))
            cv.append((rl.x + L[0], rl.y + L[1], rl.z + L[2], r.roll, r.pitch, r.yaw))
        csec = cam_binding.add_track(unreal.MovieScene3DTransformTrack).add_section()
        csec.set_range(0, n)
        _keys(csec, cv, keys)
