"""Objective check of a rendered score (tools/musician/render_audio.mjs): per planned note the pitch heard in the WAV
(autocorrelation f0 over the middle of the note) against the note, and the level against the dynamic.
    python tools/musician/check_audio.py <wav> <plan.json> [--png out.png]
"""
import argparse, json, math, sys, wave
import numpy as np

def read_wav(p):
    with wave.open(p) as w:
        fs, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float64) / 32768
    return fs, x.reshape(-1, ch).mean(axis=1)

def f0_of(seg, fs, fmin, fmax):
    seg = seg - seg.mean()
    if np.sqrt((seg ** 2).mean()) < 1e-4: return None
    n = len(seg); spec = np.fft.rfft(seg * np.hanning(n), 2 * n)
    ac = np.fft.irfft(np.abs(spec) ** 2)[:n]
    lo, hi = int(fs / fmax), min(n - 1, int(fs / fmin))
    # normalised difference (YIN-like): first dip under 0.25 of the cumulative mean, else the global minimum
    e = np.cumsum(seg[::-1] ** 2)[::-1]
    d = e[0] + e - 2 * ac
    d[0] = 0
    cm = d[1:] / (np.cumsum(d[1:]) / np.arange(1, n) + 1e-12)
    cm = np.concatenate([[1], cm])
    cand = [i for i in range(lo, hi) if cm[i] < 0.25 and cm[i] <= cm[i - 1] and cm[i] <= cm[i + 1]]
    i = cand[0] if cand else lo + int(np.argmin(cm[lo:hi]))
    if 0 < i < n - 1:                                            # parabolic refinement
        a, b, c = cm[i - 1], cm[i], cm[i + 1]; den = a - 2 * b + c
        i = i + (0.5 * (a - c) / den if den else 0)
    return fs / i

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('wav'); ap.add_argument('plan'); ap.add_argument('--png'); a = ap.parse_args()
    fs, x = read_wav(a.wav)
    plan = json.load(open(a.plan))
    rows, ok, tot = [], 0, 0
    for n in plan['notes']:
        dur = n['t1'] - n['t0']
        if dur < 0.12 or n.get('trill'): continue
        a0, a1 = n['t0'] + 0.25 * dur, n['t0'] + min(0.75 * dur, 0.25 * dur + 0.3)
        if n.get('pizz'): a0, a1 = n['t0'] + 0.02, n['t0'] + min(0.12, 0.8 * dur)
        seg = x[int(a0 * fs):int(a1 * fs)]
        want = 440 * 2 ** ((n['midi'] - 69) / 12)
        if len(n.get('chord', [])) > 1: continue                  # double stops: skip
        f = f0_of(seg, fs, want / 1.6, want * 1.6)
        rms = 20 * math.log10(np.sqrt((seg ** 2).mean()) + 1e-9)
        cents = 1200 * math.log2(f / want) if f else None
        tot += 1; good = cents is not None and abs(cents) < 35; ok += good
        rows.append((n['i'], n['t0'], n['midi'], n['dyn'], cents, rms, good, n.get('art')))
    bad = [r for r in rows if not r[6]]
    print(f'{a.wav}: pitch within 35 cents on {ok}/{tot} notes ({100 * ok / max(tot, 1):.1f} %)')
    for r in bad[:12]: print(f'   note {r[0]} t {r[1]:.2f} midi {r[2]} dyn {r[3]} art {r[7]}: {"no pitch" if r[4] is None else f"{r[4]:+.0f} cents"}, {r[5]:.1f} dB')
    d = np.array([r[3] for r in rows]); l = np.array([r[5] for r in rows])
    if len(d) > 3:
        print(f'level vs dynamic: correlation {np.corrcoef(d, l)[0, 1]:.2f}; mean dB at pp/p {l[d < 0.35].mean() if (d < 0.35).any() else float("nan"):.1f}, mf {l[(d >= 0.35) & (d < 0.7)].mean() if ((d >= 0.35) & (d < 0.7)).any() else float("nan"):.1f}, f/ff {l[d >= 0.7].mean() if (d >= 0.7).any() else float("nan"):.1f}')
    pk = np.abs(x).max(); print(f'peak {pk:.3f}, clipped samples {(np.abs(x) > 0.999).sum()}, DC {x.mean():.2e}')
    if a.png:
        import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(18, 6))
        ax.specgram(x, NFFT=4096, Fs=fs, noverlap=3072, cmap='magma', vmin=-120)
        ax.set_ylim(0, 3000)
        for n in plan['notes']:
            ax.plot([n['t0'], n['t1']], [440 * 2 ** ((n['midi'] - 69) / 12)] * 2, color='cyan', lw=1, alpha=0.7)
        ax.set_xlabel('s'); ax.set_ylabel('Hz'); ax.set_title(a.wav)
        fig.tight_layout(); fig.savefig(a.png, dpi=90); print('  ->', a.png)
    sys.exit(0 if ok >= 0.9 * tot else 1)

if __name__ == '__main__':
    main()
