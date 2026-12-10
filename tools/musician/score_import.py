"""A real score (MusicXML .musicxml/.xml, compressed .mxl, or MIDI .mid) -> the musician engine's score JSON
(docs/MUSICIAN.md "Score input"), with everything a string player reads from the part.

    python tools/musician/score_import.py <score> [--out T:/unreal/musician/brain/scores/<name>.json]
        [--map "Violin I=violin_left,Violin II=violin_right,Viola=viola_right,Violoncello=cellist"]
        [--offset <s>] [--bar <first bar> ] [--bars <last bar>] [--bpm <q/min>] [--align [--events procplay.json]]
        [--write-midi <out.mid>]

What is read (MusicXML):
  * pitches (with <transpose>), durations, chords (-> `double`), ties (merged into one note), grace notes (played on the
    beat, taking their time from the main note), rests (-> `rests`), single-note tremolo (expanded into repeated strokes:
    1 / 2 strokes measured, 3+ unmeasured at ~12 strokes a second);
  * dynamics marks (pppp..ffff, sf / sfz / fz / rfz / sffz = accent at the mark's level + 0.1, fp / sfp = loud attack then
    soft: `dyn` the soft level, `accent`), hairpins (<wedge>) and "cresc." / "dim." / "decresc." words: the dynamic is a
    piecewise-linear curve over score time; a hairpin runs to the next dynamic mark (or one step, 0.15, if none follows
    within a bar). Per note: `dyn` at the onset and `dynEnd` at the end when a hairpin changes it within the note;
  * slurs (-> `slur` ids, one per slurred group), articulations: staccato, staccatissimo, spiccato, accent, strong-accent
    (marcato), tenuto, detached-legato (portato), stress; bowing marks (up-bow / down-bow -> `bow`), fingerings (0..4 ->
    `finger`), string indications (<string> number 1 = the highest string, and "sul G" / "sul D" / "sul C" / "sul A" /
    "sul E" words -> `string` name), harmonics (<harmonic> natural / artificial, with touching / base / sounding pitch, or
    a diamond notehead -> `harmonic`), pizzicato / arco (<sound pizzicato>, "pizz." / "arco" words, snap-pizzicato),
    trills (<trill-mark> with <accidental-mark> -> `trill.upper` = the upper auxiliary from the key signature),
    fermatas, "sul pont." / "sul tasto" / "ord." (-> `sp`), "non vib." / "senza vib." / "vib." (-> `vibrato`), stroke
    words ("spicc.", "martelé", "sautillé", "détaché", "legato", "col legno" -> a warning);
  * tempo marks (<sound tempo>, <metronome> with any beat unit) -> a tempo map; time signatures -> `meters`, per note
    `bar`, `inBar` (beats from the barline in the metre's beat unit) and `barBeats` (the brain's beat strength).
MIDI (no markings in the file format): notes, tempo map, time signatures, track names and programs (40 / 41 / 42 violin /
viola / cello; 45 pizzicato strings -> `pizz`), velocity -> `dyn`, CC11 (expression) -> `dyn` / `dynEnd` within a note,
text events "pizz." / "arco". `--write-midi` writes such a MIDI file from any imported score (used by the round-trip test).

Parts are matched to players by --map (part name substring, case-insensitive), else by instrument (two violins: the
first is violin_left), else by order (same rules as tools/train3d/score_notes.py, the web importer, which stays as it is).
Timing: score seconds from the tempo map (or --bpm), shifted so --bar starts at --offset. --align fits the score to the
capture's bow changes (public/train/quartet3d/procplay.json) exactly as score_notes.py does: a global scale + offset
(grid search: share of onsets within 40 ms of the player's own bow changes), then each onset within 60 ms of one of its
player's bow changes is snapped onto it.
"""
import argparse, json, math, os, re, struct, sys, zipfile
from fractions import Fraction as Fr
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
STEP = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
LETTERS = 'CDEFGAB'
DYN = {'pppp': 0.02, 'ppp': 0.05, 'pp': 0.15, 'p': 0.3, 'mp': 0.45, 'mf': 0.6, 'f': 0.75, 'ff': 0.9, 'fff': 1.0, 'ffff': 1.0}
ACCENT_DYN = {'sf': 0.1, 'sfz': 0.1, 'fz': 0.1, 'rfz': 0.08, 'rf': 0.08, 'sffz': 0.15, 'sfzp': 0.1}
KIND_OF_PLAYER = {'violin_left': 'violin', 'violin_right': 'violin', 'viola_right': 'viola', 'cellist': 'cello'}
OPEN = {'violin': [55, 62, 69, 76], 'viola': [48, 55, 62, 69], 'cello': [36, 43, 50, 57]}
NAMES = {'violin': ['G', 'D', 'A', 'E'], 'viola': ['C', 'G', 'D', 'A'], 'cello': ['C', 'G', 'D', 'A']}
# natural harmonics: partial k touched at j/k of the string from the nut; semitones of the node above the open string and
# the sounding interval (for written touching pitches -> sounding pitch)
HARM_NODES = [(2, 1), (3, 1), (3, 2), (4, 1), (4, 3), (5, 1), (5, 2), (5, 3), (5, 4), (6, 1), (6, 5)]
UNMEASURED_TREM = 0.08            # s per stroke of an unmeasured (3+ strokes) tremolo (~12 a second)


def node_semis(k, j): return -12 * math.log2(1 - j / k)
def partial_semis(k): return 12 * math.log2(k)


def kind_of(name):
    s = (name or '').lower()
    if 'cello' in s or 'violoncello' in s or re.search(r'\bvc\b', s): return 'cello'
    if 'viola' in s or re.search(r'\bvla\b', s): return 'viola'
    if 'violin' in s or re.search(r'\bvln?\b', s) or re.search(r'\bvn\b', s): return 'violin'
    return ''


# ------------------------------------------------------------------------------------------------------- tempo / time
class TempoMap:
    """quarters -> seconds from [[quarter, bpm(quarter)], ...]"""
    def __init__(self, tempo):
        t = sorted((float(q), float(b)) for q, b in tempo) or [(0.0, 120.0)]
        if t[0][0] > 0: t.insert(0, (0.0, t[0][1]))
        clean = []
        for q, b in t:
            if clean and abs(clean[-1][0] - q) < 1e-9: clean[-1] = (q, b)
            elif not clean or abs(clean[-1][1] - b) > 1e-9: clean.append((q, b))
        self.t = clean
        self.s = [0.0]
        for i in range(1, len(clean)): self.s.append(self.s[-1] + (clean[i][0] - clean[i - 1][0]) * 60 / clean[i - 1][1])

    def sec(self, q):
        q = float(q); i = 0
        while i + 1 < len(self.t) and self.t[i + 1][0] <= q: i += 1
        return self.s[i] + (q - self.t[i][0]) * 60 / self.t[i][1]

    def quarters(self, s):
        i = 0
        while i + 1 < len(self.s) and self.s[i + 1] <= s: i += 1
        return self.t[i][0] + (s - self.s[i]) * self.t[i][1] / 60


