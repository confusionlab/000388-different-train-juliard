"""Suit garments of a MetaHuman player (violin_right, violin_left; viola_right wears a dress: bl_dress_build.py), modelled in the REST pose
of the retarget rig, skinned, pinned and ready for the cloth sim (bl_cloth_sim.py) - the same pipeline as the cellist's garments.

    set MH_PLAYER=<player>;  blender -b T:/unreal/metahuman/anim/<player>_retarget.blend -P bl_suit_build.py [-- --norender]

Never saves over the retarget scene: writes T:/unreal/metahuman/cloth/<player>/work/garments.blend (+ garments.json, qa/build_*.png).
Parameters: P below, overridden by T:/unreal/metahuman/look/<player>_suit.json {"params": {...}} (colours / options for Unreal live there too).
Garments (world metres, Armature modifier on mh_<player>; every height is derived from the rig's joints, so the builder fits any body):
  g_trousers   waistband -> crotch as one tube (hull of the hip slices + ease), then two straight legs (hull of each leg slice, ease,
               straight below the knee) joined at a shared crotch seam                                          [cloth]
  g_jacket     single-breasted jacket body: offset shell of the skin (body + the face's neck/shoulder part, concavities bridged), shoulder
               padding, hem just above the crotch, armholes, back neck, V opening above the button, cutaway fronts below it   [cloth]
  g_jsleeve_l/r  set-in sleeves: tubes along the arm from the armhole loop to 1.2 cm above the wrist (shirt cuff shows)      [cloth]
  g_lapels     notch lapels + collar: a strip marched over the jacket from the neck / V edge (rolled, lies on the jacket)   [skinned]
  g_shirt      the shirt where it shows (the V, around the neck) as a skin shell; g_scollar stand + fall; g_scuff_l/r cuffs; g_tie (option)  [skinned]
  g_jbuttons   jacket button + sleeve buttons                                                                                    [skinned]
  g_shoes      oxfords: offset shell of the foot below the ankle + sole                                                           [skinned, rigid]
Vertex groups for the sim: 'goal' (pins; instrument / bench contact zones = 1), 'nocoll' (pinned = no object collisions).
The rig's actions are shifted by T0 frames with a rest -> seated transition in front (sim frame = anim frame + T0), as for the cellist.
Resolution about 1 cm (wool is stiff; the sims stay cheap: a re-sim after an animation change is one cloth_sim_all.ps1 call).
"""
import bpy, bmesh, sys, os, json, math
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *
from bl_garment_geo import *

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
NORENDER = "--norender" in ARGS
QA = os.path.join(WORK, "qa")
for d in (QA, os.path.join(WORK, "work"), CACHE): os.makedirs(d, exist_ok=True)
SPEC_F = r"T:\unreal\metahuman\look\%s_suit.json" % PLAYER
SPEC = json.load(open(SPEC_F)) if os.path.exists(SPEC_F) else {}

P = dict(
    dz=0.011,                       # ring spacing (m)
    tr_rise=0.115, tr_hem_z=0.032, tr_cols_half=34, tr_cols_inner=18,
    tr_ease_band=0.008, tr_ease_hip=0.020, tr_ease_thigh=0.024, tr_ease_knee=0.030, tr_hem_circ=0.44, tr_band=0.040,
    j_hem_above_crotch=0.010, j_ease=0.013, j_ease_waist=0.022, j_ease_hip=0.018, j_ease_neck=0.004, j_pad=0.008, j_smooth=220,
    j_arm_iso=0.5, j_armhole_dx=0.016, j_neck_dz=0.016, j_neck_k=0.55, j_neck_ax=0.074, j_neck_ay=0.072, j_neck_dy=-0.010,
    j_vtop_below_neck=0.075, j_button_above_pelvis=0.175, j_v_half=0.050, j_cut_half=0.085, j_button_band=0.010,
    j_front_pin=0.11,
    s_cols=40, s_ease_top=0.030, s_ease_elbow=0.028, s_ease_hem=0.019, s_hem_above_wrist=0.012,
    s_elbow_band=0.09, s_elbow_goal=0.04,   # inner-elbow pin relief: half-length of the band along the arm (m), goal weight there
    lap_width=0.074, lap_collar=0.040, lap_rows=8, lap_stand=0.028, lap_notch_frac=0.86,
    sh_off=0.0035, sh_margin=0.055, sh_collar_stand=0.032, sh_collar_fall=0.040, sh_collar_gap=0.022, sh_cols=120,
    cuff_len=0.050, cuff_past=0.010, cuff_ease=0.0055,
    shoe_off=0.007, shoe_sole=0.012, shoe_top_above_ankle=0.012,
    tie=False,
    style="suit",                   # "suit" | "dress" (viola_right: fitted bodice with wrap-V + collar, 3/4 sleeves, flared skirt, heels)
    d_waist_above_pelvis=0.19, d_hem_below_knee=0.10, d_flare=0.42, d_ease_hip=0.022, d_cols_half=48, heel=0.055, d_v_bottom_above_waist=0.11,
    d_band_fade=0.08, d_band_gap=0.006,
)
P.update(SPEC.get("params", {}))
REPORT = {"player": PLAYER, "params": P}
sc = bpy.context.scene
arm = bpy.data.objects[ARM_NAME]; body = bpy.data.objects[BODY_NAME]
src_arm = bpy.data.objects[SRC_ARM_NAME]; instr = bpy.data.objects[INSTR_NAME]
coll = bpy.data.collections.new("garments"); sc.collection.children.link(coll)
coll_c = bpy.data.collections.new("colliders"); sc.collection.children.link(coll_c)
S = Skin(arm, body, FACE_FBX)
J = S.head
VS, FS, NS = S.V, S.F, S.N
WARM = np.maximum(S.WARM_L, S.WARM_R)
NOARM_T = (WARM[FS] < 0.5).all(1)

pel, n1, n2 = J("pelvis"), J("neck_01"), J("neck_02")
ua_l, ua_r = J("upperarm_l"), J("upperarm_r")
foot_z = J("foot_l")[2]
# crotch (perineum): the lowest skin point on the centre plane that is not thigh skin (in the A-pose the inner thighs may touch below it)
cm = (np.abs(VS[:, 0] - pel[0]) < 0.010) & (np.maximum(S.WLEG_L, S.WLEG_R) < 0.5) & (VS[:, 2] < pel[2]) & ~S.IS_FACE
z_crotch = float(max(VS[cm, 2].min() if cm.any() else pel[2] - 0.08, pel[2] - 0.11))
REPORT["landmarks"] = dict(pelvis=pel.tolist(), neck_01=n1.tolist(), crotch_z=float(z_crotch), foot_z=float(foot_z))
log("landmarks: pelvis z %.3f crotch z %.3f neck_01 z %.3f foot z %.3f" % (pel[2], z_crotch, n1[2], foot_z))


def orient_outward(ob):
    """faces of an open garment sheet point away from the skin"""
    me = ob.data
    V = np.array([v.co[:] for v in me.vertices])
    me.calc_loop_triangles()
    cen = np.array([np.mean([V[i] for i in p.vertices], 0) for p in me.polygons])
    fn = np.array([p.normal[:] for p in me.polygons])
    L, N, Fi, D = nearest(S.tree, cen, 0.5)
    if ((fn * (cen - L)).sum(1) > 0).mean() < 0.5:
        bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.reverse_faces(bm, faces=bm.faces[:]); bm.to_mesh(me); bm.free()
        log("flipped", ob.name)


def corner_uv_from(ob, uvv):
    me = ob.data
    lv = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    set_corner_uv(ob, uvv[lv])


DRESS = P["style"] == "dress"
# ================================================================== 1. trousers (suit) / skirt (dress)
log("trousers" if not DRESS else "skirt")
z_top = pel[2] + (P["tr_rise"] if not DRESS else P["d_waist_above_pelvis"])
K = 720
TH = -np.pi / 2 + 2 * np.pi * np.arange(K) / K                     # 0 = front (-y), increasing towards +x (the left side)
hip_pts = slice_pts(VS, FS, pel[2] - 0.03, NOARM_T)
c0 = np.array([pel[0], (hip_pts[:, 1].min() + hip_pts[:, 1].max()) / 2])
zs_up = np.arange(z_top, z_crotch - 1e-6, -P["dz"])
if zs_up[-1] - z_crotch > 0.003: zs_up = np.r_[zs_up, z_crotch]
R = np.array([polar(hull2d(slice_pts(VS, FS, z, NOARM_T)), c0, TH) for z in zs_up])
R = np.where(np.isnan(R), np.nanmedian(R), R)
g = smoothstep(z_top, pel[2] - 0.02, zs_up)
# dress: the skirt's waistband must sit OUTSIDE the bodice it covers (both are pinned there): with band ease 0.008 under a bodice of waist
# ease 0.010 the bodice showed 1-3 mm through the top 3 cm of the skirt in every frame (round 2: ~420 vertices = the jagged streaks
# under viola_right's waistband)
e_band = max(P["tr_ease_band"], P["j_ease_waist"] + P["d_band_gap"]) if DRESS else P["tr_ease_band"]
e_hip = max(P["tr_ease_hip"], e_band) if DRESS else P["tr_ease_hip"]
R = R + (e_band + (e_hip - e_band) * g)[:, None]
for _ in range(3):
    R = smooth_ring(R, 1); Rv = R.copy(); Rv[1:-1] = 0.25 * R[:-2] + 0.5 * R[1:-1] + 0.25 * R[2:]; R = Rv
