"""Bow-stroke EVENTS for the live corrector's bow-stroke model (src/train/bowstroke.js).

The live corrector no longer follows the captured per-frame stroke curve (noisy, and stiffened by IK it reads as jitter);
it synthesises the bow's travel from events. This script reads the correction layer's solve (solve_raw/<player>.npz:
stroke position u, play, string, finger, observed flags) and writes the cleaned events next to drivers.json:

    public/train/quartet3d/strokes.json
      { version, fps, frames, source, extraction: {...},
        players: { <name>: {
          uMap: [a, b],                 capture u -> the corrector's hair fraction (frog 0 .. tip 1), fitted (see --calib)
          runs: [ { t0, t1, knots: [[t, u], ...] } ],   on-string runs (frames, sub-frame); knots: run start, every bow
                                        change (the stroke's turning point: time and place on the hair), run end
          strings: [[t, s], ...],       string from time t (0 = lowest), transitions snapped to bow changes when close
          fingers: [[t, k], ...],       stopping finger from time t (0 open .. 4), snapped to bow changes
          stats: {...} } } }

Events, not curves:
  * bow changes = turning points of u found with hysteresis (a turn counts once the bow has gone back `--hyst` of the hair),
    timed to the sub-frame by a parabola through the three samples around the extreme;
  * micro-changes merged: a stroke shorter than `--min-dur` frames that covers less than `--min-amp` of the hair is
    dropped together with its neighbouring turn (the bow did not really turn);
  * play runs: gaps shorter than `--fill` frames filled, runs shorter than `--min-run` frames dropped;
  * strings: 3-frame median, runs of one frame merged, transitions within 1.5 frames of a bow change moved onto it;
  * where the stroke was not seen the solve has already carried it (long note) or continued the rhythm: kept as is.

uMap: the solve's u and the corrector's hair fraction use different hair end points. --calib takes a dump of the
corrector's own per-frame capture analysis (`node .work/corr_capdump.mjs` -> .work/corr/capdump.json: pl.cap.u per frame)
and fits a line over playing frames; without it the previous strokes.json's uMap (or [1, 0]) is kept.

  python tools/train3d/perf_strokes.py [--solve T:/dt-work/quartet3d/perf_long/solve_raw] [--calib .work/corr/capdump.json]
"""
import argparse, json, os
import numpy as np

PLAYERS = ['cellist', 'violin_left', 'viola_right', 'violin_right']


def runs(mask):
    out, a = [], None
    for i, v in enumerate(mask):
        if v and a is None: a = i
        if not v and a is not None: out.append((a, i)); a = None
    if a is not None: out.append((a, len(mask)))
    return out


def clean_play(play, fill, min_run):
    p = play.copy()
    R = runs(p)
    for (a0, b0), (a1, b1) in zip(R[:-1], R[1:]):
        if a1 - b0 < fill: p[b0:a1] = True
    for a, b in runs(p):
        if b - a < min_run: p[a:b] = False
    return p


def parabola(u, i):
    """sub-frame time offset and value of the extreme at sample i"""
    if i <= 0 or i >= len(u) - 1: return 0.0, float(u[i])
    a, b, c = u[i - 1], u[i], u[i + 1]
    den = a - 2 * b + c
    if abs(den) < 1e-9: return 0.0, float(b)
    d = float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))
    return d, float(b - 0.25 * (a - c) * d)


