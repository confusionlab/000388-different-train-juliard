"""Procedural mid-century passenger coach for the Different Trains VR scene (Blender 5.2, Cycles).

Modelled on the carriage of the quartet composite: olive mohair high-back benches on greige steel frames
with aisle brackets and grab handles, cream walls and window posts, an olive-brown lower wall with louvred
heater grilles, rounded steel-framed windows with four-pane transoms, a curved cream ceiling with globe
lamps and luggage racks, and a worn dark plank floor.

Real-time photorealism: every static surface is joined into one mesh with a second UV set ("LM") and the
scene's path-traced diffuse lighting (direct + indirect, sky through the windows, sun, lamps) is baked into a
lightmap. The viewer shows albedo textures x baked irradiance, so it looks path traced but costs almost nothing.

  blender --background --factory-startup --python tools/train3d/build_coach.py -- [--samples 512] [--lm 4096]
Outputs: public/train/coach.glb, .work/train3d/coach_lightmap.exr (linear irradiance, encoded by
tools/train3d/encode_lightmap.py), .work/train3d/coach.blend, public/train/coach.json (layout for the viewer)
"""
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[2]
TEX = ROOT / "public" / "textures"
OUT = ROOT / "public" / "train"
WORK = ROOT / ".work" / "train3d"

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def arg(name, default):
    return type(default)(argv[argv.index(name) + 1]) if name in argv else default
SAMPLES = arg("--samples", 512)
LM_SIZE = arg("--lm", 4096)
NO_BAKE = "--no-bake" in argv
PREVIEW = "--preview" in argv

# ----------------------------------------------------------------------------- dimensions (metres, Z up)
L = 14.0          # interior length (x from -L/2 to L/2)
HW = 1.45         # half width: window walls at y = -HW (far, the quartet side) and +HW
WALL_H = 2.0      # side wall height where the ceiling arc starts
APEX = 2.55       # ceiling apex
PITCH = 1.0       # window / seat-row pitch
SILL = 0.80       # bottom of the window opening
WIN_TOP = 1.82    # top of the window opening
TRANSOM = 1.50    # bottom of the transom (upper sash)
WIN_W = 0.80      # opening width
AISLE = 0.47      # half aisle width (bench aisle edge at |y| = AISLE)

