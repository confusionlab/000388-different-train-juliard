"""Players for Unreal: <work>/blend/<person>_anim.blend (quartet3d_build.py export) -> FBX with the baked animation.

  blender --background --factory-startup --python tools/unreal/blender_export_players.py -- \
          [--work T:/dt-work/quartet3d/perf] [--out T:/unreal/src/players] [--person P] [--assets <quartet3d_assets.json>]
          [--web-instruments]

Per player it writes <out>/<person>.fbx (armature + body + instrument + bow, animation sampled on every frame at
30 fps: frame k = source frame k), the textures as they are packed in the .blend (<out>/tex/<person>_<part>_<slot>.<ext>)
and <out>/<person>.json (parts, materials, textures, frame count).

The .blend keeps the instrument and the bow as objects parented to the bones `instrument` and `bow`. Unreal's skeletal
mesh import wants skinned geometry, so they are skinned 100 % to those bones here (the result is identical). The web
build decimates the instruments; unless --web-instruments the full-resolution models listed in quartet3d_assets.json
are put in their place. Real strings (four wires, pegbox - nut - bridge -
tailpiece), a bow-hair ribbon and clear cornea domes over the painted eyes (from the look-dev <person>_eyes.json) are
added here. The clip exported is <person>_human when the .blend has it (--play for the un-humanised one; --clip <name> for
<person>_<name>, e.g. --clip procplay: the procedural engine's bake, tools/unreal/blender_procplay_keys.py).
The source files are only read.
"""
import json
import os
import sys
import time
from pathlib import Path

import bmesh
import bpy
import math
from mathutils import Vector

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
WORK = opt("--work", "T:/dt-work/quartet3d/perf")
OUT = Path(opt("--out", "T:/unreal/src/players"))
ASSETS = json.load(open(opt("--assets", str(REPO / "tools" / "train3d" / "quartet3d_assets.json"))))
EYES = opt("--eyes", "T:/dt-work/lookdev/tex")              # <person>_eyes.json of the look-dev masks (optional)
PEOPLE = [opt("--person")] if opt("--person") else [k for k in ASSETS if not k.startswith("_")]
(OUT / "tex").mkdir(parents=True, exist_ok=True)
T0 = time.time()


def log(*a):
    print(f"[players {time.time() - T0:6.1f}s]", *a, flush=True)


def image_of(socket):
    """Follow a node socket upstream to the first image texture."""
    seen = set()
    stack = [socket]
    while stack:
        s = stack.pop()
        for l in s.links:
            n = l.from_node
            if n in seen:
                continue
            seen.add(n)
            if n.type == "TEX_IMAGE" and n.image:
                return n.image
            stack.extend(n.inputs)
    return None


def write_image(img, stem):
    ext = {"JPEG": "jpg", "PNG": "png"}.get(img.file_format, "png")
    path = OUT / "tex" / f"{stem}.{ext}"
    if img.packed_file:                                    # the original bytes, no re-encoding
        path.write_bytes(img.packed_file.data)
    else:
        img.save(filepath=str(path))
    return path.name, list(img.size)


def dump_materials(o, person, part):
    mats = []
    for i, slot in enumerate(o.material_slots):
        m = slot.material
        entry = dict(name=m.name, slot=i, textures={})
        m.name = entry["slot_name"] = f"{person}_{part}_{i}"   # unique slot names in the skeletal mesh
        bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if m.use_nodes else None
        if bsdf:
            for key, inp in (("albedo", "Base Color"), ("normal", "Normal"), ("orm", "Roughness")):
                img = image_of(bsdf.inputs[inp])
                if img:
                    entry["textures"][key] = write_image(img, f"{person}_{part}{'' if i == 0 else i}_{key}")
            entry["base_color"] = list(bsdf.inputs["Base Color"].default_value)
            entry["roughness"] = bsdf.inputs["Roughness"].default_value
            entry["metallic"] = bsdf.inputs["Metallic"].default_value
        mats.append(entry)
    return mats


