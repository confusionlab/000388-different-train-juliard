"""Writes markings_test.musicxml (+ .mxl): a small self-made violin + cello score that contains every marking the
importer (tools/musician/score_import.py) reads, for its tests. Not music: a checklist in notes.

    python tools/musician/scores/test/make_test_musicxml.py

Divisions 4 per quarter. Violin I (key G major, 1 sharp), Violoncello. Bars:
  1 (4/4, q = 96)  vn: p, D5 down-bow fingered 2 on the A string (string 2), slur E5-F#5 (crescendo wedge to f over bars 1-2),
                      G5 staccato        vc: p, G2 with a hairpin < inside the note (wedge start + stop within the half note)
                                             -> mf, then a D3+A3 double stop
  2                vn: f, A5 accent, B5 tenuto, C6 marcato (strong-accent), A5 portato (detached-legato) up-bow
                   vc: rest 2, pizz (sound pizzicato=yes) D3, A3
  3 (3/4)          vn: words "pizz." G4, D5; words "arco" + sfz B4 (tie start)
                   vc: arco (sound pizzicato=no): natural harmonic: technical harmonic natural + touching-pitch G3 (on the
                       C string? no: G3 is the 4th node of the D string? -> the importer picks the lowest node), half rest
  4 (3/4)          vn: B4 (tie stop), trill-mark with accidental-mark sharp on C5 (half): upper = D#5... in G major the
                       upper of C5 is D5; the sharp makes it D#5
                   vc: fp on C3 (dotted half)
  5 (6/8, q = 120) vn: diamond-notehead natural harmonic G4 (touching; D string 4th node -> sounds D6), artificial harmonic
                       E4 base + A4 touching (sounds E6), dim wedge, grace note F#5 before G5, staccatissimo G5
                   vc: "sul G" + slur: B2 C3 D3 (quarter-eighth...), "non vib." on E3 dotted quarter
  6 (6/8)          vn: words "sul pont." tremolo (3 strokes) D5 dotted half -> repeated strokes; "ord."
                   vc: words "spicc." 6 eighths G2 A2 B2 C3 D3 E3, then the end
"""
import os, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DIV = 4
TYPES = {1: '16th', 2: 'eighth', 3: 'eighth', 4: 'quarter', 6: 'quarter', 8: 'half', 12: 'half', 16: 'whole'}


def pitch(name):
    step = name[0]; rest = name[1:]
    alter = 0
    while rest and rest[0] in '#b':
        alter += 1 if rest[0] == '#' else -1; rest = rest[1:]
    return step, alter, int(rest)


def note(name, dur, chord=False, tie=None, notations='', extra='', grace=False, notehead=None, voice=1):
    if name == 'R':
        return f'<note><rest/><duration>{dur}</duration><voice>{voice}</voice><type>{TYPES.get(dur, "quarter")}</type></note>'
    step, alter, octv = pitch(name)
    x = '<note>'
    if grace: x += '<grace slash="yes"/>'
    if chord: x += '<chord/>'
    x += f'<pitch><step>{step}</step>' + (f'<alter>{alter}</alter>' if alter else '') + f'<octave>{octv}</octave></pitch>'
    if not grace: x += f'<duration>{dur}</duration>'
    if tie: x += f'<tie type="{tie}"/>'
    x += f'<voice>{voice}</voice><type>{TYPES.get(dur, "quarter") if not grace else "eighth"}</type>'
    if dur in (3, 6, 12): x += '<dot/>'
    if notehead: x += f'<notehead>{notehead}</notehead>'
    x += extra
    nots = notations + (f'<tied type="{tie}"/>' if tie else '')
    if nots: x += f'<notations>{nots}</notations>'
    return x + '</note>'


def dyn(d, offset=None): return f'<direction placement="below"><direction-type><dynamics><{d}/></dynamics></direction-type>{f"<offset>{offset}</offset>" if offset else ""}</direction>'
def wedge(t, number=1): return f'<direction><direction-type><wedge type="{t}" number="{number}"/></direction-type></direction>'
def words(w): return f'<direction><direction-type><words>{w}</words></direction-type></direction>'
def tempo(bpm): return f'<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>{bpm}</per-minute></metronome></direction-type><sound tempo="{bpm}"/></direction>'
def sound(**kw): return '<direction><direction-type><words></words></direction-type><sound ' + ' '.join(f'{k}="{v}"' for k, v in kw.items()) + '/></direction>'
def art(*a): return '<articulations>' + ''.join(f'<{x}/>' for x in a) + '</articulations>'
def tech(*a): return '<technical>' + ''.join(a) + '</technical>'
def slur(t, n=1): return f'<slur type="{t}" number="{n}"/>'
def attrs(beats=None, beat_type=None, fifths=None, clef=None, div=False):
    x = '<attributes>'
    if div: x += f'<divisions>{DIV}</divisions>'
    if fifths is not None: x += f'<key><fifths>{fifths}</fifths></key>'
    if beats: x += f'<time><beats>{beats}</beats><beat-type>{beat_type}</beat-type></time>'
    if clef: x += f'<clef><sign>{clef[0]}</sign><line>{clef[1]}</line></clef>'
    return x + '</attributes>'


