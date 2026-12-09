#!/usr/bin/env python3
"""Procedural facial animation for a MetaHuman string player (Face_ControlBoard_CtrlRig values per frame).

    face_anim.py --out T:/unreal/metahuman/face/cellist_face_anim.json [--player cellist] [--seed 1] [--amount 1.0]
                 [--plot qa.png] [--preview preview.mp4] [--camera Close]

Pure Python (numpy / scipy / matplotlib / Pillow, ffmpeg for the preview). Inputs:
  * public/train/quartet3d/drivers.json   per-frame bow / music tracks, entries / exits (29.97 fps, 1700 frames)
  * public/train/quartet3d/quartet.json   seats (coach metres)
  * tools/unreal/dt_config.json           cameras (the viewer's position for glances at the viewer)
  * T:/unreal/src/audio/quartet.wav        short-time RMS and spectral flux = musical intensity
  * T:/unreal/metahuman/face/controls.json control names / types / limits dumped from the rig (validation, clamping)

Layers (all deterministic from --seed; amplitudes in PARAMS; --amount scales every expressive delta from neutral):
  gaze      fixations (0.4-3 s) on fingerboard / score, forced glances at the partner / viewer exactly where the body
            layer (src/train/humanize.js) turns the head; saccades on the main sequence, micro-saccades and drift;
            eyes lead the head by 100-200 ms and counter-rotate as it turns (VOR), so they travel further than the head
  lids      upper lid follows vertical gaze (lower when looking down), opens a touch at glances / cue breaths
  blinks    hazard-rate process with refractory recovery + triggered blinks (phrase ends, cue breaths, long-note bow
            changes, large saccades); half blinks, double blinks, asymmetric shape, L/R offset
  breath    own tidal clock (~0.24 Hz, phase-locked so an inhale peaks at each cue), nostril flare from inspiratory
            flow, throat; before entries the humanize.js cue in-breath (lips pressed, then released / slightly parted)
  intensity audio RMS + flux + |bow velocity| -> brow tension, jaw clench, lip press (slow attack/release);
            vibrato on soft notes -> inner brow raise; nod impulses -> tiny squint / cheek raise
  idle      1/f drift on brows / mouth corners / lips, swallow in rests, lip press-and-roll in a long rest, one hint of a
            smile at a partner glance after a phrase end

Head-relative output: eye angles are relative to the head; the body's head turns (reproduced from humanize.js for the
first loop with the same seed) are exported as tracks head_yaw_deg / head_pitch_deg, and the world target id per frame as
track gaze_target (0 fingerboard, 1 score, 2 desk partner, 3-4 other partners, 5 viewer); "gaze_targets" in the JSON
gives each id's player name and world position (coach metres) for an optional true look-at in Unreal.
"""
import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[3]

# ======================================================================================================================
# SIGN / AXIS ASSUMPTIONS - not verifiable without Unreal. Flip after a test render (each is +1 or -1).
# ======================================================================================================================
SIGN = {
    "eye_x_left": +1,        # CTRL_C_eye.x > 0 turns both eyes to the CHARACTER's left (screen right on the face board)
    "eye_y_up": +1,          # CTRL_C_eye.y > 0 looks up
    "blink_close": +1,       # CTRL_*_eye_blink > 0 closes the lids, < 0 widens
    "eyelidU_raise": +1,     # CTRL_*_eye_eyelidU > 0 raises the upper lid (only used if PARAMS lid_eyelidU_gain != 0)
    "jaw_y_open": +1,        # CTRL_C_jaw.y > 0 opens the jaw (limits 0..1, so this should stay +1)
    "nose_x_dilate_L": +1,   # CTRL_L_nose.x > 0 dilates (flares) the left nostril, < 0 compresses
    "nose_x_dilate_R": +1,   # CTRL_R_nose.x > 0 dilates the right nostril (MetaHuman mirrors the R board controls)
    "throat_inhale": +1,     # CTRL_neck_throatExhaleInhale > 0 = inhale, < 0 = exhale
    "lips_roll_in": +1,      # CTRL_*_mouth_lipsRollU/D > 0 rolls the lips in (over the teeth)
    "mouth_x_left": +1,      # CTRL_C_mouth.x > 0 shifts the mouth to the character's left (idle drift only, tiny)
    "head_yaw_left": +1,     # humanize.js convention used for the head model: yaw > 0 turns the head to its left
}

# ======================================================================================================================
# PARAMS - every amplitude / rate. Control amplitudes are in control units (most 0..1); angles in degrees; times in s.
# ======================================================================================================================
PARAMS = {
    "amount": 1.0,                     # global scale of every expressive delta (blink closure itself is not scaled)
    # --- eyes ---------------------------------------------------------------------------------------------------------
    "eye_full_yaw_deg": 30.0,          # CTRL_C_eye.x = 1 corresponds to this eye-in-head yaw
    "eye_full_pitch_deg": 25.0,        # CTRL_C_eye.y = 1 corresponds to this pitch
    "eye_soft_knee": 0.72,             # normalised eye value where the soft limit starts ...
    "eye_soft_max": 0.92,              # ... and the value it saturates towards (nothing ever sits at +-1)
    "eye_glance_max_deg": 18.0,        # at the head's peak turn the eyes add at most this much towards a glance target
    "pre_glance_s": [0.6, 1.0],
    "glance_merge_s": 0.5,             # glances closer than this are one look (the eyes stay with the partner)        # this long before a glance the eyes move to the fingerboard / score spot nearest it
    "eye_lead_s": [0.10, 0.20],        # eyes start a glance this much before the head visibly moves
    "vor_gain": 1.0,                   # eye counter-rotation against the body's head yaw (1 = gaze held in world)
    "vor_gain_pitch": 0.8,             # ... and head pitch (nods, cue lift)
    "fix_median_s": 1.15,              # median free fixation (lognormal) while playing
    "fix_sigma": 0.5,                  # lognormal sigma
    "fix_range_s": [0.4, 3.0],
    "fix_demand_stretch": 0.6,         # demanding passages lengthen fixations by up to this fraction
    "fix_rest_stretch": 0.35,          # rests lengthen fixations
    "saccade_snap_s": 0.22,            # a free saccade within this of a bow change moves onto it
    "free_partner_max_yaw_deg": 35.0,  # partners farther round than this are only looked at with the body's head turns
    "micro_interval_s": [0.5, 1.4],    # micro-saccades during fixations
    "micro_amp_deg": [0.1, 0.5],
    "drift_deg": 0.15,                 # ocular drift (OU process std)
    "refix_jitter_deg": {"fingerboard": [4.0, 3.0], "score": [6.0, 2.5]},   # new spot on the same target (yaw, pitch)
    # --- lids ---------------------------------------------------------------------------------------------------------
    "lid_follow_down": 0.22,           # added blink (upper lid lowering) at full downward gaze (rig has its own follow too)
    "lid_follow_exp": 1.5,             # curve of the lid follow (>1: little for small downward gaze)
    "lid_follow_up": 0.06,             # widening (negative blink) at full upward gaze
    "lid_alert": 0.06,                 # widening at glances / cue breaths
    "lid_drift": 0.025,
    "lid_eyelidU_gain": 0.0,           # optional: also drive CTRL_*_eye_eyelidU with the lid follow (0 = off)
    "lower_lid_press": 0.10,           # lidPress at full blink
    "lower_lid_squint": 0.05,          # squintInner at full blink
    # --- blinks -------------------------------------------------------------------------------------------------------
    "blink_rate_per_min": 4.0,         # spontaneous hazard while playing (before modulation)
    "blink_rest_gain": 0.6,            # + this fraction in rests
    "blink_demand_cut": 0.45,          # - this fraction at full demand
    "blink_refractory_s": 0.30,        # never closer (except double blinks)
    "blink_recover_s": 2.2,            # spontaneous hazard recovers over this after any blink
    "blink_max_gap_s": 7.5,            # a blink is forced if none for this long
    "blink_urge_after_s": 3.0,         # beyond this the spontaneous hazard grows quadratically
    "blink_trigger_quiet_s": 1.0,      # triggers within this of the last blink fire with 30% of their probability
    "blink_save_s": 1.2,               # spontaneous hazard x0.25 this long before a phrase-end / cue blink
    "blink_p_exit": 0.92,              # phrase end
    "blink_p_cue": 0.75,               # right after the cue breath (into the entry)
    "blink_p_long_note": 0.45,         # bow change after a note longer than blink_long_note_s
    "blink_long_note_s": 1.2,
    "blink_p_saccade_big": 0.2,        # saccade >= 20 deg
    "blink_p_saccade_mid": 0.08,       # saccade 12..20 deg
    "blink_half_p": 0.10,
    "blink_half_amp": [0.40, 0.65],
    "blink_double_p": 0.07,
    "blink_double_gap_s": [0.22, 0.29],
    "blink_close_s": [0.07, 0.10],
    "blink_hold_s": [0.03, 0.05],
    "blink_open_s": [0.15, 0.25],
    "blink_lr_offset_frames": 1.0,     # one eye leads by up to this
    # --- breath -------------------------------------------------------------------------------------------------------
    "breath_hz": [0.21, 0.29],         # own tidal clock (base drawn from this range, 1/f wander)
    "breath_inhale_frac": 0.4,
    "nose_tidal": 0.035,               # nostril dilate at peak tidal inspiratory flow
    "nose_cue": 0.28,                  # nostril dilate at peak cue in-breath flow
    "throat_tidal": 0.05,
    "throat_cue": 0.28,
    "throat_settle": 0.16,             # exhale after a phrase end (the body's settle)
    "cue_press": 0.14,                 # lips pressed before the cue in-breath
    "cue_part_p": 0.4,                 # probability that the cue breath slightly parts the lips (else nose only)
    "cue_jaw_part": 0.035,             # jaw.y for that lip part
    "settle_jaw_part": 0.022,
    "cue_brow_raise": 0.10,            # inner/outer brow lift with the cue in-breath
    # --- intensity ----------------------------------------------------------------------------------------------------
    "int_w_rms": 0.55, "int_w_vel": 0.30, "int_w_flux": 0.15,
    "int_attack_s": 0.20, "int_release_s": 0.60,
    "brow_down_base": 0.04, "brow_down_effort": 0.20, "brow_lateral_effort": 0.12,
    "brow_raiseIn_expr": 0.16, "brow_glance_flash": 0.07,
    "jaw_clench_effort": 0.14, "lip_press_effort": 0.10, "lip_tighten_effort": 0.05, "mouth_stretch_effort": 0.03,
    "corner_depress_effort": 0.03,
    "nod_squint": 0.12, "nod_cheek": 0.06, "nod_brow": 0.04, "nod_threshold": 0.6,   # only nods above this (of 1.5) count
    "nod_attack_s": 0.12, "nod_release_s": 0.60,
    "expr_attack_s": 0.45, "expr_release_s": 0.90,
    # --- idle ---------------------------------------------------------------------------------------------------------
    "drift_brow": 0.025, "drift_mouth": 0.025, "drift_lips": 0.04,
    "jaw_rest": 0.012, "lips_together_rest": 0.12, "corner_depress_rest": 0.04, "corner_pull_rest": 0.02,
    "asym": 0.12,                      # fixed L/R gain asymmetry (+- fraction)
    "swallow_amp": 0.6, "swallow_s": 0.75, "swallow_max": 2, "swallow_min_rest_s": 2.0,
    "lip_moist_amp": 0.28, "lip_moist_s": 0.9, "lip_moist_max": 1, "lip_moist_min_rest_s": 5.0,
    "smile_amp": 0.13, "smile_s": 1.6,
    "idle_event_spacing_s": 3.0,       # swallow / lip press / smile at least this far apart
    # --- gaze targets, head-relative nominal angles (yaw + = character's left, pitch + = up), per instrument -----------
    "targets": {
        "cello":  {"fingerboard": [16.0, -12.0], "score": [-6.0, -14.0]},     # left hand down-left, music down ahead
        "violin": {"fingerboard": [18.0, 3.0],  "score": [-6.0, -12.0]},      # left hand up-left along the neck
        "viola":  {"fingerboard": [18.0, 2.0],  "score": [-6.0, -12.0]},
    },
    "target_dist_m": {"fingerboard": 0.55, "score": 0.9},   # for the exported world positions only
    # partners / viewer: computed from the scene (seats, heading, camera); override per name here ([yaw, pitch])
    "target_override": {},
    # rest heading of each player in the coach: root faces +x, plus the mocap heading (solve diag yaw_deg, + = left)
    "heading_deg": {"cellist": 12.5, "violin_left": 18.2, "viola_right": -1.25, "violin_right": 2.05},
    "chin_head_turn_deg": 12.0,        # violin / viola: the head is turned this much left onto the chin rest
    "eye_height_m": 1.12,
    # --- body model (humanize.js defaults) ----------------------------------------------------------------------------
    "humanize_viewer": 0.35,           # HUMANIZE_DEFAULTS.viewer
    "humanize_glance": 1.0, "humanize_cue": 1.0,
}

