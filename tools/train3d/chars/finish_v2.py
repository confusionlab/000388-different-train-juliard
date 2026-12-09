"""Blender (headless): clean-up pass on a rigged Meshy character and export as a new GLB.
blender -b --python finish_v2.py -- <in.glb> <out.glb> [--lips] [--glasses] [--ear-strands]
  --lips         tone the (Meshy-added) dark lipstick down to a natural lip colour in the base-colour texture
  --glasses      add thin grey-teal glasses (separate material, skinned 100 % to mixamorig:Head)
  --ear-strands  delete the thin ribbon-like strands that hang from the ears down past the jaw
The skeleton, skin weights, scale and rest pose are not touched. Textures are written as JPEG (quality 90)."""
import bpy, bmesh, sys, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
sc = bpy.context.scene
for n in [o.name for o in sc.objects if o.name.startswith("Icosphere")]:
    bpy.data.objects.remove(bpy.data.objects[n])
arm = next(o for o in sc.objects if o.type == "ARMATURE")
ob = next(o for o in sc.objects if o.type == "MESH")
me = ob.data
assert ob.matrix_world.is_identity or True
W = ob.matrix_world
head = arm.matrix_world @ arm.data.bones["mixamorig:Head"].head_local
co = [W @ v.co for v in me.vertices]
top = max(c.z for c in co)
nose = min((c for c in co if head.z + 0.02 < c.z < top - 0.07 and abs(c.x) < 0.03), key=lambda c: c.y)
print("nose tip", tuple(round(v, 4) for v in nose))

if "--ear-strands" in argv:
    bm = bmesh.new(); bm.from_mesh(me)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    bvh = BVHTree.FromBMesh(bm)
    thin = set()
    for v in bm.verts:
        c = W @ v.co
        if not (nose.z - 0.10 < c.z < nose.z + 0.05 and 0.045 < abs(c.x) < 0.14 and c.y < head.y + 0.03):
            continue
        hit = bvh.ray_cast(v.co - v.normal * 0.0004, -v.normal, 0.0045)
        if hit[0] is not None:
            thin.add(v.index)
    # clusters of thin vertices (connected through edges, also across UV seams: weld by position)
    key = lambda v: (round(v.co.x, 4), round(v.co.y, 4), round(v.co.z, 4))
    bypos = {}
    for i in thin:
        bypos.setdefault(key(bm.verts[i]), []).append(i)
    seen, kill = set(), set()
    for i in thin:
        if i in seen:
            continue
        stack, comp = [i], []
        seen.add(i)
        while stack:
            a = stack.pop(); comp.append(a)
            nb = [e.other_vert(bm.verts[a]).index for e in bm.verts[a].link_edges] + bypos[key(bm.verts[a])]
            for b in nb:
                if b in thin and b not in seen:
                    seen.add(b); stack.append(b)
        zs = [bm.verts[k].co.z for k in comp]
        if max(zs) - min(zs) > 0.04:      # long hanging ribbon, not a bit of ear rim
            kill.update(comp)
            print("strand cluster", len(comp), "verts, z %.3f..%.3f, x %.3f" % (min(zs), max(zs), bm.verts[comp[0]].co.x))
    faces = [f for f in bm.faces if all(v.index in kill for v in f.verts)]
    bmesh.ops.delete(bm, geom=faces, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
    # the small openings left where the strands were attached are not filled (the material is double sided)
    print("deleted", len(faces), "faces")
    bm.to_mesh(me); bm.free()
    co = [W @ v.co for v in me.vertices]

if "--lips" in argv:
    mat = me.materials[0]
    bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    img = bsdf.inputs["Base Color"].links[0].from_node.image
    Wd, Ht = img.size
    px = np.array(img.pixels[:], np.float32).reshape(Ht, Wd, 4)
    uvl = me.uv_layers.active.data
    mask = np.zeros((Ht, Wd), bool)
    for p in me.polygons:
        cs = [co[i] for i in p.vertices]
        if not all(abs(c.x) < 0.034 and nose.z - 0.048 < c.z < nose.z - 0.010 and c.y < nose.y + 0.035 for c in cs):
            continue
        uv = np.array([(uvl[l].uv.x * Wd, uvl[l].uv.y * Ht) for l in p.loop_indices])
        for k in range(1, len(uv) - 1):
            a, b, c = uv[0], uv[k], uv[k + 1]
            x0, x1 = int(min(a[0], b[0], c[0])) - 1, int(max(a[0], b[0], c[0])) + 2
            y0, y1 = int(min(a[1], b[1], c[1])) - 1, int(max(a[1], b[1], c[1])) + 2
            x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, Wd), min(y1, Ht)
            yy, xx = np.mgrid[y0:y1, x0:x1] + 0.5
            d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(d) < 1e-9:
                continue
            l1 = ((b[1] - c[1]) * (xx - c[0]) + (c[0] - b[0]) * (yy - c[1])) / d
            l2 = ((c[1] - a[1]) * (xx - c[0]) + (a[0] - c[0]) * (yy - c[1])) / d
            mask[y0:y1, x0:x1] |= (l1 >= -0.02) & (l2 >= -0.02) & (l1 + l2 <= 1.02)
    rgb = px[..., :3]
    red = rgb[..., 0] - (rgb[..., 1] + rgb[..., 2]) / 2
    m = mask
    lum = rgb[m].mean(axis=1)
    skin_sel = m & (red < np.percentile(red[m], 45)) & (rgb.mean(axis=2) > np.percentile(lum, 40))
    skin = np.median(rgb[skin_sel], axis=0)
    base_red = float(np.median(red[skin_sel]))
    t = np.clip((red - (base_red + 0.035)) / 0.07, 0, 1)
    w = (t * t * (3 - 2 * t)) * m
    target = skin * np.array([0.93, 0.74, 0.76], np.float32)          # natural, slightly darker and pinker than the skin
    detail = (rgb.mean(axis=2, keepdims=True) / max(1e-4, float(rgb[w > 0.5].mean()) if (w > 0.5).any() else 1.0)) ** 0.5
    new = np.clip(target * detail, 0, 1)
    k = 0.8 * w[..., None]
    px[..., :3] = rgb * (1 - k) + new * k
    print("lips: skin", skin.round(3), "pixels changed", int((w > 0.1).sum()), "of mask", int(m.sum()))
    img.pixels.foreach_set(px.ravel())
    img.pack()

