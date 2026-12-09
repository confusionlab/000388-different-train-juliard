// Records the report's demo videos from the live pages, frame by frame (deterministic, any machine speed).
//
//   npm run dev                                   # the pages on http://localhost:3880
//   node tools/site/record.mjs [shot ...]         # -> .work/site/rec/<shot>/%04d.jpg + <shot>.json (media, t0, dur)
//   sh tools/site/encode.sh                       # -> site-media/*.mp4 (+ audio), posters
//
// The page runs on a virtual clock (performance.now replaced) that advances exactly one frame per captured frame,
// and the media element is seeked to each frame's time, so animation filters and footage stay in step.
import { chromium } from 'playwright';
import fs from 'node:fs';

const ORIGIN = process.env.ORIGIN || 'http://localhost:3880';
const W = 1920, H = 1080, FPS = 30000 / 1001;

// camera paths run in the page: cam(u, api) with u in [0, 1]; api = { camera, controls, THREE-free helpers }
const ease = (u) => 0.5 - 0.5 * Math.cos(Math.PI * 2 * u); // 0 -> 1 -> 0
const VR = (q) => `/vr.html?ui=simple&clip=quartet_color&edge=soft&${q}`;
const SHOTS = {
  // vr.html: the image is ~3 m in front of the viewer; swing the viewpoint around it to show what holds and what breaks
  flat: { url: VR('model=vda_l&mode=flat&backdrop=void'), page: 'vr', t0: 0.2, dur: 9.4, cam: 'arc' },
  depth: { url: VR('model=vda_l&mode=depth&backdrop=void'), page: 'vr', t0: 0.2, dur: 9.4, cam: 'sway' },
  pano: { url: VR('model=stereopilot_wide&mode=sbs&backdrop=env'), page: 'vr', t0: 0.2, dur: 9.4, cam: 'pan' },
  // train.html: walk along the aisle, looking at the quartet
  coach_video: { url: '/train.html?ui=simple&quartet=video', page: 'train', t0: 0.3, dur: 12.5, cam: 'aisle' },
  coach_3d: { url: '/train.html?ui=simple&quartet=3d', page: 'train', t0: 4, dur: 12.5, cam: 'aisle' },
  // the same close-up on the viola's bow: keyed video vs the 3D player
  bow_video: { url: '/train.html?ui=simple&quartet=video', page: 'train', t0: 0.3, dur: 8, cam: 'bow' },
  bow_3d: { url: '/train.html?ui=simple&quartet=3d', page: 'train', t0: 4, dur: 8, cam: 'bow' },
  // the source footage next to the live 3D quartet (the 3D audio is the clock)
  sbs: { url: '/train.html?ui=simple&quartet=3d&sbs=1', page: 'train', t0: 10, dur: 14, cam: 'none', sbs: true },
  // fully procedural playing: every joint synthesised from the performance's events
  procedural: { url: '/train.html?ui=simple&quartet=3d&anim=procedural', page: 'train', t0: 10, dur: 12, cam: 'wide' },
};

const want = process.argv.slice(2);
const list = want.length ? want : Object.keys(SHOTS);
const launch = () => chromium.launch({ channel: 'chrome', args: ['--ignore-gpu-blocklist', '--use-angle=d3d11', '--autoplay-policy=no-user-gesture-required'] });

