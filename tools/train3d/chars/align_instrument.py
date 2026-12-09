"""Blender (headless): turn a Meshy instrument into a drop-in replacement of the procedural one.
blender -b --python align_instrument.py -- <kind: violin|viola|cello> <meshy.glb> <procedural.glb> <out.glb> <check_prefix>
Same conventions as build_instruments.py: metres; glTF +Y = top plate / strings, -Z = scroll, +X = treble side;
violin/viola origin at the bottom end of the body (middle of the ribs), cello origin at the endpin tip; the same marker
empties (positions re-measured on the new mesh where that is possible)."""
import bpy, bmesh, sys, os, math
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

kind, src, proc, dst, chk = sys.argv[sys.argv.index("--") + 1:][:5]
BODY = {"violin": 0.355, "viola": 0.410, "cello": 0.755}[kind]
ENDPIN = 0.328 if kind == "cello" else 0.0      # body bottom -> endpin tip (as in the procedural cello)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=proc)
markers = {o.name.split(".")[0]: o.matrix_world.translation.copy() for o in bpy.data.objects if o.type == "EMPTY"}
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.import_scene.gltf(filepath=src)
ob = next(o for o in bpy.data.objects if o.type == "MESH")
me = ob.data
# Meshy: upright (Blender +Z), front towards -Y  ->  ours: length along +Y, top plate towards +Z
R = Matrix.Rotation(math.radians(-90), 4, "X")
me.transform(R @ ob.matrix_world)
ob.matrix_world = Matrix.Identity(4)
P = np.array([v.co[:] for v in me.vertices])
# front check: the fingerboard/strings side must be +Z -> near the scroll end the neck is thin, the bridge side sticks out;
# use the body: the bridge + strings make the +Z side reach further from the rib plane than the back does
ylo, yhi = P[:, 1].min(), P[:, 1].max()
bins = np.linspace(ylo, yhi, 201)
idx = np.clip(np.digitize(P[:, 1], bins) - 1, 0, 199)
wid = np.array([np.ptp(P[idx == i, 0]) if (idx == i).any() else 0 for i in range(200)])
k = int(wid.argmax())
a = k
while a > 0 and wid[a - 1] > 0.35 * wid.max():
    a -= 1
b = k
while b < 199 and wid[b + 1] > 0.35 * wid.max():
    b += 1
y0, y1 = bins[a], bins[b + 1]
if (yhi - y1) < (y0 - ylo):       # the neck must be on the +Y side
    me.transform(Matrix.Rotation(math.pi, 4, "Z")); P = np.array([v.co[:] for v in me.vertices]); print("flipped end for end")
    raise SystemExit("unexpected orientation")
sc = BODY / (y1 - y0)
body = (P[:, 1] > y0) & (P[:, 1] < y1)
xc = (P[body, 0].min() + P[body, 0].max()) / 2
edge = body & (np.abs(P[:, 0] - xc) > 0.42 * wid.max())
zc = (P[edge, 2].min() + P[edge, 2].max()) / 2
T = Matrix.Translation((0, ENDPIN, 0)) @ Matrix.Scale(sc, 4) @ Matrix.Translation((-xc, -y0, -zc))
me.transform(T)
P = np.array([v.co[:] for v in me.vertices])
print("ALIGN %s scale %.4f body %.3f m, max width %.3f m, total length %.3f m, rib+arch depth %.3f m" % (
    kind, sc, BODY, wid.max() * sc, np.ptp(P[:, 1]), np.ptp(P[body, 2])))
ob.name = kind; me.name = kind
for m in me.materials:
    m.name = kind + "_meshy"

if kind == "cello":   # Meshy only made the collar: add the endpin rod down to the origin
    bm = bmesh.new(); bm.from_mesh(me)
    uvl = bm.loops.layers.uv.verify()
    mm = bpy.data.materials.new("cello_endpin"); mm.use_nodes = True
    bs = mm.node_tree.nodes["Principled BSDF"]
    bs.inputs["Base Color"].default_value = (0.08, 0.08, 0.09, 1); bs.inputs["Metallic"].default_value = 1.0; bs.inputs["Roughness"].default_value = 0.35
    me.materials.append(mm)
    ytop = float(P[:, 1].min()) + 0.012
    rings = []
    for y, r in ((ytop, 0.004), (0.012, 0.004), (0.012, 0.006), (0.0, 0.003)):
        rings.append([bm.verts.new((r * math.cos(i * math.pi / 4), y, r * math.sin(i * math.pi / 4))) for i in range(8)])
    for ra, rb in zip(rings[:-1], rings[1:]):
        for i in range(8):
            f = bm.faces.new((ra[i], ra[(i + 1) % 8], rb[(i + 1) % 8], rb[i])); f.material_index = len(me.materials) - 1; f.smooth = True
    f = bm.faces.new(rings[-1]); f.material_index = len(me.materials) - 1
    bmesh.ops.recalc_face_normals(bm, faces=[f for f in bm.faces if f.material_index == len(me.materials) - 1])
    bm.to_mesh(me); bm.free()

# ---- markers: start from the procedural ones, then re-measure on this mesh
bm = bmesh.new(); bm.from_mesh(me); bvh = BVHTree.FromBMesh(bm)
def top(x, y):
    h = bvh.ray_cast(Vector((x, y, 1.0)), Vector((0, 0, -1)))
    return h[0].z if h[0] is not None else None