# --------------------------------------------------------------------------------------------------------- MusicXML
def load_xml(path):
    if path.lower().endswith('.mxl'):
        z = zipfile.ZipFile(path)
        try:
            cont = ET.fromstring(z.read('META-INF/container.xml'))
            rf = cont.find('.//{*}rootfile').get('full-path')
        except KeyError:
            rf = next(n for n in z.namelist() if n.endswith(('.xml', '.musicxml')) and not n.startswith('META-INF'))
        return ET.fromstring(z.read(rf))
    return ET.parse(path).getroot()


def strip_ns(root):
    for el in root.iter():
        if isinstance(el.tag, str) and '}' in el.tag: el.tag = el.tag.split('}', 1)[1]
    return root


def key_alters(fifths):
    """letter -> alter (semitones) for a key signature with `fifths` sharps (+) or flats (-)"""
    alt = {c: 0 for c in LETTERS}
    sharps, flats = 'FCGDAEB', 'BEADGCF'
    if fifths > 0:
        for c in sharps[:fifths]: alt[c] = 1
    elif fifths < 0:
        for c in flats[:-fifths]: alt[c] = -1
    return alt


ACC_ALTER = {'sharp': 1, 'natural': 0, 'flat': -1, 'double-sharp': 2, 'sharp-sharp': 2, 'flat-flat': -2, 'double-flat': -2}


class PartReader:
    """One <part> -> raw events in quarters (Fractions)."""
    def __init__(self, part, first=False):
        self.part, self.first = part, first
        self.notes, self.rests, self.dyn_marks, self.wedges, self.words, self.tempos, self.meters, self.bars = [], [], [], [], [], [], [], []
        self.pizz_marks = []

    def read(self):
        div, pos, transpose, fifths = Fr(1), Fr(0), 0, 0
        meter = (4, 4)
        measure_alter = {}
        open_slurs, slur_id = {}, 0
        trem_open = None
        graces = []
        for mi, meas in enumerate(self.part.iter('measure')):
            bar_start = pos
            self.bars.append((bar_start, meter))
            measure_alter = {}
            last_start = pos
            measure_len = Fr(0)
            for el in meas:
                tag = el.tag
                if tag == 'attributes':
                    if el.find('divisions') is not None: div = Fr(el.findtext('divisions'))
                    k = el.find('key/fifths')
                    if k is not None: fifths = int(k.text)
                    tm = el.find('time')
                    if tm is not None and tm.find('beats') is not None:
                        beats = tm.findtext('beats')
                        meter = (sum(int(x) for x in beats.split('+')), int(tm.findtext('beat-type')))
                        self.bars[-1] = (bar_start, meter)
                        self.meters.append((pos, meter))
                    tr = el.find('transpose')
                    if tr is not None:
                        transpose = int(float(tr.findtext('chromatic') or 0)) + 12 * int(tr.findtext('octave-change') or 0)
                elif tag == 'direction':
                    off = el.find('offset')
                    at = pos + (Fr(off.text) / div if off is not None else 0)
                    self.read_direction(el, at)
                elif tag == 'sound':
                    self.read_sound(el, pos)
                elif tag == 'backup':
                    pos -= Fr(el.findtext('duration')) / div
                elif tag == 'forward':
                    pos += Fr(el.findtext('duration')) / div
                    measure_len = max(measure_len, pos - bar_start)
                elif tag == 'note':
                    is_grace = el.find('grace') is not None
                    d = Fr(el.findtext('duration') or 0) / div
                    chord = el.find('chord') is not None
                    t0 = last_start if chord else pos
                    if el.find('rest') is not None:
                        if not chord:
                            self.rests.append([t0, t0 + d]); last_start = pos; pos += d
                            measure_len = max(measure_len, pos - bar_start)
                        continue
                    p = el.find('pitch')
                    if p is None:
                        if not chord and not is_grace: last_start = pos; pos += d
                        continue
                    step, octave = p.findtext('step'), int(p.findtext('octave'))
                    alter = float(p.findtext('alter') or 0)
                    midi = 12 * (octave + 1) + STEP[step] + int(round(alter)) + transpose
                    acc = el.findtext('accidental')
                    if acc in ACC_ALTER: measure_alter[(step, octave)] = ACC_ALTER[acc]
                    elif p.find('alter') is not None: measure_alter[(step, octave)] = int(round(alter))
                    n = {'q0': t0, 'q1': t0 + d, 'midi': midi, 'voice': el.findtext('voice') or '1', 'chord': chord,
                         'step': step, 'octave': octave, 'alter': int(round(alter)), 'fifths': fifths, 'malter': dict(measure_alter)}
                    if is_grace: n['grace'] = True
                    self.read_notations(el, n)
                    # slurs
                    for sl in n.pop('_slurs', []):
                        num, typ = sl
                        if typ == 'start':
                            slur_id += 1; open_slurs[num] = slur_id
                            n['slur'] = slur_id
                        elif typ == 'stop' and num in open_slurs:
                            n['slur'] = open_slurs.pop(num)
                    if 'slur' not in n and open_slurs:
                        n['slur'] = min(open_slurs.values())
                    if is_grace:
                        graces.append(n)
                        continue
                    if graces and not chord:
                        n['graces'] = graces; graces = []
                    self.notes.append(n)
                    if not chord:
                        last_start = pos; pos += d
                        measure_len = max(measure_len, pos - bar_start)
            # a short (pickup) or overfull measure: the position is what the notes filled
            pos = bar_start + (measure_len if measure_len > 0 else Fr(meter[0] * 4, meter[1]))
        self.end = pos
        return self

    def read_sound(self, snd, at):
        if snd.get('tempo'): self.tempos.append((at, float(snd.get('tempo'))))
        if snd.get('pizzicato'): self.pizz_marks.append((at, snd.get('pizzicato') == 'yes'))
        if snd.get('dynamics') and not self._dyn_here: pass

    _dyn_here = False

    def read_direction(self, el, at):
        for dt in el.findall('direction-type'):
            for c in dt:
                if c.tag == 'dynamics':
                    for m in c:
                        name = m.text.strip() if m.tag == 'other-dynamics' and m.text else m.tag
                        self.dyn_marks.append((at, name))
                elif c.tag == 'wedge':
                    self.wedges.append((at, c.get('type'), c.get('number', '1')))
                elif c.tag == 'words' and c.text:
                    self.words.append((at, c.text.strip()))
                elif c.tag == 'metronome':
                    unit = c.findtext('beat-unit'); pm = c.findtext('per-minute')
                    if unit and pm:
                        try:
                            q = {'whole': 4, 'half': 2, 'quarter': 1, 'eighth': 0.5, '16th': 0.25, '32nd': 0.125}[unit]
                            if c.find('beat-unit-dot') is not None: q *= 1.5
                            self._metro = (at, float(re.findall(r'[\d.]+', pm)[0]) * q)
                        except (KeyError, IndexError): pass
        snd = el.find('sound')
        had_tempo = snd is not None and snd.get('tempo')
        if snd is not None: self.read_sound(snd, at)
        m = getattr(self, '_metro', None)
        if m is not None and not had_tempo: self.tempos.append(m)
        self._metro = None

    def read_notations(self, el, n):
        n['_slurs'] = []
        nh = el.findtext('notehead')
        if nh and 'diamond' in nh: n['harmonic'] = {'kind': 'natural', 'written': 'touching'}
        for tie in el.findall('tie'):
            n.setdefault('ties', set()).add(tie.get('type'))
        trem = None
        for no in el.findall('notations'):
            for c in no:
                if c.tag == 'tied': n.setdefault('ties', set()).add(c.get('type'))
                elif c.tag == 'slur': n['_slurs'].append((c.get('number', '1'), c.get('type')))
                elif c.tag == 'fermata': n['fermata'] = True
                elif c.tag == 'dynamics':
                    for m in c: n.setdefault('ndyn', []).append(m.tag)
                elif c.tag == 'articulations':
                    for a in c: n.setdefault('arts', set()).add(a.tag)
                elif c.tag == 'technical':
                    for t in c:
                        if t.tag in ('up-bow', 'down-bow'): n['bow'] = 'up' if t.tag == 'up-bow' else 'down'
                        elif t.tag == 'fingering' and t.text and t.text.strip().isdigit():
                            f = int(t.text.strip())
                            if 0 <= f <= 4: n['finger'] = f
                        elif t.tag == 'open-string': n['finger'] = 0
                        elif t.tag == 'string' and t.text: n['string_num'] = int(t.text.strip())
                        elif t.tag == 'snap-pizzicato': n['pizz'] = 'snap'
                        elif t.tag == 'harmonic':
                            h = {'kind': 'artificial' if t.find('artificial') is not None else 'natural'}
                            for w in ('touching-pitch', 'base-pitch', 'sounding-pitch'):
                                if t.find(w) is not None: h['written'] = w.split('-')[0]
                            n['harmonic'] = h
                elif c.tag == 'ornaments':
                    acc = c.findtext('accidental-mark')
                    for o in c:
                        if o.tag == 'trill-mark': n['trill'] = {'acc': acc}
                        elif o.tag == 'wavy-line' and o.get('type') == 'start' and 'trill' not in n: n['trill'] = {'acc': acc}
                        elif o.tag == 'tremolo':
                            typ = o.get('type', 'single')
                            if typ == 'single': trem = int(o.text or 3)
                        elif o.tag == 'turn' or o.tag == 'mordent': n.setdefault('orn', []).append(o.tag)
        if trem: n['tremolo'] = trem


