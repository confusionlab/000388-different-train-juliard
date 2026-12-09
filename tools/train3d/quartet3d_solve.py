# The 3D quartet, step 2: motion solve (numpy; no Blender).
#   python tools/train3d/quartet3d_solve.py [--work T:/dt-work/quartet3d] [--mocap T:/dt-work/mocap/out] [--only cellist]
# In : <work>/data/<person>_rig.npz + instruments.json (quartet3d_dump.py), <mocap>/<person>/<person>_soma.npz,
#      <work>/ref/audio.wav (mono, from the clip: ffmpeg -i quartet_gs.mp4 -ac 1 -ar 22050 audio.wav)
# Out: <work>/solve/<person>.npz  bones [N,B,4,4] (armature space, Blender Z up), instrument [N,4,4], bow [N,4,4]
#      <work>/solve/quartet.json  seats, bowing timelines, diagnostics
#
# Everything is solved in the player's "seat frame" C (Blender axes): origin on the floor under the pelvis,
# +Z up, the player faces -Y, +X is the player's left. Mocap world (x right, y up, z to the camera, players face -x)
# maps to C by X = z, Y = x, Z = y.
#
#   1. retarget: per-bone world rotation deltas from the SOMA T-pose, applied to each rig from its own A-pose
#      (arms and hands re-aligned by the rest directions), Gaussian-smoothed as quaternions
#   2. seat: pelvis locked over the seat (height from the skinned mesh so the body rests on the cushion), no root
#      drift; legs by two-bone IK to feet flat on the floor
#   3. instrument: violin / viola clamped under the jaw (chinrest marker at a jaw vertex), neck aimed at the left
#      hand; cello from endpin and chest; the viola starts upright on the lap and is raised
#   4. left hand: IK onto the neck, where the captured hand is along the fingerboard; fingers curled, moving on notes
#   5. bow: hair through the bow_contact point across the strings, stroke from the audio's note onsets
#      (alternating down / up bows), rests and lifts from a timeline read off the footage; right arm by IK,
#      bow-hold fingers
import sys, os, json
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation as Rot
from scipy.io import wavfile
import scipy.signal as ss

def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
WORK = arg('--work', 'T:/dt-work/quartet3d')
MOCAP = arg('--mocap', 'T:/dt-work/mocap/out')
ONLY = arg('--only', None)
os.makedirs(f'{WORK}/solve', exist_ok=True)
FPS = 30000 / 1001
N = 396
CUSHION = 0.465
P = np.array([[0, 0, 1.0], [1, 0, 0], [0, 1, 0]])      # mocap world -> C
Q = np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]])     # SOMA rest (Y up, faces +Z) -> rig rest (Z up, faces -Y)
UP = np.array([0, 0, 1.0]); FWD = np.array([0, -1.0, 0]); LEFT = np.array([1.0, 0, 0])

# ------------------------------------------------------------------ small maths
def unit(v):
    return v / max(np.linalg.norm(v), 1e-12)
def aa(axis, ang):
    return Rot.from_rotvec(unit(axis) * ang).as_matrix()
def rot_between(a, b):
    a = unit(a); b = unit(b)
    c = np.cross(a, b); s = np.linalg.norm(c); d = np.dot(a, b)
    if s < 1e-9:
        return np.eye(3) if d > 0 else aa(np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0]), np.pi)
    return aa(c / s, np.arctan2(s, d))
def frame(a, b):
    """Orthonormal frame [a, b_perp, a x b_perp] as columns."""
    a = unit(a); b = unit(b - np.dot(b, a) * a)
    return np.stack([a, b, np.cross(a, b)], 1)
def smooth_rot(R, sigma):
    q = Rot.from_matrix(R).as_quat()
    for i in range(1, len(q)):
        if np.dot(q[i], q[i - 1]) < 0: q[i] = -q[i]
    if sigma > 0:
        q = gaussian_filter1d(q, sigma, axis=0, mode='nearest')
    return Rot.from_quat(q / np.linalg.norm(q, axis=1, keepdims=True)).as_matrix()
def blend_rot(Ra, Rb, w):
    qa = Rot.from_matrix(Ra).as_quat(); qb = Rot.from_matrix(Rb).as_quat()
    if np.dot(qa, qb) < 0: qb = -qb
    q = qa * (1 - w) + qb * w
    return Rot.from_quat(q / np.linalg.norm(q)).as_matrix()
def sstep(x):
    x = np.clip(x, 0, 1); return x * x * (3 - 2 * x)
def timeline(keys):
    """keys [(frame, value), ...] -> value per frame, smoothstep between keys."""
    f = np.arange(N, dtype=float); out = np.full(N, keys[0][1], float)
    for (f0, v0), (f1, v1) in zip(keys[:-1], keys[1:]):
        m = (f >= f0) & (f <= f1)
        out[m] = v0 + (v1 - v0) * sstep((f[m] - f0) / max(f1 - f0, 1e-6))
    out[f > keys[-1][0]] = keys[-1][1]
    return out
def twist_about(R, axis):
    """Angle of the twist component of rotation R about the unit axis (swing-twist)."""
    q = Rot.from_matrix(R).as_quat()  # x y z w
    p = np.dot(q[:3], axis)
    return 2 * np.arctan2(p, q[3])
def two_bone(S, T, l1, l2, pole):
    d = T - S; L = np.linalg.norm(d); dn = d / max(L, 1e-9)
    Lc = np.clip(L, abs(l1 - l2) + 1e-3, (l1 + l2) * 0.995)
    a = (l1 * l1 - l2 * l2 + Lc * Lc) / (2 * Lc); h = np.sqrt(max(l1 * l1 - a * a, 0))
    pp = pole - np.dot(pole, dn) * dn
    pp = unit(pp) if np.linalg.norm(pp) > 1e-6 else unit(np.cross(dn, [1, 0, 0]))
    return S + dn * a + pp * h, S + dn * Lc

