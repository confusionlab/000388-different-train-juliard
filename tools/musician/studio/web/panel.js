// Fingering Studio parameter panel: one Tweakpane pane, a folder per LAYER (schema.mjs) in the style of crayon-web's
// layerControls.js mountLayers - an on/off box left of the layer name where the subsystem can be switched off, its sliders inside,
// values edited live; an overridden value shows a dot (green: all players, accent: this player) and a revert in its place.
// Below the layers: engine switches and "Advanced" folders with every other numeric field of every config object (built on
// first open).
import { Pane } from '/web/vendor/tweakpane.min.js';
import { LAYERS, ENV, ROOTS, resolveKey, LH_OF, GK_OF } from '/params/schema.mjs';

const FOLD_KEY = 'studio:fold:';
const fold = (folder, id, def = false) => {
  const k = FOLD_KEY + id, v = localStorage.getItem(k);
  folder.expanded = v === null ? def : v === '1';
  folder.on('fold', (ev) => localStorage.setItem(k, ev.expanded ? '1' : '0'));
};
const KINDS = ['cello', 'violin', 'viola'];
const roundSig = (x) => (Number.isFinite(x) ? +x.toPrecision(7) : x);

// softRange (crayon panel.js): typed values beyond the slider's range are kept
function softRange(b) {
  const c = b.controller?.value?.value_?.constraint;
  for (const x of c?.constraints ?? (c ? [c] : [])) if (x.values?.get?.('min') !== undefined && x.values?.get?.('max') !== undefined && !('step' in x)) x.constrain = (v) => v;
  const t = b.controller?.valueController?.textController;
  if (t && typeof t.constrainValue_ === 'function') t.constrainValue_ = (v) => v;
  return b;
}
function labelUnit(b, unit) {
  if (!unit) return;
  const l = b.element.querySelector('.tp-lblv_l'); if (!l) return;
  const s = document.createElement('span'); s.className = 'inspector-unit'; s.textContent = unit; l.append(' ', s);
}
function leftToggle(b) {
  b.element.classList.add('inspector-toggle');
  const l = b.element.querySelector('.tp-lblv_l'), i = b.element.querySelector('input');
  l?.addEventListener('click', () => i?.click());
  return b;
}

