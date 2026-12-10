"""Bow: the Meshy bow, scaled to the standard length, with a real hair ribbon, and its spec <kind>_bow.json (bow frame BF).

  blender -b -P tools/musician/instruments/build_bow.py -- --kind violin --out T:/unreal/musician/instrument/violin_bow

BF (docs/MUSICIAN.md): origin at the hair start (where the hair leaves the ferrule), +x along the hair to the tip, +z from the
hair to the stick, +y = z x x (with the tip to the player's left and the hair down, +y points to the player: the thumb's
side of the stick; the index, middle and ring fingers lie on the -y side).
The Meshy bow keeps its stick, frog and head (its stick is cambered); its own hair (a 6 mm strip) is cut away and replaced
by a flat ribbon of the standard width and thickness, straight from the ferrule to the head (strung hair does not sag),
rings every 10 mm. Out: SM_<Kind>Bow.fbx (FBX -Z forward / Y up as the instruments), <kind>_bow_built.blend, the spec in
tools/musician/instruments/<kind>_bow.json.
"""
import bpy, bmesh, json, math, os, sys, time
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

own = sys.argv[sys.argv.index("--") + 1:]
opt = lambda k, d=None: own[own.index(k) + 1] if k in own else d
KIND = opt("--kind"); OUT = opt("--out"); os.makedirs(OUT, exist_ok=True)
KC = KIND[0].upper() + KIND[1:]
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
T0 = time.time()
log = lambda *a: print(f"[bow {time.time() - T0:5.1f}s]", *a, flush=True)

# standard bows (total stick length, hair width / thickness, mass, balance from the hair start) and the Meshy markers
# (hair start / end in the source GLB, Blender axes). Sources: common full-size bow data - violin 745-750 mm, 58-62 g;
# viola 740-745 mm, 68-72 g; cello 715-725 mm, 78-82 g; hair ribbon ~10 / 11 / 13 mm wide.
DESIGN = {
    "violin": dict(src="T:/dt-work/chars/instruments/violin_bow_v2.glb", length=0.749, hair_w=0.0100, hair_t=0.0007, mass=0.060,
                   hair_y=(-0.006, 0.660), pinky_on_top=True),
    "viola": dict(src="T:/dt-work/chars/instruments/viola_bow_v2.glb", length=0.743, hair_w=0.0110, hair_t=0.0008, mass=0.070,
                  hair_y=(-0.006, 0.6538), pinky_on_top=True),
    "cello": dict(src="T:/dt-work/chars/instruments/cello_bow_v2.glb", length=0.720, hair_w=0.0130, hair_t=0.0009, mass=0.080,
                  hair_y=(-0.006, 0.62044), pinky_on_top=False),
}[KIND]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=DESIGN["src"])
balance_marker = next((o.matrix_world.translation.copy() for o in bpy.data.objects if o.name.startswith("balance")), None)
for o in list(bpy.data.objects):
    if o.type != "MESH": bpy.data.objects.remove(o)
ob = [o for o in bpy.data.objects if o.type == "MESH"][0]; ob.name = f"SM_{KC}Bow"; me = ob.data
P = np.array([v.co[:] for v in me.vertices])
L0 = P[:, 1].max() - P[:, 1].min()
S = DESIGN["length"] / L0                                    # uniform scale to the standard length
co = P * S; me.vertices.foreach_set("co", co.ravel()); me.update()
hy0, hy1 = DESIGN["hair_y"][0] * S, DESIGN["hair_y"][1] * S
log(f"Meshy length {L0 * 1000:.1f} mm -> {DESIGN['length'] * 1000:.0f} mm (scale {S:.4f})")

bvh = BVHTree.FromObject(ob, bpy.context.evaluated_depsgraph_get())
def hits(y, x=0.0):
    out, o = [], Vector((x, y, 1.0))
    for _ in range(20):
        h = bvh.ray_cast(o, Vector((0, 0, -1)), 5)
        if h[0] is None: break
        out.append(h[0].z); o = h[0] + Vector((0, 0, -1e-5))
    return out

# the Meshy hair: the lowest layer between the frog and the head; its centre height at both ends
mid_ys = np.linspace(hy0 + 0.05, hy1 - 0.05, 30)
hb = [(hits(float(y))[-2] + hits(float(y))[-1]) / 2 for y in mid_ys]
fit = np.polyfit(mid_ys, hb, 1)
zh = lambda y: float(np.polyval(fit, y))
hair_top = max(hits(float(y))[-2] for y in mid_ys)