# ------------------------------------------------------------------ rig
class Rig:
    def __init__(self, path):
        d = np.load(path)
        self.names = [str(n).replace('mixamorig:', '') for n in d['names']]
        self.full = [str(n) for n in d['names']]
        self.parents = d['parents'].tolist()
        self.rest = d['rest']; self.rr = self.rest[:, :3, :3]; self.rp = self.rest[:, :3, 3]
        self.tails = d['tails']
        self.V = d['V']; self.F = d['F']; self.W = d['W']; self.I = d['I']
        self.ix = {n: i for i, n in enumerate(self.names)}
        B = len(self.names)
        self.desc = [[] for _ in range(B)]
        for b in range(B):
            a = b
            while a >= 0:
                self.desc[a].append(b); a = self.parents[a]
        self.desc = [np.array(x) for x in self.desc]
        depth = lambda b: 0 if self.parents[b] < 0 else 1 + depth(self.parents[b])
        self.order = sorted(range(B), key=depth)           # parents first, whatever the file's joint order
        self.B = B
    def i(self, n): return self.ix[n]
    def fk(self, D, hips):
        p = np.zeros((self.B, 3))
        for b in self.order:
            a = self.parents[b]
            p[b] = hips if a < 0 else p[a] + D[a] @ (self.rp[b] - self.rp[a])
        return p
    def turn(self, D, b, R):
        D[self.desc[b]] = R @ D[self.desc[b]]
    def set(self, D, b, Dnew):
        self.turn(D, b, Dnew @ D[b].T)
    def mats(self, D, p):
        M = np.tile(np.eye(4), (self.B, 1, 1))
        M[:, :3, :3] = D @ self.rr; M[:, :3, 3] = p
        return M
    def skin(self, D, p, vi=None):
        vi = np.arange(len(self.V)) if vi is None else np.asarray(vi)
        out = np.zeros((len(vi), 3))
        for k in range(4):
            b = self.I[vi, k]
            out += self.W[vi, k, None] * (np.einsum('nij,nj->ni', D[b], self.V[vi] - self.rp[b]) + p[b])
        return out
    def hand_frame(self, side):
        """Rest frame of a hand: columns finger direction, palm normal (out of the palm), cross; and key points."""
        w = self.rp[self.i(side + 'Hand')]; i1 = self.rp[self.i(side + 'HandIndex1')]; m1 = self.rp[self.i(side + 'HandMiddle1')]
        p1 = self.rp[self.i(side + 'HandPinky1')]
        h = unit(m1 - w)
        n = np.cross(p1 - w, i1 - w)                       # by handedness, whatever way the rest pose turns the palms
        if side == 'Right': n = -n
        return frame(h, n)

SRC = {'Hips': 'Hips', 'Spine': 'Spine1', 'Spine1': 'Spine2', 'Spine2': 'Chest', 'Neck': 'Neck1', 'Head': 'Head'}
for s in ('Left', 'Right'):
    SRC.update({s + 'Shoulder': s + 'Shoulder', s + 'Arm': s + 'Arm', s + 'ForeArm': s + 'ForeArm', s + 'Hand': s + 'Hand',
                s + 'UpLeg': s + 'Leg', s + 'Leg': s + 'Shin', s + 'Foot': s + 'Foot'})
CHAIN = {}  # rig bone -> (rig child, soma bone, soma child) for the rest-direction alignment
for s in ('Left', 'Right'):
    CHAIN.update({s + 'Shoulder': (s + 'Arm', s + 'Shoulder', s + 'Arm'), s + 'Arm': (s + 'ForeArm', s + 'Arm', s + 'ForeArm'),
                  s + 'ForeArm': (s + 'Hand', s + 'ForeArm', s + 'Hand'),
                  s + 'UpLeg': (s + 'Leg', s + 'Leg', s + 'Shin'), s + 'Leg': (s + 'Foot', s + 'Shin', s + 'Foot')})

# ------------------------------------------------------------------ audio: note onsets
def onsets():
    sr, w = wavfile.read(f'{WORK}/ref/audio.wav'); w = w.astype(float) / 32768
    hop = 64
    f, t, S = ss.stft(w, sr, nperseg=1024, noverlap=1024 - hop)
    M = np.log1p(100 * np.abs(S)); flux = np.maximum(0, np.diff(M, axis=1)).sum(0)
    flux = gaussian_filter1d(flux, 3); tf = t[1:] * FPS
    env = gaussian_filter1d(flux, 120)
    pk, _ = ss.find_peaks(flux - env, distance=int(3.2 / FPS * sr / hop), prominence=0.12 * np.std(flux))
    on = tf[pk]
    # level per frame (RMS, smoothed)
    e = np.sqrt(gaussian_filter1d(w * w, sr * 0.08)); lvl = np.interp(np.arange(N) / FPS, np.arange(len(w)) / sr, e)
    return on, lvl / lvl.mean()

ONS, LEVEL = onsets()

def stroke(on, play, rng, centre, amp):
    """Bow position along the hair (0 frog .. 1 tip): alternating strokes between note onsets where play > 0.5."""
    f = np.arange(N, dtype=float)
    u = np.full(N, centre); sign = 1.0
    on = [o for o in on if 0 <= o < N]
    pts_t = [0.0]; pts_u = [centre - amp * 0.5]
    drift = 0.0
    for k, o in enumerate(on):
        a = amp * (0.75 + 0.5 * rng.random())
        nxt = on[k + 1] if k + 1 < len(on) else N
        if nxt - o > 9: a *= 1.5                      # a longer note takes more bow
        drift = 0.8 * drift + 0.04 * (rng.random() - 0.5)
        pts_t.append(o); pts_u.append(centre + drift - sign * a)   # the stroke turns at the onset
        sign = -sign
    pts_t.append(N + 5.0); pts_u.append(centre)
    pts_t = np.array(pts_t); pts_u = np.array(pts_u)
    j = np.clip(np.searchsorted(pts_t, f, side='right') - 1, 0, len(pts_t) - 2)
    x = (f - pts_t[j]) / np.maximum(pts_t[j + 1] - pts_t[j], 1e-6)
    x = np.clip(x, 0, 1); x = 0.5 - 0.5 * np.cos(np.pi * x)
    u = pts_u[j] + (pts_u[j + 1] - pts_u[j]) * x
    u = centre + (u - centre) * gaussian_filter1d(np.clip(play, 0, 1), 2)   # still while not sounding
    return np.clip(u, 0.06, 0.94)

