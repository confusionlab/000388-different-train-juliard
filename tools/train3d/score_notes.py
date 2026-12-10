"""A score (MusicXML or MIDI) -> public/train/quartet3d/score_notes.json, the note format of procplay_notes.py.

The procedural engine (src/train/procplay.js) reads score_notes.json in preference to the transcription (procplay_notes.json);
everything downstream (fingering, hands, bake) is the same. Notes get confidence 1 and no string hint (-1: the fingering solver
chooses the string, with the capture's string estimate as a soft prior).

    python tools/train3d/score_notes.py <score.musicxml|.mxl|.mid> [--map "Violin I=violin_left,Violin II=violin_right,Viola=viola_right,Violoncello=cellist"]
        [--offset <segment s of score time 0>] [--bar <first bar of the segment> --bpm <q/min>] [--align] [--out public/train/quartet3d/score_notes.json]

Parts are matched to players by --map (part name or MIDI track/instrument name, case-insensitive substring), else by instrument
(two violins: the first is violin_left), else by order. Timing: score seconds from the score's tempo marks (or --bpm), shifted
so --bar (default 1) starts at --offset (default 0). --align then fits the score to the capture: a global time scale and offset
(grid search: the share of score note onsets within 40 ms of the player's own bow changes in procplay.json, all parts
together), then every onset within 60 ms of one of its player's bow changes is snapped onto it (the capture times bow changes
to a fraction of a frame). The fit is printed; it is only as good as the score's tempo against the performance.
"""
import argparse, json, os, re, sys, zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
STEP = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
KINDS = {'violin_left': 'violin', 'violin_right': 'violin', 'viola_right': 'viola', 'cellist': 'cello'}


def read_musicxml(path):
    """-> {part name: [[t0 beats(quarters), t1, midi], ...]}, tempo map [[beat, bpm]], bar starts [beat]"""
    if path.lower().endswith('.mxl'):
        z = zipfile.ZipFile(path)
        cont = ET.fromstring(z.read('META-INF/container.xml'))
        root_file = cont.find('.//{*}rootfile').get('full-path')
        root = ET.fromstring(z.read(root_file))
    else:
        root = ET.parse(path).getroot()
    names = {sp.get('id'): (sp.findtext('part-name') or sp.get('id')) for sp in root.iter('score-part')}
    parts, tempo, bars = {}, [], []
    for part in root.iter('part'):
        pid = part.get('id'); notes = []; div = 1; beat = 0.0; ties = {}
        for mi, meas in enumerate(part.iter('measure')):
            if pid == next(iter(names)): bars.append(beat)
            last_start = beat
            for el in meas:
                tag = el.tag
                if tag == 'attributes' and el.find('divisions') is not None: div = float(el.findtext('divisions'))
                elif tag == 'direction':
                    snd = el.find('.//sound')
                    if snd is not None and snd.get('tempo'): tempo.append([beat, float(snd.get('tempo'))])
                elif tag == 'sound' and el.get('tempo'): tempo.append([beat, float(el.get('tempo'))])
                elif tag == 'backup': beat -= float(el.findtext('duration')) / div
                elif tag == 'forward': beat += float(el.findtext('duration')) / div
                elif tag == 'note':
                    if el.find('grace') is not None: continue
                    d = float(el.findtext('duration') or 0) / div
                    chord = el.find('chord') is not None
                    t0 = last_start if chord else beat
                    p = el.find('pitch')
                    if p is not None:
                        m = 12 * (int(p.findtext('octave')) + 1) + STEP[p.findtext('step')] + int(float(p.findtext('alter') or 0))
                        tie = [t.get('type') for t in el.findall('tie')]
                        if 'stop' in tie and m in ties: ties[m][1] = t0 + d
                        else:
                            n = [t0, t0 + d, m]; notes.append(n)
                        if 'start' in tie: ties[m] = notes[-1]
                        elif m in ties and 'stop' in tie: del ties[m]
                    if not chord: last_start = beat; beat += d
        parts[names.get(pid, pid)] = notes
    return parts, tempo or [[0.0, 120.0]], bars


def read_midi(path):
    import mido
    mf = mido.MidiFile(path)
    tpb = mf.ticks_per_beat
    parts, tempo = {}, []
    for ti, tr in enumerate(mf.tracks):
        tick = 0; on = {}; notes = []; name = tr.name or f'track{ti}'; prog = None
        for msg in tr:
            tick += msg.time
            if msg.type == 'set_tempo': tempo.append([tick / tpb, mido.tempo2bpm(msg.tempo)])
            elif msg.type == 'program_change': prog = msg.program
            elif msg.type == 'note_on' and msg.velocity > 0: on[(msg.channel, msg.note)] = tick
            elif msg.type in ('note_off', 'note_on') and (msg.channel, msg.note) in on:
                t0 = on.pop((msg.channel, msg.note)); notes.append([t0 / tpb, tick / tpb, msg.note])
        if notes:
            gm = {40: 'violin', 41: 'viola', 42: 'cello'}.get(prog, '')
            parts[f'{name} {gm}'.strip()] = sorted(notes)
    return parts, sorted(tempo) or [[0.0, 120.0]], []


