// Different Trains — stereoscopic VR viewer.
//
// Media per clip/model (see tools/vr/build_vr_media.py):
//   <model>_rgbd.mp4  1920x2160: colour on top, 8-bit disparity (near = white) below
//   <model>_sbs.mp4   3840x1080: pre-rendered left|right stereo pair
// Depth-free models (manifest clip.sbsOnly, e.g. StereoPilot) ship only the SBS file: they generate the
// right eye directly, so there is no depth map and no Depth 6DoF mode for them.
//
// Modes
//   depth : the rgbd video drives a dense mesh in a vertex shader. Each pixel is pushed out
//           along its camera ray to Z = 1 / disparity, so every eye (and every head
//           position) sees a correct perspective. True stereo with motion parallax.
//   sbs   : the pre-rendered left/right images are shown to the matching eye (layers 1/2).
//   flat  : the original 2D image on the same screen, for reference.
import './style.css';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const $ = (s) => document.querySelector(s);
const MEDIA = '/vr/media';

// ------------------------------------------------------------------ state
const params = {
  clip: null,
  model: null,
  mode: 'depth',
  strength: 1, // 0 = flat card, 1 = full reconstructed depth, 2 = exaggerated
  distance: 1, // uniform world scale around the viewer
  fov: 68, // horizontal angular size of the image, degrees
  layered: true, // front layer + background fill layer for disocclusions
  wiggle: true,
  aspect: 16 / 9, // of one eye / the colour image; read from the video
  near: 1.3, // metres for disparity = 1 (closest thing in the clip)
  far: 7.0, // metres for disparity = 0
};
let manifest = null;

// ------------------------------------------------------------------ renderer / scene
const canvas = $('#xr-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.xr.enabled = true;
renderer.xr.setReferenceSpaceType('local-floor');
renderer.xr.setFoveation(0.35);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x07090a);
const camera = new THREE.PerspectiveCamera(70, 1, 0.05, 200);
camera.position.set(0, 1.6, 0);
camera.layers.enable(1); // desktop preview shows the left eye of SBS content

const controls = new OrbitControls(camera, canvas);
controls.target.set(0, 1.6, -3);
controls.enableDamping = true;
controls.rotateSpeed = -0.35; // drag = "look around" from the viewing position
controls.enableZoom = true;
controls.minDistance = 0.4;
controls.maxDistance = 6;
controls.update();

// Everything that belongs to the experience hangs off `stage`, positioned at the viewer's head.
const stage = new THREE.Group();
stage.position.set(0, 1.6, 0);
scene.add(stage);