# cut the Meshy hair strip: faces entirely below the stick's underside band, between the frog and the head
bm = bmesh.new(); bm.from_mesh(me)
def in_hair(v): return hy0 + 0.002 <= v.co.y <= hy1 - 0.002 and v.co.z <= hair_top + 0.0012
dele = [f for f in bm.faces if all(in_hair(v) for v in f.verts)]
bmesh.ops.delete(bm, geom=dele, context="FACES")
bm.to_mesh(me); bm.free(); me.update()
log("cut Meshy hair faces:", len(dele))

# the ribbon
H0 = Vector((0, hy0, zh(hy0))); H1 = Vector((0, hy1, zh(hy1)))
hl = (H1 - H0).length
ex = (H1 - H0).normalized(); ez = (Vector((0, 0, 1)) - ex * ex.z).normalized(); ey = ez.cross(ex)
w, t = DESIGN["hair_w"], DESIGN["hair_t"]
prof = []                                                    # flat bundle, rounded edges (in the y-z plane of BF)
for k in range(5): a = -math.pi / 2 + math.pi * k / 4; prof.append((w / 2 - t / 2 + t / 2 * math.cos(a), t / 2 * math.sin(a)))
prof += [(-p[0], -p[1]) for p in prof]
bmh = bmesh.new(); uvl = bmh.loops.layers.uv.new("UVMap")
n = int(math.ceil(hl / 0.010)); rings = []
for j in range(n + 1):
    c = H0 + (H1 - H0) * (j / n)
    rings.append([bmh.verts.new(c + ey * py + ez * pz) for py, pz in prof])
m = len(prof)
for j in range(n):
    for k in range(m):
        f = bmh.faces.new((rings[j][k], rings[j][(k + 1) % m], rings[j + 1][(k + 1) % m], rings[j + 1][k])); f.smooth = True
        for lp, (u, v) in zip(f.loops, ((j / n, k / m), (j / n, (k + 1) / m), ((j + 1) / n, (k + 1) / m), ((j + 1) / n, k / m))):
            lp[uvl].uv = (u * hl / 0.01, v)
bmh.faces.new(rings[0][::-1]); bmh.faces.new(rings[-1])
hm = bpy.data.meshes.new("hair"); bmh.to_mesh(hm); bmh.free()
mat = bpy.data.materials.new("M_BowHair"); mat.use_nodes = True
p = mat.node_tree.nodes["Principled BSDF"]; p.inputs["Base Color"].default_value = (0.80, 0.77, 0.68, 1); p.inputs["Roughness"].default_value = 0.8
hm.materials.append(mat)
ho = bpy.data.objects.new("hair", hm); bpy.context.scene.collection.objects.link(ho)
for mt in me.materials:
    if mt.name.endswith("_meshy"): mt.name = f"M_{KC}Bow"
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); ho.select_set(True); bpy.context.view_layer.objects.active = ob
bpy.ops.object.join(); ob = bpy.context.view_layer.objects.active; me = ob.data

# ------------------------------------------------------------------------------------------------- spec (BF)
M = Matrix((ex, ey, ez)).to_4x4() @ Matrix.Translation(-H0)  # mesh -> BF
to_bf = lambda p_: M @ Vector(p_)
mesh_to_bf = [M[r][c] for c in range(4) for r in range(4)]
dg = bpy.context.evaluated_depsgraph_get(); bvh2 = BVHTree.FromObject(ob, dg)
V = np.array([v.co[:] for v in me.vertices])
ymin, ymax = V[:, 1].min(), V[:, 1].max()
# stick: per 5 mm, the top at x = 0 and the half-width (x extent of the vertices above the hair, within +-2.5 mm in y)
stick = []
for y in np.arange(ymin + 0.003, ymax - 0.002, 0.005):
    sel = (np.abs(V[:, 1] - y) < 0.0025) & (V[:, 2] > hair_top + 0.0035)
    if sel.sum() < 4: continue
    top = bvh2.ray_cast(Vector((0, y, 1.0)), Vector((0, 0, -1)), 5)[0]
    if top is None: continue
    r = float(np.abs(V[sel, 0]).max())
    c = to_bf((0, y, top.z - r))
    stick.append([round(c.x, 5), round(c.z, 5), round(r, 5)])
def stick_at(x):
    xs = [s[0] for s in stick]; k = int(np.clip(np.searchsorted(xs, x), 1, len(xs) - 1)); a, b = stick[k - 1], stick[k]
    f = (x - a[0]) / (b[0] - a[0]); return a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f
