# Performance capture, step 5b: the humanising pass for string players (used by perf_solve.py).
#
# It is a set of small, named layers added to the captured body BEFORE the constraints are closed again, so the bow
# stays on its string at the captured stroke position, the left hand stays on the neck, the feet and the seat stay
# put. Nothing here changes stroke position, string angle or sounding point: the bowing is the capture's.
#
# Layers (amplitudes in degrees; all scaled by --humanise <amount>, each one by its entry in perf_config.json "humanise"):
#   breath      chest and shoulders at each player's own rate (3.3 - 4.2 s, wandering), inhale quicker than exhale
#   cue         before an entry (bow lands on the string): a sharper in-breath, the head lifts and nods into the note;
#               a partner who is already playing answers with a smaller one
#   glance      before an entry the head turns to the desk partner (less for the chin instruments), and back
#   sway        torso turns and tips with the stroke (slow part of the stroke position), leans in with the loudness
#   nod         a small head nod on strong bow changes; the head counter-turns the torso sway (the gaze stays)
#   scapula     the bow-arm shoulder reaches forward towards the tip and lifts for the low strings
#   follow      at a bow change the hand lags the stick (wrist and fingers follow through); the instrument gives a little
#   shifts      weight shifts on the seat every 5 - 11 s and after a phrase ends (settling, with an out-breath)
#   asym        fixed small asymmetries per player (a shoulder a little higher, the head a little tilted)
#   drift       never still: 1/f postural noise (0.05 - 1.2 Hz) on pelvis, spine, head; stronger while resting
#   tremor      physiological tremor (8 - 11 Hz, a few hundredths of a degree) on the instrument and the resting bow
#   hair        spring follow-through on hair bones where the rig has them
import numpy as np
from scipy.ndimage import gaussian_filter1d
from perf_rig import aa, UP, sstep

DEFAULT = dict(breath=1.0, cue=1.0, glance=1.0, sway=1.0, nod=1.0, scapula=1.0, follow=1.0, shifts=1.0, asym=1.0, drift=1.0, tremor=1.0, hair=1.0,
               breath_chest_deg=0.9, breath_shoulder_deg=1.1, cue_chest_deg=2.0, cue_head_deg=3.0, glance_deg=13.0, glance_chin_deg=6.0,
               sway_yaw_deg=2.6, sway_roll_deg=1.2, lean_deg=1.8, nod_deg=1.3, scapula_reach_deg=7.0, scapula_lift_deg=3.0,
               shift_deg=1.6, asym_deg=1.3, drift_spine_deg=0.5, drift_head_deg=0.75, drift_hips_deg=0.3, tremor_deg=0.04, rest_gain=1.4)


def params(user):
    p = dict(DEFAULT); p.update(user or {}); return p


def noise(N, fps, lo, hi, rng, slope=1.0):
    """Unit-variance noise with a 1/f^slope spectrum between lo and hi Hz (slope 0 = flat band)."""
    n = max(N, 16); f = np.fft.rfftfreq(n, 1 / fps)
    a = np.zeros(len(f)); m = (f >= lo) & (f <= hi)
    a[m] = 1.0 / np.maximum(f[m], 1e-3) ** (slope / 2)
    x = np.fft.irfft(a * np.exp(1j * rng.uniform(0, 2 * np.pi, len(f))), n)[:N]
    return x / max(x.std(), 1e-9)


def bump(N, centre, rise, fall):
    """Smooth pulse peaking at frame `centre`."""
    t = np.arange(N, dtype=float)
    return np.where(t < centre, sstep((t - (centre - rise)) / max(rise, 1e-6)), 1 - sstep((t - centre) / max(fall, 1e-6)))


def rv(v, S):
    """(pitch forward, roll to the left, yaw to the left) in degrees, in the player's heading -> rotation in C."""
    left = S.Ry @ np.array([1.0, 0, 0]); fwd = S.Ry @ np.array([0, -1.0, 0])
    r = np.radians(v)
    return aa(UP, r[2]) @ aa(left, r[0]) @ aa(fwd, -r[1])


def context(solvers, level, fps):
    return dict(level=level, fps=fps, players={p: dict(play=S.play, entries=S.entries, exits=S.exits, seat=S.cfg['seat'], partner=S.cfg.get('partner'))
                                               for p, S in solvers.items()})