// soft floor disc + horizon glow so the void has a sense of ground
let floor;
let xrSpace = "local-floor";
{
  const floorTex = (() => {
    const c = document.createElement('canvas');
    c.width = c.height = 512;
    const g = c.getContext('2d');
    const grd = g.createRadialGradient(256, 256, 10, 256, 256, 256);
    grd.addColorStop(0, 'rgba(70,64,52,0.55)');
    grd.addColorStop(0.6, 'rgba(30,28,24,0.25)');
    grd.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = grd;
    g.fillRect(0, 0, 512, 512);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
  })();
  floor = new THREE.Mesh(
    new THREE.CircleGeometry(9, 64),
    new THREE.MeshBasicMaterial({ map: floorTex, transparent: true, depthWrite: false }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -1.6; // relative to the head-anchored stage, works for local and local-floor
  stage.add(floor);
}

// ------------------------------------------------------------------ video
const video = document.createElement('video');
video.crossOrigin = 'anonymous';
video.playsInline = true;
video.setAttribute('playsinline', '');
video.setAttribute('webkit-playsinline', '');
video.loop = true;
video.preload = 'auto';
video.muted = true; // unmuted on first user gesture

const videoTex = new THREE.VideoTexture(video);
videoTex.colorSpace = THREE.NoColorSpace; // raw: depth must not be sRGB-decoded; colour written as-is
videoTex.minFilter = THREE.LinearFilter;
videoTex.magFilter = THREE.LinearFilter;
videoTex.generateMipmaps = false;

// ------------------------------------------------------------------ depth mesh (rgbd)
const SEG_X = 480;
const SEG_Y = 270;
// Two layers share one geometry and the same video texture:
//   front : the reconstructed surface; triangles that stretch across a depth edge are dropped
//   back  : a "background" surface (min-filtered disparity, pushed slightly back) whose colour is
//           taken from the farthest nearby pixel, so disocclusions reveal background-ish content
//           instead of a rubber-sheet smear. Early-z keeps the back layer cheap where hidden.
const DEPTH_COMMON = /* glsl */ `
  uniform sampler2D map;
  uniform float near, far, screenZ, strength, scale, tanX, tanY, edgeCut;
  uniform vec2 texel;
  varying vec2 vUv;
  varying float vStretch;
  // depth lives in the bottom half of the frame (v in [0, 0.5) after flipY)
  float disp(vec2 uv) {
    vec2 d = vec2(clamp(uv.x, texel.x, 1.0 - texel.x), clamp(uv.y * 0.5, texel.y, 0.5 - 2.0 * texel.y));
    return texture2D(map, d).r;
  }
  float zOf(float d) {
    float inv = mix(1.0 / screenZ, d * (1.0 / near - 1.0 / far) + 1.0 / far, strength);
    return 1.0 / max(inv, 1e-3);
  }
  vec3 colorAt(vec2 uv) { return texture2D(map, vec2(uv.x, 0.5 + uv.y * 0.5)).rgb; }
  float feather(vec2 uv) {
    float e = min(min(uv.x, 1.0 - uv.x), min(uv.y, 1.0 - uv.y));
    return smoothstep(0.0, 0.018, e);
  }
`;
const DEPTH_VERT = DEPTH_COMMON + /* glsl */ `
  vec4 place(vec2 uv, float z) {
    vec3 p = vec3((uv.x - 0.5) * 2.0 * tanX * z, (uv.y - 0.5) * 2.0 * tanY * z, -z) * scale;
    return projectionMatrix * modelViewMatrix * vec4(p, 1.0);
  }
`;
const depthUniforms = {
  map: { value: videoTex },
  near: { value: params.near },
  far: { value: params.far },
  screenZ: { value: 3.0 },
  strength: { value: 1 },
  scale: { value: 1 },
  tanX: { value: 1 },
  tanY: { value: 1 },
  texel: { value: new THREE.Vector2(1 / 1920, 1 / 2160) },
  edgeCut: { value: 0 },
};
const frontMat = new THREE.ShaderMaterial({
  uniforms: depthUniforms,
  vertexShader: DEPTH_VERT + /* glsl */ `
    void main() {
      vUv = uv;
      vec2 o = vec2(1.0 / ${SEG_X}.0, 1.0 / ${SEG_Y}.0);
      float d0 = disp(uv);
      float dl = disp(uv - vec2(o.x, 0.0)), dr = disp(uv + vec2(o.x, 0.0));
      float dd = disp(uv - vec2(0.0, o.y)), du = disp(uv + vec2(0.0, o.y));
      float d = d0 * 0.6 + (dl + dr + dd + du) * 0.1; // hides 8-bit / codec noise
      float z = zOf(d);
      vStretch = (zOf(min(min(dl, dr), min(dd, du))) - zOf(max(max(dl, dr), max(dd, du)))) / z;
      gl_Position = place(uv, z);
    }`,
  fragmentShader: DEPTH_COMMON + /* glsl */ `
    void main() {
      if (edgeCut > 0.0 && vStretch > edgeCut) discard;
      gl_FragColor = vec4(colorAt(vUv) * feather(vUv), 1.0);
    }`,
});
const backMat = new THREE.ShaderMaterial({
  uniforms: depthUniforms,
  vertexShader: DEPTH_VERT + /* glsl */ `
    varying float vBackD;
    void main() {
      vUv = uv;
      vStretch = 0.0;
      // background disparity = min over a small neighbourhood (pushes silhouettes back)
      float d = 1.0;
      for (int j = -2; j <= 2; j++)
        for (int i = -3; i <= 3; i++)
          d = min(d, disp(uv + vec2(float(i) * 0.004, float(j) * 0.006)));
      vBackD = d;
      gl_Position = place(uv, zOf(d) * 1.01);
    }`,
  fragmentShader: DEPTH_COMMON + /* glsl */ `
    varying float vBackD;
    void main() {
      // colour from the nearest pixel that actually lies at the background depth
      vec2 best = vUv;
      float t = vBackD + 0.04;
      if (disp(vUv) > t) {
        for (int i = 1; i <= 10; i++) {
          float s = float(i) * 0.0035;
          vec2 c0 = vUv + vec2(s, 0.0), c1 = vUv - vec2(s, 0.0);
          vec2 c2 = vUv + vec2(0.0, s * 1.7), c3 = vUv - vec2(0.0, s * 1.7);
          if (disp(c0) <= t) { best = c0; break; }
          if (disp(c1) <= t) { best = c1; break; }
          if (disp(c2) <= t) { best = c2; break; }
          if (disp(c3) <= t) { best = c3; break; }
        }
      }
      gl_FragColor = vec4(colorAt(best) * feather(vUv), 1.0);
    }`,
});
const depthGeo = new THREE.PlaneGeometry(1, 1, SEG_X, SEG_Y);
const depthMesh = new THREE.Group();
const frontMesh = new THREE.Mesh(depthGeo, frontMat);
const backMesh = new THREE.Mesh(depthGeo, backMat);
frontMesh.frustumCulled = backMesh.frustumCulled = false;
frontMesh.renderOrder = 0;
backMesh.renderOrder = 1; // after the front layer, so hidden fragments fail the depth test early
depthMesh.add(frontMesh, backMesh);
stage.add(depthMesh);

// ------------------------------------------------------------------ flat / SBS screens
function screenMaterial(uvRect) {
  return new THREE.ShaderMaterial({
    uniforms: { map: { value: videoTex }, rect: { value: new THREE.Vector4(...uvRect) } },
    vertexShader: /* glsl */ `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D map; uniform vec4 rect; varying vec2 vUv;
      void main(){
        vec3 c = texture2D(map, rect.xy + vUv * rect.zw).rgb;
        float e = min(min(vUv.x, 1.0 - vUv.x), min(vUv.y, 1.0 - vUv.y));
        c *= smoothstep(0.0, 0.018, e);
        gl_FragColor = vec4(c, 1.0);
      }`,
  });
}
const screenGeo = new THREE.PlaneGeometry(1, 1);
const sbsLeft = new THREE.Mesh(screenGeo, screenMaterial([0, 0, 0.5, 1]));
const sbsRight = new THREE.Mesh(screenGeo, screenMaterial([0.5, 0, 0.5, 1]));
sbsLeft.layers.set(1); // three.js WebXR: left eye camera renders layer 1, right eye layer 2
sbsRight.layers.set(2);
const flatScreen = new THREE.Mesh(screenGeo, screenMaterial([0, 0.5, 1, 0.5]));
stage.add(sbsLeft, sbsRight, flatScreen);

function layout() {
  const tanX = Math.tan(THREE.MathUtils.degToRad(params.fov) / 2);
  const tanY = tanX / params.aspect;
  depthUniforms.tanX.value = tanX;
  depthUniforms.tanY.value = tanY;
  depthUniforms.strength.value = params.strength;
  depthUniforms.scale.value = params.distance;
  depthUniforms.edgeCut.value = params.layered ? 0.07 : 0;
  backMesh.visible = params.layered;
  // the stereo/flat screen sits at the convergence plane of the pre-rendered stereo
  const D = 3.0 * params.distance;
  depthUniforms.screenZ.value = 3.0;
  for (const m of [sbsLeft, sbsRight, flatScreen]) {
    m.position.set(0, 0, -D);
    m.scale.set(2 * tanX * D, 2 * tanY * D, 1);
  }
  depthMesh.visible = params.mode === 'depth';
  sbsLeft.visible = sbsRight.visible = params.mode === 'sbs';
  flatScreen.visible = params.mode === 'flat';
  panel.position.set(0, -0.62, -1.05);
}

// ------------------------------------------------------------------ media loading
function clipInfo() {
  return manifest.clips.find((c) => c.id === params.clip);
}
function hasSbs(clip = clipInfo(), model = params.model) {
  return clip.sbs.includes(model);
}
function hasRgbd(clip = clipInfo(), model = params.model) {
  return !(clip.sbsOnly || []).includes(model);
}
function fixMode() {
  if (params.mode === 'sbs' && !hasSbs()) params.mode = 'depth';
  if (params.mode === 'depth' && !hasRgbd()) params.mode = 'sbs';
}
function currentSrc() {
  const sbs = params.mode === 'sbs' || !hasRgbd();
  return `${MEDIA}/${params.clip}/${params.model}_${sbs ? 'sbs' : 'rgbd'}.mp4`;
}
let loadToken = 0;
function loadVideo({ keepTime = true } = {}) {
  const src = currentSrc();
  if (video.dataset.src === src) return;
  const t = keepTime ? video.currentTime : 0;
  const wasPlaying = !video.paused || video.dataset.wantPlay === '1';
  const token = ++loadToken;
  video.dataset.src = src;
  video.src = src;
  video.load();
  video.addEventListener(
    'loadedmetadata',
    () => {
      if (token !== loadToken) return;
      const sbs = src.endsWith('_sbs.mp4');
      params.aspect = sbs ? video.videoWidth / 2 / video.videoHeight : video.videoWidth / (video.videoHeight / 2);
      flatScreen.material.uniforms.rect.value.set(...(sbs ? [0, 0, 0.5, 1] : [0, 0.5, 1, 0.5]));
      depthUniforms.texel.value.set(1 / video.videoWidth, 1 / video.videoHeight);
      layout();
      if (keepTime && t > 0 && t < video.duration) video.currentTime = t;
      if (wasPlaying) video.play().catch(() => {});
    },
    { once: true },
  );
}

// ------------------------------------------------------------------ in-VR panel
const PANEL_W = 1280;
const PANEL_H = 360;
const panelCanvas = document.createElement('canvas');
panelCanvas.width = PANEL_W;
panelCanvas.height = PANEL_H;
const pctx = panelCanvas.getContext('2d');
const panelTex = new THREE.CanvasTexture(panelCanvas);
panelTex.colorSpace = THREE.SRGBColorSpace;
panelTex.anisotropy = 4;
const panel = new THREE.Mesh(
  new THREE.PlaneGeometry(0.72, (0.72 * PANEL_H) / PANEL_W),
  new THREE.MeshBasicMaterial({ map: panelTex, transparent: true }),
);
panel.rotation.x = -0.55;
panel.visible = false;
stage.add(panel);

let buttons = [];
let hoverId = null;
function drawPanel() {
  const g = pctx;
  g.clearRect(0, 0, PANEL_W, PANEL_H);
  g.fillStyle = 'rgba(12,14,13,0.86)';
  roundRect(g, 4, 4, PANEL_W - 8, PANEL_H - 8, 34);
  g.fill();
  g.strokeStyle = 'rgba(236,230,214,0.18)';
  g.lineWidth = 2;
  g.stroke();
  const clip = clipInfo();
  const model = manifest.models[params.model];
  g.fillStyle = '#d9b26a';
  g.font = '600 24px system-ui, sans-serif';
  g.fillText('DIFFERENT TRAINS', 40, 52);
  g.fillStyle = '#ece6d6';
  g.font = '600 34px system-ui, sans-serif';
  g.fillText(clip.title, 40, 96);
  g.fillStyle = '#9a958a';
  g.font = '26px system-ui, sans-serif';
  g.fillText(`${model.label}`, 40, 134);

  buttons = [];
  const row1 = 170;
  const row2 = 262;
  const h = 72;
  const btn = (id, label, x, y, w, on = false, disabled = false) => buttons.push({ id, label, x, y, w, h, on, disabled });
  btn('play', video.paused ? '▶  Play' : '❚❚  Pause', 40, row1, 190);
  btn('restart', '⟲', 240, row1, 80);
  btn('clip-', '◀', 340, row1, 70);
  btn('clip', 'Clip', 418, row1, 150);
  btn('clip+', '▶', 576, row1, 70);
  btn('model-', '◀', 666, row1, 70);
  btn('model', 'Model', 744, row1, 170);
  btn('model+', '▶', 922, row1, 70);
  btn('recenter', 'Recenter', 1012, row1, 228);

  btn('mode-depth', 'Depth 6DoF', 40, row2, 230, params.mode === 'depth', !hasRgbd());
  btn('mode-sbs', 'Stereo', 278, row2, 160, params.mode === 'sbs', !hasSbs());
  btn('mode-flat', 'Flat', 446, row2, 120, params.mode === 'flat');
  btn('depth-', 'Depth −', 586, row2, 150, false, params.mode !== 'depth');
  btn('depth+', 'Depth +', 744, row2, 150, false, params.mode !== 'depth');
  btn('dist-', 'Far', 914, row2, 100);
  btn('dist+', 'Near', 1022, row2, 100);
  btn('exit', '✕', 1140, row2, 100);

  for (const b of buttons) {
    g.globalAlpha = b.disabled ? 0.3 : 1;
    g.fillStyle = b.on ? 'rgba(217,178,106,0.9)' : hoverId === b.id ? 'rgba(236,230,214,0.22)' : 'rgba(236,230,214,0.08)';
    roundRect(g, b.x, b.y, b.w, b.h, 18);
    g.fill();
    g.fillStyle = b.on ? '#17130b' : '#ece6d6';
    g.font = '600 28px system-ui, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(b.label, b.x + b.w / 2, b.y + b.h / 2 + 1);
    g.textAlign = 'left';
    g.textBaseline = 'alphabetic';
  }
  g.globalAlpha = 1;
  panelTex.needsUpdate = true;
}
function roundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}
function buttonAt(uv) {
  const x = uv.x * PANEL_W;
  const y = (1 - uv.y) * PANEL_H;
  return buttons.find((b) => !b.disabled && x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) || null;
}

// ------------------------------------------------------------------ actions (shared by DOM + VR UI)
function cycle(list, cur, dir) {
  const i = list.indexOf(cur);
  return list[(i + dir + list.length) % list.length];
}
function setClip(id, { keepTime = false } = {}) {
  params.clip = id;
  const clip = clipInfo();
  if (!clip.models.includes(params.model)) params.model = clip.recommended || clip.models[0];
  [params.near, params.far] = clip.depthRange || [1.3, 7];
  depthUniforms.near.value = params.near;
  depthUniforms.far.value = params.far;
  fixMode();
  loadVideo({ keepTime });
  syncDom();
}
function setModel(id) {
  params.model = id;
  fixMode();
  loadVideo();
  syncDom();
}
function setMode(mode) {
  if (mode === 'sbs' && !hasSbs()) return;
  if (mode === 'depth' && !hasRgbd()) return;
  params.mode = mode;
  loadVideo();
  layout();
  syncDom();
}
function togglePlay() {
  video.muted = false;
  if (video.paused) {
    video.dataset.wantPlay = '1';
    video.play().catch(() => {});
  } else {
    video.dataset.wantPlay = '0';
    video.pause();
  }
}
let recenterPending = false;
function act(id) {
  const clip = clipInfo();
  switch (id) {
    case 'play': togglePlay(); break;
    case 'restart': video.currentTime = 0; break;
    case 'clip-': case 'clip+': case 'clip':
      setClip(cycle(manifest.clips.map((c) => c.id), params.clip, id === 'clip-' ? -1 : 1));
      break;
    case 'model-': case 'model+': case 'model':
      setModel(cycle(clip.models, params.model, id === 'model-' ? -1 : 1));
      break;
    case 'mode-depth': setMode('depth'); break;
    case 'mode-sbs': setMode('sbs'); break;
    case 'mode-flat': setMode('flat'); break;
    case 'depth-': params.strength = Math.max(0, +(params.strength - 0.2).toFixed(2)); break;
    case 'depth+': params.strength = Math.min(2, +(params.strength + 0.2).toFixed(2)); break;
    case 'dist-': params.distance = Math.min(2.5, +(params.distance + 0.15).toFixed(2)); break;
    case 'dist+': params.distance = Math.max(0.5, +(params.distance - 0.15).toFixed(2)); break;
    case 'recenter': recenterPending = true; break;
    case 'exit': renderer.xr.getSession()?.end(); break;
  }
  layout();
  syncDom();
}

// ------------------------------------------------------------------ XR controllers / hands / transient pointers
const raycaster = new THREE.Raycaster();
const tmpMat = new THREE.Matrix4();
const controllers = [0, 1].map((i) => {
  const c = renderer.xr.getController(i);
  const ray = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, -1)]),
    new THREE.LineBasicMaterial({ color: 0xd9b26a, transparent: true, opacity: 0.7 }),
  );
  ray.scale.z = 3;
  ray.visible = false;
  c.add(ray);
  c.userData = { ray, source: null, pressedHit: undefined, pressed: false };
  c.addEventListener('connected', (e) => {
    c.userData.source = e.data;
    // Vision Pro gaze+pinch arrives as 'transient-pointer': no visible ray for it
    ray.visible = e.data.targetRayMode === 'tracked-pointer';
  });
  c.addEventListener('disconnected', () => {
    c.userData.source = null;
    ray.visible = false;
  });
  c.addEventListener('selectstart', () => {
    c.userData.pressed = true;
    c.userData.pressedHit = undefined; // resolved in the next frame, when the pose is valid
  });
  c.addEventListener('select', () => {
    const hit = c.userData.pressedHit ?? hitTest(c);
    if (hit) act(hit.id);
    else panel.visible = !panel.visible; // select empty space toggles the panel
    c.userData.pressed = false;
  });
  c.addEventListener('selectend', () => (c.userData.pressed = false));
  scene.add(c);
  return c;
});
function hitTest(c) {
  if (!panel.visible || !c.userData.source) return null;
  tmpMat.identity().extractRotation(c.matrixWorld);
  raycaster.ray.origin.setFromMatrixPosition(c.matrixWorld);
  raycaster.ray.direction.set(0, 0, -1).applyMatrix4(tmpMat);
  const hit = raycaster.intersectObject(panel, false)[0];
  if (!hit) return null;
  return buttonAt(hit.uv);
}

