"""The land outside the train: one deterministic plan shared by the Blender build (geometry) and the Unreal install (instances).

  python tools/unreal/land/land_plan.py [--out T:/unreal/musician/landscape/plan] [--seed 1940]

Frame: metres, Unreal axes, LOCAL to the actor Land_Rig: x along the line (the train runs to +x), y towards the quartet's
windows, z up; the coach floor is z = 0. The sequences move Land_Rig from x = +HALF (frame 0) to -HALF (last frame), so the
piece of land abeam the coach at clip time t is local x = -HALF + SPEED * t (plus the camera's own x).

Pure numpy (Blender imports this module for the terrain heights); PIL is only used by main() for the field map.
Writes <out>/plan.json (landmarks, structures, instances) and <out>/fieldmap.png (field types for the terrain material).
"""
import json, math, os

import numpy as np

SPEED = 22.0                           # m/s, dt_config train_speed_mps
FRAMES = 1700
FPS = 30000 / 1001
HALF = SPEED * FRAMES / FPS / 2        # 623.97 m
RT = -1.22                             # rail top (coach floor 1.22 m above the rail)
TRACKS = (0.0, 4.0)                    # track centres (our track under the coach, the neighbouring one on the quartet's side)
GAUGE = 1.435
SLEEPER_TOP = RT - 0.172               # rail 0.152 + tie plate 0.02
BALLAST = (-1.75, 5.75)                # ballast top width (y)
POLE_Y = 10.6                          # telegraph line on the quartet's side
FENCE_Y = (16.5, -12.0)                # right-of-way fences
X_DET = 1150.0                         # detailed strip (sleepers, verge plants, fences): |x| < X_DET
X_MID = 2600.0                         # mid terrain / trees
X_FAR = 14000.0
FIELDMAP = {"x0": -2048.0, "y0": -1024.0, "size": 4096.0, "px": 4096}   # 1 m / texel

# field / ground types (fieldmap R channel = type * 32 + 16)
T_VERGE, T_PASTURE, T_WHEAT, T_STUBBLE, T_PLOUGH, T_HAY, T_YARD, T_WOOD = range(8)


def t2x(t, cam_x=1.0):
    """clip time (s) -> local x of the land abeam the camera"""
    return -HALF + SPEED * t + cam_x


# ------------------------------------------------------------------------------------------------------------------ noise
def _hash(ix, iy, seed):
    h = (ix.astype(np.int64) * 374761393 + iy.astype(np.int64) * 668265263 + seed * 2147483647) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFF) / float(0xFFFFFF)


def vnoise(x, y, seed=0):
    x = np.asarray(x, float); y = np.asarray(y, float)
    ix = np.floor(x); iy = np.floor(y)
    fx = x - ix; fy = y - iy
    ux = fx * fx * (3 - 2 * fx); uy = fy * fy * (3 - 2 * fy)
    ix = ix.astype(np.int64); iy = iy.astype(np.int64)
    a = _hash(ix, iy, seed); b = _hash(ix + 1, iy, seed); c = _hash(ix, iy + 1, seed); d = _hash(ix + 1, iy + 1, seed)
    return (a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy) * 2 - 1          # -1 .. 1


def fbm(x, y, oct=4, seed=0, lac=2.03, gain=0.5):
    s = 0.0; amp = 1.0; f = 1.0; n = 0.0
    for i in range(oct):
        s = s + amp * vnoise(x * f, y * f, seed + i * 17)
        n += amp; amp *= gain; f *= lac
    return s / n