def violin():
    m = []
    m.append(attrs(4, 4, 1, ('G', 2), div=True) + tempo(96) + dyn('p')
             + note('D5', 4, notations=tech('<down-bow/>', '<fingering>2</fingering>', '<string>2</string>'))
             + wedge('crescendo')
             + note('E5', 4, notations=slur('start')) + note('F#5', 4, notations=slur('stop'))
             + note('G5', 4, notations=art('staccato')))
    m.append(wedge('stop') + dyn('f')
             + note('A5', 4, notations=art('accent')) + note('B5', 4, notations=art('tenuto'))
             + note('C6', 4, notations=art('strong-accent')) + note('A5', 4, notations=art('detached-legato') + tech('<up-bow/>')))
    m.append(attrs(3, 4) + words('pizz.') + note('G4', 4) + note('D5', 4)
             + words('arco') + dyn('sfz') + note('B4', 4, tie='start'))
    m.append(note('B4', 4, tie='stop')
             + note('C5', 8, notations='<ornaments><trill-mark/><accidental-mark>sharp</accidental-mark></ornaments>'))
    m.append(attrs(6, 8) + tempo(120)
             + note('G4', 6, notehead='diamond')
             + note('E4', 2, notations=tech('<harmonic><artificial/><base-pitch/></harmonic>'))
             + note('A4', 2, chord=True, notehead='diamond', notations=tech('<harmonic><artificial/><touching-pitch/></harmonic>'))
             + wedge('diminuendo')
             + note('F#5', 0, grace=True)
             + note('G5', 2, notations=art('staccatissimo'))
             + note('A5', 2) + wedge('stop') + dyn('pp'))
    m.append(words('sul pont.')
             + note('D5', 12, notations='<ornaments><tremolo type="single">3</tremolo></ornaments>')
             + words('ord.'))
    return m


def cello():
    m = []
    m.append(attrs(4, 4, 1, ('F', 4), div=True) + dyn('p')
             + wedge('crescendo') + note('G2', 8) + wedge('stop') + dyn('mf', offset=0)
             + note('D3', 8) + note('A3', 8, chord=True))
    m.append(note('R', 8) + sound(pizzicato='yes') + note('D3', 4) + note('A3', 4))
    m.append(attrs(3, 4) + sound(pizzicato='no')
             + note('G3', 4, notations=tech('<harmonic><natural/><touching-pitch/></harmonic>'))
             + note('R', 8))
    m.append(dyn('fp') + note('C3', 12))
    m.append(attrs(6, 8) + words('sul G')
             + note('B2', 4, notations=slur('start')) + note('C3', 2) + note('D3', 4) + note('E3', 2, notations=slur('stop')))
    m[-1] = m[-1].replace(note('E3', 2, notations=slur('stop')), '')
    m[-1] += words('non vib.') + note('E3', 2, notations=slur('stop'))
    m.append(words('spicc.') + ''.join(note(n, 2) for n in ['G2', 'A2', 'B2', 'C3', 'D3', 'E3']))
    return m


def score():
    parts = [('P1', 'Violin I', 41, violin()), ('P2', 'Violoncello', 43, cello())]
    x = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n'
    x += '<score-partwise version="4.0"><work><work-title>Markings test</work-title></work><part-list>'
    for pid, nm, prog, _ in parts:
        x += f'<score-part id="{pid}"><part-name>{nm}</part-name><score-instrument id="{pid}-I1"><instrument-name>{nm}</instrument-name></score-instrument><midi-instrument id="{pid}-I1"><midi-program>{prog}</midi-program></midi-instrument></score-part>'
    x += '</part-list>'
    for pid, nm, prog, ms in parts:
        x += f'<part id="{pid}">' + ''.join(f'<measure number="{i + 1}">{m}</measure>' for i, m in enumerate(ms)) + '</part>'
    return x + '</score-partwise>\n'


def main():
    xml = score()
    p = os.path.join(HERE, 'markings_test.musicxml')
    open(p, 'w', encoding='utf-8').write(xml)
    z = zipfile.ZipFile(os.path.join(HERE, 'markings_test.mxl'), 'w', zipfile.ZIP_DEFLATED)
    z.writestr('META-INF/container.xml', '<?xml version="1.0" encoding="UTF-8"?><container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
    z.writestr('score.xml', xml)
    z.close()
    print('wrote', p, 'and .mxl')


if __name__ == '__main__':
    main()