def build(S, ctx, user, amount):
    P = params(user); N = S.N; fps = ctx['fps']; rng = np.random.default_rng(1000 + S.cfg['seed'])
    g = lambda k: amount * P[k]
    z3 = lambda: np.zeros((N, 3))
    hips, spine, neck, head = z3(), z3(), z3(), z3()
    shL, shR = np.zeros((N, 2)), np.zeros((N, 2))
    inst, restbow = z3(), z3()
    play = S.play.astype(float); on = S.on_w
    resting = 1 - gaussian_filter1d(play, 6, mode='nearest')
    t = np.arange(N) / fps
    chin = not S.cello

    # ---- breath: own rate, wandering; inhale takes about 40 % of the cycle
    rate = rng.uniform(0.24, 0.30) * (1 + 0.08 * noise(N, fps, 0.02, 0.15, rng))
    ph = 2 * np.pi * np.cumsum(rate) / fps + rng.uniform(0, 6.28)
    x = (ph / (2 * np.pi)) % 1.0
    br = np.where(x < 0.4, np.sin(0.5 * np.pi * x / 0.4) ** 2, np.cos(0.5 * np.pi * (x - 0.4) / 0.6) ** 2) - 0.45
    depth = 1 + 0.25 * noise(N, fps, 0.02, 0.2, rng)
    breath = br * depth * g('breath')
    # ---- cue breath before entries (own: full; the partner's: a third), and the nod into the note
    cue = np.zeros(N); cue_head = np.zeros(N)
    own = [(int(e), 1.0) for e in S.entries]
    partner = ctx['players'].get(S.cfg.get('partner'))
    if partner is not None: own += [(int(e), 0.35) for e in partner['entries'] if play[min(e, N - 1)] > 0]
    for e, w in own:
        c = e - 0.22 * fps
        cue += w * bump(N, c, 0.55 * fps, 0.45 * fps)
        cue_head += w * (bump(N, c, 0.5 * fps, 0.22 * fps) - 0.8 * bump(N, e + 0.06 * fps, 0.2 * fps, 0.45 * fps))
    cue *= g('cue'); cue_head *= g('cue')
    spine[:, 0] += -P['breath_chest_deg'] * breath - P['cue_chest_deg'] * cue
    lift = P['breath_shoulder_deg'] * breath + 1.25 * P['cue_chest_deg'] * cue
    shL[:, 0] += lift; shR[:, 0] += lift * 0.9
    head[:, 0] += -P['cue_head_deg'] * cue_head * (0.6 if chin else 1.0)
    neck[:, 0] += 0.25 * P['breath_chest_deg'] * breath

    # ---- glances to the desk partner before entries and as a phrase ends
    side = 1.0 if S.cfg['seat'][1] > 0.9 else -1.0            # window seat: the partner sits to the left (+yaw); aisle seat: to the right
    gl = np.zeros(N)
    for e in S.entries:
        gl += bump(N, e - 0.55 * fps, 0.4 * fps, 0.4 * fps) * rng.uniform(0.7, 1.0)
    for e in S.exits:
        if rng.random() < 0.6: gl += 0.5 * bump(N, e + 0.5 * fps, 0.45 * fps, 0.6 * fps)
    if partner is not None:
        for e in partner['entries']:
            if rng.random() < 0.5: gl += 0.45 * bump(N, e - 0.35 * fps, 0.35 * fps, 0.45 * fps)
    gl = np.clip(gl, 0, 1.2) * g('glance')
    gd = P['glance_chin_deg'] if chin else P['glance_deg']
    head[:, 2] += side * gd * gl * 0.7; neck[:, 2] += side * gd * gl * 0.3; spine[:, 2] += side * gd * gl * 0.12
    head[:, 0] += -0.12 * gd * gl

    # ---- torso sway with the stroke and the phrase
    u_slow = gaussian_filter1d(S.u, 5, mode='nearest'); u_c = (u_slow - gaussian_filter1d(S.u, 45, mode='nearest')) * on
    lvl = np.clip(gaussian_filter1d(ctx['level'], 18, mode='nearest') - 1.0, -0.8, 0.8)
    sway_yaw = P['sway_yaw_deg'] * 2.0 * u_c * g('sway') * (1.0 if not S.cello else 0.7)
    sway_roll = P['sway_roll_deg'] * 2.0 * u_c * g('sway') * (-1.0 if not S.cello else 1.0)
    spine[:, 2] += sway_yaw; spine[:, 1] += sway_roll
    spine[:, 0] += P['lean_deg'] * lvl * gaussian_filter1d(play, 10, mode='nearest') * g('sway')
    hips[:, 2] += 0.2 * sway_yaw
    head[:, 2] += -0.55 * sway_yaw; head[:, 1] += -0.5 * sway_roll      # the gaze stays

    # ---- nod on strong bow changes
    nod = np.zeros(N)
    if len(S.changes) > 2:
        amp = np.array([abs(S.u[min(c + 3, N - 1)] - S.u[max(c - 3, 0)]) for c in S.changes]); thr = np.percentile(amp, 65)
        for c, a in zip(S.changes, amp):
            if a >= thr and S.v[min(c + 1, N - 1)] > 0:            # into a down-bow
                nod += min(a / max(thr, 1e-6), 1.6) * bump(N, c + 1.5, 2.5, 0.22 * fps)
    head[:, 0] += P['nod_deg'] * nod * g('nod') * (0.6 if chin else 1.0); neck[:, 0] += 0.4 * P['nod_deg'] * nod * g('nod')

    # ---- scapula: reach towards the tip, lift for the low strings (violin / viola: bass side = high elbow)
    reach = (S.u - 0.5) * 2 * on
    low = (1 - S.string / 3.0) if not S.cello else (S.string / 3.0)
    shR[:, 1] += P['scapula_reach_deg'] * gaussian_filter1d(reach, 1.2, mode='nearest') * g('scapula')
    shR[:, 0] += P['scapula_lift_deg'] * gaussian_filter1d(low * on, 3, mode='nearest') * g('scapula')

    # ---- follow-through: the hand lags the stick at bow changes; the instrument gives with each change
    vs = S.v / max(np.percentile(np.abs(S.v), 90), 0.05)
    v_late = np.roll(gaussian_filter1d(vs, 1.5, mode='nearest'), 2); v_late[:2] = v_late[2]
    hand_lag = np.clip(v_late - vs, -1.5, 1.5) * g('follow')
    acc = np.gradient(gaussian_filter1d(vs, 1.0, mode='nearest'))
    inst[:, 0] += (0.30 if not S.cello else 0.06) * np.clip(acc * 3, -1.5, 1.5) * g('follow')
    inst[:, 2] += (0.20 if not S.cello else 0.04) * np.clip(vs, -1.5, 1.5) * g('follow')
    inst[:, 0] += (0.12 if not S.cello else 0.03) * S.vib * g('follow')

    # ---- weight shifts and settling
    sh = np.zeros(N); cur = rng.uniform(-0.5, 0.5); tnext = rng.uniform(2, 6); events = sorted([float(e) / fps + 0.4 for e in S.exits])
    k = 0; level_ = cur; times = []
    while tnext < N / fps:
        times.append(tnext); tnext += rng.uniform(5, 11)
    times = sorted(times + events)
    last = 0.0; val = cur
    for tt in times:
        new = float(np.clip(-val * rng.uniform(0.3, 1.0) + rng.uniform(-0.5, 0.5), -1, 1))
        sh += (new - val) * sstep((t - tt) / rng.uniform(0.9, 1.6)); val = new
    sh += cur
    hips[:, 1] += P['shift_deg'] * sh * g('shifts'); spine[:, 1] += -0.6 * P['shift_deg'] * sh * g('shifts'); head[:, 1] += -0.25 * P['shift_deg'] * sh * g('shifts')
    hips[:, 0] += 0.4 * P['shift_deg'] * gaussian_filter1d(sh, 20, mode='nearest') * g('shifts')
    settle = np.zeros(N)
    for e in S.exits:
        settle += bump(N, e + 0.9 * fps, 0.8 * fps, 2.5 * fps)
    spine[:, 0] += 1.0 * settle * g('shifts'); shL[:, 0] += -1.4 * settle * g('shifts'); shR[:, 0] += -1.6 * settle * g('shifts')

    # ---- fixed asymmetries
    a = rng.uniform(-1, 1, 5) * P['asym_deg'] * g('asym')
    spine[:, 1] += a[0] * 0.6; head[:, 1] += a[1]; head[:, 2] += a[2] * 0.5; shL[:, 0] += a[3] * 0.7; shR[:, 0] += a[4] * 0.7

    # ---- drift (1/f) and tremor
    gain = (1 + (P['rest_gain'] - 1) * resting)[:, None] * g('drift')
    spine += P['drift_spine_deg'] * gain * np.stack([noise(N, fps, 0.05, 0.6, rng) for _ in range(3)], 1) * [1.0, 0.8, 0.8]
    hips += P['drift_hips_deg'] * gain * np.stack([noise(N, fps, 0.03, 0.3, rng) for _ in range(3)], 1) * [0.6, 1.0, 0.7]
    hd = np.stack([noise(N, fps, 0.05, 1.2, rng) for _ in range(3)], 1) * [1.0, 0.7, 1.0]
    head += P['drift_head_deg'] * gain * hd * (0.55 if chin else 1.0); neck += 0.35 * P['drift_head_deg'] * gain * hd
    tr = lambda: np.stack([noise(N, fps, 8.0, 11.0, rng, 0) for _ in range(3)], 1) * (1 + 0.4 * noise(N, fps, 0.1, 1.0, rng))[:, None]
    inst += (P['tremor_deg'] * tr() + 0.18 * np.stack([noise(N, fps, 0.1, 2.0, rng) for _ in range(3)], 1)) * g('tremor') * (1.0 if not S.cello else 0.25)
    restbow += (2.5 * P['tremor_deg'] * tr() + 0.9 * np.stack([noise(N, fps, 0.15, 1.5, rng) for _ in range(3)], 1)) * g('tremor')
    elbow = 0.10 * noise(N, fps, 0.05, 0.8, rng) * g('drift')

    out = dict(hips=hips, spine=spine, neck=neck, head=head, shoulder_L=shL, shoulder_R=shR, inst_rot=inst, rest_bow=restbow,
               hand_lag=hand_lag, elbow=elbow)
    # Driver tracks for the live humanizer (src/train/humanize.js): what needs the whole performance to compute, at unit
    # gain. The page adds the parameterised motion itself (breath, noise, shifts, glances are generated there).
    r3 = lambda x: np.round(np.asarray(x, float), 3).tolist()
    out['drivers'] = dict(
        cello=bool(S.cello), chin=bool(chin), side=float(side), seed=int(S.cfg['seed']), partner=S.cfg.get('partner'),
        entries=[int(e) for e in S.entries], exits=[int(e) for e in S.exits],
        on=r3(on), play=r3(gaussian_filter1d(play, 10, mode='nearest')), rest=r3(resting), u=r3(S.u),
        sway=r3(2.0 * u_c),                                   # slow part of the stroke position, centred
        reach=r3(gaussian_filter1d(reach, 1.2, mode='nearest')), low=r3(gaussian_filter1d(low * on, 3, mode='nearest')),
        lag=r3(np.clip(v_late - vs, -1.5, 1.5)), kick=r3(np.clip(acc * 3, -1.5, 1.5)), vel=r3(np.clip(vs, -1.5, 1.5)),
        nod=r3(nod), vib=r3(S.vib))
    # the cello's scroll rides a little on the chest
    out['cello_shift'] = np.stack([-np.radians(spine[:, 1]) * 0.12, np.zeros(N), np.zeros(N)], 1) @ S.Ry.T if S.cello else z3()
    # ---- hair bones: damped spring driven by the head's added rotation
    hair = [n for n in S.rig.names if n.startswith('Bone_')]
    if hair and g('hair') > 0:
        drive = np.gradient(head + neck, axis=0) * fps                    # deg / s
        out['hair'] = {}
        for j, n in enumerate(hair):
            x = np.zeros(3); vel = np.zeros(3); rec = np.zeros((N, 3)); w0 = 2 * np.pi * rng.uniform(2.2, 3.2); zeta = 0.35
            for i in range(N):
                accn = -w0 * w0 * x - 2 * zeta * w0 * vel - 0.9 * np.gradient(drive, axis=0)[i] * fps * 0.02
                vel += accn / fps; x += vel / fps; rec[i] = x
            out['hair'][n] = np.clip(rec, -6, 6) * g('hair') + 0.25 * np.stack([noise(N, fps, 0.2, 2.0, rng) for _ in range(3)], 1) * g('hair')
    return out


def apply_body(S, Dm, hum):
    """Captured body deltas + the humanising rotations (pelvis, spine, neck, head, shoulder girdle)."""
    rig, I = S.rig, S.I
    out = Dm.copy()
    fwd = S.Ry @ np.array([0, -1.0, 0])
    for t in range(len(Dm)):
        D = out[t]
        rig.turn(D, I('Hips'), rv(hum['hips'][t], S))
        for b, w in (('Spine', 0.30), ('Spine1', 0.35), ('Spine2', 0.35)):
            rig.turn(D, I(b), rv(hum['spine'][t] * w, S))
        rig.turn(D, I('Neck'), rv(hum['neck'][t], S))
        rig.turn(D, I('Head'), rv(hum['head'][t], S))
        for s, sg in (('Left', 1.0), ('Right', -1.0)):
            el, pr = np.radians(hum['shoulder_' + s[0]][t])
            rig.turn(D, I(s + 'Shoulder'), aa(UP, -sg * pr) @ aa(fwd, sg * el))
    return out