def smooth(e0, e1, x):
    t = np.clip((np.asarray(x, float) - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


# ------------------------------------------------------------------------------------------------------------------ landmarks
# clip times chosen on the recording (T:/unreal/metahuman/src/audio/quartet.wav): accents every 4 s from 22 to 38 s, a calm
# stretch 40-51 s, the build-up from 52 s
LANDMARKS = {
    "crossing": {"t": 8.5,  "side": 1, "note": "level crossing, country road, crossbucks"},
    "farm_a":   {"t": 14.5, "side": 1, "y": 95.0, "note": "farmstead: red barn, white house, silo, windpump, shocks of wheat"},
    "station":  {"t": 24.0, "side": 1, "note": "country station: platform, depot, water tower, grain elevator, semaphore"},
    "village":  {"t": 34.0, "side": 1, "y": 420.0, "note": "village with a white church steeple on a rise"},
    "river":    {"t": 44.5, "side": 1, "note": "river and the deck-girder bridge (through girders right outside the window)"},
    "farm_b":   {"t": 53.0, "side": 1, "y": 160.0, "note": "second farm, orchard, windbreak"},
    "farm_c":   {"t": 3.0,  "side": -1, "y": -110.0, "note": "farm on the aisle side (Window camera)"},
}
for _k, _v in LANDMARKS.items():
    _v["x"] = round(t2x(_v["t"]), 2)
RIVER_HALF_SPAN = 34.0                 # bridge from x_r - 34 to x_r + 34
STATION_LEN = 130.0


# ------------------------------------------------------------------------------------------------------------------ terrain
def field_level(x, y):
    """ground height away from the railway (m): rolling fields, hills behind on both sides, the river valley, the village rise"""
    x = np.asarray(x, float); y = np.asarray(y, float)
    ay = np.abs(y)
    emb = -0.9 - 1.6 * (0.5 + 0.5 * fbm(x / 420.0, 3.1, 3, seed=5))                   # line on a low embankment, 0.9 .. 2.5 m
    roll = (1.0 + 7.0 * smooth(20, 500, ay)) * fbm(x / 380.0, y / 380.0, 4, seed=11)
    hills_p = (210.0 * smooth(1300, 4200, y) * (0.55 + 0.45 * fbm(x / 1800.0, 1.7, 4, seed=21))
               + 45.0 * smooth(500, 1600, y) * (0.5 + 0.5 * fbm(x / 700.0, y / 700.0, 3, seed=23)))
    hills_n = 90.0 * smooth(1100, 3800, -y) * (0.5 + 0.5 * fbm(x / 1500.0, 4.3, 4, seed=31))
    far_ridge = 380.0 * smooth(5000, 9000, ay) * (0.6 + 0.4 * fbm(x / 3000.0, y / 3000.0, 3, seed=41))
    z = RT - 0.35 + emb + roll + hills_p + hills_n + far_ridge
    # river valley across the line
    xr = LANDMARKS["river"]["x"]
    meander = 25.0 * np.sin(y / 140.0) + 12.0 * np.sin(y / 53.0 + 1.0)
    dr = np.abs(x - xr - meander)
    valley = smooth(140.0, 18.0, dr) * smooth(2600.0, 1400.0, ay)     # the valley fades out into the hills
    water = RT - 11.0
    z = z + np.minimum(0.0, (water - 0.8) - z) * valley
    # village rise
    v = LANDMARKS["village"]
    z = z + 14.0 * np.exp(-(((x - v["x"]) / 230.0) ** 2 + ((y - v["y"] - 40) / 200.0) ** 2))
    return z


def river_water_z():
    return RT - 11.0


def railway_profile(x, y, F):
    """blend of the railway formation (ballast, cess, embankment / cutting slopes) into the field level F"""
    a, b = BALLAST
    d = np.maximum(np.maximum(a - y, y - b), 0.0)                      # distance outside the ballast top
    zb = SLEEPER_TOP - 0.03
    zf = zb - 0.38
    z = np.where(d < 0.7, zb + (zf - zb) * smooth(0.0, 0.7, d), zf)  # ballast shoulder
    toe = 1.7 + 2.0 * np.abs(F - zf)                                     # cess 1 m, then 1:2 slope
    w = smooth(1.7, toe + 0.01, d)
    z = np.where(d < 1.7, z, zf + (F - zf) * w)
    # ditch at the toe where the land is level with / above the formation
    ditch = 0.45 * np.exp(-((d - toe - 0.8) / 0.8) ** 2) * smooth(-1.0, 0.2, F - zf)
    return z - ditch


def terrain_z(x, y):
    x = np.asarray(x, float); y = np.asarray(y, float)
    F = field_level(x, y)
    z = railway_profile(x, y, F)
    # bridge gap: the formation stops, the valley shows under the deck
    xr = LANDMARKS["river"]["x"]
    on_bridge = smooth(RIVER_HALF_SPAN + 6.0, RIVER_HALF_SPAN - 2.0, np.abs(x - xr))
    z = z + (np.minimum(F, z) - z) * on_bridge
    # level crossing: the road comes up to the rails over 40 m each side
    xc = LANDMARKS["crossing"]["x"]
    road = smooth(7.0, 3.0, np.abs(x - xc))
    zr = SLEEPER_TOP - 0.02
    ramp = smooth(45.0, 4.0, np.abs(y - 2.0))
    z = z + (zr + (F - zr) * (1 - ramp) - z) * road
    # station yard: level ground at the formation behind the platform
    xs = LANDMARKS["station"]["x"]
    yard = smooth(STATION_LEN / 2 + 60, STATION_LEN / 2 + 10, np.abs(x - xs)) * smooth(60.0, 30.0, y) * (y > 5.0)
    z = z + (SLEEPER_TOP - 0.45 - z) * yard * smooth(6.5, 9.0, y)
    return z


def ground_class(x, y):
    """per-vertex classes near the line (vertex colour of the terrain): R ballast, G cess / trodden, B ditch / damp, A verge grass"""
    x = np.asarray(x, float); y = np.asarray(y, float)
    a, b = BALLAST
    d = np.maximum(np.maximum(a - y, y - b), 0.0)
    xr = LANDMARKS["river"]["x"]
    br = smooth(RIVER_HALF_SPAN + 5, RIVER_HALF_SPAN - 1, np.abs(x - xr))
    ballast = smooth(1.05, 0.6, d + 0.15 * fbm(x / 3.0, y / 3.0, 2, seed=3)) * (1 - br)
    cess = smooth(2.4, 1.3, d) * (1 - ballast) * (1 - br)
    F = field_level(x, y)
    toe = 1.7 + 2.0 * np.abs(F - (SLEEPER_TOP - 0.41))
    damp = np.exp(-((d - toe - 0.8) / 1.2) ** 2) * smooth(-1.0, 0.2, F - (SLEEPER_TOP - 0.41))
    verge = smooth(1.2, 3.0, d) * smooth(14.0, 8.0, d)
    return np.stack([ballast, cess, damp, verge], -1)


# ------------------------------------------------------------------------------------------------------------------ layout
class Plan:
    def __init__(self, seed=1940):
        self.rng = np.random.default_rng(seed)
        self.seed = seed
        self.instances = {}            # kind -> [[x, y, z, yaw, scale, tilt_x, tilt_y]]
        self.protos = []               # prototype placements: {proto, x, y, z, yaw, s}
        self.structs = []              # one-off structures built in place: {kind, ...}
        self.roads = []                # polylines [[x, y], ...] with width
        self.fields = []               # polygons (axis-aligned-ish quads) with type
        self.keepout = []              # (x0, x1, y0, y1): no trees / random plants

    # -- helpers
    def z(self, x, y):
        return float(terrain_z(np.array([x]), np.array([y]))[0])

    def add(self, kind, x, y, yaw=None, s=1.0, tilt=0.0, z=None):
        r = self.rng
        yaw = float(r.uniform(0, 360)) if yaw is None else yaw
        z = self.z(x, y) if z is None else z
        tx, ty = (float(r.normal(0, tilt)), float(r.normal(0, tilt))) if tilt else (0.0, 0.0)
        self.instances.setdefault(kind, []).append([round(x, 3), round(y, 3), round(z, 3), round(yaw, 2), round(s, 3), round(tx, 2), round(ty, 2)])

    def proto(self, name, x, y, yaw=0.0, s=1.0, z=None, dz=0.0):
        z = self.z(x, y) if z is None else z
        self.protos.append({"proto": name, "x": round(x, 3), "y": round(y, 3), "z": round(z + dz, 3), "yaw": round(yaw, 2), "s": s})

    def blocked(self, x, y, pad=0.0):
        for x0, x1, y0, y1 in self.keepout:
            if x0 - pad <= x <= x1 + pad and y0 - pad <= y <= y1 + pad:
                return True
        return False

    # -- the line itself
    def railway(self):
        L = LANDMARKS
        # telegraph poles every 40 m (35-45), on the quartet's side; heavier lean near the river
        x = -X_MID
        i = 0
        while x < X_MID:
            xr = L["river"]["x"]
            y = POLE_Y + self.rng.normal(0, 0.15)
            if abs(x - xr) < RIVER_HALF_SPAN + 3:           # no pole on the bridge: the line jumps it on two taller poles
                x = xr + RIVER_HALF_SPAN + 4
                continue
            self.protos.append({"proto": "pole", "x": round(x, 2), "y": round(y, 2), "z": round(self.z(x, y), 3),
                                "yaw": round(float(self.rng.normal(0, 1.5)), 2), "s": 1.0,
                                "lean": [round(float(self.rng.normal(0, 0.8)), 2), round(float(self.rng.normal(0, 0.8)), 2)]})
            x += 40.0 + self.rng.uniform(-4, 4)
            i += 1
        # right-of-way fences: posts every 3.6 m, gaps at the crossing / station / river
        for side, fy in zip((1, -1), FENCE_Y):
            posts = []
            x = -X_DET
            while x < X_DET:
                gap = (abs(x - L["crossing"]["x"]) < 9 or abs(x - L["river"]["x"]) < RIVER_HALF_SPAN + 10
                       or (side > 0 and abs(x - L["station"]["x"]) < STATION_LEN / 2 + 30))
                if not gap:
                    y = fy + self.rng.normal(0, 0.05)
                    posts.append([round(x, 2), round(y, 2), round(self.z(x, y), 3)])
                else:
                    if posts:
                        self.structs.append({"kind": "fence", "posts": posts, "strands": [0.35, 0.65, 0.95, 1.2]})
                    posts = []
                x += 3.6 + self.rng.uniform(-0.3, 0.3)
            if posts:
                self.structs.append({"kind": "fence", "posts": posts, "strands": [0.35, 0.65, 0.95, 1.2]})
        # mileposts / whistle board / signal
        self.proto("whistle_post", L["crossing"]["x"] - 400, 7.8, yaw=0)
        self.proto("signal", L["station"]["x"] - STATION_LEN / 2 - 160, 7.2, yaw=0)
        self.proto("signal", L["station"]["x"] + STATION_LEN / 2 + 220, -2.6, yaw=180)
        for k in range(-3, 4):
            self.proto("milepost", -HALF + 805 * k + 210, 7.6, yaw=0)

    # -- fields: strips along x, bands along y, both sides
    def fields_layout(self):
        r = self.rng
        weights = {T_PASTURE: 0.26, T_WHEAT: 0.24, T_STUBBLE: 0.16, T_PLOUGH: 0.12, T_HAY: 0.17, T_WOOD: 0.05}
        types = list(weights); p = np.array(list(weights.values())); p /= p.sum()
        for side in (1, -1):
            x = FIELDMAP["x0"]
            while x < FIELDMAP["x0"] + FIELDMAP["size"]:
                w = float(r.uniform(90, 260))
                y = (FENCE_Y[0] if side > 0 else FENCE_Y[1])
                ylim = FIELDMAP["y0"] + FIELDMAP["size"] if side > 0 else FIELDMAP["y0"]
                while (y < ylim) if side > 0 else (y > ylim):
                    d = float(r.uniform(70, 280)) * (1 + abs(y) / 900.0)
                    t = int(r.choice(types, p=p))
                    y1 = y + side * d
                    self.fields.append({"x0": x, "x1": x + w, "y0": min(y, y1), "y1": max(y, y1), "type": t,
                                        "dir": float(r.choice([0.0, 90.0]) + r.normal(0, 4)), "var": float(r.uniform(0, 1)),
                                        "hedge": bool(r.uniform() < 0.45), "fence": bool(r.uniform() < 0.5)})
                    y = y1
                x += w

    def field_at(self, x, y):
        for f in self.fields:
            if f["x0"] <= x < f["x1"] and f["y0"] <= y < f["y1"]:
                return f
        return None

    # -- landmarks
    def landmarks(self):
        L = LANDMARKS
        r = self.rng
        # level crossing: road across the line, crossbucks, a farm lane off it
        xc = L["crossing"]["x"]
        self.roads.append({"pts": [[xc + 0.0, -900.0], [xc, -40.0], [xc, 0.0], [xc, 4.0], [xc, 60.0], [xc + 30.0, 240.0], [xc + 20.0, 700.0], [xc - 40.0, 1400.0]], "w": 5.0, "kind": "road"})
        self.structs.append({"kind": "crossing", "x": xc})
        self.proto("crossbuck", xc - 6.0, 8.2, yaw=0)
        self.proto("crossbuck", xc + 6.0, -4.2, yaw=180)
        self.keepout.append((xc - 12, xc + 12, -900, 1400))
        # farm A on the quartet's side
        self.farm(L["farm_a"]["x"], L["farm_a"]["y"], big=True, lane_to=(xc + 30.0, 240.0))
        # station
        xs = L["station"]["x"]
        self.structs.append({"kind": "platform", "x0": xs - STATION_LEN / 2, "x1": xs + STATION_LEN / 2, "y0": TRACKS[1] + 1.55, "y1": TRACKS[1] + 6.5, "h": RT + 0.38})
        self.proto("depot", xs - 8.0, TRACKS[1] + 11.5, yaw=0, z=RT + 0.38)
        self.proto("watertower", xs + STATION_LEN / 2 + 25.0, 8.6, yaw=0)
        self.proto("elevator", xs + 40.0, 34.0, yaw=0)
        self.proto("shed", xs - 52.0, 15.0, yaw=0)
        self.proto("station_sign", xs - 35.0, TRACKS[1] + 2.6, yaw=0, z=RT + 0.38)
        self.proto("station_sign", xs + 35.0, TRACKS[1] + 2.6, yaw=0, z=RT + 0.38)
        for k in range(6):
            self.proto("lamp_post", xs - 55.0 + 22.0 * k, TRACKS[1] + 5.6, yaw=0, z=RT + 0.38)
        self.proto("baggage_cart", xs + 6.0, TRACKS[1] + 4.6, yaw=8.0, z=RT + 0.38)
        for k in range(5):
            self.proto("house_b" if k % 2 else "house_a", xs - 70.0 + 30.0 * k + r.uniform(-4, 4), 62.0 + r.uniform(-6, 6), yaw=float(r.choice([0, 180]) + r.normal(0, 3)))
        self.roads.append({"pts": [[xs - 120.0, 48.0], [xs + 140.0, 48.0]], "w": 6.0, "kind": "road"})
        self.keepout.append((xs - STATION_LEN / 2 - 40, xs + STATION_LEN / 2 + 40, 4.0, 80.0))
        # village with church on the rise
        xv, yv = L["village"]["x"], L["village"]["y"]
        self.proto("church", xv, yv + 40.0, yaw=90.0)
        for k in range(16):
            a = r.uniform(0, 2 * math.pi); d = r.uniform(30, 140)
            hx, hy = xv + d * math.cos(a) * 1.4, yv + 40 + d * math.sin(a)
            self.proto(str(r.choice(["house_a", "house_b", "house_a", "shed"])), hx, hy, yaw=float(r.uniform(0, 360)))
            for j in range(int(r.integers(1, 4))):
                self.add("tree_small_02" if r.uniform() < 0.6 else "island_tree_01", hx + r.uniform(-14, 14), hy + r.uniform(-14, 14), s=float(r.uniform(2.0, 3.2)), tilt=1.5)
        self.roads.append({"pts": [[xv - 600.0, yv - 60.0], [xv - 100.0, yv - 10.0], [xv + 200.0, yv + 20.0], [xv + 700.0, yv - 30.0]], "w": 5.0, "kind": "road"})
        self.keepout.append((xv - 220, xv + 220, yv - 60, yv + 200))
        # river + bridge
        xr = L["river"]["x"]
        self.structs.append({"kind": "bridge", "x": xr, "half": RIVER_HALF_SPAN})
        self.structs.append({"kind": "river", "x": xr, "z": river_water_z()})
        self.keepout.append((xr - RIVER_HALF_SPAN - 4, xr + RIVER_HALF_SPAN + 4, -60, 60))
        for k in range(70):                                # willows / alders along the banks
            yy = float(r.uniform(-700, 900)); m = 25.0 * math.sin(yy / 140.0) + 12.0 * math.sin(yy / 53.0 + 1.0)
            if abs(yy) < 45:
                continue
            xx = xr + m + float(r.choice([-1, 1])) * r.uniform(14, 30)
            self.add("island_tree_01", xx, yy, s=float(r.uniform(2.2, 3.4)), tilt=3.0)
        # farm B, farm C
        self.farm(L["farm_b"]["x"], L["farm_b"]["y"], big=False)
        self.farm(L["farm_c"]["x"], L["farm_c"]["y"], big=False, side=-1)
        # a few more distant farms
        for k in range(14):
            fx = float(r.uniform(-X_MID, X_MID)); fy = float(r.choice([1, -1]) * r.uniform(350, 1300))
            if not self.blocked(fx, fy, 80):
                self.farm(fx, fy, big=False, far=True)

    def farm(self, x, y, big=True, side=1, lane_to=None, far=False):
        r = self.rng
        yaw = float(r.choice([0.0, 90.0]) + r.normal(0, 4))
        self.proto("barn", x, y, yaw=yaw)
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        rot = lambda u, v: (x + u * c - v * s, y + u * s + v * c)
        hx, hy = rot(-38.0, 6.0 * side)
        self.proto("house_b" if big else "house_a", hx, hy, yaw=yaw + 180)
        if big or r.uniform() < 0.6:
            sx, sy = rot(13.0, -10.0)
            self.proto("silo", sx, sy, yaw=0)
        wx, wy = rot(-18.0, -22.0 * side)
        self.proto("windpump", wx, wy, yaw=float(r.uniform(0, 360)))
        if big:
            ex, ey = rot(22.0, 18.0)
            self.proto("shed", ex, ey, yaw=yaw)
        # yard, windbreak, house trees
        self.keepout.append((x - 60, x + 40, y - 40, y + 40))
        for k in range(12 if big else 8):                     # windbreak of firs behind the yard, a few broadleaves in it
            tx, ty = rot(-62.0 + r.uniform(-2.5, 2.5), (-45.0 + 7.5 * k) * side)
            if r.uniform() < 0.8:
                self.add("fir", tx, ty, s=float(r.uniform(0.75, 1.15)), tilt=1.0)
            else:
                self.add("tree_small_02", tx, ty, s=float(r.uniform(2.6, 3.4)), tilt=1.5)
        for k in range(3):
            tx, ty = rot(-38.0 + r.uniform(-12, 12), 18.0 * side + r.uniform(-4, 4))
            self.add("island_tree_01", tx, ty, s=float(r.uniform(2.6, 3.4)), tilt=1.5)
        if lane_to:
            self.roads.append({"pts": [[x - 10.0, y - 20.0 * side], [lane_to[0], lane_to[1]]], "w": 3.5, "kind": "lane"})
        elif not far:
            self.roads.append({"pts": [[x - 10.0, y - 20.0 * side], [x - 10.0, (FENCE_Y[0] + 6) if side > 0 else (FENCE_Y[1] - 6)], [x + 300.0, (FENCE_Y[0] + 8) if side > 0 else (FENCE_Y[1] - 8)]], "w": 3.5, "kind": "lane"})

    # -- vegetation
    def clump(self, x, y, dist, n=None, big=False):
        """2-5 trees close together so the crowns merge into one rounded mass (single spreading crowns read as savanna);
        now and then a fir among them; fewer gnarled island trees near the line"""
        r = self.rng
        n = int(r.integers(2, 6)) if n is None else n
        for k in range(n):
            u = r.uniform()
            kind = "fir" if u < 0.12 else ("island_tree_01" if u < (0.22 if dist < 150 else 0.45) else "tree_small_02")
            s = float(r.uniform(0.7, 1.1)) if kind == "fir" else float(r.uniform(2.3, 3.4) if big else r.uniform(1.9, 3.1))
            self.add(kind, x + r.normal(0, 2.6), y + r.normal(0, 2.6), s=s, tilt=2.0)

    def vegetation(self):
        r = self.rng
        trees = ("tree_small_02", "island_tree_01")
        # hedgerows and fence lines on field boundaries (x boundaries run away from the line; y boundaries run along it)
        for f in self.fields:
            if abs(f["y0"]) > 2600 and abs(f["y1"]) > 2600:
                continue
            near = min(abs(f["y0"]), abs(f["y1"])) < 1500 and abs(f["x0"]) < X_MID
            if not near:
                continue
            if f["hedge"]:
                # the boundary at x0 (perpendicular to the line)
                yy = f["y0"]
                while yy < f["y1"]:
                    if not self.blocked(f["x0"], yy) and abs(yy) > 22:
                        if r.uniform() < 0.55:
                            self.clump(f["x0"], yy, abs(yy))
                        if abs(yy) < 300 and abs(f["x0"]) < X_DET:
                            self.add("shrub_04", f["x0"] + r.normal(0, 1.2), yy + r.uniform(0, 4), s=float(r.uniform(3.0, 6.0)))
                    yy += float(r.uniform(5, 13)) * (1 + abs(yy) / 1200.0)
            # isolated field trees in pasture
            if f["type"] == T_PASTURE and r.uniform() < 0.6:
                for k in range(int(r.integers(1, 3))):
                    tx, ty = r.uniform(f["x0"] + 10, f["x1"] - 10), r.uniform(f["y0"] + 10, f["y1"] - 10)
                    if not self.blocked(tx, ty) and abs(ty) > 25:
                        self.clump(tx, ty, abs(ty), n=int(r.integers(1, 4)), big=True)
            # woods: dense fill
            if f["type"] == T_WOOD:
                n = int((f["x1"] - f["x0"]) * (f["y1"] - f["y0"]) / 70.0)
                for k in range(min(n, 900)):
                    tx, ty = r.uniform(f["x0"], f["x1"]), r.uniform(f["y0"], f["y1"])
                    if not self.blocked(tx, ty) and abs(ty) > 25:
                        u = r.uniform()
                        self.add("fir" if u < 0.3 else trees[int(u < 0.55)], tx, ty, s=float(r.uniform(0.8, 1.2)) if u < 0.3 else float(r.uniform(2.2, 3.6)), tilt=2.5)
            # shocks of wheat on stubble fields (rows)
            if f["type"] == T_STUBBLE and min(abs(f["y0"]), abs(f["y1"])) < 450 and abs(f["x0"]) < X_DET + 200:
                xx = f["x0"] + 8
                while xx < f["x1"] - 8:
                    yy = f["y0"] + 8
                    while yy < f["y1"] - 8:
                        if not self.blocked(xx, yy) and abs(yy) > 20:
                            self.add("shock", xx + r.normal(0, 0.8), yy + r.normal(0, 0.8), s=float(r.uniform(0.85, 1.15)), tilt=4.0)
                        yy += 14.0
                    xx += 16.0
        # verge plants along the line (both sides, detailed strip)
        for side in (1, -1):
            y0, y1 = (7.6, FENCE_Y[0] + 1.5) if side > 0 else (FENCE_Y[1] - 1.5, -3.6)
            n = int(2 * X_DET * (y1 - y0) * 0.55)
            xs = r.uniform(-X_DET, X_DET, n); ys = r.uniform(y0, y1, n)
            for xx, yy in zip(xs, ys):
                if self.blocked(xx, yy) or abs(xx - LANDMARKS["river"]["x"]) < RIVER_HALF_SPAN + 2:
                    continue
                if side > 0 and abs(xx - LANDMARKS["station"]["x"]) < STATION_LEN / 2 + 25:
                    continue
                u = r.uniform()
                if u < 0.55:
                    k = "grass_a"
                elif u < 0.85:
                    k = "grass_b"
                elif u < 0.97:
                    k = "nettle"
                else:
                    k = "shrub_04"
                self.add(k, float(xx), float(yy), s=float(r.uniform(1.4, 2.6)), tilt=6.0)
            # trackside trees and bush clumps along the right-of-way fence (the band the coach windows see best)
            fy = FENCE_Y[0 if side > 0 else 1]
            for k in range(170):
                xx = float(r.uniform(-X_DET, X_DET)); yy = float(fy + side * r.uniform(0.5, 6.0))
                if self.blocked(xx, yy, 3) or abs(xx - LANDMARKS["river"]["x"]) < RIVER_HALF_SPAN + 8:
                    continue
                if r.uniform() < 0.35:
                    self.add("tree_small_02", xx, yy, s=float(r.uniform(2.0, 3.2)), tilt=2.0)
                else:                                          # a bush: the same tree, small and low, with shrubs around it
                    self.add("tree_small_02", xx, yy, s=float(r.uniform(0.7, 1.2)), tilt=6.0)
                    for j in range(int(r.integers(2, 6))):
                        self.add("shrub_04", xx + r.normal(0, 1.5), yy + r.normal(0, 1.0), s=float(r.uniform(3.0, 6.0)))
        # standing wheat near the line: dense clumps (gold-tinted dry grass) where the field is close enough to read as plants
        for f in self.fields:
            if f["type"] != T_WHEAT or min(abs(f["y0"]), abs(f["y1"])) > 45 or abs(f["x0"]) > X_DET + 150:
                continue
            ya, yb = (max(f["y0"], 18.0), min(f["y1"], 48.0)) if f["y1"] > 0 else (max(f["y0"], -44.0), min(f["y1"], -14.0))
            if yb <= ya:
                continue
            n = int((f["x1"] - f["x0"]) * (yb - ya) / 0.3)
            xs = r.uniform(f["x0"] + 1.0, f["x1"] - 1.0, n); ys = r.uniform(ya, yb, n)
            for xx, yy in zip(xs, ys):
                if not self.blocked(float(xx), float(yy)):
                    self.add("wheat", float(xx), float(yy), s=float(r.uniform(2.4, 3.2)), tilt=5.0)
        # pasture grass clumps near the line
        for f in self.fields:
            if f["type"] in (T_PASTURE, T_HAY) and min(abs(f["y0"]), abs(f["y1"])) < 70 and abs(f["x0"]) < X_DET:
                n = int((f["x1"] - f["x0"]) * min(70, (f["y1"] - f["y0"])) * 0.08)
                for k in range(n):
                    xx = float(r.uniform(f["x0"], f["x1"])); yy = float(r.uniform(f["y0"], f["y1"]))
                    if abs(yy) < 70 and not self.blocked(xx, yy):
                        self.add("grass_a" if r.uniform() < 0.7 else "grass_b", xx, yy, s=float(r.uniform(1.2, 2.2)), tilt=5.0)

    # -- field map
    def fieldmap(self):
        fm = FIELDMAP
        n = fm["px"]
        img = np.zeros((n, n, 4), np.uint8)
        img[..., 0] = T_VERGE * 32 + 16
        sc = n / fm["size"]
        for f in self.fields:
            i0 = int((f["x0"] - fm["x0"]) * sc); i1 = int((f["x1"] - fm["x0"]) * sc)
            j0 = int((f["y0"] - fm["y0"]) * sc); j1 = int((f["y1"] - fm["y0"]) * sc)
            i0, i1 = max(0, i0), min(n, i1); j0, j1 = max(0, j0), min(n, j1)
            if i1 <= i0 or j1 <= j0:
                continue
            img[j0:j1, i0:i1, 0] = f["type"] * 32 + 16
            img[j0:j1, i0:i1, 1] = int(f["var"] * 255)
            img[j0:j1, i0:i1, 2] = int((f["dir"] % 180.0) / 180.0 * 255)
            # edge distance (m, capped 25) -> A
            ii = np.arange(i0, i1)[None, :]; jj = np.arange(j0, j1)[:, None]
            de = np.minimum(np.minimum(ii - i0, i1 - 1 - ii), np.minimum(jj - j0, j1 - 1 - jj)) / sc
            img[j0:j1, i0:i1, 3] = np.clip(de * 10, 0, 255).astype(np.uint8)
        # verge between the fences
        j0 = int((FENCE_Y[1] - fm["y0"]) * sc); j1 = int((FENCE_Y[0] - fm["y0"]) * sc)
        img[j0:j1, :, 0] = T_VERGE * 32 + 16
        img[j0:j1, :, 3] = 255
        # farm yards / keepouts of farms -> yard; roads -> yard
        for rd in self.roads:
            pts = np.array(rd["pts"], float)
            for a, b in zip(pts[:-1], pts[1:]):
                L = np.linalg.norm(b - a)
                for t in np.linspace(0, 1, max(2, int(L * sc))):
                    p = a + (b - a) * t
                    ci = int((p[0] - fm["x0"]) * sc); cj = int((p[1] - fm["y0"]) * sc)
                    rr = int(math.ceil(rd["w"] / 2 * sc)) + 1
                    if 0 <= ci < n and 0 <= cj < n:
                        img[max(0, cj - rr):cj + rr, max(0, ci - rr):ci + rr, 0] = T_YARD * 32 + 16
                        img[max(0, cj - rr):cj + rr, max(0, ci - rr):ci + rr, 3] = 0
        for p in self.protos:
            if p["proto"] in ("barn", "depot", "church", "elevator"):
                ci = int((p["x"] - fm["x0"]) * sc); cj = int((p["y"] - fm["y0"]) * sc); rr = int(28 * sc)
                if 0 <= ci < n and 0 <= cj < n:
                    img[max(0, cj - rr):cj + rr, max(0, ci - rr):ci + rr, 0] = T_YARD * 32 + 16
        return img

    def to_json(self):
        return {"meta": {"speed": SPEED, "frames": FRAMES, "fps": FPS, "half": HALF, "rail_top": RT, "tracks": TRACKS, "gauge": GAUGE,
                         "sleeper_top": SLEEPER_TOP, "ballast": BALLAST, "pole_y": POLE_Y, "fence_y": FENCE_Y, "x_det": X_DET, "x_mid": X_MID,
                         "x_far": X_FAR, "fieldmap": FIELDMAP, "seed": self.seed, "river_half_span": RIVER_HALF_SPAN, "station_len": STATION_LEN,
                         "water_z": river_water_z()},
                "landmarks": LANDMARKS, "protos": self.protos, "structs": self.structs, "roads": self.roads,
                "instances": self.instances, "fields": self.fields}


def build(seed=1940):
    p = Plan(seed)
    p.railway()
    p.fields_layout()
    p.landmarks()
    p.vegetation()
    return p


def main():
    import argparse
    from PIL import Image
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="T:/unreal/musician/landscape/plan")
    ap.add_argument("--seed", type=int, default=1940)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    p = build(a.seed)
    js = p.to_json()
    json.dump(js, open(f"{a.out}/plan.json", "w"))
    Image.fromarray(p.fieldmap(), "RGBA").save(f"{a.out}/fieldmap.png")
    cnt = {k: len(v) for k, v in js["instances"].items()}
    pc = {}
    for q in js["protos"]:
        pc[q["proto"]] = pc.get(q["proto"], 0) + 1
    print("instances", cnt, "total", sum(cnt.values()))
    print("protos", pc)
    print("structs", [s["kind"] for s in js["structs"]].count("fence"), "fences,", [s["kind"] for s in js["structs"] if s["kind"] != "fence"])
    print("landmarks", {k: (v["t"], v["x"]) for k, v in LANDMARKS.items()})


if __name__ == "__main__":
    main()
