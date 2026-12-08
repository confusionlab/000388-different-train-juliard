// Different Trains — the quartet in a 3D railway coach (WebXR: Quest 3 / Vision Pro).
//
// Coach: public/train/coach.glb (tools/train3d/build_coach.py). Every static surface carries a second UV set
// with a Cycles-baked lightmap (public/train/coach_lightmap.jpg, irradiance / lmax in sRGB), rendered as
// albedo x lightmap with unlit materials: path-traced daylight for almost no GPU cost.
// Windows: a motion-blurred landscape scrolls past, sampled along the real view ray so it has parallax.
// Quartet: green-screen footage, keyed with CorridorKey (people only, no chairs), made stereoscopic with
// StereoPilot wide; public/train/people.json describes the video and where it sits in the coach.
// Look: a film grade (warm, slightly faded, lifted blacks, grain) is applied in every material, in VR too.
import '../vr/style.css';
import * as THREE from 'three';
import { createCoach } from './coach.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const $ = (s) => document.querySelector(s);
const BASE = '/train';

const params = { grade: 1, exposure: 1, speed: 22, people: true };
// where the viewer sits: across the aisle from the quartet, looking at the far (window) wall (+z)
const VIEW = new THREE.Vector3(0.95, 1.2, -0.42); // standing in the aisle, at its near edge

// ------------------------------------------------------------------ renderer / scene
const canvas = $('#xr-canvas');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.xr.enabled = true;
renderer.xr.setFoveation(0.3);
renderer.toneMapping = THREE.AgXToneMapping;
renderer.toneMappingExposure = 1.0;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0b0a);
const camera = new THREE.PerspectiveCamera(66, 1, 0.03, 200);
camera.position.copy(VIEW);
camera.layers.enable(1); // desktop shows the left eye of the stereo quartet
const controls = new OrbitControls(camera, canvas);
controls.target.set(VIEW.x, 0.85, 1.0);
controls.enableDamping = true;
controls.minDistance = 0.3;
controls.maxDistance = 3.0;
controls.update();

// everything in the coach hangs off `world`; in VR it is moved so VIEW lands on the user's head
const world = new THREE.Group();
scene.add(world);

// ------------------------------------------------------------------ film grade (shared GLSL)
const gradeUniforms = { uGrade: { value: 1 }, uTime: { value: 0 }, uExposure: { value: 1 } };
const GRADE_GLSL = /* glsl */ `
  uniform float uGrade, uTime, uExposure;
  vec3 filmGrade(vec3 c) {
    vec3 g = c;
    float l = dot(g, vec3(0.299, 0.587, 0.114));
    g = mix(vec3(l), g, 0.8);               // a little desaturated
    g *= vec3(1.04, 1.0, 0.93);             // slightly warm, like the composite
    g = g * 0.9 + vec3(0.045, 0.04, 0.03);  // lifted blacks, soft whites (old print)
    float n = fract(sin(dot(gl_FragCoord.xy + floor(uTime * 24.0) * 37.0, vec2(12.9898, 78.233))) * 43758.5453);
    g += (n - 0.5) * 0.045;                 // grain, 24 fps
    return mix(c, g, uGrade);
  }
`;
function addGrade(material) {
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, gradeUniforms);
    shader.fragmentShader = GRADE_GLSL + shader.fragmentShader.replace(
      '#include <colorspace_fragment>',
      '#include <colorspace_fragment>\n gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);',
    );
  };
  material.customProgramCacheKey = () => 'graded';
  return material;
}

// ------------------------------------------------------------------ coach (src/train/coach.js)
const coach = createCoach({ addGrade, gradeUniforms, GRADE_GLSL, base: BASE });
let coachLoaded = false;

