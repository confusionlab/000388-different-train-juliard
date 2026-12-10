"""fingering-studio: export the meshes the studio viewport draws, once per character / instrument (Blender, headless).

  blender -b -P tools/musician/studio/bl_export_assets.py -- [--chars cellist,violin_right,violin_left,viola_right]
          [--kinds cello,violin,viola] [--out T:/unreal/musician/studio/assets] [--head-verts 30000]

Everything is written in the ENGINE's frames, so the browser needs no axis conversion and the bake's pose drops straight on:
  body_<character>.json/.bin   MetaHuman body (+ face LOD0, decimated) in the rig frame (tools/musician/rigs/<character>.json:
                               FBX armature space in metres, +x the character's left, -y forward, +z up), skinned to the rig's
                               bone indices (4 weights per vertex; face joints that are not in the body rig go to their nearest
                               ancestor that is, i.e. head / neck)
  instrument_<kind>.json/.bin  the built instrument (with its real strings) in the instrument frame IF (metres)
  bow_<kind>.json/.bin         the built bow in the bow frame BF (metres)
Checks printed (and stored in the .json): rig bone rest positions vs the FBX armature (must be 0), string ends vs the spec's
nut / bridge points, hair ends vs the bow spec.

Binary layout per mesh part (little endian, offsets in the .json): positions f32 x3, normals f32 x3, [skin: bone u16 x4, weight f32 x4],
indices u32 x3.
"""
import json, os, sys, math
import bpy, bmesh
import numpy as np

own = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def opt(name, default=None):
    return own[own.index(name) + 1] if name in own else default
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
OUT = opt("--out", "T:/unreal/musician/studio/assets")
CHARS = [c for c in opt("--chars", "cellist,violin_right,violin_left,viola_right").split(",") if c]
KINDS = [k for k in opt("--kinds", "cello,violin,viola").split(",") if k]
HEAD_VERTS = int(opt("--head-verts", "30000"))
os.makedirs(OUT, exist_ok=True)
U = 0.01


def write_pack(name, parts, meta):
    """parts: [{name, color, P (n,3), N (n,3), I (m,3), [B (n,4) W (n,4)]}] -> name.json + name.bin"""
    blobs, off, out_parts = [], 0, []
    for p in parts:
        rec = {"name": p["name"], "color": p["color"], "verts": int(len(p["P"])), "tris": int(len(p["I"]))}
        for key, arr, dt in (("P", p["P"], np.float32), ("N", p["N"], np.float32), ("B", p.get("B"), np.uint16), ("W", p.get("W"), np.float32), ("I", p["I"], np.uint32)):
            if arr is None:
                continue
            b = np.ascontiguousarray(arr, dtype=dt).tobytes()
            rec[key] = [off, len(b)]
            blobs.append(b); off += len(b)
            pad = (-off) % 4
            if pad:
                blobs.append(b"\0" * pad); off += pad
        out_parts.append(rec)
    with open(os.path.join(OUT, name + ".bin"), "wb") as f:
        for b in blobs:
            f.write(b)
    meta = dict(meta, parts=out_parts, bin=name + ".bin", bytes=off)
    with open(os.path.join(OUT, name + ".json"), "w") as f:
        json.dump(meta, f, indent=1)
    print(f"[studio-assets] {name}: {sum(p['verts'] for p in out_parts)} verts, {sum(p['tris'] for p in out_parts)} tris, {off / 1e6:.1f} MB")


def tri_mesh(o, M, with_mat=False):
    """evaluated triangulated mesh of object o, positions through 4x4 M (numpy) -> P, N (vertex normals), I"""
    dg = bpy.context.evaluated_depsgraph_get()
    me = o.evaluated_get(dg).to_mesh()
    bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.triangulate(bm, faces=bm.faces[:]); bm.to_mesh(me); bm.free()
    n = len(me.vertices)
    co = np.empty(n * 3, np.float64); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    nm = np.empty(n * 3, np.float64); me.vertices.foreach_get("normal", nm); nm = nm.reshape(-1, 3)
    I = np.empty(len(me.polygons) * 3, np.int64); me.polygons.foreach_get("vertices", I); I = I.reshape(-1, 3)
    MI = np.empty(len(me.polygons), np.int64); me.polygons.foreach_get("material_index", MI)
    P = co @ M[:3, :3].T + M[:3, 3]
    Nn = nm @ np.linalg.inv(M[:3, :3]).T
    Nn /= np.linalg.norm(Nn, axis=1, keepdims=True) + 1e-12
    o.evaluated_get(dg).to_mesh_clear()
    return (P, Nn, I, MI) if with_mat else (P, Nn, I)


