"""Blender (headless): fit the Meshy violin bow into the bounding box / frame of a procedural bow (drop-in replacement).
blender -b --python align_bow.py -- <meshy_bow.glb> <procedural_bow.glb> <out.glb> <check_prefix> <name>
Frame (as build_instruments.py): origin on the stick at the front of the frog, stick to glTF -Z (tip), hair on the -Y side."""
import bpy, sys, math
import numpy as np
from mathutils import Vector, Matrix
src, proc, dst, chk, name = sys.argv[sys.argv.index("--") + 1:][:5]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=proc)
markers = {o.name.split(".")[0]: o.matrix_world.translation.copy() for o in bpy.data.objects if o.type == "EMPTY"}
pm = next(o for o in bpy.data.objects if o.type == "MESH")
Q = np.array([(pm.matrix_world @ v.co)[:] for v in pm.data.vertices])
qlo, qhi = Q.min(axis=0), Q.max(axis=0)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
bpy.ops.import_scene.gltf(filepath=src)
ob = next(o for o in bpy.data.objects if o.type == "MESH")
me = ob.data
me.transform(ob.matrix_world); ob.matrix_world = Matrix.Identity(4)
P = np.array([v.co[:] for v in me.vertices])
# Meshy (Blender axes): length along X, hair towards -Z. The frog end is the end with the larger Z extent near it.
xlo, xhi = P[:, 0].min(), P[:, 0].max()
L = xhi - xlo
zext = lambda sel: np.ptp(P[sel, 2])
frog_at_plus = zext((P[:, 0] > xhi - 0.3 * L) & (P[:, 0] < xhi - 0.08 * L)) > zext((P[:, 0] < xlo + 0.3 * L) & (P[:, 0] > xlo + 0.08 * L))
ang = -90 if frog_at_plus else 90          # tip must end up at +Y
me.transform(Matrix.Rotation(math.radians(ang), 4, "Z"))
P = np.array([v.co[:] for v in me.vertices])
if P[:, 2].mean() > (P[:, 2].min() + P[:, 2].max()) / 2:
    print("note: hair side looked like +Z; flipping"); me.transform(Matrix.Rotation(math.pi, 4, "Y")); P = np.array([v.co[:] for v in me.vertices])
plo, phi = P.min(axis=0), P.max(axis=0)
# Meshy made the bow about twice too thick for its length. Scale uniformly so the cross-section is right, then stretch only
# the plain middle of the stick and hair (not the frog / winding end or the head) until the total length is right.
s = (qhi[2] - qlo[2]) / (phi[2] - plo[2])
me.transform(Matrix.Scale(s, 4))
P = np.array([v.co[:] for v in me.vertices]); plo, phi = P.min(axis=0), P.max(axis=0)
Lm, T = phi[1] - plo[1], qhi[1] - qlo[1]
a, b = 0.42 * Lm, 0.92 * Lm
k = (T - a - (Lm - b)) / (b - a)
frog_front = 0.075 * s / 0.1867            # measured on the model: button end -> front of the frog
for v in me.vertices:
    y = v.co.y - plo[1]
    y = y if y < a else (a + (y - a) * k if y < b else a + (b - a) * k + (y - b))
    v.co.y = y - frog_front
    v.co.x -= (plo[0] + phi[0]) / 2
    v.co.z += qhi[2] - phi[2]
P = np.array([v.co[:] for v in me.vertices])
ymax = float(P[:, 1].max())
tipz = float(P[P[:, 1] > ymax - 0.02, 2].min())
frogz = float(P[(P[:, 1] > -0.03) & (P[:, 1] < -0.005), 2].min())
markers["tip"] = Vector((0, ymax, markers["tip"].z))
markers["hair_tip"] = Vector((0, ymax - 0.022, tipz + 0.001))
markers["hair_frog"] = Vector((0, -0.006, frogz + 0.002))
markers["hair_mid"] = (markers["hair_tip"] + markers["hair_frog"]) / 2
print("BOW", name, "uniform scale %.4f, middle stretched x%.2f, total length %.3f m, tip at y %.3f (procedural %.3f), height %.4f, width %.4f" % (
    s, k, np.ptp(P[:, 1]), ymax, qhi[1], np.ptp(P[:, 2]), np.ptp(P[:, 0])))
ob.name = name; me.name = name
for m in me.materials:
    m.name = name + "_meshy"
for n, pos in markers.items():
    e = bpy.data.objects.new(n, None); e.empty_display_size = 0.01; e.location = pos; e.parent = ob
    bpy.context.scene.collection.objects.link(e)
bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True)
for c in ob.children:
    c.select_set(True)
bpy.context.view_layer.objects.active = ob
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=True, export_yup=True, export_image_format="JPEG", export_jpeg_quality=90, export_animations=False)
print("EXPORTED", dst, "tris", sum(len(p.vertices) - 2 for p in me.polygons))
sce = bpy.context.scene
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sce.render.engine = e; break
    except Exception:
        pass
w = bpy.data.worlds.new("w"); sce.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.7, 0.7, 0.7, 1)
for rot, en in (((math.radians(40), 0, math.radians(-30)), 2.5), ((math.radians(-140), 0, math.radians(40)), 2.0), ((math.radians(80), 0, math.radians(120)), 1.5)):
    l = bpy.data.lights.new("s", "SUN"); l.energy = en
    o = bpy.data.objects.new("s", l); o.rotation_euler = rot; sce.collection.objects.link(o)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sce.collection.objects.link(cam); sce.camera = cam
for n, pos in markers.items():
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.003, location=pos)
    sp = bpy.context.active_object
    rm = bpy.data.materials.get("mk") or bpy.data.materials.new("mk")
    rm.use_nodes = True; rm.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (1, 0, 0, 1)
    sp.data.materials.append(rm)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.003, location=(0, 0, 0))
cam.data.type = "ORTHO"
sce.render.resolution_x, sce.render.resolution_y = (1800, 500)
for tag, c, d, up, span in (("side", Vector((0, 0.33, -0.012)), Vector((-1, 0, 0)), "Z", 0.80), ("frog", Vector((0, 0.03, -0.01)), Vector((-1, 0, 0)), "Z", 0.22), ("tip", Vector((0, 0.64, -0.01)), Vector((-1, 0, 0)), "Z", 0.22), ("under", Vector((0, 0.03, -0.01)), Vector((0.5, 0, -1)), "Y", 0.22)):
    cam.location = c + d.normalized() * 2
    cam.rotation_euler = (math.radians(90), 0, math.radians(-90)) if up == "Z" else (c - cam.location).to_track_quat("-Z", up).to_euler()
    cam.data.ortho_scale = span
    sce.render.filepath = "%s_%s.png" % (chk, tag)
    bpy.ops.render.render(write_still=True)
