"""Cloth simulation of ONE garment of garments.blend (Blender cloth), written progressively to a PC2 point cache.

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_cloth_sim.py -- <g_skirt|g_bodice|g_sleeve_l|g_sleeve_r> [--end F] [--tag T]

Sim frames 0 .. T0+N_ANIM-1 (rest -> seated transition 0..T_POSE, hold, animation frame k = sim frame T0+k), 30 fps.
Goal (pin) = the skinned shape (Armature modifier before the cloth modifier), weights in vertex group 'goal' (contact zones = 1).
Colliders: c_skin (body + neck/shoulders, skinned), c_cello (copy of the instrument, collisions switched on at T_POSE+4),
c_skirt / c_bodice (skinned copies of the other garments) where relevant. Output: <cache>/<garment><tag>.pc2 (+ _progress.json).
The four garments are independent processes (run them in parallel, see cloth_sim_all.ps1).
"""
import bpy, sys, os, json, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

A = sys.argv[sys.argv.index("--") + 1:]
NAME = A[0]
END = int(A[A.index("--end") + 1]) if "--end" in A else T0 + N_ANIM - 1
TAG = A[A.index("--tag") + 1] if "--tag" in A else ""
os.makedirs(CACHE, exist_ok=True)

SETTINGS = {
    "g_skirt": dict(quality=10, mass=0.35, air_damping=1.0, tension_stiffness=40, compression_stiffness=40, shear_stiffness=20,
                    bending_stiffness=6.0, tension_damping=5, compression_damping=5, shear_damping=5, bending_damping=0.5,
                    pin_stiffness=1.0, colliders=["c_skin", "c_cello"], dist=0.0035, self=False),
    "g_bodice": dict(quality=10, mass=0.18, air_damping=1.0, tension_stiffness=15, compression_stiffness=15, shear_stiffness=5,
                     bending_stiffness=0.6, tension_damping=5, compression_damping=5, shear_damping=5, bending_damping=0.5,
                     pin_stiffness=1.0, colliders=["c_skin", "c_cello", "c_skirt"], dist=0.0035, self=False),
    "g_sleeve_l": dict(quality=12, mass=0.06, air_damping=2.0, tension_stiffness=12, compression_stiffness=2, shear_stiffness=2,   # r3: tension 8 -> 12
                       bending_stiffness=0.25, tension_damping=5, compression_damping=2, shear_damping=2, bending_damping=0.3,
                       pin_stiffness=0.6, colliders=["c_skin", "c_cello", "c_skirt", "c_bodice"], dist=0.003, self=True, shrink=-0.10),
}
SETTINGS["g_sleeve_r"] = SETTINGS["g_sleeve_l"]
# suits (bl_suit_build.py): worsted wool, ~1 cm resolution; the jacket carries a lining and canvas (heavier, stiffer)
# trousers: low skin friction + softer tension (violin_left: with friction 3 / tension 30 the fabric could not slide up the shin in the
# rest -> seated transition and the bent knee tore through it); no instrument collider (violins rest on the lap)
SETTINGS["g_trousers"] = dict(quality=12, mass=0.30, air_damping=1.0, tension_stiffness=18, compression_stiffness=18, shear_stiffness=15,
                              bending_stiffness=4.0, tension_damping=5, compression_damping=5, shear_damping=5, bending_damping=0.5,
                              pin_stiffness=1.0, colliders=["c_skin"], dist=0.004, self=False, friction=0.8)
SETTINGS["g_jacket"] = dict(quality=8, mass=0.40, air_damping=1.0, tension_stiffness=35, compression_stiffness=35, shear_stiffness=20,
                            bending_stiffness=8.0, tension_damping=5, compression_damping=5, shear_damping=5, bending_damping=0.5,
                            pin_stiffness=1.0, colliders=["c_skin", "c_cello", "c_trousers", "c_shirt"], dist=0.004, self=False)
SETTINGS["g_jsleeve_l"] = dict(quality=8, mass=0.30, air_damping=1.0, tension_stiffness=25, compression_stiffness=6, shear_stiffness=10,
                               bending_stiffness=5.0, tension_damping=5, compression_damping=5, shear_damping=5, bending_damping=0.5,
                               pin_stiffness=1.0, colliders=["c_skin", "c_cello", "c_jacket"], dist=0.0035, self=False)
SETTINGS["g_jsleeve_r"] = SETTINGS["g_jsleeve_l"]
# dress (bl_suit_build.py style "dress"): crepe / jersey skirt; the bodice uses the cellist's bodice settings (g_bodice)
SETTINGS["g_dskirt"] = dict(quality=10, mass=0.25, air_damping=1.0, tension_stiffness=15, compression_stiffness=15, shear_stiffness=5,
                            bending_stiffness=1.2, tension_damping=5, compression_damping=5, shear_damping=5, bending_damping=0.5,
                            pin_stiffness=1.0, colliders=["c_skin", "c_jacket"], dist=0.004, self=True)
