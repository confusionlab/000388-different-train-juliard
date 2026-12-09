# Performance capture, checks (numpy / OpenCV; no Blender).
#   python tools/train3d/perf_verify.py overlay [--work ...] [--sub solve|solve_raw] [--step 1]
#       the solved bows, instruments and arm chains projected by the footage camera and drawn over the footage
#       -> <work>/verify/overlay_<sub>.mp4 and sheets (solid = solved, thin white = the observed bow segment)
#   python tools/train3d/perf_verify.py timing
#       bow-change instants of the solve against an independent detector (CoTracker on the bow tip for the violins and
#       the viola, dense optical flow of the bow hand for the cello) -> <work>/verify/timing.json + timing_<player>.png
#   python tools/train3d/perf_verify.py checks
#       interpenetration (bow tip / scroll against the neighbours' heads and the coach wall), ranges -> verify/checks.json
import sys, os, json
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
MODE = sys.argv[1] if len(sys.argv) > 1 else 'overlay'
WORK = arg('--work', 'T:/dt-work/quartet3d/perf')
RIGDATA = arg('--rigdata', 'T:/dt-work/quartet3d/data')
MOCAP = arg('--mocap', 'T:/dt-work/mocap/out_perf')
SUB = arg('--sub', 'solve')
OUT = f'{WORK}/verify'; os.makedirs(OUT, exist_ok=True)
PEOPLE = ['cellist', 'violin_left', 'viola_right', 'violin_right']
COL = {'cellist': (60, 60, 255), 'violin_left': (255, 160, 60), 'viola_right': (60, 255, 120), 'violin_right': (60, 220, 255)}
CAM = json.load(open(f'{MOCAP}/camera.json'))
Rc2w = np.array(CAM['R_cam_to_world']); CPOS = np.array(CAM['position']); FX = CAM['fx']; CX = CAM['cx']; CY = CAM['cy']
INSTR = json.load(open(f'{RIGDATA}/instruments.json'))
FPS = 30000 / 1001


def load(sub=SUB):
    meta = json.load(open(f'{WORK}/{sub}/quartet.json'))
    D = {}
    for p in PEOPLE:
        if not os.path.exists(f'{WORK}/{sub}/{p}.npz'): continue
        d = dict(np.load(f'{WORK}/{sub}/{p}.npz'))
        d['nm'] = [str(x).replace('mixamorig:', '') for x in d['names']]
        D[p] = d
    return meta, D


def project(d, X):
    Xw = np.atleast_2d(X) @ d['P'] + d['C_origin_world']
    xc = (Xw - CPOS) @ Rc2w
    return np.stack([FX * xc[:, 0] / xc[:, 2] + CX, FX * xc[:, 1] / xc[:, 2] + CY], 1)


