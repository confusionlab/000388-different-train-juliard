// The in-VR menu of the simple pages (?ui=simple): the headset's own controller models, a pointer ray from each, and a
// floating panel below the line of sight with one button per approach, Warm / Noir, Play / Pause and Exit VR.
//
//   const menu = createXrMenu({ renderer, scene, current, looks, onPick, onLook, onPlay, isPlaying, getLook });
//   in the page's controller 'select' handler, first:  if (menu.select(controller)) return;
//   in the page's render loop:                          menu.update();
//
// The panel lazily follows the head (it re-centres below the view when you turn away), like the Quest system UI.
// Thumbstick left / right on either controller: previous / next approach.
import * as THREE from 'three';
import { XRControllerModelFactory } from 'three/addons/webxr/XRControllerModelFactory.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { DEMOS } from './simple.js';

const W = 1024, H = 418;            // canvas pixels
const PW = 0.56, PH = PW * H / W;   // panel size, metres
const DIST = 0.62, DROP = 0.36;     // in front of and below the eyes

export function createXrMenu({ renderer, scene, current, looks = false, onPick, onLook, onPlay, isPlaying = () => false, getLook = () => 'warm', rays = true }) {
  // controller models (the real Touch controllers, from the WebXR input profiles) and rays
  // the scenes have no lights of their own (baked / unlit), so the controllers get a studio environment of their own
  const pmrem = new THREE.PMREMGenerator(renderer);
  const env = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  pmrem.dispose();
  const factory = new XRControllerModelFactory();
  const controllers = [];
  for (const i of [0, 1]) {
    const grip = renderer.xr.getControllerGrip(i);
    grip.add(factory.createControllerModel(grip).setEnvironmentMap(env));
    scene.add(grip);
    const c = renderer.xr.getController(i);
    c.userData.menu = { hover: null, source: null, flick: 0 };
    c.addEventListener('connected', (e) => { c.userData.menu.source = e.data; });
    c.addEventListener('disconnected', () => { c.userData.menu.source = null; c.userData.menu.hover = null; });
    if (rays) {
      const ray = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, -1)]),
        new THREE.LineBasicMaterial({ color: 0xf2efe8, transparent: true, opacity: 0.6 }),
      );
      ray.scale.z = 2;
      ray.name = 'menu-ray';
      c.add(ray);
      c.userData.menu.ray = ray;
    }
    scene.add(c);
    controllers.push(c);
  }

  // buttons, in canvas pixels
  const buttons = [];
  const gx = 28, gy = 72, bw = (W - 2 * gx - 2 * 16) / 3, bh = 92;
  DEMOS.forEach((d, k) => buttons.push({ id: `demo-${d.id}`, demo: d, label: `${d.n}  ${d.label}`, x: gx + (k % 3) * (bw + 16), y: gy + Math.floor(k / 3) * (bh + 14), w: bw, h: bh }));
  const ry = gy + 2 * (bh + 14) + 22, sw = (W - 2 * gx - 3 * 16) / 4;
  buttons.push({ id: 'look-warm', label: 'Warm', x: gx, y: ry, w: sw, h: 84, disabled: !looks });
  buttons.push({ id: 'look-noir', label: 'Noir', x: gx + sw + 16, y: ry, w: sw, h: 84, disabled: !looks });
  buttons.push({ id: 'play', label: 'Play', x: gx + 2 * (sw + 16), y: ry, w: sw, h: 84 });
  buttons.push({ id: 'exit', label: 'Exit VR', x: gx + 3 * (sw + 16), y: ry, w: sw, h: 84 });

  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const g = canvas.getContext('2d');
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  const panel = new THREE.Mesh(
    new THREE.PlaneGeometry(PW, PH),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false, toneMapped: false }),
  );
  panel.renderOrder = 1e6; // always on top of the scene
  panel.visible = false;
  panel.name = 'xr-menu';
  scene.add(panel);

  let cur = current;
  let lastKey = '';
  function draw() {
    const hovered = new Set(controllers.map((c) => c.userData.menu.hover).filter(Boolean));
    const key = [cur, getLook(), isPlaying(), ...hovered].join('|');
    if (key === lastKey) return;
    lastKey = key;
    g.clearRect(0, 0, W, H);
    g.fillStyle = 'rgba(14,14,13,0.88)';
    round(0, 0, W, H, 36); g.fill();
    g.fillStyle = 'rgba(242,239,232,0.55)';
    g.font = '500 26px system-ui, sans-serif';
    g.textBaseline = 'middle';
    g.fillText('Approach', gx + 4, 40);
    g.textAlign = 'right';
    g.fillText('Point + trigger  ·  thumbstick: previous / next', W - gx - 4, 40);
    g.textAlign = 'left';
    for (const b of buttons) {
      const on = (b.demo && b.demo.id === cur) || (b.id === `look-${getLook()}` && looks);
      const hov = hovered.has(b.id) && !b.disabled;
      g.fillStyle = on ? '#f2efe8' : hov ? 'rgba(255,255,255,0.22)' : 'rgba(255,255,255,0.09)';
      round(b.x, b.y, b.w, b.h, 22); g.fill();
      if (hov && on) { g.strokeStyle = '#c9a25f'; g.lineWidth = 4; g.stroke(); }
      g.fillStyle = on ? '#141311' : b.disabled ? 'rgba(242,239,232,0.28)' : '#f2efe8';
      g.font = `${on ? 650 : 550} 30px system-ui, sans-serif`;
      const label = b.id === 'play' ? (isPlaying() ? 'Pause' : 'Play') : b.label;
      g.textAlign = 'center';
      g.fillText(label, b.x + b.w / 2, b.y + b.h / 2 + 1);
      g.textAlign = 'left';
    }
    tex.needsUpdate = true;
  }
  function round(x, y, w, h, r) {
    g.beginPath();
    g.roundRect(x, y, w, h, r);
  }

  // where the panel sits: below the line of sight, re-centred when you turn more than ~35 degrees away
  const head = new THREE.Vector3(), fwd = new THREE.Vector3(), want = new THREE.Vector3();
  let placed = false, yaw = 0;
  function place(force) {
    const cam = renderer.xr.getCamera();
    cam.getWorldPosition(head);
    cam.getWorldDirection(fwd);
    const headYaw = Math.atan2(fwd.x, fwd.z);
    const d = Math.atan2(Math.sin(headYaw - yaw), Math.cos(headYaw - yaw));
    const snap = force || !placed;
    if (snap) yaw = headYaw;
    else if (Math.abs(d) > 0.6) yaw += d * 0.08; // turned away: drift back under the view
    placed = true;
    want.set(Math.sin(yaw) * DIST, -DROP, Math.cos(yaw) * DIST).add(head);
    if (snap) panel.position.copy(want);
    else panel.position.lerp(want, 0.15);
    panel.lookAt(head); // faces the eyes, so it tilts up toward them
  }

  const ray = new THREE.Raycaster();
  const m4 = new THREE.Matrix4();
  function hit(c) {
    if (!panel.visible || !c.userData.menu.source) return null;
    m4.identity().extractRotation(c.matrixWorld);
    ray.ray.origin.setFromMatrixPosition(c.matrixWorld);
    ray.ray.direction.set(0, 0, -1).applyMatrix4(m4);
    const h = ray.intersectObject(panel, false)[0];
    if (!h) return null;
    const px = h.uv.x * W, py = (1 - h.uv.y) * H;
    return { distance: h.distance, button: buttons.find((b) => px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h) || null };
  }

  function press(b) {
    if (!b || b.disabled) return;
    if (b.demo) { if (b.demo.id !== cur) { cur = b.demo.id; onPick(b.demo); } }
    else if (b.id.startsWith('look-')) onLook(b.id.slice(5));
    else if (b.id === 'play') onPlay();
    else if (b.id === 'exit') renderer.xr.getSession()?.end();
    lastKey = '';
  }

  function step(dir) {
    const k = DEMOS.findIndex((d) => d.id === cur);
    const d = DEMOS[(k + dir + DEMOS.length) % DEMOS.length];
    cur = d.id;
    onPick(d);
    lastKey = '';
  }

  return {
    panel,
    set current(id) { cur = id; lastKey = ''; },
    // the page's 'select' handler calls this first; true = the menu took the press
    select(c) {
      const h = hit(c);
      if (!h) return false;
      press(h.button);
      return true;
    },
    update() {
      const presenting = renderer.xr.isPresenting;
      panel.visible = presenting;
      if (!presenting) { placed = false; return; }
      place(false);
      for (const c of controllers) {
        const mu = c.userData.menu;
        const h = hit(c);
        mu.hover = h?.button?.id || null;
        if (mu.ray) { mu.ray.visible = !!mu.source && mu.source.targetRayMode === 'tracked-pointer'; mu.ray.scale.z = h ? h.distance : 2; }
        // thumbstick flick: previous / next approach
        const ax = mu.source?.gamepad?.axes?.[2] ?? 0;
        if (Math.abs(ax) > 0.75 && mu.flick === 0) { mu.flick = Math.sign(ax); step(mu.flick); }
        else if (Math.abs(ax) < 0.3) mu.flick = 0;
      }
      draw();
    },
    recenter() { place(true); },
  };
}
