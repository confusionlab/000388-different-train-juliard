// The simple page (?ui=simple): what the public site links to.
//
// Every tuning control of vr.html / train.html is hidden. Left: one button per approach from the report (it opens
// that approach). Right: Play / Pause and Enter VR (only where the browser can do VR, e.g. the Quest 3 browser).
// The buttons drive the page's own (hidden) #play and #enter-vr, so the page logic is untouched.

export const SIMPLE = new URLSearchParams(location.search).get('ui') === 'simple';

// the approaches, in the report's order. `match` = the URL parameters that identify the current one
export const DEMOS = [
  { id: 'flat', n: 1, label: 'Flat video', page: '/vr.html', q: { clip: 'quartet_color', model: 'vda_l', mode: 'flat', backdrop: 'void', edge: 'soft' } },
  { id: 'depth', n: 2, label: 'Depth map', page: '/vr.html', q: { clip: 'quartet_color', model: 'vda_l', mode: 'depth', backdrop: 'void', edge: 'soft' } },
  { id: 'stereo', n: 3, label: 'AI stereo', page: '/vr.html', q: { clip: 'quartet_color', model: 'stereopilot_wide', mode: 'sbs', backdrop: 'void', edge: 'soft' } },
  { id: 'pano', n: 4, label: '360° panorama', page: '/vr.html', q: { clip: 'quartet_color', model: 'stereopilot_wide', mode: 'sbs', backdrop: 'env', edge: 'soft' } },
  { id: 'coach', n: 5, label: 'Video in a 3D train', page: '/train.html', q: { quartet: 'video' } },
  { id: 'full3d', n: 6, label: 'Full 3D', page: '/train.html', q: { quartet: '3d' } },
];
export const demoHref = (d) => `${d.page}?${new URLSearchParams({ ui: 'simple', ...d.q })}`;

export function currentDemo() {
  const q = new URLSearchParams(location.search);
  return DEMOS.find((d) => location.pathname.endsWith(d.page) && Object.entries(d.q).every(([k, v]) => (q.get(k) || '') === v)) || null;
}

// after an in-place switch (the VR menu): the URL and the picker follow
const pickLinks = new Map();
export function setCurrentDemo(d) {
  history.replaceState(null, '', demoHref(d));
  for (const [id, a] of pickLinks) a.classList.toggle('on', id === d.id);
}
// the other page: in VR, ask it to continue in VR (xr=1; the headset may grant the session across the navigation)
export function goToDemo(d, xr = false) {
  location.href = demoHref(d) + (xr ? '&xr=1' : '');
}

const CSS = `
  body.simple .bar, body.simple .hint, body.simple #sbs-panel { display: none !important; }
  body.simple #xr-canvas { left: 0 !important; width: 100% !important; }
  .sx { position: fixed; z-index: 10; font: 500 14px/1.2 system-ui, -apple-system, "Segoe UI", sans-serif; color: #eee; }
  .sx a, .sx button { font: inherit; color: inherit; text-decoration: none; cursor: pointer; border: 1px solid rgba(255,255,255,.18);
    background: rgba(12,12,12,.62); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); border-radius: 999px;
    padding: 10px 16px; display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; }
  .sx a:hover, .sx button:hover:not(:disabled) { background: rgba(40,40,40,.8); border-color: rgba(255,255,255,.35); }
  .sx button:disabled { opacity: .45; cursor: default; }
  .sx .on { background: #f2efe8 !important; color: #111 !important; border-color: #f2efe8 !important; }
  .sx .n { opacity: .55; font-variant-numeric: tabular-nums; }
  .sx .on .n { opacity: .6; }
  .sx-top { top: 14px; left: 14px; right: 14px; display: flex; justify-content: space-between; gap: 10px; pointer-events: none; }
  .sx-top > * { pointer-events: auto; }
  .sx-bottom { bottom: 14px; left: 14px; right: 14px; display: flex; gap: 10px; justify-content: space-between; align-items: flex-end; pointer-events: none; }
  .sx-bottom > * { pointer-events: auto; }
  .sx-pick { display: flex; flex-wrap: wrap; gap: 6px; }
  .sx-act { display: flex; gap: 8px; }
  .sx .vr { background: #f2efe8; color: #111; border-color: #f2efe8; font-weight: 600; }
  .sx .vr:hover { background: #fff !important; }
  .sx .vr.na { background: rgba(12,12,12,.62); color: rgba(238,238,238,.45); border-color: rgba(255,255,255,.12); font-weight: 500; cursor: not-allowed; }
  .sx .vr.na:hover { background: rgba(12,12,12,.62) !important; border-color: rgba(255,255,255,.12); }
  .sx-act { position: relative; }
  .sx-pop { position: absolute; right: 0; bottom: calc(100% + 10px); width: max-content; max-width: 260px; padding: 10px 14px; border-radius: 12px;
    background: #f2efe8; color: #111; font-size: 13px; line-height: 1.35; box-shadow: 0 6px 24px rgba(0,0,0,.35); opacity: 0; transform: translateY(4px);
    transition: opacity .2s, transform .2s; pointer-events: none; }
  .sx-pop.show { opacity: 1; transform: none; }
  .sx-pop::after { content: ''; position: absolute; right: 34px; top: 100%; border: 6px solid transparent; border-top-color: #f2efe8; }
  .sx-loading { top: 50%; left: 50%; transform: translate(-50%, -50%); padding: 12px 18px; border-radius: 999px; background: rgba(12,12,12,.62);
    pointer-events: none; transition: opacity .4s; }
  .sx-load { inset: 0; display: grid; place-items: center; background: rgba(8,8,8,.72); z-index: 20; transition: opacity .35s; }
  .sx-load.off { opacity: 0; pointer-events: none; }
  .sx-load .box { display: grid; justify-items: center; gap: 14px; }
  .sx-load .spin { width: 34px; height: 34px; border-radius: 50%; border: 3px solid rgba(255,255,255,.18); border-top-color: #f2efe8;
    animation: sxspin .9s linear infinite; }
  .sx-load .sub { opacity: .55; font-size: 13px; }
  @keyframes sxspin { to { transform: rotate(360deg); } }
  @media (max-width: 720px) { .sx-bottom { flex-direction: column; align-items: stretch; } .sx-pick a { padding: 8px 12px; font-size: 13px; } }
`;