def overlay():
    meta, D = load()
    step = int(arg('--step', '1'))
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_1080.mp4')
    import subprocess
    vid = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', '1920x1080', '-r', '30', '-i', '-',
                            '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', f'{OUT}/overlay_{SUB}.mp4'], stdin=subprocess.PIPE)
    i = 0; sheet = []
    n = meta['frames']; pick = set(np.linspace(0, n - 1, 12).astype(int).tolist())
    while True:
        ok, f = cap.read()
        if not ok or i >= n: break
        for p, d in D.items():
            c = COL[p]; mk = INSTR[p]['instrument']['markers']; bmk = INSTR[p]['bow']['markers']
            Mi = d['instrument'][i]; Mb = d['bow'][i]
            pts = project(d, np.array([Mi[:3, :3] @ np.array(mk[k]) + Mi[:3, 3] for k in ('scroll', 'nut', 'bridge_top')] + [Mi[:3, 3]]))
            for a, b in ((0, 1), (1, 2), (2, 3)):
                cv2.line(f, tuple(int(v) for v in pts[a]), tuple(int(v) for v in pts[b]), c, 1, cv2.LINE_AA)
            bw = project(d, np.array([Mb[:3, :3] @ np.array(bmk[k]) + Mb[:3, 3] for k in ('hair_frog', 'tip')]))
            cv2.line(f, tuple(int(v) for v in bw[0]), tuple(int(v) for v in bw[1]), c, 2 if d['play'][i] else 1, cv2.LINE_AA)
            cv2.circle(f, tuple(int(v) for v in bw[1]), 5, c, -1)
            cq = project(d, d['contact'][i])[0]
            if d['play'][i]: cv2.circle(f, tuple(int(v) for v in cq), 4, (255, 255, 255), 1)
            if np.isfinite(d['obs2d'][i, 0]):
                o = d['obs2d'][i]; cv2.line(f, (int(o[0]), int(o[1])), (int(o[2]), int(o[3])), (255, 255, 255), 1, cv2.LINE_AA)
            J = d['bones'][i][:, :3, 3]; nm = d['nm']
            for chain in (('RightArm', 'RightForeArm', 'RightHand'), ('LeftArm', 'LeftForeArm', 'LeftHand'), ('Hips', 'Spine2', 'Neck', 'Head', 'HeadTop_End')):
                q = project(d, np.array([J[nm.index(b)] for b in chain]))
                for a, b in zip(q[:-1], q[1:]):
                    cv2.line(f, tuple(int(v) for v in a), tuple(int(v) for v in b), tuple(int(v * 0.6) for v in c), 1, cv2.LINE_AA)
        cv2.putText(f, str(i), (20, 40), 0, 1.0, (255, 255, 255), 2)
        if i % step == 0: vid.stdin.write(f.tobytes())
        if i in pick: sheet.append(cv2.resize(f, (960, 540), interpolation=cv2.INTER_AREA))
        i += 1
    vid.stdin.close(); vid.wait()
    cv2.imwrite(f'{OUT}/overlay_{SUB}_sheet.jpg', np.vstack([np.hstack(sheet[r:r + 3]) for r in range(0, 12, 3)]), [cv2.IMWRITE_JPEG_QUALITY, 82])
    print('overlay written', f'{OUT}/overlay_{SUB}.mp4')


def turning_points(x, valid, min_amp):
    """Frames (sub-frame, parabola) where x turns, keeping turns whose swing to both neighbours exceeds min_amp."""
    x = np.asarray(x, float); n = len(x); out = []
    d = np.diff(x); idx = np.nonzero((np.sign(d[1:]) != np.sign(d[:-1])) & (d[1:] != 0))[0] + 1
    ext = [i for i in idx if valid[max(0, i - 2):i + 3].all()]
    # prune by prominence
    keep = []
    for i in ext:
        lo = max(0, i - 8); hi = min(n, i + 9)
        left = x[lo:i + 1]; right = x[i:hi]
        if x[i] >= x[i - 1]: a = x[i] - left.min(); b = x[i] - right.min()
        else: a = left.max() - x[i]; b = right.max() - x[i]
        if min(a, b) >= min_amp: keep.append(i)
    res = []
    for i in keep:
        y0, y1, y2 = x[i - 1], x[i], x[i + 1]; den = y0 - 2 * y1 + y2
        res.append(i + (0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0))
    # merge turns closer than 1.5 frames
    out = []
    for r in res:
        if out and r - out[-1] < 1.5: continue
        out.append(r)
    return np.array(out)


