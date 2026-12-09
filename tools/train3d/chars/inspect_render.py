"""Blender (headless): inspect a rigged character GLB and render check stills.
blender -b --python inspect_render.py -- <glb> <out_prefix> [--pose]
Prints stats as JSON (bones, tris, dims, textures); renders front/side/back/face (+ seated test pose with --pose)."""
import bpy, sys, json, math
from mathutils import Vector, Matrix
argv = sys.argv[sys.argv.index("--") + 1:]
glb, prefix = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
sc = bpy.context.scene
meshes = [o for o in sc.objects if o.type == "MESH" and not o.name.startswith("Icosphere")]
for o in [o for o in sc.objects if o.name.startswith("Icosphere")]:
    o.hide_render = True
arm = next((o for o in sc.objects if o.type == "ARMATURE"), None)
bpy.context.view_layer.update()
def bounds():
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in meshes:
        e = o.evaluated_get(dg); me = e.to_mesh()
        for v in me.vertices:
            w = e.matrix_world @ v.co
            lo = Vector(map(min, lo, w)); hi = Vector(map(max, hi, w))
        e.to_mesh_clear()
    return lo, hi
lo, hi = bounds()
st = dict(file=glb, tris=sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in meshes), verts=sum(len(o.data.vertices) for o in meshes),
          min=[round(v, 3) for v in lo], max=[round(v, 3) for v in hi], meshes=[o.name for o in meshes],
          images={i.name: list(i.size) for i in bpy.data.images if i.size[0]},
          materials=[m.name for m in bpy.data.materials])
if arm:
    st["bones"] = [(b.name, b.parent.name if b.parent else None) for b in arm.data.bones]
    st["arm_scale"] = list(arm.scale); st["arm_rot"] = list(arm.rotation_euler)
    for o in meshes:
        st.setdefault("vgroups", {})[o.name] = len(o.vertex_groups)
        n = [len(v.groups) for v in o.data.vertices]
        st.setdefault("unweighted", {})[o.name] = sum(1 for k in n if k == 0)
    st["rest_heads"] = {b.name: [round(c, 3) for c in (arm.matrix_world @ b.head_local)] for b in arm.data.bones
                        if not any(f in b.name for f in ("Thumb", "Index", "Middle", "Ring", "Pinky"))}
print("STATS " + json.dumps(st))
open(prefix + "_stats.json", "w").write(json.dumps(st, indent=1))

# ---- render setup
for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
    try:
        sc.render.engine = e; break
    except Exception:
        pass
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.62, 0.62, 0.62, 1)
w.node_tree.nodes["Background"].inputs[1].default_value = 0.9
def sun(rot, e):
    l = bpy.data.lights.new("s", "SUN"); l.energy = e; l.angle = 0.6
    o = bpy.data.objects.new("s", l); o.rotation_euler = rot; sc.collection.objects.link(o)
sun((math.radians(55), 0, math.radians(-35)), 2.5); sun((math.radians(60), 0, math.radians(150)), 1.5)
try:
    sc.view_settings.view_transform = "Standard"
except Exception:
    pass
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
def shot(name, az, center, span, res=(900, 1400), ortho=True):
    cam.data.type = "ORTHO" if ortho else "PERSP"
    d = Vector((math.sin(az), -math.cos(az), 0))
    if ortho:
        cam.data.ortho_scale = span
        cam.location = center + d * 6
    else:
        cam.data.lens = 85; cam.location = center + d * span
    cam.rotation_euler = (math.radians(90), 0, az)
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.filepath = f"{prefix}_{name}.png"; sc.render.image_settings.file_format = "PNG"
    bpy.ops.render.render(write_still=True)
c = (lo + hi) / 2; hgt = hi.z - lo.z
if "--hands" in argv and arm:
    def rotw(b, axis, deg):
        M = b.matrix.copy(); h = M.to_translation()
        b.matrix = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, Vector(axis)) @ Matrix.Translation(-h) @ M
        bpy.context.view_layer.update()
    def depth(b):
        return 0 if b.parent is None else 1 + depth(b.parent)
    for b in sorted(arm.pose.bones, key=depth):
        if any(f in b.name for f in ("Index", "Middle", "Ring", "Pinky")) and b.name[-1] in "123":
            rotw(b, (0, 1, 0), 40 if "Left" in b.name else -40)
    for side, sg in (("L", 1), ("R", -1)):
        hb = arm.pose.bones.get("mixamorig:%sHand" % ("Left" if sg > 0 else "Right"))
        hc = arm.matrix_world @ hb.head + Vector((sg * 0.03, 0, -0.07))
        shot("hand" + side, 0, hc, 0.9, res=(800, 800), ortho=False)
        shot("hand" + side + "_side", math.radians(-90 * sg), hc, 0.9, res=(800, 800), ortho=False)
elif "--pose" not in argv:
    for name, az in (("front", 0), ("left", math.radians(-90)), ("back", math.radians(180)), ("right", math.radians(90)), ("q34", math.radians(35))):
        shot(name, az, c, hgt * 1.08)
    head = Vector((c.x, c.y, hi.z - 0.13 * hgt / 1.7))
    shot("face", 0, head, 1.6, res=(1000, 1000), ortho=False)
    shot("face34", math.radians(40), head, 1.6, res=(1000, 1000), ortho=False)
    shot("faceL", math.radians(-90), head, 1.6, res=(1000, 1000), ortho=False)
elif arm:
    pb = arm.pose.bones
    def find(*keys):
        for b in pb:
            n = b.name.lower().replace("mixamorig:", "").replace("_", "")
            if n in keys:
                return b
        return None
    def rot(b, axis, deg):
        if b is None:
            return
        M = b.matrix.copy(); h = M.to_translation()
        b.matrix = Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, Vector(axis)) @ Matrix.Translation(-h) @ M
        bpy.context.view_layer.update()
    # armature space: assume character faces -Y, up +Z (checked from stats)
    for s, sg in (("left", 1), ("right", -1)):
        rot(find(s + "upleg"), (1, 0, 0), 85)      # hip flexion (thigh forward)
        rot(find(s + "upleg"), (0, 0, 1), sg * 12)  # knees a little apart
        rot(find(s + "leg"), (1, 0, 0), -88)       # knee
    rot(find("leftarm"), (1, 0, 0), 55); rot(find("leftforearm"), (1, 0, 0), 95)   # left arm forward, elbow bent up (violin hold)
    rot(find("rightarm"), (0, 1, 0), 25); rot(find("rightarm"), (1, 0, 0), 40); rot(find("rightforearm"), (0, 0, 1), -80)  # bow arm
    lo, hi = bounds(); c = (lo + hi) / 2; span = max(hi.z - lo.z, hi.y - lo.y) * 1.15
    for name, az in (("seat_front", 0), ("seat_left", math.radians(-90)), ("seat_q34", math.radians(40)), ("seat_back", math.radians(180))):
        shot(name, az, c, span, res=(1000, 1100))
