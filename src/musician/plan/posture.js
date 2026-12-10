// Posture over time: when the violin / viola goes down to rest position and comes back up, and what the cellist does in
// rests ("ready"). Pure.
//
// Seated orchestral and chamber practice. No measured study exists (round-2 search); the one written source found is an
// orchestral-etiquette guide (Eastman School of Music, Institute for Music Leadership, "Jedi Orchestral Skills"): "bring
// instrument up calmly a bar early", "bring bow up one beat before entrance, in rhythm", and for pizzicato entrances
// "bring right hand up two or three beats early". So the instrument is up a bar before the entry (upLead = one bar of
// the entry's metre and tempo, 1.2-3 s), the bow over the string one beat before (tracks.js). The rest position itself
// (on the lap / thigh) is common practice, not from a source. The other numbers are parameters:
//  * Violin / viola: in a rest of a few seconds the instrument stays up; the bow is lifted off the string and held just above
//    it, or brought a little away. In a long rest (here >= 7 s of silence) the player lowers the instrument to REST
//    POSITION: the violin comes off the shoulder and rests on the left thigh / lap, held by the neck in the left hand
//    (scroll up and forward), the bow in the right hand, its tip down / resting on the right thigh. They lower it about
//    0.8-1.5 s after the last note has finished ringing (the bow lifts first) and bring it back up early: in position about
//    one bar (here >= 1.6 s) before the entry, chin settled, then the bow is set on the string in the last ~0.5 s with the
//    left hand already in place for the first note.
//  * Cello: the cello stays between the knees and (as the user requires) the left hand stays on the neck. In a rest the
//    player relaxes into READY: fingers lifted and loose over the string, the hand resting at its position; the bow lifts
//    off the string; in a long rest (>= 7 s) the bow arm comes down and the bow rests on the right thigh, coming back up
//    1.2 s before the entry.
// `posture.mode` is the target state; `blend` goes 1 (playing) -> 0 (rest / ready) with min-jerk timing.

export const POSTURE = {
  restMin: 7.0,          // silence (s) after which a violin / viola goes to rest position (cello: bow to the thigh)
  downDelay: 0.9,        // after the last note ends, the instrument starts down after this (s)
  downDur: 1.3,          // lowering takes (s)
  upDur: 1.4,            // raising takes (s)
  upLead: 1.7,           // in playing position this long before the entry (s): about a bar at moderate tempo
  bowSet: 0.5,           // the bow lands on the string this long before the entry (s)
  liftMin: 0.3,          // a gap longer than this lifts the bow off the string
  bowAwayMin: 2.0,       // a gap longer than this brings the bow away from the string (higher, hand relaxed)
  readyLead: 0.6,        // cello: back from ready this long before the entry
};

// segments: [{ t0, t1, from, to, mode }] transitions of `blend`; plus bow-rest windows
export function planPosture(kind, notes, end, opts = {}) {
  const P = { ...POSTURE, ...(opts.posture || {}) };
  const chin = kind === 'violin' || kind === 'viola';
  const moves = [];          // blend transitions (1 = playing)
  const rests = [];          // long rests: { t0 (last note end), t1 (next onset), kind }
  const gaps = [];           // every silence between notes (for the bow's lift / away decisions)
  const N = notes.length;
  const leadIn = N ? notes[0].t0 : 0;
  // before the first note: the player starts in rest / ready and comes up in time (if there is time), else starts playing
  if (N) {
    if (leadIn >= P.upLead + P.upDur * 0.5) {
      const t1 = notes[0].t0 - P.upLead, t0 = Math.max(0, t1 - P.upDur);
      moves.push({ t0, t1, from: 0, to: 1, why: 'entry' });
      rests.push({ t0: -Infinity, t1: notes[0].t0, long: true });
    }
  }
  // a bar of the entry's metre at its tempo (when the score says it), else the fixed upLead
  const barOf = (n) => (Number.isFinite(n.beatSec) && Number.isFinite(n.barBeats) ? Math.min(3, Math.max(1.2, n.beatSec * n.barBeats)) : P.upLead);
  for (let k = 0; k + 1 < N; k++) {
    const a = notes[k], b = notes[k + 1];
    const gap = b.t0 - a.t1;
    if (gap > P.liftMin) gaps.push({ t0: a.t1, t1: b.t0, away: gap >= P.bowAwayMin });
    if (gap >= P.restMin) {
      rests.push({ t0: a.t1, t1: b.t0, long: true });
      const d0 = a.t1 + P.downDelay, d1 = d0 + P.downDur;
      const u1 = b.t0 - (chin ? (opts.posture?.upLead ?? barOf(b)) : P.readyLead + 0.6), u0 = u1 - P.upDur;
      if (u0 > d1 + 0.5) {
        moves.push({ t0: d0, t1: d1, from: 1, to: 0, why: 'rest' });
        moves.push({ t0: u0, t1: u1, from: 0, to: 1, why: 'entry' });
      }
    }
  }
  if (N && end - notes[N - 1].t1 >= P.restMin * 0.5) {
    const d0 = notes[N - 1].t1 + P.downDelay;
    moves.push({ t0: d0, t1: d0 + P.downDur, from: 1, to: 0, why: 'end' });
    rests.push({ t0: notes[N - 1].t1, t1: Infinity, long: true });
  }
  return { chin, moves, rests, gaps, params: P, restMode: chin ? 'rest' : 'ready' };
}
