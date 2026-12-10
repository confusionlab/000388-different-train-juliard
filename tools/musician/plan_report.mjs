// A plan report a musician can review: every note with its string, finger, position, shift, bowing, bow segment, sounding
// point and force, plus graphs of the hand position, bow position, string level, force and vibrato over time.
//   node tools/musician/plan_report.mjs tools/musician/scores/cello_demo.json [--player cello] [--out T:/unreal/musician/brain/report]
//        [--png]   (also renders the HTML to PNG with playwright's chromium, if installed)
// Writes <out>/<score>_<player>.txt and .html (+ .png).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { planPlayer } from '../../src/musician/plan/index.js';
import { createTracks } from '../../src/musician/tracks.js';
import { checkTracks } from '../../src/musician/plan/checks.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const scorePath = args[0];
const outDir = opt('--out', 'T:/unreal/musician/brain/report');
const score = JSON.parse(fs.readFileSync(scorePath, 'utf8'));
const players = opt('--player') ? [opt('--player')] : Object.keys(score.players);
const readJson = (p) => (fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : null);
const NOTE = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
const nn = (m) => `${NOTE[m % 12]}${Math.floor(m / 12) - 1}`;
const DYN = [[0.1, 'ppp'], [0.22, 'pp'], [0.37, 'p'], [0.52, 'mp'], [0.67, 'mf'], [0.82, 'f'], [0.95, 'ff'], [2, 'fff']];
const dn = (d) => DYN.find(([v]) => d < v)[1];
const POSN = {
  violin: { 1: 'half', 2: 'I', 3: 'II', 4: 'II', 5: 'III', 6: 'III+', 7: 'IV', 8: 'V', 9: 'V', 10: 'VI', 11: 'VI+', 12: 'VII', 13: 'VII+', 14: 'VIII', 15: 'IX' },
  // cello after Davidoff (1888): 3 = "1 1/2" (lower second), 6 = "3 1/2"; the octave = seventh (Adler)
  cello: { 1: 'half', 2: 'I', 3: 'I½', 4: 'II', 5: 'III', 6: 'III½', 7: 'IV', 8: 'IV½', 9: 'V', 10: 'VI', 11: 'VI½', 12: 'VII' },
};
POSN.viola = POSN.violin;
const posName = (kind, l) => (l.thumb ? `thumb(${l.pos})` : `${POSN[kind][l.pos] ?? l.pos}`);
const fingerName = (f) => (f === 0 ? 'O' : f === 5 ? 'T' : String(f));