GAZE_IDS = {"fingerboard": 0, "score": 1, "partner": 2, "other1": 3, "other2": 4, "viewer": 5}
CONTROLS_JSON = "T:/unreal/metahuman/face/controls.json"
AUDIO = "T:/unreal/src/audio/quartet.wav"


# ---------------------------------------------------------------------------------------------------------- utilities
def sstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def bump(t, c, rise, fall):
    """humanize.js bump: smoothstep up over [c-rise, c], down over [c, c+fall]; t, c, rise, fall in the same unit."""
    t = np.asarray(t, float)
    return np.where(t < c, sstep((t - (c - rise)) / rise), 1 - sstep((t - c) / fall))


def minjerk(x):
    x = np.clip(x, 0.0, 1.0)
    return x ** 3 * (10 - 15 * x + 6 * x * x)


def follower(x, dt, ta, tr):
    """one-pole envelope with separate attack / release time constants"""
    y = np.zeros_like(x)
    ka, kr = 1 - math.exp(-dt / ta), 1 - math.exp(-dt / tr)
    v = x[0]
    for i, xi in enumerate(x):
        v += (xi - v) * (ka if xi > v else kr)
        y[i] = v
    return y


def make_noise(rng, lo, hi, n=5, slope=1.0):
    """unit-variance 1/f noise between lo and hi Hz (log-spaced sines, random phases) - as makeNoise in humanize.js"""
    f = lo * (hi / lo) ** ((np.arange(n) + rng.random(n)) / n)
    a = 1 / f ** (slope / 2)
    p = rng.random(n) * 2 * np.pi
    k = 1 / math.sqrt(float(np.sum(a * a * 0.5)))
    return lambda t: k * np.sum(a[:, None] * np.sin(2 * np.pi * f[:, None] * np.asarray(t)[None, :] + p[:, None]), axis=0)


def soft_limit(x, knee, top):
    ax = np.abs(x)
    over = ax > knee
    y = ax.copy()
    y[over] = knee + (top - knee) * np.tanh((ax[over] - knee) / (top - knee))
    return np.sign(x) * y


# ---------------------------------------------------------------------- humanize.js random choices (mulberry32 hash)
M32 = 0xFFFFFFFF


def _mulberry_first(seed):
    a = (seed + 0x6D2B79F5) & M32
    a = (a + 0x6D2B79F5) & M32
    t = ((a ^ (a >> 15)) * (1 | a)) & M32
    t = ((t + (((t ^ (t >> 7)) * (61 | t)) & M32)) & M32) ^ t
    return ((t ^ (t >> 14)) & M32) / 4294967296.0


def js_hash(a, b, c):
    return _mulberry_first(((a * 73856093) ^ (b * 19349663) ^ (c * 83492791)) & M32)


# ---------------------------------------------------------------------------------------------------------- inputs
def load_inputs(args):
    drivers = json.load(open(REPO / "public/train/quartet3d/drivers.json"))
    quartet = json.load(open(REPO / "public/train/quartet3d/quartet.json"))
    dtc = json.load(open(REPO / "tools/unreal/dt_config.json"))
    spec = {c["name"]: c for c in json.load(open(args.controls))}
    return drivers, quartet, dtc, spec