def read_musicxml(path):
    root = strip_ns(load_xml(path))
    if root.tag == 'score-timewise': raise SystemExit('score-timewise MusicXML is not supported; export partwise')
    info = {}
    for sp in root.iter('score-part'):
        pid = sp.get('id')
        nm = sp.findtext('part-name') or pid
        inst = ' '.join(filter(None, [sp.findtext('score-instrument/instrument-name'), sp.findtext('score-instrument/instrument-sound')]))
        prog = sp.findtext('midi-instrument/midi-program')
        k = kind_of(nm) or kind_of(inst) or {'41': 'violin', '42': 'viola', '43': 'cello'}.get((prog or '').strip(), '')
        info[pid] = {'name': nm, 'kind': k}
    parts = {}
    first = True
    for part in root.iter('part'):
        pid = part.get('id')
        pr = PartReader(part, first).read()
        first = False
        nm = info.get(pid, {}).get('name', pid)
        while nm in parts: nm += "'"
        parts[nm] = {'reader': pr, 'kind': info.get(pid, {}).get('kind', '')}
    return parts


# ---------------------------------------------------------------------------------------- MusicXML -> musician notes
def upper_aux(n):
    """the trill's upper auxiliary: the next letter up with the key signature, the measure's accidentals, the mark"""
    li = LETTERS.index(n['step'])
    step2 = LETTERS[(li + 1) % 7]
    oct2 = n['octave'] + (1 if step2 == 'C' else 0)
    acc = n['trill'].get('acc')
    if acc in ACC_ALTER: alt = ACC_ALTER[acc]
    elif (step2, oct2) in n['malter']: alt = n['malter'][(step2, oct2)]
    else: alt = key_alters(n['fifths'])[step2]
    written_main = 12 * (n['octave'] + 1) + STEP[n['step']] + n['alter']
    return 12 * (oct2 + 1) + STEP[step2] + alt + (n['midi'] - written_main)


