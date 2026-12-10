"""Interim props for the hands lab: instrument + bow static meshes and props.json from a retarget blend (bl_retarget.py output),
until the [instrument] agent's meshes and the [motion] agent's bakes take over. Blender, read-only on the sources.

  blender -b <work>/anim/<player>_retarget[_tag].blend -P tools/musician/unreal/bl_props_interim.py -- <player> --out <dir> [--tag t]
          [--assets tools/train3d/quartet3d_assets.json] [--check-frames 200,660]

The retarget blend holds the source rig (`<player>`, scaled to the scene, 0.95) whose bones `instrument` and `bow` carry the props,
and the MetaHuman armature (`mh_<...>`) with the baked body animation. Both live in one Blender world, so the props' world motion
can be written in the MetaHuman's Unreal component space exactly as bl_retarget.py writes the body:
    u = 100 * S * Rmw^T (w - t_mw)          S = diag(1, -1, 1), Rmw / t_mw: the MetaHuman armature's world rotation / translation
For a bone with world rotation Rw and position Pw, a point with bone-local coordinates b (scene metres) lands at
    u = R_ue (100 S b) + P_ue,   R_ue = S Rmw^T Rw S,   P_ue = 100 S Rmw^T (Pw - t_mw)
so the static mesh is written with vertices b (Blender), which the FBX import (-Z forward, Y up) turns into 100 S b in Unreal,
and the actor gets (R_ue, P_ue). The geometry is the full-resolution model with real strings / bow hair, made exactly as
tools/unreal/blender_export_players.py does for the main project (same functions), material slots named <player>_<part>_<i>
so the Unreal side can reuse /Game/DT/Players/<player>/MI_<player>_<part>_<i>.

Out (<dir>):
  SM_<tag>_instrument.fbx, SM_<tag>_bow.fbx       static meshes in the bone frames
  <tag>_props.json                                 docs/MUSICIAN.md "props.json" (cm, Unreal axes, quaternion xyzw), plus
                                                   "checks": MetaHuman bone positions at known frames, in component space and in
                                                   each prop's local frame (the Unreal side re-evaluates them: frame conventions)
"""
import json
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix

own = sys.argv[sys.argv.index("--") + 1:]
PLAYER = own[0]


def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default


HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
OUT = opt("--out", "T:/unreal/musician/unreal/bake")
TAG = opt("--tag", PLAYER + "_interim")
ASSETS_F = opt("--assets", os.path.join(REPO, "tools", "train3d", "quartet3d_assets.json"))
CHECK_FRAMES = [int(v) for v in opt("--check-frames", "200,660").split(",")]
CHECK_BONES = ["hand_l", "index_03_l", "middle_03_l", "ring_03_l", "thumb_03_l", "hand_r", "index_03_r", "thumb_03_r", "middle_03_r"]
os.makedirs(OUT, exist_ok=True)
T0 = time.time()


def log(*a):
    print(f"[props {time.time() - T0:6.1f}s]", *a, flush=True)


# the export helpers of the main project (full-resolution models, real strings, bow hair), without running its export loop
src_txt = open(os.path.join(REPO, "tools", "unreal", "blender_export_players.py"), encoding="utf-8").read()
src_txt = src_txt.split("\nfor p in PEOPLE:")[0]
argv0 = sys.argv
sys.argv = [argv0[0], "--", "--out", os.path.join(OUT, "_exp"), "--assets", ASSETS_F, "--person", PLAYER]
EXP = {"__file__": os.path.join(REPO, "tools", "unreal", "blender_export_players.py"), "__name__": "export_players_lib"}
exec(compile(src_txt, EXP["__file__"], "exec"), EXP)
sys.argv = argv0
ASSETS = json.load(open(ASSETS_F))

sc = bpy.context.scene
src = bpy.data.objects[PLAYER]
mh = next(o for o in bpy.data.objects if o.type == "ARMATURE" and o.name.startswith("mh_"))
act = src.animation_data.action
F0, F1 = int(act.frame_range[0]), int(act.frame_range[1])
mact = mh.animation_data.action
log("source", src.name, act.name, (F0, F1), "scale", tuple(src.scale), "| MetaHuman", mh.name, mact.name, tuple(mact.frame_range))

MW = np.array(mh.matrix_world)
s_mw = np.linalg.norm(MW[:3, 0])
Rmw = MW[:3, :3] / s_mw
tmw = MW[:3, 3]
S = np.diag([1.0, -1.0, 1.0])


def to_ue_point(w):
    return 100.0 * S @ (Rmw.T @ (np.asarray(w) - tmw))


def bone_world(arm, name):
    m = np.array(arm.matrix_world) @ np.array(arm.pose.bones[name].matrix)
    s = np.linalg.norm(m[:3, :3], axis=0)
    return m[:3, :3] / s, m[:3, 3], s


def quat_xyzw(R):
    q = Matrix(R.tolist()).to_quaternion()
    return [q.x, q.y, q.z, q.w]


def prop_ue(bone):
    Rw, Pw, _ = bone_world(src, bone)
    return S @ Rmw.T @ Rw @ S, to_ue_point(Pw)


