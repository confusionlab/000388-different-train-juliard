"""Pack the keyed stereo quartet as depth layers for the 3D coach: public/train/quartet_layers.mp4 (3840x2160)

    +---------------------------+---------------------------+
    | colour, left eye  1920x1080 | colour, right eye 1920x1080 |   neutral grade, edge colours extended
    +--------------------+------+-------------+-------------+
    | matte L  1440x810  | matte R  1440x810  | back plate L |   960x540: the window-seat players with the
    |                    |                    +--------------+   aisle-seat players painted out
    +--------------------+--------------------+ back plate R |
    | (unused)                                |              |
    +-----------------------------------------+--------------+

The aisle-seat players (front layer) and the window-seat players (back layer) are drawn on separate planes at
their real depths, so they shift against each other as the viewer moves. The matte tile carries three mattes in
one picture, arranged so that the sharp one survives 4:2:0 chroma subsampling:
    G = a                      the CorridorKey matte of everybody (sharp: it is nearly all of the luma)
    B = a * (0.5 + 0.5 * F)    F = 1 on the front layer, 0 on the back layer (from SAM 2 masks, soft)
    R = a * (1 - 0.5 * E)      E = 1 at the back players' outline, falling to 0 further behind the front players
front alpha = a F;   back alpha = a (1 - F (1 - e)), e = smoothstep(lo, hi, E);   back colour = mix(colour, back plate, F).

Also: stray matte blobs (chair remnants) are dropped, the cello's endpin (too thin for the keyer) is keyed back
in, the camera log is graded to a neutral picture, and the mean left/right disparity of every player is
measured so each plane can show its player at the plane's own depth (written into people.json by --json).

  python tools/train3d/composite_pack.py --work T:/dt-work/gs --out public/train/quartet_layers.mp4 [--json public/train/people.json]
  (expects seg/eye_{L,R}.mp4, ck_{L,R}/eye_*_fg.mp4 + _alpha.mp4, comp/labels_{L,R}.mp4, seg/quartet_gs.mp4)
"""
import argparse
import json
import os
import subprocess

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1920, 1080
MW, MH = 1440, 810      # matte tiles
BW, BH = 960, 540       # back-plate tiles
EXT_PX = 110            # E falls linearly to 0 this far behind the front players (pixels of the eye frame);
                        # the shader picks how much of that ramp to show
LUMA = np.array([0.0722, 0.7152, 0.2126], np.float32)  # BGR


def frames(path):
    cap = cv2.VideoCapture(path)
    while True:
        ok, f = cap.read()
        if not ok:
            return
        yield f


def grade(bgr):
    """Flat camera log -> neutral, normal-contrast sRGB (per-channel black point removes the warm cast in the
    shadows; the scene relights and tone-maps it together with the coach)."""
    x = bgr.astype(np.float32) / 255.0
    black = np.array([0.090, 0.108, 0.118], np.float32)
    white = np.array([0.80, 0.80, 0.80], np.float32)
    y = np.clip((x - black) / (white - black), 0, 1) ** 0.92
    y = y * 0.8 + (y * y * (3 - 2 * y)) * 0.2
    l = (y @ LUMA)[..., None]
    return np.clip(l + (y - l) * 1.18, 0, 1)


def fill(col, w, levels=8):
    """Push-pull: extend the colours of `col` (weight `w`) smoothly into the places where w is small."""
    pc, pw = [col * w[..., None]], [w]
    for _ in range(levels):
        pc.append(cv2.pyrDown(pc[-1]))
        pw.append(cv2.pyrDown(pw[-1]))
    out = pc[-1] / np.maximum(pw[-1], 1e-5)[..., None]
    for i in range(levels - 1, -1, -1):
        up = cv2.pyrUp(out, dstsize=(pc[i].shape[1], pc[i].shape[0]))
        out = pc[i] + (1 - np.clip(pw[i], 0, 1))[..., None] * up
    return out


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


