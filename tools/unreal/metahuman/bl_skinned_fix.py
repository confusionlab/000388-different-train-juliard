"""Push-out for the SKINNED garment pieces (shirt collar, lapels, cuffs, tights: deformed by the Armature only, not simulated) out of the
keyed instrument and the skin, written as a PC2 cache that bl_cloth_export.py plays instead of the Armature (--skinned-cache).

    blender -b <work>/garments.blend -P bl_skinned_fix.py -- --tag _s1f [--objects g_scollar,g_lapels] [--end E]
        [--clear 0.003] [--lapel-clear 0.006] [--depth 0.05] [--instr-depth 0.07] [--instr-clear 0.003] [--spread 3]

Why: [integration]'s carriage re-sims (round 1) measured violin_right's shirt collar 45 mm inside the violin and the lapels of both violins
21-23 mm inside the raised left shoulder; bl_cloth_fix.py only treats simulated garments. Per sim frame (0..E, the sims' frame range):
the piece as the export would write it (its Solidify applied into the base mesh when it is in the export's solid_apply list, the same
modifier settings), evaluated with the Armature -> vertices inside the instrument leave it TOWARDS THE BODY (ray to the nearest skin point,
as bl_cloth_fix's instrument push), then vertices inside / closer than the clearance to the skin go out along the skin normal (lapels a
little farther: they lie on the jacket), the displacement spread over --spread rings of neighbours, never deeper than the raw piece
(judged over skin + instrument). Writes <cache>/<obj><tag>.pc2 (+ <obj><tag>_skfix.json). The export then needs
--skinned-cache <obj,...> so the cached piece keeps its applied thickness and drops the Armature.
Default --objects: every skinned piece in the export groups except buttons / shoes / socks (rigid or hidden).
"""
import bpy, sys, os, json, time
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda k, d=None: A[A.index(k) + 1] if k in A else d
TAG = arg("--tag", "_s1f")
CLEAR = float(arg("--clear", 0.003)); LAPEL_CLEAR = float(arg("--lapel-clear", 0.006))
DEPTH = float(arg("--depth", 0.05)); SPREAD = int(arg("--spread", 3))
INSTR_DEPTH = float(arg("--instr-depth", 0.07)); INSTR_CLEAR = float(arg("--instr-clear", 0.003))
sc = bpy.context.scene

# the export's garment set (bl_cloth_export.py defaults = the cellist's dress)
SIM = ["g_skirt", "g_bodice", "g_sleeve_l", "g_sleeve_r"]
SOLID = {"g_skirt": 0.0009, "g_bodice": 0.0006, "g_collar": 0.0011, "g_cuff_l": 0.0012, "g_cuff_r": 0.0012}
GROUPS = {"blouse": ["g_bodice", "g_collar", "g_cuff_l", "g_cuff_r", "g_buttons"], "sleeves": ["g_sleeve_l", "g_sleeve_r"], "skirt": ["g_skirt"], "tights": ["g_tights"]}
SOLID_APPLY = ["g_collar", "g_cuff_l", "g_cuff_r"]
_gj = os.path.join(WORK, "work", "garments.json")
_ex = json.load(open(_gj)).get("export") if os.path.exists(_gj) else None
if _ex:
    SIM, SOLID, GROUPS = _ex["sim"], _ex["solid"], _ex["groups"]; SOLID_APPLY = _ex.get("solid_apply", [])
skinned = [n for g in GROUPS.values() for n in g if n not in SIM and bpy.data.objects.get(n) is not None]
OBJS = arg("--objects").split(",") if arg("--objects") else [n for n in skinned if not any(k in n for k in ("button", "shoe", "sock"))]
if arg("--end"):
    END = int(arg("--end"))
else:
    END = T0 + N_ANIM - 1
log("skinned fix", PLAYER, OBJS, "frames 0..%d" % END, "tag", TAG)

skin = bpy.data.objects["c_skin"]; TS = tris_of(skin.data)
INSTR = bpy.data.objects.get(INSTR_NAME) if "--no-instr" not in A else None
TI = tris_of(INSTR.data) if INSTR else None


def signed(P, tree, maxd=0.05):
    L, N, Fi, D = nearest(tree, P, maxd)
    return np.where(Fi >= 0, ((P - L) * N).sum(1), 1.0), L, N


def instr_push(P, itree, stree):
    sd, L, N = signed(P, itree, INSTR_DEPTH + INSTR_CLEAR)
    m = np.where((sd < INSTR_CLEAR) & (sd > -INSTR_DEPTH))[0]
    out = np.zeros(len(P), bool)
    if not len(m):
        return out
    Ls, _, Fs, _ = nearest(stree, P[m], 0.3)
    for k, i in enumerate(m):
        p = Vector(P[i]); done = False
        if Fs[k] >= 0:
            d = Vector(Ls[k]) - p
            if d.length > 1e-6:
                d.normalize()
                hit = itree.ray_cast(p, d, INSTR_DEPTH)
                if hit[0] is not None:
                    P[i] = np.array(hit[0]) + np.array(d) * INSTR_CLEAR; done = True
        if not done:
            P[i] = P[i] + N[i] * (INSTR_CLEAR - sd[i])
    out[m] = True
    return out