for (const name of list) {
  const s = SHOTS[name];
  if (!s) { console.log('unknown shot', name); continue; }
  const dir = `.work/site/rec/${name}`;
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
  // a fresh browser per shot: a closed page's media requests can hold the dev server's connections
  const browser = await launch();
  const p = await browser.newPage({ viewport: { width: s.sbs ? W * 2 : W, height: H } });
  const errs = [];
  p.on('pageerror', (e) => errs.push(String(e)));
  await p.addInitScript(() => {
    const real = performance.now.bind(performance);
    let vt = null;
    window.__vclock = { start() { vt = real(); }, step(ms) { vt += ms; } };
    performance.now = () => (vt === null ? real() : vt);
    const WS = window.WebSocket; // no Vite hot reload while recording
    const Stub = function (url, proto) {
      if (String(proto || '').includes('vite')) return { addEventListener() {}, removeEventListener() {}, send() {}, close() {}, readyState: 0 };
      return new WS(url, proto);
    };
    Stub.prototype = WS.prototype;
    window.WebSocket = Stub;
  });
  await p.goto(ORIGIN + s.url);
  if (s.page === 'vr') {
    await p.waitForFunction(() => window.__vr && window.__vr.video.readyState >= 2, null, { timeout: 120000 });
  } else {
    await p.waitForFunction((sbs) => {
      const t = window.__train;
      if (!t || !t.loaded) return false;
      if (t.params.quartet === '3d' && !t.q3d.ready) return false;
      if (sbs && !(t.sbs.video?.readyState >= 2)) return false;
      return t.media().readyState >= 2;
    }, !!s.sbs, { timeout: 300000 });
  }
  await p.addStyleTag({ content: '.sx { display: none !important; } body.simple.sbs #sbs-panel { display: flex !important; } body.simple.sbs #xr-canvas { left: 50% !important; width: 50% !important; }' });
  await p.evaluate(({ page }) => {
    if (page === 'vr') { const v = window.__vr; v.params.wiggle = false; v.video.pause(); v.controls.enableDamping = false; }
    else { const t = window.__train; t.media().pause(); t.controls.enableDamping = false; t.controls.minDistance = 0.05; }
    dispatchEvent(new Event('resize'));
  }, { page: s.page });
  await new Promise((r) => setTimeout(r, 3000));
  const raf = () => p.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  const n = Math.round(s.dur * FPS), lead = s.page === 'train' ? 45 : 0;
  await p.evaluate(() => window.__vclock.start());
  let src = '';
  // PROBE=1: four still frames per shot (framing check)
  const frames = process.env.PROBE ? [0, n >> 2, n >> 1, (3 * n) >> 2] : Array.from({ length: n + lead }, (_, i) => i - lead);
  for (const f of frames) {
    const u = Math.max(0, f) / Math.max(1, n - 1);
    src = await p.evaluate(async ({ f, t0, fps, page, cam, u }) => {
      const api = page === 'vr' ? window.__vr : window.__train;
      const m = page === 'vr' ? api.video : api.media();
      const t = t0 + Math.max(0, f) / fps;
      if (Math.abs(m.currentTime - t) > 1e-3) {
        m.currentTime = t;
        // wait for the new frame (polling: 'seeked' is not always delivered for an element the page also drives)
        for (let i = 0; i < 300 && (m.seeking || m.readyState < 2); i++) await new Promise((r) => setTimeout(r, 10));
      }
      window.__vclock.step(1000 / fps);
      const { camera: c, controls: k } = api;
      const sw = 0.5 - 0.5 * Math.cos(Math.PI * 2 * u); // 0 -> 1 -> 0
      const s1 = Math.sin(Math.PI * 2 * u);              // 0 -> 1 -> 0 -> -1 -> 0
      if (cam === 'arc') { // vr.html: orbit around the image centre, +-32 degrees, a little up and down
        const a = 0.56 * s1, R = 2.3;
        k.target.set(0, 1.6, -3); c.position.set(Math.sin(a) * R, 1.6 + 0.25 * Math.sin(Math.PI * 4 * u), -3 + Math.cos(a) * R); k.update();
      } else if (cam === 'sway') { // a seated viewer's head: at the viewing position, swaying +-8 cm, 2 cm up and down
        k.target.set(0, 1.6, -3); c.position.set(0.08 * s1, 1.6 + 0.02 * Math.sin(Math.PI * 4 * u), 0); c.fov = 40; c.updateProjectionMatrix(); k.update();
      } else if (cam === 'pan') { // stand still, look around: +-110 degrees
        const a = 1.9 * s1;
        c.position.set(0, 1.6, 0); k.target.set(Math.sin(a) * 0.01, 1.6 + 0.002 * sw, -Math.cos(a) * 0.01); k.update();
      } else if (cam === 'aisle') { // walk along the aisle, eyes on the quartet
        const x = 0.95 + 1.15 * s1;
        c.position.set(x, 1.25, -0.42); k.target.set(0.95 + 0.35 * s1, 0.85, 1.0); k.update();
      } else if (cam === 'bow') { // close on the viola's bow (aisle seat, right pair), drifting slightly
        k.target.set(0.55, 1.02, 0.62); c.position.set(1.15 + 0.12 * s1, 1.22, -0.05); c.fov = 38; c.updateProjectionMatrix(); k.update();
      } else if (cam === 'wide') {
        c.position.set(2.3 + 0.15 * s1, 1.35, -0.35); k.target.set(1.0, 0.85, 0.95); k.update();
      }
      return m.currentSrc;
    }, { f, t0: s.t0, fps: FPS, page: s.page, cam: s.cam, u });
    await raf();
    if (s.sbs) {
      await p.waitForFunction(() => { const t = window.__train, v = t.sbs.video; return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - t.q3d.audio.currentTime) < 0.05; }, null, { timeout: 10000 }).catch(() => {});
      await raf();
    }
    if (f < 0) continue;
    await p.screenshot({ path: `${dir}/${String(f).padStart(4, '0')}.jpg`, quality: 92 });
  }
  fs.writeFileSync(`.work/site/rec/${name}.json`, JSON.stringify({ name, media: src, t0: s.t0, dur: n / FPS, frames: n }, null, 1));
  console.log(name, n, 'frames', src, errs.slice(0, 3));
  await browser.close();
}
