// The report page (index.html): videos load and play only when on screen; demo links come from the one list the
// demo pages use (src/simple/simple.js), so the report and the demos' own picker always agree.
import './report.css';
import { DEMOS, demoHref } from '../simple/simple.js';

// the report's videos live in Vercel Blob (<base>/site/<name>.mp4 and .jpg); see docs/SITE.md
const SITE_MEDIA = import.meta.env.VITE_SITE_MEDIA || `${import.meta.env.VITE_ASSET_BASE || ''}/site`;

const videos = [...document.querySelectorAll('video[data-src]')];
for (const v of videos) {
  v.poster = `${SITE_MEDIA}/${v.dataset.src}.jpg`;
  v.controls = false;
  v.disablePictureInPicture = true;
  // click: sound on / off for this video (all start muted so they can autoplay)
  v.addEventListener('click', () => { v.muted = !v.muted; v.closest('figure')?.classList.toggle('sound', !v.muted); if (v.paused) v.play().catch(() => {}); });
  v.title = 'Click for sound';
}
const io = new IntersectionObserver((entries) => {
  for (const e of entries) {
    const v = e.target;
    if (e.isIntersecting) {
      if (!v.src) { v.src = `${SITE_MEDIA}/${v.dataset.src}.mp4`; v.load(); }
      v.play().catch(() => {});
    } else if (!v.paused) v.pause();
  }
}, { rootMargin: '200px 0px' });
videos.forEach((v) => io.observe(v));

// stills
for (const img of document.querySelectorAll('img[data-img]')) { img.loading = 'lazy'; img.decoding = 'async'; img.src = `${SITE_MEDIA}/${img.dataset.img}.jpg`; }

// demo links
const byId = Object.fromEntries(DEMOS.map((d) => [d.id, d]));
for (const a of document.querySelectorAll('a[data-demo]')) {
  const d = byId[a.dataset.demo];
  if (d) a.href = demoHref(d);
}
const grid = document.querySelector('#demo-grid');
for (const d of DEMOS) {
  const a = document.createElement('a');
  a.href = demoHref(d);
  a.innerHTML = `<span class="n">${d.n}</span><span>${d.label}</span>`;
  grid.appendChild(a);
}

// on a headset: say so
const how = document.querySelector('#demo-how');
if (/OculusBrowser|Quest/i.test(navigator.userAgent)) {
  how.innerHTML = 'You are on a Quest: pick an approach, then press <b>Enter VR</b>. In VR, the trigger plays and pauses.';
}