class Eye:
    def __init__(self, work, eye, cfg):
        self.eye = eye
        self.src = frames(f"{work}/seg/eye_{eye}.mp4")
        self.fg = frames(f"{work}/ck_{eye}/eye_{eye}_fg.mp4")
        self.al = frames(f"{work}/ck_{eye}/eye_{eye}_alpha.mp4")
        self.lab = frames(f"{work}/comp/labels_{eye}.mp4")
        people = cfg["people"]
        self.front = np.zeros(11, np.uint8)
        self.pair = np.zeros(11, np.uint8)
        for k, p in enumerate(people):
            self.front[k + 1] = p["layer"] == "front"
            self.pair[k + 1] = p["pair"]
        self.rects = [(r["rect"], [p["name"] for p in people].index(r["object"]) + 1) for r in cfg.get("rects", [])]
        self.endpin = cfg.get("endpin")

    def __iter__(self):
        return self

    def __next__(self):
        src, fg, al, lab = next(self.src), next(self.fg), next(self.al), next(self.lab)
        a = al[..., 0].astype(np.float32) / 255.0
        lab = (lab[..., 0].astype(np.int32) + 12) // 25
        lab[lab > 10] = 0
        col = grade(fg)

        # ---- stray blobs: small matte islands that no tracked object touches (chair remnants)
        n, cc, stats, _ = cv2.connectedComponentsWithStats((a > 0.25).astype(np.uint8), connectivity=8)
        if n > 2:
            has = np.zeros(n, bool)
            has[np.unique(cc[lab > 0])] = True
            drop = (~has) & (stats[:, cv2.CC_STAT_AREA] < 2500)
            drop[0] = False
            if drop.any():
                a = a * (1 - cv2.dilate(drop[cc].astype(np.uint8), np.ones((9, 9), np.uint8)))

        # ---- the cello's endpin: thin, lost by the keyer; a plain green key inside a box below the cello
        if self.endpin:
            x0, y0, x1, y1 = self.endpin
            s = src[y0:y1, x0:x1].astype(np.float32) / 255.0
            green = s[..., 1] - np.maximum(s[..., 0], s[..., 2])
            k = smoothstep(0.05, 0.012, green)
            k = cv2.morphologyEx(k, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
            # keep only what hangs together with the cello (connected to the matte above)
            n2, c2 = cv2.connectedComponents(((k > 0.4) | (a[y0:y1, x0:x1] > 0.5)).astype(np.uint8), connectivity=8)
            keep = np.zeros(n2, bool)
            keep[np.unique(c2[a[y0:y1, x0:x1] > 0.5])] = True
            keep[0] = False
            k = k * keep[c2]
            s[..., 1] = np.minimum(s[..., 1], np.maximum(s[..., 0], s[..., 2]))  # despill
            more = k > a[y0:y1, x0:x1]
            col[y0:y1, x0:x1][more] = grade((s * 255))[more]
            a[y0:y1, x0:x1] = np.maximum(a[y0:y1, x0:x1], k)
            lab[y0:y1, x0:x1][more & (lab[y0:y1, x0:x1] == 0)] = self.endpin_obj

        a[a < 0.015] = 0

        # ---- front / back: SAM labels, then boxes for known misses, then the nearest label
        for (x0, y0, x1, y1), obj in self.rects:
            sub = lab[y0:y1, x0:x1]
            sub[(sub == 0) & (a[y0:y1, x0:x1] > 0.05)] = obj
        lab[a <= 0.02] = 0  # labels only matter inside the matte; the nearest label fills the rest
        known = lab > 0
        _, near = cv2.distanceTransformWithLabels((~known).astype(np.uint8), cv2.DIST_L2, 3, labelType=cv2.DIST_LABEL_PIXEL)
        lut = np.zeros(near.max() + 1, np.uint8)
        lut[near[known]] = lab[known]
        lab = lut[near]
        # a wide median: SAM speckle inside hair and cloth must not punch holes into a layer
        F = cv2.medianBlur(self.front[lab] * 255, 15).astype(np.float32) / 255.0
        # lean the split towards the front layer: a sliver of a back player left on a front player's edge stays
        # where it was, but a sliver of a front player on the back plane would stand apart as an outline
        F = cv2.dilate(F, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
        Fs = cv2.GaussianBlur(F, (0, 0), 1.2)
        self.gray, self.labels = cv2.cvtColor(src, cv2.COLOR_BGR2GRAY), lab * (a > 0.5)

        # ---- colour: extend the solid colours outwards through the soft edge (no dark or green fringe)
        solid = smoothstep(0.55, 0.92, cv2.erode(a, np.ones((3, 3), np.uint8)))
        ext = fill(col, solid)
        col = ext + (col - ext) * smoothstep(0.7, 0.98, a)[..., None]

        # ---- back plate: the back players continued behind the front players
        back = (a * (1 - F) > 0.5).astype(np.uint8)
        dist = cv2.distanceTransform(1 - back, cv2.DIST_L2, 3)
        E = np.clip(1 - dist / EXT_PX, 0, 1)
        wb = cv2.resize(cv2.erode(back, np.ones((5, 5), np.uint8)).astype(np.float32), (BW, BH), interpolation=cv2.INTER_AREA)
        plate = fill(cv2.resize(col, (BW, BH), interpolation=cv2.INTER_AREA), wb)
        plate = cv2.GaussianBlur(plate, (0, 0), 1.0) * (1 - wb[..., None]) + plate * wb[..., None]

        matte = np.dstack([a * (0.5 + 0.5 * Fs), a, a * (1 - 0.5 * E * Fs)])  # B, G, R
        matte = cv2.resize(matte, (MW, MH), interpolation=cv2.INTER_AREA)
        return col, matte, plate


def to8(x):
    return (np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="T:/dt-work/gs")
    ap.add_argument("--out", required=True)
    ap.add_argument("--clicks", default=os.path.join(HERE, "people_clicks.json"))
    ap.add_argument("--json", help="people.json to update with tiles and per-layer disparity")
    ap.add_argument("--fps", type=float, default=30000 / 1001)
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--frames", type=int, default=0, help="stop after N frames (tests)")
    ap.add_argument("--still", help="also write this frame of the packed picture as an image: N:path")
    a = ap.parse_args()
    cfg = json.loads(open(a.clicks).read())
    names = [p["name"] for p in cfg["people"]]
    eyes = [Eye(a.work, e, cfg) for e in "LR"]
    for e in eyes:
        e.endpin_obj = names.index("cello") + 1
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{2 * W}x{2 * H}",
           "-r", f"{a.fps:.6f}", "-i", "-", "-i", f"{a.work}/seg/quartet_gs.mp4", "-map", "0:v", "-map", "1:a?", "-shortest",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p",
           "-c:v", "libx264", "-preset", "slow", "-crf", str(a.crf), "-profile:v", "high", "-level", "5.1",
           "-maxrate", "45M", "-bufsize", "90M", "-g", "30", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-color_range", "tv", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", a.out]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    still = a.still.split(":", 1) if a.still else None
    canvas = np.zeros((2 * H, 2 * W, 3), np.uint8)
    n = 0
    shifts = [[] for _ in range(4)]
    for (cl, ml, bl), (cr, mr, br) in zip(*eyes):
        canvas[:H, :W], canvas[:H, W:] = to8(cl), to8(cr)
        canvas[H:H + MH, :MW], canvas[H:H + MH, MW:2 * MW] = to8(ml), to8(mr)
        canvas[H:H + BH, 2 * MW:], canvas[H + BH:, 2 * MW:] = to8(bl), to8(br)
        enc.stdin.write(canvas.tobytes())
        if still and n == int(still[0]):
            cv2.imwrite(still[1], canvas)
        n += 1
        if n % 8 == 0:  # disparity: where each player's head and shoulders (left eye) sit in the right eye
            for k in range(4):
                ys, xs = np.nonzero(eyes[0].labels == k + 1)
                if len(ys) < 2000:
                    continue
                y0 = int(ys.min())
                y1 = int(y0 + 0.3 * (ys.max() - y0))
                sel = (ys >= y0) & (ys <= y1)
                x0, x1 = int(xs[sel].min()), int(xs[sel].max())
                if x1 - x0 < 24 or y1 - y0 < 24 or x0 < 64 or x1 > W - 64:
                    continue
                res = cv2.matchTemplate(eyes[1].gray[y0:y1, x0 - 60:x1 + 60], eyes[0].gray[y0:y1, x0:x1], cv2.TM_CCOEFF_NORMED)
                shifts[k].append(int(res[0].argmax()) - 60)
        if n % 50 == 0:
            print(n, flush=True)
        if a.frames and n >= a.frames:
            break
    enc.stdin.close()
    enc.wait()
    # mean disparity of each player (right minus left, fraction of the frame width)
    disp = {names[k]: round(float(np.median(shifts[k])) / W, 5) if shifts[k] else 0.0 for k in range(4)}
    print("packed", n, "frames ->", a.out, "| disparity", disp)
    if a.json:
        pj = json.loads(open(a.json).read()) if os.path.exists(a.json) else {}
        pj["video"] = os.path.basename(a.out)
        pj["size"] = [2 * W, 2 * H]
        pj["tiles"] = {"colour": [[0, 0, W, H], [W, 0, W, H]],
                       "matte": [[0, H, MW, MH], [MW, H, MW, MH]],
                       "plate": [[2 * MW, H, BW, BH], [2 * MW, H + BH, BW, BH]]}
        pj["disparity"] = disp
        with open(a.json, "w") as f:
            json.dump(pj, f, indent=2)


if __name__ == "__main__":
    main()