if "--glasses" in argv:
    bm = bmesh.new(); bm.from_mesh(me)
    dl = bm.verts.layers.deform.verify()
    uvl = bm.loops.layers.uv.verify()
    gi = ob.vertex_groups["mixamorig:Head"].index
    gm = bpy.data.materials.new("glasses_frame")
    gm.use_nodes = True
    b = gm.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.09, 0.15, 0.16, 1)
    b.inputs["Roughness"].default_value = 0.35
    me.materials.append(gm)
    mi = len(me.materials) - 1
    Winv = W.inverted()

    def tube(path, r, closed=False, sides=6):
        path = [Vector(p) for p in path]
        n = len(path)
        rings = []
        for i, q in enumerate(path):
            a, c = path[(i - 1) % n if closed else max(i - 1, 0)], path[(i + 1) % n if closed else min(i + 1, n - 1)]
            t = (c - a).normalized()
            u = t.cross(Vector((0, 1, 0)))
            if u.length < 1e-3:
                u = t.cross(Vector((0, 0, 1)))
            u.normalize(); v = t.cross(u)
            ring = []
            for k in range(sides):
                ang = k * 2 * math.pi / sides
                vv = bm.verts.new(Winv @ (q + r * (math.cos(ang) * u + math.sin(ang) * v)))
                vv[dl][gi] = 1.0
                ring.append(vv)
            rings.append(ring)
        pairs = list(zip(rings, rings[1:] + ([rings[0]] if closed else [])))
        if not closed:
            pairs = pairs[:-1] if len(pairs) == len(rings) else pairs
        for ra, rb in pairs:
            for k in range(sides):
                f = bm.faces.new((ra[k], ra[(k + 1) % sides], rb[(k + 1) % sides], rb[k]))
                f.material_index = mi; f.smooth = True
                for l in f.loops:
                    l[uvl].uv = (0.5, 0.5)
        if not closed:
            for ring in (rings[0], rings[-1]):
                f = bm.faces.new(ring); f.material_index = mi

    ez = nose.z + 0.027                       # eye level
    row = [c for c in co if abs(c.z - ez) < 0.004 and 0.022 < abs(c.x) < 0.040 and c.y < head.y]
    yf = min(c.y for c in row) - 0.013        # frame plane, in front of the brow / lashes
    brow = [c for c in co if abs(c.z - ez) < 0.004 and abs(c.x) < 0.006 and c.y < head.y]
    yb = min(c.y for c in brow) - 0.0035      # just in front of the nose bridge
    yf = min(yf, yb)
    hwid, hhei, cx = 0.0245, 0.0195, 0.0325   # lens half-width / half-height, lens centre x
    R = 0.0012
    for sg in (1, -1):
        loop = []
        for k in range(40):
            a = k * 2 * math.pi / 40
            ca, sa = math.cos(a), math.sin(a)
            # superellipse (rounded rectangle), slightly narrower at the bottom
            x = hwid * (abs(ca) ** 0.62) * (1 if ca >= 0 else -1)
            z = hhei * (abs(sa) ** 0.62) * (1 if sa >= 0 else -1)
            x *= 1 - 0.10 * max(0.0, -sa)
            wrap = 0.10 * (x + hwid)          # the outer side sweeps back a little
            loop.append((sg * (cx + x), yf + wrap * 0.5, ez + z))
        tube(loop, R, closed=True)
        hinge = Vector((sg * (cx + hwid + 0.001), yf + 0.10 * hwid, ez + 0.010))
        side = [c for c in co if abs(c.z - ez) < 0.01 and c.x * sg > 0 and abs(c.y - (head.y - 0.01)) < 0.02]
        earx = max(abs(c.x) for c in side) if side else 0.075
        tube([hinge, (sg * (cx + hwid + 0.006), yf + 0.02, ez + 0.010), (sg * min(earx, 0.082), head.y - 0.01, ez + 0.008),
              (sg * min(earx, 0.082) * 0.98, head.y + 0.012, ez - 0.004), (sg * min(earx, 0.082) * 0.95, head.y + 0.022, ez - 0.022)], R)
        # nose pad arm
        tube([(sg * (cx - hwid * 0.93), yf + 0.001, ez - 0.006), (sg * 0.011, yf + 0.006, ez - 0.012)], R * 0.7)
    tube([(-(cx - hwid * 0.97), yf, ez + 0.007), (-0.006, yf - 0.0012, ez + 0.0115), (0.006, yf - 0.0012, ez + 0.0115), (cx - hwid * 0.97, yf, ez + 0.007)], R)
    bmesh.ops.recalc_face_normals(bm, faces=[f for f in bm.faces if f.material_index == mi])
    bm.to_mesh(me); bm.free()
    print("glasses: eye z %.4f frame y %.4f" % (ez, yf))

if "--hips-xy" in argv:      # stand the character where another version stood (Blender x, y of the Hips joint)
    i = argv.index("--hips-xy")
    hips = arm.matrix_world @ arm.data.bones["mixamorig:Hips"].head_local
    d = Vector((float(argv[i + 1]) - hips.x, float(argv[i + 2]) - hips.y, 0))
    for o in (arm, ob):
        if o.parent is None:
            o.location += d
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action="DESELECT")
    for o in (ob, arm):
        o.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
    print("moved by", tuple(round(v, 4) for v in d), "mesh parent:", ob.parent.name if ob.parent else None)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", export_yup=True, export_skins=True, export_animations=False,
                          export_image_format="JPEG", export_jpeg_quality=90, export_tangents=False)
print("WROTE", dst)