// ------------------------------------------------------------------ recentering
const headPos = new THREE.Vector3();
const headQuat = new THREE.Quaternion();
const euler = new THREE.Euler();
function recenter() {
  const xrCam = renderer.xr.getCamera();
  xrCam.getWorldPosition(headPos);
  xrCam.getWorldQuaternion(headQuat);
  euler.setFromQuaternion(headQuat, 'YXZ');
  stage.position.copy(headPos);
  stage.rotation.set(0, euler.y, 0);
  floor.position.y = xrSpace === "local-floor" ? -headPos.y + 0.001 : -1.4;
}

// ------------------------------------------------------------------ enter VR
const enterBtn = $('#enter-vr');
async function initXR() {
  if (!navigator.xr) {
    enterBtn.textContent = isSecureContext ? 'WebXR not available' : 'Needs HTTPS for VR';
    return;
  }
  const ok = await navigator.xr.isSessionSupported('immersive-vr').catch(() => false);
  if (!ok) {
    enterBtn.textContent = 'VR not supported here';
    return;
  }
  enterBtn.disabled = false;
  enterBtn.textContent = 'Enter VR';
  enterBtn.addEventListener('click', async () => {
    const s = renderer.xr.getSession();
    if (s) return s.end();
    video.muted = false;
    video.dataset.wantPlay = '1';
    video.play().catch(() => {});
    const session = await navigator.xr.requestSession('immersive-vr', {
      optionalFeatures: ['local-floor', 'hand-tracking'],
    });
    // some runtimes don't grant local-floor; 'local' works everywhere (we recenter on the head anyway)
    const space = await session.requestReferenceSpace('local-floor').then(() => 'local-floor', () => 'local');
    renderer.xr.setReferenceSpaceType(space);
    xrSpace = space;
    await renderer.xr.setSession(session);
    recenterPending = true;
    panel.visible = true;
    enterBtn.textContent = 'Exit VR';
    session.addEventListener('end', () => {
      enterBtn.textContent = 'Enter VR';
      stage.position.set(0, 1.6, 0);
      stage.rotation.set(0, 0, 0);
      floor.position.y = -1.6;
      panel.visible = false;
    });
  });
}

