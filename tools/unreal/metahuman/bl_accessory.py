"""Accessories for the MetaHuman players (round 2): pearl necklace, drop earrings, padded headband, wristwatch. Each is modelled in the
reference pose of the ASSEMBLED mesh it rides on (body/<p>_built_face.fbx for the head pieces, body/<p>_built_body.fbx for the necklace /
watch), so in Unreal its transform relative to the bone is the inverse of that bone's reference transform (ue_acc.py measures it).

    blender -b --factory-startup -P bl_accessory.py -- <player> <item> [<item> ...] [--opt value ...]
items     necklace | earrings | headband | watch_l | watch_r
-> T:/unreal/metahuman/acc/<p>/<item>_ue.fbx + <item>.json {comp: Face|Body, socket: bone, materials: {slot: params}}, qa/<item>_*.png
Options (metres): --pearl 0.008 --length 0.40   (necklace: a strand dropped around the neck, PBD)
                  --band-w 0.016 --band-t 0.005 --lift-top 0.009 --lift-side 0.006 --band-tilt -12 --band-end 96 --band-back 0.085   (headband)
                  --watch-style gold|steel_leather --watch-back 0.028 (case centre this far up the forearm from the wrist joint)
Placement: rays from outside onto the skin surface (head skin = face material 0; body), the dominant skin bone under the piece (vertex
weights) is the attach socket, so the piece follows the skin it lies on."""
import bpy, bmesh, sys, os, json, math
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

a = sys.argv[sys.argv.index("--") + 1:]
P = a[0]
ITEMS = [x for x in a[1:] if not x.startswith("--") and (a.index(x) == 1 or not a[a.index(x) - 1].startswith("--"))]
def opt(n, d, cast=float): return cast(a[a.index(n) + 1]) if n in a else d
W = "T:/unreal/metahuman"
OUT = f"{W}/acc/{P}"
os.makedirs(f"{OUT}/qa", exist_ok=True)

MATS = {   # Unreal material params per slot (ue_acc.py): base colour linear, metallic, roughness, specular, clear coat
    "M_pearl": {"color": [0.80, 0.76, 0.68], "metallic": 0.0, "roughness": 0.22, "specular": 0.6, "clearcoat": 1.0, "clearcoat_roughness": 0.06,
                "sheen_tint": [0.95, 0.88, 0.92]},
    "M_gold": {"color": [1.0, 0.72, 0.36], "metallic": 1.0, "roughness": 0.22},
    "M_steel": {"color": [0.62, 0.62, 0.62], "metallic": 1.0, "roughness": 0.18},
    "M_headband": {"color": [0.012, 0.012, 0.013], "metallic": 0.0, "roughness": 0.55, "specular": 0.35, "fuzz": [0.10, 0.10, 0.11]},
    "M_dial_dark": {"color": [0.02, 0.025, 0.035], "metallic": 0.3, "roughness": 0.25},
    "M_dial_white": {"color": [0.75, 0.74, 0.70], "metallic": 0.0, "roughness": 0.35},
    "M_leather_brown": {"color": [0.09, 0.04, 0.018], "metallic": 0.0, "roughness": 0.5, "specular": 0.4},
    "M_glass": {"color": [0.02, 0.02, 0.02], "metallic": 0.0, "roughness": 0.03, "specular": 0.5, "clearcoat": 1.0, "clearcoat_roughness": 0.02},
}


