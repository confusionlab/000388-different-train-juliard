"""Events and parameters for the PROCEDURAL playing engine (src/train/procplay.js).

The procedural mode does not play the capture back. It takes from the capture and the sound only WHEN things happen and
HOW (bow changes, where on the bow, which string, on / off the string, left-hand notes and position, loudness, entries,
cues and breaths) and synthesises every joint, every frame, from these. This script writes those events:

    public/train/quartet3d/procplay.json
      { version, fps, frames, duration, extraction: {...},
        global: { rate, loud: [...], onset: [...] }        loudness 0..1 and onset strength 0..1 of the whole mix at `rate` Hz
        players: { <name>: {
          kind, partner, side,
          runs:    [[t0, t1], ...]                          on the string (s); short gaps filled, specks dropped
          turns:   [[t, u], ...] per run (list of lists)     bow changes: time (s, sub-frame) and place on the hair (frog 0 .. tip 1),
                                                            first and last knot = run start / end
          dyn:     [d, ...] per stroke (flattened in order)  dynamics 0..1 (bow speed and loudness)
          strings: [[t, s], ...]                            string from time t (0 = lowest), snapped to bow changes
          notes:   [[t, k], ...]                            stopping finger from time t (0 open .. 4), snapped to bow changes
          pos:     [[t, semi], ...]                         left-hand position (semitone of the first finger) from time t,
                                                            hysteresis + minimum dwell, shifts snapped to bow changes
          sp:      [[t, sp], ...]                           sounding point (0 bridge .. 1 end of fingerboard), slow, 2 Hz keys
          vib:     [[t0, t1], ...]                          the solve's vibrato notes (hint: the engine also decides itself)
          entries: [t, ...]   exits: [t, ...]               after / before a rest of at least `--rest-min` s
          rests:   [[t0, t1], ...]
          stats: {...} } } }

Robustness: turning points with hysteresis, timed to the sub-frame by a parabola; micro-strokes (short AND small) merged;
play runs: gaps < `--fill` frames filled, runs < `--min-run` dropped; strings: median 3 + one-frame runs merged; the
left-hand position is a slow, quantised track (the capture's hand place is noisy and partly a tracking offset, so it is
clamped to plausible positions); stretches the solve could not see were already carried over by the solve (long notes
stay long). Timing is checked against the solve's own bow changes (`stats`).

    python tools/train3d/procplay_events.py [--solve T:/dt-work/quartet3d/perf_long/solve_raw] [--audio public/train/quartet3d/audio.m4a]
"""
import argparse, json, os, subprocess
import numpy as np
from scipy.ndimage import median_filter, gaussian_filter1d

PLAYERS = ['cellist', 'violin_left', 'viola_right', 'violin_right']
KIND = {'cellist': 'cello', 'violin_left': 'violin', 'viola_right': 'viola', 'violin_right': 'violin'}
# instrument geometry (Blender instrument coords: y along the body): nut, bridge top, end of fingerboard (corrector_rigs.js)
GEOM = {'violin': (0.485, 0.16377, 0.270), 'viola': (0.56014, 0.19017, 0.312), 'cello': (1.363, 0.682, 0.580)}
POS_RANGE = {'violin': (1.0, 8.0), 'viola': (1.0, 8.0), 'cello': (0.5, 9.0)}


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
    if i <= 0 or i >= len(u) - 1: return 0.0, float(u[i])
    a, b, c = u[i - 1], u[i], u[i + 1]
    den = a - 2 * b + c
    if abs(den) < 1e-9: return 0.0, float(b)
    d = float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))
    return d, float(b - 0.25 * (a - c) * d)


def turning_points(u, a, b, hyst):
    out = []
    if b - a < 3: return out
    ext_i, ext_v, dirn = a, u[a], 0
    for i in range(a + 1, b):
        v = u[i]
        if dirn == 0:
            if abs(v - u[a]) > hyst: dirn = 1 if v > u[a] else -1; ext_i, ext_v = i, v
            continue
        if (v - ext_v) * dirn > 0: ext_i, ext_v = i, v
        elif (ext_v - v) * dirn > hyst: out.append(ext_i); dirn = -dirn; ext_i, ext_v = i, v
    return out