// ------------------------------------------------------------------ quartet (stereo video with alpha)
const video = document.createElement('video');
video.crossOrigin = 'anonymous';
video.playsInline = true;
video.setAttribute('playsinline', '');
video.loop = true;
video.preload = 'auto';
video.muted = true;
const vtex = new THREE.VideoTexture(video);
vtex.colorSpace = THREE.NoColorSpace; // raw values, graded like everything else
vtex.minFilter = vtex.magFilter = THREE.LinearFilter;
vtex.generateMipmaps = false;
const peopleGroup = new THREE.Group();
world.add(peopleGroup);
function peopleMaterial(eye, rect) {
  // layout: top half = left | right colour, bottom half = left | right alpha (CorridorKey matte);
  // rect = (u0, v0, du, dv) of the eye frame this group shows
  return new THREE.ShaderMaterial({
    uniforms: { map: { value: vtex }, eye: { value: eye }, rect: { value: new THREE.Vector4(...rect) }, ...gradeUniforms },
    vertexShader: /* glsl */ `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: GRADE_GLSL + /* glsl */ `
      uniform sampler2D map; uniform float eye; uniform vec4 rect; varying vec2 vUv;
      void main(){
        vec2 q = rect.xy + vUv * rect.zw;            // position in the eye frame
        vec2 c = vec2(eye * 0.5 + q.x * 0.5, 0.5 + q.y * 0.5);
        vec2 a = vec2(eye * 0.5 + q.x * 0.5, q.y * 0.5);
        float alpha = texture2D(map, a).r;
        if (alpha < 0.02) discard;
        vec3 col = texture2D(map, c).rgb;
        gl_FragColor = vec4(filmGrade(col), smoothstep(0.02, 0.98, alpha));
      }`,
    transparent: true,
    depthWrite: false,
  });
}
async function loadPeople() {
  const cfg = await fetch(`${BASE}/people.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  if (!cfg) return;
  video.src = `${BASE}/${cfg.video}`;
  // the frame is cfg.frame_m wide/high at the musicians' depth; each group shows a rectangle of it
  for (const g of cfg.groups) {
    const [u0, v0, u1, v1] = g.uv;
    const geo = new THREE.PlaneGeometry((u1 - u0) * cfg.frame_m[0], (v1 - v0) * cfg.frame_m[1]);
    const rect = [u0, v0, u1 - u0, v1 - v0];
    const left = new THREE.Mesh(geo, peopleMaterial(0, rect));
    const right = new THREE.Mesh(geo, peopleMaterial(1, rect));
    left.layers.set(1); // three.js WebXR: left eye renders layer 1, right eye layer 2
    right.layers.set(2);
    for (const m of [left, right]) {
      m.position.fromArray(g.position);
      m.rotation.y = Math.PI; // face the viewer (who looks along +z)
      m.renderOrder = 5;
      peopleGroup.add(m);
    }
  }
}

// ------------------------------------------------------------------ VR: recenter VIEW onto the head
let xrSpace = 'local-floor';
let recenterPending = false;
const headPos = new THREE.Vector3();
const headQuat = new THREE.Quaternion();
const eul = new THREE.Euler();
function recenter() {
  const frame = renderer.xr.getFrame();
  const ref = renderer.xr.getReferenceSpace();
  const pose = frame && ref ? frame.getViewerPose(ref) : null;
  if (!pose) return false;
  const { position: p, orientation: o } = pose.transform;
  if (xrSpace === 'local-floor' && p.y < 0.5) return false;
  headPos.set(p.x, p.y, p.z);
  headQuat.set(o.x, o.y, o.z, o.w);
  eul.setFromQuaternion(headQuat, 'YXZ');
  // the head looks along -z in XR; the coach's VIEW looks along +z: rotate by yaw + PI
  const yaw = eul.y + Math.PI;
  world.rotation.set(0, yaw, 0);
  const v = new THREE.Vector3(VIEW.x, 0, VIEW.z).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
  world.position.set(headPos.x - v.x, xrSpace === 'local-floor' ? 0 : headPos.y - VIEW.y, headPos.z - v.z);
  return true;
}

const enterBtn = $('#enter-vr');
async function initXR() {
  if (!navigator.xr || !(await navigator.xr.isSessionSupported('immersive-vr').catch(() => false))) {
    enterBtn.textContent = isSecureContext ? 'VR not supported here' : 'Needs HTTPS for VR';
    return;
  }
  enterBtn.disabled = false;
  enterBtn.textContent = 'Enter VR';
  enterBtn.addEventListener('click', async () => {
    const s = renderer.xr.getSession();
    if (s) return s.end();
    video.muted = false;
    video.play().catch(() => {});
    const IS_VISIONOS = /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1;
    const session = await navigator.xr.requestSession('immersive-vr', {
      optionalFeatures: IS_VISIONOS ? ['local-floor'] : ['local-floor', 'hand-tracking'],
    });
    xrSpace = await session.requestReferenceSpace('local-floor').then(() => 'local-floor', () => 'local');
    renderer.xr.setReferenceSpaceType(xrSpace);
    await renderer.xr.setSession(session);
    recenterPending = true;
    enterBtn.textContent = 'Exit VR';
    session.addEventListener('end', () => {
      enterBtn.textContent = 'Enter VR';
      world.position.set(0, 0, 0);
      world.rotation.set(0, 0, 0);
    });
  });
  // select (trigger / pinch): play-pause; squeeze or a second hand: recenter
  for (const i of [0, 1, 2, 3]) {
    const c = renderer.xr.getController(i);
    c.addEventListener('select', togglePlay);
    c.addEventListener('squeeze', () => (recenterPending = true));
    scene.add(c);
  }
}

// ------------------------------------------------------------------ UI
function togglePlay() {
  video.muted = false;
  if (video.paused) video.play().catch(() => {});
  else video.pause();
}
function sync() {
  $('#grade-v').textContent = params.grade.toFixed(2);
  $('#exposure-v').textContent = params.exposure.toFixed(2);
  $('#speed-v').textContent = `${params.speed} m/s`;
  $('#play').textContent = video.paused ? 'Play' : 'Pause';
  gradeUniforms.uGrade.value = params.grade;
  renderer.toneMappingExposure = params.exposure;
  peopleGroup.visible = params.people;
}
for (const [id, key] of [['grade', 'grade'], ['exposure', 'exposure'], ['speed', 'speed']]) {
  $(`#${id}`).addEventListener('input', (e) => { params[key] = +e.target.value; sync(); });
}
$('#people').addEventListener('change', (e) => { params.people = e.target.checked; sync(); });
$('#play').addEventListener('click', togglePlay);
video.addEventListener('play', sync);
video.addEventListener('pause', sync);
addEventListener('keydown', (e) => { if (e.code === 'Space') { e.preventDefault(); togglePlay(); } });

function resize() {
  renderer.setSize(innerWidth, innerHeight, false);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);

// ------------------------------------------------------------------ loop
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.1);
  gradeUniforms.uTime.value += dt;
  coach.update(dt, params);
  if (renderer.xr.isPresenting) {
    if (recenterPending && recenter()) recenterPending = false;
  } else {
    controls.update();
  }
  renderer.render(scene, camera);
});

// test hook
window.__train = { params, camera, controls, video, world, peopleGroup, sync, get loaded() { return coachLoaded; } };

resize();
sync();
coach.load(world).then(() => (coachLoaded = true)).catch((e) => console.error('coach load failed', e));
loadPeople();
initXR();
$('#hint').innerHTML = isSecureContext
  ? 'Quest 3 / Vision Pro: press <b>Enter VR</b>. Trigger / pinch: play-pause. Squeeze: recenter.'
  : 'WebXR needs HTTPS: open <code>https://&lt;this-PC-IP&gt;:3881/train.html</code> on the headset.';