M = P["tr_cols_half"] if not DRESS else P["d_cols_half"]; Ki = P["tr_cols_inner"]


def ring_cols(Q, n_half):
    """arc-length resample of a closed ring Q (K points, index 0 = front centre, K/2 = back centre): front -> left -> back -> right"""
    Qc = np.vstack([Q, Q[:1]]); seg = np.linalg.norm(np.diff(Qc, axis=0), axis=1); cum = np.r_[0, np.cumsum(seg)]
    tot = cum[-1]; back = cum[K // 2]
    tl = np.r_[np.linspace(0, back, n_half, endpoint=False), np.linspace(back, tot, n_half, endpoint=False)]
    return np.c_[np.interp(tl, cum, Qc[:, 0]), np.interp(tl, cum, Qc[:, 1])], tl, tot


up_rows = []; up_u = []
for i, z in enumerate(zs_up):
    xy, tl, tot = ring_cols(c0 + np.stack([np.cos(TH), np.sin(TH)], 1) * R[i][:, None], M)
    up_rows.append(np.c_[xy, np.full(2 * M, z)]); up_u.append(tl)
up_rows = np.array(up_rows)                                         # (nu, 2M, 3)


if DRESS:
    # flared skirt: the hip tube continues below the crotch to the hem (hull of the hips+legs slices + ease, then A-line flare)
    knee_z = J("calf_l")[2]
    z_hem = knee_z - P["d_hem_below_knee"]
    ALLLEG = NOARM_T
    zs_sk = np.arange(z_crotch - P["dz"], z_hem - 1e-6, -P["dz"])
    Rk = []
    for z in zs_sk:
        pts = slice_pts(VS, FS, z, ALLLEG)
        r = polar(hull2d(pts), c0, TH) if len(pts) > 8 else np.full(K, np.nan)
        Rk.append(r)
    Rk = np.array(Rk); Rk = np.where(np.isnan(Rk), np.nanmedian(R[-1]), Rk)
    Rall = np.vstack([R, Rk + P["d_ease_hip"]])
    zall = np.r_[zs_up, zs_sk]
    ih = int(np.argmax([np.nanmean(r) if z < pel[2] else 0 for r, z in zip(Rall, zall)]))
    for i_ in range(ih + 1, len(zall)):                         # A-line: below the hips the radius grows with the flare
        Rall[i_] = np.maximum(Rall[i_], Rall[ih] + P["d_flare"] * (zall[ih] - zall[i_]))
    for _ in range(4):
        Rall = smooth_ring(Rall, 1); Rv = Rall.copy(); Rv[1:-1] = 0.25 * Rall[:-2] + 0.5 * Rall[1:-1] + 0.25 * Rall[2:]; Rall = Rv
    rows = []
    for i_, z in enumerate(zall):
        xy, tl, tot = ring_cols(c0 + np.stack([np.cos(TH), np.sin(TH)], 1) * Rall[i_][:, None], M)
        rows.append(np.c_[xy, np.full(2 * M, z)])
    rows = np.array(rows); nrr = len(zall)
    V = rows.reshape(-1, 3)
    F = [[i_ * 2 * M + j_, i_ * 2 * M + (j_ + 1) % (2 * M), (i_ + 1) * 2 * M + (j_ + 1) % (2 * M), (i_ + 1) * 2 * M + j_] for i_ in range(nrr - 1) for j_ in range(2 * M)]
    FM = [1 if zall[i_ + 1] >= z_top - P["tr_band"] - 1e-6 else 0 for i_ in range(nrr - 1) for j_ in range(2 * M)]
    V = S.push_out(V, 0.004, iters=2)
    trousers = make_mesh_object("g_dskirt", V, F, coll)
    trousers.data.polygons.foreach_set("material_index", FM)
    orient_outward(trousers); unwrap_metres(trousers)
    REPORT["skirt"] = dict(verts=len(V), rows=int(nrr), cols=2 * M, top_z=float(z_top), hem_z=float(zall[-1]), hip_row=int(ih))
    log("skirt verts", len(V))
else:
    def chain_point(side, z):
        """point on thigh -> calf -> foot at height z"""
        pts = np.array([J("thigh_" + side), J("calf_" + side), J("foot_" + side)])
        if z >= pts[0][2]: return pts[0]
        for a, b in ((0, 1), (1, 2)):
            if pts[b][2] <= z <= pts[a][2]:
                t = (pts[a][2] - z) / (pts[a][2] - pts[b][2]); return pts[a] + t * (pts[b] - pts[a])
        return pts[2]


    zs_leg = np.arange(z_crotch - P["dz"], P["tr_hem_z"] - 1e-6, -P["dz"])
    if zs_leg[-1] - P["tr_hem_z"] > 0.003: zs_leg = np.r_[zs_leg, P["tr_hem_z"]]
    knee_z = J("calf_l")[2]
    NL = M + Ki                                                        # columns per leg ring


    def leg_ring(side, z, Rk):
        """outer arc (M+1 points: front centre .. back centre via the outside) + inner arc (Ki-1 points), arc-length spaced"""
        c = chain_point(side, z)[:2]
        wl = S.WLEG_L if side == "l" else S.WLEG_R
        tm = NOARM_T & (wl[FS] > 0.5).all(1)
        pts = slice_pts(VS, FS, z, tm)
        if len(pts) < 8:
            r = np.full(K, 0.06)
        else:
            r = polar(hull2d(pts), c, TH)
            r = np.where(np.isnan(r), np.nanmedian(r), r)
        return c, r


    legs = {}
    for side, sgn in (("l", 1), ("r", -1)):
        Rl = []; C = []
        for z in zs_leg:
            c, r = leg_ring(side, z, None); Rl.append(r); C.append(c)
        Rl = np.array(Rl); C = np.array(C)
        e = np.where(zs_leg > knee_z, P["tr_ease_thigh"] + (P["tr_ease_knee"] - P["tr_ease_thigh"]) * smoothstep(z_crotch, knee_z, zs_leg), P["tr_ease_knee"])
        Rl = Rl + e[:, None]
        ik = int(np.argmin(np.abs(zs_leg - knee_z)))
        r_knee = float(Rl[ik].mean()); r_hem = P["tr_hem_circ"] / (2 * np.pi)
        for i in range(ik, len(zs_leg)):                              # straight leg below the knee (tapering to the hem circumference)
            t = (zs_leg[ik] - zs_leg[i]) / max(zs_leg[ik] - zs_leg[-1], 1e-6)
            Rl[i] = np.maximum(Rl[i] - P["tr_ease_knee"] + 0.010, r_knee + (r_hem - r_knee) * t)
        for _ in range(4):
            Rl = smooth_ring(Rl, 1); Rv = Rl.copy(); Rv[1:-1] = 0.25 * Rl[:-2] + 0.5 * Rl[1:-1] + 0.25 * Rl[2:]; Rl = Rv
        # centre line below the knee: straight down from the knee ring centre (trousers hang, they do not follow the calf)
        for i in range(ik, len(zs_leg)):
            t = (zs_leg[ik] - zs_leg[i]) / max(zs_leg[ik] - zs_leg[-1], 1e-6)
            C[i] = C[ik] * (1 - 0.5 * t) + chain_point(side, zs_leg[i])[:2] * 0.5 * t
        rows = []; us = []
        for i, z in enumerate(zs_leg):
            Q = C[i] + np.stack([np.cos(TH), np.sin(TH)], 1) * Rl[i][:, None]
            Qc = np.vstack([Q, Q[:1]]); seg = np.linalg.norm(np.diff(Qc, axis=0), axis=1); cum = np.r_[0, np.cumsum(seg)]
            front, back, tot = cum[0], cum[K // 2], cum[-1]
            if sgn > 0:      # left: front -> +x outside -> back (index 0..K/2), then inner back -> -x -> front (K/2..K)
                t_out = np.linspace(front, back, M + 1); t_in = np.linspace(back, tot, Ki + 1)[1:-1]
            else:            # right: back -> -x outside -> front (K/2..K), then inner front -> +x -> back (0..K/2)
                t_out = np.linspace(back, tot, M + 1); t_in = np.linspace(front, back, Ki + 1)[1:-1]
            tl = np.r_[t_out, t_in]
            rows.append(np.c_[np.interp(tl, cum, Qc[:, 0]), np.interp(tl, cum, Qc[:, 1]), np.full(NL, z)])
            us.append(tl)
        legs[side] = dict(rows=np.array(rows), C=C, R=Rl)

    # vertices: upper rows (2M each), crotch seam (Ki-1, shared), then leg rows (NL each, left then right)
    V = list(up_rows.reshape(-1, 3)); nu = len(zs_up)
    vid_up = lambda i, j: i * 2 * M + (j % (2 * M))
    front_c = up_rows[-1][0]; back_c = up_rows[-1][M]
    seam = []
    for k in range(1, Ki):                                             # back -> front under the crotch, a little sag, out of the skin
        t = k / Ki
        p = back_c + (front_c - back_c) * t
        p = p - np.array([0, 0, 0.010 * math.sin(math.pi * t)])
        seam.append(p)
    seam = S.push_out(np.array(seam), 0.006, iters=3)
    seam_ids = list(range(len(V), len(V) + len(seam))); V += list(seam)
    leg_ids = {}
    for side in ("l", "r"):
        base = len(V); V += list(legs[side]["rows"].reshape(-1, 3)); leg_ids[side] = base
    F = []; FM = []
    for i in range(nu - 1):
        for j in range(2 * M):
            F.append([vid_up(i, j), vid_up(i, j + 1), vid_up(i + 1, j + 1), vid_up(i + 1, j)])
            FM.append(1 if zs_up[i + 1] >= z_top - P["tr_band"] - 1e-6 else 0)
    for side, sgn in (("l", 1), ("r", -1)):
        b0 = leg_ids[side]
        lid = lambda i, k: b0 + i * NL + (k % NL)
        # junction ring (index -1): outer = last upper row (left: cols 0..M, right: cols M..2M), inner = the seam (left: back->front, right: front->back)
        if sgn > 0:
            jr = [vid_up(nu - 1, j) for j in range(0, M + 1)] + seam_ids
        else:
            jr = [vid_up(nu - 1, j) for j in range(M, 2 * M + 1)] + seam_ids[::-1]
        for k in range(NL):
            F.append([jr[k], jr[(k + 1) % NL], lid(0, k + 1), lid(0, k)]); FM.append(0)
        for i in range(len(zs_leg) - 1):
            for k in range(NL):
                F.append([lid(i, k), lid(i, k + 1), lid(i + 1, k + 1), lid(i + 1, k)]); FM.append(0)
    V = np.array(V)
    V = S.push_out(V, 0.004, iters=2)
    trousers = make_mesh_object("g_trousers", V, F, coll)
    trousers.data.polygons.foreach_set("material_index", FM)
    orient_outward(trousers)
    unwrap_metres(trousers)
    REPORT["trousers"] = dict(verts=len(V), upper_rows=int(nu), leg_rows=int(len(zs_leg)), cols_up=2 * M, cols_leg=NL, top_z=float(z_top), hem_z=float(zs_leg[-1]))
    log("trousers verts", len(V))

# ================================================================== 2. jacket body
log("jacket")
z_jhem = z_crotch + P["j_hem_above_crotch"] if not DRESS else z_top - 0.03
z = VS[:, 2]
# margin below the hem cut: the open bottom edge contracts upward during the bridging smoothing (dress: lost 5 cm with 3 cm)
reg = (z > z_jhem - (0.09 if DRESS else 0.03)) & (WARM < 0.93) & (z < n2[2] + 0.01)
tm = reg[FS].all(1)
Fr = FS[tm]; vr = np.unique(Fr); loc = -np.ones(len(VS), int); loc[vr] = np.arange(len(vr))
Vr = VS[vr].copy(); Fr = loc[Fr]; Nr = NS[vr]; zr = Vr[:, 2]
z_btn = pel[2] + P["j_button_above_pelvis"] if not DRESS else z_top + P["d_v_bottom_above_waist"]
e = np.full(len(vr), P["j_ease"])
e = e + (P["j_ease_waist"] - P["j_ease"]) * np.exp(-((zr - z_btn) / 0.08) ** 2)
e = e + (P["j_ease_hip"] - P["j_ease"]) * smoothstep(z_btn - 0.04, z_jhem, zr)
top = (Nr[:, 2] > 0.45) & (zr > ua_l[2] - 0.05)
pad = P["j_pad"] * smoothstep(0.06, 0.13, np.abs(Vr[:, 0] - pel[0])) * top
e = e + pad
neckw = smoothstep(n1[2] - 0.05, n1[2] - 0.01, zr) * S.IS_FACE[vr]
e = e * (1 - neckw) + P["j_ease_neck"] * neckw
Pj = Vr + Nr * e[:, None]
tab, deg = neighbours(Fr, len(vr))
for it in range(P["j_smooth"]):
    Pj = smooth_field(Pj, tab, deg, 2, 0.5)
    Pj = S.push_out(Pj, 0.85 * e)
Pj = S.push_out(Pj, e)
Ac = np.c_[S.WARM_L[vr], S.WARM_R[vr]]
Vc, Fc, Ac = cut_mesh(Pj, Fr, z_jhem - Pj[:, 2], Ac)


def arm_scalar(V_, w, sgn, x0):
    n = np.array([sgn * 0.96, 0.0, -0.27]); n /= np.linalg.norm(n)
    b = ((V_ - np.array([sgn * x0, 0.0, ua_l[2] + 0.02])) @ n) * 25.0
    return np.minimum(w - P["j_arm_iso"], b)


Vc, Fc, Ac = cut_mesh(Vc, Fc, arm_scalar(Vc, Ac[:, 0], 1, abs(ua_l[0] - pel[0]) + P["j_armhole_dx"]), Ac)
Vc, Fc, Ac = cut_mesh(Vc, Fc, arm_scalar(Vc, Ac[:, 1], -1, abs(ua_r[0] - pel[0]) + P["j_armhole_dx"]), Ac)
nx0, ny0 = n1[0], n1[1]
neck_z0 = n1[2] + P["j_neck_dz"]


def neck_scalar(V_):
    above = V_[:, 2] - (neck_z0 + P["j_neck_k"] * (V_[:, 1] - ny0))
    ee = np.sqrt(((V_[:, 0] - nx0) / P["j_neck_ax"]) ** 2 + ((V_[:, 1] - (ny0 + P["j_neck_dy"])) / P["j_neck_ay"]) ** 2) - 1.0
    return np.maximum(np.minimum(above, -ee * 0.06), above - 0.035)


Vc, Fc, Ac = cut_mesh(Vc, Fc, neck_scalar(Vc), Ac)
z_vtop = n1[2] - P["j_vtop_below_neck"]


def open_w(zz):
    """half-width of the front opening at height zz (V above the button, cutaway fronts below it, joined over the button band)"""
    zz = np.asarray(zz, float)
    up = P["j_v_half"] * np.clip((zz - z_btn - P["j_button_band"]) / (z_vtop - z_btn - P["j_button_band"]), 0, None) ** 0.9
    up = np.where(zz > z_vtop, P["j_v_half"] + (zz - z_vtop) * 1.2, up)                  # continue into the neckline
    lo = (0.0 if DRESS else P["j_cut_half"]) * np.clip((z_btn - P["j_button_band"] - zz) / (z_btn - P["j_button_band"] - z_jhem), 0, None) ** 1.4
    return np.where(zz > z_btn + P["j_button_band"], up, np.where(zz < z_btn - P["j_button_band"], lo, 0.0))


def front_scalar(V_):
    front = V_[:, 1] < ny0 - 0.03
    s_ = open_w(V_[:, 2]) - np.abs(V_[:, 0] - pel[0])
    return np.where(front, s_, -0.1)


Vc, Fc, Ac = cut_mesh(Vc, Fc, front_scalar(Vc), Ac)
bm = clean_bmesh(Vc, Fc)
Vj, Fj, Ej, bndj = bm_arrays(bm)
tabj, degj = neighbours(None, len(Vj), edges=Ej)
for it in range(4):
    Vj = smooth_field(Vj, tabj, degj, 1, 0.5, fixed=bndj)
    Vj = S.push_out(Vj, 0.8 * P["j_ease"])
for v, p in zip(bm.verts, Vj): v.co = Vector(p)
JN = "g_bodice" if DRESS else "g_jacket"
me = bpy.data.meshes.new(JN); bm.to_mesh(me); bm.free()
jacket = bpy.data.objects.new(JN, me); coll.objects.link(jacket)
orient_outward(jacket)
unwrap_metres(jacket)
loops = sorted(boundary_loops(jacket), key=lambda L: -len(L[0]))
assert len(loops) >= 4, "jacket must have 4 boundary loops (neck + V, hem + fronts, 2 armholes), got %d" % len(loops)
L4 = loops[:6]
neck_loop = max(L4, key=lambda L: L[0][:, 2].max())
arm_l_loop = max(L4, key=lambda L: L[0].mean(0)[0])
arm_r_loop = min(L4, key=lambda L: L[0].mean(0)[0])
hem_loop = min(L4, key=lambda L: L[0][:, 2].min())
REPORT["jacket"] = dict(verts=len(me.vertices), hem_z=float(z_jhem), button_z=float(z_btn), v_top_z=float(z_vtop),
                        loops=[(np.round(L[0].mean(0), 3).tolist(), len(L[0])) for L in L4])
log("jacket verts", len(me.vertices), "loops", REPORT["jacket"]["loops"])
TREE_J = bvh(np.array([v.co[:] for v in me.vertices]), tris_of(me))


# ================================================================== 3. sleeves
def arm_tree(side, thr=0.6):
    w = S.WARM_L if side == "l" else S.WARM_R
    return bvh(VS, FS[(w[FS] > thr).all(1)])


def elbow_flex(side):
    """rest-pose direction (world, unit, perpendicular to the upper arm) towards which this elbow folds over the take, and the smallest
    elbow angle (deg): the forearm at the most bent sampled frame, carried back into the upper arm's rest frame"""
    AW = np.array(arm.matrix_world); Rw = AW[:3, :3] / np.linalg.norm(AW[:3, 0])
    bu, bl, bh = arm.pose.bones["upperarm_" + side], arm.pose.bones["lowerarm_" + side], arm.pose.bones["hand_" + side]
    best = (181.0, None)
    for f in range(0, N_ANIM, 10):
        sc.frame_set(f)
        u = np.array(bl.head) - np.array(bu.head); fa = np.array(bh.head) - np.array(bl.head)
        ang = math.degrees(math.acos(np.clip(np.dot(-u, fa) / np.linalg.norm(u) / np.linalg.norm(fa), -1, 1)))
        if ang < best[0]:
            Rp = np.array(bu.matrix)[:3, :3]; Rr = np.array(bu.bone.matrix_local)[:3, :3]
            best = (ang, Rr @ Rp.T @ fa)
    sc.frame_set(0)
    ua = (J("lowerarm_" + side) - J("upperarm_" + side)); ua /= np.linalg.norm(ua)
    d = Rw @ best[1]; d -= ua * d.dot(ua); d /= max(np.linalg.norm(d), 1e-9)
    return d, best[0]


def build_sleeve(side, loop):
    sgn = 1 if side == "l" else -1
    U, E, H = J("upperarm_" + side), J("lowerarm_" + side), J("hand_" + side)
    fdir = (H - E) / np.linalg.norm(H - E)
    end = H - P["s_hem_above_wrist"] * fdir
    S0 = loop.mean(0)
    path = np.array([S0, U + 0.04 * (E - U) / np.linalg.norm(E - U), E, end])
    dense, Lt = resample_polyline(path, 400)
    for _ in range(60):
        dense[1:-1] = 0.25 * dense[:-2] + 0.5 * dense[1:-1] + 0.25 * dense[2:]
    nring = int(round(Lt / P["dz"])) + 1
    C, Lt = resample_polyline(dense, nring)
    T, N, B = frame_along(C)
    Mc = P["s_cols"]; th = 2 * np.pi * np.arange(Mc) / Mc
    tree = arm_tree(side)
    s = np.linspace(0, 1, nring)
    Ra = np.full((nring, Mc), np.nan)
    for i in range(nring):
        for k in range(Mc):
            Ra[i, k] = ray_radius(tree, C[i], np.cos(th[k]) * N[i] + np.sin(th[k]) * B[i])
    Ra = fill_radii(Ra)
    for _ in range(3):
        Ra = np.maximum(Ra, smooth_ring(Ra, 1))
    # a sleeve is a smooth tube: radius per ring = max over the ring (+ ease), softly round
    rmax = Ra.max(1)
    rr = np.maximum(Ra + 0.004, rmax[:, None] * 0.82)
    ease = np.interp(s, [0, 0.45, 1.0], [P["s_ease_top"], P["s_ease_elbow"], P["s_ease_hem"]])
    Rs = rr + ease[:, None]
    for _ in range(6):
        Rs = smooth_ring(Rs, 1); Rv = Rs.copy(); Rv[1:-1] = 0.25 * Rs[:-2] + 0.5 * Rs[1:-1] + 0.25 * Rs[2:]; Rs = Rv
    rel = loop - C[0]; a = np.arctan2(rel @ B[0], rel @ N[0]) % (2 * np.pi)
    o = np.argsort(a); a = a[o]; lp = loop[o]
    a2 = np.r_[a - 2 * np.pi, a, a + 2 * np.pi]; lp2 = np.vstack([lp, lp, lp])
    ring0 = np.stack([np.interp(th, a2, lp2[:, k]) for k in range(3)], 1)
    r0 = np.linalg.norm(ring0 - C[0], axis=1)
    Vv = np.zeros((nring, Mc, 3)); sb = 0.12
    ib = int(np.searchsorted(s, sb))
    for i in range(nring):
        d = np.cos(th)[:, None] * N[i] + np.sin(th)[:, None] * B[i]
        if s[i] < sb:
            tube = C[i] + d * (r0 + (Rs[ib] - r0) * (s[i] / sb))[:, None]
            w = smoothstep(0, sb, s[i]); Vv[i] = ring0 * (1 - w) + tube * w
        else:
            Vv[i] = C[i] + d * Rs[i][:, None]
    Vv[0] = ring0
    flat = S.push_out(Vv.reshape(-1, 3), 0.004); flat[:Mc] = ring0
    Vv = flat.reshape(nring, Mc, 3)
    Fv = []
    for i in range(nring - 1):
        for k in range(Mc):
            k1 = (k + 1) % Mc
            Fv.append([i * Mc + k, i * Mc + k1, (i + 1) * Mc + k1, (i + 1) * Mc + k])
    ob = make_mesh_object("g_jsleeve_" + side, Vv.reshape(-1, 3), Fv, coll)
    orient_outward(ob)
    circ = float(np.median([np.linalg.norm(np.diff(np.vstack([Vv[i], Vv[i][:1]]), axis=0), axis=1).sum() for i in range(nring)]))
    alen = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Vv, axis=0), axis=2).mean(1))]
    uvv = np.c_[np.tile(np.arange(Mc) / Mc * circ, nring), -np.repeat(alen, Mc)]
    me_ = ob.data; lv = np.empty(len(me_.loops), np.int32); me_.loops.foreach_get("vertex_index", lv)
    cu = uvv[lv].copy()
    for p in me_.polygons:                                         # the seam column: last column wraps to u = circ
        ls = list(p.loop_indices); ks = [lv[l] % Mc for l in ls]
        if max(ks) == Mc - 1 and min(ks) == 0:
            for l, kk in zip(ls, ks):
                if kk == 0: cu[l, 0] = circ
    set_corner_uv(ob, cu)
    ring = np.repeat(np.arange(nring), Mc)
    # pins (the cellist's lesson: weak sleeve pins let the sleeve slide up over a bent elbow and stay bunched -> bare forearm)
    goal = np.where(ring <= 1, 1.0, np.where(ring == 2, 0.7, np.where(s[ring] < 0.45, 0.35, 0.5)))
    goal = np.where(ring >= nring - 3, 1.0, goal)
    # round 2: relieve the pins on the INNER elbow. The goal is the linear-blend-skinned sleeve, which collapses into the crease of a bent
    # elbow; pinned there, the cloth was pulled 15-21 mm into the skin and folded into a deep pinch (the string arm of the violins / viola).
    # Around the elbow ring, on the side the arm folds towards, the goal fades to s_elbow_goal so collisions keep the sleeve outside.
    fd, fang = elbow_flex(side)
    ie = int(np.argmin(np.linalg.norm(C - E, axis=1)))
    dist = np.abs(np.r_[0, np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))] - np.r_[0, np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))][ie])
    band = 1 - smoothstep(0.5 * P["s_elbow_band"], P["s_elbow_band"], dist)            # per ring, 1 at the elbow
    dirs = (Vv - C[:, None, :]); dirs /= np.maximum(np.linalg.norm(dirs, axis=2, keepdims=True), 1e-9)
    inner = smoothstep(0.0, 0.6, (dirs @ fd).reshape(-1))
    bent = smoothstep(150.0, 110.0, fang)                                               # only for arms that really bend
    relief = (band[ring] * inner * bent).clip(0, 1)
    goal = np.where(ring >= nring - 3, goal, goal * (1 - relief) + P["s_elbow_goal"] * relief)
    REPORT.setdefault("elbow", {})[side] = dict(min_angle_deg=round(fang, 1), flex_dir=np.round(fd, 3).tolist(), relieved=int((relief > 0.5).sum()))
    log("sleeve", side, "elbow min angle %.0f deg, %d vertices relieved" % (fang, int((relief > 0.5).sum())))
    set_group(ob, "goal", goal)
    # sleeve button positions (outer side near the hem): 3 small buttons
    pk = J("pinky_metacarpal_" + side) - H; pk -= fdir * pk.dot(fdir); pk /= np.linalg.norm(pk)
    kk = int(np.argmax(np.cos(th) * pk.dot(N[-1]) + np.sin(th) * pk.dot(B[-1])))
    btns = []
    for q in (3, 5, 7):
        i = nring - 1 - q
        p = Vv[i, kk]; nrm = p - C[i]; nrm /= np.linalg.norm(nrm); btns.append((p + nrm * 0.0012, nrm, 0.0055))
    return ob, btns, dict(rings=nring, cols=Mc, length=float(Lt), end=end.tolist())


