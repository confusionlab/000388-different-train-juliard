# Shared maths and the rig class of the 3D quartet solvers (from quartet3d_solve.py; used by perf_solve.py).
# Seat frame C (Blender axes): origin on the floor under the pelvis, +Z up, the player faces about -Y, +X = the player's left.
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial.transform import Rotation as Rot

P0 = np.array([[0, 0, 1.0], [1, 0, 0], [0, 1, 0]])     # mocap world (x right, y up, z to the camera) -> C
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
def timeline(keys, N):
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