fs.mkdirSync(outDir, { recursive: true });
for (const player of players) {
  const kind = score.players[player].instrument;
  const spec = readJson(path.join(here, 'instruments', `${kind}.json`));
  const bowSpec = readJson(path.join(here, 'instruments', `${kind}_bow.json`));
  const plan = planPlayer(score, player, { spec, bowSpec });
  const tr = createTracks(plan);
  const chk = checkTracks(plan, tr);
  const inst = plan.instrument;
  const base = path.join(outDir, `${path.basename(scorePath, '.json')}_${player}`);
  // ---- text
  const L = [];
  L.push(`${score.name || path.basename(scorePath)} - ${player} (${kind}), tempo ${plan.tempo}, ${plan.notes.length} notes, instrument: ${inst.source}`);
  L.push(`stats: ${JSON.stringify(plan.stats)}`);
  L.push(`checks: wrong pitch ${(chk.pitch.wrongShare * 100).toFixed(2)} % of note time; Schelleng-valid ${(chk.schelleng.valid * 100).toFixed(2)} %; fingers late ${chk.timing.fingerLate.length}; shifts late ${chk.timing.shiftLate.length}; bow level off at onsets ${chk.timing.levelOff.length}; bow u ${chk.bow.uMin.toFixed(3)}..${chk.bow.uMax.toFixed(3)}`);
  L.push('');
  L.push('legend: str = string, f = finger (O open, T thumb), pos = position (cello thumb(n) = thumb position, n = finger 1 semitones), ext = extension,');
  L.push('        bow D = down (frog->tip) / U = up, u = bow segment (0 frog .. 1 tip), sp = sounding point (share of open string from the bridge),');
  L.push('        F = force N [Schelleng min..max], v = mean bow speed m/s; shift: kind, guide finger, start..arrival');
  L.push('        dyn a>b = hairpin inside the note; PIZZ = pizzicato (sp = pluck point); split xN = N bows with hidden changes;');
  L.push('        harm k/j = natural harmonic (partial k, node j/k), art.harm = artificial harmonic; tr = trill (finger -> upper note)');
  L.push('        contact (per stopping finger, plan/contact.js): f<finger> flat (0 upright on the tip .. 1 flat on the pad) lean (-1 over the lower');
  L.push('        string .. +1 over the higher; a finger leans away from a sounding neighbour) slant (- towards the scroll, + the bridge) [reasons];');
  L.push('        tilt = hand frame roll in deg (+ towards the 4th finger)');
  L.push('');
  const secs = (Array.isArray(score.sections) ? score.sections : (score.sections || {})[player] || []).slice();
  L.push('  #     t   beat note   dyn artic     str f pos      ext  | bow  u0 ->  u1    v     sp     F  [min..max]       | shift');
  const ctxt = (n) => { const c = n.left.contact; if (!c || !c.fingers.length) return ''; return 'contact ' + c.fingers.map((x) => `f${x.f} flat ${x.flat.toFixed(2)} lean ${x.lean >= 0 ? '+' : ''}${x.lean.toFixed(2)} slant ${x.slant >= 0 ? '+' : ''}${x.slant.toFixed(2)}${x.why ? ' [' + x.why + ']' : ''}`).join('; ') + ` tilt ${c.tilt.toFixed(1)}`; };
  plan.notes.forEach((n) => {
    while (secs.length && secs[0].t0 <= n.t0 + 1e-6) { const s = secs.shift(); L.push(`--- ${s.name}: ${s.what}`); }
    const l = n.left, b = n.bow;
    const chord = n.chord.length > 1 ? n.left.chord.map((c) => `${nn(c.midi)}:${inst.names[c.s]}${fingerName(c.f)}`).join('+') : '';
    const sh = l.shiftIn ? `${l.shiftIn.kind}${l.shiftIn.guide ? ' g' + l.shiftIn.guide : ''} ${l.shiftIn.from}->${l.shiftIn.to} ${l.shiftIn.t0.toFixed(2)}..${l.shiftIn.t1.toFixed(2)}` : '';
    const strk = plan.strokes[b.stroke];
    const slur = strk && strk.ks.length > 1 ? (strk.ks[0] === n.i ? '(' : strk.ks.at(-1) === n.i ? ')' : '~') : ' ';
    const dyns = n.dynEnd != null ? `${dn(n.dyn)}${n.dynEnd > n.dyn ? '<' : '>'}${dn(n.dynEnd)}` : dn(n.dyn);
    const extra = [l.harm ? (l.harm.kind === 'natural' ? `harm ${l.harm.k}/${l.harm.j}` : 'art.harm') : '', l.trill ? `tr ${l.trill.f}->${nn(l.trill.upper)}` : '',
      b.split ? `split x${b.split}` : '', n.accent ? 'acc' : '', n.attack === 'fp' ? 'fp' : '', n.spHint || ''].filter(Boolean).join(' ');
    const bowTxt = b.pizz ? `PIZZ pluck at sp ${b.sp.toFixed(3)}`.padEnd(52) : `${b.dir > 0 ? 'D' : 'U'} ${b.u0.toFixed(2)} -> ${b.u1.toFixed(2)} ${b.speed.toFixed(2).padStart(5)} ${b.sp.toFixed(3)} ${b.force.toFixed(2).padStart(5)} [${b.fmin.toFixed(2)}..${b.fmax.toFixed(2)}]`;
    L.push(`${String(n.i).padStart(3)} ${n.t0.toFixed(2).padStart(6)} ${n.beat.toFixed(1).padStart(5)} ${(nn(n.midi) + slur).padEnd(5)} ${dyns.padStart(4)} ${(n.art || n.artic).padEnd(9)} ${inst.names[l.s].padStart(3)} ${fingerName(l.f)} ${posName(kind, l).padEnd(8)} ${(l.ext === 'none' || l.ext === 'thumb' ? '' : l.ext).padEnd(4)} | ${bowTxt}`.padEnd(118) + ` | ${sh}${chord ? '  chord ' + chord : ''}${extra ? '  ' + extra : ''}${ctxt(n) ? '  ' + ctxt(n) : ''}`);
  });
  fs.writeFileSync(`${base}.txt`, L.join('\n') + '\n');
  // ---- HTML: a notes table and SVG graphs
  const ch = tr.channels, rate = tr.rate, dur = tr.duration;
  const W = Math.max(1400, Math.round(dur * 40)), gh = 110;
  const graph = (title, arr, lo, hi, color, extra = '') => {
    const pts = [];
    for (let i = 0; i < arr.length; i += 2) pts.push(`${((i / rate) / dur * W).toFixed(1)},${(gh - ((arr[i] - lo) / (hi - lo)) * gh).toFixed(1)}`);
    return `<div class="g"><div class="gt">${title}</div><svg width="${W}" height="${gh}">${grid(lo, hi)}${extra}<polyline fill="none" stroke="${color}" stroke-width="1.4" points="${pts.join(' ')}"/></svg></div>`;
  };
  const grid = (lo, hi) => {
    let s = '';
    for (let t = 0; t <= dur; t += 1) s += `<line x1="${(t / dur) * W}" x2="${(t / dur) * W}" y1="0" y2="${gh}" stroke="${t % 10 === 0 ? '#bbb' : '#eee'}"/>`;
    for (const n of plan.notes) s += `<rect x="${(n.t0 / dur) * W}" y="${gh - 4}" width="${Math.max(1, ((n.t1 - n.t0) / dur) * W - 1)}" height="4" fill="#9ab"/>`;
    return s;
  };
  const fingerDown = (f) => tr.fingers[f].down;
  const line = (arr, lo, hi, color, dash = '') => { const pts = []; for (let i = 0; i < arr.length; i += 2) pts.push(`${((i / rate) / dur * W).toFixed(1)},${(gh - ((arr[i] - lo) / (hi - lo)) * gh).toFixed(1)}`); return `<polyline fill="none" stroke="${color}" stroke-width="1" ${dash ? `stroke-dasharray="${dash}"` : ''} points="${pts.join(' ')}"/>`; };
  // thick segments of the flat curve where the finger presses
  const pressed = (f) => { const F = tr.fingers[f]; let o = '', seg = []; const flush = () => { if (seg.length > 1) o += `<polyline fill="none" stroke="${['#c60', '#690', '#069', '#906'][f]}" stroke-width="3.5" opacity="0.55" points="${seg.join(' ')}"/>`; seg = []; }; for (let i = 0; i < F.down.length; i += 2) { if (F.down[i] > 0.9) seg.push(`${((i / rate) / dur * W).toFixed(1)},${(gh - F.flat[i] * gh).toFixed(1)}`); else flush(); } flush(); return o; };
  const strokeMarks = plan.strokes.map((s) => `<text x="${(s.ts / dur) * W}" y="10" font-size="9" fill="${s.dir > 0 ? '#c33' : '#36c'}">${s.hidden ? '·' : ''}${s.dir > 0 ? '⊓' : 'V'}</text>`).join('');
  const rows = plan.notes.map((n) => {
    const l = n.left, b = n.bow;
    const dyns = n.dynEnd != null ? `${dn(n.dyn)}${n.dynEnd > n.dyn ? '&lt;' : '&gt;'}${dn(n.dynEnd)}` : dn(n.dyn);
    const extra = [l.harm ? (l.harm.kind === 'natural' ? `harmonic ${l.harm.k}/${l.harm.j}` : 'artificial harmonic') : '', l.trill ? `trill ${l.trill.f}→${nn(l.trill.upper)}` : '',
      b.split ? `${b.split} bows` : '', n.accent ? 'accent' : '', n.attack || '', n.spHint || ''].filter(Boolean).join(', ');
    const bowCells = b.pizz ? `<td>pizz</td><td></td><td></td><td>${b.sp.toFixed(3)}</td><td></td>`
      : `<td class="${b.dir > 0 ? 'd' : 'u'}">${b.dir > 0 ? '⊓' : 'V'}</td><td>${b.u0.toFixed(2)}→${b.u1.toFixed(2)}</td><td>${b.speed.toFixed(2)}</td><td>${b.sp.toFixed(3)}</td><td>${b.force.toFixed(2)}</td>`;
    return `<tr><td>${n.i}</td><td>${n.t0.toFixed(2)}</td><td>${nn(n.midi)}${n.chord.length > 1 ? ' +' + n.chord.slice(0, -1).map(nn).join(',') : ''}</td><td>${dyns}</td><td>${n.art || n.artic}</td><td>${inst.names[l.s]}</td><td>${fingerName(l.f)}</td><td>${posName(kind, l)}</td><td>${l.ext === 'none' || l.ext === 'thumb' ? '' : l.ext}</td>${bowCells}<td>${l.shiftIn ? `${l.shiftIn.kind}${l.shiftIn.guide ? ' g' + l.shiftIn.guide : ''} ${l.shiftIn.from}→${l.shiftIn.to}` : ''}</td><td style="text-align:left">${extra}</td><td style="text-align:left">${(l.contact?.fingers || []).map((x) => `${x.f}: <b>${x.flat.toFixed(2)}</b> ${x.lean >= 0 ? '+' : ''}${x.lean.toFixed(2)} ${x.slant >= 0 ? '+' : ''}${x.slant.toFixed(2)} <span class="why">${x.why}</span>`).join('<br>')}${l.contact?.fingers.length ? ` <span class="why">tilt ${l.contact.tilt.toFixed(1)}</span>` : ''}</td></tr>`;
  }).join('');
  const html = `<!doctype html><meta charset="utf-8"><title>${player} plan</title><style>
body{font:12px system-ui,sans-serif;margin:16px;color:#222} .g{margin:6px 0} .gt{font-weight:600;margin:2px 0}
table{border-collapse:collapse;font-size:11px} td,th{border-bottom:1px solid #eee;padding:1px 6px;text-align:right} .d{color:#c33} .u{color:#36c}
.wrap{overflow-x:auto;border:1px solid #ddd;padding:4px} .why{color:#888;font-size:10px}</style>
<h2>${score.name || ''} — ${player} (${kind})</h2>
<p>${score.description || ''}</p>
<p>${plan.notes.length} notes · ${JSON.stringify(plan.stats.fingering)} · bowing ${JSON.stringify(plan.stats.bowing)}<br>
checks: wrong pitch ${(chk.pitch.wrongShare * 100).toFixed(2)} % · Schelleng-valid ${(chk.schelleng.valid * 100).toFixed(2)} % · fingers late ${chk.timing.fingerLate.length} · shifts late ${chk.timing.shiftLate.length} · bow u ${chk.bow.uMin.toFixed(2)}..${chk.bow.uMax.toFixed(2)}</p>
<div class="wrap">
${graph('bow position u (0 frog … 1 tip); ⊓ down-bow, V up-bow at each stroke start', ch.u, 0, 1, '#a33', strokeMarks)}
${graph('string level (0 = ' + inst.names[0] + ' … 3 = ' + inst.names[3] + ')', ch.level, -0.2, 3.2, '#373')}
${graph('hand position (semitones of finger 1 above the open string)', ch.pos, 0, Math.max(10, ...plan.notes.map((n) => n.left.pos)) + 1, '#335')}
${graph('bow force (N)', ch.force, 0, Math.max(...ch.force) * 1.05, '#850')}
${graph('sounding point (share of the open string from the bridge)', ch.sp, 0, 0.18, '#077')}
${graph('bow lift (m)', ch.lift, 0, 0.08, '#555')}
${graph('vibrato extent (cents p-p)', ch.vibCents, 0, 60, '#707')}
${[0, 1, 2, 3].map((f) => graph(`finger ${f + 1} down`, fingerDown(f), 0, 1.05, ['#c60', '#690', '#069', '#906'][f])).join('')}
${[0, 1, 2, 3].map((f) => graph(`finger ${f + 1} contact: flat (solid; 0 tip … 1 pad; thick where pressed), lean (dashed; −1 lower string … +1 higher, drawn 0.5 + lean/2)`, tr.fingers[f].flat, 0, 1, ['#c60', '#690', '#069', '#906'][f], line(tr.fingers[f].lean.map((v) => 0.5 + 0.5 * v), 0, 1, '#888', '3,2') + pressed(f))).join('')}
${graph('hand tilt (deg, + towards the 4th finger)', ch.handTilt, -12, 12, '#444')}
${graph('posture (1 playing, 0 rest / ready)', ch.blend, 0, 1.05, '#000')}
${ch.pblend.some((v) => v > 0) ? graph('right hand: pizz hold (1) / bow hold (0), and the pluck pull', ch.pblend, 0, 1.05, '#b0b', `<polyline fill="none" stroke="#f80" stroke-width="1" points="${Array.from({ length: Math.ceil(ch.pull.length / 2) }, (_, j) => `${((2 * j / rate) / dur * W).toFixed(1)},${(gh - ch.pull[2 * j] * gh * 0.95).toFixed(1)}`).join(' ')}"/>`) : ''}
</div>
<h3>Notes</h3><table><tr><th>#</th><th>t</th><th>note</th><th>dyn</th><th>stroke</th><th>str</th><th>f</th><th>pos</th><th>ext</th><th>bow</th><th>u</th><th>v m/s</th><th>sp</th><th>F N</th><th>shift</th><th>also</th><th>contact: finger: flat lean slant (reasons)</th></tr>${rows}</table>`;
  fs.writeFileSync(`${base}.html`, html);
  console.log(`${player}: ${base}.txt, ${base}.html`);
  if (args.includes('--png')) {
    try {
      const { chromium } = await import('playwright');
      let br; try { br = await chromium.launch(); } catch { br = await chromium.launch({ channel: 'msedge' }); }   // system Edge if playwright's browser is not installed
      const pg = await br.newPage({ viewport: { width: Math.min(W + 60, 3000), height: 1200 } });
      await pg.goto('file:///' + path.resolve(`${base}.html`).replace(/\\/g, '/'));
      await pg.screenshot({ path: `${base}.png`, fullPage: true });
      await br.close();
      console.log(`  ${base}.png`);
    } catch (e) { console.log('  (png skipped: ' + e.message.split('\n')[0] + ')'); }
  }
}