sl_l, btn_l, inf_l = build_sleeve("l", arm_l_loop[0])
sl_r, btn_r, inf_r = build_sleeve("r", arm_r_loop[0])
REPORT["sleeves"] = dict(l=inf_l, r=inf_r)
log("sleeves", inf_l["rings"], inf_r["rings"])


# ================================================================== 4. lapels + collar (skinned, lie on the jacket)
def march(tree, p, d, Ldist, off=0.0025, step=0.003, centre=None):
    p = np.array(p, float); d = np.array(d, float); walked = 0.0
    while walked < Ldist - 1e-9:
        st = min(step, Ldist - walked)
        p = p + d * st; walked += st
        r = tree.find_nearest(Vector(p), 0.1)
        if r[0] is None: break
        q, n = np.array(r[0]), np.array(r[1])
        if centre is not None and n @ (p - np.array([centre[0], centre[1], p[2]])) < 0: n = -n
        p = q + n * off
        d = d - n * (d @ n); d /= np.linalg.norm(d) + 1e-12
    return p


log("lapels")
nl = neck_loop[0]
# order the neck / V loop: start at the lowest point (the button), go up the LEFT front (+x), round the back, down the right front
i0 = int(np.argmin(nl[:, 2]))
nl = np.roll(nl, -i0, 0)
if nl[len(nl) // 4][0] < pel[0]: nl = nl[::-1]; nl = np.roll(nl, 1, 0)
dense, Ltot = resample_polyline(np.vstack([nl, nl[:1]]), 600)
dense = dense[:-1]
seg = np.linalg.norm(np.diff(np.vstack([dense, dense[:1]]), axis=0), axis=1); cum = np.r_[0, np.cumsum(seg)][:-1]
NC = 160
idx = np.linspace(0, len(dense), NC, endpoint=False).astype(int)
base = dense[idx]; sb_ = cum[idx] / Ltot                           # 0 .. 1 along the loop
# the back of the neck: points above the V top are "collar", below are "lapel"
is_collar = base[:, 2] > z_vtop + 0.01
zb = base[:, 2]
lap_t = np.clip((zb - z_btn) / (z_vtop - z_btn), 0, 1)
width = np.where(is_collar, P["lap_collar"], P["lap_width"] * np.clip(lap_t / P["lap_notch_frac"], 0, 1) ** 0.8)
notch = (~is_collar) & (lap_t > P["lap_notch_frac"])
width = np.where(notch, P["lap_collar"] * 0.85, width)
for _ in range(3):
    width = 0.25 * np.roll(width, 1) + 0.5 * width + 0.25 * np.roll(width, -1)
width = np.where(zb < z_btn + 0.004, 0.0, width)
# outward direction: in the jacket surface, perpendicular to the loop, away from the opening (into the cloth)
tang = np.roll(base, -1, 0) - np.roll(base, 1, 0); tang /= np.linalg.norm(tang, axis=1, keepdims=True)
KR = P["lap_rows"]
rows = []
L_, Nn, _, _ = nearest(TREE_J, base, 0.1)
for i in range(NC):
    nrm = Nn[i]
    if nrm @ (base[i] - np.array([n1[0], n1[1], base[i][2]])) < 0: nrm = -nrm
    d = np.cross(nrm, tang[i]); d /= np.linalg.norm(d) + 1e-12
    probe = base[i] + d * 0.01
    if not is_collar[i] and abs(probe[0] - pel[0]) < abs(base[i][0] - pel[0]): d = -d       # lapels: away from the centre line
    if is_collar[i] and probe[2] > base[i][2]: d = -d                                        # collar: down the back
    rows.append([march(TREE_J, base[i], d, width[i] * k / KR, off=0.0032, centre=n1) for k in range(KR + 1)])
rows = np.array(rows).transpose(1, 0, 2)                          # (KR+1, NC, 3)
# the collar's stand: up the neck behind (a band 2.8 cm high, 6 mm off the skin)
stand = []
for i in range(NC):
    if not is_collar[i]:
        stand.append(rows[0, i]); continue
    p = base[i] + np.array([0, 0, P["lap_stand"]])
    stand.append(p)
stand = S.push_out(np.array(stand), 0.006, iters=3)
rows = np.concatenate([stand[None], rows], 0)
for k in range(len(rows)):
    R_ = rows[k]
    for _ in range(2): R_[1:-1] = 0.25 * R_[:-2] + 0.5 * R_[1:-1] + 0.25 * R_[2:]
    rows[k] = R_
nr_, nc_ = rows.shape[:2]
Fl = []
for i in range(nr_ - 1):
    for j in range(nc_):
        j1 = (j + 1) % nc_
        Fl.append([i * nc_ + j, i * nc_ + j1, (i + 1) * nc_ + j1, (i + 1) * nc_ + j])
lapels = make_mesh_object("g_lapels", rows.reshape(-1, 3), Fl, coll)
bmx = bmesh.new(); bmx.from_mesh(lapels.data)
bmesh.ops.remove_doubles(bmx, verts=bmx.verts[:], dist=5e-4)
bmesh.ops.dissolve_degenerate(bmx, edges=bmx.edges[:], dist=1e-4)
bmx.to_mesh(lapels.data); bmx.free()
orient_outward(lapels)
unwrap_metres(lapels)
REPORT["lapels"] = dict(verts=len(lapels.data.vertices), rows=int(nr_), cols=int(nc_))

# ================================================================== 5. shirt where it shows + collar + cuffs
shirt = scollar = cuff_l = cuff_r = tie = None
if not DRESS:
    log("shirt")
    z = VS[:, 2]
    front = VS[:, 1] < ny0 - 0.01
    inV = np.abs(VS[:, 0] - pel[0]) < open_w(VS[:, 2]) + P["sh_margin"]
    shreg = (z > z_btn - 0.06) & (z < n1[2] + 0.03) & (WARM < 0.5) & (front & inV | (z > n1[2] - 0.09))
    tm = shreg[FS].all(1)
    Fs = FS[tm]; vs_ = np.unique(Fs); ls_ = -np.ones(len(VS), int); ls_[vs_] = np.arange(len(vs_))
    Psh = VS[vs_] + NS[vs_] * P["sh_off"]
    Fs = ls_[Fs]
    # shirt neckline at the collar base
    shirt_neck_z = n1[2] + 0.006
    Vs2, Fs2, _ = cut_mesh(Psh, Fs, Psh[:, 2] - (shirt_neck_z + 0.30 * (Psh[:, 1] - ny0)), np.zeros((len(Psh), 1)))
    bms = clean_bmesh(Vs2, Fs2)
    Vsh, Fsh, Esh, bnds = bm_arrays(bms)
    tabs, degs = neighbours(None, len(Vsh), edges=Esh)
    for it in range(3):
        Vsh = smooth_field(Vsh, tabs, degs, 1, 0.5, fixed=bnds); Vsh = S.push_out(Vsh, P["sh_off"])
    for v, p in zip(bms.verts, Vsh): v.co = Vector(p)
    mesh_sh = bpy.data.meshes.new("g_shirt"); bms.to_mesh(mesh_sh); bms.free()
    shirt = bpy.data.objects.new("g_shirt", mesh_sh); coll.objects.link(shirt)
    orient_outward(shirt); unwrap_metres(shirt)
    # collar: stand around the neck from the shirt neckline, then the fall turned down over it; open at the front (gap)
    ax = (n2 - n1) / np.linalg.norm(n2 - n1)
    phis = np.linspace(0, 2 * np.pi, P["sh_cols"], endpoint=False)
    gap = P["sh_collar_gap"]
    ring = []
    for ph in phis:
        d = np.array([math.sin(ph), -math.cos(ph), 0.0])              # ph = 0: front (-y), pi/2: left (+x)
        c = np.array([n1[0], n1[1], 0.0])
        zc = shirt_neck_z + 0.012 * (1 + math.cos(ph)) * 0.5 * -1 + 0.018 * (1 - math.cos(ph)) * 0.5
        c[2] = zc
        r = ray_radius(S.tree, c, d, 0.07, maxd=0.2)
        ring.append(c + d * (r + 0.004))
    ring = np.array(ring)
    keep = np.array([abs((ring[k][0] - n1[0])) > gap or ring[k][1] > ny0 for k in range(len(ring))])
    # rotate so that the opening is at the array ends
    order = np.roll(np.arange(len(ring)), -int(np.nonzero(~keep)[0][-1]) - 1) if (~keep).any() else np.arange(len(ring))
    order = [k for k in order if keep[k]]
    ringo = ring[order]; phio = phis[order]
    crow = []
    KS = 5
    for k in range(KS + 1):
        h = P["sh_collar_stand"] * k / KS
        pts = ringo + ax * h
        pts = S.push_out(pts, 0.0045 + 0.001 * k / KS, iters=2)
        crow.append(pts)
    topc = crow[-1]
    L_, Nn_, _, _ = nearest(S.tree, topc, 0.2)
    nout = Nn_ - ax * (Nn_ @ ax)[:, None]; nout /= np.linalg.norm(nout, axis=1, keepdims=True)
    crow.append(topc + nout * 0.0025 + ax * 0.0012)
    front_w = np.clip(1 - np.minimum(phio, 2 * np.pi - phio) / 1.2, 0, 1)        # 1 at the front points
    for k in range(1, 6):
        t = k / 5
        fall = topc + nout * (0.0045 + 0.012 * t * front_w)[:, None] - ax * P["sh_collar_fall"] * t
        fall = S.push_out(fall, 0.006 + 0.002 * t, iters=2)
        crow.append(fall)
    crow = np.array(crow)
    nrw, ncl = crow.shape[:2]
    Fco = [[i * ncl + j, (i + 1) * ncl + j, (i + 1) * ncl + j + 1, i * ncl + j + 1] for i in range(nrw - 1) for j in range(ncl - 1)]
    scollar = make_mesh_object("g_scollar", crow.reshape(-1, 3), Fco, coll)
    orient_outward(scollar); unwrap_metres(scollar)


    def build_cuff(side):
        H, E = J("hand_" + side), J("lowerarm_" + side)
        fdir = (H - E) / np.linalg.norm(H - E)
        nc, Mc = 8, 40; thc = 2 * np.pi * np.arange(Mc) / Mc
        c_start = H - P["cuff_len"] * fdir; c_end = H + P["cuff_past"] * fdir
        Cc = np.linspace(c_start, c_end, nc)
        n0 = np.array([0, -1.0, 0]); n0 -= fdir * n0.dot(fdir); n0 /= np.linalg.norm(n0); b0 = np.cross(fdir, n0)
        tree = bvh(VS, FS[(WARM[FS] > 0.6).all(1)])
        Rc = np.array([[ray_radius(tree, Cc[i], np.cos(t) * n0 + np.sin(t) * b0) for t in thc] for i in range(nc)])
        Rc = fill_radii(Rc)
        Rc = np.repeat(Rc[:nc - 2].max(0)[None, :], nc, 0)
        for _ in range(4): Rc = np.maximum(Rc, smooth_ring(Rc, 1))
        Rc = Rc + P["cuff_ease"]
        Vc_ = np.array([[Cc[i] + (np.cos(thc[k]) * n0 + np.sin(thc[k]) * b0) * Rc[i, k] for k in range(Mc)] for i in range(nc)])
        Vc_ = S.push_out(Vc_.reshape(-1, 3), 0.003).reshape(nc, Mc, 3)
        Fc_ = [[i * Mc + k, i * Mc + (k + 1) % Mc, (i + 1) * Mc + (k + 1) % Mc, (i + 1) * Mc + k] for i in range(nc - 1) for k in range(Mc)]
        ob = make_mesh_object("g_scuff_" + side, Vc_.reshape(-1, 3), Fc_, coll)
        orient_outward(ob); unwrap_metres(ob)
        return ob


    cuff_l, cuff_r = build_cuff("l"), build_cuff("r")
    tie = None
    if P["tie"]:
        # a four-in-hand tie: knot under the collar front, blade down the shirt to the button height, 1 mm over the shirt
        kz = shirt_neck_z - 0.005
        zz = np.linspace(kz, z_btn + 0.02, 40)
        TV = []
        for z_ in zz:
            t = (kz - z_) / (kz - zz[-1])
            hw = 0.018 + 0.026 * t ** 0.7
            row = []
            for u in np.linspace(-1, 1, 7):
                p = np.array([pel[0] + u * hw, ny0 - 0.3, z_])
                h = S.tree.ray_cast(Vector(p), Vector((0, 1, 0)), 0.6)
                q = np.array(h[0]) if h[0] is not None else p
                row.append(q + np.array([0, -1, 0]) * (P["sh_off"] + 0.0035 + 0.004 * (1 - abs(u))))
            TV.append(row)
        TV = np.array(TV); nrt, nct = TV.shape[:2]
        Ft = [[i * nct + j, i * nct + j + 1, (i + 1) * nct + j + 1, (i + 1) * nct + j] for i in range(nrt - 1) for j in range(nct - 1)]
        tie = make_mesh_object("g_tie", TV.reshape(-1, 3), Ft, coll); orient_outward(tie); unwrap_metres(tie)
    REPORT["shirt"] = dict(verts=len(mesh_sh.vertices), collar=[int(nrw), int(ncl)], tie=bool(tie))


# ================================================================== 6. buttons
def button_mesh(c, n, r=0.0085, h=0.0030, seg=20):
    n = np.asarray(n) / np.linalg.norm(n)
    a = np.cross(n, [0, 0, 1.0]); a = a if np.linalg.norm(a) > 1e-3 else np.cross(n, [0, 1.0, 0]); a /= np.linalg.norm(a); b = np.cross(n, a)
    Vb, Fb = [], []
    for ring_r, hh in ((r, -h / 2), (r, h / 2), (r * 0.85, h / 2 + 0.0006), (0.0, h / 2 + 0.0003)):
        for k in range(seg):
            t = 2 * np.pi * k / seg
            Vb.append(c + n * hh + (a * np.cos(t) + b * np.sin(t)) * ring_r)
    for rr in range(3):
        for k in range(seg):
            k1 = (k + 1) % seg
            Fb.append([rr * seg + k, rr * seg + k1, (rr + 1) * seg + k1, (rr + 1) * seg + k])
    Fb.append(list(range(seg))[::-1])
    return Vb, Fb


jv = np.array([v.co[:] for v in jacket.data.vertices])
btn_pos = np.array([pel[0] + 0.012, ny0 - 0.3, z_btn])
hh = S.tree.ray_cast(Vector(btn_pos), Vector((0, 1, 0)), 0.6)
L_, Nb, _, _ = nearest(TREE_J, np.array([hh[0]]) if hh[0] is not None else btn_pos[None], 0.2)
bn = Nb[0] if Nb[0] @ np.array([0, -1, 0]) > 0 else -Nb[0]
BUT = [(L_[0] + bn * 0.0018, bn, 0.0095)] + btn_l + btn_r
BV, BF = [], []
for c, n, r in BUT:
    v, f = button_mesh(np.asarray(c), n, r=r)
    off = len(BV); BV += v; BF += [[i + off for i in ff] for ff in f]
buttons = make_mesh_object("g_jbuttons", np.array(BV), BF, coll)

# ================================================================== 7. shoes (oxfords): offset shell of the foot + sole
log("shoes")
FOOT = S.desc("foot_l") | S.desc("foot_r")
wf = S.wsum(FOOT)
ank = J("foot_l")[2] + P["shoe_top_above_ankle"]
freg = (wf > 0.5) & (VS[:, 2] < ank)
tmf = freg[FS].all(1)
vf = np.nonzero(freg)[0]
SV, SF = [], []
for sgn in (1, -1):                           # per foot: convex hull of the foot + offset (toe box, flat sole), subdivided, held near the foot
    sel = vf[(VS[vf, 0] - pel[0]) * sgn > 0]
    pts = VS[sel] + NS[sel] * P["shoe_off"]
    bm = bmesh.new()
    for p_ in pts: bm.verts.new(p_)
    bmesh.ops.convex_hull(bm, input=bm.verts[:], use_existing_faces=False)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    for _ in range(3):
        bmesh.ops.subdivide_edges(bm, edges=[e_ for e_ in bm.edges if e_.calc_length() > 0.012], cuts=1, use_grid_fill=True)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.verts.ensure_lookup_table()
    Vh = np.array([v.co[:] for v in bm.verts])
    sd, Nn_ = S.signed(Vh, 0.2)
    far = sd > 2.4 * P["shoe_off"]
    Vh[far] -= Nn_[far] * (sd[far] - 2.4 * P["shoe_off"])[:, None] * 0.7
    Vh = S.push_out(Vh, P["shoe_off"])
    Vh[:, 2] = np.where(Vh[:, 2] < 0.012, Vh[:, 2] - P["shoe_sole"] * smoothstep(0.012, 0.0, Vh[:, 2]), Vh[:, 2])
    if DRESS:                                 # heels: the heel part of the sole drops by the heel height (the posed foot is pitched)
        heel_y = VS[sel, 1].max()             # back of the heel (+y)
        hw = smoothstep(heel_y - 0.075, heel_y - 0.035, Vh[:, 1]) * (Vh[:, 2] < 0.004)
        Vh[:, 2] -= P["heel"] * hw
    ids = {v: k for k, v in enumerate(bm.verts)}
    off = sum(len(x) for x in SV)
    SF += [[ids[v] + off for v in f.verts] for f in bm.faces]; SV.append(Vh)
    bm.free()
shoes = make_mesh_object("g_shoes", np.concatenate(SV), SF, coll)
orient_outward(shoes)

# ================================================================== 7b. socks (the trousers ride up when seated; the body is hidden under the suit in Unreal)
log("socks")
ls_ = (np.maximum(S.WLEG_L, S.WLEG_R) > 0.5) & (VS[:, 2] < J("calf_l")[2] - 0.10) & (VS[:, 2] > 0.035)
tms = ls_[FS].all(1)
Fk = FS[tms]; vk = np.unique(Fk); lk = -np.ones(len(VS), int); lk[vk] = np.arange(len(vk))
socks = None
if not DRESS:
    socks = make_mesh_object("g_socks", VS[vk] + NS[vk] * 0.0015, lk[Fk], coll)
    orient_outward(socks); unwrap_metres(socks)

# ================================================================== 8. skinning
log("weights")
EXC_ARMS = S.ARM_L | S.ARM_R
Wt_exact = skin_weights(S, trousers, exclude=EXC_ARMS, smooth=0)
Wt_smooth = skin_weights(S, trousers, exclude=EXC_ARMS, smooth=60)
zt = np.array([v.co.z for v in trousers.data.vertices])
mix = smoothstep(pel[2] - 0.02, z_crotch - 0.08, zt)[:, None]
apply_weights(S, trousers, Wt_exact * (1 - mix) + Wt_smooth * mix, arm)
EXC_J = (S.ARM_L | S.ARM_R) - {"upperarm_l", "upperarm_r"} - {n for n in S.BN if n.startswith("clavicle")}
Wj_s = skin_weights(S, jacket, exclude=EXC_J | S.LEG_L | S.LEG_R, smooth=20)
Wj_e = skin_weights(S, jacket, exclude=EXC_J, smooth=0)
zj = np.array([v.co.z for v in jacket.data.vertices])
mixj = smoothstep(n1[2] - 0.10, n1[2] - 0.03, zj)[:, None]             # exact at the neck (collar fit), smooth elsewhere
apply_weights(S, jacket, Wj_s * (1 - mixj) + Wj_e * mixj, arm)
def seam_weights(sl, W, n_rings=3):
    """the sleeve head takes the jacket's weights at the armhole (same deformation on both sides of the seam: no gap when the arm rises),
    blended back to the sleeve's own weights over the first rings"""
    Vj_ = np.array([v.co[:] for v in jacket.data.vertices]); Wj_ = np.zeros((len(Vj_), len(S.BN)))
    gi = {g.index: S.BI[g.name] for g in jacket.vertex_groups if g.name in S.BI}
    for v in jacket.data.vertices:
        for g_ in v.groups:
            if g_.group in gi: Wj_[v.index, gi[g_.group]] = g_.weight
    kd_ = KDTree(len(Vj_))
    for i, p_ in enumerate(Vj_): kd_.insert(p_, i)
    kd_.balance()
    Mc = P["s_cols"]; Vs_ = np.array([v.co[:] for v in sl.data.vertices])
    for i in range(len(Vs_)):
        ring_ = i // Mc
        if ring_ >= n_rings: continue
        j = kd_.find(Vs_[i])[1]
        a = 1.0 if ring_ == 0 else (1.0 - ring_ / n_rings)
        W[i] = a * Wj_[j] + (1 - a) * W[i]
    return W


apply_weights(S, sl_l, seam_weights(sl_l, skin_weights(S, sl_l, exclude=S.FINGERS | S.ARM_R, smooth=25)), arm)
apply_weights(S, sl_r, seam_weights(sl_r, skin_weights(S, sl_r, exclude=S.FINGERS | S.ARM_L, smooth=25)), arm)
apply_weights(S, lapels, skin_weights(S, lapels, exclude=EXC_J, smooth=30), arm)
if shirt: apply_weights(S, shirt, skin_weights(S, shirt, exclude=EXC_J, smooth=6), arm)
if scollar: apply_weights(S, scollar, skin_weights(S, scollar, exclude=EXC_J, smooth=40), arm)
if cuff_l: apply_weights(S, cuff_l, skin_weights(S, cuff_l, exclude=S.FINGERS | S.ARM_R, smooth=120), arm)
if cuff_r: apply_weights(S, cuff_r, skin_weights(S, cuff_r, exclude=S.FINGERS | S.ARM_L, smooth=120), arm)
if tie: apply_weights(S, tie, skin_weights(S, tie, exclude=EXC_J, smooth=20), arm)
Wsh = skin_weights(S, shoes, smooth=0)
apply_weights(S, shoes, Wsh, arm)
if socks: apply_weights(S, socks, skin_weights(S, socks, smooth=0), arm)
# buttons: rigid, weights of the nearest jacket / sleeve vertex
Wb = skin_weights(S, buttons, exclude=S.FINGERS, smooth=0)
nper = 80
for k in range(len(BUT)):
    Wb[k * nper:(k + 1) * nper] = Wb[k * nper:(k + 1) * nper].mean(0)
apply_weights(S, buttons, Wb, arm)

# ================================================================== 9. pins, contact zones (instrument, bench) over the animation
log("contacts")
bz = np.load(BENCH_NPZ); TREE_BENCH = bvh(bz["v"], bz["f"])
CLOTH = [trousers, jacket, sl_l, sl_r]
mins_i = {o.name: np.full(len(o.data.vertices), 9.0) for o in CLOTH}
mins_b = {o.name: np.full(len(o.data.vertices), 9.0) for o in CLOTH}
for f in range(0, N_ANIM, 25):
    sc.frame_set(f)
    Vi = world_verts(instr, evaluated=True); ti = bvh(Vi, tris_of(instr.data))
    for o in CLOTH:
        Pw = world_verts(o, evaluated=True)
        for tree, mins in ((ti, mins_i), (TREE_BENCH, mins_b)):
            L, N, Fi, D = nearest(tree, Pw, 0.03)
            sd = np.where(Fi >= 0, ((Pw - L) * N).sum(1), 9.0)
            mins[o.name] = np.minimum(mins[o.name], sd)
REPORT["contacts"] = {}
for o in CLOTH:
    tab, deg = neighbours(None, len(o.data.vertices), edges=mesh_edges(o))
    hard = (mins_i[o.name] < 0.0025) | (mins_b[o.name] < 0.004)
    soft = smooth_field(hard.astype(float), tab, deg, 4, 0.6)
    g0 = get_group(o, "goal")
    Vo = np.array([v.co[:] for v in o.data.vertices]); zz = Vo[:, 2]
    if o is trousers and DRESS:
        # round 2: the waistband ring pinned firmly (1 cm deeper) and the pin fading over d_band_fade below it, not stepping 1.0 -> 0.45 at
        # one row (that step made a fold line under the waistband of viola_right's skirt)
        zb = z_top - P["tr_band"] - 0.014
        g0 = np.where(zz >= zb, 1.0, 0.45 + 0.55 * smoothstep(zb - P["d_band_fade"], zb, zz))
        g0 = np.where(zz > z_crotch, g0, np.minimum(g0, 0.14))
    elif o is trousers:
        g0 = np.where(zz >= z_top - P["tr_band"] - 0.004, 1.0, np.where(zz > z_crotch, 0.45, 0.14))
    elif o is jacket:
        dn = np.min(np.linalg.norm(Vo[:, None, :] - neck_loop[0][None, ::3, :], axis=2), 1)
        da = np.minimum(np.min(np.linalg.norm(Vo[:, None, :] - arm_l_loop[0][None, ::2, :], axis=2), 1),
                        np.min(np.linalg.norm(Vo[:, None, :] - arm_r_loop[0][None, ::2, :], axis=2), 1))
        g0 = np.full(len(zz), 0.30)
        g0 = np.maximum(g0, 1 - smoothstep(0.03, 0.06, np.where(zz > z_vtop, dn, 9.0)))        # neckline / collar band
        g0 = np.maximum(g0, 1 - smoothstep(0.6 * P["j_front_pin"], P["j_front_pin"], np.where(zz > z_btn - 0.02, dn, 9.0)))   # under the lapels
        g0 = np.maximum(g0, 1 - smoothstep(0.010, 0.035, da))                                  # armhole seams (sleeves pinned there too)
        g0 = np.maximum(g0, 0.85 * (1 - smoothstep(0.0, 0.05, np.abs(zz - z_btn))) * (np.abs(Vo[:, 0] - pel[0]) < 0.05))   # button
        g0 = np.where((zz > ua_l[2] - 0.03), np.maximum(g0, 0.7), g0)                           # shoulders keep their padding
        if DRESS:
            g0 = np.where(zz < z_jhem + 0.035, 1.0, g0)                                          # waist seam under the skirt band
    goal = np.maximum(g0, np.clip(soft * 1.6, 0, 1))
    goal[hard] = 1.0
    set_group(o, "goal", goal)
    set_group(o, "nocoll", (goal >= 0.999).astype(float))
    REPORT["contacts"][o.name] = dict(instrument=int((mins_i[o.name] < 0.006).sum()), bench=int((mins_b[o.name] < 0.005).sum()),
                                      verts=len(goal), pinned=int((goal >= 0.999).sum()))
log("contacts", REPORT["contacts"])

# ================================================================== 10. colliders
log("colliders")
skin_ob = make_mesh_object("c_skin", VS, FS, coll_c)
set_weights(skin_ob, S.W, S.BN); armature_mod(skin_ob, arm)
for o, nm in ((trousers, "c_trousers"), (jacket, "c_jacket"), (shirt, "c_shirt")):
    if o is None: continue
    c = o.copy(); c.data = o.data.copy(); c.name = nm
    coll_c.objects.link(c)
    for g_ in ("goal", "shrink", "nocoll"):
        if c.vertex_groups.get(g_): c.vertex_groups.remove(c.vertex_groups[g_])
for o in coll_c.objects: o.hide_render = True

# ================================================================== 11. shift the animation by T0, rest -> seated transition in front
log("transition")
def shift_action(ob, dt):
    for fc in fcurves_of(ob.animation_data.action):
        for kp in fc.keyframe_points:
            kp.co.x += dt; kp.handle_left.x += dt; kp.handle_right.x += dt
log("shifted actions", shift_all_actions(T0))      # rig, source rig, a keyed instrument / bow ([motion] bakes)
for fc in fcurves_of(arm.animation_data.action):
    path = fc.data_path; ix = fc.array_index
    if not path.startswith("pose.bones"): continue
    v0 = fc.evaluate(T0)
    rest = 1.0 if (path.endswith("rotation_quaternion") and ix == 0) or path.endswith("scale") else 0.0
    fc.keyframe_points.insert(0, rest, options={"FAST"})
    fc.keyframe_points.insert(T_POSE, v0, options={"FAST"})
    for kp in fc.keyframe_points:
        if kp.co.x <= T_POSE + 1e-3:
            kp.interpolation = "BEZIER"; kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
    fc.update()
sc.frame_start = 0; sc.frame_end = T0 + N_ANIM - 1
sc.render.fps = FPS; sc.render.fps_base = 1.0
sc.frame_set(T0)

# ================================================================== 12. preview materials, export config, save, QA
col = SPEC.get("preview", {})
M_SUIT = pmat("M_suit_wool", tuple(col.get("suit", (0.012, 0.012, 0.013))), 0.62, sheen=0.3)
M_BAND = pmat("M_trouser_band", tuple(col.get("suit", (0.012, 0.012, 0.013))), 0.6, sheen=0.3)
M_SHIRT = pmat("M_shirt", tuple(col.get("shirt", (0.015, 0.015, 0.016))), 0.5, sheen=0.2)
M_TIE = pmat("M_tie", tuple(col.get("tie", (0.03, 0.025, 0.02))), 0.4)
M_BTN = pmat("M_button", (0.01, 0.01, 0.01), 0.25)
M_SHOE = pmat("M_shoe_leather", (0.008, 0.008, 0.008), 0.28)
M_SOCK = pmat("M_sock", (0.010, 0.010, 0.011), 0.7, sheen=0.3)
for o, ms in ((trousers, [M_SUIT, M_BAND]), (jacket, [M_SUIT]), (sl_l, [M_SUIT]), (sl_r, [M_SUIT]), (lapels, [M_SUIT]), (shirt, [M_SHIRT]),
              (scollar, [M_SHIRT]), (cuff_l, [M_SHIRT]), (cuff_r, [M_SHIRT]), (buttons, [M_BTN]), (shoes, [M_SHOE]), (socks, [M_SOCK])) + (((tie, [M_TIE]),) if tie else ()):
    if o is None: continue
    o.data.materials.clear()
    for m in ms: o.data.materials.append(m)
    for p in o.data.polygons: p.use_smooth = True
if DRESS:
    EXPORT = {"sim": ["g_dskirt", "g_bodice", "g_jsleeve_l", "g_jsleeve_r"],
              "solid": {"g_bodice": 0.0008, "g_dskirt": 0.0008, "g_jsleeve_l": 0.0008, "g_jsleeve_r": 0.0008, "g_lapels": 0.0012},
              "solid_apply": ["g_lapels"],
              "groups": {"bodice": ["g_bodice", "g_lapels", "g_jbuttons"], "dsleeves": ["g_jsleeve_l", "g_jsleeve_r"], "dskirt": ["g_dskirt"]},
              "check": ["g_bodice", "g_dskirt", "g_jsleeve_l", "g_jsleeve_r", "g_lapels"]}
else:
    EXPORT = {"sim": ["g_trousers", "g_jacket", "g_jsleeve_l", "g_jsleeve_r"],
          "solid": {"g_jacket": 0.0014, "g_trousers": 0.0009, "g_jsleeve_l": 0.0012, "g_jsleeve_r": 0.0012, "g_lapels": 0.0016,
                    "g_scollar": 0.0009, "g_scuff_l": 0.0010, "g_scuff_r": 0.0010},
          "solid_apply": ["g_lapels", "g_scollar", "g_scuff_l", "g_scuff_r"],
          "groups": {"jacket": ["g_jacket", "g_lapels", "g_jbuttons"], "jsleeves": ["g_jsleeve_l", "g_jsleeve_r"],
                     "shirt": ["g_shirt", "g_scollar", "g_scuff_l", "g_scuff_r", "g_socks"] + (["g_tie"] if tie else []), "trousers": ["g_trousers"]},
          "check": ["g_jacket", "g_trousers", "g_jsleeve_l", "g_jsleeve_r", "g_lapels", "g_scollar"]}
REPORT["export"] = EXPORT
REPORT["objects"] = {o.name: len(o.data.vertices) for o in coll.objects}
bpy.ops.wm.save_as_mainfile(filepath=GARMENT_BLEND, compress=False)
json.dump(REPORT, open(os.path.join(WORK, "work", "garments.json"), "w"), indent=1, default=float)
log("saved", GARMENT_BLEND, REPORT["objects"])
if not NORENDER:
    import bl_cloth_qa
    bl_cloth_qa.render_set("build", frames=[0, T0, T0 + 761], with_cloth=False, only=["front", "q3l", "side_l", "back", "torso"])
log("BUILD DONE")