def dyn_curve(reader, end_q):
    """-> (points [(q, level)], accents {q: bump}, fp {q}) : piecewise-linear dynamic over score quarters"""
    marks = []
    accents, fps = {}, set()
    for q, name in sorted(reader.dyn_marks, key=lambda x: x[0]):
        nm = name.lower()
        if nm in DYN: marks.append((q, DYN[nm]))
        elif nm in ACCENT_DYN: accents[q] = ACCENT_DYN[nm]
        elif nm in ('fp', 'sfp', 'sfpp'): fps.add(q); marks.append((q, DYN['p'] if nm != 'sfpp' else DYN['pp']))
        elif nm in ('n', 'niente'): marks.append((q, 0.0))
    # hairpins: wedge start .. stop; cresc./dim. words .. the next mark
    pins = []
    open_w = {}
    for q, typ, num in sorted(reader.wedges, key=lambda x: x[0]):
        if typ in ('crescendo', 'diminuendo'): open_w[num] = (q, 1 if typ == 'crescendo' else -1)
        elif typ == 'stop' and num in open_w:
            a, sgn = open_w.pop(num); pins.append((a, q, sgn))
    for q, txt in reader.words:
        t = txt.lower().strip()
        if re.match(r'^(poco a poco |molto |sempre |poco )?(cresc|crescendo)\b', t) or t.startswith('cresc'):
            nxt = [m for m in marks if m[0] > q]
            pins.append((q, nxt[0][0] if nxt else q + 4, 1))
        elif re.match(r'^(poco a poco |molto |sempre |poco )?(dim|decresc|diminuendo|decrescendo)\b', t) or t.startswith(('dim', 'decresc')):
            nxt = [m for m in marks if m[0] > q]
            pins.append((q, nxt[0][0] if nxt else q + 4, -1))
    level = lambda q: ([v for m, v in marks if m <= q] or [DYN['mf']])[-1]
    pts = [(Fr(0), level(Fr(0)))]
    events = sorted([(m, 'mark', v) for m, v in marks] + [(a, 'pin', (b, s)) for a, b, s in pins], key=lambda e: (e[0], e[1] != 'mark'))
    cur = pts[0][1]
    busy_until = Fr(-1)
    for q, typ, val in events:
        if typ == 'mark':
            if q < busy_until and abs(val - cur) > 1e-9: pass
            pts.append((q, cur)); pts.append((q, val)); cur = val
        else:
            b, sgn = val
            # target: the first mark at or after the stop (within a bar), else one step
            tgt = [v for m, v in marks if b <= m <= b + 4 and (v - cur) * sgn > 0]
            v1 = tgt[0] if tgt else max(0.0, min(1.0, cur + 0.15 * sgn))
            pts.append((q, cur)); pts.append((b, v1)); cur = v1; busy_until = b
    pts.sort(key=lambda p: p[0])
    return pts, accents, fps


def curve_at(pts, q, right=True):
    """value of a piecewise-linear curve with jumps (two points at one q = before / after the jump): right=True the
    value from q on, right=False the value just before q (a note's end)"""
    q = float(q)
    xs = [float(x) for x, _ in pts]
    idx = [i for i, x in enumerate(xs) if x < q or (right and x == q)]
    if not idx: return pts[0][1]
    i = idx[-1]
    if i + 1 < len(pts) and xs[i + 1] > xs[i] and xs[i + 1] >= q:
        a, b = pts[i], pts[i + 1]
        return a[1] + (b[1] - a[1]) * (q - xs[i]) / (xs[i + 1] - xs[i])
    return pts[i][1]


def word_spans(reader):
    """text directions that switch a playing state: -> sorted [(q, key, value)]"""
    ev = []
    for q, txt in reader.words:
        t = txt.lower().replace('.', ' ').replace('é', 'e').strip()
        if re.search(r'\bpizz', t): ev.append((q, 'pizz', True))
        if re.search(r'\barco\b', t): ev.append((q, 'pizz', False))
        if re.search(r'\bsul pont|\bponticello|\bpont\b', t): ev.append((q, 'sp', 'pont'))
        if re.search(r'\bsul tasto|\bflautando|\btasto\b', t): ev.append((q, 'sp', 'tasto'))
        if re.search(r'\b(non|senza) vib', t): ev.append((q, 'vib', False))
        elif re.search(r'\b(molto )?vib(rato)?\b', t): ev.append((q, 'vib', True))
        if re.search(r'\bspicc', t): ev.append((q, 'stroke', 'spiccato'))
        if re.search(r'\bmartel', t): ev.append((q, 'stroke', 'martele'))
        if re.search(r'\bsautill', t): ev.append((q, 'stroke', 'sautille'))
        if re.search(r'\bdetache\b', t): ev.append((q, 'stroke', 'detache'))
        if re.search(r'\bcol legno', t): ev.append((q, 'warn', 'col legno (played arco)'))
        m = re.search(r'\bsul ([cgdae]|iv|iii|ii|i)\b', t)
        if m: ev.append((q, 'string', m.group(1).upper()))
        if re.search(r'\b(ord|ordinario|nat|naturale|norm|normale|modo ordinario)\b', t):
            ev += [(q, 'sp', None), (q, 'vib', None), (q, 'stroke', None), (q, 'string', None)]
    for q, on in reader.pizz_marks: ev.append((q, 'pizz', on))
    return sorted(ev, key=lambda e: e[0])


