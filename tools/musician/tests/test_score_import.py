"""Tests of tools/musician/score_import.py on the self-made markings score (tools/musician/scores/test/).
    python -m unittest tools/musician/tests/test_score_import.py      (also run from node --test via score_import.test.mjs)
"""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import score_import as si  # noqa: E402

TEST = os.path.join(os.path.dirname(HERE), 'scores', 'test')
XML = os.path.join(TEST, 'markings_test.musicxml')
MXL = os.path.join(TEST, 'markings_test.mxl')


def at(notes, t0):
    return next(n for n in notes if abs(n['t0'] - t0) < 1e-3)


class MusicXML(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = si.import_score(XML)
        cls.vn = cls.s['players']['violin_left']['notes']
        cls.vc = cls.s['players']['cellist']['notes']

    def test_parts_and_tempo(self):
        s = self.s
        self.assertEqual(s['players']['violin_left']['instrument'], 'violin')
        self.assertEqual(s['players']['cellist']['instrument'], 'cello')
        self.assertEqual(s['tempos'], [[0.0, 96.0, 0.0], [8.75, 120.0, 14.0]])
        self.assertEqual([m[1:3] for m in s['meters']], [[4, 4], [3, 4], [6, 8]])
        self.assertEqual(s['bars'][:5], [0.0, 2.5, 5.0, 6.875, 8.75])
        self.assertEqual(s['warnings'], [])

    def test_bowing_fingering_string(self):
        n = self.vn[0]
        self.assertEqual((n['midi'], n['bow'], n['finger'], n['string']), (74, 'down', 2, 'A'))
        self.assertEqual(at(self.vn, 4.375)['bow'], 'up')

    def test_dynamics_and_hairpins(self):
        self.assertEqual(self.vn[0]['dyn'], 0.3)
        self.assertAlmostEqual(self.vn[1]['dynEnd'], 0.45, places=3)       # crescendo p -> f over 4 quarters
        self.assertAlmostEqual(self.vn[3]['dynEnd'], 0.75, places=3)
        g2 = self.vc[0]                                                    # a hairpin inside one note
        self.assertEqual((g2['dyn'], g2['dynEnd']), (0.3, 0.6))
        b4 = at(self.vn, 6.25)                                             # sfz
        self.assertTrue(b4['accent']); self.assertAlmostEqual(b4['dyn'], 0.85)
        c3 = at(self.vc, 6.875)                                            # fp
        self.assertEqual((c3['attack'], c3['dyn']), ('fp', 0.3))
        self.assertAlmostEqual(at(self.vn, 10.0)['dynEnd'], 0.15, places=3)  # diminuendo to pp

    def test_slurs_ties_articulations(self):
        self.assertEqual(self.vn[1]['slur'], self.vn[2]['slur'])
        self.assertNotIn('slur', self.vn[3])
        arts = {n['t0']: n.get('artic') for n in self.vn[:8]}
        self.assertEqual(list(arts.values()), [None, None, None, 'staccato', 'accent', 'tenuto', 'marcato', 'portato'])
        b4 = at(self.vn, 6.25)
        self.assertEqual((b4['t1'], b4['tied']), (7.5, 2))                 # tied over the barline: one note
        self.assertEqual(at(self.vn, 9.81)['artic'], 'spiccato')           # staccatissimo

    def test_pizz_arco(self):
        self.assertTrue(at(self.vn, 5.0)['pizz']); self.assertTrue(at(self.vn, 5.625)['pizz'])
        self.assertNotIn('pizz', at(self.vn, 6.25))
        self.assertTrue(at(self.vc, 3.75)['pizz']); self.assertNotIn('pizz', at(self.vc, 5.0))

    def test_harmonics(self):
        h = at(self.vn, 8.75)                                              # diamond notehead G4: octave harmonic on G
        self.assertEqual((h['midi'], h['string'], h['harmonic']['partial']), (67, 'G', 2))
        a = at(self.vn, 9.5)                                               # artificial: E4 + A4 -> E6
        self.assertEqual((a['midi'], a['harmonic']['kind'], a['harmonic']['base']), (88, 'artificial', 64))
        self.assertNotIn('double', a)
        c = at(self.vc, 5.0)
        self.assertEqual((c['midi'], c['harmonic']['kind']), (55, 'natural'))

    def test_trill_grace_tremolo(self):
        self.assertEqual(at(self.vn, 7.5)['trill'], {'upper': 75})         # C5, accidental-mark sharp: D#5
        g = at(self.vn, 9.75)
        self.assertTrue(g['grace']); self.assertEqual(g['slur'], at(self.vn, 9.81)['slur'])
        trem = [n for n in self.vn if n.get('tremolo')]
        self.assertGreater(len(trem), 10)
        self.assertTrue(all(n['sp'] == 'pont' and n['midi'] == 74 for n in trem))
        self.assertAlmostEqual(trem[-1]['t1'], 11.75, places=3)

    def test_words(self):
        sulg = [n for n in self.vc if n['t0'] >= 8.75]
        self.assertTrue(all(n['string'] == 'G' for n in sulg))
        self.assertFalse(at(self.vc, 10.0)['vibrato'])
        self.assertEqual(at(self.vc, 10.25)['artic'], 'spiccato')

    def test_metre_fields(self):
        n = at(self.vc, 9.5)
        self.assertEqual((n['bar'], n['inBar'], n['barBeats'], n['beatUnit']), (5, 3.0, 6, 8))

    def test_mxl_equals_xml(self):
        self.assertEqual(si.import_score(MXL)['players'], self.s['players'])

    def test_bar_range_and_offset(self):
        s = si.import_score(XML, bar=3, last_bar=4, offset=10.0)
        vn = s['players']['violin_left']['notes']
        self.assertAlmostEqual(vn[0]['t0'], 10.0, places=3)
        self.assertEqual(vn[0]['bar'], 3)
        self.assertTrue(all(n['bar'] in (3, 4) for n in vn))


class MidiRoundTrip(unittest.TestCase):
    def test_round_trip(self):
        a = si.import_score(XML)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'rt.mid')
            si.write_midi(a, p)
            b = si.import_score(p)
        self.assertEqual(b['tempos'], a['tempos'])
        self.assertEqual([m[1:3] for m in b['meters']], [m[1:3] for m in a['meters']])
        for w in a['players']:
            A, B = a['players'][w]['notes'], b['players'][w]['notes']
            self.assertEqual(len(A), len(B), w)
            self.assertEqual(b['players'][w]['instrument'], a['players'][w]['instrument'])
            for x, y in zip(A, B):
                for k in ('t0', 't1'): self.assertAlmostEqual(x[k], y[k], delta=0.002)
                self.assertEqual(x['midi'], y['midi'])
                self.assertAlmostEqual(x['dyn'], y['dyn'], delta=0.03)
                self.assertAlmostEqual(x.get('dynEnd', x['dyn']), y.get('dynEnd', y['dyn']), delta=0.03)
                self.assertEqual(bool(x.get('pizz')), bool(y.get('pizz')))
                self.assertEqual(x.get('double'), y.get('double'))
                self.assertEqual(x['bar'], y['bar'])


if __name__ == '__main__':
    unittest.main()
