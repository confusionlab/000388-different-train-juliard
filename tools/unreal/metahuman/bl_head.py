"""Blender helper for head meshes (the Meshy head, the exported MetaHuman head): renders with a known camera and lifts 2D landmarks to 3D.

  blender -b --factory-startup -P bl_head.py -- render <mesh.glb|.fbx> <out.png> <cam.json> [--xform m.json] [--persp dist_m fov_deg] [--yaw deg] [--res N] [--clay] [--zmin frac] [--center x,y,z]
  blender -b --factory-startup -P bl_head.py -- lift   <mesh> <cam.json> <landmarks.json> <out.json> [--xform m.json]
  blender -b --factory-startup -P bl_head.py -- dump   <mesh> <out.npz-like json> [--xform m.json]        vertices + triangles (world, metres)
The camera looks along +Y at the front of a head that faces -Y (Blender front view); --yaw turns the HEAD about Z first (profile views).
--xform: 4x4 matrix (JSON list) applied to the mesh (world) before anything else. --zmin: only the part above this fraction of the height is framed.
"""
import json, math, sys
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index("--") + 1:]
mode, mesh_file = a[0], a[1]
def opt(name, n=1, default=None):
    if name not in a:
        return default
    i = a.index(name)
    return a[i + 1] if n == 1 else a[i + 1:i + 1 + n]

bpy.ops.wm.read_factory_settings(use_empty=True)
if mesh_file.lower().endswith((".glb", ".gltf")):
    bpy.ops.import_scene.gltf(filepath=mesh_file)
elif mesh_file.lower().endswith(".obj"):
    bpy.ops.wm.obj_import(filepath=mesh_file, forward_axis="NEGATIVE_Y", up_axis="Z")
else:
    bpy.ops.import_scene.fbx(filepath=mesh_file, automatic_bone_orientation=False, ignore_leaf_bones=False)
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
skip = opt("--skip")
if skip:
    objs = [o for o in objs if not any(s in o.name.lower() for s in skip.split(","))]
X = np.eye(4)
if opt("--xform"):
    X = np.array(json.load(open(opt("--xform"))))
yaw = math.radians(float(opt("--yaw", default="0")))
Ryaw = np.array(Matrix.Rotation(yaw, 4, "Z"))
dg = bpy.context.evaluated_depsgraph_get()
V, T, off = [], [], 0
for o in objs:
    e = o.evaluated_get(dg)
    me = e.to_mesh()
    me.calc_loop_triangles()
    M = Ryaw @ X @ np.array(o.matrix_world)
    co = np.array([v.co for v in me.vertices])
    V.append(co @ M[:3, :3].T + M[:3, 3])
    T.append(np.array([t.vertices[:] for t in me.loop_triangles]) + off)
    off += len(co)
    e.to_mesh_clear()
V, T = np.concatenate(V), np.concatenate(T)

if mode == "dump":
    json.dump({"v": np.round(V, 6).tolist(), "t": T.tolist()}, open(a[2], "w"))
    print("dumped", len(V), "verts", len(T), "tris")
    sys.exit(0)