# ------------------------------------------------------------------ the four players
# seat: C origin in the coach (x along the coach, z across; three.js axes), on the benches whose backs are at
# x = 1.1 (cello pair) and x = 0.1; aisle seat z ~ 0.63 - 0.68, window seat z ~ 1.10 - 1.12.
# bow timeline: `on` = bow on the string (1) or resting (0); `sound` = strokes (1) or held still (0);
# `elev` = elevation of the resting bow (degrees), read off the footage.
PLAYERS = {
    'cellist': dict(
        inst='cello', bowname='cello_bow', seat=[1.37, 0.63], yaw_add=-8.0,
        feet=dict(L=(-0.03, 0.31), R=(-0.17, 0.26)), knee_out=0.0, endpin_left=0.17, endpin=0.56,
        on=[(0, 1), (234, 1), (244, 0), (268, 0), (280, 1), (395, 1)], sound=[(0, 1), (395, 1)], elev=[(0, 80)],
        centre=0.24, amp=0.075, strings=(1, 2), seed=1),
    'violin_left': dict(
        inst='violin', bowname='violin_bow', seat=[1.35, 1.12], yaw_add=0.0,
        feet=dict(L=(0.11, 0.33), R=(-0.11, 0.36)), knee_out=0.05,
        on=[(0, 1), (395, 1)], sound=[(0, 1), (395, 1)], elev=[(0, 60)],
        centre=0.50, amp=0.065, strings=(2, 3), seed=2),
    'viola_right': dict(
        inst='viola', bowname='viola_bow', seat=[0.35, 0.68], yaw_add=0.0,
        feet=dict(L=(0.07, 0.50), R=(-0.06, 0.46)), knee_out=0.0,
        on=[(0, 0), (34, 0), (46, 1), (126, 1), (138, 0), (176, 0), (188, 1), (230, 1), (244, 0), (368, 0), (382, 1), (395, 1)],
        sound=[(0, 0), (74, 0), (79, 1), (126, 1), (132, 0), (186, 0), (190, 1), (229, 1), (234, 0), (382, 0), (386, 1), (395, 1)],
        elev=[(0, 62), (126, 62), (140, 84), (176, 84), (244, 84), (262, 60), (395, 60)],
        lap=[(0, 1), (13, 1), (33, 0), (395, 0)],
        centre=0.42, amp=0.08, strings=(1, 2), seed=3),
    'violin_right': dict(
        inst='violin', bowname='violin_bow', seat=[0.34, 1.10], yaw_add=0.0,
        feet=dict(L=(0.11, 0.44), R=(-0.11, 0.40)), knee_out=0.05,
        on=[(0, 0), (30, 0), (42, 1), (124, 1), (136, 0), (174, 0), (186, 1), (232, 1), (246, 0), (366, 0), (380, 1), (395, 1)],
        sound=[(0, 0), (74, 0), (79, 1), (124, 1), (130, 0), (184, 0), (188, 1), (231, 1), (236, 0), (380, 0), (384, 1), (395, 1)],
        elev=[(0, 58), (124, 58), (138, 86), (174, 86), (246, 86), (264, 56), (395, 56)],
        centre=0.38, amp=0.07, strings=(2, 3), seed=4),
}
STRINGS = {'violin': (0.0165, 0.042, 1.0), 'viola': (0.0185, 0.047, 1.155), 'cello': (0.0235, 0.064, 1.0)}  # outer string x, bridge radius

INSTR = json.load(open(f'{WORK}/data/instruments.json'))