def load(kind):
    """kind face | body | both (the body mesh stops at the neck seam: the face mesh carries the neck and the top of the chest)"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    Vs, Ts, wts, meshes = [], [], {}, []
    arm0 = None
    for k in (("face", "body") if kind == "both" else (kind,)):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=f"{W}/body/{P}_built_{k}.fbx", automatic_bone_orientation=False)
        new = [o for o in bpy.data.objects if o not in before]
        arm = next(o for o in new if o.type == "ARMATURE")
        if arm0 is None or k == "body":
            arm0 = arm
        me = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
        meshes.append(me)
        dg = bpy.context.evaluated_depsgraph_get()
        fe = me.evaluated_get(dg); fm = fe.to_mesh(); M = np.array(fe.matrix_world)
        V = np.array([v.co[:] for v in fm.vertices]) @ M[:3, :3].T + M[:3, 3]
        fm.calc_loop_triangles()
        mi = np.array([t.material_index for t in fm.loop_triangles]); T = np.array([t.vertices[:] for t in fm.loop_triangles])
        if k == "face":
            T = T[mi == 0]
        off = sum(len(x) for x in Vs)
        names = {g.index: g.name for g in me.vertex_groups}
        for v in me.data.vertices:
            for g in v.groups:
                if g.weight > 0.05:
                    wts.setdefault(names[g.group], {})[v.index + off] = g.weight
        Vs.append(V); Ts.append(T + off)
    V = np.vstack(Vs); T = np.vstack(Ts)
    tree = BVHTree.FromPolygons([Vector(p) for p in V], T.tolist())
    J = lambda n: np.array(arm0.matrix_world @ arm0.data.bones[n].head_local)
    Jt = lambda n: np.array(arm0.matrix_world @ arm0.data.bones[n].tail_local)
    return dict(arm=arm0, mesh=meshes[-1], meshes=meshes, V=V, T=T, tree=tree, wts=wts, J=J, Jt=Jt)


def dominant(G, pts, allow=None, r=0.015):
    V = G["V"]
    near = set()
    for p in pts:
        d = np.linalg.norm(V - p, axis=1)
        near.update(np.nonzero(d < r)[0].tolist())
    score = {}
    for b, w in G["wts"].items():
        if allow and b not in allow:
            continue
        s = sum(w.get(i, 0.0) for i in near)
        if s > 0:
            score[b] = s
    best = max(score, key=score.get)
    tot = sum(score.values())
    return best, {k: round(v / tot, 3) for k, v in sorted(score.items(), key=lambda kv: -kv[1])[:5]}


def cast_in(G, origin, target, maxd=0.5):
    d = Vector(target) - Vector(origin); L = d.length; d.normalize()
    h = G["tree"].ray_cast(Vector(origin), d, maxd)
    if h[0] is None:
        return None, None
    n = np.array(h[1][:])
    if np.dot(n, np.array(d[:])) > 0:
        n = -n
    return np.array(h[0][:]), n


def mat(name):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    c = MATS.get(name, {}).get("color", [0.5, 0.5, 0.5])
    m.diffuse_color = (*[min(1, x ** (1 / 2.2)) for x in c], 1)
    m.metallic = MATS.get(name, {}).get("metallic", 0); m.roughness = MATS.get(name, {}).get("roughness", 0.5)
    return m


def new_obj(name, bm, mats):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    for m in mats:
        me.materials.append(mat(m))
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    for p in me.polygons:
        p.use_smooth = True
    return ob


def sphere(bm, c, r, mat_index=0, seg=16, rings=10):
    res = bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=rings, radius=r, matrix=Matrix.Translation(Vector(c)))
    for f in {f for v in res["verts"] for f in v.link_faces}:
        f.material_index = mat_index
    return res


def tube(bm, path, radius, mat_index=0, closed=False, seg=8, normals=None, prof=None):
    """sweep a circle (or a profile function prof(k, theta) -> (dx_across, dy_normal)) along path"""
    path = [np.array(p) for p in path]; n = len(path)
    rings = []
    for k in range(n):
        t = (path[(k + 1) % n] - path[k - 1]) if closed else (path[min(k + 1, n - 1)] - path[max(k - 1, 0)])
        t = t / np.linalg.norm(t)
        up = normals[k] if normals is not None else (np.array([0, 0, 1.0]) if abs(t[2]) < 0.9 else np.array([1.0, 0, 0]))
        u = up - np.dot(up, t) * t; u /= np.linalg.norm(u); s = np.cross(t, u)
        ring = []
        for j in range(seg):
            th = 2 * math.pi * j / seg
            dx, dy = prof(k, th) if prof else (radius * math.cos(th), radius * math.sin(th))
            ring.append(bm.verts.new(Vector(path[k] + s * dx + u * dy)))
        rings.append(ring)
    for k in range(n if closed else n - 1):
        r0, r1 = rings[k], rings[(k + 1) % n]
        for j in range(seg):
            f = bm.faces.new((r0[j], r0[(j + 1) % seg], r1[(j + 1) % seg], r1[j])); f.material_index = mat_index
    if not closed:
        for r in (rings[0], rings[-1][::-1]):
            f = bm.faces.new(r[::-1]); f.material_index = mat_index
    return rings


def export(objs, item, info):
    for o in list(bpy.data.objects):
        o.select_set(o in objs)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active; ob.name = item
    out = f"{OUT}/{item}_ue.fbx"
    bpy.ops.export_scene.fbx(filepath=out, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_UNITS",
                             mesh_smooth_type="FACE", add_leaf_bones=False, bake_space_transform=False)
    info.update({"item": item, "fbx": out, "verts": len(ob.data.vertices), "materials": {m.name: MATS.get(m.name, {}) for m in ob.data.materials}})
    json.dump(info, open(f"{OUT}/{item}.json", "w"), indent=1)
    print("ACC", item, out, "verts", info["verts"], "socket", info["comp"], info["socket"], info.get("weights"))
    return ob


def qa(ob, G, item, views):
    """workbench renders of the piece on the skin mesh"""
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"; sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "MATERIAL"
    sc.render.resolution_x = sc.render.resolution_y = 700
    for m in G["meshes"]:
        m.hide_render = False
    c = np.array(ob.matrix_world @ Vector(np.array([v.co[:] for v in ob.data.vertices]).mean(0)))
    size = max(np.ptp(np.array([v.co[:] for v in ob.data.vertices]), axis=0))
    print("QA", item, "centre", c.round(3), "size", round(float(size), 3), "objs", [(o.name, o.hide_render, o.type) for o in bpy.data.objects])
    for name, d in views.items():
        cam = bpy.data.cameras.new("c"); cam.type = "ORTHO"; cam.ortho_scale = size * 1.6
        co = bpy.data.objects.new("cam", cam); sc.collection.objects.link(co); sc.camera = co
        co.location = Vector(c + np.array(d) * 1.0)
        co.rotation_euler = (Vector(c) - co.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = f"{OUT}/qa/{item}_{name}.png"
        bpy.ops.render.render(write_still=True)


# ---------------------------------------------------------------- items
def necklace():
    G = load("both")
    J = G["J"]
    PR = opt("--pearl", 0.008) / 2
    neck, sp5 = J("neck_01"), J("spine_05")
    cx = neck[0]
    # a closed strand of the given length, dropped around the neck: position-based dynamics (gravity, fixed bead spacing, collision
    # with the skin) until it rests on the neck base / trapezius / collarbones like the real one
    L = opt("--length", 0.40)
    NB = 90
    seg0 = L / NB
    zc = neck[2] + 0.018
    c0 = np.array([cx, neck[1] - 0.02, zc])
    R0 = L / (2 * math.pi)
    pts = np.array([c0 + R0 * np.array([math.sin(2 * math.pi * k / NB), -math.cos(2 * math.pi * k / NB), 0]) for k in range(NB)])
    prev = pts.copy()
    g = np.array([0, 0, -9.81]); dt = 1 / 240.0
    tree = G["tree"]
    for step in range(1500):
        vel = (pts - prev) * 0.96
        prev = pts.copy()
        pts = pts + vel + g * dt * dt
        for it in range(6):
            nxt = np.roll(pts, -1, 0); dv = nxt - pts; dl = np.linalg.norm(dv, axis=1)[:, None]
            corr = dv * (1 - seg0 / np.maximum(dl, 1e-9)) * 0.5
            pts = pts + corr; pts = pts - np.roll(corr, 1, 0)
            for i in range(NB):
                q, nn, idx, dd = tree.find_nearest(Vector(pts[i]))
                if q is None:
                    continue
                q = np.array(q[:]); nn = np.array(nn[:]); off = np.dot(pts[i] - q, nn)
                if off < PR:
                    pts[i] = pts[i] + nn * (PR - off)
    nors = []
    for i in range(NB):
        q, nn, idx, dd = tree.find_nearest(Vector(pts[i])); nors.append(np.array(nn[:]))
    nors = np.array(nors)
    pts = pts - nors * PR                                 # surface points (the pearls go back one radius out below)
    o = pts.mean(0)
    lowf = pts[np.argmin(pts[:, 2])]; back = pts[np.argmax(pts[:, 2])]
    # pearls at equal arc length, centre one radius (+0.6 mm) off the surface
    seg = np.linalg.norm(np.roll(pts, -1, 0) - pts, axis=1); L = seg.sum()
    npearl = int(L / (2 * PR * 1.04))
    s = np.concatenate([[0], np.cumsum(seg)])
    bm = bmesh.new(); centres = []
    P2 = np.vstack([pts, pts[:1]]); N2 = np.vstack([nors, nors[:1]])
    for k in range(npearl):
        x = (k + 0.5) * L / npearl
        i = min(np.searchsorted(s, x) - 1, len(pts) - 1); f = (x - s[i]) / max(seg[i], 1e-9)
        c = P2[i] * (1 - f) + P2[i + 1] * f; n = N2[i] * (1 - f) + N2[i + 1] * f; n /= np.linalg.norm(n)
        c = c + n * (PR + 0.0004)
        centres.append(c); sphere(bm, c, PR * (0.96 + 0.08 * ((k * 7919) % 13) / 13), 0, 14, 9)
    ob = new_obj("necklace", bm, ["M_pearl"])
    centres = np.array(centres)
    sock, w = dominant(G, pts, allow=("spine_05", "neck_01", "neck_02", "clavicle_l", "clavicle_r", "spine_04"))
    info = {"comp": "Body", "socket": sock, "weights": w, "pearls": npearl, "length_m": round(float(L), 3), "pearl_d": 2 * PR,
            "front_low": lowf.tolist(), "back": back.tolist()}
    ob = export([ob], "necklace", info)
    qa(ob, G, "necklace", {"front": (0, -1, 0.15), "side": (1, 0, 0.1)})


def earrings():
    G = load("face")
    J = G["J"]; V = G["V"]
    bm = bmesh.new(); info = {"comp": "Face", "socket": "head"}
    for side in ("L", "R"):
        e4, e1 = J(f"FACIAL_{side}_Ear4"), J(f"FACIAL_{side}_Ear1")
        s = 1 if side == "L" else -1
        # lobe = the lowest skin vertex of the outer ear near Ear4
        d = np.linalg.norm(V - e4, axis=1)
        cand = np.nonzero((d < 0.025) & (s * (V[:, 0] - e1[0]) > -0.004))[0]
        lobe = V[cand[np.argmin(V[cand, 2])]]
        # piercing: 4 mm above the lobe's lowest point, on its outer face
        pc = lobe + np.array([0, -0.001, 0.004])
        q, n = cast_in(G, pc + np.array([s * 0.05, 0, 0]), pc)
        pin = q if q is not None else pc
        # small gold hook through the lobe + 7 mm pearl drop hanging 9 mm below
        hook = [pin + np.array([s * 0.0012, 0, 0]) + np.array([0, 0.002 * math.sin(t), -0.003 * (1 - math.cos(t))]) for t in np.linspace(0, math.pi, 8)]
        tube(bm, [pin + np.array([s * 0.001, 0, 0]), pin + np.array([s * 0.0015, 0, -0.004]), pin + np.array([s * 0.0018, 0, -0.0075])], 0.0005, 1, seg=6)
        sphere(bm, pin + np.array([s * 0.0015, 0, 0.0004]), 0.0013, 1, 10, 6)          # the stud head on the lobe
        sphere(bm, pin + np.array([s * 0.0020, 0, -0.0075 - 0.0035]), 0.0035, 0, 14, 9)
        info[f"lobe_{side}"] = lobe.tolist(); info[f"pin_{side}"] = pin.tolist()
    ob = new_obj("earrings", bm, ["M_pearl", "M_gold"])
    ob = export([ob], "earrings", info)
    qa(ob, G, "earrings", {"side_l": (1, 0, 0), "front": (0, -1, 0)})


def headband():
    G = load("face")
    J = G["J"]
    eL, eR = J("FACIAL_L_Eye"), J("FACIAL_R_Eye")
    cx = (eL[0] + eR[0]) / 2
    o = np.array([cx, (eL[1] + eR[1]) / 2 + opt("--band-back", 0.085), (eL[2] + eR[2]) / 2 - 0.012])   # plane origin behind the eyes
    tilt = math.radians(opt("--band-tilt", -12.0))
    up = np.array([0, math.sin(tilt), math.cos(tilt)])                     # tilted back (+y = back of the head)
    ex = np.array([1.0, 0, 0]); nplane = np.cross(ex, up)
    W_, T_, LT, LS, END = opt("--band-w", 0.016), opt("--band-t", 0.005), opt("--lift-top", 0.009), opt("--lift-side", 0.006), opt("--band-end", 96.0)
    path, nors, lifts = [], [], []
    for ph in np.linspace(-END, END, 81):
        r = math.radians(ph)
        d = up * math.cos(r) + ex * math.sin(r)
        p, n = cast_in(G, o + d * 0.3, o)
        if p is None:
            continue
        f = abs(ph) / END
        lift = LT * (1 - f) + LS * f
        path.append(p + d * lift); nors.append(d); lifts.append(lift)
    path = np.array(path); nors = np.array(nors)
    for it in range(6):
        path[1:-1] = 0.5 * path[1:-1] + 0.25 * (path[:-2] + path[2:])
    n = len(path)
    def prof(k, th):
        f = abs(2 * k / (n - 1) - 1)                    # 0 middle, 1 ends
        taper = 1 - 0.45 * f ** 3
        w = W_ * taper / 2; t = T_ * (1 - 0.55 * f ** 2)
        # pillow cross-section: flat underside, rounded top
        x = w * math.cos(th); sn = math.sin(th)
        y = t / 2 + t / 2 * (sn if sn >= 0 else -abs(sn) ** 0.35)      # flatter underside
        return x, y
    bm = bmesh.new()
    tube(bm, path, 0, 0, closed=False, seg=20, normals=list(nors), prof=prof)
    ob = new_obj("headband", bm, ["M_headband"])
    info = {"comp": "Face", "socket": "head", "tilt_deg": math.degrees(tilt), "lift_top": LT, "lift_side": LS, "width": W_, "thickness": T_,
            "ends": [path[0].tolist(), path[-1].tolist()]}
    ob = export([ob], "headband", info)
    qa(ob, G, "headband", {"side_l": (1, 0, 0), "front": (0, -1, 0.2), "top": (0, 0.3, 1)})


def watch(side="l"):
    G = load("body")
    J = G["J"]
    s = 1 if side == "l" else -1
    style = opt("--watch-style", "gold", str)
    wrist, elbow = J(f"hand_{side}"), J(f"lowerarm_{side}")
    d = wrist - elbow; d /= np.linalg.norm(d)
    rad = J(f"index_metacarpal_{side}") - J(f"pinky_metacarpal_{side}"); rad -= np.dot(rad, d) * d; rad /= np.linalg.norm(rad)
    dors = np.cross(rad, d) if side == "l" else np.cross(d, rad); dors /= np.linalg.norm(dors)
    c = wrist - d * opt("--watch-back", 0.028)
    # wrist cross-section: rays in the plane perpendicular to the forearm
    ring, nr = [], []
    for k in range(48):
        th = 2 * math.pi * k / 48
        v = dors * math.cos(th) + rad * math.sin(th)
        p, n = cast_in(G, c + v * 0.12, c)
        ring.append(p); nr.append(v)
    ring = np.array(ring); nr = np.array(nr)
    rr = np.linalg.norm(ring - c, axis=1)
    gap = 0.0015
    strap = c + nr * (rr + gap)[:, None]
    for it in range(4):
        strap = 0.5 * strap + 0.25 * (np.roll(strap, 1, 0) + np.roll(strap, -1, 0))
    bm = bmesh.new()
    sw = 0.018 if style == "steel_leather" else 0.019
    st = 0.0035 if style == "gold" else 0.0025
    def prof(k, th):
        return (sw / 2 * max(-1, min(1, 1.25 * math.cos(th))), st / 2 * max(-1, min(1, 1.25 * math.sin(th))) + st / 2)
    strap_mat = 1 if style == "gold" else 3          # gold bracelet | leather
    tube(bm, list(strap), 0, strap_mat, closed=True, seg=12, normals=list(nr), prof=prof)
    # case on the dorsal side: cylinder r 19 mm (gold) / 20 mm, 9 mm high, glass + dial on top
    top = c + dors * (rr[0] + gap + st)
    R = 0.0185 if style == "gold" else 0.0195
    H = 0.008
    def disc(center, normal, r, h, mi, segs=40, ref=None):
        t1 = np.cross(normal, d if ref is None else ref); t1 /= np.linalg.norm(t1); t2 = np.cross(normal, t1)
        bot = [bm.verts.new(Vector(center + r * (t1 * math.cos(2 * math.pi * j / segs) + t2 * math.sin(2 * math.pi * j / segs)))) for j in range(segs)]
        tp = [bm.verts.new(Vector(center + normal * h + r * 0.97 * (t1 * math.cos(2 * math.pi * j / segs) + t2 * math.sin(2 * math.pi * j / segs)))) for j in range(segs)]
        for j in range(segs):
            f = bm.faces.new((bot[j], bot[(j + 1) % segs], tp[(j + 1) % segs], tp[j])); f.material_index = mi
        f = bm.faces.new(tp); f.material_index = mi
        f = bm.faces.new(bot[::-1]); f.material_index = mi
    case_mat = 1 if style == "gold" else 2
    disc(top - dors * 0.002, dors, R, H, case_mat)                                   # case
    disc(top + dors * (H - 0.0021), dors, R * 0.86, 0.0006, 4 if style == "gold" else 5)   # dial (proud of the bezel top by a hair)
    disc(top + dors * (H - 0.0013), dors, R * 0.84, 0.0007, 6)                       # glass
    # crown at 3 o'clock (towards the hand)
    disc(top + dors * 0.003 + d * (R - 0.0005), d, 0.0022, 0.0025, case_mat, 12, ref=dors)
    ob = new_obj(f"watch_{side}", bm, ["M_strap_unused", "M_gold", "M_steel", "M_leather_brown", "M_dial_dark", "M_dial_white", "M_glass"])
    # drop unused slots
    used = sorted({p.material_index for p in ob.data.polygons})
    names = [ob.data.materials[i].name for i in used]
    remap = {i: k for k, i in enumerate(used)}
    idx = [remap[p.material_index] for p in ob.data.polygons]
    ob.data.materials.clear()                      # (clear() resets the face indices: re-assign after)
    for nme in names:
        ob.data.materials.append(mat(nme))
    for p, k in zip(ob.data.polygons, idx):
        p.material_index = k
    sock, w = dominant(G, list(ring), allow=(f"lowerarm_twist_01_{side}", f"lowerarm_twist_02_{side}", f"hand_{side}", f"lowerarm_{side}"))
    info = {"comp": "Body", "socket": sock, "weights": w, "style": style, "wrist_r_mm": [round(float(rr.min()) * 1000, 1), round(float(rr.max()) * 1000, 1)],
            "centre": c.tolist(), "dorsal": dors.tolist()}
    ob = export([ob], f"watch_{side}", info)
    qa(ob, G, f"watch_{side}", {"dorsal": tuple(dors), "side": tuple(rad)})


for it in ITEMS:
    {"necklace": necklace, "earrings": earrings, "headband": headband, "watch_l": lambda: watch("l"), "watch_r": lambda: watch("r")}[it]()