if mode == "render":
    out_png, cam_json = a[2], a[3]
    res = int(opt("--res", default="1536"))
    zfrac = float(opt("--zmin", default="0"))
    lo, hi = V.min(0), V.max(0)
    zlo = lo[2] + (hi[2] - lo[2]) * zfrac
    sel = V[V[:, 2] >= zlo]
    lo, hi = sel.min(0), sel.max(0)
    c = (lo + hi) / 2
    if opt("--center"):                                 # explicit framing centre (e.g. the eyes of a full-body mesh), world metres "x,y,z"
        c = np.array([float(t) for t in opt("--center").split(",")])
    size = max(hi[0] - lo[0], hi[2] - lo[2]) * 1.08
    sc = bpy.context.scene
    for o in bpy.context.scene.objects:                 # apply xform / yaw to the real objects for the render
        if o.parent is None:
            o.matrix_world = Matrix((Ryaw @ X).tolist()) @ o.matrix_world
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
    info = {"res": res, "yaw_deg": math.degrees(yaw)}
    if opt("--persp"):
        dist, fov = [float(v) for v in opt("--persp", 2)]
        cam.data.type = "PERSP"; cam.data.sensor_fit = "HORIZONTAL"; cam.data.angle = math.radians(fov)
        cam.location = (c[0], c[1] - dist, c[2])
        info.update(type="persp", loc=[float(c[0]), float(c[1] - dist), float(c[2])], fov_deg=fov)
    else:
        cam.data.type = "ORTHO"; cam.data.ortho_scale = float(size)
        cam.location = (c[0], lo[1] - 5.0, c[2])
        info.update(type="ortho", cx=float(c[0]), cz=float(c[2]), scale=float(size), y=float(lo[1] - 5.0))
    cam.rotation_euler = (math.pi / 2, 0, 0)
    cam.data.clip_start = 0.01; cam.data.clip_end = 100
    sc.render.resolution_x = sc.render.resolution_y = res
    for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            sc.render.engine = e; break
        except Exception:
            pass
    w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.8, 0.8, 0.8, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 1.0
    if "--clay" in a:
        m = bpy.data.materials.new("clay"); m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (0.80, 0.60, 0.52, 1); b.inputs["Roughness"].default_value = 0.6
        for o in objs:
            o.data.materials.clear(); o.data.materials.append(m)
        sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); sc.collection.objects.link(sun)
        sun.rotation_euler = (math.radians(60), 0, math.radians(15)); sun.data.energy = 2.5; sun.data.angle = math.radians(40)
        w.node_tree.nodes["Background"].inputs[1].default_value = 0.6
    else:
        for o in objs:                                   # textures as they are, lit only by the flat world
            for m in o.data.materials:
                if m and m.use_nodes:
                    b = m.node_tree.nodes.get("Principled BSDF")
                    if b:
                        b.inputs["Roughness"].default_value = 1.0
                        if "Specular IOR Level" in b.inputs: b.inputs["Specular IOR Level"].default_value = 0.0
                        b.inputs["Metallic"].default_value = 0.0
    sc.view_settings.view_transform = "Standard"
    sc.render.film_transparent = False
    sc.render.filepath = out_png
    bpy.ops.render.render(write_still=True)
    json.dump(info, open(cam_json, "w"))
    print("rendered", out_png, info)
    sys.exit(0)

if mode == "lift":
    cam = json.load(open(a[2])); lm = json.load(open(a[3])); out = a[4]
    bvh = BVHTree.FromPolygons([Vector(v) for v in V], [tuple(t) for t in T])
    res = cam["res"]
    def cast(px, py):
        if cam["type"] == "ortho":
            x = cam["cx"] + (px / res - 0.5) * cam["scale"]; z = cam["cz"] - (py / res - 0.5) * cam["scale"]
            o, d = Vector((x, cam["y"], z)), Vector((0, 1, 0))
        else:
            t = math.tan(math.radians(cam["fov_deg"]) / 2)
            d = Vector(((px / res - 0.5) * 2 * t, 1.0, -(py / res - 0.5) * 2 * t)).normalized(); o = Vector(cam["loc"])
        h = bvh.ray_cast(o, d)
        return list(h[0]) if h[0] is not None else None
    Ri = np.linalg.inv(Ryaw)                             # back to the un-turned head
    def back(p):
        return None if p is None else (Ri[:3, :3] @ np.array(p)).tolist()
    pts = [back(cast(*p)) for p in lm["pts"]]
    iris = [back(cast(*p)) for p in lm["iris"]]
    json.dump({"pts": pts, "iris": iris, "missing": sum(p is None for p in pts)}, open(out, "w"))
    print("lifted", len(pts), "missing", sum(p is None for p in pts))