# frog: the part below the stick behind the hair start
fsel = (V[:, 1] < hy0 + 0.001) & (V[:, 2] < zh(hy0) + 0.012) & (V[:, 2] > zh(hy0) - 0.004)
fq = np.array([list(to_bf(p_)) for p_ in V[fsel]])
frog_back = float(fq[:, 0].min()); frog_hw = float(np.abs(fq[:, 1]).max()); frog_bot = float(fq[:, 2].min())
zc0, r0 = stick_at(0.0)
frog_mid_z = 0.5 * (frog_bot + (zc0 - r0))
sc = DESIGN["length"] / 0.749
def P3(x, y, z): return [round(x, 5), round(y, 5), round(z, 5)]
zi, ri = stick_at(0.065 * sc)
zp, rp = stick_at(frog_back * 0.6)
frog = {
    "ferrule": P3(-0.003 * sc, 0.0, 0.0015),
    "back": P3(frog_back, 0.0, frog_mid_z), "half_width": round(frog_hw, 5), "bottom_z": round(frog_bot, 5),
    "button_end": P3(float(min(s[0] for s in stick)), 0.0, stick[0][1]),
    # nominal finger places (the motion layer refines them): thumb tip under the stick against the frog's front corner
    # (player's side, +y), index on the far side of the stick ~65 mm (violin) up, middle and ring on the frog's far side,
    # pinky on top of the stick (violin, viola) or on the frog's far side (cello)
    "thumb": P3(0.001 * sc, 0.55 * r0, zc0 - 0.85 * r0),
    "index": P3(0.065 * sc, -ri, zi),
    "middle": P3(-0.004 * sc, -frog_hw, frog_mid_z),
    "ring": P3(-0.020 * sc, -frog_hw, frog_mid_z),
    "pinky": P3(frog_back * 0.6, 0.0, zp + rp) if DESIGN["pinky_on_top"] else P3(frog_back * 0.75, -frog_hw, frog_mid_z),
}
bal = to_bf(balance_marker * S) if balance_marker is not None else Vector((0.19, 0, 0))
spec = {
    "kind": f"{KIND}_bow", "version": 1, "generator": "tools/musician/instruments/build_bow.py", "mesh": DESIGN["src"],
    "mesh_note": "mesh_to_bf maps the built bow mesh (Meshy bow scaled uniformly by build.scale, Blender axes, metres)",
    "mesh_to_bf": [round(v, 7) for v in mesh_to_bf],
    "unreal": {"static_mesh": f"/Game/Musician/Instruments/SM_{KC}Bow",
               "mesh_to_bf": [float("%.10g" % (v * (0.01 if k // 4 != 1 else -0.01) if k < 12 else v)) for k, v in enumerate(mesh_to_bf)],
               "note": "static mesh local (cm, Unreal axes: u = 100 * diag(1, -1, 1) * b) -> BF (m)"},
    "hair_length": round(hl, 5), "hair_width": w, "hair_thickness": t,
    "hair_start": [0, 0, 0], "hair_end": [round(hl, 5), 0, 0],
    "hair_line": [[round(hl * k / 10, 5), 0, 0] for k in range(11)],
    "hair_note": "straight under tension; the ribbon's centre line; its surface facing the strings is at z = -hair_thickness/2",
    "stick": stick, "stick_note": "[x, z, radius] in BF: the stick's centre line and radius every 5 mm from the button to the head",
    "tip": P3(*to_bf((0, ymax, 0))[:]),
    "frog": frog, "balance_x": round(bal.x, 4), "mass": DESIGN["mass"], "length": DESIGN["length"],
    "build": {"scale": round(S, 5), "meshy_hair_width": 0.006, "hair_width": w},
}
json.dump(spec, open(os.path.join(REPO, "tools", "musician", "instruments", f"{KIND}_bow.json"), "w"), indent=1)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, f"{KIND}_bow_built.blend"))
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True)
bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, f"SM_{KC}Bow.fbx"), use_selection=True, object_types={"MESH"}, apply_unit_scale=True,
                         apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE", use_mesh_modifiers=False, use_tspace=True,
                         axis_forward="-Z", axis_up="Y", embed_textures=False, path_mode="COPY", bake_anim=False, use_custom_props=False)
log(f"hair {hl * 1000:.1f} x {w * 1000:.1f} x {t * 1000:.1f} mm, stick samples {len(stick)}, frog back {frog_back * 1000:.1f} mm, balance {bal.x * 1000:.0f} mm")