def timing():
    """Independent bow-change detector against the solve."""
    meta, D = load('solve_raw')
    N = meta['frames']
    res = {}
    cfg = json.load(open(arg('--config', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'perf_config.json'))))
    class Frames:                                         # sequential 4K reader with a one-frame memory (long clips do not fit in RAM)
        def __init__(self): self.cap = cv2.VideoCapture(f'{WORK}/seg/perf_4k.mp4'); self.i = -1; self.cur = None; self.prev = None
        def __getitem__(self, k):
            if k == self.i - 1 and self.prev is not None: return self.prev
            if k < self.i: self.cap.set(cv2.CAP_PROP_POS_FRAMES, k); self.i = k - 1; self.cur = None
            while self.i < k:
                self.prev = self.cur; ok, self.cur = self.cap.read(); self.i += 1
            return self.cur
    frames = Frames()
    for p, d in D.items():
        play = d['play'].astype(bool); u = d['u']
        mine = turning_points(u, play, 0.012)
        if p == 'cellist':
            # The solve takes the hand's fast motion from optical flow. Independent of that: the CoTracker3 track of the
            # same hand, used where it is alive (it locks onto the fingerboard where the hand plays half hidden).
            tr = np.load(f'{WORK}/tracks/points.npz')['cellist_rh'][:N, :2]
            c = tr - cv2.GaussianBlur(tr, (0, 0), sigmaX=0.1, sigmaY=20)
            ev, evec = np.linalg.eigh(np.cov(c[play].T)); s_ = c @ evec[:, 1]
            en = np.sqrt(cv2.GaussianBlur((s_ * s_)[:, None], (0, 0), sigmaX=0.1, sigmaY=25)[:, 0])
            alive = en > 12.0                                  # px (4K): the track is swinging with the strokes
            sig = s_
            ind = turning_points(sig, play & alive, 6.0); name = 'CoTracker3 on the bow hand (where the track is alive), 4K px'
            mine = np.array([m for m in mine if alive[int(round(m))]])
        else:
            # second detector on a different image: the raw difference to the clean plate (no thin-structure filter, no
            # line profile). In a corridor about the bow's line, the farthest point from the instrument that differs
            # from the plate is the tip. (CoTracker3 on the tip was tried first and loses the thin, blurred tip.)
            bw = np.load(f'{WORK}/bow2d/{p}.npz'); ok = bw['tip_ok'][:N] & play
            if ok.sum() < 20: continue
            bg = np.load(f'{WORK}/bg4k.npy')
            s = np.full(N, np.nan)
            for t in np.nonzero(np.isfinite(bw['theta'][:N]) & play)[0]:
                e = np.array([np.cos(bw['theta'][t]), np.sin(bw['theta'][t])]); nrm = np.array([-e[1], e[0]])
                o = bw['c0'] + bw['rho'][t] * nrm
                ss = np.arange(bw['s_low'][t] + 40, bw['s_low'][t] + 1500, 2.0); dd = np.arange(-24, 25, 3.0)
                px = (o[0] + ss[:, None] * e[0] + dd[None] * nrm[0]).astype(np.float32); py = (o[1] + ss[:, None] * e[1] + dd[None] * nrm[1]).astype(np.float32)
                a_ = cv2.remap(frames[t], px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(np.int16)
                b_ = cv2.remap(bg, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(np.int16)
                inside = (py[:, len(dd) // 2] > 2) & (px[:, len(dd) // 2] > 2) & (px[:, len(dd) // 2] < frames[t].shape[1] - 3)
                hit = ((np.abs(a_ - b_).max(2) > 26).sum(1) >= 2) & inside
                idx = np.nonzero(hit)[0]
                if len(idx) < 20: continue
                last = idx[0]
                for i_ in idx:
                    if i_ - last <= 20: last = i_
                if inside[min(last + 4, len(ss) - 1)]: s[t] = ss[last]
            good = np.isfinite(s) & ok
            idx = np.arange(N)
            if good.sum() < 20: continue
            sig = np.interp(idx, idx[good], s[good]); sig = np.convolve(np.pad(sig, 1, mode='edge'), [0.25, 0.5, 0.25], 'valid')
            # only where the tip is in frame for a while (5 frames around)
            gg = np.convolve(good.astype(float), np.ones(5), 'same') >= 5
            ind = turning_points(sig, gg & play, 10.0); name = 'tip from the raw plate difference, along the bow, 4K px'
            mine = np.array([m for m in mine if gg[int(round(m))]])
        # match
        dt = [];
        for t in ind:
            if len(mine): dt.append(mine[np.argmin(np.abs(mine - t))] - t)
        dt = np.array(dt); hit = np.abs(dt) <= 3
        res[p] = dict(detector=name, solve_changes=int(len(mine)), independent_changes=int(len(ind)), matched_within_3_frames=int(hit.sum()),
                      abs_error_frames_median=float(np.median(np.abs(dt[hit]))) if hit.any() else None,
                      abs_error_frames_mean=float(np.mean(np.abs(dt[hit]))) if hit.any() else None,
                      abs_error_frames_p90=float(np.percentile(np.abs(dt[hit]), 90)) if hit.any() else None,
                      within_1_frame=float((np.abs(dt) <= 1.0).mean()) if len(dt) else None, within_2_frames=float((np.abs(dt) <= 2.0).mean()) if len(dt) else None,
                      signed_mean_frames=float(dt[hit].mean()) if hit.any() else None)
        # picture: both signals, turns marked
        W = N * 3; img = np.full((360, W, 3), 20, np.uint8)
        def draw(x, row, col, marks):
            x = np.asarray(x, float); lo, hi = np.nanpercentile(x[play], 1), np.nanpercentile(x[play], 99)
            y = row + 150 - (np.clip((x - lo) / max(hi - lo, 1e-9), -0.1, 1.1) * 140).astype(int)
            for i in range(1, N):
                if play[i] and play[i - 1]: cv2.line(img, ((i - 1) * 3, int(y[i - 1])), (i * 3, int(y[i])), col, 1, cv2.LINE_AA)
            for mm_ in marks: cv2.line(img, (int(mm_ * 3), row), (int(mm_ * 3), row + 160), col, 1)
        draw(u, 10, (80, 220, 255), mine); draw(sig, 190, (120, 255, 120), ind)
        cv2.putText(img, f'{p}: solve stroke position (top) vs {name} (bottom)', (8, 185), 0, 0.5, (255, 255, 255), 1)
        cv2.imwrite(f'{OUT}/timing_{p}.png', img)
        print(p, json.dumps(res[p]))
    json.dump(res, open(f'{OUT}/timing.json', 'w'), indent=1)


def checks():
    out = {}
    for sub in ('solve_raw', 'solve'):
        meta, D = load(sub); res = {}
        # coach positions: seat frame C -> coach (x along the coach, y up, z across): the GLB faces +z and is turned to +x
        def to_coach(p, X):
            sx, sz = meta['players'][p]['seat']
            X = np.atleast_2d(X) * meta.get('scale', 1.0); return np.stack([sx - X[:, 1], X[:, 2], sz - X[:, 0]], 1)
        heads = {p: to_coach(p, d['bones'][:, d['nm'].index('Head'), :3, 3] + [0, 0, 0.09]) for p, d in D.items()}
        for p, d in D.items():
            bmk = INSTR[p]['bow']['markers']; mk = INSTR[p]['instrument']['markers']
            tip = to_coach(p, np.einsum('nij,j->ni', d['bow'][:, :3, :3], np.array(bmk['tip'])) + d['bow'][:, :3, 3])
            frog = to_coach(p, d['bow'][:, :3, 3])
            scroll = to_coach(p, np.einsum('nij,j->ni', d['instrument'][:, :3, :3], np.array(mk['scroll'])) + d['instrument'][:, :3, 3])
            r = dict(bow_tip_max_z=float(tip[:, 2].max()), bow_frog_max_z=float(frog[:, 2].max()), wall_z=1.40,
                     bow_tip_min_y=float(tip[:, 1].min()), scroll_min_y=float(scroll[:, 1].min()))
            for q, hq in heads.items():
                if q == p: continue
                # closest approach of the bow (frog-tip segment) to the other player's head centre
                ab = tip - frog; tt = np.clip(np.einsum('ni,ni->n', hq - frog, ab) / np.einsum('ni,ni->n', ab, ab), 0, 1)
                dist = np.linalg.norm(frog + ab * tt[:, None] - hq, axis=1)
                r[f'bow_to_head_{q}_min_m'] = float(dist.min())
                r[f'scroll_to_head_{q}_min_m'] = float(np.linalg.norm(scroll - hq, axis=1).min())
            res[p] = r
        out[sub] = res
    json.dump(out, open(f'{OUT}/checks.json', 'w'), indent=1)
    print(json.dumps(out['solve'], indent=1))


{'overlay': overlay, 'timing': timing, 'checks': checks}[MODE]()