def prepared(nm):
    """a copy of the piece with the export's thickness applied into the base mesh (same Solidify settings), Armature kept"""
    ob = bpy.data.objects[nm]
    cp = ob.copy(); cp.data = ob.data.copy(); cp.name = nm + "_skfix"; sc.collection.objects.link(cp)
    for m in list(cp.modifiers):
        if m.type == "SOLIDIFY":
            cp.modifiers.remove(m)
    if nm in SOLID_APPLY and nm in SOLID:
        s = cp.modifiers.new("Solidify", "SOLIDIFY"); s.thickness = SOLID[nm]; s.offset = -1.0; s.use_even_offset = False
        s.use_quality_normals = True; s.thickness_clamp = 1.0
        with bpy.context.temp_override(object=cp, active_object=cp):
            bpy.ops.object.modifier_move_to_index(modifier=s.name, index=0)
            bpy.ops.object.modifier_apply(modifier=s.name)
    return cp


pieces = {}
for nm in OBJS:
    cp = prepared(nm)
    me = cp.data; nv = len(me.vertices)
    E = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get("vertices", E)
    tab, deg = neighbours(None, nv, edges=E.reshape(-1, 2))
    pieces[nm] = dict(ob=cp, nv=nv, tab=tab, deg=deg, clear=LAPEL_CLEAR if "lapel" in nm else CLEAR,
                      W=PC2Writer(os.path.join(CACHE, nm + TAG + ".pc2"), nv, 0.0, 1.0), moved=[], instr=[], raw_skin=[], raw_instr=[], fix_skin=[], fix_instr=[])
    log("piece", nm, nv, "verts", "(thickness applied)" if nm in SOLID_APPLY else "")

t0 = time.time()
for f in range(END + 1):
    sc.frame_set(f)
    live = f >= T_POSE
    if live:
        stree = bvh(world_verts(skin, True), TS)
        itree = bvh(world_verts(INSTR, True), TI) if INSTR else None
    for nm, pc in pieces.items():
        P = world_verts(pc["ob"], True)
        if live:
            P0 = P.copy(); mm = np.zeros(pc["nv"], bool); cl = pc["clear"]
            if itree:
                mi = instr_push(P, itree, stree); mm |= mi; pc["instr"].append(int(mi.sum()))
            for _ in range(3):
                sd, L, N = signed(P, stree, DEPTH + cl)
                m = (sd < cl) & (sd > -DEPTH)
                P[m] += N[m] * (cl - sd[m])[:, None]; mm |= m
            if SPREAD and mm.any():
                Dp = P - P0
                Ds = smooth_field(Dp, pc["tab"], pc["deg"], SPREAD, 0.5)
                P = P0 + np.where(mm[:, None], Dp, np.where((np.linalg.norm(Ds, axis=1) > 1e-5)[:, None], 0.8 * Ds, 0.0))
            # never deeper than the raw piece (skin and instrument together)
            s0, _, _ = signed(P0, stree); s1, _, _ = signed(P, stree)
            if itree:
                i0, _, _ = signed(P0, itree, INSTR_DEPTH + INSTR_CLEAR); i1, _, _ = signed(P, itree, INSTR_DEPTH + INSTR_CLEAR)
            else:
                i0 = i1 = np.ones(len(P))
            bad = np.minimum(s1, i1) < np.minimum(np.minimum(s0, i0), 0.0) - 1e-4
            P[bad] = P0[bad]
            if f % 25 == 0:
                s1, _, _ = signed(P, stree)
                if itree: i1, _, _ = signed(P, itree, INSTR_DEPTH + INSTR_CLEAR)
                pc["raw_skin"].append(float(max(0, -s0.min()) * 1000)); pc["raw_instr"].append(float(max(0, -np.min(i0)) * 1000))
                pc["fix_skin"].append(float(max(0, -s1.min()) * 1000)); pc["fix_instr"].append(float(max(0, -np.min(i1)) * 1000))
            pc["moved"].append(int(mm.sum()))
        pc["W"].add(P)
    if f % 100 == 0:
        log("frame", f, "/", END, "%.2f s/frame" % ((time.time() - t0) / (f + 1)))
rep = {}
for nm, pc in pieces.items():
    pc["W"].close()
    q = lambda a: dict(max=round(max(a), 2) if a else 0, mean=round(float(np.mean(a)), 2) if a else 0)
    rep[nm] = dict(verts=pc["nv"], clear=pc["clear"], moved_mean=float(np.mean(pc["moved"])) if pc["moved"] else 0, instr_moved_max=max(pc["instr"]) if pc["instr"] else 0,
                   raw_skin_mm=q(pc["raw_skin"]), fixed_skin_mm=q(pc["fix_skin"]), raw_instr_mm=q(pc["raw_instr"]), fixed_instr_mm=q(pc["fix_instr"]))
    json.dump(dict(rep[nm], obj=nm, tag=TAG, end=END), open(os.path.join(CACHE, nm + TAG + "_skfix.json"), "w"), indent=1)
    bpy.data.objects.remove(pc["ob"], do_unlink=True)
log("SKINNED FIX DONE", json.dumps(rep, indent=1))