# ----------------------------------------------------------------------------- scene reset
bpy.ops.wm.read_factory_settings(use_empty=True)
WORK.mkdir(parents=True, exist_ok=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"


def link(obj):
    scene.collection.objects.link(obj)
    return obj


# ----------------------------------------------------------------------------- materials
def image(name, colorspace="sRGB"):
    p = TEX / name
    img = bpy.data.images.load(str(p), check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


_tinted = {}
def tinted_image(name, tint, contrast=1.0):
    """A copy of a texture with its colour multiplied by tint, so the tint survives glTF export."""
    key = (name, tuple(tint), contrast)
    if key in _tinted:
        return _tinted[key]
    import numpy as np
    src = image(name)
    w, h = src.size
    px = np.empty(w * h * 4, dtype=np.float32)
    src.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    if contrast != 1.0:  # pull the texture's blotches toward its mean (worn, even mohair)
        mean = px[:, :3].mean(0, keepdims=True)
        px[:, :3] = mean + (px[:, :3] - mean) * contrast
    px[:, :3] *= np.array(tint, dtype=np.float32)
    img = bpy.data.images.new(f"{Path(name).stem}_t{len(_tinted)}", w, h, alpha=False)
    img.pixels.foreach_set(px.ravel())
    (WORK / "tex").mkdir(parents=True, exist_ok=True)
    img.filepath_raw = str(WORK / "tex" / f"{img.name}.png")
    img.file_format = "PNG"
    img.save()
    img.colorspace_settings.name = "sRGB"
    _tinted[key] = img
    return img


def pbr(name, base=None, tint=(1, 1, 1), rough=0.6, metal=0.0, color=None, normal=None, rough_map=None,
        normal_strength=0.6, emission=None, emission_strength=0.0, contrast=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if base:
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = image(base) if tuple(tint) == (1, 1, 1) and contrast == 1.0 else tinted_image(base, tint, contrast)
        nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
    elif color:
        bsdf.inputs["Base Color"].default_value = (*color, 1)
    if rough_map:
        r = nt.nodes.new("ShaderNodeTexImage")
        r.image = image(rough_map, "Non-Color")
        nt.links.new(r.outputs["Color"], bsdf.inputs["Roughness"])
    if normal:
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = image(normal, "Non-Color")
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = normal_strength
        nt.links.new(n.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*emission, 1)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return m


MAT = {
    "mohair": pbr("Mohair", "olive-velvet_basecolor.png", tint=(1.32, 1.26, 1.0), contrast=0.5, rough=0.95,
                  normal="olive-velvet_normal.png", rough_map="olive-velvet_roughness.png", normal_strength=0.8),
    "piping": pbr("Piping", color=(0.10, 0.09, 0.06), rough=0.7),
    "frame": pbr("SeatFrame", color=(0.17, 0.155, 0.13), rough=0.5, metal=0.15),
    "chrome": pbr("Chrome", color=(0.75, 0.74, 0.70), rough=0.22, metal=1.0),
    "wall": pbr("WallCream", "ivory-ceiling_basecolor.png", tint=(0.80, 0.80, 0.75), rough=0.55,
                normal="ivory-ceiling_normal.png", normal_strength=0.3),
    "lower": pbr("WallLower", "ivory-ceiling_basecolor.png", tint=(0.22, 0.18, 0.11), rough=0.4,
                 normal="ivory-ceiling_normal.png", normal_strength=0.3),
    "ceiling": pbr("Ceiling", "ivory-ceiling_basecolor.png", tint=(0.93, 0.91, 0.84), rough=0.7,
                   normal="ivory-ceiling_normal.png", normal_strength=0.2),
    "winframe": pbr("WindowFrame", color=(0.55, 0.55, 0.52), rough=0.35, metal=0.8),
    "floor": pbr("Floor", "oak-floor_basecolor.png", tint=(0.62, 0.52, 0.40), contrast=0.8, rough=0.75,
                 normal="oak-floor_normal.png", rough_map="oak-floor_roughness.png", normal_strength=0.7),
    "grille": pbr("Grille", color=(0.30, 0.29, 0.26), rough=0.5, metal=0.6),
    "brass": pbr("Brass", "aged-brass_basecolor.png", rough=0.35, metal=1.0, normal="aged-brass_normal.png"),
    "door": pbr("DoorWood", "walnut-panels_basecolor.png", tint=(0.8, 0.7, 0.6), rough=0.5,
                normal="walnut-panels_normal.png", normal_strength=0.5),
    "rack": pbr("RackNet", "woven-canvas_basecolor.png", tint=(0.6, 0.55, 0.45), rough=0.9),
    "glass": pbr("Glass", color=(0.8, 0.85, 0.85), rough=0.05),
    "lamp": pbr("LampGlobe", "frosted-glass_basecolor.png", rough=0.3, emission=(1.0, 0.86, 0.66), emission_strength=6.0),
}
TILE = {  # texture repeat size in metres
    "mohair": 0.35, "wall": 1.2, "lower": 1.2, "ceiling": 1.5, "floor": 1.6, "door": 1.0, "rack": 0.5,
    "brass": 0.3, "lamp": 0.4,
}


# ----------------------------------------------------------------------------- mesh helpers
def box(name, size, loc, mat, bevel=0.0, segments=2, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel > 0:
        b = o.modifiers.new("bevel", "BEVEL")
        b.width = bevel
        b.segments = segments
        b.limit_method = "ANGLE"
    o.data.materials.append(MAT[mat])
    o["mat"] = mat
    return o


def cylinder(name, r, depth, loc, mat, rot=(0, 0, 0), verts=24):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=depth, location=loc, rotation=rot, vertices=verts)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(MAT[mat])
    o["mat"] = mat
    return o


def tube_path(name, pts, r, mat, closed=False):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = r
    cu.bevel_resolution = 4
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for p, c in zip(sp.points, pts):
        p.co = (*c, 1)
    sp.use_cyclic_u = closed
    o = link(bpy.data.objects.new(name, cu))
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.convert(target="MESH")
    o = bpy.context.active_object
    o.data.materials.append(MAT[mat])
    o["mat"] = mat
    return o


def apply_mods(o):
    bpy.context.view_layer.objects.active = o
    for m in list(o.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)


# ----------------------------------------------------------------------------- shell
objs = []

def add(o):
    objs.append(o)
    return o

# floor
add(box("floor", (L, 2 * HW, 0.04), (0, 0, -0.02), "floor"))
# ceiling arc (cream), built as a ribbon along x
def ceiling():
    bm = bmesh.new()
    n = 24
    prof = []
    for i in range(n + 1):
        t = i / n
        a = math.pi * t
        y = -HW * math.cos(a)
        z = WALL_H + (APEX - WALL_H) * math.sin(a)
        prof.append((y, z))
    rows = []
    for x in (-L / 2, L / 2):
        rows.append([bm.verts.new((x, y, z)) for y, z in prof])
    for i in range(n):
        bm.faces.new((rows[0][i], rows[0][i + 1], rows[1][i + 1], rows[1][i]))
    me = bpy.data.meshes.new("ceiling")
    bm.to_mesh(me)
    o = link(bpy.data.objects.new("ceiling", me))
    o.data.materials.append(MAT["ceiling"])
    o["mat"] = "ceiling"
    return o
add(ceiling())

# side walls: one strip per window bay (lower panel, posts, header), both sides
xs_bays = [(-L / 2 + PITCH * (i + 0.5)) for i in range(int(L / PITCH))]
for side in (-1, 1):
    y = side * HW
    face = -side  # inward normal sign along y
    for cx in xs_bays:
        x0, x1 = cx - PITCH / 2, cx + PITCH / 2
        # lower panel (brown-olive) and the sill
        add(box("wall_lower", (PITCH, 0.03, SILL), (cx, y + side * 0.015, SILL / 2), "lower"))
        add(box("sill", (PITCH, 0.07, 0.035), (cx, y - side * 0.02, SILL + 0.012), "lower", bevel=0.008))
        # cream posts either side of the opening
        post_w = (PITCH - WIN_W) / 2
        for px in (x0 + post_w / 2, x1 - post_w / 2):
            add(box("post", (post_w, 0.05, WIN_TOP - SILL), (px, y + side * 0.0, (SILL + WIN_TOP) / 2), "wall", bevel=0.01))
        # header above the window up to the ceiling spring
        add(box("header", (PITCH, 0.04, WALL_H - WIN_TOP), (cx, y + side * 0.005, (WIN_TOP + WALL_H) / 2), "wall"))
        # window frame: outer frame bars + transom rail + muntins (steel)
        fy = y + side * 0.02
        t = 0.035
        add(box("wf_bottom", (WIN_W, 0.05, t), (cx, fy, SILL + t / 2), "winframe", bevel=0.006))
        add(box("wf_top", (WIN_W, 0.05, t), (cx, fy, WIN_TOP - t / 2), "winframe", bevel=0.006))
        for sx in (cx - WIN_W / 2 + t / 2, cx + WIN_W / 2 - t / 2):
            add(box("wf_side", (t, 0.05, WIN_TOP - SILL), (sx, fy, (SILL + WIN_TOP) / 2), "winframe", bevel=0.006))
        add(box("wf_transom", (WIN_W, 0.06, 0.045), (cx, fy - side * 0.005, TRANSOM), "winframe", bevel=0.008))
        for k in (1, 2, 3):
            mx = cx - WIN_W / 2 + WIN_W * k / 4
            add(box("wf_muntin", (0.022, 0.04, WIN_TOP - TRANSOM), (mx, fy, (TRANSOM + WIN_TOP) / 2), "winframe"))
        # rounded inner corners of the lower sash (small fillets)
        for sx, sz in ((cx - WIN_W / 2 + t, SILL + t), (cx + WIN_W / 2 - t, SILL + t),
                       (cx - WIN_W / 2 + t, TRANSOM - 0.022), (cx + WIN_W / 2 - t, TRANSOM - 0.022)):
            add(box("wf_fillet", (0.045, 0.045, 0.045), (sx, fy, sz), "winframe", rot=(0, math.radians(45), 0)))
        # latches on the transom
        for lx in (cx - WIN_W * 0.28, cx + WIN_W * 0.28):
            add(box("latch", (0.03, 0.03, 0.05), (lx, fy - side * 0.03, TRANSOM + 0.06), "brass", bevel=0.006))
        # heater grille under the window (between seat rows), louvred
        gx = cx + 0.12
        add(box("grille_box", (0.42, 0.06, 0.24), (gx, y - side * 0.03, 0.17), "grille", bevel=0.005))
        for k in range(7):
            add(box("grille_slat", (0.38, 0.012, 0.012), (gx, y - side * 0.062, 0.075 + k * 0.03), "frame"))
        # glass (not lightmapped; the viewer renders the moving landscape behind it)
        g1 = box("glass_low", (WIN_W - 2 * t, 0.006, TRANSOM - SILL - t), (cx, y + side * 0.03, (SILL + t + TRANSOM) / 2), "glass")
        g2 = box("glass_up", (WIN_W - 2 * t, 0.006, WIN_TOP - TRANSOM - t), (cx, y + side * 0.03, (TRANSOM + WIN_TOP - t) / 2 + 0.01), "glass")
        g1["glass"] = g2["glass"] = True
        # wall behind the glass, outside, so the shell is closed for the bake only where needed (none here)

# end walls with a door and a small window
for side in (-1, 1):
    x = side * L / 2
    add(box("end_wall_l", (0.03, HW - 0.45, WALL_H), (x, -(HW + 0.45) / 2, WALL_H / 2), "wall"))
    add(box("end_wall_r", (0.03, HW - 0.45, WALL_H), (x, (HW + 0.45) / 2, WALL_H / 2), "wall"))
    add(box("end_door", (0.04, 0.9, 1.95), (x - side * 0.01, 0, 0.975), "door", bevel=0.01))
    add(box("end_door_frame", (0.05, 1.0, 0.06), (x - side * 0.015, 0, 1.98), "frame", bevel=0.01))
    add(box("end_lintel", (0.03, 2 * HW, APEX - WALL_H + 0.05), (x, 0, WALL_H + (APEX - WALL_H) / 2), "wall"))
    add(box("end_lower", (0.04, 2 * HW, 0.06), (x - side * 0.01, 0, 0.03), "lower"))
    handle = cylinder("door_handle", 0.012, 0.12, (x - side * 0.04, 0.32, 1.0), "chrome", rot=(math.radians(90), 0, 0))
    add(handle)

# luggage racks: two chrome rails + brackets + canvas net, both sides
for side in (-1, 1):
    for rail_y, rail_z in ((side * (HW - 0.05), 1.98), (side * (HW - 0.34), 1.93)):
        add(cylinder("rack_rail", 0.012, L - 0.2, (0, rail_y, rail_z), "chrome", rot=(0, math.radians(90), 0)))
    for bx in [(-L / 2 + 0.5 + i * 1.0) for i in range(int(L) - 0)]:
        add(tube_path("rack_bracket", [(bx, side * (HW - 0.01), 1.88), (bx, side * (HW - 0.18), 1.90),
                                       (bx, side * (HW - 0.34), 1.93)], 0.008, "chrome"))
    net = box("rack_net", (L - 0.3, 0.30, 0.008), (0, side * (HW - 0.19), 1.915), "rack")
    net.rotation_euler = (side * math.radians(-6), 0, 0)
    add(net)

# globe lamps along the ceiling centre
for lx in [(-L / 2 + 1.0 + i * 2.0) for i in range(int(L / 2))]:
    add(cylinder("lamp_base", 0.09, 0.03, (lx, 0, APEX - 0.02), "brass"))
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.11, location=(lx, 0, APEX - 0.14), segments=32, ring_count=16)
    g = bpy.context.active_object
    g.name = "lamp_globe"
    g.data.materials.append(MAT["lamp"])
    g["mat"] = "lamp"
    g["lamp"] = True

# ----------------------------------------------------------------------------- benches
def bench(x_back, side, name):
    """High-back two-seat bench facing +x. side = -1 (far wall) or +1 (near wall)."""
    y_wall = side * (HW - 0.06)
    y_aisle = side * AISLE
    yc = (y_wall + y_aisle) / 2
    wy = abs(y_wall - y_aisle)
    parts = []
    # cushion
    c = box(name + "_cushion", (0.50, wy, 0.15), (x_back + 0.29, yc, 0.39), "mohair", bevel=0.055, segments=5)
    sub = c.modifiers.new("sub", "SUBSURF"); sub.levels = 2; sub.render_levels = 2
    parts.append(c)
    # backrest: tilted padded panel, upholstered both sides
    tilt = math.radians(10)
    b = box(name + "_back", (0.16, wy, 0.66), (x_back - 0.02, yc, 0.79), "mohair", bevel=0.06, segments=5, rot=(0, -tilt, 0))
    sub = b.modifiers.new("sub", "SUBSURF"); sub.levels = 2; sub.render_levels = 2
    parts.append(b)
    # steel frame: edge cap on the back + aisle-side strap (down the back, forward under the arm) + arm
    parts.append(box(name + "_frame_top", (0.16, wy + 0.02, 0.022), (x_back - 0.075, yc, 1.115), "frame", bevel=0.008, rot=(0, -tilt, 0)))
    ya = y_aisle
    bt = (x_back - 0.075, 1.10)   # top of the back (x, z) at the aisle end
    strap = [(bt[0], ya, bt[1]), (x_back + 0.02, ya, 0.55), (x_back + 0.10, ya, 0.47), (x_back + 0.50, ya, 0.47),
             (x_back + 0.53, ya, 0.42)]
    parts.append(tube_path(name + "_strap", strap, 0.016, "frame"))
    parts.append(tube_path(name + "_arm", [(x_back + 0.05, ya, 0.63), (x_back + 0.40, ya, 0.63), (x_back + 0.44, ya, 0.58),
                                           (x_back + 0.44, ya, 0.48)], 0.014, "frame"))
    # small chrome grab handle on the aisle corner of the back
    gx = x_back - 0.10
    parts.append(tube_path(name + "_grab", [(gx, ya, 1.08), (gx - 0.015, ya, 1.15), (gx + 0.05, ya, 1.17), (gx + 0.09, ya, 1.12)],
                           0.009, "chrome"))
    # pedestal leg at the aisle end + floor plate, wall rail at the wall end
    parts.append(box(name + "_leg", (0.06, 0.06, 0.32), (x_back + 0.28, y_aisle - side * 0.08, 0.16), "frame", bevel=0.008))
    parts.append(box(name + "_foot", (0.24, 0.14, 0.012), (x_back + 0.28, y_aisle - side * 0.08, 0.006), "frame", bevel=0.004))
    parts.append(box(name + "_wallrail", (0.50, 0.04, 0.05), (x_back + 0.29, y_wall + side * 0.02, 0.30), "frame", bevel=0.008))
    parts.append(box(name + "_under", (0.46, wy - 0.06, 0.04), (x_back + 0.29, yc, 0.30), "frame"))
    return parts

# rows: seat back just behind each window post (as in the composite)
row_backs = [cx - PITCH / 2 + 0.10 for cx in xs_bays][1:]
for side in (-1, 1):
    for i, xb in enumerate(row_backs):
        for o in bench(xb, side, f"bench_{'far' if side < 0 else 'near'}_{i:02d}"):
            add(o)

# ----------------------------------------------------------------------------- UVs (world box mapping, metres / tile)
def box_uv(o):
    key = o.get("mat", "frame")
    tile = TILE.get(key, 0.5)
    me = o.data
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.verify()
    mw = o.matrix_world
    for f in bm.faces:
        n = (mw.to_3x3() @ f.normal).normalized()
        ax = max(range(3), key=lambda k: abs(n[k]))
        for lp in f.loops:
            p = mw @ lp.vert.co
            if ax == 0:
                u, v = p.y, p.z
            elif ax == 1:
                u, v = p.x, p.z
            else:
                u, v = p.x, p.y
            lp[uv].uv = (u / tile, v / tile)
    bm.to_mesh(me)
    bm.free()

meshes = []
for o in list(scene.collection.objects):
    if o.type != "MESH":
        continue
    apply_mods(o)
    meshes.append(o)
for o in meshes:
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    box_uv(o)

static = [o for o in meshes if not o.get("glass") and not o.get("lamp")]
glass = [o for o in meshes if o.get("glass")]
lamps = [o for o in meshes if o.get("lamp")]

def join(objs, name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = name
    o.data.name = name
    return o

coach = join(static, "Coach")
glass_o = join(glass, "Glass")
lamps_o = join(lamps, "Lamps")

# lightmap UVs
lm_uv = coach.data.uv_layers.new(name="LM")
coach.data.uv_layers.active = lm_uv
bpy.ops.object.select_all(action="DESELECT")
coach.select_set(True)
bpy.context.view_layer.objects.active = coach
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.004, area_weight=0.0, scale_to_bounds=False)
bpy.ops.uv.pack_islands(margin=0.003, rotate=True)
bpy.ops.object.mode_set(mode="OBJECT")
coach.data.uv_layers["UVMap"].active_render = True
coach.data.uv_layers.active = coach.data.uv_layers["LM"]

# ----------------------------------------------------------------------------- lighting for the bake
world = bpy.data.worlds.new("Sky")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
sky = world.node_tree.nodes.new("ShaderNodeTexSky")
try:
    sky.sky_type = "NISHITA"
except Exception:
    pass
world.node_tree.links.new(sky.outputs["Color"], bg.inputs["Color"])
for attr in ("sun_disc", "use_sun_disc"):  # no hard sun: soft daylight like the composite
    if hasattr(sky, attr):
        setattr(sky, attr, False)
bg.inputs["Strength"].default_value = 0.8
sun = bpy.data.lights.new("Sun", "SUN")
sun.energy = 0.0  # composite look: soft sky light only, no hard sun patches
sun.angle = math.radians(12)
sun.color = (1.0, 0.93, 0.82)
sun_o = link(bpy.data.objects.new("Sun", sun))
# low afternoon sun entering through the near-side windows, landing on the far (quartet) side
sun_o.rotation_euler = (math.radians(62), 0, math.radians(200))
# warm interior lamps
for i, lx in enumerate([(-L / 2 + 1.0 + i * 2.0) for i in range(int(L / 2))]):
    pl = bpy.data.lights.new(f"LampLight{i}", "POINT")
    pl.energy = 25
    pl.color = (1.0, 0.82, 0.6)
    pl.shadow_soft_size = 0.11
    o = link(bpy.data.objects.new(f"LampLight{i}", pl))
    o.location = (lx, 0, APEX - 0.16)
glass_o.hide_render = True  # sky light enters freely during the bake
lamps_o.hide_render = True

scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
for dev_type in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = dev_type
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == dev_type
        break
    except Exception:
        continue
scene.cycles.device = "GPU"
scene.cycles.samples = SAMPLES
scene.cycles.use_denoising = False
scene.cycles.max_bounces = 8
scene.cycles.diffuse_bounces = 4

layout = dict(length=L, half_width=HW, wall_h=WALL_H, apex=APEX, pitch=PITCH, sill=SILL, win_top=WIN_TOP,
              transom=TRANSOM, win_w=WIN_W, aisle=AISLE, bays=xs_bays, row_backs=row_backs)
OUT.mkdir(parents=True, exist_ok=True)
WORK.mkdir(parents=True, exist_ok=True)

if not NO_BAKE:
    lm = bpy.data.images.new("CoachLM", LM_SIZE, LM_SIZE, float_buffer=True, alpha=False)
    for cs in ("Linear Rec.709", "Linear"):
        try:
            lm.colorspace_settings.name = cs
            break
        except TypeError:
            continue
    for slot in coach.material_slots:
        nt = slot.material.node_tree
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = lm
        n.name = "BAKE_TARGET"
        for other in nt.nodes:
            other.select = False
        n.select = True
        nt.nodes.active = n
    bpy.ops.object.select_all(action="DESELECT")
    coach.select_set(True)
    bpy.context.view_layer.objects.active = coach
    scene.render.bake.use_pass_direct = True
    scene.render.bake.use_pass_indirect = True
    scene.render.bake.use_pass_color = False
    scene.render.bake.margin = 8
    scene.render.bake.target = "IMAGE_TEXTURES"
    print("baking lightmap", LM_SIZE, "samples", SAMPLES, flush=True)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, margin=8, uv_layer="LM")
    lm.filepath_raw = str(WORK / "coach_lightmap.exr")
    lm.file_format = "OPEN_EXR"
    lm.save()
    for slot in coach.material_slots:  # remove bake nodes before export
        nt = slot.material.node_tree
        nt.nodes.remove(nt.nodes["BAKE_TARGET"])

if PREVIEW:  # quick path-traced still from the viewer's seat (glass hidden, sky visible through the windows)
    cam = bpy.data.cameras.new("Cam")
    cam.lens = 16
    cam_o = link(bpy.data.objects.new("Cam", cam))
    cam_o.location = (0.4, 1.0, 1.05)
    cam_o.rotation_euler = (math.radians(88), 0, math.radians(180))  # looking along -y at the far wall
    scene.camera = cam_o
    scene.render.resolution_x, scene.render.resolution_y = 1600, 900
    scene.cycles.samples = 96
    scene.cycles.use_denoising = True
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = -1.4
    scene.render.filepath = str(WORK / "preview.png")
    bpy.ops.render.render(write_still=True)
    print("preview written", flush=True)

glass_o.hide_render = False
lamps_o.hide_render = False
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "coach.blend"))

# export: coach (two UV sets), glass and lamps as separate nodes
bpy.ops.object.select_all(action="DESELECT")
for o in (coach, glass_o, lamps_o):
    o.select_set(True)
bpy.ops.export_scene.gltf(filepath=str(OUT / "coach.glb"), export_format="GLB", use_selection=True,
                          export_texcoords=True, export_normals=True, export_materials="EXPORT",
                          export_image_format="JPEG", export_jpeg_quality=88, export_yup=True,
                          export_apply=True)
tri = sum(len(p.vertices) - 2 for p in coach.data.polygons)
layout["coach_triangles"] = tri
(OUT / "coach.json").write_text(json.dumps(layout, indent=2))
print("done; coach triangles", tri, flush=True)