def beats_to_sec(tempo):
    tempo = sorted(tempo)
    def f(b):
        s, b0, bpm = 0.0, 0.0, tempo[0][1]
        for tb, tbpm in tempo[1:]:
            if tb >= b: break
            s += (tb - b0) * 60 / bpm; b0, bpm = tb, tbpm
        return s + (b - b0) * 60 / bpm
    return f


def match_parts(parts, mapping):
    out = {}
    if mapping:
        for item in mapping.split(','):
            k, v = item.split('=')
            for pn in parts:
                if k.strip().lower() in pn.lower() and pn not in out.values(): out[v.strip()] = pn; break
    left = [p for p in parts if p not in out.values()]
    def take(pred, who):
        if who in out: return
        for p in left:
            if pred(p.lower()): out[who] = p; left.remove(p); return
    take(lambda s: 'cello' in s or 'violoncello' in s or 'vc' == s, 'cellist')
    take(lambda s: 'viola' in s or 'vla' in s, 'viola_right')
    take(lambda s: 'violin' in s or 'vln' in s or 'vn' in s, 'violin_left')
    take(lambda s: 'violin' in s or 'vln' in s or 'vn' in s, 'violin_right')
    for who in ['violin_left', 'violin_right', 'viola_right', 'cellist']:
        if who not in out and left: out[who] = left.pop(0)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('score')
    ap.add_argument('--map', default='')
    ap.add_argument('--offset', type=float, default=0.0)
    ap.add_argument('--bar', type=int, default=1)
    ap.add_argument('--bpm', type=float, default=None)
    ap.add_argument('--align', action='store_true')
    ap.add_argument('--events', default=os.path.join(REPO, 'public/train/quartet3d/procplay.json'))
    ap.add_argument('--out', default=os.path.join(REPO, 'public/train/quartet3d/score_notes.json'))
    a = ap.parse_args()
    ext = a.score.lower()
    parts, tempo, bars = read_midi(a.score) if ext.endswith(('.mid', '.midi')) else read_musicxml(a.score)
    if a.bpm: tempo = [[0.0, a.bpm]]
    sec = beats_to_sec(tempo)
    b0 = bars[a.bar - 1] if bars and 0 < a.bar <= len(bars) else 0.0
    s0 = sec(b0)
    ev = json.load(open(a.events)); T = ev['duration']
    who = match_parts(parts, a.map)
    print('parts -> players:', {k: v for k, v in who.items()})
    raw = {w: [[sec(n[0]) - s0 + a.offset, sec(n[1]) - s0 + a.offset, n[2]] for n in parts[p]] for w, p in who.items()}
    fit = None
    if a.align:
        import numpy as np
        bc = {w: np.array([t for K in ev['players'][w]['turns'] for t, _ in K]) for w in raw}
        best = (-1, 1.0, 0.0)
        for scale in np.arange(0.85, 1.1501, 0.0025):
            ons = np.concatenate([np.array([n[0] for n in raw[w]]) * scale for w in raw])
            own = np.concatenate([np.full(len(raw[w]), i) for i, w in enumerate(raw)])
            for off in np.arange(-4.0, 4.0001, 0.01):
                hit = 0
                for i, w in enumerate(raw):
                    x = ons[own == i] + off
                    x = x[(x >= 0) & (x <= T)]
                    if not len(x) or not len(bc[w]): continue
                    j = np.searchsorted(bc[w], x).clip(1, len(bc[w]) - 1)
                    d = np.minimum(np.abs(bc[w][j] - x), np.abs(bc[w][j - 1] - x))
                    hit += int((d < 0.04).sum())
                if hit > best[0]: best = (hit, float(scale), float(off))
        _, scale, off = best
        fit = dict(scale=scale, offset=off, onsets_within_40ms=best[0], onsets=int(sum(len(v) for v in raw.values())))
        for w in raw:
            out = []
            for t0, t1, m in raw[w]:
                t0, t1 = t0 * scale + off, t1 * scale + off
                if len(bc[w]):
                    j = int(np.argmin(np.abs(bc[w] - t0)))
                    if abs(bc[w][j] - t0) < 0.06: t1 += bc[w][j] - t0; t0 = float(bc[w][j])
                out.append([t0, t1, m])
            raw[w] = out
        print('alignment', fit)
    res = dict(version=1, source='score', score=os.path.basename(a.score), a4=440, segment_s=T, alignment=fit,
               format='notes: [t0 s, t1 s, midi, confidence 0..1, string hint (-1 = none)]', players={})
    for w, ns in raw.items():
        ns = [n for n in ns if n[1] > 0 and n[0] < T]
        res['players'][w] = dict(kind=KINDS.get(w, ''), notes=[[round(max(n[0], 0), 4), round(min(n[1], T), 4), int(n[2]), 1.0, -1] for n in ns],
                                 stats=dict(notes=len(ns)))
        print(w, len(ns), 'notes')
    json.dump(res, open(a.out, 'w'), separators=(',', ':'))
    print('wrote', a.out)


if __name__ == '__main__':
    main()
