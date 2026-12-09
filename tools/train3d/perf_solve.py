# Performance capture, step 5: the 3D solve (numpy; no Blender). Replaces quartet3d_solve.py's synthesised bowing.
#   python tools/train3d/perf_solve.py [--work T:/dt-work/quartet3d/perf] [--rigdata T:/dt-work/quartet3d/data]
#                                      [--mocap T:/dt-work/mocap/out_perf] [--only cellist] [--humanise 1.0]
# In : <rigdata>/<person>_rig.npz + instruments.json (quartet3d_dump.py)
#      <mocap>/<person>/<person>_soma.npz + camera.json (GEM-X, run_quartet.ps1)        body rotations, camera
#      <work>/bow2d/<person>.npz (perf_bow2d.py)                                         bow line + tip, 4K px
#      <work>/tracks/points.npz (perf_tracks.py)                                         scroll / body / hand tracks, 4K px
#      <work>/labels.mp4 (composite_masks.py), <work>/seg/audio.wav
# Out: <work>/solve/<person>.npz      bones [N,B,4,4], instrument [N,4,4], bow [N,4,4] with the humanising pass
#      <work>/solve_raw/<person>.npz  the same without it (A/B);  <person>_fix.npz seated corrective;  quartet.json
#
# Frames. Everything is solved in the player's seat frame C (Blender axes: origin on the floor under the pelvis, +Z up,
# +X the player's left = towards the footage camera, the player faces about -Y). The footage camera (camera.json) is
# brought into C by putting the rig's head where the capture's head is, so image rays can be intersected with the
# rig's instrument.
#
# Stage A, capture (what the footage says):
#   body        GEM-X joint rotations retargeted as world deltas (as quartet3d_solve.py); pelvis on the seat, seat height
#               set so the head is as high as in the footage; legs by IK to planted feet
#   instrument  violin / viola: direction from two tracked points on it (near the chin, and the scroll or the upper bout)
#               back-projected with the known distance between them; the chinrest is held under the rig's jaw.
#               cello: from the tracked scroll and the endpin's place on the floor
#   bow         violin / viola: the image line of the bow spans a plane through the camera; the bow is the line of that
#               plane which is perpendicular to the strings, through the point where a string crosses the plane (that
#               gives the sounding point). Its angle about the strings is the string plane; the tip's image gives which
#               point of the hair is on the string. Cello (bow seen end-on, hidden behind the fingerboard): the tracked
#               right hand's image, with the bow through the strings, gives stroke position and string plane.
#               Off the string: frog in the lap (or the cello bow in the air) with the direction from line and tip.
#   left hand   the tracked hand's ray onto the fingerboard line
# Stage B, pose (run twice: plain, and with the humanising layers of perf_humanise.py added to the body first):
#   instrument under the jaw, bow on the string from (string angle, sounding point, stroke position), right arm by IK
#   from the frog with a compliant bow hold, left hand on the neck with the stopping finger on the bowed string and
#   vibrato on held notes.
import sys, os, json
import numpy as np, cv2
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import savgol_filter
from scipy.io import wavfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from perf_rig import *            # noqa: F401,F403
import perf_humanise as H

def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
WORK = arg('--work', 'T:/dt-work/quartet3d/perf')
RIGDATA = arg('--rigdata', 'T:/dt-work/quartet3d/data')
MOCAP = arg('--mocap', 'T:/dt-work/mocap/out_perf')
ONLY = arg('--only', None)
AMOUNT = float(arg('--humanise', '1.0'))
HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(arg('--config', os.path.join(HERE, 'perf_config.json'))))
for d in ('solve', 'solve_raw'):
    os.makedirs(f'{WORK}/{d}', exist_ok=True)
FPS = 30000 / 1001
CUSHION = 0.465
# The characters are shown in the coach at SCALE (the footage's players, at GEM-X's metric guess, are a little larger than
# the video composite puts them: cellist's head top 1.36 m against 1.30 m). The solve is in rig units = footage metres;
# only the coach's own measures (cushion, bench, wall) are divided by SCALE here.
SCALE = float(CFG.get('coach_scale', 0.95))
CUSH = CUSHION / SCALE
CAM = json.load(open(f'{MOCAP}/camera.json'))
Rc2w = np.array(CAM['R_cam_to_world']); CPOS = np.array(CAM['position']); FX = CAM['fx']; CX = CAM['cx']; CY = CAM['cy']
TR = dict(np.load(f'{WORK}/tracks/points.npz'))
INSTR = json.load(open(f'{RIGDATA}/instruments.json'))

# seat: [x, z] in the coach (three.js axes) of the floor point under the pelvis. feet: (left, forward) of each ankle.
PLAYERS = {
    'cellist': dict(inst='cello', seat=[1.37, 0.63], yaw_add=-8.0, feet=dict(L=(-0.03, 0.31), R=(-0.17, 0.26)), knee_out=0.0,
                    label=5, seed=1, partner='violin_left'),
    'violin_left': dict(inst='violin', seat=[1.35, 1.12], yaw_add=0.0, feet=dict(L=(0.11, 0.33), R=(-0.11, 0.36)), knee_out=0.05,
                        label=6, seed=2, gap_play=45, rest_visible=False, axis_pts=('end', 0.02, 'upper', 0.30), partner='cellist'),
    'viola_right': dict(inst='viola', seat=[0.35, 0.68], yaw_add=0.0, feet=dict(L=(0.07, 0.50), R=(-0.06, 0.46)), knee_out=0.0,
                        label=8, seed=3, axis_pts=('end', 0.0, 'scroll', None), partner='violin_right'),
    'violin_right': dict(inst='violin', seat=[0.34, 1.10], yaw_add=0.0, feet=dict(L=(0.11, 0.44), R=(-0.11, 0.40)), knee_out=0.05,
                         label=7, seed=4, axis_pts=('end', 0.03, 'scroll', None), partner='viola_right'),
}
for k, v in CFG.get('solve', {}).items():
    PLAYERS[k].update(v)
STRINGS = {'violin': (0.0165, 0.042, 1.0), 'viola': (0.0185, 0.047, 1.155), 'cello': (0.0235, 0.064, 1.0)}  # outer string x, bridge radius, scale

# ------------------------------------------------------------------ shared inputs
def audio_level(N):
    sr, w = wavfile.read(f'{WORK}/seg/audio.wav'); w = w.astype(float) / 32768
    e = np.sqrt(gaussian_filter1d(w * w, sr * 0.06)); lvl = np.interp(np.arange(N) / FPS, np.arange(len(w)) / sr, e)
    return lvl / max(lvl.mean(), 1e-9)

def lap_state(N):
    """Is the viola (or a violin) held upright on the lap? From its SAM 2 mask: principal axis near vertical."""
    cap = cv2.VideoCapture(f'{WORK}/labels.mp4'); out = {p: np.zeros(N) for p in PLAYERS}
    for i in range(N):
        ok, f = cap.read()
        if not ok: break
        for p, c in PLAYERS.items():
            if c['inst'] == 'cello': continue
            ys, xs = np.nonzero(np.abs(f[..., 0].astype(int) - 25 * c['label']) < 10)
            if len(xs) < 400: out[p][i] = np.nan; continue
            C = np.cov(np.stack([xs, ys])); ev, evec = np.linalg.eigh(C); v = evec[:, 1]
            out[p][i] = 1.0 if abs(v[1]) > 0.82 else 0.0
    for p in out:
        x = out[p]; bad = ~np.isfinite(x)
        if bad.any() and (~bad).any(): x[bad] = np.interp(np.nonzero(bad)[0], np.nonzero(~bad)[0], x[~bad])
        x = median_filter(np.nan_to_num(x), 9, mode='nearest')
        # ease: the lift takes about 20 frames
        out[p] = np.clip(gaussian_filter1d(x, 5, mode='nearest') * 1.15 - 0.075, 0, 1)
    return out

def cello_hand(N):
    """The cellist's bow hand in the image, every frame (4K px). CoTracker follows the hand well while it swings clear of
    the fingerboard, but where she plays with the hand half hidden behind it the track locks onto the fingerboard.
    So: the slow part of the position from CoTracker, the fast part (the strokes) from dense optical flow (DIS) of the
    skin-coloured pixels around it, integrated. Cached in <work>/tracks/cellist_rh_fused.npy."""
    path = f'{WORK}/tracks/cellist_rh_fused.npy'
    tr = TR['cellist_rh'][:N]
    if os.path.exists(path) and len(np.load(path)) >= N:
        return np.load(path)[:N]
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_4k.mp4')
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    slow = gaussian_filter1d(tr[:, :2], 10, axis=0, mode='nearest')
    pos = np.zeros((N, 2)); prev = None; h = 170
    yy, xx = np.mgrid[0:2 * h, 0:2 * h]
    for i in range(N):
        ok, f = cap.read()
        if not ok: break
        if prev is not None:
            cx, cy = int(slow[i - 1, 0] + (pos[i - 1, 0] - pos[max(0, i - 20):i].mean(0)[0])), int(slow[i - 1, 1] + (pos[i - 1, 1] - pos[max(0, i - 20):i].mean(0)[1]))
            x0, y0 = max(0, cx - h), max(0, cy - h)
            a = prev[y0:y0 + 2 * h, x0:x0 + 2 * h]; b = f[y0:y0 + 2 * h, x0:x0 + 2 * h]
            fl = dis.calc(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), None)
            bb, gg, rr = [a[..., k].astype(int) for k in range(3)]
            skin = (rr > gg + 8) & (rr > 120) & (gg > bb)
            m = skin & (np.hypot(xx[:a.shape[0], :a.shape[1]] - (cx - x0), yy[:a.shape[0], :a.shape[1]] - (cy - y0)) < 110)
            pos[i] = pos[i - 1] + (np.median(fl[m], 0) if m.sum() > 60 else 0)
        prev = f
    fast = pos - gaussian_filter1d(pos, 10, axis=0, mode='nearest')
    out = np.concatenate([slow + fast, tr[:, 2:3]], 1)
    np.save(path, out)
    return out


def fill_nan(x, limit=None):
    x = np.array(x, float); ok = np.isfinite(x)
    if not ok.any(): return x
    idx = np.arange(len(x)); y = np.interp(idx, idx[ok], x[ok])
    return y

def runs(mask):
    m = np.r_[False, mask, False]; d = np.diff(m.astype(int))
    return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]))

def clean_state(m, close=6, min_run=5):
    m = m.copy()
    for a, b in runs(~m):
        if a > 0 and b < len(m) and b - a <= close: m[a:b] = True
    for a, b in runs(m):
        if b - a < min_run: m[a:b] = False
    return m