def import_glb(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def full_res(old, path, name):
    """The undecimated model from `path` in the place of `old` (same local space: both come from the same file)."""
    new = import_glb(path)
    meshes = [x for x in new if x.type == "MESH"]
    bpy.context.view_layer.update()
    inv = meshes[0].matrix_world.inverted()
    markers = {x.name.split(".")[0]: inv @ x.matrix_world.translation for x in new if x.type != "MESH"}   # in the model's space
    for x in new:
        if x.type != "MESH":
            bpy.data.objects.remove(x)
    if len(meshes) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for x in meshes:
            x.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
    o = meshes[0]
    bpy.context.view_layer.update()
    o.matrix_world = old.matrix_world.copy()
    bpy.data.objects.remove(old)
    o.name = name
    return o, markers


def simple_material(name, color, rough, metal):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m


def add_mesh(o, bm, mat):
    """Join the bmesh (in o's local space) into object o as a new material slot."""
    for f in bm.faces:
        f.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new("extra")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    x = bpy.data.objects.new("extra", me)
    bpy.context.scene.collection.objects.link(x)
    x.matrix_world = o.matrix_world.copy()
    bpy.ops.object.select_all(action="DESELECT")
    x.select_set(True)
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.join()


def tube(bm, pts, r, n=8):
    """Round wire through the points."""
    rings = []
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        ref = Vector((0, 0, 1)) if abs(d.z) < 0.9 else Vector((1, 0, 0))
        u = d.cross(ref).normalized()
        v = d.cross(u)
        rings.append([bm.verts.new(p + (u * math.cos(2 * math.pi * k / n) + v * math.sin(2 * math.pi * k / n)) * r) for k in range(n)])
    for a, b in zip(rings, rings[1:]):
        for k in range(n):
            bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])


STRINGS = {   # widths of the string band at nut / bridge / tailpiece, tail length and drop, bridge arc, radii (bass .. treble), metres
    "violin": (0.0165, 0.0335, 0.020, 0.055, 0.010, 0.0030, (0.00062, 0.00052, 0.00044, 0.00038)),
    "viola": (0.0175, 0.0370, 0.022, 0.062, 0.012, 0.0035, (0.00072, 0.00060, 0.00050, 0.00042)),
    "cello": (0.0220, 0.0460, 0.030, 0.115, 0.022, 0.0070, (0.00130, 0.00105, 0.00085, 0.00065)),
}


def add_strings(o, mk, kind):
    """Four real strings (nut - bridge - tailpiece) over the Meshy model's fused, painted ones."""
    if not all(k in mk for k in ("nut", "bridge_top", "body_center")):
        log("no string markers on", o.name)
        return
    wn, wb, wt, lt, dt, arc, radii = STRINGS[kind]
    nut, br = mk["nut"], mk["bridge_top"]
    a = (nut - br).normalized()                              # towards the scroll
    n = br - mk["body_center"]
    n = (n - a * n.dot(a)).normalized()                      # out of the top plate
    x = a.cross(n).normalized()
    if x.x < 0:
        x = -x                                               # +x = treble side
    bm = bmesh.new()
    for i, r in enumerate(radii):
        t = i / 3.0 - 0.5
        lift = r + 0.0006
        p_nut = nut + x * (t * wn) + n * lift
        p_peg = p_nut + a * 0.012 - n * 0.004                # over the nut into the pegbox
        p_br = br + x * (t * wb) + n * (lift - arc * (2 * t) ** 2)
        p_tail = br - a * lt + x * (t * wt) - n * dt
        tube(bm, [p_peg, p_nut, p_br, p_tail], r)
    add_mesh(o, bm, simple_material("strings_steel", (0.72, 0.72, 0.70), 0.28, 1.0))