def build_notes(reader, kind, tm, s_shift):
    """-> list of musician notes (seconds), rests, warnings, directions"""
    warnings, directions = [], []
    pts, accents, fps = dyn_curve(reader, reader.end)
    states = word_spans(reader)
    for q, txt in reader.words: directions.append({'t': round(tm.sec(q) - s_shift, 4), 'text': txt})
    for q, nm in reader.dyn_marks: directions.append({'t': round(tm.sec(q) - s_shift, 4), 'dyn': nm})
    sec = lambda q: tm.sec(q) - s_shift
    # ties: merge continuations (same pitch, starting where the open note ends, same voice)
    merged = []
    open_ties = {}
    for n in sorted(reader.notes, key=lambda n: (n['q0'], n['midi'])):
        key = (n['midi'], n['voice'])
        ties = n.get('ties', set())
        if 'stop' in ties and key in open_ties and open_ties[key]['q1'] == n['q0']:
            m = open_ties[key]; m['q1'] = n['q1']; m['tied'] = m.get('tied', 1) + 1
            for k in ('slur',):
                if k not in m and k in n: m[k] = n[k]
            if n.get('trill') and not m.get('trill'): m['trill'] = n['trill']
            if 'start' not in ties: del open_ties[key]
            continue
        merged.append(n)
        if 'start' in ties: open_ties[key] = n
    # chords: notes with the same onset (in any voice) -> one note with `double`
    by_t = {}
    for n in merged: by_t.setdefault(n['q0'], []).append(n)
    out = []
    state = {'pizz': False, 'sp': None, 'vib': None, 'stroke': None, 'string': None}
    si = 0
    names = NAMES.get(kind, ['G', 'D', 'A', 'E'])
    for q0 in sorted(by_t):
        grp = sorted(by_t[q0], key=lambda n: n['midi'])
        while si < len(states) and states[si][0] <= q0:
            _, k, v = states[si]; si += 1
            if k == 'warn': warnings.append(f'{v} at {float(q0):.2f} q'); continue
            state[k] = v
        top = grp[-1]
        if len({n['q1'] for n in grp}) > 1: warnings.append(f'chord at {float(q0):.2f} q has notes of different lengths: the top note\'s length is used')
        nt = {'t0': sec(q0), 't1': sec(top['q1']), 'midi': top['midi'], 'q0': q0, 'q1': top['q1']}
        if len(grp) > 1: nt['double'] = [n['midi'] for n in grp[:-1]]
        # dynamics
        d0 = curve_at(pts, q0); d1 = curve_at(pts, top['q1'], right=False)
        nt['dyn'] = round(d0, 3)
        if abs(d1 - d0) > 0.02: nt['dynEnd'] = round(d1, 3)
        arts = set().union(*[n.get('arts', set()) for n in grp])
        ndyn = [x for n in grp for x in n.get('ndyn', [])]
        acc_bump = accents.get(q0, 0) + max([ACCENT_DYN.get(x, 0) for x in ndyn] + [0])
        if acc_bump or q0 in fps or 'fp' in ndyn or 'sfp' in ndyn: nt['accent'] = True
        if acc_bump: nt['dyn'] = round(min(1.0, d0 + acc_bump), 3)
        if q0 in fps: nt['attack'] = 'fp'
        # articulation (one primary for the bow) + flags
        slur = next((n['slur'] for n in grp if 'slur' in n), None)
        artic = None
        if 'staccatissimo' in arts or 'spiccato' in arts: artic = 'spiccato'
        elif 'detached-legato' in arts or ('staccato' in arts and 'tenuto' in arts): artic = 'portato'
        elif 'strong-accent' in arts: artic = 'marcato'
        elif 'staccato' in arts: artic = 'staccato'
        elif 'tenuto' in arts: artic = 'tenuto'
        elif 'accent' in arts or 'stress' in arts: artic = 'accent'
        if state['stroke'] and artic in (None, 'staccato', 'accent') and not slur: artic = state['stroke'] if artic != 'accent' else artic
        if 'accent' in arts and artic not in ('accent', None): nt['accent'] = True
        if artic: nt['artic'] = artic
        if slur is not None: nt['slur'] = slur
        for k in ('bow', 'finger', 'fermata'):
            v = next((n[k] for n in grp[::-1] if k in n), None)
            if v is not None: nt[k] = v
        sn = top.get('string_num')
        if sn and 1 <= sn <= 4: nt['string'] = names[4 - sn]
        elif state['string']:
            s = state['string']
            roman = {'I': 3, 'II': 2, 'III': 1, 'IV': 0}
            nt['string'] = names[roman[s]] if s in roman else s
        if state['pizz'] or top.get('pizz'): nt['pizz'] = True if top.get('pizz') != 'snap' else 'snap'
        if state['sp']: nt['sp'] = state['sp']
        if state['vib'] is not None: nt['vibrato'] = state['vib']
        if top.get('tied'): nt['tied'] = top['tied']
        # harmonics -> sounding pitch
        h = top.get('harmonic')
        if h:
            nt.update(resolve_harmonic(h, grp, kind, nt, warnings))
        if top.get('trill'):
            nt['trill'] = {'upper': upper_aux(top)}
        if top.get('orn'): warnings.append(f'ornament {top["orn"]} at {float(q0):.2f} q is not played')
        # grace notes: on the beat, each takes min(60 ms, a third of the main note), slurred to the main note
        if top.get('graces'):
            gs = top['graces']
            gd = min(0.06, (nt['t1'] - nt['t0']) / (len(gs) + 2))
            sl = nt.get('slur')
            if sl is None:
                sl = f'g{len(out)}'; nt['slur'] = sl
            t = nt['t0']
            for g in gs:
                out.append({'t0': t, 't1': t + gd, 'midi': g['midi'], 'dyn': nt['dyn'], 'slur': sl, 'grace': True,
                            **({'pizz': nt['pizz']} if 'pizz' in nt else {})})
                t += gd
            nt['t0'] = t
        # tremolo: repeated strokes
        trem = top.get('tremolo')
        if trem and not nt.get('pizz'):
            dq = top['q1'] - q0
            sub = Fr(1, 2 ** trem) if trem < 3 else None
            times = []
            if sub:
                q = q0
                while q < top['q1'] - Fr(1, 10000): times.append((q, min(q + sub, top['q1']))); q += sub
                times = [(sec(a), sec(b)) for a, b in times]
            else:
                T0, T1 = nt['t0'], nt['t1']
                k = max(2, round((T1 - T0) / UNMEASURED_TREM))
                times = [(T0 + (T1 - T0) * i / k, T0 + (T1 - T0) * (i + 1) / k) for i in range(k)]
            for i, (a, b) in enumerate(times):
                m = {kk: vv for kk, vv in nt.items() if kk not in ('t0', 't1', 'q0', 'q1', 'slur', 'dynEnd', 'tied', 'bow', 'trill')}
                m['t0'], m['t1'] = a, b
                if 'dynEnd' in nt: m['dyn'] = round(nt['dyn'] + (nt['dynEnd'] - nt['dyn']) * (a - nt['t0']) / (nt['t1'] - nt['t0']), 3)
                m['artic'] = 'detache'; m['tremolo'] = True
                if i == 0 and 'bow' in nt: m['bow'] = nt['bow']
                out.append(m)
            continue
        out.append(nt)
    for n in out:
        n.pop('q0', None); n.pop('q1', None)
        n['t0'] = round(n['t0'], 4); n['t1'] = round(n['t1'], 4)
    # overlapping notes (voices that do not start together): the earlier note ends where the next begins
    out.sort(key=lambda n: (n['t0'], n['midi']))
    for a, b in zip(out, out[1:]):
        if a['t1'] > b['t0'] + 0.01:
            warnings.append(f"overlapping notes at {a['t0']:.3f} s: the first is cut to {b['t0']:.3f} s (two voices; only same-onset chords become double stops)")
            a['t1'] = b['t0']
    rests = merge_spans([[sec(a), sec(b)] for a, b in reader.rests])
    return out, rests, warnings, directions


def resolve_harmonic(h, grp, kind, nt, warnings):
    """natural: written touching / sounding pitch -> sounding `midi` + `harmonic` {kind, touch (semitones of the node
    above the open string), partial, string}; artificial: base (lowest written) + touching (a 4th / 5th / octave above)
    -> sounding = base + 24 / 19 / 12"""
    opens = OPEN.get(kind) or OPEN['violin']
    res = {}
    if h['kind'] == 'artificial' and len(grp) >= 2:
        base, touch = grp[0]['midi'], grp[-1]['midi']
        iv = touch - base
        k = {5: 4, 7: 3, 12: 2, 4: 5}.get(iv)
        if not k:
            warnings.append(f'artificial harmonic with interval {iv}: played as the stopped base note'); return {'midi': base}
        res = {'midi': base + round(partial_semis(k)), 'harmonic': {'kind': 'artificial', 'base': base, 'touch': iv, 'partial': k}}
        res['double'] = None
        return res
    written = grp[-1]['midi']
    form = h.get('written', 'touching' if h['kind'] == 'natural' else 'sounding')
    if form == 'sounding':
        res = {'harmonic': {'kind': 'natural'}}           # the brain picks string and node
        return res
    if form == 'base':                                    # an open-string base: the touching pitch is the other chord note
        if len(grp) >= 2:
            written = grp[-1]['midi']
        else:
            return {'harmonic': {'kind': 'natural'}}
    # touching pitch: find a string and node whose node lies at `written`
    best = None
    want = nt.get('string')
    for s, op in enumerate(opens):
        for k, j in HARM_NODES:
            n = node_semis(k, j)
            if abs(op + n - written) < 0.25:
                c = j + 0.1 * k + (0 if want is None or NAMES[kind][s] == want else 10)
                if best is None or c < best[0]: best = (c, s, k, j, n)
    if not best:
        warnings.append(f'harmonic touching {written}: no node on any string; played stopped'); return {}
    _, s, k, j, n = best
    return {'midi': opens[s] + round(partial_semis(k)), 'string': NAMES[kind][s],
            'harmonic': {'kind': 'natural', 'touch': round(n, 3), 'partial': k}}


