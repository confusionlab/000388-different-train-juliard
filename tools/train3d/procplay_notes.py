"""Note events per player for the procedural playing engine (src/train/procplay.js): pitch, timing, confidence.

There is no score yet (tools/train3d/score_notes.py turns MusicXML / MIDI into public/train/quartet3d/score_notes.json, the same
format, which the engine prefers when it exists). Until then the notes are read off the sound:

  1. Polyphonic transcription: Spotify basic-pitch 0.4.0 (Apache-2.0; ICASSP 2022 model, ONNX runtime), run on the camera's two
     live microphone channels of 287_0880.MXF (94.0 s + 56.75 s; the camera's channels 3-8 are silent) and on the web mix; the
     frame posteriors (note and onset activation per semitone, 86 frames/s) of all sources are averaged.
  2. Notes are the BOW STROKES: the capture times every bow change to a frame (procplay.json turns; strokes longer than 0.4 s
     are split into units of <= 0.3 s so slurred pitch changes inside a long bow can still appear). Each unit gets one pitch.
  3. Voice assignment per player: an HMM over the units, the states are the pitches the instrument can play (violin G3-A6,
     viola C3-C6, cello C2-E5). Emission = log of the transcription's note activation over the unit's core (+ onset activation
     at a bow change) + how well the pitch fits the capture's string estimate for that moment (an open string up to a 6th above
     it costs nothing; higher positions a little; the neighbouring string more; anything else much more). Transition = interval
     cost (repeated notes cheap at a bow change, pitch changes inside a bow dearer). Different Trains is built of repeated
     figures: after a first decode the local repetition period of each player's stroke sequence (2-12 strokes, in a sliding
     window) is found and the pitches one and two periods away are added as a prior; decoded again (2 rounds).
  4. Confidence per note = the posterior marginal of the chosen pitch (forward-backward). The engine falls back to plausible
     fingering (capture string and finger) below its `noteConf` threshold.

Quality checks written to the output's `stats` (and printed): coverage (share of on-string time in notes with conf >= 0.5),
confidence quantiles, agreement of independent decodes of the two microphones, agreement of the pitch with the capture's string,
the repetition score.

Run in the transcription venv (basic-pitch needs its own: T:/dt-work/venv_bp, see docs/TRAIN.md):
    T:/dt-work/venv_bp/Scripts/python.exe -I tools/train3d/procplay_notes.py [--audio a.wav b.wav ...] [--out public/train/quartet3d/procplay_notes.json]
"""
import argparse, json, math, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
FR = 22050 / 256                                     # basic-pitch frames per second
OPEN = {'violin': [55, 62, 69, 76], 'viola': [48, 55, 62, 69], 'cello': [36, 43, 50, 57]}
RANGE = {'violin': (55, 93), 'viola': (48, 84), 'cello': (36, 76)}
NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
nm = lambda m: NAMES[m % 12] + str(m // 12 - 1)


def posteriors(path, cache):
    """basic-pitch frame posteriors (note, onset: frames x 88, MIDI 21..108), cached as npz"""
    key = os.path.join(cache, 'bp_' + os.path.splitext(os.path.basename(path))[0] + '.npz')
    if os.path.exists(key) and os.path.getmtime(key) >= os.path.getmtime(path):
        z = np.load(key)
        return z['note'].astype(np.float32), z['onset'].astype(np.float32)
    from basic_pitch.inference import predict
    from basic_pitch import ICASSP_2022_MODEL_PATH
    mo, _, ne = predict(path, ICASSP_2022_MODEL_PATH, onset_threshold=0.5, frame_threshold=0.3, minimum_note_length=58,
                        minimum_frequency=60, maximum_frequency=2700, melodia_trick=True)
    np.savez_compressed(key, note=mo['note'].astype(np.float16), onset=mo['onset'].astype(np.float16), contour=mo['contour'].astype(np.float16))
    json.dump([[float(s), float(e), int(p), float(a)] for s, e, p, a, *_ in ne], open(key[:-4] + '.json', 'w'))
    return mo['note'].astype(np.float32), mo['onset'].astype(np.float32)


def units_of(pl, split=0.4, unit=0.3):
    """strokes (bow change to bow change, on the string) -> units [t0, t1, starts_a_stroke, stroke index, run index]"""
    U = []
    si = 0
    for r, K in enumerate(pl['turns']):
        for (a, _), (b, _) in zip(K[:-1], K[1:]):
            if b - a < 1e-3: continue
            k = max(1, int(math.ceil((b - a) / unit))) if b - a > split else 1
            for j in range(k):
                U.append([a + (b - a) * j / k, a + (b - a) * (j + 1) / k, j == 0, si, r])
            si += 1
    return U


def string_at(pl, t):
    s = pl['strings'][0][1]
    for tt, v in pl['strings']:
        if tt <= t + 1e-6: s = v
        else: break
    return s


def emissions(pl, U, N, O, kind):
    lo, hi = RANGE[kind]
    M = np.arange(lo, hi + 1)
    op = OPEN[kind]
    E = np.zeros((len(U), len(M)))
    SAL = np.zeros((len(U), len(M)))
    S = np.zeros(len(U), int)
    F = N.shape[0]
    for i, (a, b, bc, _, _) in enumerate(U):
        d = b - a
        i0, i1 = int((a + 0.2 * d) * FR), int((b - 0.1 * d) * FR) + 1
        i0 = min(max(i0, 0), F - 2); i1 = min(max(i1, i0 + 2), F)
        sal = N[i0:i1, M - 21].mean(0)
        e = np.log(0.03 + sal)
        if bc:
            j0, j1 = max(int((a - 0.03) * FR), 0), min(int((a + 0.06) * FR) + 1, F)
            ons = O[j0:j1, M - 21].max(0) if j1 > j0 else np.zeros(len(M))
            e += 0.5 * np.log(0.03 + ons)
        s = string_at(pl, (a + b) / 2); S[i] = s
        n = M - op[s]
        pri = np.full(len(M), -3.0)
        for s2 in (s - 1, s + 1):                                    # playable on the neighbouring string (estimate off by one)
            if 0 <= s2 <= 3:
                n2 = M - op[s2]
                pri = np.where((n2 >= 0) & (n2 <= 9), np.maximum(pri, -1.2), pri)
        pri = np.where((n >= 10) & (n <= 14), np.maximum(pri, -0.4), pri)
        pri = np.where((n >= 0) & (n <= 9), 0.0, pri)
        E[i] = e + pri
        SAL[i] = sal
    return M, E, SAL, S


def trans_matrix(M, bc):
    D = np.abs(M[:, None] - M[None, :]).astype(float)
    if bc: C = 0.5 * (D > 0) + 0.07 * np.minimum(D, 12) + 2.0 * (D > 12)
    else: C = 1.6 * (D > 0) + 0.07 * np.minimum(D, 12) + 2.0 * (D > 12)
    return -C


def decode(U, E, M, prior=None, tau=0.6):
    """Viterbi + forward-backward over the units (a new run restarts); returns MAP index per unit and its marginal"""
    n, K = E.shape
    L = (E + (prior if prior is not None else 0)) / tau
    TB, TS = trans_matrix(M, True) / tau, trans_matrix(M, False) / tau
    path = np.zeros(n, int); marg = np.zeros((n, K))
    # split into runs
    starts = [0] + [i for i in range(1, n) if U[i][4] != U[i - 1][4]] + [n]
    for a, b in zip(starts[:-1], starts[1:]):
        m = b - a
        V = np.zeros((m, K)); B = np.zeros((m, K), int)
        fw = np.zeros((m, K)); bw = np.zeros((m, K))
        V[0] = L[a]; fw[0] = L[a] - np.logaddexp.reduce(L[a])
        for t in range(1, m):
            T = TB if U[a + t][2] else TS
            x = V[t - 1][:, None] + T
            B[t] = np.argmax(x, 0); V[t] = x[B[t], np.arange(K)] + L[a + t]
            y = fw[t - 1][:, None] + T
            fw[t] = np.logaddexp.reduce(y, 0) + L[a + t]; fw[t] -= np.logaddexp.reduce(fw[t])
        for t in range(m - 2, -1, -1):
            T = TB if U[a + t + 1][2] else TS
            y = T + (L[a + t + 1] + bw[t + 1])[None, :]
            bw[t] = np.logaddexp.reduce(y, 1); bw[t] -= np.logaddexp.reduce(bw[t])
        p = np.zeros(m, int); p[-1] = int(np.argmax(V[-1]))
        for t in range(m - 1, 0, -1): p[t - 1] = B[t, p[t]]
        g = fw + bw; g -= np.logaddexp.reduce(g, 1)[:, None]
        path[a:b] = p; marg[a:b] = np.exp(g)
    return path, marg


def pattern_prior(U, path, M, beta=1.0, win=24):
    """local repetition: per stroke the period (2-12 strokes) best explaining its neighbourhood; prior on the pitches 1 and 2
    periods away (strokes, not units: one pitch per stroke = its first unit)"""
    n, K = len(U), len(M)
    first = {}
    for i, u in enumerate(U):
        if u[2]: first[u[3]] = i
    strokes = sorted(first)
    sp = np.array([path[first[s]] for s in strokes])
    srun = np.array([U[first[s]][4] for s in strokes])
    prior = np.zeros((n, K)); score = []
    for j, s in enumerate(strokes):
        a, b = max(0, j - win), min(len(strokes), j + win + 1)
        best, bp = 0.0, 0
        for P in range(2, 13):
            idx = np.arange(a, b - P)
            idx = idx[srun[idx] == srun[idx + P]]
            if len(idx) < 2 * P: continue
            ag = float(np.mean(sp[idx] == sp[idx + P])) - 0.012 * P
            if ag > best: best, bp = ag, P
        score.append(best)
        if bp == 0 or best < 0.3: continue
        w = np.zeros(K); ws = 0
        for k, wk in ((-2, 0.5), (-1, 1.0), (1, 1.0), (2, 0.5)):
            jj = j + k * bp
            if 0 <= jj < len(strokes) and srun[jj] == srun[j]: w[sp[jj]] += wk; ws += wk
        if ws:
            for i in range(first[s], n):
                if U[i][3] != s: break
                prior[i] += beta * min(best / 0.7, 1.0) * w / ws * (1.0 if U[i][2] else 0.5)
    return prior, float(np.mean(score)) if score else 0.0


def assign(pl, kind, N, O, rounds=2):
    U = units_of(pl)
    M, E, SAL, S = emissions(pl, U, N, O, kind)
    path, marg = decode(U, E, M)
    rep = 0.0
    for _ in range(rounds):
        prior, rep = pattern_prior(U, path, M)
        path, marg = decode(U, E, M, prior)
    return U, M, path, marg, SAL, S, rep


def notes_from(U, M, path, marg, SAL, S, kind, agree=None):
    out = []
    for i, u in enumerate(U):
        m = int(M[path[i]]); sal = float(SAL[i, path[i]])
        # confidence: the HMM's marginal (which the priors make over-sure) times how many independent single-source decodes
        # read the same pitch (stability), smoothed over the neighbouring units
        c = float(marg[i, path[i]]) * (float(agree[i]) if agree is not None else 1.0)
        if out and not u[2] and out[-1][2] == m and out[-1][-1] == u[3]:
            o = out[-1]; w0 = o[1] - o[0]; w1 = u[1] - u[0]
            o[3] = (o[3] * w0 + c * w1) / (w0 + w1); o[5] = (o[5] * w0 + sal * w1) / (w0 + w1); o[1] = u[1]
        else:
            out.append([u[0], u[1], m, c, int(S[i]), sal, u[3]])
    return out


def main():
    ap = argparse.ArgumentParser()
    nd = 'T:/dt-work/quartet3d/procplay/notes'
    ap.add_argument('--audio', nargs='+', default=[f'{nd}/ch1.wav', f'{nd}/ch2.wav', os.path.join(REPO, 'public/train/quartet3d/audio.m4a')])
    ap.add_argument('--cache', default=nd)
    ap.add_argument('--events', default=os.path.join(REPO, 'public/train/quartet3d/procplay.json'))
    ap.add_argument('--out', default=os.path.join(REPO, 'public/train/quartet3d/procplay_notes.json'))
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    ev = json.load(open(a.events))
    post = [posteriors(p, a.cache) for p in a.audio]
    F = min(n.shape[0] for n, _ in post)
    N = np.mean([n[:F] for n, _ in post], 0); O = np.mean([o[:F] for _, o in post], 0)
    out = dict(version=1, source='audio', model='basic-pitch 0.4.0 (ICASSP 2022 model, Apache-2.0), ONNX',
               audio=[os.path.basename(p) for p in a.audio], a4=440, segment_s=ev['duration'],
               format='notes: [t0 s, t1 s, midi, confidence 0..1, capture string estimate 0 = lowest]', players={})
    for name, pl in ev['players'].items():
        kind = pl['kind']
        U, M, path, marg, SAL, S, rep = assign(pl, kind, N, O)
        # independent decodes per source (agreement = how stable the reading is)
        sub = []
        for n1, o1 in post:
            U1, M1, p1, m1, _, _, _ = assign(pl, kind, n1[:F], o1[:F])
            sub.append(M1[p1])
        agree = float(np.mean(sub[0] == sub[1])) if len(sub) >= 2 else []
        dec = M[path]
        agree_comb = [float(np.mean(s_ == dec)) for s_ in sub]
        ag = np.mean([s_ == dec for s_ in sub], 0) if sub else np.ones(len(U))
        ag = np.convolve(np.pad(ag, 2, mode='edge'), np.array([1, 2, 4, 2, 1]) / 10.0, mode='valid')
        notes = notes_from(U, M, path, marg, SAL, S, kind, ag)
        on_t = sum(n[1] - n[0] for n in notes)
        conf = np.array([n[3] for n in notes]); dur = np.array([n[1] - n[0] for n in notes])
        op = OPEN[kind]
        fit = np.array([0 <= n[2] - op[n[4]] <= 9 for n in notes])
        st = dict(notes=len(notes), on_string_s=round(on_t, 2),
                  coverage_conf50=round(float(dur[conf >= 0.5].sum() / max(on_t, 1e-6)), 3),
                  coverage_conf80=round(float(dur[conf >= 0.8].sum() / max(on_t, 1e-6)), 3),
                  conf_p10_p50_p90=[round(float(x), 3) for x in np.percentile(conf, [10, 50, 90])],
                  conf_mean_time_weighted=round(float((conf * dur).sum() / max(on_t, 1e-6)), 3),
                  salience_median=round(float(np.median([n[5] for n in notes])), 3),
                  mics_agree=round(agree, 3) if agree != [] else None, mic_vs_combined=[round(x, 3) for x in agree_comb],
                  pitch_on_capture_string=round(float(fit.mean()), 3), repetition=round(rep, 3),
                  range=[nm(int(min(n[2] for n in notes))), nm(int(max(n[2] for n in notes)))],
                  top_pitches=[[nm(int(m)), round(float(dur[[n[2] == m for n in notes]].sum()), 2)] for m in
                               sorted(set(n[2] for n in notes), key=lambda m: -dur[[n[2] == m for n in notes]].sum())[:8]])
        out['players'][name] = dict(kind=kind, notes=[[round(n[0], 4), round(n[1], 4), n[2], round(n[3], 3), n[4]] for n in notes], stats=st)
        print(name, json.dumps(st))
    with open(a.out, 'w') as f: json.dump(out, f, separators=(',', ':'))
    print('wrote', a.out, os.path.getsize(a.out), 'bytes')


if __name__ == '__main__':
    main()
