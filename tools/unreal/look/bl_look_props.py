"""[look] round 2: set dressing for the coach (Blender, built in the coach's own frame so the props sit exactly on its geometry).

    blender -b T:/unreal/src/coach/coach_unreal.blend -P tools/unreal/look/bl_look_props.py -- [--preview] [--no-export] [--no-sim]

The coach .blend is opened read-only (never saved). Props are built at their final world positions (Blender coach frame, metres; the
coach meshes are exported the same way, so in Unreal every prop actor sits at the origin like the coach meshes: Unreal cm =
100 (x, -y, z)). Each prop -> T:/unreal/musician/look/props/SM_LK_<name>.fbx (FBX -Z forward / Y up, as the coach), props.json lists
them with their material slots.

  RackRods     the luggage racks' floor: four 12 mm rods per side on the existing brackets (the build has only the outer rail and the
               wall shelf), sloping 11 deg towards the wall like the brackets, the full length of the coach
  Suitcase_*   Poly Haven 'vintage_suitcase' (CC0) x 0.78, lying on the racks, tilted with the rack
  Case_*       plain leather cases (rounded boxes, brown_leather), one violin case (shaped, black leather) on the quartet's rack
  Hat          a man's felt hat (crown with a centre dent and pinches, curled brim, ribbon band) on the quartet's rack
  Newspaper    a folded broadsheet lying on an empty seat (page texture: gen_look_tex.py T_LK_Newsprint)
  Coat         a wool overcoat folded over a seat back (cloth simulation onto the bench)
--preview: workbench stills from the Unreal cameras (Default, Aisle, Close) with the props -> T:/unreal/musician/look/props/preview_<cam>.png"""
import bpy, bmesh, json, math, os, sys
import numpy as np
from mathutils import Vector, Matrix, Euler

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = "T:/unreal/musician/look/props"; os.makedirs(OUT, exist_ok=True)
PH = "T:/unreal/musician/look/ph"
SC = bpy.context.scene
DG = lambda: bpy.context.evaluated_depsgraph_get()
COACH = [o for o in bpy.data.objects if o.type == "MESH"]
COL = bpy.data.collections.new("LK_Props"); SC.collection.children.link(COL)
PROPS = {}


def ray_down(x, y, z0=2.15):
    r = SC.ray_cast(DG(), Vector((x, y, z0)), Vector((0, 0, -1)))
    return r[1].z if r[0] else None


def new_obj(name, bm, mats):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    for m in mats:
        mm = bpy.data.materials.get(m) or bpy.data.materials.new(m); me.materials.append(mm)
    ob = bpy.data.objects.new(name, me); COL.objects.link(ob)
    return ob


def shade_smooth(ob, angle=40):
    for p in ob.data.polygons: p.use_smooth = True
    try:
        ob.data.set_sharp_from_angle(angle=math.radians(angle))
    except Exception:
        pass


def cube_uv(ob, size):
    """box-projected UVs in metres / size (textures of `size` metres)"""
    me = ob.data
    if not me.uv_layers: me.uv_layers.new(name="UVMap")
    uv = me.uv_layers[0].data
    for p in me.polygons:
        n = p.normal; ax = max(range(3), key=lambda i: abs(n[i]))
        for li in p.loop_indices:
            co = ob.matrix_world @ me.vertices[me.loops[li].vertex_index].co
            a, b = [(co.y, co.z), (co.x, co.z), (co.x, co.y)][ax]
            uv[li].uv = (a / size, b / size)


# ------------------------------------------------------------------ rack rods
RACK = {"y": [1.14, 1.19, 1.24, 1.29], "r": 0.006}


def rack_z(y):
    """top of the brackets (measured: y 1.12 -> 1.921, 1.30 -> 1.886; linear)"""
    return 1.921 + (y - 1.12) * (1.886 - 1.921) / (1.30 - 1.12)


def rack_rods():
    bm = bmesh.new()
    for side in (1, -1):
        for y in RACK["y"]:
            zc = rack_z(y) + RACK["r"]
            m = Matrix.Translation((0, side * y, zc)) @ Matrix.Rotation(math.pi / 2, 4, "Y")
            bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=RACK["r"], radius2=RACK["r"], depth=13.8, matrix=m)
    ob = new_obj("SM_LK_RackRods", bm, ["Brass"]); shade_smooth(ob, 60)
    PROPS["SM_LK_RackRods"] = {"slots": ["Brass"]}
    return ob