# round 2: the skirt also collides with the bodice (its skinned copy c_jacket): the bodice runs ~12 cm under the waistband and the skirt,
# pulled in by gravity and its 0.45 hip pins, fell through it; and self collision: in the seated hip crease the skirt's own folds
# intersected (jagged streaks under viola_right's waistband); +7 % sim time (0.66 vs 0.62 s/frame)
cfg = dict(SETTINGS[NAME])
for kv in A:
    if kv.startswith("--set="):                     # --set=key:value,key:value  (quick tuning)
        for it in kv[6:].split(","):
            k, v = it.split(":"); cfg[k] = type(cfg.get(k, 1.0))(float(v)) if not isinstance(cfg.get(k), bool) else v == "1"

for kv in A:
    if kv.startswith("--drop-coll="):               # r3: e.g. --drop-coll=c_cello for the string-arm sleeve: the solved left hand / forearm
        drop = kv.split("=", 1)[1].split(",")       # reach into the cello's upper bout, the cello then scraped the tulle up the arm
        cfg["colliders"] = [c for c in cfg["colliders"] if c not in drop]
cfg["colliders"] = [c for c in cfg["colliders"] if c == "c_cello" or c in bpy.data.objects]     # e.g. no c_skirt in a dress scene
print("SIM colliders", cfg["colliders"], flush=True)
sc = bpy.context.scene
sc.render.fps = FPS; sc.frame_start = 0; sc.frame_end = END
sc.use_gravity = True; sc.gravity = (0, 0, -9.81)
ob = bpy.data.objects[NAME]

# ---- colliders
cc = bpy.data.collections.new("coll_" + NAME); sc.collection.children.link(cc)
cel = bpy.data.objects[INSTR_NAME]
cello_c = cel.copy(); cello_c.data = cel.data.copy(); cello_c.name = "c_cello"
cello_c.parent = cel.parent; cello_c.parent_type = cel.parent_type; cello_c.parent_bone = cel.parent_bone
cello_c.matrix_parent_inverse = cel.matrix_parent_inverse.copy()
bpy.data.collections["colliders"].objects.link(cello_c); cello_c.hide_render = True
for nm in cfg["colliders"]:
    o = bpy.data.objects[nm]
    if o.name not in cc.objects: cc.objects.link(o)
    if not any(m.type == "COLLISION" for m in o.modifiers):
        o.modifiers.new("Collision", "COLLISION")
    cs = o.collision
    cs.thickness_outer = 0.0015 if nm != "c_cello" else 0.002
    cs.thickness_inner = 0.01
    cs.cloth_friction = cfg.get("friction", 3.0) if nm in ("c_skin", "c_skirt", "c_bodice", "c_trousers", "c_jacket", "c_shirt") else 1.0   # --set=friction:x
    cs.damping = 0.2
    cs.use_culling = True
# the cello collides only once the body is seated (it overlaps the standing rest pose)
if "c_cello" in cfg["colliders"]:
    cello_c.collision.use = False; cello_c.collision.keyframe_insert("use", frame=T_POSE + 3)
    cello_c.collision.use = True; cello_c.collision.keyframe_insert("use", frame=T_POSE + 4)

# ---- cloth
cm = ob.modifiers.new("Cloth", "CLOTH")
st = cm.settings
for k in ("quality", "mass", "air_damping", "tension_stiffness", "compression_stiffness", "shear_stiffness", "bending_stiffness",
          "tension_damping", "compression_damping", "shear_damping", "bending_damping", "pin_stiffness"):
    setattr(st, k, cfg[k])
st.vertex_group_mass = "goal"
st.time_scale = 1.0
if cfg.get("shrink"):
    st.vertex_group_shrink = "shrink"; st.shrink_min = cfg["shrink"]
co = cm.collision_settings
co.use_collision = True; co.collection = cc; co.distance_min = cfg["dist"]; co.collision_quality = 4
co.vertex_group_object_collisions = "nocoll"      # Blender: triangles of this group are IGNORED by object collisions
co.impulse_clamp = 0.05
co.use_self_collision = cfg["self"]
if cfg["self"]:
    co.self_distance_min = 0.0022; co.self_friction = 2.0; co.self_impulse_clamp = 0.05
pc = cm.point_cache; pc.frame_start = 0; pc.frame_end = END

out = os.path.join(CACHE, NAME + TAG + ".pc2")
prog = os.path.join(CACHE, NAME + TAG + "_progress.json")
n = len(ob.data.vertices)
W = PC2Writer(out, n, 0.0, 1.0)
t0 = time.time()
dg = bpy.context.evaluated_depsgraph_get()
bad = 0
for f in range(0, END + 1):
    sc.frame_set(f)
    e = ob.evaluated_get(dg); m = e.to_mesh()
    P_ = np.empty(len(m.vertices) * 3, np.float32); m.vertices.foreach_get("co", P_); e.to_mesh_clear()
    P_ = P_.reshape(-1, 3)
    if not np.isfinite(P_).all():
        bad += 1
    W.add(P_)
    if f % 10 == 0 or f == END:
        el = time.time() - t0
        json.dump(dict(garment=NAME, frame=f, end=END, elapsed_s=round(el, 1), s_per_frame=round(el / (f + 1), 3),
                       eta_min=round(el / (f + 1) * (END - f) / 60, 1), nonfinite_frames=bad, settings=cfg), open(prog, "w"), indent=1)
        log(NAME, "frame", f, "/", END, "%.2f s/frame" % (el / (f + 1)))
W.close()
log("SIM DONE", NAME, out, "%.1f min" % ((time.time() - t0) / 60))
