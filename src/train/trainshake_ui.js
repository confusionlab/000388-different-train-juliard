// Desktop controls of the train motion (train.html: #shake, #shake-amount, #shake-panel / #shake-box). Every parameter of
// trainshake.js in one JSON object: Copy / Download it, load it back with ?shake_json=<url>; single values with ?shake_<key>=.
import { TRAINSHAKE_PARAMS } from './trainshake.js';

export function initTrainMotionUI(motion) {
  const $ = (s) => document.querySelector(s);
  const P = motion.params;
  const chk = $('#shake'), amt = $('#shake-amount'), amtV = $('#shake-amount-v'), box = $('#shake-box'), panel = $('#shake-panel');
  const syncTop = () => {
    if (chk) chk.checked = P.enabled !== false;
    if (amt) amt.value = P.amount;
    if (amtV) amtV.textContent = (+P.amount).toFixed(2);
  };
  chk?.addEventListener('change', (e) => motion.setEnabled(e.target.checked));
  amt?.addEventListener('input', (e) => { motion.set('amount', +e.target.value); syncTop(); });
  motion.onChange(syncTop);
  syncTop();
  if (!box || !panel) return;
  let readout = null;
  const build = () => {
    box.textContent = '';
    const head = document.createElement('div');
    head.style.cssText = 'display:flex;gap:8px;align-items:center;flex-basis:100%';
    const btn = (label, fn) => { const b = document.createElement('button'); b.className = 'btn'; b.textContent = label; b.addEventListener('click', fn); return b; };
    const json = () => JSON.stringify(motion.exportParams(), null, 1);
    head.append(
      btn('Copy JSON', () => navigator.clipboard?.writeText(json()).catch(() => {})),
      btn('Download JSON', () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([json()], { type: 'application/json' })); a.download = 'trainshake_params.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }),
      btn('Defaults', () => { motion.reset(); build(); syncTop(); }));
    readout = document.createElement('span');
    readout.style.cssText = 'opacity:.7;font-size:12px';
    head.appendChild(readout);
    box.appendChild(head);
    for (const p of TRAINSHAKE_PARAMS) {
      const l = document.createElement('label');
      l.className = 'field slider';
      l.title = p.label;
      const v = P[p.key];
      l.innerHTML = `${p.key} <input type="range" min="${p.min}" max="${p.max}" step="${p.step}" value="${v}" /><output>${+(+v).toFixed(3)}</output>`;
      l.querySelector('input').addEventListener('input', (e) => { motion.set(p.key, +e.target.value); l.querySelector('output').textContent = +(+e.target.value).toFixed(3); if (p.key === 'amount') syncTop(); });
      box.appendChild(l);
    }
  };
  panel.addEventListener('toggle', (e) => { if (e.target.open) build(); });
  setInterval(() => {
    if (!panel.open || !readout) return;
    const s = motion.stats;
    readout.textContent = `${s.v.toFixed(1)} m/s · ${s.knocksPerS.toFixed(1)} wheel knocks/s · ${(s.msAvg + s.msLayerAvg).toFixed(3)} ms/frame`;
  }, 500);
}