def rack_pose(x, side, depth_off=0.0):
    """matrix that puts an object resting on the rack (its local z up, base at z=0, centred) at coach x; tilt with the brackets"""
    y = 1.215 + depth_off
    z = rack_z(y) + 2 * RACK["r"]
    tilt = math.atan2(1.886 - 1.921, 0.18) * side      # towards the wall
    return Matrix.Translation((x, side * y, z)) @ Matrix.Rotation(-tilt, 4, "X")


# ------------------------------------------------------------------ suitcases (Poly Haven)
def suitcases(places):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=f"{PH}/vintage_suitcase/vintage_suitcase.gltf")
    new = [o for o in bpy.data.objects if o not in before]
    for o in new:
        for c in o.users_collection: c.objects.unlink(o)
    out = []
    for idx, (k, x, side, yaw) in enumerate(places):
        parts = [o for o in new if o.type == "MESH" and o.name.startswith(f"vintage_suitcase_0{k}")]
        bm = bmesh.new()
        for o in parts:
            t = bmesh.new(); t.from_mesh(o.data); t.transform(o.matrix_world); tmp = bpy.data.meshes.new("t"); t.to_mesh(tmp); t.free(); bm.from_mesh(tmp)
        co = np.array([v.co[:] for v in bm.verts]); c = (co.min(0) + co.max(0)) / 2
        # upright case (x length, y thickness, z height) -> lying on its side: thickness vertical, length along the coach
        bmesh.ops.translate(bm, verts=bm.verts, vec=Vector((-c[0], -c[1], -co[:, 2].min())))
        lay = Matrix.Rotation(math.pi / 2, 4, "X")
        bmesh.ops.transform(bm, matrix=Matrix.Scale(0.78, 4) @ lay, verts=bm.verts)
        co = np.array([v.co[:] for v in bm.verts]); bmesh.ops.translate(bm, verts=bm.verts, vec=Vector((0, -(co[:, 1].min() + co[:, 1].max()) / 2, -co[:, 2].min())))
        bmesh.ops.transform(bm, matrix=rack_pose(x, side) @ Matrix.Rotation(math.radians(yaw), 4, "Z"), verts=bm.verts)
        name = f"SM_LK_Suitcase_{idx}"
        me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
        me.materials.clear(); me.materials.append(bpy.data.materials.get(f"vintage_suitcase_0{k}"))
        ob = bpy.data.objects.new(name, me); COL.objects.link(ob)
        PROPS[name] = {"slots": [f"vintage_suitcase_0{k}"]}
        out.append(ob)
    return out


# ------------------------------------------------------------------ leather cases
def rounded_box(bm, size, r, segs=3):
    t = bmesh.new(); bmesh.ops.create_cube(t, size=1.0)
    bmesh.ops.scale(t, vec=Vector(size), verts=t.verts)
    bmesh.ops.bevel(t, geom=t.edges[:], offset=r, segments=segs, affect="EDGES", profile=0.5)
    tmp = bpy.data.meshes.new("t"); t.to_mesh(tmp); t.free(); bm.from_mesh(tmp)


def case(name, size, pose, slot="Leather"):
    bm = bmesh.new(); rounded_box(bm, size, 0.012)
    bmesh.ops.translate(bm, verts=bm.verts, vec=Vector((0, 0, size[2] / 2)))
    # a strap round the middle, a handle on top
    s = bmesh.new(); rounded_box(s, (0.03, size[1] + 0.006, size[2] + 0.006), 0.004, 2)
    for dx in (-size[0] * 0.28, size[0] * 0.28):
        s2 = s.copy(); bmesh.ops.translate(s2, verts=s2.verts, vec=Vector((dx, 0, size[2] / 2)))
        tmp = bpy.data.meshes.new("t"); s2.to_mesh(tmp); s2.free(); bm.from_mesh(tmp)
    s.free()
    bmesh.ops.transform(bm, matrix=pose, verts=bm.verts)
    ob = new_obj(name, bm, [slot]); shade_smooth(ob, 50); cube_uv(ob, 1.0)
    PROPS[name] = {"slots": [slot]}
    return ob