def add_bow_hair(o, mk, kind):
    """A flat ribbon of hair between the frog and the tip."""
    if not all(k in mk for k in ("hair_frog", "hair_tip", "tip")):
        log("no hair markers on", o.name)
        return
    f, t = mk["hair_frog"], mk["hair_tip"]
    a = (t - f).normalized()
    stick = mk["tip"].normalized()                           # the stick runs from the origin to the tip
    mid = (f + t) / 2
    n = mid - stick * mid.dot(stick)
    n = (n - a * n.dot(a)).normalized()                      # away from the stick
    x = a.cross(n).normalized()
    w = 0.011 if kind == "cello" else 0.009
    bm = bmesh.new()
    vs = []
    for p in (f, t):
        for sx, sn in ((-1, 0.0003), (1, 0.0003), (1, 0.0012), (-1, 0.0012)):
            vs.append(bm.verts.new(p + x * (sx * w / 2) + n * sn))
    for k in range(4):
        bm.faces.new((vs[k], vs[(k + 1) % 4], vs[4 + (k + 1) % 4], vs[4 + k]))
    bm.faces.new(vs[:4][::-1])
    bm.faces.new(vs[4:])
    for fc in bm.faces:
        fc.smooth = False
    add_mesh(o, bm, simple_material("bow_hair", (0.86, 0.83, 0.74), 0.75, 0.0))


def make_corneas(person, arm):
    """Clear domes over the painted eyes (catchlights), from the look-dev eye data, skinned to the head."""
    f = os.path.join(EYES, f"{person}_eyes.json")
    if not os.path.exists(f):
        log("no eye data for", person)
        return None
    bm = bmesh.new()
    for e in json.load(open(f))["eyes"]:
        g2b = lambda v: Vector((v[0], -v[2], v[1]))          # glTF (y up) -> Blender (z up); rest space of the armature
        c, iris = g2b(e["centre"]), g2b(e["iris"])
        d = (iris - c).normalized()
        ref = Vector((0, 0, 1))
        u = d.cross(ref).normalized()
        v = d.cross(u)
        R = e["radius"] + 0.0007
        rings, N, M = [], 16, 6
        for j in range(M + 1):
            th = math.radians(38.0) * j / M
            if j == 0:
                rings.append([bm.verts.new(c + d * R)])
            else:
                rings.append([bm.verts.new(c + (d * math.cos(th) + (u * math.cos(2 * math.pi * k / N) + v * math.sin(2 * math.pi * k / N)) * math.sin(th)) * R)
                              for k in range(N)])
        for k in range(N):
            bm.faces.new((rings[0][0], rings[1][k], rings[1][(k + 1) % N]))
        for a, b in zip(rings[1:], rings[2:]):
            for k in range(N):
                bm.faces.new((a[k], b[k], b[(k + 1) % N], a[(k + 1) % N]))
    for fc in bm.faces:
        fc.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(f"{person}_eyes")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(simple_material("cornea", (1, 1, 1), 0.03, 0.0))
    o = bpy.data.objects.new(f"{person}_eyes", me)
    bpy.context.scene.collection.objects.link(o)
    o.matrix_world = arm.matrix_world.copy()
    head = next(b.name for b in arm.data.bones if b.name.endswith("Head"))
    vg = o.vertex_groups.new(name=head)
    vg.add(list(range(len(me.vertices))), 1.0, "REPLACE")
    mod = o.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    o.parent = arm
    o.matrix_parent_inverse = arm.matrix_world.inverted()
    return o


