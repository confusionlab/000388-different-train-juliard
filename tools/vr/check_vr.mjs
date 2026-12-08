// Browser smoke test for the VR viewer + comparison page (desktop, no headset).
//   node tools/vr/check_vr.mjs [baseUrl=http://localhost:3880] [outDir=.work/vr-check]
// Loads every clip x model x mode, checks the video decodes, the WebGL programs compile
// (no console errors), and saves screenshots from an off-axis viewpoint to inspect parallax.
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';

const base = process.argv[2] || 'http://localhost:3880';
const out = process.argv[3] || '.work/vr-check';
mkdirSync(out, { recursive: true });

const browser = await chromium.launch({
  channel: 'chrome',
  args: ['--autoplay-policy=no-user-gesture-required', '--ignore-gpu-blocklist', '--use-angle=d3d11'],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const problems = [];
page.on('console', (m) => {
  if ((m.type() === 'error' && !/favicon|404/.test(m.text())) || /INVALID_OPERATION|ERROR:/.test(m.text())) problems.push(m.text());
});
page.on('pageerror', (e) => problems.push(String(e)));

await page.goto(`${base}/vr.html`);
await page.waitForFunction(() => window.__vr && window.__vr.params.clip);
const manifest = await page.evaluate(() => fetch('/vr/media/manifest.json').then((r) => r.json()));
const only = process.env.ONLY_CLIP;
let shots = 0;
for (const clip of manifest.clips) {
  if (only && clip.id !== only) continue;
  for (const model of clip.models) {
    const sbsOnly = (clip.sbsOnly || []).includes(model);
    const modes = sbsOnly ? ['sbs', 'flat'] : ['depth', ...(clip.sbs.includes(model) ? ['sbs'] : [])];
    for (const mode of modes) {
      const ok = await page.evaluate(
        async ({ clip, model, mode }) => {
          const v = window.__vr;
          v.params.wiggle = false;
          document.querySelector('#wiggle').checked = false;
          v.setClip(clip);
          v.setModel(model);
          v.setMode(mode);
          const vid = v.video;
          await new Promise((r) => (vid.readyState >= 2 ? r() : vid.addEventListener('loadeddata', r, { once: true })));
          vid.pause();
          vid.currentTime = Math.min(4, vid.duration / 2);
          await new Promise((r) => vid.addEventListener('seeked', r, { once: true }));
          v.camera.position.set(0.22, 1.66, 0.15);
          v.camera.lookAt(0, 1.6, -3);
          await new Promise((r) => setTimeout(r, 400));
          return { w: vid.videoWidth, h: vid.videoHeight, dur: vid.duration, sbsd: (vid.dataset.src || '').endsWith('_sbsd.mp4') };
        },
        { clip: clip.id, model, mode },
      );
      // per-eye frames are at most 1920x1080 (4:3 clips: 1440x1080), so check the packing by aspect:
      // SBS is two eyes side by side (w/h > 2), SBS + disparity strip is 1.5x taller (w/h > 1.6),
      // rgbd is colour over depth (w/h < 1)
      const isSbs = mode === 'sbs' || sbsOnly;
      const minSbs = ok.sbsd ? 1.6 : 2;
      const packedOk = ok.h > 0 && (isSbs ? ok.w / ok.h > minSbs : ok.w / ok.h < 1);
      if (!packedOk) problems.push(`${clip.id}/${model}/${mode}: video ${ok.w}x${ok.h}`);
      await page.screenshot({ path: `${out}/${clip.id}__${model}__${mode}.jpg`, quality: 80 });
      shots++;
    }
  }
}
// presentation effects: every edge treatment x every backdrop, in depth and stereo modes (first clip)
{
  const clip = manifest.clips.find((c) => !only || c.id === only);
  const depthModel = clip.models.find((m) => !(clip.sbsOnly || []).includes(m));
  const sbsModel = clip.sbs[0];
  const backdrops = ['void', 'extend', ...(clip.env ? ['env'] : [])];
  for (const [model, mode] of [[depthModel, 'depth'], [sbsModel, 'sbs']]) {
    if (!model) continue;
    for (const edge of ['hard', 'soft', 'splat']) {
      for (const backdrop of backdrops) {
        const state = await page.evaluate(
          async ({ clip, model, mode, edge, backdrop }) => {
            const v = window.__vr;
            v.setClip(clip);
            v.setModel(model);
            v.setMode(mode);
            v.params.edge = edge;
            v.params.backdrop = backdrop;
            v.layout();
            v.syncDom();
            const vid = v.video;
            await new Promise((r) => (vid.readyState >= 2 ? r() : vid.addEventListener('loadeddata', r, { once: true })));
            v.camera.position.set(0, 1.6, 0.3);
            v.controls.target.set(0, 1.6, -3);
            v.controls.update();
            await new Promise((r) => setTimeout(r, 500));
            return { edge: v.params.edge, backdrop: v.params.backdrop };
          },
          { clip: clip.id, model, mode, edge, backdrop },
        );
        if (state.edge !== edge || state.backdrop !== backdrop) problems.push(`effects ${edge}/${backdrop}: state ${JSON.stringify(state)}`);
        await page.screenshot({ path: `${out}/fx__${mode}__${edge}__${backdrop}.jpg`, quality: 75 });
        shots++;
      }
    }
  }
}

// comparison page
await page.goto(`${base}/compare.html`);
await page.waitForSelector('table');
await page.screenshot({ path: `${out}/compare.jpg`, fullPage: true, quality: 70 });

await browser.close();
console.log(`${shots} viewer states checked, screenshots in ${out}`);
if (problems.length) {
  console.error('PROBLEMS:\n' + [...new Set(problems)].join('\n'));
  process.exit(1);
}
console.log('no console errors');
