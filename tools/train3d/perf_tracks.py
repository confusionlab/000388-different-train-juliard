# Performance capture, step 3: 2D point tracks from the 4K footage (CoTracker3 offline, torch.hub, public weights).
#   python tools/train3d/perf_tracks.py --work T:/dt-work/quartet3d/perf [--preview] [--only crop_name]
# Config: perf_config.json "tracks": {crop_name: {"roi": [x0, y0, x1, y1] (4K, 4:3), "points": {name: [frame, x, y]}}}
# Each named point is a small cluster of queries (the click and four neighbours); the track is their median, the
# visibility the fraction of the cluster CoTracker calls visible. Tracking runs both ways in time from the query frame.
# Long clips are tracked in overlapping windows; each window is re-seeded from the previous window's result.
# Out: <work>/tracks/points.npz  <name> [N, 3] = x, y (4K px), visibility 0..1;  <work>/tracks/<crop>_check.jpg
import sys, os, json
import numpy as np, cv2

def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
WORK = arg('--work', 'T:/dt-work/quartet3d/perf')
HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(arg('--config', os.path.join(HERE, 'perf_config.json'))))['tracks']
ONLY = arg('--only')
OUT = f'{WORK}/tracks'; os.makedirs(OUT, exist_ok=True)
WIN = int(arg('--window', '600')); OVER = 60
OFFS = [(0, 0), (-10, 0), (10, 0), (0, -10), (0, 10)]


def read_crops():
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_4k.mp4')
    out = {k: [] for k in CFG}
    while True:
        ok, f = cap.read()
        if not ok: break
        for k, c in CFG.items():
            if ONLY and k != ONLY: continue
            x0, y0, x1, y1 = c['roi']
            out[k].append(cv2.resize(f[y0:y1, x0:x1], (512, 384), interpolation=cv2.INTER_AREA))
    return {k: np.stack(v) for k, v in out.items() if v}


crops = read_crops()
if '--preview' in sys.argv:
    for k, v in crops.items():
        c = CFG[k]; x0, y0, x1, y1 = c['roi']; sx = 512 / (x1 - x0); sy = 384 / (y1 - y0)
        frames = sorted({p[0] for p in c['points'].values()})
        tiles = []
        for fr in frames:
            im = cv2.resize(v[fr], (1024, 768))
            for n, p in c['points'].items():
                if p[0] != fr: continue
                q = (int((p[1] - x0) * sx * 2), int((p[2] - y0) * sy * 2))
                cv2.circle(im, q, 5, (0, 0, 255), 1); cv2.putText(im, n, (q[0] + 6, q[1] - 4), 0, 0.5, (0, 255, 255), 1)
            tiles.append(im)
        cv2.imwrite(f'{OUT}/{k}_queries.jpg', np.hstack(tiles))
    raise SystemExit

import torch
os.environ.setdefault('TORCH_HOME', 'T:/dt-work/torch_hub')
model = torch.hub.load('facebookresearch/co-tracker', 'cotracker3_offline').cuda().eval()
res_path = f'{OUT}/points.npz'
res = dict(np.load(res_path)) if os.path.exists(res_path) else {}
for k, v in crops.items():
    c = CFG[k]; x0, y0, x1, y1 = c['roi']; sx = 512 / (x1 - x0); sy = 384 / (y1 - y0)
    n = len(v); names = list(c['points'])
    tr = np.full((n, len(names) * len(OFFS), 2), np.nan, np.float32); vis = np.zeros((n, len(names) * len(OFFS)), np.float32)
    seeds = [[c['points'][nm][0], (c['points'][nm][1] + ox - x0) * sx, (c['points'][nm][2] + oy - y0) * sy] for nm in names for ox, oy in OFFS]
    starts = list(range(0, max(1, n - OVER), WIN - OVER))
    # the window holding the query frames first, then outwards, each seeded from what is already tracked
    qf = int(np.median([s[0] for s in seeds])); first = max(i for i, s in enumerate(starts) if s <= qf)
    order = [first] + list(range(first + 1, len(starts))) + list(range(first - 1, -1, -1))
    for w in order:
        a = starts[w]; b = min(n, a + WIN)
        q = []
        for j, s in enumerate(seeds):
            if a <= s[0] < b and w == first: q.append([s[0] - a, s[1], s[2]])
            else:
                done = np.nonzero(np.isfinite(tr[a:b, j, 0]))[0]
                t = int(done[len(done) // 2]) if len(done) else 0
                q.append([t, *(tr[a + t, j] if len(done) else (s[1], s[2]))])
        vid = torch.from_numpy(v[a:b][..., ::-1].copy()).permute(0, 3, 1, 2)[None].float().cuda()
        with torch.inference_mode(), torch.autocast('cuda', dtype=torch.bfloat16):
            t_, v_ = model(vid, queries=torch.tensor(q)[None].float().cuda(), backward_tracking=True)
        t_ = t_[0].float().cpu().numpy(); v_ = v_[0].float().cpu().numpy()
        new = ~np.isfinite(tr[a:b, :, 0])
        tr[a:b][new] = t_[new]; vis[a:b][new] = v_[new]
        del vid; torch.cuda.empty_cache()
    for i, nm in enumerate(names):
        sl = slice(i * len(OFFS), (i + 1) * len(OFFS))
        xy = np.median(tr[:, sl], 1)
        res[nm] = np.concatenate([xy[:, :1] / sx + x0, xy[:, 1:] / sy + y0, vis[:, sl].mean(1, keepdims=True)], 1)
    # check sheet
    idx = np.linspace(0, n - 1, 12).astype(int); tiles = []
    for i in idx:
        im = cv2.resize(v[i], (768, 576))
        for nm in names:
            p = res[nm][i]; q = (int((p[0] - x0) * sx * 1.5), int((p[1] - y0) * sy * 1.5))
            cv2.circle(im, q, 4, (0, 0, 255) if p[2] > 0.5 else (255, 80, 0), -1); cv2.putText(im, nm, (q[0] + 5, q[1] - 3), 0, 0.4, (0, 255, 255), 1)
        cv2.putText(im, str(i), (5, 22), 0, 0.7, (255, 255, 255), 2); tiles.append(im)
    cv2.imwrite(f'{OUT}/{k}_check.jpg', np.vstack([np.hstack(tiles[r:r + 4]) for r in range(0, 12, 4)]), [cv2.IMWRITE_JPEG_QUALITY, 82])
    print(k, {nm: round(float(res[nm][:, 2].mean()), 2) for nm in names})
np.savez(res_path, **res)
