"""Key the procedural engine's headless bake onto the players' Blender armatures (the single-source path to Unreal).

  blender --background --factory-startup --python tools/unreal/blender_procplay_keys.py -- \
          [--bake T:/dt-work/quartet3d/procplay/bake] [--src T:/dt-work/quartet3d/perf_long] [--out T:/dt-work/quartet3d/procplay/work]
          [--person P]

In : <bake>/<person>.json (tools/train3d/procplay_bake.mjs: three.js / glTF bone locals per frame), <bake>/<person>_clipcheck.json
     (the captured clip <person>_play read the same way in the browser), <src>/blend/<person>_anim.blend (read only).
Out: <out>/blend/<person>_anim.blend: the same file with a new action <person>_procplay (one key per source frame, every bone)
     made active; <out>/solve/quartet.json and <out>/seg/audio.wav copied (what blender_export_players.py / dt.ps1 export read);
     <out>/keys_report.json: conversion check against the captured clip, and the keyed action read back against the bake.

The web GLBs were exported from these .blend files by Blender's glTF exporter, which writes a bone's local transform as
parent.matrix^-1 @ bone.matrix (armature space) and the armature's root bones with the Y-up conversion in front
(A @ bone.matrix, A: (x, y, z) -> (x, z, -y)). The inverse gives each pose bone's matrix_basis. The script checks this on the
captured clip first (the browser's reading of <person>_play against the .blend's own <person>_play) and refuses to key if it
does not match to 1e-3.

Then:  powershell -File tools/unreal/dt.ps1 export -Only players -Work T:/dt-work/quartet3d/procplay/work -Clip procplay ; dt.ps1 build ...
"""
import json
import math
import os
import re
import shutil
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix, Quaternion

own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
BAKE = opt("--bake", "T:/dt-work/quartet3d/procplay/bake")
SRC = opt("--src", "T:/dt-work/quartet3d/perf_long")
OUT = opt("--out", "T:/dt-work/quartet3d/procplay/work")
PEOPLE = [opt("--person")] if opt("--person") else ["cellist", "violin_left", "viola_right", "violin_right"]
os.makedirs(f"{OUT}/blend", exist_ok=True); os.makedirs(f"{OUT}/solve", exist_ok=True); os.makedirs(f"{OUT}/seg", exist_ok=True)
T0 = time.time()
def log(*a):
    print(f"[procplay-keys {time.time() - T0:6.1f}s]", *a, flush=True)

A = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))       # Blender Z-up -> glTF Y-up
Ai = A.inverted()
sanitize = lambda n: re.sub(r"[\[\]\.:/]", "", re.sub(r"\s", "_", n))      # three.js PropertyBinding.sanitizeNodeName

def trs(p, q):
    m = Quaternion((q[3], q[0], q[1], q[2])).to_matrix().to_4x4()
    m.translation = p
    return m

def gltf_local(pb):
    """the glTF exporter's local matrix of a pose bone (current pose)"""
    return (pb.parent.matrix.inverted() @ pb.matrix) if pb.parent else (A @ pb.matrix)

def qang(a, b):
    d = abs(a.dot(b)) / (a.magnitude * b.magnitude)
    return 2 * math.degrees(math.acos(min(1.0, d)))