# ---------------------------------------------------------------- meshes (at frame F0; geometry in the bone frame)
sc.frame_set(F0)
bpy.context.view_layer.update()
meshes_info = {}
markers = {}
for part in ("instrument", "bow"):
    old = bpy.data.objects[f"{PLAYER}_{part}"]
    path = ASSETS[PLAYER][part]
    kind = next(k for k in ("cello", "viola", "violin") if k in os.path.basename(path))
    o, mk = EXP["full_res"](old, path, f"{PLAYER}_{part}")
    (EXP["add_strings"] if part == "instrument" else EXP["add_bow_hair"])(o, mk, kind)
    bpy.context.view_layer.update()
    Rw, Pw, sc_b = bone_world(src, part)
    Wo = np.array(o.matrix_world)
    me = o.data
    co = np.array([v.co for v in me.vertices])
    wpts = (Wo[:3, :3] @ co.T).T + Wo[:3, 3]
    b = (Rw.T @ (wpts - Pw).T).T                                        # bone-local, scene metres
    o.parent = None
    o.matrix_world = Matrix.Identity(4)
    me.vertices.foreach_set("co", b.astype(np.float32).ravel())
    me.update()
    for i, slot in enumerate(o.material_slots):
        slot.material.name = f"{PLAYER}_{part}_{i}"
    name = f"SM_{TAG}_{part}"
    o.name = me.name = name
    ue_local = (100.0 * (S @ b.T)).T
    markers[part] = {k: (100.0 * S @ (Rw.T @ ((Wo[:3, :3] @ np.array(v)) + Wo[:3, 3] - Pw))).round(4).tolist() for k, v in mk.items()}
    meshes_info[part] = {"kind": kind, "source": path, "fbx": f"{OUT}/{name}.fbx", "asset": name,
                         "materials": [s.material.name for s in o.material_slots], "vertices": len(me.vertices),
                         "ue_bounds_cm": [ue_local.min(axis=0).round(3).tolist(), ue_local.max(axis=0).round(3).tolist()],
                         "ue_probe_vertex": {"index": 0, "cm": ue_local[0].round(4).tolist()}}
    bpy.ops.object.select_all(action="DESELECT")
    o.hide_set(False)
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.export_scene.fbx(filepath=meshes_info[part]["fbx"], use_selection=True, object_types={"MESH"},
                             apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE",
                             use_mesh_modifiers=False, use_tspace=False, axis_forward="-Z", axis_up="Y",
                             embed_textures=False, path_mode="AUTO", bake_anim=False, use_custom_props=False)
    log("mesh", part, kind, len(me.vertices), "verts, slots", meshes_info[part]["materials"], "bounds cm", meshes_info[part]["ue_bounds_cm"])
    bpy.data.objects.remove(o)

# ---------------------------------------------------------------- per-frame transforms (no mesh evaluation needed)
for o in bpy.data.objects:
    if o.type == "MESH":
        for m in o.modifiers:
            m.show_viewport = False
tracks = {p: {"p": [], "q": []} for p in ("instrument", "bow")}
checks = []
prev = {}
for f in range(F0, F1 + 1):
    sc.frame_set(f)
    for p in ("instrument", "bow"):
        R, P = prop_ue(p)
        q = np.array(quat_xyzw(R))
        if p in prev and np.dot(prev[p], q) < 0:
            q = -q
        prev[p] = q
        tracks[p]["p"].append([round(float(v), 4) for v in P])
        tracks[p]["q"].append([round(float(v), 6) for v in q])
    if f in CHECK_FRAMES:
        c = {"frame": f - F0, "component": {}, "local": {p: {} for p in tracks}}
        props_now = {p: prop_ue(p) for p in tracks}
        for bn in CHECK_BONES:
            u = to_ue_point(bone_world(mh, bn)[1])
            c["component"][bn] = u.round(4).tolist()
            for p, (R, P) in props_now.items():
                c["local"][p][bn] = (R.T @ (u - P)).round(4).tolist()
        checks.append(c)
log("tracks", F1 - F0 + 1, "frames")

out = {"version": 1, "fps": 30, "frames": F1 - F0 + 1, "first_frame": F0, "player": PLAYER, "tag": TAG,
       "units": "cm, Unreal axes, quaternion xyzw; transforms of the prop actors in the MetaHuman's component space (actor at the origin, no rotation)",
       "source": {"blend": bpy.data.filepath, "action": act.name, "mh_action": mact.name},
       "props": {p: {"kind": meshes_info[p]["kind"], "static_mesh": f"/Game/Musician/Instruments/Interim/{meshes_info[p]['asset']}",
                     "mesh": meshes_info[p], **tracks[p]} for p in tracks},
       "markers": markers, "checks": checks}
json.dump(out, open(f"{OUT}/{TAG}_props.json", "w"))
log("wrote", f"{OUT}/{TAG}_props.json", "checks at", [c["frame"] for c in checks])
for c in checks:
    log("check frame", c["frame"], "index_03_l in instrument", c["local"]["instrument"]["index_03_l"], "hand_r in bow", c["local"]["bow"]["hand_r"])