def audio_features(path, fps, N):
    """loudness (0..1, slow) and onset strength (0..1) per frame of the mix"""
    sr = 16000
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).astype(np.float64)
    hop = sr / fps
    win = 1024
    rms = np.zeros(N); flux = np.zeros(N)
    prev = None
    w = np.hanning(win)
    for f in range(N):
        c = int(f * hop)
        seg = x[max(0, c - win // 2): c + win // 2]
        if len(seg) < win: seg = np.pad(seg, (0, win - len(seg)))
        rms[f] = np.sqrt(np.mean(seg ** 2) + 1e-12)
        S = np.log1p(30 * np.abs(np.fft.rfft(seg * w)))
        if prev is not None: flux[f] = np.maximum(S - prev, 0).sum()
        prev = S
    db = 20 * np.log10(rms + 1e-9)
    lo, hi = np.percentile(db, 5), np.percentile(db, 98)
    loud = np.clip((db - lo) / max(hi - lo, 1e-3), 0, 1)
    loud = gaussian_filter1d(loud, fps * 0.25)                      # phrase-level loudness, zero-phase
    flux = flux - median_filter(flux, int(fps * 0.5) | 1)
    flux = np.clip(flux / max(np.percentile(flux, 99), 1e-6), 0, 1)
    return loud, flux


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--solve', default='T:/dt-work/quartet3d/perf_long/solve_raw')
    ap.add_argument('--drivers', default='public/train/quartet3d/drivers.json')
    ap.add_argument('--audio', default='public/train/quartet3d/audio.m4a')
    ap.add_argument('--out', default='public/train/quartet3d/procplay.json')
    ap.add_argument('--hyst', type=float, default=0.012)
    ap.add_argument('--min-dur', type=float, default=1.6, help='micro-stroke: shorter than this (frames) ...')
    ap.add_argument('--min-amp', type=float, default=0.03, help='... and covering less of the hair than this')
    ap.add_argument('--fill', type=int, default=6)
    ap.add_argument('--min-run', type=int, default=8)
    ap.add_argument('--rest-min', type=float, default=0.8)
    ap.add_argument('--pos-dwell', type=float, default=1.2, help='left hand: minimum time in a position, s')
    ap.add_argument('--remap-stroke', default='', help='players whose captured stroke REGION is unreliable (e.g. violin_left: '
                    'his bow hand is hidden behind the cellist): their strokes keep their timing and extent, the region they lie in '
                    'is moved to the other player of the same instrument (median stroke centre while both play) or, without one, to 0.4 of the hair '
                    '(measured violin stroke centre, 0.26 m from the frog)')
    a = ap.parse_args()
    drivers = json.load(open(a.drivers))
    fps = drivers['fps']; N = drivers['frames']
    T = lambda f: round(float(f) / fps, 4)
    loud, onset = audio_features(a.audio, fps, N)
    G_RATE = 15.0
    gi = np.arange(0, N, fps / G_RATE)
    out = dict(version=1, fps=fps, frames=N, duration=round(N / fps, 4),
               extraction=dict(hyst=a.hyst, min_dur=a.min_dur, min_amp=a.min_amp, fill=a.fill, min_run=a.min_run, rest_min=a.rest_min, pos_dwell=a.pos_dwell, solve=a.solve),
               global_=None, players={})
    out['global'] = dict(rate=G_RATE, loud=[round(float(np.interp(i, np.arange(N), loud)), 3) for i in gi],
                         onset=[round(float(np.interp(i, np.arange(N), gaussian_filter1d(onset, 1.0))), 3) for i in gi])
    del out['global_']
    for name in PLAYERS:
        z = np.load(os.path.join(a.solve, name + '.npz'))
        kind = KIND[name]; dp = drivers['players'][name]
        nut, bridge, fblen = GEOM[kind]; strLen = nut - bridge; fbEnd = nut - fblen
        u = np.clip(z['u'].astype(float), 0.0, 1.0)
        play = clean_play(z['play'].astype(bool), a.fill, a.min_run)
        remap = None
        if name in [x for x in a.remap_stroke.split(',') if x]:
            # stroke region from the music (the other violin plays the same figures): shift the slow stroke centre so its median
            # while both play matches the template's; timing and extent of every stroke are kept
            from scipy.ndimage import uniform_filter1d
            # template: the other player of the same instrument (the second violin plays the same figures), else the partner
            part = next((q for q in PLAYERS if q != name and KIND[q] == kind), None) or drivers['players'][name].get('partner')
            zc = uniform_filter1d(u, int(fps * 0.6))
            if part and os.path.exists(os.path.join(a.solve, part + '.npz')):
                zp = np.load(os.path.join(a.solve, part + '.npz')); up = np.clip(zp['u'].astype(float), 0, 1); pp_ = zp['play'].astype(bool)
                both = play & pp_
                target = float(np.median(uniform_filter1d(up, int(fps * 0.6))[both])) if both.sum() > fps else 0.4
            else: target = 0.4
            shift = target - float(np.median(zc[play]))
            u = np.clip(u + shift, 0.02, 0.98)
            remap = dict(partner=part, target_centre=round(target, 3), shift=round(shift, 3))
            print(name, 'stroke region remapped', remap)
        # ---- strokes: turning points per run
        allturns, R, TURNS, DYN = [], [], [], []
        for r0, r1 in runs(play):
            tp = turning_points(u, r0, r1, a.hyst)
            kn = [(float(r0), float(u[r0]))]
            for i in tp:
                d, v = parabola(u, i); kn.append((i + d, v))
            kn.append((float(r1 - 1), float(u[r1 - 1])))
            changed = True
            while changed and len(kn) > 3:
                changed = False
                for k in range(1, len(kn) - 2):
                    if kn[k + 1][0] - kn[k][0] < a.min_dur and abs(kn[k + 1][1] - kn[k][1]) < a.min_amp:
                        del kn[k:k + 2]; changed = True; break
            k = 1
            while k < len(kn) - 1:
                if (kn[k][1] - kn[k - 1][1]) * (kn[k + 1][1] - kn[k][1]) > 0: del kn[k]
                else: k += 1
            # a degenerate end segment (the run ends right at a turn) is folded into the last stroke
            if len(kn) > 2 and kn[-1][0] - kn[-2][0] < 0.6: del kn[-2]
            allturns += [t for t, _ in kn[1:-1]]
            R.append([T(r0), T(r1 - 1)])
            TURNS.append([[T(t), round(v, 4)] for t, v in kn])
            # dynamics per stroke: bow speed (hair fraction per second, against the player's own spread) and loudness
            for (t0, u0), (t1, u1) in zip(kn[:-1], kn[1:]):
                sp = abs(u1 - u0) / max((t1 - t0) / fps, 1e-3)
                lm = float(np.mean(loud[int(t0):int(t1) + 1]))
                DYN.append((sp, lm))
        if DYN:
            sps = np.array([d[0] for d in DYN]); s50, s90 = np.percentile(sps, 50), np.percentile(sps, 90)
            dyn = [round(float(np.clip(0.55 * lm + 0.45 * np.clip((sp - 0.5 * s50) / max(s90 - 0.5 * s50, 1e-3), 0, 1), 0, 1)), 3) for sp, lm in DYN]
        else: dyn = []
        turns = np.array(allturns)

        def snap(t, lim):
            if len(turns):
                j = np.argmin(np.abs(turns - t))
                if abs(turns[j] - t) <= lim: return float(turns[j])
            return t
        # ---- strings
        s = median_filter(z['string'].astype(int), 3, mode='nearest')
        for _ in range(2):
            for i in range(1, N - 1):
                if s[i] != s[i - 1] and s[i] != s[i + 1]: s[i] = s[i - 1]
        strings = [[0.0, int(s[0])]]
        for i in range(1, N):
            if s[i] != s[i - 1]: strings.append([T(snap(i - 0.5, 1.5)), int(s[i])])
        # ---- notes (stopping finger)
        fg = z['finger'].astype(int)
        notes = [[0.0, int(fg[0])]]
        for i in range(1, N):
            if fg[i] != fg[i - 1]: notes.append([T(snap(i - 0.5, 2.0)), int(fg[i])])
        # ---- left-hand position along the neck (semitone of the first finger), slow and quantised
        B = z['bones']; I = z['instrument']; names = list(z['names'])
        i1 = names.index('mixamorig:LeftHandIndex1')
        P = np.einsum('fij,fj->fi', np.linalg.inv(I), np.concatenate([B[:, i1, :3, 3], np.ones((N, 1))], 1))[:, :3]
        dn = np.clip(nut - P[:, 1], 0, strLen * 0.7)
        semi = -12 * np.log2(1 - dn / strLen)
        semi = gaussian_filter1d(median_filter(semi, 31, mode='nearest'), fps * 0.4)
        lo, hi = POS_RANGE[kind]
        semi = np.clip(semi, lo, hi)
        step = 1.0 if kind == 'cello' else 1.5                       # positions: a whole step apart (cello: a half step)
        q = lambda x: lo + round((x - lo) / step) * step
        cur = q(semi[0]); pos = [[0.0, round(cur, 2)]]; last = 0.0
        for i in range(N):
            if abs(semi[i] - cur) > 0.75 * step and (i / fps - last) >= a.pos_dwell:
                cur = q(semi[i]); last = i / fps
                pos.append([T(snap(i, 6.0)), round(cur, 2)])
        # ---- sounding point (from the solve's contact point in the instrument frame), slow
        C = np.einsum('fij,fj->fi', np.linalg.inv(I), np.concatenate([z['contact'], np.ones((N, 1))], 1))[:, :3]
        spr = np.clip((C[:, 1] - bridge) / (fbEnd - bridge), 0, 1)
        spr = np.where(play, spr, np.nan)
        good = ~np.isnan(spr)
        spf = np.interp(np.arange(N), np.arange(N)[good], spr[good]) if good.any() else np.full(N, 0.4)
        spf = gaussian_filter1d(spf, fps * 0.6)
        sp = [[T(i), round(float(spf[int(i)]), 3)] for i in np.arange(0, N, fps / 2)]
        # ---- vibrato hints, rests, entries, exits
        vib = [[T(r0), T(r1)] for r0, r1 in runs(np.abs(z['vib']) > 1e-3) if r1 - r0 > 4]
        rests, entries, exits = [], [], []
        Rp = runs(play)
        if Rp and Rp[0][0] > 0: rests.append([0.0, T(Rp[0][0])])
        for (a0, b0), (a1, b1) in zip(Rp[:-1], Rp[1:]):
            if (a1 - b0) / fps >= a.rest_min: rests.append([T(b0), T(a1)]); exits.append(T(b0)); entries.append(T(a1))
        if Rp and Rp[-1][1] < N: rests.append([T(Rp[-1][1]), T(N)])
        if Rp and Rp[0][0] > 0: entries.insert(0, T(Rp[0][0]))
        if Rp and Rp[-1][1] < N: exits.append(T(Rp[-1][1]))
        # ---- stats: our bow changes against the solve's (its change frame c follows the turn: the turn is at c - 0.5)
        err = np.array([float(np.min(np.abs(turns - (c - 0.5)))) for c in z['changes']]) if len(turns) else np.zeros(1)
        durs = np.diff(turns) / fps if len(turns) > 1 else np.zeros(1)
        stats = dict(turns=int(len(turns)), solve_changes=int(len(z['changes'])), runs=len(R),
                     timing_err_frames_median=round(float(np.median(err)), 3), timing_err_frames_p90=round(float(np.percentile(err, 90)), 3),
                     matched_within_1=round(float((err <= 1).mean()), 3), matched_within_2=round(float((err <= 2).mean()), 3),
                     stroke_s_p10_p50_p90=[round(float(x), 3) for x in np.percentile(durs, [10, 50, 90])],
                     string_changes=len(strings) - 1, notes=len(notes) - 1, shifts=len(pos) - 1, pos_semis=sorted(set(p[1] for p in pos)),
                     u_range=[round(float(u[play].min()), 3), round(float(u[play].max()), 3)] if play.any() else None, stroke_remap=remap)
        out['players'][name] = dict(kind=kind, partner=dp.get('partner'), side=dp.get('side', 1), runs=R, turns=TURNS, dyn=dyn,
                                    strings=strings, notes=notes, pos=pos, sp=sp, vib=vib, entries=entries, exits=exits, rests=rests, stats=stats)
        print(name, json.dumps(stats))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, 'w') as f: json.dump(out, f, separators=(',', ':'))
    print('wrote', a.out, os.path.getsize(a.out), 'bytes')


if __name__ == '__main__':
    main()