def audio_features(path, fps, N):
    """per-frame RMS (dB, normalised p5..p98) and positive spectral flux (normalised) of the mix"""
    from scipy.io import wavfile
    sr, x = wavfile.read(path)
    x = x.astype(np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    x /= max(np.abs(x).max(), 1.0)
    T = N / fps
    hop = 512
    win = 2048
    nfr = (len(x) - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(nfr)[:, None]
    w = np.hanning(win)
    seg = x[idx] * w
    rms = np.sqrt(np.mean(seg ** 2, axis=1) / np.mean(w ** 2))
    S = np.abs(np.fft.rfft(seg, axis=1))
    S = np.log1p(100 * S)
    flux = np.concatenate([[0], np.maximum(S[1:] - S[:-1], 0).sum(axis=1)])
    tc = (np.arange(nfr) * hop + win / 2) / sr
    tf = np.arange(N) / fps
    db = 20 * np.log10(rms + 1e-6)
    db_f = np.interp(tf, tc, db)
    lo, hi = np.percentile(db_f, 5), np.percentile(db_f, 98)
    rms_n = np.clip((db_f - lo) / max(hi - lo, 1e-6), 0, 1)
    fl = np.interp(tf, tc, flux)
    fl = (fl - np.percentile(fl, 20)) / max(np.percentile(fl, 98) - np.percentile(fl, 20), 1e-9)
    return rms_n, np.clip(fl, 0, 1.5), len(x) / sr


# ---------------------------------------------------------------------------------------------------------- scene
def player_frame(name, quartet, P, chin):
    """head position and rest heading (forward / left unit vectors, coach frame)"""
    sx, sz = quartet["players"][name]["seat"]
    hd = math.radians(P["heading_deg"].get(name, 0.0) + (P["chin_head_turn_deg"] if chin else 0.0))
    fwd = np.array([math.cos(hd), 0.0, -math.sin(hd)])           # root faces +x; + heading turns to the left (-z)
    left = np.cross([0.0, 1.0, 0.0], fwd)
    head = np.array([sx, P["eye_height_m"], sz]) + 0.06 * fwd
    return head, fwd, left


def angles_to(head, fwd, left, p):
    d = np.asarray(p, float) - head
    yaw = math.degrees(math.atan2(d @ left, d @ fwd))
    pitch = math.degrees(math.atan2(d[1], math.hypot(d @ left, d @ fwd)))
    return yaw, pitch


def build_targets(name, drivers, quartet, cam, P):
    d = drivers["players"][name]
    inst = quartet["players"][name]["instrument"]
    chin = bool(d.get("chin"))
    head, fwd, left = player_frame(name, quartet, P, chin)
    nom = P["targets"][inst]
    tg = {}
    for k in ("fingerboard", "score"):
        yaw, pitch = nom[k]
        r = P["target_dist_m"][k]
        cy, sy, cp, sp = math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
        pos = head + r * (cp * cy * fwd + cp * sy * left + sp * np.array([0, 1, 0]))
        tg[GAZE_IDS[k]] = dict(name=k, yaw=yaw, pitch=pitch, pos=pos.tolist())
    order = [d["partner"]] + [n for n in drivers["players"] if n not in (name, d["partner"])]
    for i, other in enumerate(order):
        ochin = bool(drivers["players"][other].get("chin"))
        oh, _, _ = player_frame(other, quartet, P, ochin)
        yaw, pitch = P["target_override"].get(other, angles_to(head, fwd, left, oh))
        tg[2 + i] = dict(name=other, yaw=yaw, pitch=pitch, pos=oh.tolist())
    yaw, pitch = P["target_override"].get("viewer", angles_to(head, fwd, left, cam))
    tg[5] = dict(name="viewer", yaw=yaw, pitch=pitch, pos=list(map(float, cam)))
    return tg, head, fwd, left


# ---------------------------------------------------------------------------------------------------------- body layer
def baked_choices(d, partner, N, fps):
    """The random draws of tools/train3d/perf_humanise.py build() for this player, in its exact order
    (rng = default_rng(1000 + seed)): breath rate / noise / phase / depth, then entry glance weights, exit glance
    coin flips, partner-entry glance coin flips. Returns the baked chest breath too (the body's real breath clock)."""
    rng = np.random.default_rng(1000 + int(d["seed"]))

    def noise(lo, hi, slope=1.0):
        n = max(N, 16); fr = np.fft.rfftfreq(n, 1 / fps)
        a = np.zeros(len(fr)); m = (fr >= lo) & (fr <= hi)
        a[m] = 1.0 / np.maximum(fr[m], 1e-3) ** (slope / 2)
        x = np.fft.irfft(a * np.exp(1j * rng.uniform(0, 2 * np.pi, len(fr))), n)[:N]
        return x / max(x.std(), 1e-9)
    rate = rng.uniform(0.24, 0.30) * (1 + 0.08 * noise(0.02, 0.15))
    ph = 2 * np.pi * np.cumsum(rate) / fps + rng.uniform(0, 6.28)
    x = (ph / (2 * np.pi)) % 1.0
    br = np.where(x < 0.4, np.sin(0.5 * np.pi * x / 0.4) ** 2, np.cos(0.5 * np.pi * (x - 0.4) / 0.6) ** 2) - 0.45
    depth = 1 + 0.25 * noise(0.02, 0.2)
    entry_w = [rng.uniform(0.7, 1.0) for _ in d["entries"]]
    exit_gl = [rng.random() < 0.6 for _ in d["exits"]]
    partner_gl = [rng.random() < 0.5 for _ in (partner["entries"] if partner else [])]
    return dict(breath=br * depth, rate=float(np.mean(rate)), entry_w=entry_w, exit_gl=exit_gl, partner_gl=partner_gl)


def humanize_timeline(drivers, name, seed, fps, N, head, cam, P, body="baked"):
    """the cue / glance / settle timing and the head turn of the body layer, per frame.
    body="baked": the clip <player>_human baked by tools/train3d/perf_humanise.py (what Unreal plays): same windows,
                  its own random choices (reproduced exactly), no viewer glances, known breath clock.
    body="live":  src/train/humanize.js, first loop with the same --seed (random choices via its mulberry32 hash)."""
    d = drivers["players"][name]
    HP = drivers["params"]
    f = np.arange(N, dtype=float)
    chin, cello, side = bool(d.get("chin")), bool(d.get("cello")), float(d["side"])
    viewer = P["humanize_viewer"]
    partner = drivers["players"].get(d["partner"])
    if body == "baked":
        bk = baked_choices(d, partner, N, fps)
        ent_w = dict(zip(d["entries"], bk["entry_w"]))
        ex_gl = dict(zip(d["exits"], bk["exit_gl"]))
        pa_gl = dict(zip(partner["entries"], bk["partner_gl"])) if partner else {}
        viewer = 0.0

        def ev(e, k):
            if k == 1:
                return (ent_w[e] - 0.7) / 0.3
            if k == 2:
                return 0.0 if ex_gl[e] else 0.7          # 0.7: no partner glance and (viewer = 0) no viewer glance
            return 0.0 if pa_gl[e] else 0.9
    else:
        bk = None
        ev = lambda e, k: js_hash(int(d["seed"]) * 31 + k, 0 + int(round(seed)) * 7, int(e))
    cue = np.zeros(N); cue_own = np.zeros(N); cue_head = np.zeros(N); gl = np.zeros(N); gl_view = np.zeros(N); settle = np.zeros(N)
    episodes = []          # forced gaze episodes: dict(c, rise, fall, target, weight, kind, frame)
    for e in d["entries"]:
        c = e - 0.22 * fps
        b = bump(f, c, 0.55 * fps, 0.45 * fps)
        b[np.abs(f - e) > 3 * fps] = 0
        cue += b; cue_own += b
        ch = bump(f, c, 0.5 * fps, 0.22 * fps) - 0.8 * bump(f, e + 0.06 * fps, 0.2 * fps, 0.45 * fps)
        ch[np.abs(f - e) > 3 * fps] = 0
        cue_head += ch
        w = 0.7 + 0.3 * ev(e, 1)
        g = bump(f, e - 0.55 * fps, 0.4 * fps, 0.4 * fps) * w
        g[np.abs(f - e) > 3 * fps] = 0
        gl += g
        episodes.append(dict(c=e - 0.55 * fps, rise=0.4 * fps, fall=0.4 * fps, target=GAZE_IDS["partner"], weight=w, kind="entry", frame=int(e)))
    for e in d["exits"]:
        b = 0.5 * bump(f, e + 0.5 * fps, 0.45 * fps, 0.6 * fps)
        b[np.abs(f - e) > 4 * fps] = 0
        r = ev(e, 2)
        if r < 0.6 * (1 - 0.5 * viewer):
            gl += b
            episodes.append(dict(c=e + 0.5 * fps, rise=0.45 * fps, fall=0.6 * fps, target=GAZE_IDS["partner"], weight=0.5, kind="exit", frame=int(e)))
        elif r > 1 - 0.45 * viewer:
            gl_view += 2 * b
            episodes.append(dict(c=e + 0.5 * fps, rise=0.45 * fps, fall=0.6 * fps, target=GAZE_IDS["viewer"], weight=1.0, kind="exit_viewer", frame=int(e)))
        s = bump(f, e + 0.9 * fps, 0.8 * fps, 2.5 * fps)
        s[(f <= e) | (f - e >= 4 * fps)] = 0
        settle += s
    if partner:
        for e in partner["entries"]:
            if d["play"][min(max(int(e), 0), N - 1)] > (0.0 if body == "baked" else 0.05):
                c = e - 0.22 * fps
                b = 0.35 * bump(f, c, 0.55 * fps, 0.45 * fps)
                ch = 0.35 * (bump(f, c, 0.5 * fps, 0.22 * fps) - 0.8 * bump(f, e + 0.06 * fps, 0.2 * fps, 0.45 * fps))
                far = np.abs(f - e) > 3 * fps
                b[far] = 0; ch[far] = 0
                cue += b; cue_head += ch
            if ev(e, 3) < 0.5:
                g = 0.45 * bump(f, e - 0.35 * fps, 0.35 * fps, 0.45 * fps)
                g[np.abs(f - e) > 3 * fps] = 0
                gl += g
                episodes.append(dict(c=e - 0.35 * fps, rise=0.35 * fps, fall=0.45 * fps, target=GAZE_IDS["partner"], weight=0.45, kind="partner_entry", frame=int(e)))
    cue *= P["humanize_cue"]; cue_head *= P["humanize_cue"]
    glc = np.minimum(gl, 1.2) * P["humanize_glance"]
    gd = HP["glance_chin_deg"] if chin else HP["glance_deg"]
    # viewer turn: humanize computes it in the root frame (faces +x), clamped to +-38 yaw, +-12 pitch
    dvec = np.asarray(cam, float) - head
    vy = max(-38.0, min(38.0, math.degrees(math.atan2(-dvec[2], dvec[0]))))
    vp = max(-12.0, min(12.0, -math.degrees(math.atan2(dvec[1], math.hypot(dvec[0], dvec[2])))))
    wv = np.minimum(gl_view, 1) * P["humanize_glance"] * (0.3 if chin else 1.0)
    sway = np.asarray(d["sway"]); nod = np.asarray(d["nod"]); level = np.asarray(drivers["level"]); play = np.asarray(d["play"])
    sy = HP["sway_yaw_deg"] * sway * (0.7 if cello else 1.0)
    head_yaw = side * gd * glc * 1.12 + vy * 0.95 * wv + 0.65 * sy                       # + = left (head+neck+spine+hips)
    head_pitch_up = (HP["cue_head_deg"] * cue_head * (0.6 if chin else 1.0) + HP["cue_chest_deg"] * cue + 0.12 * gd * glc
                     - HP["nod_deg"] * nod * (0.6 if chin else 1.0) - 0.4 * HP["nod_deg"] * nod
                     - vp * 0.6 * wv - HP["lean_deg"] * level * play - settle)
    if bk is not None:              # the baked chest breath tips the head a little (spine -0.9 br, neck +0.225 br)
        head_pitch_up = head_pitch_up + (HP["breath_chest_deg"] - 0.25 * HP["breath_chest_deg"]) * bk["breath"]
    peak_yaw = {"glance": side * gd * 1.12, "viewer": vy * 0.95 * (0.3 if chin else 1.0)}
    return dict(cue=cue, cue_own=cue_own, cue_head=cue_head, gl=glc, gl_view=wv, settle=settle, head_yaw=head_yaw,
                head_pitch=head_pitch_up, episodes=sorted(episodes, key=lambda x: x["c"]), peak_yaw=peak_yaw,
                peak_pitch_glance=0.12 * gd, viewer_head=(vy, vp), baked=bk, body=body)


# ---------------------------------------------------------------------------------------------------------- music
def bow_changes(vel, on, fps):
    """frames of bow direction changes (sign flips of the velocity while on the string, with hysteresis)"""
    out, s = [], 0
    for i, v in enumerate(vel):
        if on[i] < 0.5:
            continue
        ns = 1 if v > 0.08 else (-1 if v < -0.08 else 0)
        if ns and s and ns != s:
            out.append(i)
        if ns:
            s = ns
    return np.array(out, int)


# ---------------------------------------------------------------------------------------------------------- gaze
def gen_fixations(T, fps, tl, tg, state, bc_t, rng, P):
    """list of fixations: dict(t0 saccade onset, tid, yaw, pitch (gaze in world, rel. to the rest head), forced)"""
    play_f, demand_f = state["play"], state["demand"]
    at = lambda arr, t: arr[min(max(int(round(t * fps)), 0), len(arr) - 1)]
    # forced windows from the body's glances
    forced = []
    for ep in tl["episodes"]:
        c, rise, fall = ep["c"] / fps, ep["rise"] / fps, ep["fall"] / fps
        lead = rng.uniform(*P["eye_lead_s"])
        t_on = c - rise + 0.05 - lead
        t_off = c + (0.08 if ep["kind"] == "entry" else 0.25 if ep["kind"].startswith("exit") else 0.12) - lead * 0.5
        if t_off < 0 or t_on > T:
            continue
        tid = ep["target"]
        tgt = tg[tid]
        if tid == GAZE_IDS["viewer"]:
            hy, hp = tl["peak_yaw"]["viewer"] * min(ep["weight"], 1), 0.0
        else:
            hy, hp = tl["peak_yaw"]["glance"] * ep["weight"], tl["peak_pitch_glance"] * ep["weight"]
        em = P["eye_glance_max_deg"]
        gy = hy + float(np.clip(tgt["yaw"] - hy, -em, em))
        gp = hp + float(np.clip(tgt["pitch"] - hp, -0.6 * em, 0.6 * em))
        # before and after a glance the eyes rest on whichever of fingerboard / score lies towards it (no 50 deg jumps)
        nxt = min((0, 1), key=lambda k: abs(tg[k]["yaw"] - gy))
        forced.append(dict(t_on=t_on, t_off=t_off, tid=tid, yaw=gy, pitch=gp, kind=ep["kind"], frame=ep["frame"], after=nxt))
    # merge overlapping windows (keep the first's target)
    forced.sort(key=lambda w: w["t_on"])
    merged = []
    for w in forced:
        if merged and w["t_on"] < merged[-1]["t_off"] + P["glance_merge_s"]:
            merged[-1]["t_off"] = max(merged[-1]["t_off"], w["t_off"])
            merged[-1]["after"] = w["after"]
            continue
        merged.append(dict(w, before=w["after"]))
    if merged and merged[0]["t_on"] < P["fix_range_s"][0]:
        merged[0]["t_on"] = -0.5           # a glance right at the start of the shot: already looking
    # reachable partners for free fixations
    free_partners = [k for k in (2, 3, 4) if abs(tg[k]["yaw"]) <= P["free_partner_max_yaw_deg"]]

    def spot(tid):
        base = tg[tid]
        jit = P["refix_jitter_deg"].get(base["name"], [1.0, 1.0])
        return base["yaw"] + rng.uniform(-1, 1) * jit[0], base["pitch"] + rng.uniform(-1, 1) * jit[1]

    def choose(cur, t):
        rest = at(play_f, t) < 0.3
        if rest:
            opts = {0: 0.2, 1: 0.6}
            for k in free_partners:
                opts[k] = 0.25 / len(free_partners)
        else:
            opts = {0: 0.5, 1: 0.5}
            if cur in (0, 1):
                opts[cur] *= 0.75              # refixation within the same target is a bit less likely than a switch
        ks = list(opts)
        p = np.array([opts[k] for k in ks]); p /= p.sum()
        return int(rng.choice(ks, p=p))

    fix = []
    t, cur = 0.0, 0
    y0, p0 = spot(0)
    fix.append(dict(t0=-1.0, tid=0, yaw=y0, pitch=p0, forced=False))
    wi = 0
    while t < T:
        if wi < len(merged) and t >= merged[wi]["t_on"] - 1e-6:
            w = merged[wi]
            fix.append(dict(t0=w["t_on"], tid=w["tid"], yaw=w["yaw"], pitch=w["pitch"], forced=True, kind=w["kind"]))
            cur = w["after"]
            yy, pp = spot(cur)
            fix.append(dict(t0=w["t_off"], tid=cur, yaw=yy, pitch=pp, forced=False, ret=True))
            t = w["t_off"]
            wi += 1
            continue
        dem = at(demand_f, t)
        rest = at(play_f, t) < 0.3
        med = P["fix_median_s"] * (1 + P["fix_demand_stretch"] * dem) * (1 + P["fix_rest_stretch"] * rest)
        dur = float(np.clip(med * math.exp(P["fix_sigma"] * rng.standard_normal()), *P["fix_range_s"]))
        tn = t + dur
        if len(bc_t):
            j = int(np.argmin(np.abs(bc_t - tn)))
            if abs(bc_t[j] - tn) < P["saccade_snap_s"] and bc_t[j] - t >= P["fix_range_s"][0]:
                tn = max(float(bc_t[j]) + rng.uniform(-0.04, 0.03), t + P["fix_range_s"][0])
        if wi < len(merged):
            nw = merged[wi]["t_on"]
            if tn > nw - P["pre_glance_s"][1] - P["fix_range_s"][0]:
                # approaching a forced glance: settle on the target nearest the glance direction, then hold until it
                pre = merged[wi]["before"]
                tp = max(t + P["fix_range_s"][0], nw - rng.uniform(*P["pre_glance_s"]))
                too_long = nw - max(fix[-1]["t0"], 0.0) > P["fix_range_s"][1]
                if (cur != pre or too_long) and tp < nw - P["fix_range_s"][0]:
                    cur = pre
                    yy, pp = spot(cur)
                    fix.append(dict(t0=tp, tid=cur, yaw=yy, pitch=pp, forced=False))
                t = nw
                continue
        if tn >= T - P["fix_range_s"][0]:
            break
        cur = choose(cur, tn)
        yy, pp = spot(cur)
        fix.append(dict(t0=tn, tid=cur, yaw=yy, pitch=pp, forced=False))
        t = tn
    return fix


def render_gaze(fix, N, fps, rng, P):
    """gaze in world (rel. to the rest head) per frame: fixations + main-sequence saccades + micro-saccades + drift"""
    tf = np.arange(N) / fps
    yaw = np.zeros(N); pitch = np.zeros(N); tid = np.zeros(N, int)
    sacc = []
    prev = (fix[0]["yaw"], fix[0]["pitch"])
    for k, fx in enumerate(fix):
        t0 = fx["t0"]
        t1 = fix[k + 1]["t0"] if k + 1 < len(fix) else 1e9
        m = (tf >= t0) & (tf < t1)
        amp = math.hypot(fx["yaw"] - prev[0], fx["pitch"] - prev[1])
        D = float(np.clip(0.021 + 0.0022 * amp, 0.03, 0.08))       # main sequence
        s = minjerk((tf[m] - t0) / D) if k else np.ones(m.sum())
        yaw[m] = prev[0] + (fx["yaw"] - prev[0]) * s
        pitch[m] = prev[1] + (fx["pitch"] - prev[1]) * s
        tid[m] = fx["tid"]
        if k and t0 >= 0:
            sacc.append(dict(t=t0, amp=amp, dur=D, tid=fx["tid"], forced=fx.get("forced", False), kind=fx.get("kind", "free")))
        prev = (fx["yaw"], fx["pitch"])
    # micro-saccades: small steps, reset at each real saccade
    micro_y = np.zeros(N); micro_p = np.zeros(N)
    starts = sorted([s["t"] for s in sacc] + [0.0])
    my = mp = 0.0
    t = rng.uniform(*P["micro_interval_s"])
    events = []
    while t < N / fps:
        events.append((t, rng.uniform(*P["micro_amp_deg"]), rng.uniform(0, 2 * np.pi)))
        t += rng.uniform(*P["micro_interval_s"])
    si = 0
    level_y = np.zeros(N); level_p = np.zeros(N)
    for (t, a, ang) in events:
        while si < len(starts) and starts[si] <= t:
            si += 1
        # re-centre towards the fixation (micro-saccades are corrective): pull back by half
        ny, np_ = my * 0.5 + a * math.cos(ang), mp * 0.5 + a * math.sin(ang)
        m = tf >= t
        s = minjerk((tf[m] - t) / 0.02)
        level_y[m] += (ny - my) * s
        level_p[m] += (np_ - mp) * s
        my, mp = ny, np_
    # drift: OU process
    dt = 1 / fps
    th = 1 / 0.6
    dy = np.zeros(N); dp = np.zeros(N)
    sig = P["drift_deg"] * math.sqrt(2 * th)
    for i in range(1, N):
        dy[i] = dy[i - 1] - th * dy[i - 1] * dt + sig * math.sqrt(dt) * rng.standard_normal()
        dp[i] = dp[i - 1] - th * dp[i - 1] * dt + sig * math.sqrt(dt) * rng.standard_normal()
    return yaw + level_y + dy, pitch + level_p + dp, tid, sacc


# ---------------------------------------------------------------------------------------------------------- blinks
def gen_blinks(N, fps, state, sacc, tl, d, bc_t, note_len, rng, P):
    T = N / fps
    dt = 1 / fps
    cands = []                                   # (time, prob, reason)
    for e in d["exits"]:
        cands.append((e / fps + rng.uniform(0.15, 0.5), P["blink_p_exit"], "phrase_end"))
    for e in d["entries"]:
        c = (e - 0.22 * fps) / fps
        cands.append((c + rng.uniform(0.05, 0.2), P["blink_p_cue"], "cue"))
    for t, L in zip(bc_t, note_len):
        if L > P["blink_long_note_s"]:
            cands.append((t + rng.uniform(0.0, 0.08), P["blink_p_long_note"], "long_note_bow_change"))
    for s in sacc:
        p = P["blink_p_saccade_big"] if s["amp"] >= 20 else P["blink_p_saccade_mid"] if s["amp"] >= 12 else 0.0
        if p:
            cands.append((s["t"] - rng.uniform(0.0, 0.03), p, "saccade"))
    cands = sorted([c for c in cands if 0 <= c[0] < T - 0.3])
    rate = P["blink_rate_per_min"] / 60 * (1 + P["blink_rest_gain"] * state["rest"]) * (1 - P["blink_demand_cut"] * state["demand"])
    # the blink is "saved" for a phrase end / cue: little spontaneous hazard just before a likely trigger
    tfr = np.arange(N) * dt
    for tc, p, why in cands:
        if why in ("phrase_end", "cue"):
            rate[(tfr > tc - P["blink_save_s"]) & (tfr < tc)] *= 0.25
    blinks = []
    last = -rng.uniform(0.5, 4.0)               # the shot starts somewhere in a blink cycle
    ci = 0
    for i in range(N):
        t = i * dt
        fired = None
        while ci < len(cands) and cands[ci][0] < t + dt:
            tc, p, why = cands[ci]
            ci += 1
            gap = tc - last
            if gap < P["blink_refractory_s"]:
                continue
            if gap < P["blink_trigger_quiet_s"]:
                p *= 0.3                          # just blinked: triggers rarely re-fire (no bursts)
            if rng.random() < p:
                fired = (tc, why)
        if fired is None:
            gap = t - last
            rec = float(np.clip((gap - P["blink_refractory_s"]) / P["blink_recover_s"], 0, 1)) ** 1.5
            rec *= 1 + max(0.0, gap - P["blink_urge_after_s"]) ** 2 * 1.5    # the urge grows in a long blink-free stretch
            if gap > P["blink_max_gap_s"] or rng.random() < rate[i] * dt * rec:
                fired = (t + rng.uniform(0, dt), "forced_gap" if gap > P["blink_max_gap_s"] else "spontaneous")
        if fired:
            tb, why = fired
            half = rng.random() < P["blink_half_p"]
            amp = rng.uniform(*P["blink_half_amp"]) if half else 1.0
            blinks.append(dict(t=tb, amp=amp, half=half, why=why, double=False))
            last = tb
            if not half and rng.random() < P["blink_double_p"]:
                t2 = tb + rng.uniform(*P["blink_double_gap_s"])
                if t2 < T - 0.3:
                    blinks.append(dict(t=t2, amp=1.0, half=False, why="double", double=True))
                    last = t2
    return blinks


def blink_curves(blinks, N, fps, rng, P):
    tf = np.arange(N) / fps
    L = np.zeros(N); R = np.zeros(N)
    for b in blinks:
        c = rng.uniform(*P["blink_close_s"]); h = rng.uniform(*P["blink_hold_s"]) if not b["half"] else 0.01
        o = rng.uniform(*P["blink_open_s"]) * (0.8 if b["half"] else 1.0)
        # place the hold over a frame centre so a full blink really closes on a rendered frame
        k = round((b["t"] + c + h / 2) * fps)
        t0 = k / fps - c - h / 2
        b["t"] = t0
        off = rng.uniform(0, P["blink_lr_offset_frames"]) / fps * (1 if rng.random() < 0.5 else -1)
        for arr, s in ((L, max(off, 0)), (R, max(-off, 0))):
            tau = tf - t0 - s
            v = np.zeros(N)
            m1 = (tau >= 0) & (tau < c)
            v[m1] = 0.5 - 0.5 * np.cos(np.pi * tau[m1] / c)
            m2 = (tau >= c) & (tau < c + h)
            v[m2] = 1.0
            m3 = (tau >= c + h) & (tau < c + h + o)
            x = (tau[m3] - c - h) / o
            v[m3] = 0.5 + 0.5 * np.cos(np.pi * x ** 0.75)
            np.maximum(arr, v * b["amp"] * (0.97 + 0.03 * rng.random()), out=arr)
    return L, R


# ---------------------------------------------------------------------------------------------------------- breath
def breath_clock(N, fps, anchors_s, rng, P):
    """tidal volume 0..1 and its phase; phase-locked so an inhale peak falls on each anchor (cue)"""
    T = N / fps
    base = rng.uniform(*P["breath_hz"])
    wander = make_noise(rng, 0.02, 0.15, 3)
    tf = np.arange(N) / fps
    xi = P["breath_inhale_frac"]
    # free-running phase (cycles)
    ph_free = np.cumsum(base * (1 + 0.08 * wander(tf)) / fps)
    ph = ph_free.copy()
    a = sorted([t for t in anchors_s if 0 < t < T])
    if a:
        # anchors at phase xi + integer; whole cycles between consecutive anchors at a rate near base
        knots_t, knots_p = [], []
        p_a = math.floor(np.interp(a[0], tf, ph_free)) + xi
        knots_t.append(a[0]); knots_p.append(p_a)
        for t0, t1 in zip(a[:-1], a[1:]):
            n = max(1, round((t1 - t0) * base))
            p_a += n
            knots_t.append(t1); knots_p.append(p_a)
        ph = np.interp(tf, knots_t, knots_p)
        pre = tf < a[0]
        ph[pre] = knots_p[0] - (a[0] - tf[pre]) * base
        post = tf > a[-1]
        ph[post] = knots_p[-1] + np.cumsum(base * (1 + 0.08 * wander(tf[post])) / fps)
    x = np.mod(ph, 1.0)
    vol = np.where(x < xi, np.sin(0.5 * np.pi * x / xi) ** 2, np.cos(0.5 * np.pi * (x - xi) / (1 - xi)) ** 2)
    depth = 1 + 0.2 * make_noise(rng, 0.02, 0.2, 3)(tf)
    return vol * depth, base


# ---------------------------------------------------------------------------------------------------------- main build
def build(args):
    P = json.loads(json.dumps(PARAMS))
    P["amount"] = args.amount
    drivers, quartet, dtc, spec = load_inputs(args)
    name = args.player
    if name not in drivers["players"]:
        sys.exit(f"unknown player {name}; have {list(drivers['players'])}")
    d = drivers["players"][name]
    fps, N = float(drivers["fps"]), int(drivers["frames"])
    dt = 1 / fps
    T = N / fps
    tf = np.arange(N) / fps
    seed = int(args.seed)
    pidx = list(drivers["players"]).index(name)
    rng = np.random.default_rng([seed, 7349, pidx])
    sub = lambda k: np.random.default_rng([seed, 7349, pidx, k])         # independent streams per layer
    cam = dtc["cameras"][args.camera]["pos"]
    tg, head, fwd, left = build_targets(name, drivers, quartet, cam, P)
    tl = humanize_timeline(drivers, name, seed, fps, N, head, cam, P, body=args.body)
    A = P["amount"]

    # ---- music state
    on = np.asarray(d["on"]); play = np.asarray(d["play"]); rest = np.asarray(d["rest"]); vel = np.asarray(d["vel"])
    nod = np.asarray(d["nod"]); vib = np.asarray(d["vib"]); low = np.asarray(d["low"]); level = np.asarray(drivers["level"])
    if os.path.exists(args.audio):
        rms_n, flux_n, audio_len = audio_features(args.audio, fps, N)
        # alignment check against the solver's loudness track
        lv = (level - level.mean()) / (level.std() + 1e-9); rv = (rms_n - rms_n.mean()) / (rms_n.std() + 1e-9)
        lags = range(-30, 31)
        cc = [float(np.mean(lv[max(0, -l):N - max(0, l)] * rv[max(0, l):N - max(0, -l)])) for l in lags]
        audio_lag = list(lags)[int(np.argmax(cc))]
        print(f"audio: {audio_len:.2f} s; RMS vs drivers.level correlation {max(cc):.2f} at lag {audio_lag} frames")
    else:
        print("audio not found, intensity from drivers only")
        rms_n = np.clip(level / max(level.max(), 1e-6), 0, 1); flux_n = np.zeros(N); audio_lag = None
    bc = bow_changes(vel, on, fps)
    bc_t = bc / fps
    note_len = np.diff(np.concatenate([[bc_t[0] - 1.0] if len(bc_t) else [], bc_t])) if len(bc_t) else np.array([])
    velm = np.clip(np.abs(vel) / 1.5, 0, 1) * on
    raw_int = P["int_w_rms"] * rms_n + P["int_w_vel"] * velm + P["int_w_flux"] * np.clip(flux_n, 0, 1)
    intensity = follower(raw_int, dt, P["int_attack_s"], P["int_release_s"])
    effort = intensity * follower(play, dt, 0.2, 0.6)
    bcr = np.zeros(N)
    if len(bc):
        bcr[bc] = 1.0
    k = int(2 * fps)
    bcrate = np.convolve(bcr, np.ones(k) / 2.0, mode="same")                    # bow changes per second
    demand = np.clip(0.55 * intensity + 0.45 * np.clip(bcrate / 3.0, 0, 1), 0, 1) * play
    demand = follower(demand, dt, 0.5, 1.0)
    vibm = follower(np.abs(vib) * on, dt, 0.2, 0.5)
    expr = follower(np.clip(vibm / max(np.percentile(vibm, 95), 1e-6), 0, 1) * np.clip(1 - 1.4 * rms_n, 0, 1) * on, dt, P["expr_attack_s"], P["expr_release_s"])
    nod_env = follower(np.clip((nod - P["nod_threshold"]) / (1.5 - P["nod_threshold"]), 0, 1), dt, P["nod_attack_s"], P["nod_release_s"])
    state = dict(play=play, rest=rest, demand=demand)

    # ---- gaze
    fix = gen_fixations(T, fps, tl, tg, state, bc_t, sub(1), P)
    gy, gp, gtid, sacc = render_gaze(fix, N, fps, sub(2), P)
    eye_yaw = gy - P["vor_gain"] * tl["head_yaw"]
    eye_pitch = gp - P["vor_gain_pitch"] * tl["head_pitch"]
    ex = soft_limit(eye_yaw / P["eye_full_yaw_deg"], P["eye_soft_knee"], P["eye_soft_max"])
    ey = soft_limit(eye_pitch / P["eye_full_pitch_deg"], P["eye_soft_knee"], P["eye_soft_max"])

    # ---- blinks + lids
    blinks = gen_blinks(N, fps, state, sacc, tl, d, bc_t, note_len, sub(3), P)
    bl, br = blink_curves(blinks, N, fps, sub(4), P)
    nz = sub(5)
    alert = np.clip(tl["gl"] + tl["gl_view"] + 0.6 * tl["cue_own"], 0, 1)
    lid = (P["lid_follow_down"] * np.clip(-ey / P["eye_soft_max"], 0, 1) ** P["lid_follow_exp"] - P["lid_follow_up"] * np.clip(ey, 0, 1)
           - P["lid_alert"] * alert + P["lid_drift"] * make_noise(nz, 0.05, 0.5)(tf)) * A
    asym = 1 + P["asym"] * (nz.random(8) * 2 - 1)
    blink_L = lid * asym[0] + (1 - lid * asym[0]) * bl
    blink_R = lid * asym[1] + (1 - lid * asym[1]) * br

    # ---- breath
    if tl["baked"] is not None:     # the body's own (baked) breath clock: the face breathes with the chest
        vol, breath_hz = tl["baked"]["breath"] + 0.45, tl["baked"]["rate"]
    else:                           # live body: its clock is random at run time -> own clock, phase-locked to the cues
        vol, breath_hz = breath_clock(N, fps, [(e - 0.22 * fps) / fps for e in d["entries"]], sub(6), P)
    flow = np.gradient(vol) * fps
    tidal_flow = np.clip(flow / max(np.percentile(np.abs(flow), 95), 1e-6), 0, 1.2)
    cflow = np.gradient(tl["cue"]) * fps
    cue_flow = np.clip(cflow / max(np.abs(cflow).max(), 1e-6), 0, 1)
    cue_flow = follower(cue_flow, dt, 0.06, 0.25)
    breath_track = np.clip(vol + 0.8 * tl["cue"], 0, None)
    breath_track = breath_track / max(breath_track.max(), 1e-6)
    # lips before each own entry: pressed (gather), then released / slightly parted with the in-breath
    rng_c = sub(7)
    press_prep = np.zeros(N); part = np.zeros(N)
    cue_events = []
    for e in d["entries"]:
        te = e / fps
        press_prep += bump(tf, te - 1.0, 0.35, 0.25)
        parted = rng_c.random() < P["cue_part_p"]
        if parted:
            part += P["cue_jaw_part"] * bump(tf, te - 0.4, 0.25, 0.3)
        cue_events.append(dict(frame=int(round(te * fps - 0.22 * fps)), type="cue_breath", entry=int(e), lips="part" if parted else "nose"))
    part += P["settle_jaw_part"] * tl["settle"] * 0.8
    throat = (P["throat_tidal"] * (vol - 0.45) + P["throat_cue"] * tl["cue"] - P["throat_settle"] * tl["settle"]) * A
    nose_dil = (P["nose_tidal"] * tidal_flow + P["nose_cue"] * cue_flow) * A

    # ---- idle drift
    drift = {k: make_noise(nz, 0.03, 0.6)(tf) for k in ("browL", "browR", "browC", "cornerL", "cornerR", "lipsU", "lipsD",
                                                        "depL", "depR", "jaw", "mouthx", "noseL", "noseR", "lat", "dimple")}
    # ---- events in rests: swallow, lip press / moisten
    rng_r = sub(8)
    restm = (rest > 0.5) & (play < 0.3)
    runs = []
    i = 0
    while i < N:
        if restm[i]:
            j = i
            while j < N and restm[j]:
                j += 1
            runs.append((i / fps, j / fps))
            i = j
        else:
            i += 1
    swallow = np.zeros(N); moist = np.zeros(N)
    events = []
    # keep idle events away from own entries (cue) and from the glances of the body layer
    entries_s = [e / fps for e in d["entries"]] + [ep["c"] / fps + 1.0 for ep in tl["episodes"]]
    def free_slot(a, b, dur, taken):
        for _ in range(20):
            t = rng_r.uniform(a, b - dur)
            if all(abs(t - x) > P["idle_event_spacing_s"] for x in taken) and all(not (es - 1.6 < t + dur and t < es + 0.3) for es in entries_s):
                return t
        return None
    # hint of a smile: once, at a partner glance after a phrase end
    # (the exit glance with the longest wait before the next own entry, so it never mixes with a cue breath)
    smile = np.zeros(N)
    taken = []
    cands = []
    for ep in tl["episodes"]:
        if ep["kind"] == "exit":
            nxt = [e for e in d["entries"] if e > ep["frame"]]
            cands.append(((nxt[0] if nxt else N + 10 * fps) - ep["frame"], ep))
    if cands:
        wait, ep = max(cands, key=lambda x: x[0])
        if wait > 3 * fps:
            c = ep["c"] / fps
            smile = bump(tf, c + 0.2, 0.5, P["smile_s"] - 0.5)
            events.append(dict(frame=int(round(c * fps)), type="smile_hint"))
            taken.append(c)

    long_runs = sorted([r for r in runs if r[1] - r[0] >= P["lip_moist_min_rest_s"]], key=lambda r: r[0] - r[1])
    for (a, b) in long_runs[:P["lip_moist_max"]]:
        t = free_slot(a + 1.5, b - 0.5, P["lip_moist_s"], taken)
        if t is not None:
            taken.append(t)
            moist += bump(tf, t + 0.35 * P["lip_moist_s"], 0.35 * P["lip_moist_s"], 0.65 * P["lip_moist_s"])
            events.append(dict(frame=int(round(t * fps)), type="lip_press"))
    sw_runs = sorted([r for r in runs if r[1] - r[0] >= P["swallow_min_rest_s"]], key=lambda r: r[0] - r[1])
    nsw = 0
    for (a, b) in sw_runs:
        if nsw >= P["swallow_max"]:
            break
        t = free_slot(a + 0.6, b - 0.3, P["swallow_s"], taken)
        if t is not None:
            taken.append(t)
            swallow += bump(tf, t + 0.4 * P["swallow_s"], 0.4 * P["swallow_s"], 0.6 * P["swallow_s"])
            events.append(dict(frame=int(round(t * fps)), type="swallow"))
            nsw += 1
    # ---- compose controls
    S = SIGN
    pos = lambda x: np.clip(x, 0, None)
    flash = np.clip(tl["gl"], 0, 1)
    out = {}
    out["CTRL_C_eye"] = {"x": S["eye_x_left"] * ex, "y": S["eye_y_up"] * ey}
    out["CTRL_L_eye_blink"] = S["blink_close"] * blink_L
    out["CTRL_R_eye_blink"] = S["blink_close"] * blink_R
    if P["lid_eyelidU_gain"]:
        out["CTRL_L_eye_eyelidU"] = -S["eyelidU_raise"] * P["lid_eyelidU_gain"] * lid
        out["CTRL_R_eye_eyelidU"] = -S["eyelidU_raise"] * P["lid_eyelidU_gain"] * lid
    for s_, b_, a0 in (("L", bl, asym[2]), ("R", br, asym[3])):
        out[f"CTRL_{s_}_eye_lidPress"] = P["lower_lid_press"] * b_ * A
        out[f"CTRL_{s_}_eye_squintInner"] = pos((P["lower_lid_squint"] * b_ + P["nod_squint"] * nod_env * a0
                                                 + 0.04 * effort + 0.03 * smile) * A)
        out[f"CTRL_{s_}_eye_cheekRaise"] = pos((P["nod_cheek"] * nod_env * a0 + 0.06 * smile * P["smile_amp"] / 0.13) * A)
    for s_, ka, kd in (("L", asym[4], "browL"), ("R", asym[5], "browR")):
        out[f"CTRL_{s_}_brow_down"] = pos((P["brow_down_base"] + P["brow_down_effort"] * effort * ka + P["nod_brow"] * nod_env
                                           + P["drift_brow"] * drift[kd] - 0.05 * tl["cue_own"]) * A)
        out[f"CTRL_{s_}_brow_lateral"] = pos((P["brow_lateral_effort"] * effort * ka + 0.6 * P["drift_brow"] * drift["lat"]) * A)
        out[f"CTRL_{s_}_brow_raiseIn"] = pos((P["brow_raiseIn_expr"] * expr + P["cue_brow_raise"] * tl["cue_own"]
                                              + P["brow_glance_flash"] * flash + P["drift_brow"] * (0.6 * drift["browC"] + 0.4 * drift[kd])) * A)
        out[f"CTRL_{s_}_brow_raiseOut"] = pos((0.5 * P["cue_brow_raise"] * tl["cue_own"] + 0.8 * P["brow_glance_flash"] * flash
                                               + 0.4 * P["brow_raiseIn_expr"] * expr + 0.6 * P["drift_brow"] * drift[kd]) * A)
    # nose / throat / swallow
    out["CTRL_L_nose"] = {"x": S["nose_x_dilate_L"] * (nose_dil + 0.008 * drift["noseL"] * A), "y": np.zeros(N)}
    out["CTRL_R_nose"] = {"x": S["nose_x_dilate_R"] * (nose_dil * asym[6] + 0.008 * drift["noseR"] * A), "y": np.zeros(N)}
    out["CTRL_neck_throatExhaleInhale"] = S["throat_inhale"] * throat
    out["CTRL_C_neck_swallow"] = P["swallow_amp"] * swallow * A
    # jaw / lips
    jaw = pos(P["jaw_rest"] + 0.006 * drift["jaw"] + part - 0.01 * press_prep - 0.008 * swallow) * A
    out["CTRL_C_jaw"] = {"x": 0.004 * drift["mouthx"] * A, "y": S["jaw_y_open"] * jaw}
    clench = pos(P["jaw_clench_effort"] * effort + 0.08 * press_prep + 0.10 * swallow) * A
    out["CTRL_L_jaw_clench"] = clench * asym[7]
    out["CTRL_R_jaw_clench"] = clench
    part_n = np.clip(part / max(P["cue_jaw_part"], 1e-6), 0, 1)
    for s_, ks in (("L", asym[0]), ("R", asym[1])):
        press = pos(P["lip_press_effort"] * effort * ks + P["cue_press"] * press_prep + 0.6 * P["lip_moist_amp"] * moist + 0.12 * swallow) * A
        out[f"CTRL_{s_}_mouth_pressU"] = press
        out[f"CTRL_{s_}_mouth_pressD"] = press * 0.9
        out[f"CTRL_{s_}_mouth_tightenU"] = pos(P["lip_tighten_effort"] * effort + 0.04 * press_prep) * A
        out[f"CTRL_{s_}_mouth_tightenD"] = pos(P["lip_tighten_effort"] * effort * 0.8) * A
        out[f"CTRL_{s_}_mouth_stretch"] = pos(P["mouth_stretch_effort"] * effort * ks) * A
        lt = pos(P["lips_together_rest"] + P["drift_lips"] * drift["lipsU"] - 0.10 * part_n)
        out[f"CTRL_{s_}_mouth_lipsTogetherU"] = lt * A
        out[f"CTRL_{s_}_mouth_lipsTogetherD"] = pos(P["lips_together_rest"] + P["drift_lips"] * drift["lipsD"] - 0.10 * part_n) * A
        kc = "cornerL" if s_ == "L" else "cornerR"
        kd = "depL" if s_ == "L" else "depR"
        out[f"CTRL_{s_}_mouth_cornerPull"] = pos(P["corner_pull_rest"] + P["drift_mouth"] * drift[kc] + P["smile_amp"] * smile * ks) * A
        out[f"CTRL_{s_}_mouth_cornerDepress"] = pos(P["corner_depress_rest"] * ks + P["drift_mouth"] * drift[kd]
                                                    + P["corner_depress_effort"] * effort - 0.04 * smile) * A
        out[f"CTRL_{s_}_mouth_dimple"] = pos(0.015 + 0.6 * P["drift_mouth"] * drift["dimple"] * ks + 0.3 * P["smile_amp"] * smile) * A
        out[f"CTRL_{s_}_mouth_lipsRollU"] = S["lips_roll_in"] * P["lip_moist_amp"] * moist * A
        out[f"CTRL_{s_}_mouth_lipsRollD"] = S["lips_roll_in"] * P["lip_moist_amp"] * 1.2 * moist * A
    out["CTRL_C_mouth"] = {"x": S["mouth_x_left"] * 0.02 * drift["mouthx"] * A, "y": np.zeros(N)}

    # ---- validate / clamp / round
    controls, clamped = {}, {}
    for cname, v in out.items():
        if cname not in spec:
            raise SystemExit(f"FATAL: control {cname} is not in {args.controls}")
        c = spec[cname]
        if c["type"] == "FLOAT":
            if isinstance(v, dict):
                raise SystemExit(f"FATAL: {cname} is FLOAT but got a 2D value")
            arr = np.asarray(v, float)
            nc = int(np.sum((arr < c["min"]) | (arr > c["max"])))
            if nc:
                clamped[cname] = nc
            controls[cname] = np.round(np.clip(arr, c["min"], c["max"]), 4).tolist()
        elif c["type"] == "VECTOR2D":
            if not isinstance(v, dict):
                raise SystemExit(f"FATAL: {cname} is VECTOR2D but got a scalar track")
            res = {}
            for ai, ax in enumerate("xy"):
                arr = np.asarray(v[ax], float)
                nc = int(np.sum((arr < c["min"][ai]) | (arr > c["max"][ai])))
                if nc:
                    clamped[f"{cname}.{ax}"] = nc
                res[ax] = np.round(np.clip(arr, c["min"][ai], c["max"][ai]), 4).tolist()
            controls[cname] = res
        else:
            raise SystemExit(f"FATAL: {cname} has unsupported type {c['type']}")

    # ---- events
    ev_list = list(cue_events) + events
    for b in blinks:
        ev_list.append(dict(frame=int(round(b["t"] * fps)), type="half_blink" if b["half"] else "blink", amp=round(b["amp"], 3),
                            reason=b["why"], double=b["double"]))
    for s in sacc:
        ev_list.append(dict(frame=int(round(s["t"] * fps)), type="saccade", amp_deg=round(s["amp"], 2), dur_ms=round(1000 * s["dur"]),
                            target=int(s["tid"]), forced=bool(s["forced"])))
    for fx in fix:
        if fx.get("forced"):
            ev_list.append(dict(frame=int(round(fx["t0"] * fps)), type="glance", target=int(fx["tid"]), target_name=tg[fx["tid"]]["name"],
                                kind=fx.get("kind")))
    ev_list.sort(key=lambda e: (e["frame"], e["type"]))

    doc = {
        "fps": fps, "frames": N, "player": name, "seed": seed, "amount": A,
        "controls": controls,
        "tracks": {
            "gaze_target": gtid.tolist(),
            "breath": np.round(breath_track, 4).tolist(),
            "intensity": np.round(intensity, 4).tolist(),
            "cue": np.round(tl["cue"], 4).tolist(),
            "head_yaw_deg": np.round(tl["head_yaw"], 3).tolist(),
            "head_pitch_deg": np.round(tl["head_pitch"], 3).tolist(),
            "gaze_yaw_deg": np.round(gy, 3).tolist(),
            "gaze_pitch_deg": np.round(gp, 3).tolist(),
        },
        "gaze_targets": {str(k): dict(name=v["name"], yaw_deg=round(v["yaw"], 2), pitch_deg=round(v["pitch"], 2),
                                      pos=[round(x, 4) for x in v["pos"]]) for k, v in sorted(tg.items())},
        "head_pos": [round(x, 4) for x in head.tolist()],
        "events": ev_list,
        "params": P,
        "signs": SIGN,
        "notes": {
            "eye": "CTRL_C_eye x/y = eye-in-head yaw/pitch over eye_full_yaw_deg / eye_full_pitch_deg (soft-limited)",
            "gaze_tracks": "gaze_*_deg = gaze relative to the REST head (world-fixed); eye = gaze - head_*_deg (head turns of humanize.js)",
            "gaze_target": "0 fingerboard, 1 score, 2 desk partner, 3-4 other partners, 5 viewer (see gaze_targets)",
            "breath": "own tidal clock (%.3f Hz) phase-locked to the cues + cue in-breath; 1 = full inhale" % breath_hz,
            "audio_lag_frames": audio_lag,
        },
    }
    info = dict(tl=tl, tg=tg, fix=fix, sacc=sacc, blinks=blinks, bc=bc, intensity=intensity, demand=demand, effort=effort,
                expr=expr, nod_env=nod_env, rms=rms_n, velm=velm, lid=lid, vol=vol, ex=ex, ey=ey, gtid=gtid, clamped=clamped,
                d=d, fps=fps, N=N, events=ev_list, breath=breath_track)
    return doc, info


# ---------------------------------------------------------------------------------------------------------- stats
def stats(doc, info, spec):
    fps, N = info["fps"], info["N"]
    T = N / fps
    bl = info["blinks"]
    times = np.array([b["t"] for b in bl])
    print(f"\n== {doc['player']}  seed {doc['seed']}  amount {doc['amount']}  {N} frames / {T:.1f} s")
    print(f"blinks: {len(bl)} = {len(bl) / T * 60:.1f} / min; half blinks {sum(b['half'] for b in bl)} "
          f"({100 * sum(b['half'] for b in bl) / max(len(bl), 1):.0f}%); doubles {sum(b['double'] for b in bl)}")
    win = [int(np.sum((times >= a) & (times < a + 10))) * 6 for a in range(0, int(T), 10)]
    print("blinks / min per 10 s window:", win)
    gaps = np.diff(times)
    if len(gaps):
        print(f"inter-blink interval: min {gaps.min() * 1000:.0f} ms, median {np.median(gaps):.2f} s, max {gaps.max():.2f} s")
    from collections import Counter
    print("blink reasons:", dict(Counter(b["why"] for b in bl)))
    fx = info["fix"]
    t0 = np.array([max(f["t0"], 0) for f in fx] + [T])
    durs = np.diff(t0)
    free = np.array([not f.get("forced") for f in fx])
    print(f"fixations: {len(fx)}, mean {durs.mean():.2f} s (free {durs[free].mean():.2f} s, range {durs.min():.2f}-{durs.max():.2f} s)")
    tg = info["tg"]
    cnt = Counter(tg[f["tid"]]["name"] for f in fx if f.get("forced"))
    print("glances (forced, with the body's head turn) per target:", dict(cnt))
    occ = Counter(int(x) for x in info["gtid"])
    print("gaze time share:", {tg[k]["name"]: f"{100 * v / N:.0f}%" for k, v in sorted(occ.items())})
    amps = np.array([s["amp"] for s in info["sacc"]])
    print(f"saccades: {len(amps)}, amplitude median {np.median(amps):.1f} deg, max {amps.max():.1f} deg")
    print("targets (head-relative nominal yaw / pitch deg):", {k: (v["name"], round(v["yaw"], 1), round(v["pitch"], 1)) for k, v in tg.items()})
    print("\npeak values per control (min .. max; * = within 2% of a limit):")
    for cname, v in doc["controls"].items():
        c = spec[cname]
        if isinstance(v, dict):
            parts = []
            for ai, ax in enumerate("xy"):
                a = np.asarray(v[ax])
                lim = max(abs(c["min"][ai]), abs(c["max"][ai]))
                flag = "*" if (np.abs(a) >= 0.98 * lim).mean() > 0 else ""
                parts.append(f"{ax} {a.min():+.3f}..{a.max():+.3f}{flag}")
            print(f"  {cname:34s} " + "  ".join(parts))
        else:
            a = np.asarray(v)
            flag = "*" if np.any(a >= 0.98 * c["max"]) and "blink" not in cname else ""
            print(f"  {cname:34s} {a.min():+.3f}..{a.max():+.3f}{flag}")
    if info["clamped"]:
        print("clamped samples:", info["clamped"])


# ---------------------------------------------------------------------------------------------------------- QA plot
def qa_plot(path, doc, info):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fps, N = info["fps"], info["N"]
    t = np.arange(N) / fps
    C = doc["controls"]
    col = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
    ink, ink2, grid = "#0b0b0b", "#52514e", "#e4e3df"
    fig, axs = plt.subplots(7, 1, figsize=(18, 17), sharex=True, gridspec_kw=dict(hspace=0.12))
    fig.patch.set_facecolor("#fcfcfb")
    d = info["d"]

    def deco(ax, title):
        ax.set_facecolor("#fcfcfb")
        ax.set_title(title, loc="left", fontsize=10, color=ink, pad=3)
        ax.grid(True, color=grid, lw=0.6)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color(ink2)
        ax.tick_params(colors=ink2, labelsize=8)
        for e in d["entries"]:
            ax.axvline(e / fps, color="#008300", lw=1.2, alpha=0.8)
        for e in d["exits"]:
            ax.axvline(e / fps, color="#e34948", lw=1.2, alpha=0.8)
        for b in info["bc"]:
            ax.axvline(b / fps, ymin=0, ymax=0.04, color=ink2, lw=0.6)
        ax.legend(loc="upper right", fontsize=7, ncol=6, frameon=False)

    ax = axs[0]
    ax.plot(t, C["CTRL_L_eye_blink"], color=col[0], lw=1.2, label="blink L")
    ax.plot(t, C["CTRL_R_eye_blink"], color=col[1], lw=1.0, label="blink R", alpha=0.8)
    ax.plot(t, info["lid"], color=ink2, lw=1.0, ls="--", label="lid baseline")
    for b in info["blinks"]:
        ax.text(b["t"], 1.05, "h" if b["half"] else ("d" if b["double"] else "|"), fontsize=6, color=ink2, ha="center")
    deco(ax, "Blinks (green = entries, red = exits, ticks = bow changes)")
    ax = axs[1]
    ax.plot(t, C["CTRL_C_eye"]["x"], color=col[0], lw=1.2, label="eye x (+left)")
    ax.plot(t, C["CTRL_C_eye"]["y"], color=col[1], lw=1.2, label="eye y (+up)")
    ax.plot(t, np.asarray(doc["tracks"]["head_yaw_deg"]) / 30, color=col[2], lw=1.0, ls="--", label="head yaw /30")
    ax.set_ylim(-1.05, 1.05)
    deco(ax, "Gaze (eye-in-head, normalised)")
    ax = axs[2]
    gt = np.asarray(doc["tracks"]["gaze_target"])
    names = [info["tg"][k]["name"] for k in range(6)]
    ax.step(t, gt, where="post", color=col[6], lw=1.2, label="gaze target")
    ax.set_yticks(range(6)); ax.set_yticklabels(names, fontsize=7)
    deco(ax, "Gaze target id")
    ax = axs[3]
    for i, (k, lab) in enumerate((("CTRL_L_brow_down", "brow down L"), ("CTRL_L_brow_lateral", "lateral L"),
                                  ("CTRL_L_brow_raiseIn", "raiseIn L"), ("CTRL_L_brow_raiseOut", "raiseOut L"),
                                  ("CTRL_L_eye_squintInner", "squintInner L"), ("CTRL_L_eye_cheekRaise", "cheekRaise L"))):
        ax.plot(t, C[k], color=col[i], lw=1.1, label=lab)
    deco(ax, "Brows / squint")
    ax = axs[4]
    for i, (k, lab) in enumerate((("jaw", "jaw open"), ("CTRL_L_jaw_clench", "clench L"), ("CTRL_L_mouth_pressU", "pressU L"),
                                  ("CTRL_L_mouth_lipsTogetherU", "lipsTogetherU L"), ("CTRL_L_mouth_cornerPull", "cornerPull L"),
                                  ("CTRL_L_mouth_cornerDepress", "cornerDepress L"), ("CTRL_C_neck_swallow", "swallow"),
                                  ("CTRL_L_mouth_lipsRollU", "lipsRollU L"))):
        y = C["CTRL_C_jaw"]["y"] if k == "jaw" else C[k]
        ax.plot(t, y, color=col[i], lw=1.1, label=lab)
    deco(ax, "Jaw / lips")
    ax = axs[5]
    ax.plot(t, C["CTRL_L_nose"]["x"], color=col[0], lw=1.2, label="nostril dilate L")
    ax.plot(t, C["CTRL_neck_throatExhaleInhale"], color=col[1], lw=1.1, label="throat (+inhale)")
    ax.plot(t, doc["tracks"]["breath"], color=col[2], lw=1.0, label="breath track")
    ax.plot(t, doc["tracks"]["cue"], color=col[3], lw=1.0, ls="--", label="cue (humanize)")
    deco(ax, "Breath / nostrils")
    ax = axs[6]
    ax.plot(t, info["intensity"], color=col[0], lw=1.3, label="intensity")
    ax.plot(t, info["rms"], color=col[1], lw=0.8, alpha=0.7, label="audio RMS")
    ax.plot(t, info["velm"], color=col[2], lw=0.8, alpha=0.7, label="|bow vel|")
    ax.plot(t, info["demand"], color=col[3], lw=1.1, label="demand")
    ax.plot(t, info["expr"], color=col[4], lw=1.1, label="soft expressive")
    ax.plot(t, info["nod_env"], color=col[6], lw=1.0, label="nod env")
    deco(ax, "Intensity drivers")
    ax.set_xlabel("seconds", color=ink2)
    ax.set_xlim(0, N / fps)
    fig.suptitle(f"Face animation QA - {doc['player']} seed {doc['seed']} amount {doc['amount']}", x=0.01, ha="left", color=ink)
    fig.savefig(path, dpi=80, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print("plot:", path)


# ---------------------------------------------------------------------------------------------------------- preview
def preview(path, doc, info, audio):
    from PIL import Image, ImageDraw, ImageFont
    fps, N = info["fps"], info["N"]
    C = doc["controls"]
    g = lambda k, i: C[k][i] if k in C else 0.0
    gv = lambda k, ax, i: C[k][ax][i] if k in C else 0.0
    W, H = 640, 720
    try:
        font = ImageFont.truetype("consola.ttf", 16); small = ImageFont.truetype("consola.ttf", 12)
    except Exception:
        font = small = ImageFont.load_default()
    tg = info["tg"]
    ev_by_frame = {}
    for e in info["events"]:
        if e["type"] in ("blink", "half_blink", "saccade"):
            continue
        ev_by_frame.setdefault(e["frame"], []).append(e)
    tmp = str(Path(path).with_suffix(".video.mp4"))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30000/1001",
           "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", tmp]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    recent = []
    cx = W // 2
    for i in range(N):
        im = Image.new("RGB", (W, H), (28, 28, 30))
        dr = ImageDraw.Draw(im)
        dr.ellipse([cx - 210, 70, cx + 210, 620], fill=(214, 182, 160), outline=(120, 95, 80), width=2)
        ex, ey = gv("CTRL_C_eye", "x", i), gv("CTRL_C_eye", "y", i)
        for side, sx in (("R", cx - 95), ("L", cx + 95)):       # character's left eye on image right
            sy = 300
            bl = g(f"CTRL_{side}_eye_blink", i)
            sq = g(f"CTRL_{side}_eye_squintInner", i) + g(f"CTRL_{side}_eye_lidPress", i)
            ew, eh = 62, 30
            dr.ellipse([sx - ew, sy - eh, sx + ew, sy + eh], fill=(245, 243, 238))
            ix, iy = sx + ex * 38, sy - ey * 22
            dr.ellipse([ix - 20, iy - 20, ix + 20, iy + 20], fill=(70, 95, 120))
            dr.ellipse([ix - 8, iy - 8, ix + 8, iy + 8], fill=(10, 10, 12))
            top = sy - eh + 2 * eh * max(bl, 0) + 8 * min(bl, 0)       # blink < 0 widens (lid above the eye)
            bot = sy + eh - 10 * sq
            skin = (214, 182, 160)
            dr.rectangle([sx - ew - 4, sy - eh - 40, sx + ew + 4, top], fill=skin)
            dr.rectangle([sx - ew - 4, bot, sx + ew + 4, sy + eh + 12], fill=skin)
            dr.line([sx - ew, top, sx + ew, top], fill=(60, 40, 35), width=3)
            # brows: inner end at the nose side
            inner = sx + (40 if side == "R" else -40)
            outer = sx - (60 if side == "R" else -60)
            dn, ri, ro, lat = (g(f"CTRL_{side}_brow_down", i), g(f"CTRL_{side}_brow_raiseIn", i), g(f"CTRL_{side}_brow_raiseOut", i),
                               g(f"CTRL_{side}_brow_lateral", i))
            by = sy - 62
            iy_ = by - 60 * ri + 50 * dn
            oy_ = by - 60 * ro + 25 * dn
            inner += (-1 if side == "L" else 1) * 25 * lat
            dr.line([outer, oy_, inner, iy_], fill=(70, 50, 40), width=7)
        # nose
        nl, nr = gv("CTRL_L_nose", "x", i), gv("CTRL_R_nose", "x", i)
        dr.line([cx, 320, cx - 10, 420], fill=(150, 115, 100), width=3)
        for s, v in ((1, nl), (-1, nr)):
            w_ = 12 + 40 * v
            dr.ellipse([cx + s * 22 - w_ / 2, 420, cx + s * 22 + w_ / 2, 432], fill=(90, 60, 55))
        # mouth
        jaw = gv("CTRL_C_jaw", "y", i)
        my = 500
        pullL, pullR = g("CTRL_L_mouth_cornerPull", i), g("CTRL_R_mouth_cornerPull", i)
        depL, depR = g("CTRL_L_mouth_cornerDepress", i), g("CTRL_R_mouth_cornerDepress", i)
        prs = g("CTRL_L_mouth_pressU", i)
        roll = g("CTRL_L_mouth_lipsRollU", i)
        lt = g("CTRL_L_mouth_lipsTogetherU", i)
        gap = max(0.0, 300 * jaw * (1 - 0.6 * min(lt / 0.12, 1.0) * (jaw < 0.02)) - 2)
        hw = 70 - 25 * roll - 10 * prs
        yL = my - 80 * (pullL - depL); yR = my - 80 * (pullR - depR)
        lipw = max(2, int(10 * (1 - 1.5 * roll - prs)))
        dr.line([cx - hw, yR, cx, my - gap / 2, cx + hw, yL], fill=(150, 70, 70), width=lipw, joint="curve")
        dr.line([cx - hw, yR, cx, my + gap / 2, cx + hw, yL], fill=(150, 70, 70), width=lipw, joint="curve")
        if gap > 1:
            dr.polygon([(cx - hw * 0.8, my), (cx, my - gap / 2), (cx + hw * 0.8, my), (cx, my + gap / 2)], fill=(40, 15, 15))
        clench = g("CTRL_L_jaw_clench", i)
        dr.arc([cx - 200, 430, cx - 150, 560], 150, 210, fill=(120, 80, 70), width=max(1, int(1 + 12 * clench)))
        dr.arc([cx + 150, 430, cx + 200, 560], -30, 30, fill=(120, 80, 70), width=max(1, int(1 + 12 * clench)))
        # throat / swallow bar
        thr = g("CTRL_neck_throatExhaleInhale", i); sw = g("CTRL_C_neck_swallow", i)
        dr.rectangle([cx - 40, 640, cx + 40, 700], outline=(90, 90, 90))
        dr.rectangle([cx - 4, min(670, 670 - 80 * thr), cx + 4, max(670, 670 - 80 * thr)], fill=(120, 170, 220))
        dr.ellipse([cx - 10 + 20, 690 - 40 * sw - 6, cx + 2 + 20, 690 - 40 * sw + 6], fill=(220, 150, 120))
        # text
        t = i / fps
        tid = doc["tracks"]["gaze_target"][i]
        dr.text((10, 8), f"frame {i:4d}   t {t:6.2f} s", fill=(230, 230, 230), font=font)
        dr.text((10, 30), f"gaze: {tg[tid]['name']}", fill=(200, 200, 140), font=font)
        dr.text((10, 52), f"intensity {doc['tracks']['intensity'][i]:.2f}  breath {doc['tracks']['breath'][i]:.2f}", fill=(170, 200, 170), font=small)
        for e in ev_by_frame.get(i, []):
            recent.append((i, e["type"] + (" " + e.get("target_name", "") if e["type"] == "glance" else "")))
        recent = [r for r in recent if i - r[0] < 45]
        for k, (f0, s) in enumerate(recent[-4:]):
            dr.text((W - 230, 8 + 18 * k), s, fill=(240, 170, 120), font=small)
        d = info["d"]
        if any(0 <= e - i < 30 for e in d["entries"]):
            dr.text((W - 230, 90), "ENTRY", fill=(120, 220, 120), font=font)
        if any(0 <= i - e < 30 for e in d["exits"]):
            dr.text((W - 230, 112), "EXIT", fill=(240, 110, 110), font=font)
        dr.text((10, H - 20), "face as seen from the front: character's left on the right", fill=(120, 120, 120), font=small)
        pr.stdin.write(im.tobytes())
    pr.stdin.close()
    pr.wait()
    dur = N / fps
    if os.path.exists(audio):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-i", audio, "-t", f"{dur:.3f}", "-map", "0:v", "-map", "1:a",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", path], check=True)
        os.remove(tmp)
    else:
        os.replace(tmp, path)
    print("preview:", path)


# ---------------------------------------------------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--player", default="cellist")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--amount", type=float, default=1.0)
    ap.add_argument("--camera", default="Close", help="dt_config.json camera standing in for the viewer")
    ap.add_argument("--body", default="baked", choices=["baked", "live"],
                    help="whose glance choices / breath to agree with: the baked <player>_human clip Unreal plays "
                         "(tools/train3d/perf_humanise.py) or the live web humanizer (src/train/humanize.js, same --seed)")
    ap.add_argument("--audio", default=AUDIO)
    ap.add_argument("--controls", default=CONTROLS_JSON)
    ap.add_argument("--plot")
    ap.add_argument("--preview")
    args = ap.parse_args()
    doc, info = build(args)
    spec = {c["name"]: c for c in json.load(open(args.controls))}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    print("wrote", args.out, f"({os.path.getsize(args.out) / 1e6:.1f} MB, {len(doc['controls'])} controls)")
    stats(doc, info, spec)
    if args.plot:
        qa_plot(args.plot, doc, info)
    if args.preview:
        preview(args.preview, doc, info, args.audio)


if __name__ == "__main__":
    main()