// ------------------------------------------------------------------ DOM controls
const clipSel = $('#clip');
const modelSel = $('#model');
function syncDom() {
  if (!manifest) return;
  const clip = clipInfo();
  clipSel.value = params.clip;
  modelSel.innerHTML = clip.models
    .map((m) => `<option value="${m}">${manifest.models[m].label}${m === clip.recommended ? ' ★' : ''}${(clip.sbsOnly || []).includes(m) ? ' · stereo only' : clip.sbs.includes(m) ? ' · SBS' : ''}</option>`)
    .join('');
  modelSel.value = params.model;
  document.querySelectorAll('.seg button').forEach((b) => {
    b.classList.toggle('on', b.dataset.mode === params.mode);
    b.disabled = (b.dataset.mode === 'sbs' && !hasSbs()) || (b.dataset.mode === 'depth' && !hasRgbd());
  });
  $('#strength').value = params.strength;
  $('#strength-v').textContent = params.strength.toFixed(2);
  $('#distance').value = params.distance;
  $('#distance-v').textContent = params.distance.toFixed(2);
  $('#fov').value = params.fov;
  $('#fov-v').textContent = `${params.fov}°`;
  $('#play').textContent = video.paused ? 'Play' : 'Pause';
  const u = new URL(location.href);
  u.searchParams.set('clip', params.clip);
  u.searchParams.set('model', params.model);
  u.searchParams.set('mode', params.mode);
  history.replaceState(null, '', u);
  drawPanel();
}
clipSel.addEventListener('change', () => setClip(clipSel.value));
modelSel.addEventListener('change', () => setModel(modelSel.value));
document.querySelectorAll('.seg button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
for (const [id, key] of [['strength', 'strength'], ['distance', 'distance'], ['fov', 'fov']]) {
  $(`#${id}`).addEventListener('input', (e) => {
    params[key] = +e.target.value;
    layout();
    syncDom();
  });
}
$('#edgecut').addEventListener('change', (e) => { params.layered = e.target.checked; layout(); });
$('#wiggle').addEventListener('change', (e) => { params.wiggle = e.target.checked; });
$('#play').addEventListener('click', togglePlay);
video.addEventListener('play', syncDom);
video.addEventListener('pause', syncDom);
window.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
  if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
  if (e.key === '1') setMode('depth');
  if (e.key === '2') setMode('sbs');
  if (e.key === '3') setMode('flat');
  if (e.key === 'ArrowRight') act('model+');
  if (e.key === 'ArrowLeft') act('model-');
});