def merge_spans(sp, eps=1e-4):
    sp = sorted(sp); out = []
    for a, b in sp:
        if out and a <= out[-1][1] + eps: out[-1][1] = max(out[-1][1], b)
        else: out.append([a, b])
    return [[round(a, 4), round(b, 4)] for a, b in out]


# ------------------------------------------------------------------------------------------------------------ MIDI
def vlq(data, i):
    v = 0
    while True:
        b = data[i]; i += 1; v = (v << 7) | (b & 0x7F)
        if not b & 0x80: return v, i


def read_midi_file(path):
    with open(path, 'rb') as f: data = f.read()
    if data[:4] != b'MThd': raise SystemExit('not a MIDI file')
    hl = struct.unpack('>I', data[4:8])[0]
    fmt, ntr, tpb = struct.unpack('>HHH', data[8:14])
    if tpb & 0x8000: raise SystemExit('SMPTE time division is not supported')
    i = 8 + hl; tracks = []
    while i < len(data) and len(tracks) < ntr:
        if data[i:i + 4] != b'MTrk': break
        ln = struct.unpack('>I', data[i + 4:i + 8])[0]
        tracks.append(data[i + 8:i + 8 + ln]); i += 8 + ln
    out = []
    for tr in tracks:
        ev, j, tick, run = [], 0, 0, None
        while j < len(tr):
            dt, j = vlq(tr, j); tick += dt
            st = tr[j]
            if st == 0xFF:
                typ = tr[j + 1]; ln, j = vlq(tr, j + 2); ev.append((tick, 'meta', typ, tr[j:j + ln])); j += ln
            elif st in (0xF0, 0xF7):
                ln, j = vlq(tr, j + 1); j += ln
            else:
                if st & 0x80: run = st; j += 1
                hi, ch = run & 0xF0, run & 0x0F
                nb = 1 if hi in (0xC0, 0xD0) else 2
                d = tr[j:j + nb]; j += nb
                ev.append((tick, hi, ch, bytes(d)))
        out.append(ev)
    return tpb, out


def read_midi(path):
    tpb, tracks = read_midi_file(path)
    tempo, meters, parts = [], [], {}
    for ti, ev in enumerate(tracks):
        name, prog, on, notes, cc11, texts = f'track{ti}', {}, {}, [], {}, []
        for tick, typ, a, b in ev:
            q = Fr(tick, tpb)
            if typ == 'meta':
                if a == 0x51: tempo.append((q, 60e6 / int.from_bytes(b, 'big')))
                elif a == 0x58: meters.append((q, (b[0], 2 ** b[1])))
                elif a == 0x03: name = b.decode('latin-1').strip() or name
                elif a in (0x01, 0x06): texts.append((q, b.decode('latin-1').strip()))
            elif typ == 0xC0: prog[a] = b[0]; texts.append((q, '__prog', b[0]))
            elif typ == 0xB0 and b[0] == 11: cc11.setdefault(a, []).append((q, b[1] / 127))
            elif typ == 0x90 and b[1] > 0: on[(a, b[0])] = (q, b[1], prog.get(a))
            elif typ in (0x80, 0x90) and (a, b[0]) in on:
                q0, vel, pg = on.pop((a, b[0])); notes.append({'q0': q0, 'q1': q, 'midi': b[0], 'vel': vel, 'prog': pg, 'ch': a})
        if notes:
            progs = [n['prog'] for n in notes if n['prog'] is not None]
            gm = {40: 'violin', 41: 'viola', 42: 'cello'}
            k = kind_of(name) or next((gm[p] for p in progs if p in gm), '')
            nm = name
            while nm in parts: nm += "'"
            parts[nm] = {'notes': sorted(notes, key=lambda n: (n['q0'], n['midi'])), 'kind': k, 'cc11': cc11, 'texts': texts}
    return tpb, sorted(tempo) or [(Fr(0), 120.0)], sorted(meters) or [(Fr(0), (4, 4))], parts


VEL_DYN = [(16, 0.05), (33, 0.15), (49, 0.3), (64, 0.45), (80, 0.6), (96, 0.75), (112, 0.9), (127, 1.0)]


def vel_to_dyn(v):
    if v <= VEL_DYN[0][0]: return VEL_DYN[0][1]
    for (a, x), (b, y) in zip(VEL_DYN, VEL_DYN[1:]):
        if v <= b: return x + (y - x) * (v - a) / (b - a)
    return 1.0


def dyn_to_vel(d):
    if d <= VEL_DYN[0][1]: return VEL_DYN[0][0]
    for (a, x), (b, y) in zip(VEL_DYN, VEL_DYN[1:]):
        if d <= y: return int(round(a + (b - a) * (d - x) / (y - x)))
    return 127


def midi_notes(part, tm, s_shift):
    cc = part['cc11']
    def expr(ch, q):
        pts = cc.get(ch)
        if not pts: return 1.0
        v = 1.0
        for x, y in pts:
            if x <= q: v = y
            else: break
        return v
    pizz_prog = None
    out = []
    by_t = {}
    for n in part['notes']: by_t.setdefault(n['q0'], []).append(n)
    texts = sorted([t for t in part['texts'] if t[1] != '__prog'], key=lambda t: t[0])
    for q0 in sorted(by_t):
        grp = sorted(by_t[q0], key=lambda n: n['midi'])
        top = grp[-1]
        e0, e1 = expr(top['ch'], q0), expr(top['ch'], top['q1'] - Fr(1, 960))
        base = vel_to_dyn(top['vel'])
        nt = {'t0': round(tm.sec(q0) - s_shift, 4), 't1': round(tm.sec(top['q1']) - s_shift, 4), 'midi': top['midi'],
              'dyn': round(base * e0 if e0 < 1 else base, 3)}
        if abs(e1 - e0) > 0.02: nt['dynEnd'] = round(base * e1, 3)
        if len(grp) > 1: nt['double'] = [n['midi'] for n in grp[:-1]]
        txt = [t for q, t in texts if q <= q0]
        last = next((t.lower() for t in reversed(txt) if t.lower().startswith(('pizz', 'arco'))), None)
        if top['prog'] == 45 or (last and last.startswith('pizz')): nt['pizz'] = True
        out.append(nt)
    return out