def cluster(P, Nn, I, B, W, voxel):
    """vertex clustering: one vertex per voxel (the first one's skin), triangles remapped, degenerate ones dropped"""
    key = np.floor(P / voxel).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    cnt = np.bincount(inv).astype(float)[:, None]
    P2 = np.zeros((len(first), 3)); np.add.at(P2, inv, P); P2 /= cnt
    N2 = np.zeros((len(first), 3)); np.add.at(N2, inv, Nn); N2 /= np.linalg.norm(N2, axis=1, keepdims=True) + 1e-12
    I2 = inv[I]
    ok = (I2[:, 0] != I2[:, 1]) & (I2[:, 1] != I2[:, 2]) & (I2[:, 0] != I2[:, 2])
    return P2, N2, I2[ok], B[first], W[first]


COLORS = [("string", [0.86, 0.80, 0.62]), ("silk", [0.55, 0.25, 0.35]), ("ebony", [0.07, 0.06, 0.06]), ("bowhair", [0.93, 0.91, 0.84]),
          ("maple", [0.85, 0.70, 0.50]), ("metal", [0.62, 0.62, 0.64]), ("brass", [0.75, 0.62, 0.30]), ("tailgut", [0.2, 0.2, 0.2]),
          ("pegbox", [0.30, 0.15, 0.06]), ("stick", [0.30, 0.12, 0.05]), ("pearl", [0.9, 0.9, 0.88]), ("leather", [0.25, 0.18, 0.12]),
          ("tipplate", [0.92, 0.92, 0.9]), ("rubber", [0.1, 0.1, 0.1]), ("point", [0.6, 0.6, 0.6]), ("body", [0.55, 0.26, 0.09])]
def color_of(mname):
    n = (mname or "").lower()
    return next((c for k, c in COLORS if k in n), [0.6, 0.6, 0.6])


def mat_color(o, default=(0.6, 0.6, 0.6)):
    for slot in o.material_slots:
        m = slot.material
        if not m:
            continue
        if m.use_nodes:
            for nd in m.node_tree.nodes:
                if nd.type == "BSDF_PRINCIPLED":
                    c = nd.inputs["Base Color"].default_value
                    return [round(c[0], 3), round(c[1], 3), round(c[2], 3)]
        c = m.diffuse_color
        return [round(c[0], 3), round(c[1], 3), round(c[2], 3)]
    return list(default)


def colmajor(m16):
    return np.array([[m16[c * 4 + r] for c in range(4)] for r in range(4)], float)


# ------------------------------------------------------------------------------------------------ characters
def export_char(char):
    rig = json.load(open(os.path.join(REPO, "tools/musician/rigs", f"{char}.json")))
    RI = {b["name"]: i for i, b in enumerate(rig["bones"])}
    parent = {b["name"]: b["parent"] for b in rig["bones"]}
    fbx = rig["fbx"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=False, ignore_leaf_bones=False)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    body = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    # check: the rig file's rest positions = this armature's
    err = max(float(np.linalg.norm(np.array(b.matrix_local)[:3, 3] * U - np.array(rig["bones"][RI[b.name]]["p"]))) for b in arm.data.bones if b.name in RI)
    Aw_inv = np.linalg.inv(np.array(arm.matrix_world))
    parts = []

    def skinned(o, arm_obj, kind):
        M = Aw_inv @ np.array(o.matrix_world)            # mesh -> body armature space (same FBX root transform as the rig extract)
        M = np.diag([U, U, U, 1.0]) @ M
        # the head FBX has its own armature at the same root transform as the body's; mesh -> its armature -> (equal) body armature
        if arm_obj is not arm:
            M = np.diag([U, U, U, 1.0]) @ np.linalg.inv(np.array(arm_obj.matrix_world)) @ np.array(o.matrix_world)
        mods = [m for m in o.modifiers if m.type == "ARMATURE"]
        for m in mods:
            m.show_viewport = False                      # rest shape, not a posed evaluation
        P, Nn, I = tri_mesh(o, M)
        vg = {g.index: g.name for g in o.vertex_groups}
        def to_rig(name):
            while name and name not in RI:
                name = hparent.get(name)
            return RI.get(name, RI["head"])
        B = np.zeros((len(P), 4), np.uint16); W = np.zeros((len(P), 4), np.float32)
        for i, v in enumerate(o.data.vertices):
            acc = {}
            for g in v.groups:
                if g.weight <= 1e-4 or g.group not in vg:
                    continue
                r = to_rig(vg[g.group])
                acc[r] = acc.get(r, 0.0) + g.weight
            w = sorted(acc.items(), key=lambda kv: -kv[1])[:4]
            s = sum(x for _, x in w) or 1.0
            if not w:
                w, s = [(RI["head"] if kind == "head" else RI["pelvis"], 1.0)], 1.0
            for j, (bi, x) in enumerate(w):
                B[i, j] = bi; W[i, j] = x / s
        return P, Nn, I, B, W

    hparent = dict(parent)
    P, Nn, I, B, W = skinned(body, arm, "body")
    parts.append({"name": "body", "color": [0.80, 0.62, 0.53], "P": P, "N": Nn, "I": I, "B": B, "W": W})
    head_info = None
    head = fbx.replace("_mh_body.fbx", "_mh_head.fbx")
    if os.path.exists(head):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=head, automatic_bone_orientation=False, ignore_leaf_bones=False)
        new = [o for o in bpy.data.objects if o not in before]
        harm = next(o for o in new if o.type == "ARMATURE")
        for b in harm.data.bones:
            if b.name not in hparent:
                hparent[b.name] = b.parent.name if b.parent else None
        meshes = [o for o in new if o.type == "MESH"]
        print("[studio-assets] head meshes:", [(o.name, len(o.data.vertices)) for o in meshes])
        lod0 = [o for o in meshes if "lod0" in o.name.lower()] or meshes
        face = next((o for o in lod0 if "head" in o.name.lower()), max(lod0, key=lambda o: len(o.data.vertices)))
        nv = len(face.data.vertices)
        if face.data.shape_keys:
            face.shape_key_clear()
        P, Nn, I, B, W = skinned(face, harm, "head")
        vox = 0.0015
        while len(P) > HEAD_VERTS and vox < 0.01:
            P2, N2, I2, B2, W2 = cluster(P, Nn, I, B, W, vox)
            if len(P2) <= HEAD_VERTS:
                break
            vox *= 1.3
        P, Nn, I, B, W = P2, N2, I2, B2, W2
        parts.append({"name": "face", "color": [0.80, 0.62, 0.53], "P": P, "N": Nn, "I": I, "B": B, "W": W})
        for o in lod0:
            nm = o.name.lower()
            if o is not face and ("eye" in nm and "shell" not in nm and "lash" not in nm and "occlusion" not in nm and "edge" not in nm):
                P, Nn, I, B, W = skinned(o, harm, "head")
                parts.append({"name": "eyes", "color": [0.92, 0.92, 0.9], "P": P, "N": Nn, "I": I, "B": B, "W": W})
        head_info = {"fbx": head, "face": face.name, "verts_source": nv}
    write_pack(f"body_{char}", parts, {"character": char, "frame": rig["frame"], "fbx": fbx, "head": head_info, "bones": len(rig["bones"]),
                                      "check_rest_max_err_m": round(err, 7)})