def turning_points(u, a, b, hyst):
    """indices of confirmed turning points of u[a:b] (zig-zag with hysteresis)"""
    out = []
    if b - a < 3: return out
    ext_i, ext_v, dirn = a, u[a], 0
    for i in range(a + 1, b):
        v = u[i]
        if dirn == 0:
            if abs(v - u[a]) > hyst: dirn = 1 if v > u[a] else -1; ext_i, ext_v = i, v
            continue
        if (v - ext_v) * dirn > 0: ext_i, ext_v = i, v                 # still going: new extreme
        elif (ext_v - v) * dirn > hyst:                                 # came back far enough: a turn
            out.append(ext_i); dirn = -dirn; ext_i, ext_v = i, v
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--solve', default='T:/dt-work/quartet3d/perf_long/solve_raw')
    ap.add_argument('--out', default='public/train/quartet3d/strokes.json')
    ap.add_argument('--calib', default=None)
    ap.add_argument('--hyst', type=float, default=0.012)
    ap.add_argument('--min-dur', type=float, default=1.6)
    ap.add_argument('--min-amp', type=float, default=0.03)
    ap.add_argument('--fill', type=int, default=6)
    ap.add_argument('--min-run', type=int, default=6)
    a = ap.parse_args()
    fps = 30000 / 1001
    prev = {}
    if os.path.exists(a.out):
        try: prev = json.load(open(a.out))['players']
        except Exception: prev = {}
    calib = json.load(open(a.calib)) if a.calib else None
    out = dict(version=1, fps=fps, source=a.solve, extraction=dict(hyst=a.hyst, min_dur=a.min_dur, min_amp=a.min_amp, fill=a.fill, min_run=a.min_run), players={})
    for name in PLAYERS:
        z = np.load(os.path.join(a.solve, name + '.npz'))
        u = z['u'].astype(float); play0 = z['play'].astype(bool); string = z['string'].astype(int); finger = z['finger'].astype(int)
        solve_changes = z['changes'].astype(int)
        N = len(u); out['frames'] = N
        if calib and name in calib:
            cu = np.array(calib[name]['u'], float); m = play0
            A = np.vstack([u[m], np.ones(m.sum())]).T
            uMap = [float(x) for x in np.linalg.lstsq(A, cu[m], rcond=None)[0]]
        else:
            uMap = prev.get(name, {}).get('uMap', [1.0, 0.0])
        mapu = lambda x: float(np.clip(uMap[0] * x + uMap[1], 0.02, 0.98))
        play = clean_play(play0, a.fill, a.min_run)
        R = []
        allturns = []
        for r0, r1 in runs(play):
            tp = turning_points(u, r0, r1, a.hyst)
            # knots: (time, u) at the run start, every turn, the run end
            kn = [(float(r0), float(u[r0]))]
            for i in tp:
                d, v = parabola(u, i); kn.append((i + d, v))
            kn.append((float(r1 - 1), float(u[r1 - 1])))
            # merge micro-changes: a short stroke covering little bow is not a stroke (drop it with one of its turns)
            changed = True
            while changed and len(kn) > 3:
                changed = False
                for k in range(1, len(kn) - 2):
                    dur = kn[k + 1][0] - kn[k][0]; amp = abs(kn[k + 1][1] - kn[k][1])
                    if dur < a.min_dur and amp < a.min_amp:
                        del kn[k:k + 2]; changed = True; break
            # after merging the turns must still alternate: drop a knot that does not turn
            k = 1
            while k < len(kn) - 1:
                if (kn[k][1] - kn[k - 1][1]) * (kn[k + 1][1] - kn[k][1]) > 0: del kn[k]
                else: k += 1
            allturns += [t for t, _ in kn[1:-1]]
            R.append(dict(t0=float(r0), t1=float(r1 - 1), knots=[[round(t, 3), round(mapu(v), 4)] for t, v in kn]))
        turns = np.array(allturns)
        # strings: median 3, merge one-frame runs, transitions snapped onto bow changes within 1.5 frames
        from scipy.ndimage import median_filter
        s = median_filter(string, 3, mode='nearest')
        for _ in range(2):
            for i in range(1, N - 1):
                if s[i] != s[i - 1] and s[i] != s[i + 1]: s[i] = s[i - 1]
        strings = [[0.0, int(s[0])]]
        for i in range(1, N):
            if s[i] != s[i - 1]:
                t = i - 0.5
                if len(turns):
                    j = np.argmin(np.abs(turns - t))
                    if abs(turns[j] - t) <= 1.5: t = float(turns[j])
                strings.append([round(t, 3), int(s[i])])
        # fingers: the solve's notes start at its bow changes; moved onto ours when close
        fingers = [[0.0, int(finger[0])]]
        for i in range(1, N):
            if finger[i] != finger[i - 1]:
                t = i - 0.5
                if len(turns):
                    j = np.argmin(np.abs(turns - t))
                    if abs(turns[j] - t) <= 2.0: t = float(turns[j])
                fingers.append([round(t, 3), int(finger[i])])
        # timing of our turns against the solve's own bow changes (its change frame c is the first frame after the turn:
        # the turn is at c - 0.5 on average)
        err = []
        for c in solve_changes:
            if len(turns): err.append(float(np.min(np.abs(turns - (c - 0.5)))))
        err = np.array(err) if err else np.zeros(1)
        durs = np.diff(turns) if len(turns) > 1 else np.zeros(1)
        stats = dict(turns=int(len(turns)), solve_changes=int(len(solve_changes)), runs=len(R),
                     err_vs_solve_median=round(float(np.median(err)), 3), err_vs_solve_p90=round(float(np.percentile(err, 90)), 3),
                     solve_matched_within_2=round(float((err <= 2).mean()), 3),
                     stroke_frames_p10_p50_p90=[round(float(x), 2) for x in np.percentile(durs, [10, 50, 90])],
                     string_changes=len(strings) - 1, finger_changes=len(fingers) - 1, uMap=[round(x, 4) for x in uMap])
        out['players'][name] = dict(uMap=[round(x, 5) for x in uMap], runs=R, strings=strings, fingers=fingers, stats=stats)
        print(name, json.dumps(stats))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w') as f: json.dump(out, f, separators=(',', ':'))
    print('wrote', a.out, os.path.getsize(a.out), 'bytes')


if __name__ == '__main__':
    main()