def write_midi(score, path, tpb=480):
    """musician score -> SMF type 1: tempo map, time signatures, one track per player (name, program; pizz notes switch to
    program 45 and back), velocity from dyn, CC11 ramps for dynEnd, text events pizz. / arco."""
    tm = TempoMap([(t[2], t[1]) for t in score.get('tempos', [[0, score.get('tempo', 120), 0]])])
    s_shift = score.get('source', {}).get('shift_s', 0.0)
    tick = lambda s: int(round(tm.quarters(s + s_shift) * tpb))
    def vl(v):
        b = [v & 0x7F]; v >>= 7
        while v: b.insert(0, (v & 0x7F) | 0x80); v >>= 7
        return bytes(b)
    def track(events):
        events.sort(key=lambda e: (e[0], e[1]))
        out, last = b'', 0
        for t, _, data in events: out += vl(max(0, t - last)) + data; last = max(last, t)
        out += b'\x00\xff\x2f\x00'
        return b'MTrk' + struct.pack('>I', len(out)) + out
    conductor = []
    for t_s, bpm, q in score.get('tempos', []):
        us = int(round(60e6 / bpm)); conductor.append((int(round(q * tpb)), 0, b'\xff\x51\x03' + us.to_bytes(3, 'big')))
    for t_s, n, d, q in score.get('meters', []):
        conductor.append((int(round(q * tpb)), 0, bytes([0xFF, 0x58, 4, n, int(math.log2(d)), 24, 8])))
    trks = [track(conductor)]
    progs = {'violin': 40, 'viola': 41, 'cello': 42}
    for ch, (name, p) in enumerate(score['players'].items()):
        ev = [(0, 0, b'\xff\x03' + vl(len(name.encode())) + name.encode())]
        base = progs.get(p['instrument'], 40)
        cur = None
        for n in p['notes']:
            a, b = tick(n['t0']), tick(n['t1'])
            want = 45 if n.get('pizz') else base
            if want != cur:
                ev.append((a, 1, bytes([0xC0 | ch, want])))
                txt = b'pizz.' if want == 45 else b'arco'
                if cur is not None or want == 45: ev.append((a, 1, b'\xff\x01' + vl(len(txt)) + txt))
                cur = want
            d0 = n.get('dyn', 0.6); d0 = d0 if isinstance(d0, (int, float)) else DYN.get(d0, 0.6)
            if 'dynEnd' in n:
                peak = max(d0, n['dynEnd'])
                vel = dyn_to_vel(peak)
                steps = max(2, min(40, (b - a) // (tpb // 8)))
                for i in range(steps + 1):
                    x = i / steps; dd = d0 + (n['dynEnd'] - d0) * x
                    ev.append((a + int((b - a - 2) * x), 2, bytes([0xB0 | ch, 11, max(0, min(127, int(round(127 * dd / peak))))])))
            else:
                vel = dyn_to_vel(d0)
                ev.append((a, 2, bytes([0xB0 | ch, 11, 127])))
            for m in [n['midi']] + list(n.get('double') or []):
                ev.append((a, 3, bytes([0x90 | ch, m, max(1, vel)])))
                ev.append((b, 0, bytes([0x80 | ch, m, 0])))
        trks.append(track(ev))
    hdr = b'MThd' + struct.pack('>IHHH', 6, 1, len(trks), tpb)
    with open(path, 'wb') as f: f.write(hdr + b''.join(trks))


# ------------------------------------------------------------------------------------------------- metre / players
def bar_info(bars, q):
    """-> (bar number 1-based, beats from the barline in the metre's unit, beats in the bar, beat unit)"""
    i = 0
    while i + 1 < len(bars) and bars[i + 1][0] <= q: i += 1
    b0, (num, den) = bars[i]
    return i + 1, float((q - b0) * Fr(den, 4)), num, den


def match_parts(parts, mapping):
    """part name -> player (same rules as tools/train3d/score_notes.py)"""
    sys.path.insert(0, os.path.join(REPO, 'tools', 'train3d'))
    try:
        from score_notes import match_parts as mp
    finally:
        sys.path.pop(0)
    named = {}
    for pn, p in parts.items():
        k = p.get('kind', '')
        named[pn if (kind_of(pn) or not k) else f'{pn} {k}'] = pn
    m = mp(list(named), mapping)
    return {who: named[pn] for who, pn in m.items()}


def align(players, events_path):
    import numpy as np
    ev = json.load(open(events_path)); T = ev['duration']
    raw = {w: p['notes'] for w, p in players.items() if w in ev['players']}
    bc = {w: np.array(sorted(t for K in ev['players'][w]['turns'] for t, _ in K)) for w in raw}
    best = (-1, 1.0, 0.0)
    for scale in np.arange(0.85, 1.1501, 0.0025):
        for off in np.arange(-4.0, 4.0001, 0.01):
            hit = 0
            for w, ns in raw.items():
                x = np.array([n['t0'] for n in ns]) * scale + off
                x = x[(x >= 0) & (x <= T)]
                if not len(x) or not len(bc[w]): continue
                j = np.searchsorted(bc[w], x).clip(1, len(bc[w]) - 1)
                d = np.minimum(np.abs(bc[w][j] - x), np.abs(bc[w][j - 1] - x))
                hit += int((d < 0.04).sum())
            if hit > best[0]: best = (hit, float(scale), float(off))
    _, scale, off = best
    snapped = 0
    for w, p in players.items():
        b = bc.get(w, np.array([]))
        for n in p['notes']:
            t0, t1 = n['t0'] * scale + off, n['t1'] * scale + off
            if len(b):
                j = int(np.argmin(np.abs(b - t0)))
                if abs(b[j] - t0) < 0.06: t1 += b[j] - t0; t0 = float(b[j]); snapped += 1
            n['t0'], n['t1'] = round(t0, 4), round(t1, 4)
        p['rests'] = [[round(a * scale + off, 4), round(c * scale + off, 4)] for a, c in p.get('rests', [])]
    return dict(scale=scale, offset=off, onsets_within_40ms=best[0], snapped=snapped,
                onsets=int(sum(len(v) for v in raw.values())), events=os.path.relpath(events_path, REPO).replace('\\', '/'))


# ------------------------------------------------------------------------------------------------------------- main
def import_score(path, mapping='', offset=0.0, bar=1, last_bar=None, bpm=None):
    ext = path.lower()
    warnings = []
    players = {}
    if ext.endswith(('.mid', '.midi')):
        tpb, tempo, meters, parts = read_midi(path)
        if bpm: tempo = [(Fr(0), bpm)]
        tm = TempoMap(tempo)
        # bars from the time signatures
        bars, q, mi = [], Fr(0), 0
        end = max((n['q1'] for p in parts.values() for n in p['notes']), default=Fr(0))
        while q <= end:
            while mi + 1 < len(meters) and meters[mi + 1][0] <= q: mi += 1
            bars.append((q, meters[mi][1])); q += Fr(meters[mi][1][0] * 4, meters[mi][1][1])
        b0 = bars[bar - 1][0] if 0 < bar <= len(bars) else Fr(0)
        s_shift = tm.sec(b0) - offset
        who = match_parts(parts, mapping)
        for w, pn in who.items():
            p = parts[pn]
            notes = midi_notes(p, tm, s_shift)
            players[w] = {'instrument': p['kind'] or KIND_OF_PLAYER.get(w, 'violin'), 'part': pn, 'notes': notes, 'rests': gaps(notes)}
        q_of = lambda t: tm.quarters(t + s_shift)
        src = 'midi'
    else:
        parts = read_musicxml(path)
        first = next(iter(parts.values()))['reader']
        tempo = [(q, b) for q, b in first.tempos] or [(Fr(0), 120.0)]
        for p in parts.values():
            for q, b in p['reader'].tempos:
                if (q, b) not in tempo and not any(abs(float(q - x)) < 1e-9 for x, _ in tempo): tempo.append((q, b))
        if bpm: tempo = [(Fr(0), bpm)]
        tm = TempoMap(tempo)
        bars = first.bars
        b0 = bars[bar - 1][0] if 0 < bar <= len(bars) else Fr(0)
        s_shift = tm.sec(b0) - offset
        who = match_parts(parts, mapping)
        for w, pn in who.items():
            p = parts[pn]
            kind = p['kind'] or KIND_OF_PLAYER.get(w, 'violin')
            notes, rests, warn, dirs = build_notes(p['reader'], kind, tm, s_shift)
            warnings += [f'{w}: {x}' for x in warn]
            players[w] = {'instrument': kind, 'part': pn, 'notes': notes, 'rests': rests, 'directions': sorted(dirs, key=lambda d: d['t'])}
        q_of = lambda t: tm.quarters(t + s_shift)
        meters = [(q, m) for q, m in first.meters] or [(Fr(0), (4, 4))]
        src = 'musicxml'
    # bar range
    if last_bar and last_bar < len(bars):
        t_end = tm.sec(bars[last_bar][0]) - s_shift
        for p in players.values():
            p['notes'] = [n for n in p['notes'] if n['t0'] < t_end - 1e-6]
            for n in p['notes']: n['t1'] = min(n['t1'], round(t_end, 4))
    t_start = tm.sec(b0) - s_shift
    for p in players.values():
        p['notes'] = [n for n in p['notes'] if n['t1'] > 0 and n['t0'] >= t_start - 1e-6]
        p['rests'] = [r for r in p.get('rests', []) if r[1] > t_start + 1e-6]
        for n in p['notes']:
            q = Fr(q_of(n['t0'])).limit_denominator(9600)
            bn, ib, nb, den = bar_info(bars, q)
            n['bar'] = bn; n['inBar'] = round(ib, 4); n['barBeats'] = nb
            if den != 4: n['beatUnit'] = den
            bpm_q = [bb for qq, bb in tm.t if qq <= float(q) + 1e-9][-1]
            n['beatSec'] = round(60 / bpm_q * 4 / den, 5)       # one beat of the metre at this note (s)
            if n.get('double') is None: n.pop('double', None)
    tempos = [[round(tm.sec(q) - s_shift, 4), round(b, 3), float(q)] for q, b in tm.t]
    first_m = meters[0][1]
    score = {
        'format': 'musician-score', 'version': 2,
        'source': {'file': os.path.basename(path), 'kind': src, 'bar': bar, 'offset': offset, 'shift_s': round(s_shift, 6)},
        'tempo': round([b for q, b in tm.t if q <= float(b0) + 1e-9][-1], 3),
        'tempos': tempos,
        'meter': [first_m[0], first_m[1]],
        'meters': [[round(tm.sec(q) - s_shift, 4), m[0], m[1], float(q)] for q, m in meters],
        'offset': round(tm.sec(b0) - s_shift, 4),
        'bars': [round(tm.sec(q) - s_shift, 4) for q, _ in bars],
        'players': players,
        'warnings': warnings,
    }
    return score


def gaps(notes, min_gap=0.05):
    out, end = [], 0.0
    for n in sorted(notes, key=lambda n: n['t0']):
        if n['t0'] - end > min_gap: out.append([round(end, 4), n['t0']])
        end = max(end, n['t1'])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('score')
    ap.add_argument('--out', default=None)
    ap.add_argument('--map', default='')
    ap.add_argument('--offset', type=float, default=0.0)
    ap.add_argument('--bar', type=int, default=1)
    ap.add_argument('--bars', type=int, default=None, help='last bar to include')
    ap.add_argument('--bpm', type=float, default=None)
    ap.add_argument('--align', action='store_true')
    ap.add_argument('--events', default=os.path.join(REPO, 'public/train/quartet3d/procplay.json'))
    ap.add_argument('--write-midi', default=None)
    a = ap.parse_args()
    score = import_score(a.score, a.map, a.offset, a.bar, a.bars, a.bpm)
    if a.align:
        score['alignment'] = align(score['players'], a.events)
        print('alignment', score['alignment'])
    out = a.out or os.path.join('T:/unreal/musician/brain/scores', os.path.splitext(os.path.basename(a.score))[0] + '.json')
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, 'w') as f: json.dump(score, f, indent=1)
    for w, p in score['players'].items():
        print(f"{w} ({p['instrument']}, part '{p['part']}'): {len(p['notes'])} notes")
    for w in score['warnings']: print('warning:', w)
    print('wrote', out)
    if a.write_midi:
        write_midi(score, a.write_midi); print('wrote', a.write_midi)


if __name__ == '__main__':
    main()