# ------------------------------------------------------------------------------------------------ instruments / bows
def export_prop(kind, bow):
    spec = json.load(open(os.path.join(REPO, "tools/musician/instruments", f"{kind}{'_bow' if bow else ''}.json")))
    blend = f"T:/unreal/musician/instrument/{kind}{'_bow' if bow else ''}/{kind}{'_bow' if bow else ''}_built.blend"
    bpy.ops.wm.open_mainfile(filepath=blend)
    m2f = colmajor(spec["mesh_to_bf" if bow else "mesh_to_if"])     # mesh (blend world, m) -> IF / BF (m)
    parts = []
    for o in bpy.data.objects:
        if o.type != "MESH" or not o.visible_get() or len(o.data.polygons) == 0:
            continue
        P, Nn, I, MI = tri_mesh(o, m2f @ np.array(o.matrix_world), with_mat=True)
        for k, slot in enumerate(o.material_slots):
            sel = I[MI == k]
            if not len(sel):
                continue
            used = np.unique(sel); remap = np.full(len(P), -1, np.int64); remap[used] = np.arange(len(used))
            mname = slot.material.name if slot.material else f"{o.name}_{k}"
            parts.append({"name": mname, "color": color_of(mname), "P": P[used], "N": Nn[used], "I": remap[sel]})
    allP = np.concatenate([p["P"] for p in parts])
    check = {}
    if bow:
        # hair ends: the hair start is BF origin, the end at x = hair_length
        check["bbox_x"] = [float(allP[:, 0].min()), float(allP[:, 0].max())]
        check["hair_length"] = spec.get("hair_length")
    else:
        for s in spec["strings"]:
            sp = [p for p in parts if p["name"].lower() == f"m_string_{s['name'].lower()}"]
            if sp:
                Q = sp[0]["P"]
                dn = float(np.min(np.linalg.norm(Q - np.array(s["nut"]), axis=1)))
                db = float(np.min(np.linalg.norm(Q - np.array(s["bridge"]), axis=1)))
                check[s["name"]] = {"nut_mm": round(dn * 1000, 2), "bridge_mm": round(db * 1000, 2)}
    print(f"[studio-assets] {kind}{' bow' if bow else ''} check:", check)
    write_pack(f"{'bow' if bow else 'instrument'}_{kind}", parts, {"kind": kind, "frame": "BF (m)" if bow else "IF (m)", "blend": blend, "check": check})


for c in CHARS:
    export_char(c)
for k in KINDS:
    export_prop(k, False)
    export_prop(k, True)
print("[studio-assets] done")
