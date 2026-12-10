"""Hands lab cameras: per-frame targets and camera paths from a bake (pure Python; hl_build.py uses it inside the editor, and it runs
stand-alone on a bake for checks without Unreal):

    T:/dt-work/venv/Scripts/python.exe tools/musician/unreal/hl_cams.py <bake>/cello_props.json [--frames 0-1925] [--json out.json]

Everything is in the MetaHuman's component space (cm, Unreal axes); `bones[f]` maps bone names to component positions (in the editor
from the imported AnimSequence, stand-alone from forward kinematics of the anim JSON: `fk_bones`).

What the bake gives and how the cameras use it
* bow on the string: the hair line (bf_to_component, BF x axis over the hair length) against each string's axis (if_to_component, the
  spec's bridge / nut points). Distance <= string radius + half the hair thickness + 2.5 mm -> on (weight 1), >= 6 mm -> off, smoothed.
  Off the string the bow cameras hold the last on-string target expressed in the instrument frame (IF), so they ride with the instrument
  and never follow the bow / hand down to the knee during rests; on again they blend back (`hold`).
* stops: the motion bake's finger contacts (qa.json debug.contacts: fingers 1-4, then the thumb, rig metres). A finger stops when its
  contact lies within 0.6 string spacings of a string (across) and no more than 1.5 mm above that string's axis, inside the board.
* camera placement: an offset from the target in the player's frame (forward / her left / up) or in the instrument frame (IF: x treble,
  y up the neck, z out of the top; `side` flips x to the hand's side or away from the head). With `auto` the offset direction is chosen
  once per render among rotations of the configured one (0-60 deg) by visibility: the camera must stay >= 4 cm clear of the body
  capsules and see the target past the body capsules, the instrument's body slab and its neck, on as many frames as possible; per frame
  the camera then only moves along its line to the target when it would be inside the body ("boom" shortening).
* smoothing: a critically damped second-order follow run forward and then backward over the take (zero lag, no overshoot, no jitter);
  `follow` = the time constant in seconds (1 / omega)."""
import json
import math
import os
import sys

# ------------------------------------------------------------------------------------------------ small vector math
def add(a, b): return tuple(x + y for x, y in zip(a, b))
def sub(a, b): return tuple(x - y for x, y in zip(a, b))
def mul(a, s): return tuple(x * s for x in a)
def dot(a, b): return sum(x * y for x, y in zip(a, b))
def norm(a): return math.sqrt(dot(a, a))
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def unit(a):
    n = norm(a)
    return mul(a, 1.0 / n) if n > 1e-12 else a
def lerp(a, b, t): return tuple(x + (y - x) * t for x, y in zip(a, b))
def mean(pts):
    pts = list(pts)
    return tuple(sum(p[i] for p in pts) / len(pts) for i in range(3)) if pts else None