def solve(person):
    cfg = PLAYERS[person]
    rig = Rig(f'{WORK}/data/{person}_rig.npz')
    rng = np.random.default_rng(cfg['seed'])
    mo = np.load(f'{MOCAP}/{person}/{person}_soma.npz', allow_pickle=True)
    sn = [str(x) for x in mo['joint_names']]; si = {n: i for i, n in enumerate(sn)}
    G = mo['joints_world'][:, :, :3, :3].astype(float); Gr = mo['rest_joint_to_world'][:, :3, :3].astype(float)
    sp = mo['rest_joint_to_world'][:, :3, 3].astype(float)
    I = rig.i
    B = rig.B
    diag = {}

    # ---------- 1. retarget: world deltas
    def align(b):
        if b in CHAIN:
            c, s0, s1 = CHAIN[b]
            return rot_between(rig.rp[I(c)] - rig.rp[I(b)], Q @ (sp[si[s1]] - sp[si[s0]]))
        if b.endswith('Hand'):
            s = b[:-4]
            Bt = rig.hand_frame(s)
            w = sp[si[s + 'Hand']]; n = np.cross(sp[si[s + 'HandIndex2']] - w, sp[si[s + 'HandPinky2']] - w)
            if s == 'Right': n = -n
            if n[1] > 0: n = -n                       # T-pose: the palms face down
            Bs = frame(Q @ (sp[si[s + 'HandMiddle2']] - w), Q @ n)
            return Bs @ Bt.T
        return np.eye(3)
    Dm = np.tile(np.eye(3), (N, B, 1, 1))                # mocap deltas per rig bone
    mapped = np.zeros(B, bool)
    for b, s in SRC.items():
        A = align(b)
        d = np.einsum('ij,njk,kl->nil', P, G[:, si[s]], Gr[si[s]].T @ Q.T) @ A
        if b == 'Neck':
            d2 = np.einsum('ij,njk,kl->nil', P, G[:, si['Neck2']], Gr[si['Neck2']].T @ Q.T)
            d = np.stack([blend_rot(d[t], d2[t], 0.5) for t in range(N)])
        sig = 6.0 if b == 'Hips' else 4.0 if 'Leg' in b or 'Foot' in b else 2.5 if b in ('Spine', 'Spine1', 'Spine2') else 2.0
        Dm[:, I(b)] = smooth_rot(d, sig); mapped[I(b)] = True
    # the head does not hang lower than the footage shows (the capture drops it for the hidden players)
    hmin = np.radians(cfg.get('head_min', -14.0))
    for t in range(N):
        f = Dm[t, I('Head')] @ FWD; e = np.arcsin(np.clip(f[2], -1, 1))
        if e < hmin:
            ax = unit(np.cross(f, UP))
            Dm[t, I('Head')] = aa(ax, (hmin - e) * 0.85) @ Dm[t, I('Head')]
            Dm[t, I('Neck')] = aa(ax, (hmin - e) * 0.4) @ Dm[t, I('Neck')]
    Dm[:, I('Head')] = smooth_rot(Dm[:, I('Head')], 1.0)
    for b in rig.order:                                  # everything else follows its parent
        if not mapped[b]:
            Dm[:, b] = Dm[:, rig.parents[b]]
    # yaw trim of the whole player about the vertical
    if cfg.get('yaw_add'):
        Rz = aa(UP, np.radians(cfg['yaw_add'])); Dm = np.einsum('ij,nbjk->nbik', Rz, Dm)
    fwd0 = np.einsum('nij,j->ni', Dm[:, I('Hips')], FWD).mean(0); fwd0[2] = 0; fwd0 = unit(fwd0)
    yaw0 = np.arctan2(fwd0[0], -fwd0[1])                 # mean heading; 0 = straight ahead (-Y), + = to the left
    Ry = aa(UP, -yaw0)                                   # body frame -> C  (x left, -y forward)
    body = lambda l, f, u: Ry @ np.array([l, -f, u])     # (left, forward, up) in the body's mean heading
    diag['yaw_deg'] = float(np.degrees(yaw0))

    # ---------- 2. seat and legs
    side_ix = {'L': 'Left', 'R': 'Right'}
    l1 = {s: np.linalg.norm(rig.rp[I(s + 'Leg')] - rig.rp[I(s + 'UpLeg')]) for s in ('Left', 'Right')}
    l2 = {s: np.linalg.norm(rig.rp[I(s + 'Foot')] - rig.rp[I(s + 'Leg')]) for s in ('Left', 'Right')}
    ank_z = {s: rig.rp[I(s + 'Foot')][2] for s in ('Left', 'Right')}
    def legs(D, hips):
        for k, s in side_ix.items():
            lat, fw = cfg['feet'][k]
            T = body(lat, fw, 0) + np.array([0, 0, ank_z[s]])
            p = rig.fk(D, hips)
            S = p[I(s + 'UpLeg')]
            pole = UP + body(np.sign(lat) * cfg['knee_out'] * 4, 0.3, 0)
            E, T2 = two_bone(S, T, l1[s], l2[s], pole)
            rig.turn(D, I(s + 'UpLeg'), rot_between(D[I(s + 'UpLeg')] @ (rig.rp[I(s + 'Leg')] - rig.rp[I(s + 'UpLeg')]), E - S))
            rig.turn(D, I(s + 'Leg'), rot_between(D[I(s + 'Leg')] @ (rig.rp[I(s + 'Foot')] - rig.rp[I(s + 'Leg')]), T2 - E))
            # foot flat, toes along the thigh's heading
            hd = T2 - S; hd[2] = 0; hd = unit(hd)
            rig.set(D, I(s + 'Foot'), aa(UP, np.arctan2(hd[0], -hd[1])))
        return D
    # seat height: the hip joints (which these rigs put at crotch level) ride 8 cm above the cushion; whatever
    # ends up lower (flesh, hems, skirts) is flattened onto the seat by the corrective below
    hz = CUSHION + 0.08 + (rig.rp[I('Hips')][2] - 0.5 * (rig.rp[I('LeftUpLeg')][2] + rig.rp[I('RightUpLeg')][2]))
    tmid = 200
    hips = np.array([0, 0, hz]); diag['hips_z'] = float(hz)

    # ---------- anchors on the body (vertices picked in the rest pose)
    Vr = rig.V; hw = (np.isin(rig.I, rig.desc[I('Head')]) * rig.W).sum(1)
    head_r = rig.rp[I('Head')]; neck_r = rig.rp[I('Neck')]
    # chin: the extreme point of the face forward-and-down; the jaw rests on the chinrest a little left and behind it
    m = (np.abs(Vr[:, 0]) < 0.02) & (Vr[:, 2] > neck_r[2] + 0.02) & (Vr[:, 2] < head_r[2] + 0.10) & (Vr[:, 1] < head_r[1])
    cand = np.where(m)[0]; jaw_v = cand[np.argmin(Vr[cand, 1] + Vr[cand, 2])]
    # collarbone: top of the left shoulder beside the neck, towards the front
    m = (Vr[:, 0] > 0.06) & (Vr[:, 0] < 0.09) & (Vr[:, 1] < neck_r[1] - 0.01) & (Vr[:, 1] > neck_r[1] - 0.06) & (Vr[:, 2] > neck_r[2] - 0.12) & (Vr[:, 2] < neck_r[2] + 0.03)
    cand = np.where(m)[0]; col_v = cand[np.argmax(Vr[cand, 2])]
    # sternum: front of the chest at Spine2 height
    s2 = rig.rp[I('Spine2')]
    m = (np.abs(Vr[:, 0]) < 0.02) & (np.abs(Vr[:, 2] - (s2[2] + 0.02)) < 0.02) & (Vr[:, 1] < s2[1])
    cand = np.where(m)[0]; ster_v = cand[np.argmin(Vr[cand, 1])]
    diag['anchors_rest'] = dict(jaw=Vr[jaw_v].round(3).tolist(), collar=Vr[col_v].round(3).tolist(), sternum=Vr[ster_v].round(3).tolist())

    # ---------- hands
    HF = {s: rig.hand_frame(s) for s in ('Left', 'Right')}
    def hand_pt(s, along, palm, thumb=0.0, base='Index1'):
        """A point of the rest hand: from a knuckle, along the fingers, out of the palm, towards the thumb."""
        b = rig.rp[I(s + 'Hand' + base)]
        return b + HF[s][:, 0] * along + HF[s][:, 1] * palm + unit(rig.rp[I(s + 'HandThumb1')] - rig.rp[I(s + 'HandIndex1')]) * thumb
    def curl(D, s, finger, angles):
        ch = [I(f'{s}Hand{finger}{k}') for k in (1, 2, 3)]
        d = unit(rig.rp[ch[1]] - rig.rp[ch[0]])
        ax = unit(np.cross(d, HF[s][:, 1]))
        for b, a in zip(ch, angles):
            rig.turn(D, b, aa(D[b] @ ax, np.radians(a)))
    def thumb(D, s, oppose, flex):
        ch = [I(f'{s}HandThumb{k}') for k in (1, 2, 3)]
        h = HF[s][:, 0]; n = HF[s][:, 1]
        d = unit(rig.rp[ch[1]] - rig.rp[ch[0]])
        sg = 1.0 if np.dot(aa(h, 0.3) @ d, n) > np.dot(d, n) else -1.0
        rig.turn(D, ch[0], aa(D[ch[0]] @ h, sg * np.radians(oppose)))
        idx = unit(rig.rp[I(s + 'HandIndex1')] - rig.rp[ch[0]])
        sg = 1.0 if np.dot(aa(n, 0.3) @ d, idx) > np.dot(d, idx) else -1.0
        for b, a in zip(ch, flex):
            rig.turn(D, b, aa(D[b] @ n, sg * np.radians(a)))
    def arm_ik(D, p, s, wrist, Dhand, pole_pt, twist=0.6, xmin=None):
        a, f, h = I(s + 'Arm'), I(s + 'ForeArm'), I(s + 'Hand')
        la = np.linalg.norm(rig.rp[f] - rig.rp[a]); lf = np.linalg.norm(rig.rp[h] - rig.rp[f])
        S = p[a]
        E, T2 = two_bone(S, wrist, la, lf, pole_pt - S)
        if xmin is not None and E[0] < xmin:               # the elbow would be in the window wall: swing it in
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
            Rt = aa(D[f] @ ax, tw * twist)
            D[f] = Rt @ D[f]                               # the forearm takes part of the wrist's roll (hand unchanged)
        return float(np.linalg.norm(T2 - wrist))

    # ---------- 3. instrument
    inst = cfg['inst']; mk = {k: np.array(v) for k, v in INSTR[person]['instrument']['markers'].items()}
    bmk = {k: np.array(v) for k, v in INSTR[person]['bow']['markers'].items()}
    cello = inst == 'cello'
    # pass A: body with mocap arms, legs solved, to get anchors and the captured left-hand grip
    Dall = np.zeros((N, B, 3, 3)); Pall = np.zeros((N, B, 3))
    grip_rest = hand_pt('Left', 0.0, 0.012, 0.02) if not cello else hand_pt('Left', 0.01, 0.022, 0.2, base='Middle1')
    # violin / viola: the left hand's attitude on the neck, in instrument axes (x treble, y scroll, z strings up):
    # knuckles on the treble side below the fingerboard, palm turned up-left to the neck, wrist towards the player
    Lhold = frame(np.array([0.35, 0.75, 0.45]), np.array([-0.7, -0.1, 0.7])) @ HF['Left'].T
    if cello:
        # cello (x her left, y up the neck, z the strings' side, away from her): the hand reaches round the neck
        # from her left, thumb behind it, palm to the neck, fingers going forward and curling back onto the strings
        Lhold = frame(np.array(cfg.get('lh_h', [-0.35, -0.12, 0.93])), np.array(cfg.get('lh_n', [-0.93, 0.0, -0.35]))) @ HF['Left'].T
        grip_rest = hand_pt('Left', 0.022, 0.03, 0.0, base='Middle1')
    jaw = np.zeros((N, 3)); col = np.zeros((N, 3)); ster = np.zeros((N, 3)); grip = np.zeros((N, 3))
    for t in range(N):
        D = legs(Dm[t].copy(), hips); p = rig.fk(D, hips)
        Dall[t] = D; Pall[t] = p
        jaw[t], col[t], ster[t] = rig.skin(D, p, [jaw_v, col_v, ster_v])
        grip[t] = p[I('LeftHand')] + D[I('LeftHand')] @ (grip_rest - rig.rp[I('LeftHand')]) if cello else p[I('LeftHand')] + UP * 0.05
    sm = lambda x, s: gaussian_filter1d(x, s, axis=0, mode='nearest')
    Minst = np.tile(np.eye(4), (N, 1, 1))
    lap = timeline(cfg['lap']) if 'lap' in cfg else np.zeros(N)
    if not cello:
        jaw_s = sm(jaw, 5); grip_s = sm(grip, 5); col_s = sm(col, 5)
        A = frame(mk['grip_neck'] - mk['chin'], np.array([0, 0, 1.0]))    # a1 along chin -> grip, a2 ~ strings up
        d0 = np.linalg.norm(mk['grip_neck'] - mk['chin'])
        # where the hand is when the instrument is up (for the viola's lap phase: hold the played pose's mean)
        up_frames = lap < 0.02; lifts = [0.0]
        for t in range(N):
            cpt = jaw_s[t] + body(*cfg.get('chin_off', (0.035, -0.03, -0.006)))
            g = grip_s[t] if lap[t] < 0.5 else grip_s[up_frames][:20].mean(0)
            v = Ry.T @ (g - cpt)                           # (left, -forward, up) in the body's heading
            az = np.clip(np.degrees(np.arctan2(v[0], -v[1])), *cfg.get('az', (20, 40)))
            el = np.clip(np.degrees(np.arctan2(v[2], np.hypot(v[0], v[1]))), *cfg.get('el', (-12, 0)))
            az, el = np.radians(az), np.radians(el)
            b1 = body(np.sin(az) * np.cos(el), np.cos(az) * np.cos(el), np.sin(el))
            right = unit(np.cross(b1, UP))                 # the player's right, square to the instrument
            tilt = np.radians(28)
            Bw = frame(b1, UP * np.cos(tilt) + right * np.sin(tilt))
            R = Bw @ A.T
            T = cpt - R @ mk['chin']
            # (diagnostic only) how far the back plate is below the shoulder-top vertex
            sh = T + R @ mk['shoulder']; gap = sh[2] - (col_s[t][2] - 0.02)
            if gap < 0: lifts.append(-gap)
            Minst[t, :3, :3] = R; Minst[t, :3, 3] = T
        diag['collar_lift_mm'] = [float(np.mean(lifts) * 1000), float(np.max(lifts) * 1000), len(lifts) - 1]
        diag['jaw_minus_collar_mm'] = float((jaw_s[:, 2] - col_s[:, 2]).mean() * 1000)
        if 'lap' in cfg:
            # resting: upright on the left thigh, held by the left hand at the neck, strings facing right/forward
            for t in range(N):
                if lap[t] <= 0: continue
                R0 = frame(unit(body(0.10, 0.10, 1.0)), body(-0.8, 0.6, 0))            # columns: a1 (up the neck), strings
                Rl = np.stack([np.cross(R0[:, 0], R0[:, 1]), R0[:, 0], R0[:, 1]], 1)   # instrument X, Y (scroll), Z (strings)
                if np.linalg.det(Rl) < 0: Rl[:, 0] = -Rl[:, 0]
                kn = Pall[t][I('LeftLeg')]; hp = Pall[t][I('LeftUpLeg')]
                base = hp + (kn - hp) * 0.45 + np.array([0, 0, 0.075]) + body(0.02, 0, 0)   # end button on the thigh
                Tl = base - Rl @ np.array([0, -0.012 * STRINGS[inst][2], 0])
                w = lap[t]
                Minst[t, :3, :3] = blend_rot(Minst[t, :3, :3], Rl, w)
                arc = np.sin(np.pi * w) * body(0.0, 0.10, 0.0)                         # swing out in front of the chest
                Minst[t, :3, 3] = Minst[t, :3, 3] * (1 - w) + Tl * w + arc
    else:
        hipj = Pall[:, [I('LeftUpLeg'), I('RightUpLeg')]].mean((0, 1))
        c = mk['chest']
        E = np.array([hipj[0], hipj[1], 0]) + body(cfg.get('endpin_left', 0.0), cfg.get('endpin', 0.58), 0)   # endpin on the floor
        # the neck passes over the left shoulder, at the lean seen in the footage
        Npt = col.mean(0) + body(0.035, 0.0, 0.0)
        hv = Npt - E; hv[2] = 0
        y = unit(hv + UP * np.linalg.norm(hv) * np.tan(np.radians(cfg.get('lean', 60.0))))
        zdir = body(-0.12, 1, 0)                                                       # top plate forward, turned a little to her right
        Bz = frame(y, zdir)
        R = np.stack([np.cross(Bz[:, 0], Bz[:, 1]), Bz[:, 0], Bz[:, 1]], 1)
        clear = np.dot(E + R @ c - ster.mean(0), body(0, 1, 0)); rise = 0
        dist = rise
        Minst[:, :3, :3] = R; Minst[:, :3, 3] = E
        diag['cello_endpin_fwd'] = float(dist)
        diag['cello_chest_gap'] = float(clear)
        diag['cello_lean_deg'] = float(np.degrees(np.arcsin(Minst[tmid, 2, 1])))

    # ---------- 5a. bow on the string
    xo, Rb, sc = STRINGS[inst]
    strings_x = np.array([-xo, -xo / 3, xo / 3, xo])
    on_w = timeline(cfg['on']); sound = timeline(cfg['sound']); elev = timeline(cfg['elev'])
    ons = ONS + rng.normal(0, 0.25, len(ONS))
    u = stroke(ons, sound * (on_w > 0.9), rng, cfg['centre'], cfg['amp'])
    # string choice: mostly the configured pair, changing every few notes
    xs = np.zeros(N); cur = cfg['strings'][0]; k = 0
    seq_t = [0]; seq_x = [strings_x[cur]]
    while k < len(ONS):
        k += int(rng.integers(6, 18))
        if k >= len(ONS): break
        cur = cfg['strings'][int(rng.integers(0, len(cfg['strings'])))]
        seq_t.append(ONS[k]); seq_x.append(strings_x[cur])
    xs = gaussian_filter1d(np.interp(np.arange(N), seq_t, seq_x, left=seq_x[0], right=seq_x[-1]) if len(seq_t) > 1 else np.full(N, seq_x[0]), 0.1)
    xs = np.array([seq_x[max(0, np.searchsorted(seq_t, t, side='right') - 1)] for t in range(N)], float)
    xs = gaussian_filter1d(xs, 1.6)
    dirn = 1.0 if cello else -1.0
    yf, yt = bmk['hair_frog'][1], bmk['hair_tip'][1]; zf, zt = bmk['hair_frog'][2], bmk['hair_tip'][2]
    Mbow_play = np.tile(np.eye(4), (N, 1, 1))
    for t in range(N):
        x = xs[t]; phi = np.arcsin(np.clip(x / Rb, -0.9, 0.9))
        c = mk['bow_contact'] + np.array([x, 0, -(Rb - np.sqrt(Rb * Rb - x * x)) + 0.0015])
        tng = np.array([np.cos(phi), 0, -np.sin(phi)]); nrm = np.array([np.sin(phi), 0, np.cos(phi)])
        Yb = dirn * tng; Zb = nrm; Xb = np.cross(Yb, Zb)
        Rl = np.stack([Xb, Yb, Zb], 1)
        # the stick leans a little towards the fingerboard / scroll
        Rl = aa(Yb, np.radians(8.0 * dirn)) @ Rl
        h = np.array([0, yf + u[t] * (yt - yf), zf + u[t] * (zt - zf)])
        Ri = Minst[t, :3, :3]
        Rw = Ri @ Rl
        Mbow_play[t, :3, :3] = Rw
        Mbow_play[t, :3, 3] = Minst[t, :3, 3] + Ri @ c - Rw @ h

    # ---------- 5b. bow at rest / lifted, and the blend
    hf = HF['Right']
    hold_h = unit(np.array([0.86, 0.42, -0.16])); hold_n = unit(np.array([0.22, 0.0, -1.0]))     # in bow axes (x, y to the tip, z off the hair)
    Rhold = frame(hold_h, hold_n) @ hf.T                                                       # hand delta = Rbow @ Rhold
    g_hand = hand_pt('Right', 0.036, 0.024, 0.0, base='Middle1')                               # where the stick lies in the fingers
    g_bow = np.array([0.0, -0.004, 0.0])
    Mbow = np.tile(np.eye(4), (N, 1, 1))
    for t in range(N):
        w = on_w[t]
        if w >= 1:
            Mbow[t] = Mbow_play[t]; continue
        if cello:
            # lifted: tip up, a little above and to the right of where it plays
            Yb = unit(body(0.25, 0.25, 1.0)); Zb = body(0, 1, 0.2)
            Bz = frame(Yb, Zb); Rr = np.stack([np.cross(Bz[:, 0], Bz[:, 1]), Bz[:, 0], Bz[:, 1]], 1)
            frog = Mbow_play[t, :3, 3] + body(-0.06, -0.04, 0.16)
        else:
            e = np.radians(elev[t])
            Yb = unit(body(0.10, np.cos(e), np.sin(e))); Zb = body(-1.0, -0.2, 0.25)
            Bz = frame(Yb, Zb); Rr = np.stack([np.cross(Bz[:, 0], Bz[:, 1]), Bz[:, 0], Bz[:, 1]], 1)
            kn = Pall[t][I('RightLeg')]; hp = Pall[t][I('RightUpLeg')]
            frog = hp + (kn - hp) * 0.42 + np.array([0, 0, 0.115]) + body(0.03, 0, 0)       # in the lap, on the right thigh
        Mbow[t, :3, :3] = blend_rot(Rr, Mbow_play[t, :3, :3], sstep(w))
        lift = np.sin(np.pi * w) * (body(0, 0.05, 0.07) if not cello else body(0, 0.03, 0.03))
        Mbow[t, :3, 3] = frog * (1 - sstep(w)) + Mbow_play[t, :3, 3] * sstep(w) + lift
    Mbow[:, :3, 3] = gaussian_filter1d(Mbow[:, :3, 3], 0.8, axis=0, mode='nearest')

    # ---------- 4 + 5c. arms, fingers
    seatx, seatz = cfg['seat']
    wall_x = -(1.40 - seatz)                               # the window wall, in C (the player's right is -X)
    res_l = []; res_r = []
    fing = {f: gaussian_filter1d(np.repeat(rng.normal(0, 1, N // 5 + 2), 5)[:N], 1.5) for f in ('Index', 'Middle', 'Ring', 'Pinky')}
    neck_lo, neck_hi = (0.30 * sc, mk['nut'][1] - 0.035) if not cello else (1.13, mk['nut'][1] - 0.05)
    M = np.zeros((N, B, 4, 4)); shift = np.zeros(N)
    for t in range(N):
        D = Dall[t].copy(); p = Pall[t]
        Ri = Minst[t, :3, :3]; Ti = Minst[t, :3, 3]
        # left hand: where the captured grip is along the neck
        gl = Ri.T @ (grip[t] - Ti)
        yg = np.clip(gl[1], neck_lo, neck_hi)
        if lap[t] > 0: yg = yg * (1 - lap[t]) + mk['grip_neck'][1] * lap[t]
        shift[t] = yg
    shift = gaussian_filter1d(shift, 2.0, mode='nearest')
    for t in range(N):
        D = Dall[t].copy(); p = Pall[t]
        Ri = Minst[t, :3, :3]; Ti = Minst[t, :3, 3]
        f = (shift[t] - mk['grip_neck'][1]) / (mk['nut'][1] - mk['grip_neck'][1])
        zc = mk['grip_neck'][2] + (mk['nut'][2] - mk['grip_neck'][2]) * f
        target = Ti + Ri @ np.array([0, shift[t], zc])
        if cello:
            Dh = Ri @ Lhold; pole = p[I('LeftArm')] + body(0.25, -0.1, -0.25); tw = 0.6
        else:
            Dh = Ri @ Lhold; pole = p[I('LeftArm')] + body(-0.12, 0.15, -0.3); tw = 0.6
        wrist = target - Dh @ (grip_rest - rig.rp[I('LeftHand')])
        res_l.append(arm_ik(D, p, 'Left', wrist, Dh, pole, twist=tw))
        fm = 1.0 - 0.6 * lap[t]
        for fn, base in (('Index', (38, 62, 30)), ('Middle', (44, 66, 32)), ('Ring', (48, 68, 34)), ('Pinky', (46, 60, 30))):
            k = fing[fn][t] * 9 * fm
            curl(D, 'Left', fn, (base[0] + k, base[1] + k * 0.8, base[2]))
        thumb(D, 'Left', 22, (6, 12, 8))
        # right hand on the bow
        Rw = Mbow[t, :3, :3]; Ob = Mbow[t, :3, 3]
        Dh = Rw @ Rhold
        wrist = Ob + Rw @ g_bow - Dh @ (g_hand - rig.rp[I('RightHand')])
        p = rig.fk(D, hips)
        S = p[I('RightArm')]
        pole = S + (body(-0.55, 0.05, -0.8) if not cello else body(-0.8, -0.05, -0.55)) * 0.3
        if pole[0] < wall_x + 0.03: pole[0] = wall_x + 0.03
        if wrist[0] < wall_x: wrist = wrist.copy(); wrist[0] = wall_x
        res_r.append(arm_ik(D, p, 'Right', wrist, Dh, pole, xmin=wall_x + 0.02))
        for fn, a in (('Index', (30, 52, 28)), ('Middle', (38, 58, 30)), ('Ring', (40, 58, 30)), ('Pinky', (24, 50, 30))):
            curl(D, 'Right', fn, a)
        thumb(D, 'Right', 38, (8, 26, 22))
        p = rig.fk(D, hips)
        # the bow follows the hand exactly (IK may fall short at full reach)
        Mbow[t, :3, 3] = p[I('RightHand')] + D[I('RightHand')] @ (g_hand - rig.rp[I('RightHand')]) - Rw @ g_bow
        M[t] = rig.mats(D, p)
        if t == tmid: Dfix, pfix = D.copy(), p.copy()
    # ---------- seated corrective, baked into the rest mesh: at the mid-clip pose, whatever is below the cushion
    # (flesh, jacket hems, the back of the skirts) is laid flat on it, and nothing reaches into the backrest
    back = 1.1 if seatx > 1 else 0.1
    v = rig.skin(Dfix, pfix)
    y_front = seatx - (back + 0.54); y_back = seatx - (back + 0.04)
    top = CUSHION - 0.006
    new = v.copy()
    on_seat = (v[:, 1] > y_front + 0.035) & (v[:, 1] < y_back + 0.2) & (v[:, 2] < top) & (v[:, 2] > 0.25)
    edge = np.clip((v[:, 1] - (y_front + 0.035)) / 0.05, 0, 1)                    # ease in from the cushion's rounded front
    new[on_seat, 2] = v[on_seat, 2] + (top + 0.25 * (v[on_seat, 2] - top).clip(-0.02, 0) - v[on_seat, 2]) * edge[on_seat]
    ysurf = seatx - (back + 0.058 + (0.80 - new[:, 2]) * np.tan(np.radians(10)))  # the padded back, tilted 10 degrees
    into_back = (new[:, 1] > ysurf) & (new[:, 2] > CUSHION) & (new[:, 2] < 1.14)
    new[into_back, 1] = ysurf[into_back]
    moved = on_seat | into_back
    Dv = np.zeros((len(v), 3, 3))
    for k in range(4):
        Dv += rig.W[:, k, None, None] * Dfix[rig.I[:, k]]
    Vfix = rig.V.copy()
    Vfix[moved] += np.einsum('nij,nj->ni', np.linalg.inv(Dv[moved]), (new - v)[moved])
    np.savez_compressed(f'{WORK}/solve/{person}_fix.npz', V=Vfix, moved=moved)
    diag['corrective'] = dict(on_seat=int(on_seat.sum()), into_back=int(into_back.sum()), max_mm=float(np.abs(new - v).max() * 1000))
    diag['left_ik_miss_mm'] = [float(np.mean(res_l) * 1000), float(np.max(res_l) * 1000)]
    diag['right_ik_miss_mm'] = [float(np.mean(res_r) * 1000), float(np.max(res_r) * 1000)]
    diag['right_wrist_min_x'] = float(M[:, I('RightHand'), 0, 3].min()); diag['wall_x'] = float(wall_x)
    diag['right_elbow_min_x'] = float(M[:, I('RightForeArm'), 0, 3].min())
    diag['shift_range'] = [float(shift.min()), float(shift.max())]
    np.savez_compressed(f'{WORK}/solve/{person}.npz', bones=M.astype(np.float32), names=np.array(rig.full),
                        instrument=Minst.astype(np.float32), bow=Mbow.astype(np.float32), u=u, on=on_w, sound=sound, lap=lap)
    print(person, json.dumps(diag))
    return dict(instrument=inst, bow=cfg['bowname'], seat=cfg['seat'], diag=diag, files=dict(instrument=INSTR[person]['instrument']['file'], bow=INSTR[person]['bow']['file']),
                bowing='audio note onsets (alternating strokes)', on=cfg['on'], sound=cfg['sound'])

out = {'fps': FPS, 'frames': N, 'cushion_top': CUSHION, 'onsets': ONS.round(2).tolist(), 'players': {}}
old = f'{WORK}/solve/quartet.json'
if ONLY and os.path.exists(old): out = json.load(open(old))
for person in PLAYERS:
    if ONLY and person != ONLY: continue
    out['players'][person] = solve(person)
json.dump(out, open(old, 'w'), indent=1)
print('onsets', len(ONS), 'mean gap', np.diff(ONS).mean().round(2))