def violin_case(name, pose):
    """oblong, shaped ('dart') violin case 0.80 x 0.25 (wide end) / 0.12 x 0.10, black leather"""
    bm = bmesh.new()
    prof = []
    for i in range(41):
        t = i / 40; x = -0.40 + 0.80 * t
        w = 0.125 - 0.06 * t + 0.02 * math.sin(math.pi * t) * (1 - t)   # wide (body) end -> narrow (scroll) end
        prof.append((x, w))
    top = [bm.verts.new((x, w, 0)) for x, w in prof] + [bm.verts.new((x, -w, 0)) for x, w in reversed(prof)]
    f = bm.faces.new(top)
    r = bmesh.ops.extrude_face_region(bm, geom=[f]); vv = [e for e in r["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, verts=vv, vec=Vector((0, 0, 0.10)))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-6], offset=0.018, segments=4, affect="EDGES", profile=0.5)
    bmesh.ops.transform(bm, matrix=pose, verts=bm.verts)
    ob = new_obj(name, bm, ["CaseBlack"]); shade_smooth(ob, 50); cube_uv(ob, 1.0)
    PROPS[name] = {"slots": ["CaseBlack"]}
    return ob


# ------------------------------------------------------------------ hat
def hat(name, pose):
    """a felt fedora: crown 0.12 high, 0.19 x 0.16 oval, centre dent + front pinches; brim 0.055 wide, curled up at the sides"""
    bm = bmesh.new()
    nu, nv = 48, 18
    rows = []
    for j in range(nv + 1):
        t = j / nv
        for i in range(nu):
            a = 2 * math.pi * i / nu
            ca, sa = math.cos(a), math.sin(a)
            if t < 0.5:                         # brim: from the edge (t=0) to the crown base (t=0.5)
                s = t / 0.5
                rx, ry = 0.095 + 0.055 * (1 - s), 0.080 + 0.055 * (1 - s)
                z = 0.012 * (1 - s) ** 2 * (abs(sa) ** 2) * 2.2 - 0.004 * (1 - s) * max(0, ca) ** 2
            else:                               # crown: base (t=0.5) to the top centre (t=1)
                s = (t - 0.5) / 0.5
                taper = 1 - 0.12 * s
                rx, ry = 0.095 * taper, 0.080 * taper
                z = 0.12 * math.sin(min(1, s * 1.35) * math.pi / 2)
                if s > 0.72:                    # top: dented crease along the length
                    k = (s - 0.72) / 0.28
                    rx *= (1 - k); ry *= (1 - k) * (1 - 0.6 * k)
                    z = 0.12 - 0.035 * k * (1 - 0.3 * abs(ca))
                pinch = 0.018 * math.exp(-((a - 0.45) ** 2) / 0.04) + 0.018 * math.exp(-((a + 0.45) ** 2) / 0.04)
                ry -= pinch * s * abs(sa) * 2
            rows.append(bm.verts.new((rx * ca, ry * sa, z)))
    for j in range(nv):
        for i in range(nu):
            a, b = j * nu + i, j * nu + (i + 1) % nu
            bm.faces.new((rows[a], rows[b], rows[b + nu], rows[a + nu]))
    bm.faces.new([rows[nv * nu + i] for i in range(nu)][::-1]) if False else None
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    # thickness
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=0.003) if hasattr(bmesh.ops, "solidify") else None
    # ribbon band: a ring at the crown base
    band = bmesh.new()
    bmesh.ops.create_cone(band, cap_ends=False, segments=48, radius1=0.0965, radius2=0.093, depth=0.026,
                          matrix=Matrix.Translation((0, 0, 0.016)) @ Matrix.Scale(1.0, 4))
    for v in band.verts: v.co.y *= 0.080 / 0.095 * 1.01; v.co.x *= 1.01
    tmp = bpy.data.meshes.new("t"); band.to_mesh(tmp); band.free()
    n0 = len(bm.faces); bm.from_mesh(tmp)
    bm.faces.ensure_lookup_table()
    for f in bm.faces[n0:]: f.material_index = 1
    bmesh.ops.transform(bm, matrix=pose, verts=bm.verts)
    ob = new_obj(name, bm, ["Felt", "HatBand"]); shade_smooth(ob, 70); cube_uv(ob, 0.5)
    PROPS[name] = {"slots": ["Felt", "HatBand"]}
    return ob


# ------------------------------------------------------------------ newspaper
def newspaper(name, pose):
    """a broadsheet folded in quarters: 0.30 x 0.38 m, 4 layers -> a slightly curled sheet with a soft fold edge"""
    bm = bmesh.new()
    nx, ny = 30, 38
    W, H = 0.30, 0.38
    vs = {}
    for j in range(ny + 1):
        for i in range(nx + 1):
            x, y = (i / nx - 0.5) * W, (j / ny - 0.5) * H
            z = 0.004 * (x / W * 2) ** 2 + 0.006 * max(0, (y / H * 2)) ** 3 + 0.0015 * math.sin(x * 40) * (y / H + 0.5)
            vs[i, j] = bm.verts.new((x, y, z + 0.003))
    for j in range(ny):
        for i in range(nx):
            bm.faces.new((vs[i, j], vs[i + 1, j], vs[i + 1, j + 1], vs[i, j + 1]))
    uvl = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for l in f.loops:
            l[uvl].uv = (l.vert.co.x / W + 0.5, l.vert.co.y / H + 0.5)
    # the folded edge's thickness: a thin underside copy
    bmesh.ops.transform(bm, matrix=pose, verts=bm.verts)
    ob = new_obj(name, bm, ["Newsprint"]); shade_smooth(ob, 80)
    PROPS[name] = {"slots": ["Newsprint"]}
    return ob


# ------------------------------------------------------------------ coat (cloth)
def coat(name, x_back, side, sim=True):
    """a wool overcoat folded lengthwise (1.05 x 0.42 m, two layers welded at the fold) dropped over the bench back at x_back"""
    zt = None
    for dx in np.linspace(-0.08, 0.10, 37):          # the back cushion's top (median over the width, not the grab handle)
        zs = [ray_down(x_back + dx, side * yy, 1.6) for yy in (0.70, 0.85, 1.0, 1.15)]
        zs = [z for z in zs if z is not None]
        if zs:
            z = float(np.median(zs))
            if zt is None or z > zt[0] + 1e-4: zt = (z, x_back + dx)
    ztop, xb = zt
    bm = bmesh.new()
    nu, nv = 16, 44; Wd, L = 0.44, 1.10                 # u across the coach (the coat's folded width), v along x (its length, over the back)
    vs = {}
    for j in range(nv + 1):
        for i in range(nu + 1):
            u, v = i / nu, j / nv
            vs[i, j] = bm.verts.new((xb + (v - 0.5) * L, side * (0.66 + u * Wd), ztop + 0.012 + 0.003 * math.sin(u * 11 + v * 5)))
    for j in range(nv):
        for i in range(nu):
            bm.faces.new((vs[i, j], vs[i + 1, j], vs[i + 1, j + 1], vs[i, j + 1]))
    bm.faces.ensure_lookup_table()
    ob = new_obj(name, bm, ["Wool"]); shade_smooth(ob, 80)
    me = ob.data; me.uv_layers.new(name="UVMap")
    for p in me.polygons:
        for li in p.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co; me.uv_layers[0].data[li].uv = (co.y / 0.8, co.x / 0.8 + co.z / 0.8)
    if sim:
        SC.collection.objects.link(ob) if ob.name not in SC.collection.objects else None
        ncol = 0
        for o in COACH:
            if not ("bench" in o.name or "floor" in o.name): continue
            bb = [o.matrix_world @ Vector(c) for c in o.bound_box]
            if "floor" in o.name or (min(c.x for c in bb) - 0.3 < xb < max(c.x for c in bb) + 0.3 and max(c.y * side for c in bb) > 0):
                if not any(m.type == "COLLISION" for m in o.modifiers): o.modifiers.new("col", "COLLISION")
                o.collision.thickness_outer = 0.006; o.collision.cloth_friction = 40.0; ncol += 1
        print("coat colliders", ncol, "back top", xb, ztop)
        vg = ob.vertex_groups.new(name="pin")
        mid = [i for i, v in enumerate(ob.data.vertices) if abs(v.co.x - xb) < 0.013]
        vg.add(mid, 1.0, "REPLACE")
        cm = ob.modifiers.new("cloth", "CLOTH"); s = cm.settings; s.vertex_group_mass = "pin"
        s.quality = 8; s.mass = 0.6; s.tension_stiffness = 25; s.compression_stiffness = 25; s.shear_stiffness = 8; s.bending_stiffness = 2.0
        s.air_damping = 2.0; cm.collision_settings.distance_min = 0.004; cm.collision_settings.use_self_collision = False
        SC.frame_start = 1; SC.frame_end = 120
        cm.point_cache.frame_start = 1; cm.point_cache.frame_end = 120
        for f in range(1, 121): SC.frame_set(f)
        dg = DG(); ev = ob.evaluated_get(dg)
        me2 = bpy.data.meshes.new_from_object(ev); ob.modifiers.remove(cm); ob.data = me2
        SC.frame_set(1)
    s_ = ob.modifiers.new("solid", "SOLIDIFY"); s_.thickness = 0.008; s_.offset = 1.0
    sub = ob.modifiers.new("sub", "SUBSURF"); sub.levels = 1; sub.render_levels = 1
    dg = DG(); me3 = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    for m in list(ob.modifiers): ob.modifiers.remove(m)
    ob.data = me3; shade_smooth(ob, 80)
    PROPS[name] = {"slots": ["Wool"], "bench_back_top": [xb, ztop]}
    return ob


# ------------------------------------------------------------------ preview cameras (Unreal -> Blender)
CAMS = {"Default": ((82.0, -82.0, 145.0), (-22.85, 90.0), 15.6), "Aisle": ((242.0, -47.5, 122.0), (-7.78, 146.85), 24.0),
        "Close": ((192.0, -80.0, 112.0), (-1.9, 114.44), 50.0)}


def preview():
    cam = bpy.data.cameras.new("pc"); co = bpy.data.objects.new("pc", cam); SC.collection.objects.link(co); SC.camera = co
    cam.sensor_fit = "HORIZONTAL"; cam.sensor_width = 36.0; cam.sensor_height = 20.25
    SC.render.engine = "BLENDER_WORKBENCH"; SC.display.shading.light = "STUDIO"; SC.display.shading.color_type = "OBJECT"
    SC.display.shading.show_cavity = True; SC.render.resolution_x = 960; SC.render.resolution_y = 540
    for o in bpy.data.objects:
        if o.type == "MESH": o.color = (0.75, 0.75, 0.75, 1)
    for o in COL.objects: o.color = (0.9, 0.25, 0.15, 1)
    for nm_, (p, (pitch, yaw), f) in CAMS.items():
        cam.lens = f
        pos = Vector((p[0] / 100, -p[1] / 100, p[2] / 100))
        pr, yr = math.radians(pitch), math.radians(yaw)
        fwd = Vector((math.cos(pr) * math.cos(yr), -math.cos(pr) * math.sin(yr), math.sin(pr)))
        co.location = pos; co.rotation_euler = fwd.to_track_quat("-Z", "Y").to_euler()
        SC.render.filepath = f"{OUT}/preview_{nm_}.png"; bpy.ops.render.render(write_still=True)


def export():
    for ob in COL.objects:
        bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
        bpy.ops.export_scene.fbx(filepath=f"{OUT}/{ob.name}.fbx", use_selection=True, object_types={"MESH"}, apply_unit_scale=True,
                                 apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE", use_mesh_modifiers=True, use_tspace=True,
                                 bake_anim=False, use_custom_props=False, axis_forward="-Z", axis_up="Y", path_mode="AUTO", embed_textures=False)
        co = np.array([ob.matrix_world @ v.co for v in ob.data.vertices])
        PROPS[ob.name].update({"fbx": f"{OUT}/{ob.name}.fbx", "bounds_m": [co.min(0).round(3).tolist(), co.max(0).round(3).tolist()], "tris": sum(len(p.vertices) - 2 for p in ob.data.polygons)})
    json.dump(PROPS, open(f"{OUT}/props.json", "w"), indent=1)


# ------------------------------------------------------------------ build
rack_rods()
# the quartet sits on the far side (y < 0) around x 0.3 .. 1.4; Aisle looks from x 2.4 towards -x
suitcases([(1, -1.6, -1, 4), (2, -3.3, -1, -3), (1, -2.4, 1, -6), (2, -4.6, 1, 2)])
case("SM_LK_Case_0", (0.62, 0.36, 0.17), rack_pose(-0.55, 1) @ Matrix.Rotation(math.radians(3), 4, "Z"))
case("SM_LK_Case_1", (0.50, 0.30, 0.14), rack_pose(-5.6, -1) @ Matrix.Rotation(math.radians(-5), 4, "Z"))
violin_case("SM_LK_ViolinCase", rack_pose(-3.55, 1) @ Matrix.Rotation(math.radians(178), 4, "Z"))
hat("SM_LK_Hat", rack_pose(-1.3, 1, -0.02) @ Matrix.Rotation(math.radians(20), 4, "Z"))
newspaper("SM_LK_Newspaper", Matrix.Translation((-0.62, -0.80, max(ray_down(-0.62 + dx, -0.80 + dy, 0.9) or 0.47 for dx in (-0.15, 0, 0.15) for dy in (-0.19, 0, 0.19)) + 0.002)) @ Matrix.Rotation(math.radians(-14), 4, "Z"))
coat("SM_LK_Coat", -1.0, -1, sim="--no-sim" not in A)
if "--preview" in A: preview()
if "--no-export" not in A: export()
print("PROPS", json.dumps({k: v.get("bounds_m") for k, v in PROPS.items()}))