def smoothstep(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def mat_pt(m, v):
    """column-major 4x4 (16 numbers) applied to a point"""
    return tuple(m[r] * v[0] + m[4 + r] * v[1] + m[8 + r] * v[2] + m[12 + r] for r in range(3))


def mat_inv_pt(m, p):
    """inverse of a column-major 4x4 whose 3x3 columns are orthogonal with equal length (IF / BF m -> component cm: length 100)"""
    d = sub(p, (m[12], m[13], m[14]))
    cols = [(m[0], m[1], m[2]), (m[4], m[5], m[6]), (m[8], m[9], m[10])]
    return tuple(dot(c, d) / dot(c, c) for c in cols)


def mat_axis(m, k):
    return unit((m[4 * k], m[4 * k + 1], m[4 * k + 2]))


def closest_between_segments(a0, a1, b0, b1):
    """closest points of segments a0-a1 and b0-b1 -> (pa, pb, s, t)"""
    d1, d2, r = sub(a1, a0), sub(b1, b0), sub(a0, b0)
    a, e, f = dot(d1, d1), dot(d2, d2), dot(d2, r)
    c, b = dot(d1, r), dot(d1, d2)
    den = a * e - b * b
    s = min(max((b * f - c * e) / den, 0.0), 1.0) if den > 1e-12 else 0.0
    t = (b * s + f) / e if e > 1e-12 else 0.0
    if t < 0:
        t, s = 0.0, min(max(-c / a, 0.0), 1.0)
    elif t > 1:
        t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    return add(a0, mul(d1, s)), add(b0, mul(d2, t)), s, t


def point_segment_dist(p, a, b):
    ab = sub(b, a)
    t = min(max(dot(sub(p, a), ab) / max(dot(ab, ab), 1e-12), 0.0), 1.0)
    return norm(sub(p, add(a, mul(ab, t))))


def rotate(v, axis, ang):
    """Rodrigues"""
    k = unit(axis)
    c, s = math.cos(ang), math.sin(ang)
    return add(add(mul(v, c), mul(cross(k, v), s)), mul(k, dot(k, v) * (1 - c)))


# ------------------------------------------------------------------------------------------------ smoothing
def damp(vals, follow, fps=30.0, sub_steps=4):
    """critically damped follow, forward then backward (zero phase). vals: list of tuples; follow: time constant s (0 = none)"""
    if not vals or follow <= 0:
        return list(vals)
    w = 1.0 / follow
    dt = 1.0 / fps / sub_steps

    def one(seq):
        x, v, out = list(seq[0]), [0.0] * len(seq[0]), []
        for u in seq:
            for _ in range(sub_steps):
                for i in range(len(x)):
                    a = w * w * (u[i] - x[i]) - 2 * w * v[i]
                    v[i] += a * dt
                    x[i] += v[i] * dt
            out.append(tuple(x))
        return out
    return one(one(list(vals))[::-1])[::-1]


def damp1(vals, follow, fps=30.0):
    return [v[0] for v in damp([(x,) for x in vals], follow, fps)]


# ------------------------------------------------------------------------------------------------ forward kinematics (stand-alone)
def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def qrot(q, v):
    x, y, z, w = q
    u = (x, y, z)
    t = mul(cross(u, v), 2.0)
    return add(add(v, mul(t, w)), cross(u, t))


def fk_bones(anim, frames, names):
    """component positions of `names` per frame from an anim JSON (UE local p / q per keyed bone, "rest" for the others)"""
    rest, keyed = anim["rest"], anim["bones"]
    need = set()
    for n in names:
        b = n
        while b and b in rest:
            need.add(b)
            b = rest[b]["parent"]
    order, seen = [], set()

    def visit(b):
        if b in seen or b not in rest:
            return
        if rest[b]["parent"]:
            visit(rest[b]["parent"])
        seen.add(b)
        order.append(b)
    for b in need:
        visit(b)
    # "rest" holds COMPONENT-space reference transforms: the local of an unkeyed bone = inverse(parent rest) * rest
    def qinv(q):
        return (-q[0], -q[1], -q[2], q[3])
    rest_local = {}
    for b in order:
        par = rest[b]["parent"]
        q, p = tuple(rest[b]["q"]), tuple(rest[b]["p"])
        if par and par in rest:
            pq, pp = tuple(rest[par]["q"]), tuple(rest[par]["p"])
            rest_local[b] = (qmul(qinv(pq), q), qrot(qinv(pq), sub(p, pp)))
        else:
            rest_local[b] = (q, p)
    out = {}
    for f in frames:
        W = {}
        for b in order:
            k = keyed.get(b)
            p = tuple(k["p"][f]) if k else rest_local[b][1]
            q = tuple(k["q"][f]) if k else rest_local[b][0]
            par = rest[b]["parent"]
            if par and par in W:
                pq, pp = W[par]
                W[b] = (qmul(pq, q), add(pp, qrot(pq, p)))
            else:
                W[b] = (q, p)
        out[f] = {n: W[n][1] for n in names if n in W}
    return out


# ------------------------------------------------------------------------------------------------ the bake
CAPSULES = [("head", "head", 11.0, (0, 0, 9)), ("neck_01", "head", 6.0, None), ("spine_03", "neck_01", 14.0, None),
            ("pelvis", "spine_03", 14.0, None), ("upperarm_l", "lowerarm_l", 5.5, None), ("upperarm_r", "lowerarm_r", 5.5, None),
            ("lowerarm_l", "hand_l", 4.5, None), ("lowerarm_r", "hand_r", 4.5, None), ("thigh_l", "calf_l", 8.5, None),
            ("thigh_r", "calf_r", 8.5, None), ("calf_l", "foot_l", 6.0, None), ("calf_r", "foot_r", 6.0, None)]
BONES = sorted({"pelvis", "head", "neck_01", "spine_03", "spine_05", "clavicle_l", "clavicle_r", "upperarm_l", "upperarm_r",
                "lowerarm_l", "lowerarm_r", "hand_l", "hand_r", "thigh_l", "thigh_r", "calf_l", "calf_r", "foot_l", "foot_r",
                "index_03_l", "middle_03_l", "ring_03_l", "pinky_03_l", "thumb_03_l", "middle_01_l", "index_01_l",
                "index_02_r", "middle_02_r", "thumb_03_r", "index_03_r",
                # motion round 8: the whole left hand for the LeftHand camera's framing (hand_l_frame)
                "index_02_l", "middle_02_l", "ring_02_l", "pinky_02_l", "thumb_02_l", "ring_01_l", "pinky_01_l"})
RIBS = {"cello": 0.12, "violin": 0.032, "viola": 0.038}


def to_ue(p):
    """motion rig metres -> component cm (src/musician/motion/rig.js toUEPos)"""
    return (p[0] * 100.0, -p[1] * 100.0, p[2] * 100.0)


class Bake:
    """one placement's bake: props.json (+ the instrument / bow specs it names, + <kind>_qa.json next to it when present)"""

    def __init__(self, props_path, repo=None, props=None, qa=True):
        self.path = props_path
        self.repo = repo or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
        self.P = props or json.load(open(props_path))
        self.n = int(self.P["frames"])
        tr = self.P["props"]
        self.Mi = tr.get("instrument", {}).get("if_to_component")
        self.Mb = tr.get("bow", {}).get("bf_to_component")
        self.motion = bool(self.Mi and self.Mb)
        self.spec = self.bow = None
        self.kind = None
        sp = self.P.get("instrument_spec")
        if sp and sp != "provisional":
            sp = sp if os.path.isabs(sp) else os.path.join(self.repo, sp)
            if os.path.exists(sp):
                self.spec = json.load(open(sp))
                self.kind = self.spec.get("kind")
                bp = os.path.join(os.path.dirname(sp), f"{self.kind}_bow.json")
                if os.path.exists(bp):
                    self.bow = json.load(open(bp))
        self.qa = None
        if qa and self.motion:
            qp = props_path.replace("_props.json", "_qa.json")
            if os.path.exists(qp):
                self.qa = json.load(open(qp))
        self._bow = None
        self._stops = None

    # ---- instrument geometry (IF metres)
    def strings(self):
        return [(tuple(s["bridge"]), tuple(s["nut"]), float(s.get("radius", 0.0005))) for s in self.spec["strings"]]

    def string_mid(self, y):
        """point on the strings' centre line at IF y (m)"""
        st = self.strings()
        b = mean(s[0] for s in st)
        n = mean(s[1] for s in st)
        return lerp(b, n, (y - b[1]) / (n[1] - b[1]))

    def body_inside(self, q):
        """IF point (m) inside the instrument's body slab? (bouts from the spec, z between the top's arch and the back)"""
        b, kind = self.spec["body"], self.kind or "cello"
        y_lo = b.get("end_button", [0, b["lower_bout_y"] - 0.15, 0])[1]
        y_hi = self.spec["neck"].get("heel_y", b["upper_bout_y"] + 0.1)
        if not (y_lo <= q[1] <= y_hi):
            return False
        prof = [(y_lo, 0.3 * b["lower_bout_width"] / 2), (b["lower_bout_y"], b["lower_bout_width"] / 2), (b["c_bout_y"], b["c_bout_width"] / 2),
                (b["upper_bout_y"], b["upper_bout_width"] / 2), (y_hi, 0.3 * b["upper_bout_width"] / 2)]
        hw = prof[-1][1]
        for (y0, w0), (y1, w1) in zip(prof, prof[1:]):
            if y0 <= q[1] <= y1:
                hw = w0 + (w1 - w0) * (q[1] - y0) / max(y1 - y0, 1e-9)
                break
        if abs(q[0]) > hw:
            return False
        top = b.get("top_plate_at_bridge", [0, 0, -0.03])[2]
        arch = 0.1 * b["lower_bout_width"]
        return top - RIBS.get(kind, 0.05) - arch * 0.5 <= q[2] <= top + arch * 0.6

    def neck_dist(self, q):
        """distance (m) of an IF point from the neck + fingerboard capsule (heel -> nut, under the strings)"""
        fb = self.spec["fingerboard"]
        r = 0.022 if (self.kind or "cello") == "cello" else 0.013
        a = (0.0, self.spec["neck"].get("heel_y", fb["end_y"]), -r * 0.8)
        c = (0.0, fb["nut_y"] + 0.02, -r * 0.8)
        return point_segment_dist(q, a, c) - r

    # ---- bow on the string (per frame)
    def bow_track(self):
        if self._bow is not None:
            return self._bow
        n, st = self.n, self.strings() if self.spec else []
        L = float(self.bow.get("hair_length", 0.62)) if self.bow else 0.62
        ht = float(self.bow.get("hair_thickness", 0.0009)) if self.bow else 0.0009
        thumb = tuple(self.bow["frog"]["thumb"]) if self.bow and "thumb" in self.bow.get("frog", {}) else (-0.006, 0.0, 0.014)
        d_on, contact, string, frog, along = [], [], [], [], []
        for f in range(n):
            Mi, Mb = self.Mi[f], self.Mb[f]
            h0, h1 = mat_pt(Mb, (0, 0, 0)), mat_pt(Mb, (L, 0, 0))
            best = (1e9, None, None, None)
            for i, (b, nu, r) in enumerate(st):
                s0, s1 = mat_pt(Mi, b), mat_pt(Mi, nu)
                pa, pb, s, t = closest_between_segments(s0, s1, h0, h1)
                d = norm(sub(pa, pb)) - (r + ht / 2) * 100.0
                if 0.0 < t < 1.0 and s < 0.35 and d < best[0]:
                    best = (d, mul(add(pa, pb), 0.5), i, t)
            if best[1] is None:                         # nothing in the playing region: the hair's middle against the centre line
                s0, s1 = mat_pt(Mi, self.string_mid(0.0)), mat_pt(Mi, self.string_mid(0.6))
                pa, pb, s, t = closest_between_segments(s0, s1, h0, h1)
                best = (norm(sub(pa, pb)), mul(add(pa, pb), 0.5), None, t)
            d_on.append(best[0])
            contact.append(best[1])
            string.append(best[2])
            along.append(best[3])
            frog.append(mat_pt(Mb, thumb))
        raw = [1.0 - smoothstep(0.25, 0.6, d) for d in d_on]     # cm above contact: <= 2.5 mm on, >= 6 mm off
        w = [min(max(v, 0.0), 1.0) for v in damp1(raw, 0.06)]
        self._bow = {"gap_cm": d_on, "on": w, "on_raw": raw, "contact": contact, "string": string, "frog": frog, "u": along}
        return self._bow

    # ---- left-hand stops (per frame, from the bake's finger contacts)
    def stop_track(self):
        if self._stops is not None:
            return self._stops
        res = {"fingers": [None] * self.n, "thumb": [None] * self.n, "stops": [[] for _ in range(self.n)]}
        if not (self.qa and self.spec):
            self._stops = res
            return res
        st = self.strings()
        fb = self.spec["fingerboard"]
        sp = abs(st[1][1][0] - st[0][1][0]) if len(st) > 1 else 0.008
        dbg, T = self.qa.get("debug", []), self.qa.get("instrument", [])
        for f in range(min(self.n, len(dbg), len(T))):
            d = dbg[f] or {}
            cs = d.get("contacts") or []
            if len(cs) < 5:
                continue
            R, p = T[f][:9], T[f][9:12]
            cols = [R[0:3], R[3:6], R[6:9]]
            fingers = [to_ue(c) for c in cs[:4]]
            res["fingers"][f] = fingers
            res["thumb"][f] = to_ue(cs[4])
            for k, c in enumerate(cs[:4]):
                q = tuple(dot(col, sub(c, p)) for col in cols)              # IF m
                if not (fb["end_y"] - 0.01 <= q[1] <= fb["nut_y"] + 0.005):
                    continue
                best = None
                for i, (b, nu, r) in enumerate(st):
                    t = (q[1] - b[1]) / (nu[1] - b[1])
                    sx, sz = b[0] + (nu[0] - b[0]) * t, b[2] + (nu[2] - b[2]) * t
                    dx, dz = q[0] - sx, q[2] - sz
                    if abs(dx) < 0.6 * sp and dz < 0.0015 and (best is None or abs(dx) < best[0]):
                        best = (abs(dx), i)
                if best:
                    res["stops"][f].append({"finger": k + 1, "string": best[1], "p": fingers[k], "if": q})
        self._stops = res
        return res


# ------------------------------------------------------------------------------------------------ camera rig
class CamRig:
    """targets and camera paths for one placement. bones: {frame: {bone: (x, y, z)}} for the frames `fr` (component cm)."""

    def __init__(self, bake, bones, fr, fps=30.0):
        self.B, self.bones, self.fr, self.fps = bake, bones, list(fr), fps
        B0 = bones[self.fr[0]]
        L = unit((B0["clavicle_l"][0] - B0["clavicle_r"][0], B0["clavicle_l"][1] - B0["clavicle_r"][1], 0.0))
        F = unit(cross((0.0, 0.0, 1.0), L))
        if dot(F, sub(mean([B0["hand_l"], B0["hand_r"]]), B0["pelvis"])) < 0:
            F = mul(F, -1.0)
        self.F, self.L, self.U = F, L, (0.0, 0.0, 1.0)
        self.report = {}

    # ---- held targets: off the string, keep the last on-string point in the instrument frame
    def _held(self, pts, w):
        B, fr = self.B, self.fr
        Mi = B.Mi
        last = None
        # first on-string frame (backward fill before it)
        first = next((f for f in fr if w[f] > 0.5), None)
        if first is not None:
            last = mat_inv_pt(Mi[first], pts[first])
        out = []
        for f in fr:
            if w[f] > 0.5:
                last = mat_inv_pt(Mi[f], pts[f])
            if last is None:
                out.append(pts[f])
            else:
                out.append(lerp(mat_pt(Mi[f], last), pts[f], w[f]))
        return out

    def raw_target(self, kind, cs=None):
        """per frame (over self.fr) target point of a kind"""
        B, bones, fr = self.B, self.bones, self.fr
        if kind == "body":
            m = mean(mean([bones[f]["pelvis"], bones[f]["head"]]) for f in fr)
            return [m] * len(fr)
        if kind == "chest":
            m = mean(bones[f]["spine_05"] for f in fr)
            return [m] * len(fr)
        if kind == "fingers_l":
            return [mean([bones[f]["index_03_l"], bones[f]["middle_03_l"], bones[f]["ring_03_l"]]) for f in fr]
        if kind == "thumb_l":
            stp = B.stop_track() if B.motion else None
            if stp and all(stp["thumb"][f] for f in fr):
                return [lerp(stp["thumb"][f], bones[f]["middle_01_l"], 0.25) for f in fr]
            return [add(mul(bones[f]["thumb_03_l"], 0.6), mul(bones[f]["middle_01_l"], 0.4)) for f in fr]
        if kind == "stops_l":
            # the left hand + the board around the active stops: 55 % the stops (else the fingertips), 45 % the hand (wrist - knuckles)
            stp = B.stop_track() if B.motion else None
            out = []
            for f in fr:
                hand = mean([bones[f]["hand_l"], bones[f]["middle_01_l"], bones[f]["index_01_l"]])
                tips = None
                if stp and stp["stops"][f]:
                    tips = mean(s["p"] for s in stp["stops"][f])
                elif stp and stp["fingers"][f]:
                    tips = mean(stp["fingers"][f])
                else:
                    tips = mean([bones[f]["index_03_l"], bones[f]["middle_03_l"], bones[f]["ring_03_l"], bones[f]["pinky_03_l"]])
                out.append(lerp(hand, tips, 0.55))
            return out
        if kind == "hand_l_frame":
            # motion round 8 (lab m10: the raised high-position hand left the LeftHand frame, its lifted index above the top edge): the
            # whole hand - wrist, base knuckles, every fingertip (extrapolated from the end joint along the middle phalanx, 2.2 cm; the
            # thumb's 2.5 cm) and the active stops - as a box; the target is the box centre, its half-diagonal the extent (self.extent,
            # used by "fit" to set the boom length)
            stp = B.stop_track() if B.motion else None
            out, ext = [], []
            for f in fr:
                b = bones[f]
                pts = [b["hand_l"], b["index_01_l"], b["pinky_01_l"]]
                for n in ("index", "middle", "ring", "pinky", "thumb"):
                    p3, p2 = b[n + "_03_l"], b[n + "_02_l"]
                    pts.append(add(p3, mul(unit(sub(p3, p2)), 2.5 if n == "thumb" else 2.2)))
                if stp and stp["stops"][f]:
                    pts += [s["p"] for s in stp["stops"][f]]
                lo = [min(q[i] for q in pts) for i in range(3)]
                hi = [max(q[i] for q in pts) for i in range(3)]
                out.append(tuple(0.5 * (l + h) for l, h in zip(lo, hi)))
                ext.append(0.5 * norm(sub(hi, lo)))
            self.extent = getattr(self, "extent", {})
            self.extent[kind] = ext
            return out
        if kind == "board_stops":
            # Fingerboard camera's look-at: the string centre line at the stops' mean IF y (held while all fingers are up)
            stp = B.stop_track()
            fb = B.spec["fingerboard"]
            ys, last = [], None
            for f in fr:
                if stp["stops"][f]:
                    last = sum(s["if"][1] for s in stp["stops"][f]) / len(stp["stops"][f])
                ys.append(last)
            first = next((y for y in ys if y is not None), 0.5 * (fb["nut_y"] + fb["end_y"]))
            ys = [first if y is None else y for y in ys]
            ys = [min(max(y, fb["end_y"]), fb["nut_y"] - 0.03) for y in ys]
            # half-way between the stops and the bridge: both the stops and the sounding lengths are in the frame
            k = float((cs or {}).get("look_frac", 0.85))
            return [mat_pt(B.Mi[f], B.string_mid(k * y)) for f, y in zip(fr, ys)]
        if kind in ("contact", "frog") and B.motion and B.spec:
            bw = B.bow_track()
            if kind == "contact":
                pts = {f: bw["contact"][f] for f in fr}
            else:
                pts = {f: lerp(bw["frog"][f], mean([bones[f]["index_02_r"], bones[f]["middle_02_r"], bones[f]["thumb_03_r"]]), 0.5) for f in fr}
            return self._held(pts, bw["on"])
        if kind in ("contact", "frog"):
            return [mean([bones[f]["index_02_r"], bones[f]["middle_02_r"], bones[f]["thumb_03_r"]]) for f in fr]
        if kind == "hand_r":
            return [bones[f]["hand_r"] for f in fr]
        raise KeyError(kind)

    # ---- frames for offsets
    def _if_axes(self, f):
        M = self.B.Mi[f]
        return mat_axis(M, 0), mat_axis(M, 1), mat_axis(M, 2)

    def _side(self, rule, f):
        if rule in (None, 1, "1", "+1"):
            return 1.0
        if rule in (-1, "-1"):
            return -1.0
        M = self.B.Mi[f]
        if rule == "hand":
            return 1.0 if mat_inv_pt(M, self.bones[f]["hand_l"])[0] >= 0 else -1.0
        if rule == "away_head":
            return -1.0 if mat_inv_pt(M, self.bones[f]["head"])[0] >= 0 else 1.0
        return 1.0

    def offset_vec(self, cs, f, o=None):
        o = o or cs["offset"]
        if cs.get("frame") == "if" and self.B.motion:
            X, Y, Z = self._if_axes(f)
            s = self._side(cs.get("side"), f)
            return add(add(mul(X, s * o[0]), mul(Y, o[1])), mul(Z, o[2]))
        return add(add(mul(self.F, o[0]), mul(self.L, o[1])), mul(self.U, o[2]))

    # ---- obstacles
    def _capsules(self, f, exclude=()):
        b = self.bones[f]
        out = []
        for a, c, r, extra in CAPSULES:
            if a in exclude or a not in b or c not in b:
                continue
            p0 = b[a]
            p1 = add(b[c], extra) if extra else b[c]
            out.append((p0, p1, r))
        return out

    def clear_pos(self, p, f, margin=4.0):
        return min((point_segment_dist(p, a, c) - r for a, c, r in self._capsules(f)), default=99.0) >= margin

    def sight(self, cam, tgt, f, exclude=(), skip_end=3.0, steps=24):
        """True when the segment camera -> target (minus its last skip_end cm) misses the body capsules and the instrument"""
        caps = self._capsules(f, exclude)
        d = sub(tgt, cam)
        Ln = norm(d)
        if Ln < 1e-6:
            return True
        Mi = self.B.Mi[f] if self.B.motion and self.B.spec else None
        for i in range(1, steps):
            t = i / steps
            if t * Ln > Ln - skip_end:
                break
            p = add(cam, mul(d, t))
            for a, c, r in caps:
                if point_segment_dist(p, a, c) < r * 0.85:
                    return False
            if Mi is not None:
                q = mat_inv_pt(Mi, p)                                      # IF metres
                if self.B.body_inside(q) or self.B.neck_dist(q) < 0.0:
                    return False
        return True

    # ---- one camera
    def camera(self, name, cs):
        fr = self.fr
        tg = self.raw_target(cs["target"], cs)
        follow = float(cs.get("follow", 0.25))
        tg_s = damp(tg, follow, self.fps) if cs["target"] not in ("body", "chest") else tg
        look = tg_s
        if cs.get("look"):
            look = damp(self.raw_target(cs["look"], cs), float(cs.get("look_follow", follow)), self.fps)
        excl = tuple(cs.get("exclude", ()))
        rep = {"target": cs["target"], "follow_s": follow}
        if cs.get("anchor_if") and self.B.motion:
            # camera fixed to the instrument (IF point, cm), looking at `look`
            a = tuple(v / 100.0 for v in cs["anchor_if"])
            base = self.B.string_mid(0.0)
            pos = [mat_pt(self.B.Mi[f], add(base, a)) for f in fr]
            pos = damp(pos, float(cs.get("pos_follow", 0.15)), self.fps)
            rep["anchor_if_cm"] = cs["anchor_if"]
        else:
            o0 = tuple(cs["offset"])
            cands = [(0.0, o0)]
            if cs.get("auto"):
                cands = []
                for yaw in (0, -20, 20, -40, 40, -60, 60):
                    for pit in (0, -20, 20, -40, 40):
                        o = rotate(o0, (0, 0, 1), math.radians(yaw))
                        hz = unit(cross((0, 0, 1), o)) if norm(cross((0, 0, 1), o)) > 1e-6 else (1, 0, 0)
                        o = rotate(o, hz, math.radians(pit))
                        cands.append((math.hypot(yaw, pit), o))
                cands.sort(key=lambda c: c[0])
            samp = fr[:: max(1, len(fr) // 120)]
            best = None
            for dev, o in cands:
                ok = 0
                for f in samp:
                    i = f - fr[0]
                    p = add(tg_s[i], self.offset_vec(cs, f, o))
                    if self.clear_pos(p, f) and self.sight(p, tg_s[i], f, excl):
                        ok += 1
                score = ok / len(samp) - 0.004 * dev            # 20 deg off costs 8 % visibility
                if best is None or score > best[0] + 1e-9:
                    best = (score, o, dev, ok / len(samp))
                if not cs.get("auto"):
                    break
                if ok == len(samp) and dev == 0.0:
                    break
            _, o, dev, vis = best
            rep.update({"offset": [round(v, 1) for v in o], "offset_deviation_deg": dev, "visible_share": round(vis, 3)})
            pos, shortened = [], 0
            # motion round 8: "fit" = the boom length per frame so the target's extent (hand_l_frame) fills the frame's height with this
            # margin (vertical field from the focal length and the 20.25 mm filmback height hl_build.py sets), never shorter than the
            # configured offset; damped like the target
            fit = None
            if cs.get("fit") and getattr(self, "extent", {}).get(cs["target"]):
                vhalf = math.atan(0.5 * float(cs.get("sensor_h", 20.25)) / float(cs.get("focal", 50)))
                ext = damp1(self.extent[cs["target"]], follow, self.fps)
                fit = [max(1.0, float(cs["fit"]) * e / math.tan(vhalf) / norm(o)) for e in ext]
                rep["fit_scale_p50_max"] = [round(sorted(fit)[len(fit) // 2], 2), round(max(fit), 2)]
            for i_, (f, t_) in enumerate(zip(fr, tg_s)):
                v = self.offset_vec(cs, f, o)
                if fit:
                    v = mul(v, fit[i_])
                p = add(t_, v)
                if not self.clear_pos(p, f, 2.0):
                    for s in (0.9, 0.8, 0.7, 0.6, 0.5, 0.4):
                        q = add(t_, mul(v, s))
                        if self.clear_pos(q, f, 2.0):
                            p = q
                            shortened += 1
                            break
                pos.append(p)
            pos = damp(pos, float(cs.get("pos_follow", follow)), self.fps)
            rep["boom_shortened_frames"] = shortened
        # final visibility of the target from the smoothed path
        if cs["target"] in ("body", "chest"):          # the target is inside the body: visibility means nothing for Wide / Side
            for k in ("visible_share", "offset_deviation_deg"):
                rep.pop(k, None)
        else:
            vis = [self.sight(p, l, f, excl) for f, p, l in zip(fr, pos, look)]
            rep["target_visible_share"] = round(sum(vis) / len(vis), 3)
        rep["jitter_cm_per_frame2_p99"] = round(sorted(norm(sub(add(pos[i + 1], pos[i - 1]), mul(pos[i], 2))) for i in range(1, len(pos) - 1))[int(0.99 * (len(pos) - 3))], 4) if len(pos) > 3 else 0.0
        self.report[name] = rep
        return pos, look


# ------------------------------------------------------------------------------------------------ stand-alone check
def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("props")
    ap.add_argument("--frames", default="")
    ap.add_argument("--cams", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    cfg = json.load(open(os.path.join(here, "handslab.json")))
    bake = Bake(a.props)
    anim = json.load(open(a.props.replace("_props.json", "_anim.json")))
    n = min(bake.n, int(anim["frames"]))
    f0, f1 = (int(x) for x in a.frames.split("-")) if a.frames else (0, n - 1)
    fr = list(range(f0, f1 + 1))
    bones = fk_bones(anim, fr, BONES)
    # FK against the bake's checks
    errs = [norm(sub(bones[c["frame"]][b], tuple(v))) for c in bake.P.get("checks", []) if c["frame"] in bones for b, v in c["component"].items() if b in bones[c["frame"]]]
    print(f"fk vs bake checks: max {max(errs):.4f} cm over {len(errs)}" if errs else "fk: no checks in range")
    if bake.motion and bake.spec:
        bw = bake.bow_track()
        on = [bw["on"][f] for f in fr]
        runs, prev = 0, None
        for v in on:
            s = v > 0.5
            if prev is not None and s != prev:
                runs += 1
            prev = s
        print(f"bow on the string {sum(v > 0.5 for v in on) / len(on):.1%} of frames, {runs} on/off changes; gap p50 "
              f"{sorted(bw['gap_cm'][f] for f in fr)[len(fr) // 2]:.3f} cm")
        st = bake.stop_track()
        ns = [len(st["stops"][f]) for f in fr]
        print(f"stops per frame: mean {sum(ns) / len(ns):.2f}, frames with none {sum(1 for x in ns if x == 0)}")
    kind = bake.kind or "cello"
    cams = cfg["cameras"]["cello" if kind == "cello" else "violin"]
    rig = CamRig(bake, bones, fr)
    want = a.cams.split(",") if a.cams else list(cams)
    out = {}
    for cn in want:
        pos, look = rig.camera(cn, cams[cn])
        out[cn] = {"pos": pos[:: 30], "look": look[:: 30]}
        print(cn, json.dumps(rig.report[cn]))
    if a.json:
        json.dump({"report": rig.report, "paths": out}, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