function resize() {
  const w = innerWidth;
  const h = innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);

// ------------------------------------------------------------------ loop
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const t = clock.getElapsedTime();
  if (renderer.xr.isPresenting) {
    if (recenterPending) {
      recenter();
      recenterPending = false;
    }
    let newHover = null;
    for (const c of controllers) {
      if (!c.userData.source) continue;
      const hit = hitTest(c);
      if (c.userData.pressed && c.userData.pressedHit === undefined) c.userData.pressedHit = hit;
      if (hit && c.userData.source.targetRayMode !== 'transient-pointer') newHover = hit.id;
    }
    if (newHover !== hoverId) {
      hoverId = newHover;
      drawPanel();
    }
  } else {
    if (params.wiggle) {
      // gentle sway so the depth reads on a flat monitor
      camera.position.set(Math.sin(t * 0.9) * 0.1, 1.6 + Math.sin(t * 0.45) * 0.03, 0);
      camera.lookAt(controls.target);
    } else {
      controls.update();
    }
  }
  renderer.render(scene, camera);
});
controls.addEventListener('start', () => {
  if (params.wiggle) {
    params.wiggle = false;
    $('#wiggle').checked = false;
  }
});

// ------------------------------------------------------------------ boot
async function boot() {
  resize();
  manifest = await (await fetch(`${MEDIA}/manifest.json`)).json();
  clipSel.innerHTML = manifest.clips.map((c) => `<option value="${c.id}">${c.title}</option>`).join('');
  const q = new URLSearchParams(location.search);
  const clip = manifest.clips.find((c) => c.id === q.get('clip')) || manifest.clips[0];
  params.clip = clip.id;
  params.model = clip.models.includes(q.get('model')) ? q.get('model') : clip.recommended || clip.models[0];
  [params.near, params.far] = clip.depthRange || [1.3, 7];
  depthUniforms.near.value = params.near;
  depthUniforms.far.value = params.far;
  const mode = q.get('mode');
  if (mode === 'sbs' && hasSbs()) params.mode = 'sbs';
  else if (mode === 'flat') params.mode = 'flat';
  fixMode();
  loadVideo({ keepTime: false });
  layout();
  syncDom();
  initXR();
  const hint = $('#hint');
  hint.innerHTML = isSecureContext
    ? 'Quest 3 / Vision Pro: open this page in the headset browser and press <b>Enter VR</b>. In VR, point + trigger (or pinch) on the panel; select empty space to show it.'
    : `WebXR needs a secure context. On the headset open <code>https://&lt;this-PC-IP&gt;:3881/vr.html</code> (run <code>npm run dev:vr</code>) and accept the certificate.`;
}
boot();

// test hook (used by tools/vr/check_vr.mjs)
window.__vr = { params, camera, video, layout, setMode, setModel, setClip, act };