report = {}
for person in PEOPLE:
    bpy.ops.wm.open_mainfile(filepath=f"{SRC}/blend/{person}_anim.blend")
    sc = bpy.context.scene
    arm = bpy.data.objects[person]
    ad = arm.animation_data or arm.animation_data_create()
    for tr in ad.nla_tracks:
        tr.mute = True
    bones = {sanitize(b.name): arm.pose.bones[b.name] for b in arm.data.bones}
    bake = json.load(open(f"{BAKE}/{person}.json"))
    chk = json.load(open(f"{BAKE}/{person}_clipcheck.json"))
    # ---- conversion check on the captured clip (and which Blender frame is source frame k)
    play = bpy.data.actions[f"{person}_play"]
    ad.action = play
    if hasattr(ad, "action_slot") and play.slots:
        ad.action_slot = play.slots[0]
    # (the GLBs went through post-processing after the .blend export, so a bone or two may differ in the clip itself: the
    # check is on the 95th percentile, outliers are listed)
    best = None
    for off in (0, 1, -1):
        eq, ep, bad = [], [], {}
        for fi, f in enumerate(chk["frames"]):
            sc.frame_set(f + off)
            for j, n in enumerate(chk["names"]):
                pb = bones.get(n)
                if not pb:
                    continue
                L = gltf_local(pb)
                q = chk["q"][fi][j]
                e = qang(L.to_quaternion(), Quaternion((q[3], q[0], q[1], q[2])))
                eq.append(e); ep.append((L.translation - Matrix.Translation(chk["p"][fi][j]).translation).length)
                if e > 0.2: bad[n] = round(max(bad.get(n, 0), e), 2)
        q95, p95 = float(np.percentile(eq, 95)), float(np.percentile(ep, 95))
        if best is None or q95 + p95 * 100 < best[1] + best[2] * 100:
            best = (off, q95, p95, float(max(eq)), bad)
    off, wq, wp, wmax, bad = best
    log(person, "conversion check vs captured clip: frame offset", off, "p95 angle", round(wq, 5), "deg (max", round(wmax, 3), "), p95 position", round(wp * 1000, 4), "mm; bones that differ in the GLB's own clip:", bad)
    if wq > 0.1 or wp > 1e-3:
        raise SystemExit(f"{person}: glTF -> Blender conversion does not match the captured clip ({wq:.4f} deg, {wp * 1000:.3f} mm)")
    # ---- the new action
    act = bpy.data.actions.get(f"{person}_procplay")
    if act:
        bpy.data.actions.remove(act)
    act = bpy.data.actions.new(f"{person}_procplay")
    act.use_fake_user = True
    ad.action = act
    if hasattr(act, "slots"):
        slot = act.slots.new(id_type="OBJECT", name=arm.name)
        ad.action_slot = slot
    nF = bake["frames"]
    frames = np.arange(nF, dtype=float) + off
    keyed = 0
    for n in bake["bones"]:
        pb = bones.get(n)
        if pb is None:
            continue
        b = pb.bone
        rest = (b.parent.matrix_local.inverted() @ b.matrix_local) if b.parent else b.matrix_local
        resti = rest.inverted()
        P, Qs = bake["p"][n], bake["q"][n]
        const = not isinstance(P[0], list)
        vq = np.zeros((nF, 4)); vl = np.zeros((nF, 3))
        prev = None
        for k in range(nF):
            Lg = trs(P if const else P[k], Qs[k])
            Lb = Lg if b.parent else (Ai @ Lg)
            basis = resti @ Lb
            q = basis.to_quaternion()
            qv = np.array([q.w, q.x, q.y, q.z])
            if prev is not None and np.dot(qv, prev) < 0:
                qv = -qv
            prev = qv
            vq[k] = qv; vl[k] = basis.translation
        pb.rotation_mode = "QUATERNION"
        for path, vals, cnt in ((f'pose.bones["{pb.name}"].rotation_quaternion', vq, 4), (f'pose.bones["{pb.name}"].location', vl, 3)):
            for i in range(cnt):
                fc = act.fcurve_ensure_for_datablock(arm, path, index=i) if hasattr(act, "fcurve_ensure_for_datablock") else act.fcurves.new(path, index=i)
                fc.keyframe_points.add(nF)
                fc.keyframe_points.foreach_set("co", np.stack([frames, vals[:, i]], axis=1).ravel())
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
                fc.update()
        keyed += 1
    sc.frame_start, sc.frame_end = int(frames[0]), int(frames[-1])
    # ---- read back: the keyed action against the bake (glTF locals), every 37th frame
    wq = wp = 0.0
    for k in range(0, nF, 37):
        sc.frame_set(int(frames[k]))
        for n in bake["bones"]:
            pb = bones.get(n)
            if pb is None:
                continue
            L = gltf_local(pb)
            P = bake["p"][n]; p = P if not isinstance(P[0], list) else P[k]; q = bake["q"][n][k]
            wq = max(wq, qang(L.to_quaternion(), Quaternion((q[3], q[0], q[1], q[2]))))
            wp = max(wp, (L.translation - Matrix.Translation(p).translation).length)
    log(person, "keyed", keyed, "bones x", nF, "frames; read back vs bake: max angle", round(wq, 5), "deg, max position", round(wp * 1000, 4), "mm")
    report[person] = dict(frame_offset=off, clip_check_p95_deg=round(best[1], 5), clip_check_p95_mm=round(best[2] * 1000, 4), clip_outliers=best[4], keyed_bones=keyed, frames=nF,
                          readback_deg=round(wq, 5), readback_mm=round(wp * 1000, 4), action=act.name, params=bake.get("params"))
    bpy.ops.wm.save_as_mainfile(filepath=f"{OUT}/blend/{person}_anim.blend")
    log("saved", f"{OUT}/blend/{person}_anim.blend")
for f in ("solve/quartet.json", "seg/audio.wav"):
    if os.path.exists(f"{SRC}/{f}"):
        shutil.copy2(f"{SRC}/{f}", f"{OUT}/{f}")
json.dump(report, open(f"{OUT}/keys_report.json", "w"), indent=1)
log("DONE", json.dumps({k: (v["clip_check_p95_deg"], v["readback_deg"]) for k, v in report.items()}))