def bottom(x, y):
    h = bvh.ray_cast(Vector((x, y, -1.0)), Vector((0, 0, 1)))
    return h[0].z if h[0] is not None else None
s = BODY / 0.355
yb0 = ENDPIN
# bridge: the highest point of the centre line over the body (the strings' apex)
ys = np.linspace(yb0 + 0.25 * BODY, yb0 + 0.65 * BODY, 160)
zt = [max([t for t in (top(dx, y) for dx in (-0.004 * s, 0, 0.004 * s)) if t is not None] or [-1]) for y in ys]
yb = float(ys[int(np.argmax(zt))]); zb = float(max(zt))
M = dict(markers)
M["bridge_top"] = Vector((0, yb, zb))
bc_y = yb + (0.030 * s if kind != "cello" else 0.075)
zs_bc = [t for t in (top(dx * s, bc_y) for dx in np.linspace(-0.014, 0.014, 29)) if t is not None]   # the strings, not the plate between them
M["bow_contact"] = Vector((0, bc_y, (max(zs_bc) if zs_bc else zb) + 0.0015))
for name in ("nut", "chin"):
    if name in M:
        t = top(M[name].x, M[name].y)
        if t is not None:
            M[name].z = t + (0.004 if name == "chin" else 0.0)
g = M["grip_neck"]
t, bt = top(0, g.y), bottom(0, g.y)
if t is not None and bt is not None:
    M["grip_neck"] = Vector((0, g.y, bt + 0.45 * (t - bt)))
Pm = np.array([v.co[:] for v in me.vertices])
ymax = float(Pm[:, 1].max())
tipsel = Pm[:, 1] > ymax - 0.03 * s
M["scroll"] = Vector((0, ymax - 0.022 * s, float((Pm[tipsel, 2].min() + Pm[tipsel, 2].max()) / 2)))
if "shoulder" in M:
    bt = bottom(M["shoulder"].x, M["shoulder"].y)
    if bt is not None:
        M["shoulder"].z = bt
if "chest" in M:
    bt = bottom(0, M["chest"].y)
    if bt is not None:
        M["chest"].z = bt
for kn in ("knee_left", "knee_right"):
    if kn in M:
        sg = -1 if kn.endswith("left") else 1
        row = Pm[np.abs(Pm[:, 1] - M[kn].y) < 0.01]
        M[kn].x = sg * float(np.abs(row[:, 0]).max())
bm.free()
for name, pos in M.items():
    e = bpy.data.objects.new(name, None); e.empty_display_size = 0.01
    e.location = pos; e.parent = ob
    bpy.context.scene.collection.objects.link(e)
    print("MARKER %-12s %7.4f %7.4f %7.4f   (procedural %7.4f %7.4f %7.4f)" % (name, *pos, *markers.get(name, pos)))

bpy.ops.object.select_all(action="DESELECT")
ob.select_set(True)
for c in ob.children:
    c.select_set(True)
bpy.context.view_layer.objects.active = ob
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=True, export_yup=True, export_image_format="JPEG",
                          export_jpeg_quality=90, export_animations=False)
print("EXPORTED", dst, "tris", sum(len(p.vertices) - 2 for p in me.polygons))

# ---- check renders
sce = bpy.context.scene
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sce.render.engine = e; break
    except Exception:
        pass
w = bpy.data.worlds.new("w"); sce.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.7, 0.7, 0.7, 1)
for rot, en in (((math.radians(40), 0, math.radians(-30)), 2.5), ((math.radians(-140), 0, math.radians(40)), 2.0), ((math.radians(80), 0, math.radians(120)), 1.5)):
    l = bpy.data.lights.new("s", "SUN"); l.energy = en; l.angle = 0.8
    o = bpy.data.objects.new("s", l); o.rotation_euler = rot; sce.collection.objects.link(o)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sce.collection.objects.link(cam); sce.camera = cam
try:
    sce.view_settings.view_transform = "Standard"
except Exception:
    pass
for name, pos in M.items():   # show the markers as small red balls in the check renders only
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.006 * s, location=pos)
    sp = bpy.context.active_object
    rm = bpy.data.materials.get("mk") or bpy.data.materials.new("mk")
    rm.use_nodes = True; rm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (1, 0, 0, 1)
    sp.data.materials.append(rm)
lo = Vector(Pm.min(axis=0)); hi = Vector(Pm.max(axis=0))
c = (lo + hi) / 2; span = (hi - lo).length
cam.data.type = "ORTHO"
for tag, d, up in (("front", Vector((0, 0, 1)), "Y"), ("side", Vector((-1, 0, 0.0)), "Z"), ("q34", Vector((0.55, -0.35, 0.75)), "Y"), ("back", Vector((0, 0, -1)), "Y")):
    cam.location = c + d.normalized() * 3
    cam.rotation_euler = (c - cam.location).to_track_quat("-Z", up).to_euler()
    cam.data.ortho_scale = span * 1.05
    sce.render.resolution_x, sce.render.resolution_y = (700, 1400)
    sce.render.filepath = "%s_%s.png" % (chk, tag)
    bpy.ops.render.render(write_still=True)
