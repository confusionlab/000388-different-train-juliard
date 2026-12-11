"""[look-inst] numeric checks of an r2 instrument mesh (called by bl_inst_remesh.py inside Blender) -> <out>/<kind>_verify.json"""
import json, math
import numpy as np
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def if_to_mesh(spec):
    M = np.array(spec["mesh_to_if"], float).reshape(4, 4).T      # column-major (three.js) -> p_if = M @ [p, 1]
    Mi = np.linalg.inv(M)
    return lambda p: (Mi @ np.r_[np.asarray(p, float), 1.0])[:3]


def verify(KIND, S, SPEC, me, ob, MW0, ST0, B0, names0, BODY, feet, sad, cons, PL, P, LOG, CHIN, OUT, WORK, fn=None):
    R = {"kind": KIND, "log": LOG}
    fails = []
    n = len(me.polygons)
    fi = np.empty(n, np.int32); me.polygons.foreach_get("material_index", fi)
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    names = [m.name for m in me.materials]
    # 1. untouched slots
    sl = {}
    for k, nm in enumerate(names):
        f = np.where(fi == k)[0]
        vs = sorted({v for i in f for v in me.polygons[i].vertices})
        c = co[vs] if vs else np.zeros((0, 3)); c = c[np.lexsort(c.T[::-1])] if len(c) else c
        if nm in ST0 and k != BODY:
            o = ST0[nm]
            same = o["faces"] == len(f) and o["verts"] == len(vs) and (len(c) == 0 or float(np.abs(o["co"] - c).max()) == 0.0)
            sl[nm] = {"faces": [o["faces"], int(len(f))], "verts": [o["verts"], len(vs)], "identical": bool(same)}
            if not same: fails.append(f"slot {nm} changed")
        else:
            sl[nm] = {"faces": int(len(f)), "verts": len(vs), "new_or_body": True}
    R["slots"] = sl
    R["slot_order"] = names
    # 2. transform
    mw = [list(r) for r in ob.matrix_world]
    R["transform_unchanged"] = mw == MW0
    if mw != MW0: fails.append("transform")
    # 3. bounds
    B1 = [co.min(0).tolist(), co.max(0).tolist()]
    dB = np.abs(np.array(B1) - np.array(B0)) * 1000
    R["bounds_in"] = B0; R["bounds_out"] = B1; R["bounds_delta_mm"] = dB.round(3).tolist()
    if dB.max() > 0.5: fails.append(f"bounds delta {dB.max():.2f} mm")
    # BVH of body-slot + new faces
    def bvh(sel):
        fs = np.where(sel)[0]
        return BVHTree.FromPolygons([Vector(c) for c in co], [list(me.polygons[i].vertices) for i in fs]), fs
    newslots = [names.index(x) for x in names if x.endswith(("_FHole",))] + [BODY]
    BT, _ = bvh(np.isin(fi, newslots))

    def plate_z(p):
        h = BT.ray_cast(Vector((p[0], p[1], p[2] + 0.004 * S)), Vector((0, 0, -1)))
        return h[0].z if h[0] is not None else None
    # 4. feet + saddle
    fg = {}
    for side, nm in ((-1, "bass"), (1, "treble")):
        g = np.array([p[2] - plate_z(p) for p in feet if np.sign(p[0]) == side and plate_z(p) is not None])
        fg[nm] = {"n": int(len(g)), "contact_gap_mm": float(g.min() * 1000), "max_sole_lift_mm": float(g.max() * 1000)}
    pen = min(v["contact_gap_mm"] for v in fg.values())
    fg["absmax"] = max(abs(v["contact_gap_mm"]) for v in fg.values() if isinstance(v, dict))
    fg["note"] = "contact_gap = lowest sole point minus plate (0 = touching, < 0 = sinks); max_sole_lift = highest sole-facing point above the plate (chamfers)"
    R["bridge_feet_gap_mm"] = fg
    if fg["absmax"] > 0.3: fails.append("bridge feet gap")
    if len(sad):
        g = [p[2] - plate_z(p) for p in sad if plate_z(p) is not None]
        R["saddle_inset_mm"] = {"n": len(g), "min": float(np.min(g) * 1000), "max": float(np.max(g) * 1000),
                                "note": "saddle soles below the top surface = inset into the top edge (as built; not a constraint)"}
    # clearance of every other part above the top plate (min over vertices inside the outline)
    from_sd = lambda p: _sd(PL, p)
    cl = {}
    for nm in names:
        if nm in (names[BODY],) or nm.endswith(("_FHole", "_Chinrest", "_ChinrestMetal")): continue
        k = names.index(nm); f = np.where(fi == k)[0]
        if not len(f): continue
        vs = np.array(sorted({v for i in f for v in me.polygons[i].vertices}))
        p = co[vs]; m = from_sd(p[:, :2]) > 0.0
        if nm == "M_BridgeMaple": continue
        p = p[m]
        if not len(p): continue
        ymn = PL["outline"][:, 1].min(); ybr = float(np.mean(feet[:, 1]))
        groups = {"": p} if nm != "M_Ebony" else {"saddle+end": p[p[:, 1] < ymn + 0.014 * S], "tailpiece": p[(p[:, 1] >= ymn + 0.014 * S) & (p[:, 1] < ybr)],
                                                  "board": p[p[:, 1] >= ybr]}
        if nm == "M_Tailgut": groups = {"(wraps the saddle)": p}
        for gname, pp in groups.items():
            best = 9
            for q in pp[np.argsort(pp[:, 2])][:4000]:
                z = plate_z(q)
                if z is not None and q[2] > z - 0.01 * S: best = min(best, q[2] - z)
            if best < 9: cl[(nm + " " + gname).strip()] = round(best * 1000, 3)
    R["min_clearance_above_top_mm"] = cl
    for nm, v in cl.items():
        if v < -0.5 and not any(t in nm for t in ("saddle", "Tailgut")): fails.append(f"{nm} sinks {v} mm")
    # 5. deviation from the Meshy surface (new corpus verts vs Meshy body triangles; chinrest box / neck root / f-hole pockets excluded)
    d = np.load(f"{WORK}/{KIND}_dump.npz")
    tb = d["tv"][d["tm"] == 0]
    MB = BVHTree.FromPolygons([Vector(c) for c in d["co"]], [list(t) for t in tb])
    newf = np.where(fi == BODY)[0]
    sdv = from_sd(co[:, :2])
    vs = np.array(sorted({v for i in newf for v in me.polygons[i].vertices}))
    ymax_o = PL["outline"][:, 1].max(); ymin_o = PL["outline"][:, 1].min()
    p = co[vs]
    m = (sdv[vs] > -0.1e-3) & (p[:, 1] < ymax_o - 0.02 * S) & (p[:, 1] > ymin_o + 0.012 * S)
    if KIND != "cello": m &= ~((p[:, 0] < -0.01 * S) & (p[:, 1] < ymin_o + 0.11 * S))
    dist = np.array([MB.find_nearest(Vector(q))[3] for q in p[m]])
    R["deviation_from_meshy_mm"] = {"n": int(m.sum()), "rms": float(np.sqrt((dist ** 2).mean()) * 1000), "p50": float(np.percentile(dist, 50) * 1000),
                                    "p95": float(np.percentile(dist, 95) * 1000), "max": float(dist.max() * 1000)}
    # 6. widths vs spec (outline = plate edge; rib = outline inset by the overhang), at the spec y converted at the rib mid height
    f2m = if_to_mesh(SPEC)
    out = PL["outline"]
    def width(loop, yq):
        xsx = []
        for i in range(len(loop)):
            a, b = loop[i], loop[(i + 1) % len(loop)]
            if (a[1] - yq) * (b[1] - yq) <= 0 and a[1] != b[1]: xsx.append(a[0] + (yq - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
        return max(xsx) - min(xsx) if xsx else None
    W = {}
    bd = SPEC["body"]
    zmid = float(np.median(co[vs][:, 2]))
    for k in ("lower", "c", "upper"):
        y_if = bd[f"{k}_bout_y"]; wsp = bd[f"{k}_bout_width"]
        # mesh y of the IF point (0, y_if, z) at the plate mid height: solve on a line
        cand = [f2m([0, y_if, z]) for z in np.linspace(-0.3, 0.3, 601)]
        cand = min(cand, key=lambda q: abs(q[2] - zmid))
        wo = width(out, cand[1]); wr = wo - 2 * P["overhang"] if wo else None
        W[k] = {"mesh_y": float(cand[1]), "spec_mm": wsp * 1000, "plate_edge_mm": wo * 1000 if wo else None, "rib_mm": wr * 1000 if wr else None}
    R["widths"] = W
    # 7. contact points
    BA, _ = bvh(np.ones(n, bool))
    pts = {}
    for k in ("collarbone_contact", "end_button", "chest_contact"):
        if k in bd:
            q = f2m(bd[k]); hit = BA.find_nearest(Vector(q)); hb = BT.find_nearest(Vector(q))
            q0 = MB.find_nearest(Vector(q))
            ALL = BVHTree.FromPolygons([Vector(c) for c in d["co"]], [list(t) for t in d["tv"]])
            qa = ALL.find_nearest(Vector(q))
            pts[k] = {"mesh": [round(float(x), 5) for x in q], "dist_new_mesh_mm": round(hit[3] * 1000, 3), "dist_new_body_mm": round(hb[3] * 1000, 3),
                      "dist_meshy_body_mm": round(q0[3] * 1000, 3), "dist_input_mesh_mm": round(qa[3] * 1000, 3)}
            if hit[3] > max(1e-3, qa[3] + 0.5e-3): fails.append(f"{k} {hit[3]*1000:.2f} mm off")
    if CHIN:
        q = f2m(bd["chinrest"])
        c = np.array(CHIN["cup_centre"])
        pts["chinrest"] = {"spec_mesh": q.round(5).tolist(), "cup_centre": c.round(5).tolist(), "dist_mm": round(float(np.linalg.norm(c - q)) * 1000, 3),
                           "notes": CHIN.get("notes")}
        if np.linalg.norm(c - q) > 1.5e-3: fails.append("chinrest centre")
        R["chinrest_clearance_mm"] = CHIN.get("clearance_mm")
    R["contacts"] = pts
    # 8. boundary edges / orientation
    bm = bmesh.new(); bm.from_mesh(me)
    bslots = set(newslots + [names.index(x) for x in names if "Chinrest" in x])
    tot = sum(1 for e in bm.edges if e.is_boundary and e.link_faces[0].material_index in bslots)
    be_new = int(LOG.get("corpus_boundary_edges", 0)); be_neck = tot - be_new
    R["boundary_edges"] = {"new_corpus_and_parts": be_new, "kept_meshy_neck": be_neck, "body_slot_input": LOG.get("input_body_boundary")}
    if be_new: fails.append(f"{be_new} boundary edges on new parts")
    bm.free()
    R["corpus"] = {k: LOG.get(k) for k in ("corpus_faces", "corpus_boundary_edges", "corpus_nonmanifold_edges", "corpus_signed_volume_l", "top", "back")}
    R["fails"] = fails; R["ok"] = not fails
    json.dump(R, open(f"{OUT}/{KIND}_verify.json", "w"), indent=1, default=float)
    return R


def _is_new(f, PL):
    return False


def _sd(PL, pts):
    xf, yf, SD = PL["xf"], PL["yf"], PL["SD"]
    pts = np.asarray(pts, float).reshape(-1, 2)
    fx = (pts[:, 0] - xf[0]) / (xf[1] - xf[0]); fy = (pts[:, 1] - yf[0]) / (yf[1] - yf[0])
    i = np.clip(np.floor(fx).astype(int), 0, len(xf) - 2); j = np.clip(np.floor(fy).astype(int), 0, len(yf) - 2)
    u = np.clip(fx - i, 0, 1); v = np.clip(fy - j, 0, 1)
    return SD[j, i] * (1 - u) * (1 - v) + SD[j, i + 1] * u * (1 - v) + SD[j + 1, i] * (1 - u) * v + SD[j + 1, i + 1] * u * v