// ctx: { container, kind, player, scope ('all' | 'player'), doc, code: {key: value}, comments: {key: text}, roots: info.roots, onChange(ev) }
//   ev: { type: 'value', key, value (engine units) | undefined (revert), last } | { type: 'layer', id, on } | { type: 'env', name, on }
export function mountPanel(ctx) {
  const pane = new Pane({ container: ctx.container });
  pane.element.classList.add('inspector');
  const rows = new Map();   // resolved key -> { b, model, item, s }
  const layerBoxes = new Map();
  const { kind } = ctx;
  const covered = new Set();

  const valueOf = (k) => {
    const p = ctx.doc.players?.[ctx.player]?.values?.[k], g = ctx.doc.global?.values?.[k];
    return { v: p ?? g ?? ctx.code[k], own: ctx.scope === 'player' ? p !== undefined : g !== undefined, ownP: p !== undefined, ownG: g !== undefined };
  };
  const mark = (row) => {
    const st = valueOf(row.k);
    const el = row.b.element;
    const own = st.ownP || st.ownG;
    el.classList.toggle('setting-own', own);
    el.classList.toggle('player-own', st.ownP);
    const l = el.querySelector('.tp-lblv_l');
    let rv = l.querySelector('.revert-value');
    const editable = ctx.scope === 'player' ? st.ownP : st.ownG;
    if (editable && !rv) {
      rv = document.createElement('button'); rv.className = 'revert-value'; rv.type = 'button'; rv.textContent = '↺';
      rv.title = `Back to ${ctx.scope === 'player' ? (st.ownG ? 'the all-players value' : 'the code value') : 'the code value'} (${fmt(ctx.code[row.k], row.item)})`;
      rv.addEventListener('click', (e) => { e.stopPropagation(); ctx.onChange({ type: 'value', key: row.k, value: undefined, last: true }); });
      l.append(rv);
    } else if (!editable && rv) rv.remove();
  };
  const fmt = (v, it) => (typeof v === 'number' ? `${roundSig(v * (it?.s || 1))}${it?.u ? ' ' + it.u : ''}` : String(v));

  function addItem(folder, it, k) {
    const s = it.s || 1;
    const st = valueOf(k);
    if (st.v === undefined) return null;
    covered.add(k);
    if (typeof st.v === 'boolean') {
      const model = { v: st.v };
      const b = leftToggle(folder.addBinding(model, 'v', { label: it.l }));
      b.on('change', (ev) => ctx.onChange({ type: 'value', key: k, value: ev.value, last: true }));
      const row = { b, model, item: it, k, s: 1 }; rows.set(k, row); mark(row); return row;
    }
    const model = { v: st.v === null ? 0 : st.v * s };
    const span = (it.max ?? 1) - (it.min ?? 0);
    const step = it.step ?? (span > 0 ? Math.pow(10, Math.floor(Math.log10(span)) - 2) : 0.001);
    const b = softRange(folder.addBinding(model, 'v', { label: it.l, min: it.min, max: it.max, step, format: (v) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(step >= 0.1 ? 1 : step >= 0.01 ? 2 : 3)) }));
    labelUnit(b, it.u);
    const l = b.element.querySelector('.tp-lblv_l');
    const code = ctx.code[k];
    l.title = `${it.h || ctx.comments[k] || ''}\n${k}\ncode value: ${fmt(code, it)}${it.once ? '\n⏱ feeds a once-per-take solve (grip table / hold): re-solving takes ~15 s (violin) to ~3 min (cello) the first time' : ''}`.trim();
    if (it.once) { const o = document.createElement('span'); o.className = 'once-mark'; o.textContent = '⏱'; l.append(o); }
    b.on('change', (ev) => { const v = roundSig(ev.value / s); ctx.onChange({ type: 'value', key: k, value: v, last: ev.last }); });
    const row = { b, model, item: it, k, s }; rows.set(k, row); mark(row);
    return row;
  }

  // ---- layers
  const layerOn = (id) => { const p = ctx.doc.players?.[ctx.player]?.layers?.[id], g = ctx.doc.global?.layers?.[id]; return (ctx.scope === 'player' ? p ?? g : g) !== false && (p ?? g) !== false; };
  for (const L of LAYERS) {
    const items = L.items.filter((it) => !it.kinds || it.kinds.includes(kind));
    if (!items.length) continue;
    const f = pane.addFolder({ title: L.name });
    f.element.classList.add('layer-folder');
    fold(f, `layer:${L.id}`, L.id === 'lhframe');
    if (L.toggle) {
      const box = document.createElement('input'); box.type = 'checkbox'; box.className = 'layer-visible'; box.checked = layerOn(L.id);
      box.title = `Turn ${L.name.toLowerCase()} on or off`; box.setAttribute('aria-label', `${L.name} on`);
      box.addEventListener('click', (e) => e.stopPropagation());
      box.addEventListener('change', () => ctx.onChange({ type: 'layer', id: L.id, on: box.checked }));
      f.element.prepend(box);
      layerBoxes.set(L.id, { box, f });
      f.element.classList.toggle('layer-muted', !box.checked);
    } else f.element.classList.add('plain');
    for (const it of items) addItem(f, it, resolveKey(it.k, kind));
    const desc = document.createElement('div'); desc.className = 'layer-desc'; desc.textContent = L.h;
    f.element.querySelector(':scope>.tp-fldv_c')?.prepend(desc);
  }

  // ---- engine switches
  {
    const f = pane.addFolder({ title: 'Engine switches' });
    f.element.classList.add('layer-folder', 'plain');
    fold(f, 'env', false);
    const desc = document.createElement('div'); desc.className = 'layer-desc'; desc.textContent = 'Environment switches the engine reads (all players). Changing one restarts the player’s solver (~1 s).';
    f.element.querySelector(':scope>.tp-fldv_c')?.prepend(desc);
    for (const e of ENV) {
      const model = { v: !!(ctx.doc.global?.env?.[e.name]) };
      const b = leftToggle(f.addBinding(model, 'v', { label: e.l }));
      b.element.querySelector('.tp-lblv_l').title = `${e.name}: ${e.h}`;
      b.on('change', (ev) => ctx.onChange({ type: 'env', name: e.name, on: ev.value }));
    }
  }

  // ---- advanced: every other numeric field, per root (built when opened)
  const relevant = (rootName, key) => {
    if (/_LH$/.test(rootName)) return rootName === LH_OF[kind];
    if (rootName === 'CELLO_STYLE') return kind === 'cello';
    if (rootName.startsWith('VIOLIN_STYLE')) return kind !== 'cello';
    const segs = key.split('.').slice(1);
    if (rootName === 'GRIP') return segs[0] === GK_OF[kind];
    return !segs.some((s) => KINDS.includes(s) && s !== kind);
  };
  const adv = pane.addFolder({ title: 'Advanced: every field' });
  adv.element.classList.add('layer-folder', 'plain');
  fold(adv, 'advanced', false);
  const advDesc = document.createElement('div'); advDesc.className = 'layer-desc'; advDesc.textContent = 'All numeric fields of the engine’s config objects not in a layer above, with the code comment as the tooltip.';
  adv.element.querySelector(':scope>.tp-fldv_c')?.prepend(advDesc);
  for (const [rn, leaves] of Object.entries(ctx.roots)) {
    const rel = leaves.filter((l) => relevant(rn, l.k) && !covered.has(l.k));
    if (!rel.length) continue;
    const f = adv.addFolder({ title: `${rn} · ${ROOTS[rn]?.what || ''}`, expanded: false });
    let built = false;
    const build = () => {
      if (built) return; built = true;
      for (const l of rel) {
        const v = l.v, span = typeof v === 'number' ? (v === 0 ? 1 : Math.abs(v) * 2) : 1;
        const it = { l: l.k.split('.').slice(1).join('.'), min: typeof v === 'number' ? (v >= 0 ? 0 : -span) : 0, max: typeof v === 'number' ? (v >= 0 ? span : span / 2) : 1, h: l.h, once: ROOTS[rn]?.once };
        addItem(f, it, l.k);
      }
    };
    f.on('fold', (ev) => { if (ev.expanded) build(); localStorage.setItem(FOLD_KEY + 'adv:' + rn, ev.expanded ? '1' : '0'); });
    if (localStorage.getItem(FOLD_KEY + 'adv:' + rn) === '1') { build(); f.expanded = true; }
  }

  return {
    pane,
    // after a doc change: values, marks, layer boxes (no rebuild)
    sync(doc, scope) {
      if (doc) ctx.doc = doc; if (scope) ctx.scope = scope;
      for (const row of rows.values()) {
        const st = valueOf(row.k);
        const v = typeof st.v === 'boolean' ? st.v : (st.v ?? 0) * row.s;
        if (row.model.v !== v) { row.model.v = v; row.b.refresh(); }
        mark(row);
      }
      for (const [id, { box, f }] of layerBoxes) { box.checked = layerOn(id); f.element.classList.toggle('layer-muted', !box.checked); }
    },
    highlight(keys) { for (const [k, row] of rows) row.b.element.classList.toggle('setting-changed', keys.has(k)); },
    dispose() { pane.dispose(); },
  };
}
