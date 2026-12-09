// Side by side: the source footage (public/train/quartet3d/ref.mp4, the same 1700 frames / 56.72 s the 3D quartet was
// captured from) on the left, the 3D view on the right, locked to the 3D quartet's clock (its audio track).
//
//   ?sbs=1  or the "Side by side" button.  The footage is muted; the 3D audio is the clock and the sound.
//   Sync: hard seek when the footage drifts > 0.12 s (or on pause / scrub), otherwise a gentle playbackRate nudge,
//   so playback stays smooth and within about a frame. Hidden while presenting in VR.
//
// createSideBySide({ canvas, base, getClock, onLayout }) -> { enabled, toggle(on?), update(presenting) }
//   getClock(): the HTMLMediaElement that drives the 3D quartet (null until it exists)
//   onLayout(): called after the layout changes (the page resizes its renderer to the canvas's CSS size)

export function createSideBySide({ canvas, base = '/', getClock, onLayout }) {
  const panel = document.createElement('div');
  panel.id = 'sbs-panel';
  panel.innerHTML = `
    <video id="sbs-video" muted playsinline preload="auto" crossorigin="anonymous"></video>
    <div class="sbs-bar">
      <span class="sbs-label">Footage (source)</span>
      <input id="sbs-scrub" type="range" min="0" max="1000" step="1" value="0" aria-label="Seek both views" />
      <output id="sbs-time">0.0 s</output>
      <span class="sbs-label right">3D (live) &rarr;</span>
    </div>`;
  const style = document.createElement('style');
  style.textContent = `
    #sbs-panel { position: fixed; left: 0; top: 0; bottom: 0; width: 50%; background: #000; display: none;
      flex-direction: column; justify-content: center; z-index: 1; border-right: 2px solid #222; }
    #sbs-panel video { width: 100%; max-height: calc(100% - 44px); object-fit: contain; background: #000; }
    #sbs-panel .sbs-bar { display: flex; align-items: center; gap: 10px; padding: 8px 12px; color: #ddd;
      font: 13px/1.2 system-ui, sans-serif; }
    #sbs-panel .sbs-bar input { flex: 1; }
    #sbs-panel .sbs-label.right { opacity: 0.7; }
    body.sbs #xr-canvas { left: 50%; width: 50%; }
    body.sbs .bar { z-index: 3; }`;
  document.head.appendChild(style);
  document.body.appendChild(panel);
  const ref = panel.querySelector('#sbs-video');
  const scrub = panel.querySelector('#sbs-scrub');
  const timeOut = panel.querySelector('#sbs-time');
  let enabled = false;
  let scrubbing = false;

  const clockDur = (m) => (Number.isFinite(m.duration) && m.duration > 0 ? m.duration : 0);

  function toggle(on = !enabled) {
    enabled = !!on;
    if (enabled && !ref.src) ref.src = `${base}train/quartet3d/ref.mp4`;
    document.body.classList.toggle('sbs', enabled);
    panel.style.display = enabled ? 'flex' : 'none';
    if (!enabled) ref.pause();
    onLayout?.();
  }

  scrub.addEventListener('input', () => {
    const m = getClock();
    if (!m) return;
    scrubbing = true;
    const d = clockDur(m);
    if (d) { m.currentTime = (scrub.value / 1000) * d; ref.currentTime = m.currentTime; }
  });
  scrub.addEventListener('change', () => { scrubbing = false; });

  function update(presenting) {
    if (!enabled) return;
    panel.style.visibility = presenting ? 'hidden' : 'visible';
    const m = getClock();
    if (!m || ref.readyState < 1) return;
    const d = clockDur(m);
    const t = m.currentTime || 0;
    if (d && !scrubbing) scrub.value = String(Math.round((t / d) * 1000));
    timeOut.textContent = `${t.toFixed(1)} s`;
    if (m.paused) {
      if (!ref.paused) ref.pause();
      if (Math.abs(ref.currentTime - t) > 1 / 60 && !ref.seeking) ref.currentTime = t;
      return;
    }
    if (ref.paused) ref.play().catch(() => {});
    let drift = ref.currentTime - t;
    if (d) drift = ((drift + d / 2) % d + d) % d - d / 2;           // across the loop point
    if (Math.abs(drift) > 0.12) {
      if (!ref.seeking) ref.currentTime = t;
      ref.playbackRate = 1;
    } else {
      ref.playbackRate = Math.min(1.08, Math.max(0.92, 1 - drift * 0.8));
    }
  }

  return { get enabled() { return enabled; }, toggle, update, video: ref };
}