// call once the page's DOM controls exist
export function initSimple() {
  if (!SIMPLE) return;
  document.body.classList.add('simple');
  const style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);
  const cur = currentDemo();

  const top = document.createElement('div');
  top.className = 'sx sx-top';
  top.innerHTML = '<a href="/">&larr; Report</a>';

  const bottom = document.createElement('div');
  bottom.className = 'sx sx-bottom';
  const pick = document.createElement('nav');
  pick.className = 'sx-pick';
  pick.setAttribute('aria-label', 'Approach');
  for (const d of DEMOS) {
    const a = document.createElement('a');
    a.href = demoHref(d);
    a.innerHTML = `<span class="n">${d.n}</span>${d.label}`;
    if (d === cur) a.className = 'on';
    pickLinks.set(d.id, a);
    pick.appendChild(a);
  }
  const act = document.createElement('div');
  act.className = 'sx-act';
  const play = document.createElement('button');
  const vr = document.createElement('button');
  vr.className = 'vr';
  const pop = document.createElement('div');
  pop.className = 'sx-pop';
  pop.setAttribute('role', 'status');
  pop.textContent = 'VR only available in Meta Quest 3 or other VR headsets.';
  act.append(play, vr, pop);
  bottom.append(pick, act);
  document.body.append(top, bottom);

  // mirror the page's own buttons
  const srcPlay = document.querySelector('#play');
  const srcVr = document.querySelector('#enter-vr');
  const mirror = () => {
    play.textContent = srcPlay?.textContent?.startsWith('Pause') ? 'Pause' : 'Play';
    const t = srcVr?.textContent || '';
    const na = !srcVr || srcVr.disabled; // no WebXR here (desktop, phone): shown disabled, a click says why
    vr.classList.toggle('na', na);
    vr.setAttribute('aria-disabled', String(na));
    vr.textContent = /exit/i.test(t) ? 'Exit VR' : 'Enter VR';
    tryEnter();
  };
  // arriving from the other page's VR menu: enter VR again by itself where the browser allows it ('sessiongranted',
  // WebXR navigation); otherwise the Enter VR button is one press away
  let granted = false;
  const tryEnter = () => { if (granted && srcVr && !srcVr.disabled && /enter/i.test(srcVr.textContent)) { granted = false; srcVr.click(); } };
  navigator.xr?.addEventListener?.('sessiongranted', () => { granted = true; tryEnter(); });
  play.addEventListener('click', () => srcPlay?.click());
  let popTimer = 0;
  vr.addEventListener('click', () => {
    if (!vr.classList.contains('na')) return srcVr?.click();
    pop.classList.add('show');
    clearTimeout(popTimer);
    popTimer = setTimeout(() => pop.classList.remove('show'), 3500);
  });
  for (const el of [srcPlay, srcVr]) if (el) new MutationObserver(mirror).observe(el, { childList: true, characterData: true, subtree: true, attributes: true });
  mirror();

  // loading overlay: until the scene and its media are ready, and again whenever playback stalls to buffer
  const big = location.pathname.endsWith('/train.html');
  const load = document.createElement('div');
  load.className = 'sx sx-load';
  load.innerHTML = `<div class="box"><div class="spin"></div><div class="msg">${big ? 'Loading the 3D train…' : 'Loading the video…'}</div>
    <div class="sub">${big ? 'The first visit can take a minute' : ''}</div></div>`;
  document.body.appendChild(load);
  const msg = load.querySelector('.msg'), sub = load.querySelector('.sub');
  const media = () => (big ? window.__train?.media?.() : window.__vr?.video);
  const ready = () => {
    const m = media();
    if (!m || m.readyState < 2) return false;
    if (!big) return true;
    const t = window.__train;
    return t.loaded && (t.params.quartet !== '3d' || t.q3d.ready);
  };
  let loaded = false;
  const tick = () => {
    if (!loaded && ready()) { loaded = true; showHint(); }
    const m = media();
    const buffering = loaded && m && !m.paused && !m.ended && m.readyState < 3;
    if (buffering) { msg.textContent = 'Buffering…'; sub.textContent = ''; }
    load.classList.toggle('off', loaded && !buffering);
  };
  setInterval(tick, 250);
  tick();

  // a hint once it has loaded, until the first interaction
  function showHint() {
    const hint = document.createElement('div');
    hint.className = 'sx sx-loading';
    hint.textContent = new URLSearchParams(location.search).get('xr') === '1' && !vr.classList.contains('na')
      ? 'Press Enter VR to continue in the headset' : 'Drag to look around · press Play';
    document.body.appendChild(hint);
    const hide = () => { hint.style.opacity = 0; setTimeout(() => hint.remove(), 500); };
    addEventListener('pointerdown', hide, { once: true });
    setTimeout(hide, 6000);
  }
}