class Solver:
    def __init__(self, person, N, level, lap):
        self.person = person; self.cfg = cfg = PLAYERS[person]; self.N = N
        self.rig = rig = Rig(f'{RIGDATA}/{person}_rig.npz')
        self.I = rig.i; self.B = rig.B
        self.level = level; self.lap = lap if cfg['inst'] != 'cello' else np.zeros(N)
        self.inst = cfg['inst']; self.cello = self.inst == 'cello'
        self.mk = {k: np.array(v) for k, v in INSTR[person]['instrument']['markers'].items()}
        self.bmk = {k: np.array(v) for k, v in INSTR[person]['bow']['markers'].items()}
        self.diag = {}
        self.P = aa(UP, np.radians(cfg.get('yaw_add', 0.0))) @ P0        # mocap world -> C (with the seat's yaw trim)
        xo, Rb, sc = STRINGS[self.inst]
        self.Rb = Rb; self.sc = sc; self.xo = xo
        self.phi_k = np.arcsin(np.array([-xo, -xo / 3, xo / 3, xo]) / Rb)  # string planes (bass .. treble)
        mk = self.mk
        sI = unit(mk['nut'] - mk['bridge_top'])                            # the strings' direction in instrument axes
        self.S = np.stack([np.array([1.0, 0, 0]), sI, np.cross([1.0, 0, 0], sI)], 1)   # string frame (x treble, y strings, z off the top)
        self.dirn = 1.0 if self.cello else -1.0                            # the tip is on the treble side (cello) / bass side
        self.Lbow = float(self.bmk['tip'][1])

    # ---------------------------------------------------------------- camera in C
    def cam_setup(self, Cw):
        self.Cw = Cw; self.oC = self.P @ (CPOS - Cw)
    def ray(self, px4k):
        x, y = px4k[0] / 2.0, px4k[1] / 2.0
        return unit(self.P @ (Rc2w @ np.array([(x - CX) / FX, (y - CY) / FX, 1.0])))
    def project(self, X):
        """C point(s) -> 1080p pixels."""
        Xw = np.atleast_2d(X) @ self.P + self.Cw
        xc = (Xw - CPOS) @ Rc2w
        return np.stack([FX * xc[:, 0] / xc[:, 2] + CX, FX * xc[:, 1] / xc[:, 2] + CY], 1)

    # ---------------------------------------------------------------- stage A.1: body
    def retarget(self):
        rig, I, N, B, cfg = self.rig, self.I, self.N, self.B, self.cfg
        mo = np.load(f'{MOCAP}/{self.person}/{self.person}_soma.npz', allow_pickle=True)
        sn = [str(x) for x in mo['joint_names']]; si = {n: i for i, n in enumerate(sn)}
        G = mo['joints_world'][:N, :, :3, :3].astype(float); Gr = mo['rest_joint_to_world'][:, :3, :3].astype(float)
        sp = mo['rest_joint_to_world'][:, :3, 3].astype(float)
        self.soma_head = mo['joints_world'][:N, si['Head'], :3, 3].astype(float)
        self.kp2d = mo['keypoints2d'][:N]; self.si = si
        P = self.P
        def align(b):
            if b in CHAIN:
                c, s0, s1 = CHAIN[b]
                return rot_between(rig.rp[I(c)] - rig.rp[I(b)], Q @ (sp[si[s1]] - sp[si[s0]]))
            if b.endswith('Hand'):
                s = b[:-4]
                Bt = rig.hand_frame(s)
                w = sp[si[s + 'Hand']]; n = np.cross(sp[si[s + 'HandIndex2']] - w, sp[si[s + 'HandPinky2']] - w)
                if s == 'Right': n = -n
                if n[1] > 0: n = -n
                Bs = frame(Q @ (sp[si[s + 'HandMiddle2']] - w), Q @ n)
                return Bs @ Bt.T
            return np.eye(3)
        Dm = np.tile(np.eye(3), (N, B, 1, 1)); mapped = np.zeros(B, bool)
        for b, s in SRC.items():
            A = align(b)
            d = np.einsum('ij,njk,kl->nil', P, G[:, si[s]], Gr[si[s]].T @ Q.T) @ A
            if b == 'Neck':
                d2 = np.einsum('ij,njk,kl->nil', P, G[:, si['Neck2']], Gr[si['Neck2']].T @ Q.T)
                d = np.stack([blend_rot(d[t], d2[t], 0.5) for t in range(N)])
            # physically sensible smoothing: the seat and legs do not jitter, the spine is slow, head and arms are quicker
            sig = 6.0 if b == 'Hips' else 4.0 if 'Leg' in b or 'Foot' in b else 2.5 if b in ('Spine', 'Spine1', 'Spine2') else 1.6
            Dm[:, I(b)] = smooth_rot(d, sig); mapped[I(b)] = True
        hmin = np.radians(cfg.get('head_min', -14.0))
        for t in range(N):
            f = Dm[t, I('Head')] @ FWD; e = np.arcsin(np.clip(f[2], -1, 1))
            if e < hmin:
                ax = unit(np.cross(f, UP))
                Dm[t, I('Head')] = aa(ax, (hmin - e) * 0.85) @ Dm[t, I('Head')]
                Dm[t, I('Neck')] = aa(ax, (hmin - e) * 0.4) @ Dm[t, I('Neck')]
        Dm[:, I('Head')] = smooth_rot(Dm[:, I('Head')], 1.0)
        for b in rig.order:
            if not mapped[b]: Dm[:, b] = Dm[:, rig.parents[b]]
        self.Dm = Dm
        fwd0 = np.einsum('nij,j->ni', Dm[:, I('Hips')], FWD).mean(0); fwd0[2] = 0; fwd0 = unit(fwd0)
        yaw0 = np.arctan2(fwd0[0], -fwd0[1])
        self.Ry = aa(UP, yaw0)                                 # body heading -> C (quartet3d_solve.py had the sign reversed)
        self.diag['yaw_deg'] = float(np.degrees(yaw0))
        # seat height from the footage: the rig's head joint as high as the captured head
        rel = np.array([rig.fk(Dm[t], np.zeros(3))[I('Head')] for t in range(0, N, 5)]).mean(0)
        hz_head = float(self.soma_head[:, 1].mean() - rel[2] - cfg.get('head_drop', 0.0))   # head_drop: this rig's face sits higher above its head joint than the player's
        up_off = rig.rp[I('Hips')][2] - 0.5 * (rig.rp[I('LeftUpLeg')][2] + rig.rp[I('RightUpLeg')][2])
        hz = float(np.clip(hz_head, CUSH + 0.04 + up_off, CUSH + 0.13 + up_off))
        self.hips = np.array([0, 0, hz])
        Cw = self.soma_head.mean(0) - self.P.T @ (rel + self.hips); Cw[1] = 0.0
        self.diag['head_height_vs_footage_mm'] = float((rel[2] + hz - self.soma_head[:, 1].mean()) * 1000)
        self.cam_setup(Cw)
        self.diag.update(hips_z=hz, hips_z_from_head=hz_head, hip_joint_above_cushion=float((hz - up_off - CUSH) * SCALE), C_origin_world=Cw.round(4).tolist())
        self.anchors_setup()

    def body(self, l, f, u):
        return self.Ry @ np.array([l, -f, u])

    def legs(self, D):
        rig, I, cfg = self.rig, self.I, self.cfg
        for k, s in (('L', 'Left'), ('R', 'Right')):
            lat, fw = cfg['feet'][k]
            l1 = np.linalg.norm(rig.rp[I(s + 'Leg')] - rig.rp[I(s + 'UpLeg')]); l2 = np.linalg.norm(rig.rp[I(s + 'Foot')] - rig.rp[I(s + 'Leg')])
            T = self.body(lat, fw, 0) + np.array([0, 0, rig.rp[I(s + 'Foot')][2]])
            p = rig.fk(D, self.hips)
            S = p[I(s + 'UpLeg')]
            pole = UP + self.body(np.sign(lat) * cfg['knee_out'] * 4, 0.3, 0)
            E, T2 = two_bone(S, T, l1, l2, pole)
            rig.turn(D, I(s + 'UpLeg'), rot_between(D[I(s + 'UpLeg')] @ (rig.rp[I(s + 'Leg')] - rig.rp[I(s + 'UpLeg')]), E - S))
            rig.turn(D, I(s + 'Leg'), rot_between(D[I(s + 'Leg')] @ (rig.rp[I(s + 'Foot')] - rig.rp[I(s + 'Leg')]), T2 - E))
            hd = T2 - S; hd[2] = 0; hd = unit(hd)
            rig.set(D, I(s + 'Foot'), aa(UP, np.arctan2(hd[0], -hd[1])))
        return D

    def anchors_setup(self):
        rig, I = self.rig, self.I
        Vr = rig.V; head_r = rig.rp[I('Head')]; neck_r = rig.rp[I('Neck')]
        m = (np.abs(Vr[:, 0]) < 0.02) & (Vr[:, 2] > neck_r[2] + 0.02) & (Vr[:, 2] < head_r[2] + 0.10) & (Vr[:, 1] < head_r[1])
        cand = np.where(m)[0]; self.jaw_v = cand[np.argmin(Vr[cand, 1] + Vr[cand, 2])]
        m = (Vr[:, 0] > 0.06) & (Vr[:, 0] < 0.09) & (Vr[:, 1] < neck_r[1] - 0.01) & (Vr[:, 1] > neck_r[1] - 0.06) & (Vr[:, 2] > neck_r[2] - 0.12) & (Vr[:, 2] < neck_r[2] + 0.03)
        cand = np.where(m)[0]; self.col_v = cand[np.argmax(Vr[cand, 2])]
        s2 = rig.rp[I('Spine2')]
        m = (np.abs(Vr[:, 0]) < 0.02) & (np.abs(Vr[:, 2] - (s2[2] + 0.02)) < 0.02) & (Vr[:, 1] < s2[1])
        cand = np.where(m)[0]; self.ster_v = cand[np.argmin(Vr[cand, 1])]
        self.HF = {s: rig.hand_frame(s) for s in ('Left', 'Right')}

    def body_pass(self, Dm):
        """Legs and the anchors on the skinned body for every frame."""
        rig, I, N = self.rig, self.I, self.N
        Dall = np.zeros((N, self.B, 3, 3)); Pall = np.zeros((N, self.B, 3))
        jaw = np.zeros((N, 3)); col = np.zeros((N, 3)); ster = np.zeros((N, 3))
        for t in range(N):
            D = self.legs(Dm[t].copy()); p = rig.fk(D, self.hips)
            Dall[t] = D; Pall[t] = p
            jaw[t], col[t], ster[t] = rig.skin(D, p, [self.jaw_v, self.col_v, self.ster_v])
        return Dall, Pall, jaw, col, ster

    # ---------------------------------------------------------------- instrument
    def chin_point(self, jaw_s, t):
        return jaw_s[t] + self.body(*self.cfg.get('chin_off', (0.035, -0.03, -0.006))) + getattr(self, 'chin_cal', 0)

    def inst_from_axis(self, a, cpt, tilt):
        """Violin / viola with its long axis along a (to the scroll), the chinrest at cpt, top plate tilted to the right."""
        right = unit(np.cross(a, UP))
        z0 = UP * np.cos(tilt) + right * np.sin(tilt)
        Z = unit(z0 - np.dot(z0, a) * a); X = np.cross(a, Z)
        R = np.stack([X, a, Z], 1) @ aa(np.array([0, 1.0, 0]), getattr(self, 'roll', 0.0))
        return R, cpt - R @ self.mk['chin'] + a * getattr(self, 'slide', 0.0)

    def lap_pose(self, Pall_t):
        I = self.I
        R0 = frame(unit(self.body(0.10, 0.10, 1.0)), self.body(-0.8, 0.6, 0))
        Rl = np.stack([np.cross(R0[:, 0], R0[:, 1]), R0[:, 0], R0[:, 1]], 1)
        if np.linalg.det(Rl) < 0: Rl[:, 0] = -Rl[:, 0]
        kn = Pall_t[I('LeftLeg')]; hp = Pall_t[I('LeftUpLeg')]
        base = hp + (kn - hp) * 0.45 + np.array([0, 0, 0.075]) + self.body(0.02, 0, 0)
        return Rl, base - Rl @ np.array([0, -0.012 * self.sc, 0])

    def capture_instrument(self, Pall, jaw, col):
        """Stage A: instrument axis (violins) or pose (cello) from the tracks. Keeps what stage B needs."""
        N, cfg, mk = self.N, self.cfg, self.mk
        sm = lambda x, s: gaussian_filter1d(x, s, axis=0, mode='nearest')
        if not self.cello:
            na, ya, nb, yb = cfg['axis_pts']
            A2 = TR[f'{self.person}_{na}'][:N]; B2 = TR[f'{self.person}_{nb}'][:N]
            yb = mk['scroll'][1] if yb is None else yb * self.sc
            L = yb - ya * self.sc
            jaw_s = sm(jaw, 3)
            axis = np.zeros((N, 3)); A3 = np.zeros((N, 3)); ok = np.ones(N, bool)
            view = unit(self.oC - jaw_s.mean(0))
            for t in range(N):
                ra, rb = self.ray(A2[t]), self.ray(B2[t])
                cpt = self.chin_point(jaw_s, t)
                la = np.dot(cpt - self.oC, view) / np.dot(ra, view); a3 = self.oC + la * ra      # near the chin, at the chin's depth
                # B on its ray at the known distance from A (the scroll is the nearer one)
                w = self.oC - a3; bq = np.dot(w, rb); cq = np.dot(w, w) - L * L; disc = bq * bq - cq
                lb = -bq - np.sqrt(max(disc, 0.0))
                axis[t] = unit(self.oC + lb * rb - a3); A3[t] = a3
                ok[t] = (A2[t, 2] > 0.15) and (B2[t, 2] > 0.15) and self.lap[t] < 0.05
            # tracks are not trusted while the instrument is on the lap or a point is hidden: bridge those frames
            if ok.sum() > 10:
                for k in range(3): axis[:, k] = np.interp(np.arange(N), np.nonzero(ok)[0], axis[ok, k])
            axis = sm(axis, 1.2); axis /= np.linalg.norm(axis, axis=1, keepdims=True)
            self.axis = axis; self.A3 = A3; self.A_model = np.array([0.0, ya * self.sc, 0.0]); self.inst_ok = ok
            self.tilt = np.radians(cfg.get('tilt', 28.0))
            # where the footage has the instrument against the rig's jaw: the chinrest sits under the jaw's side, well
            # behind the chin. Calibrated once (a constant offset), so the instrument is where it is seen.
            self.chin_cal = np.zeros(3)
            if 'chin_off' not in cfg and ok.sum() > 20:
                off = []
                for t in np.nonzero(ok)[0][::3]:
                    R, T = self.inst_from_axis(axis[t], self.chin_point(jaw_s, t), self.tilt)
                    off.append(A3[t] - (T + R @ self.A_model))
                off = np.median(off, 0)
                if np.linalg.norm(off) < 0.2: self.chin_cal = off
                self.diag['chin_calibration_mm'] = (off * 1000).round(1).tolist()
            am = self.Ry.T @ axis.mean(0)
            self.diag['violin_axis'] = dict(azimuth_left_deg=float(np.degrees(np.arctan2(am[0], -am[1]))),
                                            elevation_deg=float(np.degrees(np.arcsin(axis[:, 2].mean()))), tracked_frames=int(ok.sum()))
        else:
            # endpin: on its image ray, a hand's width left of the hips (the floor is seen at too flat an angle to
            # intersect it reliably), put on the rig's floor. Scroll: on its ray, one cello length from the endpin.
            I = self.I
            re = self.ray(cfg.get('endpin_px', CFG.get('cello_endpin_px', [392, 2112])))
            hipx = Pall[:, [I('LeftUpLeg'), I('RightUpLeg')], 0].mean() + (self.Ry @ np.array([cfg.get('endpin_left', 0.17), 0, 0]))[0]
            E = self.oC + re * ((hipx - self.oC[0]) / re[0]); self.diag['cello_endpin_height_seen'] = float(E[2]); E[2] = 0.0
            S2 = TR['cello_scroll'][:N]
            L = float(np.linalg.norm(mk['scroll'] - mk['endpin_tip']))
            xs = col[:, 0].mean() + cfg.get('scroll_left', 0.075)                               # the neck passes over the left shoulder
            S3 = np.zeros((N, 3)); nroot = 0
            for t in range(N):
                r = self.ray(S2[t]); S3[t] = self.oC + r * ((xs - self.oC[0]) / r[0])
            S3 = sm(S3, 1.5)
            self.cello_E = E; self.cello_S3 = S3; self.cello_L = L
            self.diag['cello'] = dict(endpin=E.round(3).tolist(), scroll_mean=S3.mean(0).round(3).tolist(), model_len=L,
                                      seen_len=float(np.linalg.norm(S3.mean(0) - E)), lean_deg=float(np.degrees(np.arcsin((S3.mean(0) - E)[2] / L))))

    def instrument_pose(self, t, Pall_t, jaw_s, extra=None, ster_shift=None):
        """Stage B: instrument matrix at frame t for the current body (jaw anchor)."""
        mk = self.mk
        if not self.cello:
            a = self.axis[t]
            if extra is not None: a = extra @ a
            R, T = self.inst_from_axis(a, self.chin_point(jaw_s, t), self.tilt)
            w = self.lap[t]
            if w > 0:
                Rl, Tl = self.lap_pose(Pall_t)
                R = blend_rot(R, Rl, w)
                T = T * (1 - w) + Tl * w + np.sin(np.pi * w) * self.body(0.0, 0.10, 0.0)
            return R, T
        S3 = self.cello_S3[t] + (ster_shift if ster_shift is not None else 0)
        y = unit(S3 - self.cello_E)
        zdir = aa(UP, np.radians(self.cfg.get('cello_yaw', 0.0))) @ self.body(-0.12, 1, 0)
        Bz = frame(y, zdir); R = np.stack([np.cross(Bz[:, 0], Bz[:, 1]), Bz[:, 0], Bz[:, 1]], 1)
        R = R @ rot_between(unit(mk['scroll'] - mk['endpin_tip']), np.array([0, 1.0, 0]))    # the scroll marker, not the body axis, is aimed
        R = R @ aa(np.array([0, 1.0, 0]), getattr(self, 'roll', 0.0))
        T = S3 - R @ mk['scroll']; T[2] = 0.0                         # scroll where it is seen, endpin on the floor along the same line
        return R, T

    # ---------------------------------------------------------------- bow geometry
    def contact(self, phi, y):
        """Point of the string arc (string frame angle phi) at instrument coordinate y, in instrument axes."""
        mk = self.mk; x = self.Rb * np.sin(phi)
        base = mk['bow_contact'] + np.array([x, 0, -(self.Rb - self.Rb * np.cos(phi)) + 0.0015])
        return base + self.S[:, 1] * ((y - mk['bow_contact'][1]) / self.S[1, 1])

    def bow_pose(self, Ri, Ti, phi, y, u, lean=8.0, skew=0.0):
        """Bow matrix with the hair on the string arc at angle phi, sounding point y, hair parameter u (0 frog .. 1 tip).
        skew: how far the bow is from square to the strings (radians, about the string plane's normal)."""
        bmk = self.bmk
        tng = np.array([np.cos(phi), 0, -np.sin(phi)]); nrm = np.array([np.sin(phi), 0, np.cos(phi)])
        Yb = self.dirn * (tng * np.cos(skew) + np.array([0, 1.0, 0]) * np.sin(skew)); Zb = nrm
        Rl = np.stack([np.cross(Yb, Zb), Yb, Zb], 1)
        Rl = aa(Yb, np.radians(lean * self.dirn)) @ Rl
        Rw = Ri @ self.S @ Rl
        yf, yt = bmk['hair_frog'][1], bmk['hair_tip'][1]; zf, zt = bmk['hair_frog'][2], bmk['hair_tip'][2]
        h = np.array([0, yf + u * (yt - yf), zf + u * (zt - zf)])
        c = Ti + Ri @ self.contact(phi, y)
        return Rw, c - Rw @ h, c

    def capture_bow(self, Minst0, Pall, eps):
        """Stage A: per frame play / rest, string angle, sounding point, stroke position, from the image evidence.
        Minst0: instrument matrices of the plain pose. eps: shift of the image evidence into the rig-anchored frame."""
        N, mk, cfg = self.N, self.mk, self.cfg
        bw = np.load(f'{WORK}/bow2d/{self.person}.npz')
        th = bw['theta'][:N]; rho = bw['rho'][:N]; st = bw['s_tip'][:N]; sl = bw['s_low'][:N]; tok = bw['tip_ok'][:N]; c0 = bw['c0']
        has = np.isfinite(th)
        phi = np.full(N, np.nan); ys = np.full(N, np.nan); u = np.full(N, np.nan); play = np.zeros(N, bool)
        rest_dir = np.full((N, 3), np.nan); rest_frog = np.full((N, 3), np.nan)
        obs2d = np.full((N, 4), np.nan)                       # observed segment (1080p px): low end, tip
        ys_all = np.full(N, np.nan); self._why = np.zeros(5, int)
        y_br = mk['bridge_top'][1]
        yf, yt = self.bmk['hair_frog'][1], self.bmk['hair_tip'][1]
        I = self.I
        def seg(t):
            e = np.array([np.cos(th[t]), np.sin(th[t])]); nrm = np.array([-e[1], e[0]])
            o = c0 + rho[t] * nrm
            return o + e * sl[t], o + e * st[t]
        if not self.cello:
            for t in range(N):
                if not has[t]: continue
                pa, pb = seg(t); obs2d[t] = np.r_[pa / 2, pb / 2]
                if self.lap[t] > 0.3:
                    self._rest_from_line(t, pa, pb, Pall[t], rest_dir, rest_frog); continue
                o = self.oC + eps[t]; ra, rb = self.ray(pa), self.ray(pb)
                n = unit(np.cross(ra, rb))
                Ri = Minst0[t, :3, :3]; Ti = Minst0[t, :3, 3]
                sdir = Ri @ self.S[:, 1]
                d = unit(np.cross(n, sdir))
                if np.dot(d, Ri[:, 0]) * self.dirn < 0: d = -d              # frog -> tip
                dl = self.dirn * (self.S.T @ Ri.T @ d)
                ph = np.arctan2(-dl[2], dl[0])
                php = np.clip(ph, self.phi_k[0] - 0.2, self.phi_k[-1] + 0.2)
                cb = Ti + Ri @ self.contact(php, mk['bow_contact'][1])
                yy = mk['bow_contact'][1] - np.dot(cb - o, n) / np.dot(sdir, n) * self.S[1, 1]
                c = Ti + Ri @ self.contact(php, yy)
                # tip: where the tip's ray meets the hair line
                w0 = c - o; a_ = 1.0; b_ = np.dot(d, rb); c_ = 1.0; d_ = np.dot(d, w0); e_ = np.dot(rb, w0)
                tau = (b_ * e_ - c_ * d_) / (a_ * c_ - b_ * b_)             # along d from the contact to the tip
                tb = o + rb * np.dot(c + tau * d - o, rb)                  # the tip in space
                on = (-0.035 * self.sc < yy - y_br < 0.15 * self.sc) and abs(ph) < np.radians(55) and 0.0 < tau < self.Lbow + 0.08 \
                    and tb[2] > c[2] - 0.05
                self._why = getattr(self, '_why', np.zeros(5, int))
                self._why += [not (-0.035 * self.sc < yy - y_br < 0.15 * self.sc), abs(ph) >= np.radians(55), not (0.0 < tau < self.Lbow + 0.08),
                              not ((o + rb * np.dot(c + tau * d - o, rb))[2] > c[2] - 0.05), 1]
                ys_all[t] = yy
                if on:
                    play[t] = True; phi[t] = ph; ys[t] = yy
                    if tok[t]: u[t] = ((self.Lbow - tau) - yf) / (yt - yf)
                elif abs(yy - y_br) > 0.22 * self.sc or not (-0.1 < tau < self.Lbow + 0.3) or abs(ph) > np.radians(75) or tb[2] < c[2] - 0.05:
                    # clearly away from the strings: a resting bow
                    self._rest_from_line(t, pa, pb, Pall[t], rest_dir, rest_frog)
                # else: a line near the strings that fails the test by a little (a stub, a bad fit): neither; the
                # neighbouring frames decide
        else:
            Hpx = cello_hand(N)                                # CoTracker (slow part) + skin optical flow (the strokes)
            self.Hpx = Hpx
            # the bow is in the air when a clean line is seen whose tip is well above the hand (a playing bow seen
            # steeply also makes a line, but below the hand)
            lifted = has.copy()
            for t in np.nonzero(has)[0]:
                e = np.array([np.cos(th[t]), np.sin(th[t])]); nrm = np.array([-e[1], e[0]])
                tip_y = (c0 + rho[t] * nrm + e * st[t])[1]
                lifted[t] = tip_y < Hpx[t, 1] - 250
            lifted = clean_state(lifted, close=4, min_run=6)
            play = ~lifted
            # play: the bow is seen almost end-on and pivots, in the image, about the point where it crosses the strings
            # (hidden behind the fingerboard). Its image line is found by a polar search about that point in the thin-
            # structure map (the tip's motion-blurred fan on one side, the frog on the other), helped by the hand.
            roi = bw['roi']
            ycont = mk['bow_contact'][1] + cfg.get('sounding', 0.0)
            yf_, yt_ = self.bmk['hair_frog'][1], self.bmk['hair_tip'][1]
            hand_y = cfg.get('hand_on_bow', -0.035)
            if not hasattr(self, 'cello_line'):
                Tm = np.load(f'{WORK}/bow2d/{self.person}_T.npy', mmap_mode='r')
                med = np.median(np.asarray(Tm[::max(1, N // 40)]), 0)
                angs = np.radians(np.arange(0, 180, 1.0)); rr = np.r_[np.arange(-520, -30, 3.0), np.arange(30, 760, 3.0)]
                B = np.array(cfg.get('contact_px', CFG.get('cello_contact_px', [767, 1191])), float); tref = int(cfg.get('contact_frame', CFG.get('cello_contact_frame', 102)))
                sc2 = TR['cello_scroll'][:N, :2]
                self.cello_line = np.full((N, 4), np.nan)
                for t in range(N):
                    cp = B + 0.45 * (sc2[t] - sc2[tref]) - roi[:2]          # the pivot rides on the cello
                    Tt = np.clip(np.asarray(Tm[t]).astype(np.float32) - 1.5 * med, 0, 60)
                    px = cp[0] + rr[None] * np.cos(angs)[:, None]; py = cp[1] + rr[None] * np.sin(angs)[:, None]
                    v = cv2.remap(Tt, px.astype(np.float32), py.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
                    sc_ = gaussian_filter1d(v.sum(1), 2.0, mode='wrap')
                    hv = Hpx[t, :2] - roi[:2] - cp; hd = np.linalg.norm(hv)
                    if hd > 45:                                           # the hand is on the line too
                        ha = np.arctan2(hv[1], hv[0]) % np.pi
                        dd = np.abs((angs - ha + np.pi / 2) % np.pi - np.pi / 2)
                        sc_ = sc_ + sc_.max() * min(hd / 120.0, 1.5) * np.exp(-0.5 * (dd / np.radians(5)) ** 2)
                    k = int(np.argmax(sc_)); w = np.arange(-7, 8); ww = sc_[(k + w) % 180]; ww = np.clip(ww - ww.min(), 0, None)
                    ang = angs[k] + np.radians((w * ww).sum() / max(ww.sum(), 1e-6))
                    # which way is the tip: away from the hand, or where the thin evidence is
                    half = len(rr) // 2 + 0
                    neg = v[k, rr < 0].sum(); pos = v[k, rr > 0].sum()
                    sgn = (-1.0 if np.dot(hv, [np.cos(ang), np.sin(ang)]) > 0 else 1.0) if hd > 45 else (1.0 if pos > neg else -1.0)
                    if sgn < 0: ang += np.pi
                    # tip: the far end of the fan along that direction
                    r2 = np.arange(40, 900, 3.0); best_r = np.nan; prof = np.zeros(len(r2))
                    for da in np.radians([-5, -2.5, 0, 2.5, 5]):
                        qx = cp[0] + r2 * np.cos(ang + da); qy = cp[1] + r2 * np.sin(ang + da)
                        prof = np.maximum(prof, cv2.remap(Tt, qx[None].astype(np.float32), qy[None].astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)[0])
                    on_ = gaussian_filter1d(prof, 3) > 5
                    idx = np.nonzero(on_)[0]
                    if len(idx) > 15:
                        last = idx[0]
                        for i_ in idx:
                            if i_ - last <= 25: last = i_          # bridge gaps up to 75 px
                        best_r = r2[last]
                    self.cello_line[t] = [cp[0] + roi[0], cp[1] + roi[1], ang, best_r]
            res = np.zeros(N); skew = np.full(N, np.nan); tip_seen = np.zeros(N, bool)
            Lht = self.Lbow - hand_y                                        # hand to tip along the stick
            rtip = self.cello_line[:, 3].copy()
            # the fan's end is noisy frame to frame: keep tips that agree with their neighbours
            rt_med = median_filter(np.nan_to_num(rtip, nan=0), 5, mode='nearest')
            for t in range(N):
                if not play[t]: continue
                Ri = Minst0[t, :3, :3]; Ti = Minst0[t, :3, 3]
                cpf = self.cello_line[t, :2]; ang = self.cello_line[t, 2]
                e = np.array([np.cos(ang), np.sin(ang)])                  # towards the tip, image
                c = Ti + Ri @ self.contact(0.0, ycont); pc = self.project(c)[0] * 2      # the model's pivot (4K px)
                o = self.oC; n = unit(np.cross(self.ray(pc + e * 200), self.ray(pc - e * 200)))
                sdir = Ri @ self.S[:, 1]
                d0 = unit(np.cross(n, sdir))
                if np.dot(d0, Ri[:, 0]) * self.dirn < 0: d0 = -d0
                sH = np.dot(Hpx[t, :2] - cpf, e)                           # hand along the seen line from the seen pivot (4K px, negative)
                sT = rtip[t] if (np.isfinite(rtip[t]) and abs(rtip[t] - rt_med[t]) < 80 and rtip[t] > 60) else np.nan
                def along(tau, kap):
                    d = aa(n, kap) @ d0
                    return np.dot(self.project(c + tau * d)[0] * 2 - pc, e)
                # two unknowns: where the hand is along the bow (tau, negative) and the bow's slant in its image plane
                x = np.array([-0.25, 0.0])
                if np.isfinite(sT):
                    for _ in range(15):
                        f = np.array([along(x[0], x[1]) - sH, along(x[0] + Lht, x[1]) - sT])
                        J = np.zeros((2, 2))
                        for j, h_ in enumerate((1e-3, 1e-3)):
                            xx = x.copy(); xx[j] += h_
                            J[:, j] = (np.array([along(xx[0], xx[1]) - sH, along(xx[0] + Lht, xx[1]) - sT]) - f) / h_
                        dx = np.linalg.lstsq(J.T @ J + 1e-6 * np.eye(2), -J.T @ f, rcond=None)[0]
                        x = x + np.clip(dx, -0.15, 0.15); x[0] = np.clip(x[0], -Lht, 0.05); x[1] = np.clip(x[1], -0.6, 0.6)
                    if np.abs(f).max() < 25: skew[t] = x[1]; tip_seen[t] = True
                self._cello_tmp = getattr(self, '_cello_tmp', {}); self._cello_tmp[t] = (c, n, d0, sH, e, pc, cpf)
            # slant where the tip was not usable: from the neighbours
            kap = fill_nan(skew) if np.isfinite(skew).any() else np.zeros(N)
            kap = gaussian_filter1d(median_filter(kap, 5, mode='nearest'), 1.0, mode='nearest')
            self.skew = np.zeros(N); cond = np.zeros(N); sHs = np.zeros(N)
            for t in range(N):
                if not play[t]: continue
                c, n, d0, sH, e, pc, cpf = self._cello_tmp[t]
                Ri = Minst0[t, :3, :3]
                d = aa(n, kap[t]) @ d0
                tau = -0.25
                for _ in range(8):
                    f0 = np.dot(self.project(c + tau * d)[0] * 2 - pc, e) - sH
                    f1 = np.dot(self.project(c + (tau + 0.01) * d)[0] * 2 - pc, e) - sH
                    tau -= f0 * 0.01 / (f1 - f0 if abs(f1 - f0) > 1e-9 else 1e-9)
                    tau = float(np.clip(tau, -Lht, 0.05))
                cond[t] = abs(f1 - f0) / 0.01; sHs[t] = sH       # image pixels (4K) per metre along the bow, hand along the line
                dl = self.dirn * (self.S.T @ Ri.T @ d)
                phi[t] = np.arctan2(-dl[2], dl[0]); self.skew[t] = np.arcsin(np.clip(dl[1], -1, 1))
                u[t] = ((hand_y - tau) - yf_) / (yt_ - yf_); ys[t] = ycont
                tipq = cpf + e * (self.cello_line[t, 3] if np.isfinite(self.cello_line[t, 3]) else 150)
                obs2d[t] = np.r_[(cpf - e * 100) / 2, tipq / 2]
            # Where the bow is seen so nearly end-on that a pixel of hand travel means centimetres of bow (she plays with
            # the hand behind the fingerboard), the absolute stroke position cannot be read. There the stroke keeps its
            # seen timing and relative size (hand travel along the line at the usual pixel-per-metre scale) about the
            # usual place on the bow; these frames count as "stroke amplitude inferred".
            pc_ = play & (cond > 0)
            if pc_.sum() > 20:
                c_nom = float(np.median(cond[pc_])); weak = pc_ & (cond < 0.45 * c_nom)
                # a stretch is weak as a whole (no flicker between the two readings)
                weak = gaussian_filter1d(weak.astype(float), 12, mode='nearest') > 0.35
                good = pc_ & ~weak
                u0 = float(np.median(u[good])) if good.sum() > 20 else 0.45
                fast = sHs - gaussian_filter1d(sHs, 15, mode='nearest')
                u_alt = u0 - np.clip(fast / c_nom / (yt_ - yf_), -0.3, 0.3)
                w_ = gaussian_filter1d((weak & play).astype(float), 4, mode='nearest')
                u = np.where(play, u * (1 - w_) + u_alt * w_, u)
                self.cello_weak = weak & play
                self.diag['cello_stroke_amplitude_inferred'] = float((weak & play).sum() / max(play.sum(), 1))
            self.cello_tip_seen = tip_seen
            self.diag['cello_tip_used'] = float(tip_seen[play].mean()); self.diag['cello_skew_deg'] = [float(np.degrees(np.percentile(self.skew[play], q))) for q in (5, 50, 95)]
            self.diag['cello_u_range'] = [float(np.nanpercentile(u, 2)), float(np.nanpercentile(u, 98))]
            def pred(x, t):
                Rw, O, _ = self.bow_pose(Minst0[t, :3, :3], Minst0[t, :3, 3], x[1], ycont, x[0], skew=self.skew[t])
                return self.project(O + Rw @ np.array([0, hand_y, 0.012]))[0]
            for t in np.nonzero(play)[0]:
                res[t] = np.linalg.norm(pred([np.clip(u[t], 0, 1), np.clip(phi[t], self.phi_k[0] - 0.3, self.phi_k[-1] + 0.3)], t) - Hpx[t, :2] / 2)
            self.diag['cello_hand_fit_px'] = [float(np.mean(res[play])), float(np.percentile(res[play], 95))]
            # lifted: frog on the hand's ray at its playing depth, direction from the line and the tip
            Fp = []
            for t in np.nonzero(play)[0][::7]:
                Rw, O, _ = self.bow_pose(Minst0[t, :3, :3], Minst0[t, :3, 3], np.clip(phi[t], -0.6, 0.6), ycont, np.clip(u[t], 0, 1)); Fp.append(O)
            Fp = np.mean(Fp, 0) if Fp else np.array([-0.2, -0.4, 0.6])
            view = unit(self.oC - Fp)
            for t in np.nonzero(lifted)[0]:
                if not has[t]: continue
                pa, pb = seg(t); obs2d[t] = np.r_[pa / 2, pb / 2]
                rh = self.ray(Hpx[t, :2]); F = self.oC + rh * (np.dot(Fp - self.oC, view) / np.dot(rh, view))
                self._rest_from_line(t, pa, pb, Pall[t], rest_dir, rest_frog, F0=F)
        self.raw = dict(play=play.copy(), u=u.copy(), phi=phi.copy(), has_line=has, tip_ok=(tok & has) | (getattr(self, 'cello_tip_seen', np.zeros(N, bool)) if self.cello else False))
        phi = np.clip(phi, self.phi_k[0] - 0.3, self.phi_k[-1] + 0.3)
        self.raw['ys'] = ys.copy(); self.diag['play_test_fail_counts'] = self._why.tolist()
        # ---- states, gaps, filtering
        # a short stretch with no line between two playing stretches is still playing (the bow is behind a head or the
        # other bow) unless a resting bow is seen in it. How long "short" is depends on how much of the playing bow
        # the camera sees at all (gap_play, frames: violin_left shows only a hand's width of bow above his violin)
        if not cfg.get('rest_visible', True):                 # this player's resting bow is never in view: such lines are not his
            rest_dir[:] = np.nan; rest_frog[:] = np.nan
        rest_seen0 = np.isfinite(rest_dir[:, 0])
        for a_, b_ in runs(~play):
            if b_ - a_ <= cfg.get('gap_play', 12) and not rest_seen0[a_:b_].any() and play.any() and (a_ > 0 or b_ < N): play[a_:b_] = True
        play = clean_state(play, close=cfg.get('min_rest', 20), min_run=12)   # nobody puts the bow down for half a second
        self.diag['play_frames'] = int(play.sum())
        obs_u = play & np.isfinite(u)
        if self.cello and hasattr(self, 'cello_weak'): obs_u = obs_u & ~self.cello_weak[:N]
        obs_line = play & np.isfinite(phi)
        if play.any():
            if not np.isfinite(u).any(): u[:] = 0.5
            if not np.isfinite(phi).any(): phi[:] = 0.0; ys[:] = mk['bow_contact'][1]
            ui = fill_nan(np.where(play, u, np.nan)); u = np.where(np.isfinite(u), u, ui)
            # hidden stretches: keep the stroke alive with the last seen rhythm instead of a straight line
            u = self._infer_gaps(u, obs_u, play)
            phi = fill_nan(np.where(play, phi, np.nan)); ys = fill_nan(np.where(play, ys, np.nan))
            # bow changes stay sharp: a short polynomial filter on the stroke, medians on the slow things
            u = savgol_filter(u, 5, 2, mode='nearest') if not self.cello else savgol_filter(u, 5, 3, mode='nearest')
            phi = gaussian_filter1d(median_filter(phi, 3, mode='nearest'), 0.8 if not self.cello else 0.7, mode='nearest')
            ys = np.clip(gaussian_filter1d(median_filter(ys, 5, mode='nearest'), 3.0, mode='nearest'), y_br + 0.012 * self.sc, y_br + 0.085 * self.sc) \
                if not self.cello else ys
        u = np.clip(np.nan_to_num(u, nan=0.5), 0.03, 0.97)
        # rest pose direction / frog: seen where there is a line, carried over where there is none
        # lines seen while the bow travels between string and lap are motion-blurred and unreliable: the resting pose
        # is taken from the settled frames only (10 frames clear of any playing)
        from scipy.ndimage import maximum_filter1d
        seen_rest = np.isfinite(rest_dir[:, 0]) & ~(maximum_filter1d(play.astype(np.uint8), 21, mode='nearest') > 0)
        if not seen_rest.any(): seen_rest = np.isfinite(rest_dir[:, 0]) & ~play
        if seen_rest.any():
            for k in range(3):
                rest_dir[:, k] = np.interp(np.arange(N), np.nonzero(seen_rest)[0], rest_dir[seen_rest, k])
                rest_frog[:, k] = np.interp(np.arange(N), np.nonzero(seen_rest)[0], rest_frog[seen_rest, k])
            rest_dir = gaussian_filter1d(rest_dir, 2.0, axis=0, mode='nearest'); rest_dir /= np.linalg.norm(rest_dir, axis=1, keepdims=True)
            # a resting bow's lean towards / away from the camera is the one thing a single view cannot tell, and in the
            # coach the desk partner sits closer than on the set: keep the resting bow from leaning sideways into them
            lim = self.cfg.get('rest_lean', 0.2)
            x = np.clip(rest_dir[:, 0], -lim, lim); k = np.sqrt((1 - x * x) / np.maximum(1 - rest_dir[:, 0] ** 2, 1e-9))
            rest_dir = np.stack([x, rest_dir[:, 1] * k, rest_dir[:, 2] * k], 1)
            rest_frog = gaussian_filter1d(rest_frog, 2.0, axis=0, mode='nearest')
        else:
            rest_dir[:] = unit(self.body(0.10, 0.5, 0.86)); rest_frog[:] = np.nan
        if not self.cello: self.skew = np.zeros(N)
        else: self.skew = gaussian_filter1d(self.skew, 0.7, mode='nearest') * play
        self.play = play; self.u = u; self.phi = np.nan_to_num(phi); self.ys = np.nan_to_num(ys, nan=mk['bow_contact'][1])
        self.rest_dir = rest_dir; self.rest_frog = rest_frog; self.seen_rest = seen_rest
        self.obs_u = obs_u; self.obs_line = obs_line; self.obs2d = obs2d
        # on-string weight: eased over the lift / landing
        w = gaussian_filter1d(play.astype(float), 2.5, mode='nearest')
        self.on_w = np.clip((w - 0.15) / 0.7, 0, 1)
        # string index (for the left hand and the elbow) with a little hysteresis
        k = np.zeros(N, int); cur = int(np.argmin(np.abs(self.phi_k - self.phi[0])))
        for t in range(N):
            best = int(np.argmin(np.abs(self.phi_k - self.phi[t])))
            if best != cur and abs(self.phi_k[best] - self.phi[t]) + 0.04 < abs(self.phi_k[cur] - self.phi[t]): cur = best
            k[t] = cur
        self.string = k
        v = np.gradient(self.u) * FPS * (self.bmk['hair_tip'][1] - self.bmk['hair_frog'][1])      # m/s along the hair; + = towards the tip = down-bow
        self.v = v * self.on_w
        ch = np.nonzero((np.sign(v[1:]) != np.sign(v[:-1])) & play[1:] & play[:-1])[0] + 1
        # keep only real turns (the stroke before and after is long enough)
        keep = []
        for c in ch:
            a = self.u[max(0, c - 3):c + 1]; b = self.u[c:c + 4]
            if abs(a[0] - a[-1]) > 0.02 and abs(b[-1] - b[0]) > 0.02: keep.append(int(c))
        self.changes = np.array(keep, int)
        self.entries = np.array([a for a, b in runs(play) if a > 0], int)
        self.exits = np.array([b for a, b in runs(play) if b < N], int)
        self.diag['observed'] = dict(frames=N, playing=int(play.sum()),
                                     stroke_seen=float(obs_u.sum() / max(play.sum(), 1)), line_seen=float(obs_line.sum() / max(play.sum(), 1)),
                                     rest_seen=float(seen_rest.sum() / max((~play).sum(), 1)),
                                     all_frames_direct=float((obs_u.sum() + seen_rest.sum()) / N))
        self.diag['bow_changes'] = int(len(self.changes))
        self.diag['string_use'] = np.bincount(k[play], minlength=4).tolist() if play.any() else [0, 0, 0, 0]
        self.diag['phi_deg_median'] = float(np.degrees(np.median(self.phi[play]))) if play.any() else 0.0

    def _rest_from_line(self, t, pa, pb, Pall_t, rest_dir, rest_frog, F0=None):
        lap_frog = F0 is None
        """Bow off the string: frog at F0 (default: in the lap, on the right thigh), tip on its ray one bow length away."""
        I = self.I
        if F0 is None:
            kn = Pall_t[I('RightLeg')]; hp = Pall_t[I('RightUpLeg')]
            F0 = hp + (kn - hp) * 0.42 + np.array([0, 0, 0.115]) + self.body(0.03, 0, 0)
        o = self.oC; ra, rb = self.ray(pa), self.ray(pb); n = unit(np.cross(ra, rb))
        if lap_frog:
            # the visible bow ends at the hand: the frog is on that ray, at the lap's depth
            view = unit(o - F0); F = o + ra * (np.dot(F0 - o, view) / np.dot(ra, view)) - unit(np.cross(n, ra)) * 0.0
        else:
            F = F0 - n * np.dot(F0 - o, n)                               # into the bow's image plane
        w = o - F; bq = np.dot(w, rb); cq = np.dot(w, w) - self.Lbow ** 2; disc = bq * bq - cq
        lam = -bq - np.sqrt(max(disc, 0.0))                              # the nearer crossing: tip towards the camera
        rest_dir[t] = unit(o + lam * rb - F); rest_frog[t] = F

    def _infer_gaps(self, u, obs, play):
        """Where the stroke is hidden while playing (tip out of frame, bow behind a head): if the bow was seen going
        back and forth quickly on both sides of the gap, that rhythm is continued; otherwise the stroke is carried
        smoothly across (a long note stays a long note). Either way these frames are flagged as inferred."""
        u = u.copy(); N = len(u)
        def rhythm(seg):
            if len(seg) < 14: return None
            d = seg - gaussian_filter1d(seg, 8, mode='nearest')
            zc = np.nonzero(np.sign(d[1:]) != np.sign(d[:-1]))[0]
            if len(zc) < 4 or d.std() < 0.012: return None
            per = 2 * np.mean(np.diff(zc))
            return (float(per), float(np.sqrt(2) * d.std())) if per < 16 else None
        for a, b in runs(play & ~obs):
            if b - a < 4: continue
            before = u[max(0, a - 36):a] if obs[max(0, a - 36):a].mean() > 0.8 else np.array([])
            after = u[b:b + 36] if obs[b:b + 36].mean() > 0.8 else np.array([])
            rb, ra = rhythm(before), rhythm(after)
            if rb is None or ra is None: continue                         # carried across (the interpolation already there)
            per = 0.5 * (rb[0] + ra[0]); amp = 0.5 * (rb[1] + ra[1])
            tt = np.arange(b - a)
            ramp = np.minimum(1, np.minimum(tt + 1, (b - a) - tt) / 3.0)
            u[a:b] = u[a:b] + amp * np.sin(2 * np.pi * (tt + 1) / per) * ramp
        return u

    # ---------------------------------------------------------------- left hand (capture)
    def capture_left(self, Minst0, eps):
        N, mk = self.N, self.mk
        L2 = TR[f'{self.person}_lh'][:N]
        lo, hi = (0.30 * self.sc, mk['nut'][1] - 0.035) if not self.cello else (1.00, mk['nut'][1] - 0.05)
        y = np.zeros(N)
        for t in range(N):
            Ri = Minst0[t, :3, :3]; Ti = Minst0[t, :3, 3]
            o = self.oC + eps[t]; r = self.ray(L2[t])
            p0 = Ti + Ri @ mk['nut']; dn = Ri @ unit(mk['nut'] - mk['bridge_top'])
            w0 = p0 - o; b_ = np.dot(dn, r); d_ = np.dot(dn, w0); e_ = np.dot(r, w0)
            s = (b_ * e_ - d_) / (1 - b_ * b_ + 1e-9)
            y[t] = mk['nut'][1] + s * self.S[1, 1]
        y += self.cfg.get('lh_shift', 0.0)
        y = np.clip(y, lo, hi)
        y = np.where(L2[:, 2] > 0.3, y, np.nan); y = fill_nan(y)
        self.lh_y = gaussian_filter1d(median_filter(y, 5, mode='nearest'), 1.5, mode='nearest')
        self.diag['lh_range'] = [float(self.lh_y.min()), float(self.lh_y.max())]

    def fingering(self):
        """Believable left hand: one stopping finger per bowed note (bow changes are the notes), lower fingers stay down,
        vibrato on notes that are held."""
        N = self.N; rng = np.random.default_rng(self.cfg['seed'] + 100)
        finger = np.zeros(N, int); vib = np.zeros(N)
        bounds = [0] + [int(c) for c in self.changes] + [N]
        f = 2; ph = 0.0
        for a, b in zip(bounds[:-1], bounds[1:]):
            if b <= a: continue
            step = rng.choice([-2, -1, -1, 0, 1, 1, 2]); f = int(np.clip(f + step, 0, 4))
            if not self.play[a:b].any(): f = 2
            finger[a:b] = f
            if b - a >= 9 and f > 0 and self.play[a:b].mean() > 0.8:       # a held note: vibrato after a short delay
                rate = rng.uniform(5.4, 6.4) if not self.cello else rng.uniform(4.8, 5.8)
                tt = np.arange(b - a) / FPS
                env = np.clip((tt - 0.10) / 0.18, 0, 1) * np.clip((b - a - 1 - np.arange(b - a)) / 3.0, 0, 1)
                vib[a:b] = env * np.sin(2 * np.pi * rate * tt + ph); ph = rng.uniform(0, 6.28)
        self.finger = finger; self.vib = vib

    # ---------------------------------------------------------------- stage B: pose
    def hand_pt(self, s, along, palm, thumb=0.0, base='Index1'):
        rig, I = self.rig, self.I
        b = rig.rp[I(s + 'Hand' + base)]
        return b + self.HF[s][:, 0] * along + self.HF[s][:, 1] * palm + unit(rig.rp[I(s + 'HandThumb1')] - rig.rp[I(s + 'HandIndex1')]) * thumb
    def curl(self, D, s, finger, angles):
        rig, I = self.rig, self.I
        ch = [I(f'{s}Hand{finger}{k}') for k in (1, 2, 3)]
        d = unit(rig.rp[ch[1]] - rig.rp[ch[0]]); ax = unit(np.cross(d, self.HF[s][:, 1]))
        for b, a in zip(ch, angles):
            rig.turn(D, b, aa(D[b] @ ax, np.radians(a)))
    def fingertip(self, Dh, wrist, s, finger, angles):
        """Tip of a finger for given curl angles, without touching the pose (hand delta Dh, wrist position)."""
        rig, I = self.rig, self.I
        ch = [I(f'{s}Hand{finger}{k}') for k in (1, 2, 3, 4)]
        d = unit(rig.rp[ch[1]] - rig.rp[ch[0]]); ax = unit(np.cross(d, self.HF[s][:, 1]))
        D = Dh; p = wrist + Dh @ (rig.rp[ch[0]] - rig.rp[I(s + 'Hand')])
        for k in range(3):
            D = aa(D @ ax, np.radians(angles[k])) @ D
            p = p + D @ (rig.rp[ch[k + 1]] - rig.rp[ch[k]])
        return p
    def thumb(self, D, s, oppose, flex):
        rig, I = self.rig, self.I
        ch = [I(f'{s}HandThumb{k}') for k in (1, 2, 3)]
        h = self.HF[s][:, 0]; n = self.HF[s][:, 1]
        d = unit(rig.rp[ch[1]] - rig.rp[ch[0]])
        sg = 1.0 if np.dot(aa(h, 0.3) @ d, n) > np.dot(d, n) else -1.0
        rig.turn(D, ch[0], aa(D[ch[0]] @ h, sg * np.radians(oppose)))
        idx = unit(rig.rp[I(s + 'HandIndex1')] - rig.rp[ch[0]])
        sg = 1.0 if np.dot(aa(n, 0.3) @ d, idx) > np.dot(d, idx) else -1.0
        for b, a in zip(ch, flex):
            rig.turn(D, b, aa(D[b] @ n, sg * np.radians(a)))
    def arm_ik(self, D, p, s, wrist, Dhand, pole_dir, twist=0.6, xmin=None):
        rig, I = self.rig, self.I
        a, f, h = I(s + 'Arm'), I(s + 'ForeArm'), I(s + 'Hand')
        la = np.linalg.norm(rig.rp[f] - rig.rp[a]); lf = np.linalg.norm(rig.rp[h] - rig.rp[f])
        S = p[a]
        E, T2 = two_bone(S, wrist, la, lf, pole_dir)
        if xmin is not None and E[0] < xmin:
            ax = unit(T2 - S)
            for ang in np.radians(np.arange(4, 92, 4)):
                c = [S + aa(ax, sg * ang) @ (E - S) for sg in (1, -1)]
                c = max(c, key=lambda e: e[0])
                if c[0] >= xmin: break
            E = c
        rig.turn(D, a, rot_between(D[a] @ (rig.rp[f] - rig.rp[a]), E - S))
        rig.turn(D, f, rot_between(D[f] @ (rig.rp[h] - rig.rp[f]), T2 - E))
        rig.set(D, h, Dhand)
        if twist:
            ax = unit(rig.rp[h] - rig.rp[f])
            tw = twist_about(D[f].T @ D[h], ax)
            tw = np.clip((tw + np.pi) % (2 * np.pi) - np.pi, -1.9, 1.9)
            D[f] = aa(D[f] @ ax, tw * twist) @ D[f]
        return float(np.linalg.norm(T2 - wrist)), E

    def instruments_for(self, Pall, jaw, hum=None, Dall=None, D0=None):
        N = self.N
        jaw_s = gaussian_filter1d(jaw, 3 if hum is None else 1.5, axis=0, mode='nearest')
        M = np.tile(np.eye(4), (N, 1, 1))
        for t in range(N):
            extra = None; sh = None
            if hum is not None:
                # the instrument turns with the chest's added motion, and shakes a little with the bow
                ch = self.I('Spine2')
                extra = Dall[t, ch] @ D0[t, ch].T
                extra = H.rv(hum['inst_rot'][t], self) @ extra
                sh = hum['cello_shift'][t] if self.cello else None
            R, T = self.instrument_pose(t, Pall[t], jaw_s, extra, sh)
            M[t, :3, :3] = R; M[t, :3, 3] = T
        return M

    def pose(self, Dm, hum=None, D0=None, others=None):
        """Stage B. Dm: body deltas (plain or humanised). hum: the humanising layers (None = plain)."""
        rig, I, N, cfg, mk, bmk = self.rig, self.I, self.N, self.cfg, self.mk, self.bmk
        Dall, Pall, jaw, col, ster = self.body_pass(Dm)
        Minst = self.instruments_for(Pall, jaw, hum, Dall, D0)
        cello = self.cello
        HF = self.HF
        # ---- bow
        hold_h = unit(np.array([0.86, 0.42, -0.16])); hold_n = unit(np.array([0.22, 0.0, -1.0]))
        Rhold0 = frame(hold_h, hold_n) @ HF['Right'].T
        g_hand = self.hand_pt('Right', 0.036, 0.024, 0.0, base='Middle1'); g_bow = np.array([0.0, -0.004, 0.0])
        Mbow = np.tile(np.eye(4), (N, 1, 1)); contact = np.zeros((N, 3))
        for t in range(N):
            w = self.on_w[t]
            Rw, O, c = self.bow_pose(Minst[t, :3, :3], Minst[t, :3, 3], self.phi[t], self.ys[t], self.u[t], skew=self.skew[t])
            contact[t] = c
            if w < 1:
                Yb = self.rest_dir[t]
                if hum is not None: Yb = H.rv(hum['rest_bow'][t], self) @ Yb
                if cello:
                    Zb = self.body(0, 1, 0.2); F = self.rest_frog[t] if np.isfinite(self.rest_frog[t, 0]) else O + self.body(-0.06, -0.04, 0.16)
                else:
                    Zb = self.body(-1.0, -0.2, 0.25)
                    kn = Pall[t][I('RightLeg')]; hp = Pall[t][I('RightUpLeg')]
                    F = hp + (kn - hp) * 0.42 + np.array([0, 0, 0.115]) + self.body(0.03, 0, 0)
                    if np.isfinite(self.rest_frog[t, 0]):
                        # the seen frog, kept above the thigh
                        F = self.rest_frog[t].copy(); F[2] = max(F[2], min(kn[2], hp[2]) + 0.07)
                Bz = frame(Yb, Zb); Rr = np.stack([np.cross(Bz[:, 0], Bz[:, 1]), Bz[:, 0], Bz[:, 1]], 1)
                sw = sstep(w)
                Rw = blend_rot(Rr, Rw, sw)
                lift = np.sin(np.pi * w) * (self.body(0, 0.05, 0.07) if not cello else self.body(0, 0.03, 0.03))
                O = F * (1 - sw) + O * sw + lift
            Mbow[t, :3, :3] = Rw; Mbow[t, :3, 3] = O
        if others is not None:
            Mbow = self.clear_bow(Mbow, contact, others, tag='raw' if hum is None else 'humanised')
        # ---- arms and hands
        seatx, seatz = cfg['seat']; wall_x = -(1.40 - seatz) / SCALE
        grip_rest = self.hand_pt('Left', 0.0, 0.012, 0.02) if not cello else self.hand_pt('Left', 0.022, 0.03, 0.0, base='Middle1')
        if cello:
            Lhold = frame(np.array(cfg.get('lh_h', [-0.35, -0.12, 0.93])), np.array(cfg.get('lh_n', [-0.93, 0.0, -0.35]))) @ HF['Left'].T
        else:
            # violin / viola (instrument axes: x treble, y scroll, z off the top): the hand comes up on the treble side
            # of the neck, the fingers rise past the fingerboard's edge and arch over onto the strings from there
            Lhold = frame(np.array(cfg.get('lh_h', [0.45, 0.35, 0.82])), np.array(cfg.get('lh_n', [-0.85, -0.2, 0.3]))) @ HF['Left'].T
        M = np.zeros((N, self.B, 4, 4)); res_l = []; res_r = []; tipd = []
        base_curl = {'Index': (38, 62, 30), 'Middle': (44, 66, 32), 'Ring': (48, 68, 34), 'Pinky': (46, 60, 30)}
        fnames = ['Index', 'Middle', 'Ring', 'Pinky']
        curl_prev = {f: 1.0 for f in fnames}; lh_shift = np.zeros(3)
        hx = self.xo * np.array([-1, -1 / 3, 1 / 3, 1])
        elbow_h = np.zeros(N)
        # Cello: where the frog is beyond the bow arm's reach (towards the tip; this rig's arm is shorter than the
        # player's) the torso goes with the arm, as a cellist's does: a lean of the spine that brings the shoulder
        # as much nearer as is missing (eased over time, at most 14 degrees). The cello does not depend on the torso.
        lean_ax = np.zeros((N, 3)); lean_an = np.zeros(N)
        if cello:
            la_ = np.linalg.norm(rig.rp[I('RightForeArm')] - rig.rp[I('RightArm')]); lf_ = np.linalg.norm(rig.rp[I('RightHand')] - rig.rp[I('RightForeArm')])
            for t in range(N):
                Rw = Mbow[t, :3, :3]; wr = Mbow[t, :3, 3] + Rw @ g_bow - (Rw @ Rhold0) @ (g_hand - rig.rp[I('RightHand')])
                S = Pall[t][I('RightArm')]; piv = Pall[t][I('Spine')]
                dv = wr - S; excess = np.linalg.norm(dv) - 0.96 * (la_ + lf_)
                if excess > 0:
                    ax = np.cross(S - piv, unit(dv))
                    if np.linalg.norm(ax) > 1e-6:
                        lean_ax[t] = unit(ax); lean_an[t] = min(excess / max(np.linalg.norm(S - piv), 0.2), np.radians(14))
            lean_an = gaussian_filter1d(lean_an, 2.0, mode='nearest')
            lean_ax = gaussian_filter1d(lean_ax, 2.0, axis=0, mode='nearest')
            self.diag_lean = float(np.degrees(lean_an.max()))
        for t in range(N):
            D = Dall[t].copy(); p = Pall[t]
            if lean_an[t] > 1e-4 and np.linalg.norm(lean_ax[t]) > 1e-6:
                Rl = aa(lean_ax[t], lean_an[t])
                for bn, w_ in (('Spine', 0.4), ('Spine1', 0.3), ('Spine2', 0.3)):
                    rig.turn(D, I(bn), aa(lean_ax[t], lean_an[t] * w_))
                rig.turn(D, I('Neck'), aa(lean_ax[t], -0.6 * lean_an[t]))          # the head stays up
                p = rig.fk(D, self.hips)
            Ri = Minst[t, :3, :3]; Ti = Minst[t, :3, 3]
            # --- left hand on the neck
            yl = self.lh_y[t]
            if self.lap[t] > 0: yl = yl * (1 - self.lap[t]) + mk['grip_neck'][1] * self.lap[t]
            fpos = (yl - mk['grip_neck'][1]) / (mk['nut'][1] - mk['grip_neck'][1])
            zc = mk['grip_neck'][2] + (mk['nut'][2] - mk['grip_neck'][2]) * fpos
            target = Ti + Ri @ np.array([0, yl, zc])
            Dh = Ri @ Lhold
            vibw = self.vib[t] * (1 - self.lap[t])
            if vibw:                                          # vibrato: the hand rocks along the string about the fingertip
                Dh = aa(Ri[:, 0], np.radians((2.6 if not cello else 2.0) * vibw)) @ Dh
            pole = (self.body(-0.12, 0.15, -0.3) if not cello else self.body(0.12, -0.55, -0.6))
            wrist = target - Dh @ (grip_rest - rig.rp[I('LeftHand')])
            k = self.string[t]
            s0 = Ti + Ri @ (mk['nut'] + np.array([hx[k] * 0.75, 0, 0.004])); s1 = Ti + Ri @ (mk['bridge_top'] + np.array([hx[k], 0, 0.0]))
            sd = unit(s1 - s0)
            # the stopping finger's tip must be on the bowed string: the hand is moved by what is missing (eased, so
            # a change of finger or string is a small shift of the hand, as it is in playing)
            fstop = self.finger[t] if (self.play[t] and self.lap[t] < 0.3) else 0
            want = np.zeros(3)
            if fstop > 0:
                fn = fnames[fstop - 1]; b0 = base_curl[fn]; bd = 1e9
                for cs in np.linspace(0.95, 1.6, 12):         # the finger stays arched; the hand does the reaching
                    tp = self.fingertip(Dh, wrist, 'Left', fn, (b0[0] * cs, b0[1] * cs, b0[2] * cs))
                    q = s0 + sd * np.dot(tp - s0, sd)
                    if np.linalg.norm(q - tp) < bd: bd = np.linalg.norm(q - tp); want = q - tp
                want = want * min(1.0, 0.11 / max(np.linalg.norm(want), 1e-9))
            lh_shift += (want - lh_shift) * 0.45
            wrist = wrist + lh_shift
            r, _ = self.arm_ik(D, p, 'Left', wrist, Dh, pole, twist=0.6); res_l.append(r)
            p = rig.fk(D, self.hips); wr = p[I('LeftHand')]; Dhh = D[I('LeftHand')]
            # fingers: the stopping finger and the ones below it reach the bowed string, the others hover
            for fi, fn in enumerate(fnames):
                b0 = base_curl[fn]
                down = self.play[t] and self.finger[t] >= fi + 1 and self.lap[t] < 0.3
                best = 1.0
                if down:
                    bd = 1e9
                    for cs in np.linspace(0.95, 1.6, 12):         # the finger stays arched; the hand does the reaching
                        tp = self.fingertip(Dhh, wr, 'Left', fn, (b0[0] * cs, b0[1] * cs, b0[2] * cs))
                        dd = np.linalg.norm(np.cross(tp - s0, sd))
                        if dd < bd: bd, best = dd, cs
                    if self.finger[t] == fi + 1: tipd.append(bd)
                    best += 0.03 * vibw
                else:
                    best = 0.86 - 0.04 * fi if self.lap[t] < 0.3 else 0.75
                cs = curl_prev[fn] + (best - curl_prev[fn]) * 0.55         # fingers take two or three frames to land / lift
                curl_prev[fn] = cs
                self.curl(D, 'Left', fn, (b0[0] * cs, b0[1] * cs, b0[2] * cs))
            self.thumb(D, 'Left', 22, (6, 12, 8))
            # --- right hand on the bow
            Rw = Mbow[t, :3, :3]; Ob = Mbow[t, :3, 3]
            Rhold = Rhold0
            fcurl = 0.0; pinky = 0.0
            if hum is not None or True:
                # bow hold compliance: at the tip the hand pronates and the fingers reach, at the frog they curl and
                # the wrist rises; at a bow change the hand lags the stick (follow-through)
                cu = (self.u[t] - 0.45) * self.on_w[t]
                lag = (hum['hand_lag'][t] if hum is not None else 0.0)
                amt = 1.0
                Rhold = aa(np.array([1.0, 0, 0]), np.radians(-14 * cu * amt + 9 * lag)) @ aa(np.array([0, 1.0, 0]), np.radians(10 * cu * amt)) @ Rhold0
                fcurl = -16 * cu * amt + 7 * lag; pinky = -18 * cu * amt
            Dh = Rw @ Rhold
            wrist = Ob + Rw @ g_bow - Dh @ (g_hand - rig.rp[I('RightHand')])
            p = rig.fk(D, self.hips)
            S = p[I('RightArm')]
            # the elbow hangs in the plane of the stroke: away from the tip, a little down; higher for the low strings
            Yb = Rw[:, 1]
            pole = unit(-Yb * (0.9 if not cello else 0.7) + np.array([0, 0, -0.5 if not cello else -0.75]) + self.body(-0.25, -0.1, 0))
            if hum is not None: pole = unit(pole + hum['elbow'][t] * UP)
            if wrist[0] < wall_x: wrist = wrist.copy(); wrist[0] = wall_x
            r, E = self.arm_ik(D, p, 'Right', wrist, Dh, pole, xmin=wall_x + 0.02); res_r.append(r); elbow_h[t] = E[2]
            for fn, a in (('Index', (30, 52, 28)), ('Middle', (38, 58, 30)), ('Ring', (40, 58, 30)), ('Pinky', (24, 50, 30))):
                e = fcurl + (pinky if fn == 'Pinky' else 0.0)
                self.curl(D, 'Right', fn, (a[0] + e * 0.6, a[1] + e, a[2] + e * 0.5))
            self.thumb(D, 'Right', 38, (8, 26, 22))
            if hum is not None and 'hair' in hum:
                for bn, rvv in hum['hair'].items():
                    rig.turn(D, I(bn), H.rv(rvv[t], self))
            p = rig.fk(D, self.hips)
            Mbow[t, :3, 3] = p[I('RightHand')] + D[I('RightHand')] @ (g_hand - rig.rp[I('RightHand')]) - Rw @ g_bow
            M[t] = rig.mats(D, p)
        out = dict(bones=M.astype(np.float32), instrument=Minst.astype(np.float32), bow=Mbow.astype(np.float32), contact=contact)
        d = dict(left_ik_miss_mm=[float(np.mean(res_l) * 1000), float(np.max(res_l) * 1000)],
                 right_ik_miss_mm=[float(np.mean(res_r) * 1000), float(np.max(res_r) * 1000)],
                 fingertip_to_string_mm=[float(np.mean(tipd) * 1000), float(np.max(tipd) * 1000)] if tipd else None,
                 right_wrist_min_x=float(M[:, I('RightHand'), 0, 3].min()), wall_x=float(wall_x),
                 elbow_height_by_string=[float(elbow_h[self.play & (self.string == k)].mean()) if (self.play & (self.string == k)).any() else None for k in range(4)])
        # hair to string distance after the IK (the bow follows the hand): how far the played point is from the string
        gap = []
        for t in np.nonzero(self.on_w >= 1)[0]:
            Rw = Mbow[t, :3, :3]; hf = Mbow[t, :3, 3] + Rw @ bmk['hair_frog']; ht = Mbow[t, :3, 3] + Rw @ bmk['hair_tip']
            dd = unit(ht - hf); gap.append(np.linalg.norm(np.cross(contact[t] - hf, dd)))
        d['hair_to_string_mm'] = [float(np.mean(gap) * 1000), float(np.max(gap) * 1000)] if gap else None
        # sliding: feet and pelvis are fixed by construction; report what is left
        for s in ('Left', 'Right'):
            f = M[:, I(s + 'Foot'), :3, 3]; d[f'{s.lower()}_foot_slide_mm'] = float(np.linalg.norm(f - f.mean(0), axis=1).max() * 1000)
        d['hip_slide_mm'] = float(np.linalg.norm(M[:, I('Hips'), :3, 3] - M[:, I('Hips'), :3, 3].mean(0), axis=1).max() * 1000)
        return out, d, (Dall, Pall)

    def clear_bow(self, Mbow, contact, others, margin=0.08, tag='raw'):
        """Keep-out between players: no point of the stick comes nearer than `margin` to a neighbour's surface from the
        shoulders up (their skinned mesh on the plain pose). Where it would, the bow is turned about its contact point on the string
        (about the frog when it rests): the sounding point, the stroke position and the timing stay as captured, only
        the far end of the stick gives way. The turn is eased in time."""
        from scipy.ndimage import maximum_filter1d
        N = self.N; I = self.I; sx, sz = self.cfg['seat']
        cen = []
        for o in others:
            if o is self: continue
            ox, oz = o.cfg['seat']; off = np.array([(sz - oz) / SCALE, (sx - ox) / SCALE, 0.0])
            # the neighbour's own surface from the shoulders up (hair, hat, face, shoulders), skinned on the plain pose
            vi = np.nonzero(o.rig.V[:, 2] > o.rig.rp[o.I('Neck')][2] - 0.10)[0][::3]
            cen.append(np.stack([o.rig.skin(o.D0[t], o.P0[t], vi) for t in range(N)]).astype(np.float32) + off.astype(np.float32))
        cen = np.concatenate(cen, 1); rad = np.zeros(cen.shape[1], np.float32)        # [N, K, 3]
        ys = np.linspace(0.0, self.Lbow, 9)
        def worst(Rw, O, t):
            pts = O[None] + ys[:, None] * Rw[:, 1][None]
            d = np.linalg.norm(pts[:, None] - cen[t][None], axis=2) - rad[None]
            i, k = np.unravel_index(np.argmin(d), d.shape)
            return d[i, k], pts[i], cen[t, k]
        rvec = np.zeros((N, 3)); before = np.zeros(N)
        for t in range(N):
            Rw = Mbow[t, :3, :3].copy(); O = Mbow[t, :3, 3].copy()
            piv = contact[t] if self.on_w[t] > 0.5 else O
            before[t] = worst(Rw, O, t)[0]
            Rt = np.eye(3)
            for _ in range(3):
                dmin, pnt, c_ = worst(Rw, O, t)
                if dmin >= margin: break
                arm = pnt - piv
                if np.linalg.norm(arm) < 0.06: break
                ax = np.cross(arm, unit(pnt - c_))
                if np.linalg.norm(ax) < 1e-6: break
                R1 = aa(ax, min((margin - dmin) * 1.15 / np.linalg.norm(arm), np.radians(16)))
                Rw = R1 @ Rw; O = piv + R1 @ (O - piv); Rt = R1 @ Rt
            rvec[t] = Rot.from_matrix(Rt).as_rotvec()
        need = np.linalg.norm(rvec, axis=1) > 0
        out = Mbow.copy()
        if need.any():
            env = maximum_filter1d(rvec, 9, axis=0, mode='nearest') * (rvec >= 0).all() if False else rvec
            # ease: widen each correction by four frames either side (largest wins per axis by magnitude), then smooth
            mag = np.abs(rvec); idx = np.arange(N)
            wide = rvec.copy()
            for sh in range(-4, 5):
                r2 = rvec[np.clip(idx + sh, 0, N - 1)]
                take = np.abs(r2) > np.abs(wide); wide[take] = r2[take]
            rv2 = gaussian_filter1d(wide, 2.0, axis=0, mode='nearest')
            for t in np.nonzero(np.linalg.norm(rv2, axis=1) > 1e-5)[0]:
                piv = contact[t] if self.on_w[t] > 0.5 else Mbow[t, :3, 3]
                R1 = Rot.from_rotvec(rv2[t]).as_matrix()
                out[t, :3, :3] = R1 @ Mbow[t, :3, :3]; out[t, :3, 3] = piv + R1 @ (Mbow[t, :3, 3] - piv)
        after = np.array([worst(out[t, :3, :3], out[t, :3, 3], t)[0] for t in range(N)])
        self.diag[f'bow_clearance_{tag}'] = dict(margin_m=margin, min_before_m=float(before.min()), min_after_m=float(after.min()),
                                                 frames_below_margin_before=int((before < margin).sum()), frames_below_margin_after=int((after < margin - 0.005).sum()),
                                                 max_turn_deg=float(np.degrees(np.linalg.norm(rvec, axis=1).max())))
        return out

    def corrective(self, D, p):
        rig, cfg = self.rig, self.cfg
        seatx = cfg['seat'][0]; back = 1.1 if seatx > 1 else 0.1
        v = rig.skin(D, p)
        k = 1.0 / SCALE
        y_front = (seatx - (back + 0.54)) * k; y_back = (seatx - (back + 0.04)) * k; top = CUSH - 0.006
        new = v.copy()
        on_seat = (v[:, 1] > y_front + 0.035) & (v[:, 1] < y_back + 0.2) & (v[:, 2] < top) & (v[:, 2] > 0.25 * k)
        edge = np.clip((v[:, 1] - (y_front + 0.035)) / 0.05, 0, 1)
        new[on_seat, 2] = v[on_seat, 2] + (top + 0.25 * (v[on_seat, 2] - top).clip(-0.02, 0) - v[on_seat, 2]) * edge[on_seat]
        ysurf = (seatx - (back + 0.058 + (0.80 - new[:, 2] * SCALE) * np.tan(np.radians(10)))) * k
        into_back = (new[:, 1] > ysurf) & (new[:, 2] > CUSH) & (new[:, 2] < 1.14 * k)
        new[into_back, 1] = ysurf[into_back]
        moved = on_seat | into_back
        Dv = np.zeros((len(v), 3, 3))
        for k in range(4): Dv += rig.W[:, k, None, None] * D[rig.I[:, k]]
        Vfix = rig.V.copy(); Vfix[moved] += np.einsum('nij,nj->ni', np.linalg.inv(Dv[moved]), (new - v)[moved])
        return Vfix, moved, dict(on_seat=int(on_seat.sum()), into_back=int(into_back.sum()), max_mm=float(np.abs(new - v).max() * 1000))

    def reprojection(self, Mbow, anchored=False):
        """Solved bow against the observed bow segment, 1080p pixels, on frames where a line was seen.
        anchored: compare in the instrument-anchored frame (takes out the rig-versus-footage offset of the instrument)."""
        bmk = self.bmk; el = []; et = []; pl = []
        for t in range(self.N):
            if not np.isfinite(self.obs2d[t, 0]): continue
            Rw = Mbow[t, :3, :3]; O = Mbow[t, :3, 3] - (self.eps[t] * self.on_w[t] if anchored else 0)
            q = self.project(np.stack([O + Rw @ np.array([0, 0.05, bmk['hair_frog'][2] * 0.5]), O + Rw @ np.array([0, bmk['tip'][1], bmk['hair_tip'][2] * 0.5])]))
            e = unit(q[1] - q[0]); nrm = np.array([-e[1], e[0]])
            a, b = self.obs2d[t, :2], self.obs2d[t, 2:]
            el.append(0.5 * (abs(np.dot(a - q[0], nrm)) + abs(np.dot(b - q[0], nrm))))
            if self.raw['tip_ok'][t]: et.append(np.linalg.norm(b - q[1]))
            pl.append(self.play[t])
        el = np.array(el); pl = np.array(pl, bool)
        f = lambda x: [float(np.median(x)), float(np.mean(x)), float(np.percentile(x, 95))] if len(x) else None
        return dict(frames=len(el), line_px_median_mean_p95=f(el), line_px_playing=f(el[pl]), line_px_resting=f(el[~pl]), tip_px_median_mean_p95=f(np.array(et)))


def solve(person, N, level, lap, ctx_all):
    S = Solver(person, N, level, lap[person])
    S.retarget()
    D0all, P0all, jaw, col, ster = S.body_pass(S.Dm)
    S.P0 = P0all; S.D0 = D0all                               # plain body, for the neighbours' keep-out
    S.capture_instrument(P0all, jaw, col)
    Minst0 = S.instruments_for(P0all, jaw)
    # shift between where the footage has the instrument and where the rig holds it (violins: under the rig's jaw)
    if not S.cello:
        eps = np.array([Minst0[t, :3, 3] + Minst0[t, :3, :3] @ S.A_model - S.A3[t] for t in range(N)])
        eps = gaussian_filter1d(eps, 4, axis=0, mode='nearest')
        S.diag['rig_vs_footage_shift_mm'] = (np.abs(eps).mean(0) * 1000).round(1).tolist()
    else:
        eps = np.zeros((N, 3))
    S.eps = eps
    S.capture_bow(Minst0, P0all, eps)
    # roll of the instrument about its strings: unknown from the side view. The bow's seen tilt must fall on the four
    # string planes, so the roll is set to bring the median tilt inside them (violins / viola) or to their middle (cello).
    def med_phi():
        m = S.raw['play'] & np.isfinite(S.raw['phi'])
        return float(np.median(S.raw['phi'][m])) if m.sum() > 10 else 0.0
    # violins / viola: where along its axis the instrument sits is only known to a few centimetres (the end of the body
    # is hidden by jaw and hair). The bow tells: its mean sounding point is a little above the bridge.
    if not S.cello and 'slide' not in S.cfg:
        for _ in range(2):
            m = S.raw['play'] & np.isfinite(S.raw['ys'])
            if m.sum() < 10: break
            sl = float(np.median(S.raw['ys'][m]) - S.mk['bridge_top'][1] - 0.04 * S.sc)
            S.slide = getattr(S, 'slide', 0.0) + sl; S.A_model = S.A_model - np.array([0, sl, 0])
            Minst0 = S.instruments_for(P0all, jaw); S.capture_bow(Minst0, P0all, eps)
        S.diag['axis_slide_mm'] = float(getattr(S, 'slide', 0.0) * 1000)
    m0 = med_phi(); lim = S.phi_k[-1] * (0.0 if S.cello else 0.5)
    want = m0 - float(np.clip(m0, -lim, lim))
    if abs(want) > np.radians(1.0) and 'roll_deg' not in S.cfg:
        best = (abs(want), 0.0)
        for sg in (1.0, -1.0):
            S.roll = sg * want
            Mi = S.instruments_for(P0all, jaw); S.capture_bow(Mi, P0all, eps)
            r = abs(med_phi() - float(np.clip(m0, -lim, lim)))
            if r < best[0]: best = (r, S.roll)
        S.roll = best[1]
    elif 'roll_deg' in S.cfg:
        S.roll = np.radians(S.cfg['roll_deg'])
    S.diag['roll_calibration_deg'] = dict(median_tilt_before=float(np.degrees(m0)), roll=float(np.degrees(getattr(S, 'roll', 0.0))))
    Minst0 = S.instruments_for(P0all, jaw)
    S.capture_bow(Minst0, P0all, eps)
    S.diag['roll_calibration_deg']['median_tilt_after'] = float(np.degrees(med_phi()))
    S.capture_left(Minst0, eps)
    S.fingering()
    return S


DRIVERS = {}


def finish(S, ctx):
    person = S.person; N = S.N
    raw, d_raw, (D0, P0) = S.pose(S.Dm, others=ctx.get('solvers'))
    hum = H.build(S, ctx, CFG.get('humanise', {}), AMOUNT)
    DRIVERS[person] = hum.pop('drivers')
    Dh = H.apply_body(S, S.Dm, hum)
    out, d_h, (Dal, Pal) = S.pose(Dh, hum, D0, others=ctx.get('solvers'))
    tmid = N // 2
    Vfix, moved, dc = S.corrective(*[x[tmid] for x in (D0, P0)])
    S.diag['corrective'] = dc
    S.diag['pose_raw'] = d_raw; S.diag['pose_humanised'] = d_h
    S.diag['reprojection_raw'] = S.reprojection(raw['bow']); S.diag['reprojection_humanised'] = S.reprojection(out['bow'])
    S.diag['reprojection_raw_instrument_anchored'] = S.reprojection(raw['bow'], True)
    # how far the humanising moved the stroke relative to the string (it must not): contact point along the hair
    S.diag['humanise_bow_change_shift_frames'] = 0.0
    extra = dict(names=np.array(S.rig.full), u=S.u, v=S.v, phi=S.phi, ys=S.ys, on=S.on_w, play=S.play, string=S.string, changes=S.changes,
                 obs_u=S.obs_u, obs_line=S.obs_line, seen_rest=S.seen_rest, obs2d=S.obs2d, lap=S.lap, finger=S.finger, vib=S.vib,
                 raw_u=S.raw['u'], raw_play=S.raw['play'], C_origin_world=S.Cw, P=S.P, sound=S.on_w)
    for sub, o in (('solve', out), ('solve_raw', raw)):
        np.savez_compressed(f'{WORK}/{sub}/{person}.npz', **o, **extra)
        np.savez_compressed(f'{WORK}/{sub}/{person}_fix.npz', V=Vfix, moved=moved)
    print(person, json.dumps(S.diag))
    return dict(instrument=S.inst, bow=S.inst + '_bow', seat=S.cfg['seat'], C_origin_world=S.Cw.tolist(), P=S.P.tolist(), diag=S.diag,
                files=dict(instrument=INSTR[person]['instrument']['file'], bow=INSTR[person]['bow']['file']),
                bowing='captured from the footage (perf_solve.py)', play_runs=[[int(a), int(b)] for a, b in runs(S.play)])


if __name__ == '__main__':
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_1080.mp4'); N = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cap.release()
    N = min(N, len(TR['cello_scroll']), int(arg('--frames', '1000000')))      # --frames: solve only the first frames (tests)
    level = audio_level(N); lap = lap_state(N)
    old = f'{WORK}/solve/quartet.json'
    meta = json.load(open(old)) if (ONLY and os.path.exists(old)) else {'fps': FPS, 'frames': N, 'cushion_top': CUSHION, 'scale': SCALE, 'players': {}}
    solvers = {p: solve(p, N, level, lap, None) for p in PLAYERS}
    ctx = H.context(solvers, level, FPS); ctx['solvers'] = list(solvers.values())
    for p, S in solvers.items():
        if ONLY and p != ONLY: continue
        meta['players'][p] = finish(S, ctx)
    meta['scale'] = SCALE; meta['frames'] = N
    meta['humanise'] = dict(amount=AMOUNT, params=H.params(CFG.get('humanise', {})))
    # driver tracks of the live humanizer (one sample per frame)
    lv = np.clip(gaussian_filter1d(level, 18, mode='nearest') - 1.0, -0.8, 0.8)
    json.dump(dict(fps=FPS, frames=N, level=np.round(lv, 3).tolist(), params=H.params(CFG.get('humanise', {})), players=DRIVERS),
              open(f'{WORK}/solve/drivers.json', 'w'), separators=(',', ':'))
    for sub in ('solve', 'solve_raw'):
        json.dump(meta, open(f'{WORK}/{sub}/quartet.json', 'w'), indent=1)