def export(person):
    src = f"{WORK}/blend/{person}_anim.blend"
    bpy.ops.wm.open_mainfile(filepath=src)
    sc = bpy.context.scene
    arm = bpy.data.objects[person]
    human = bpy.data.actions.get(f"{person}_human")         # the baked humanised clip (the web adds it live to <person>_play)
    clip = opt("--clip")                                    # e.g. procplay: <person>_procplay (blender_procplay_keys.py)
    if clip:
        act = bpy.data.actions[f"{person}_{clip}"]
        arm.animation_data.action = act
        if hasattr(arm.animation_data, "action_slot") and act.slots:
            arm.animation_data.action_slot = act.slots[0]
    elif human and "--play" not in own:
        arm.animation_data.action = human
    for tr in arm.animation_data.nla_tracks:
        tr.mute = True
    act = arm.animation_data.action
    f0, f1 = int(act.frame_range[0]), int(act.frame_range[1])
    sc.frame_start, sc.frame_end = f0, f1
    sc.render.fps, sc.render.fps_base = 30, 1.0
    info = dict(person=person, source=src, frames=f1 - f0 + 1, fps=30, action=act.name, parts={}, bones=len(arm.data.bones))
    arm.data.pose_position = "REST"                         # bone parenting == skinning in the rest pose
    bpy.context.view_layer.update()
    body = bpy.data.objects[f"{person}_body"]
    parts = {"body": body}
    for bone in ("instrument", "bow"):
        o = bpy.data.objects[f"{person}_{bone}"]
        W = o.matrix_world.copy()
        if "--web-instruments" not in own:
            o, mk = full_res(o, ASSETS[person][bone], f"{person}_{bone}")
            kind = next(k for k in ("cello", "viola", "violin") if k in os.path.basename(ASSETS[person][bone]))
            if "--no-strings" not in own:
                (add_strings if bone == "instrument" else add_bow_hair)(o, mk, kind)
        else:
            o.parent = None
            o.matrix_world = W
        o.parent = None
        o.matrix_world = W
        bpy.context.view_layer.update()
        o.vertex_groups.clear()
        vg = o.vertex_groups.new(name=bone)
        vg.add(list(range(len(o.data.vertices))), 1.0, "REPLACE")
        mod = o.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        o.parent = arm
        o.matrix_parent_inverse = arm.matrix_world.inverted()
        parts[bone] = o
    eyes = make_corneas(person, arm)
    if eyes:
        parts["eyes"] = eyes
    arm.data.pose_position = "POSE"
    bpy.context.view_layer.update()
    for part, o in parts.items():
        o.data.calc_loop_triangles()
        info["parts"][part] = dict(object=o.name, triangles=len(o.data.loop_triangles), materials=dump_materials(o, person, part))
    for o in list(bpy.data.objects):                        # nothing else goes into the file
        if o is not arm and o not in parts.values():
            bpy.data.objects.remove(o)
    bpy.ops.object.select_all(action="DESELECT")
    for o in (arm, *parts.values()):
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.export_scene.fbx(
        filepath=str(OUT / f"{person}.fbx"), use_selection=True, object_types={"ARMATURE", "MESH"},
        apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE", use_mesh_modifiers=False,
        use_tspace=False, add_leaf_bones=False, use_armature_deform_only=False, armature_nodetype="NULL",
        bake_anim=True, bake_anim_use_all_bones=True, bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False,
        bake_anim_force_startend_keying=True, bake_anim_step=1.0, bake_anim_simplify_factor=0.0,
        axis_forward="-Z", axis_up="Y", embed_textures=False, path_mode="AUTO", use_custom_props=False)
    json.dump(info, open(OUT / f"{person}.json", "w"), indent=1)
    log(person, info["frames"], "frames;", {k: v["triangles"] for k, v in info["parts"].items()},
        "%.1f MB" % (os.path.getsize(OUT / f"{person}.fbx") / 1e6))


for p in PEOPLE:
    export(p)
# where the players sit (the solve that made this animation): seat = [x, z] of the floor point under the pelvis, web coach frame
meta = json.load(open(f"{WORK}/solve/quartet.json"))
json.dump(dict(work=WORK, frames=meta["frames"], scale=meta.get("scale", 1.0),
               players={k: dict(seat=v["seat"]) for k, v in meta["players"].items()}), open(OUT / "placement.json", "w"), indent=1)
log("done")
