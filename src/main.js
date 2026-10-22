import './style.css';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { SSAOPass } from 'three/addons/postprocessing/SSAOPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { Reflector } from 'three/addons/objects/Reflector.js';

const $ = (s) => document.querySelector(s);
let needsRender = true;
const canvas = $('#canvas');
const stage = $('.stage');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.6));
renderer.shadowMap.enabled = true;
renderer.shadowMap.autoUpdate = false;
renderer.shadowMap.needsUpdate = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1;
renderer.info.autoReset = false;
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xb7ad94);
const camera = new THREE.PerspectiveCamera(50, 1, 0.025, 140);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.075;
controls.minDistance = 0.08;
controls.maxDistance = 35;
controls.maxPolarAngle = Math.PI * 0.95;
controls.screenSpacePanning = true;
controls.zoomSpeed = 0.65;
controls.rotateSpeed = 0.45;

const pmrem = new THREE.PMREMGenerator(renderer);
const room = new RoomEnvironment();
const environment = pmrem.fromScene(room, 0.04);
scene.environment = environment.texture;
scene.environmentIntensity = 0.25;
room.dispose();
pmrem.dispose();

scene.add(new THREE.HemisphereLight(0xffe6be, 0x4c3a26, 0.25));
const illumination = new THREE.Group();
scene.add(illumination);
for (const side of [-1, 1]) {
  for (const z of [-4.5, -1.5, 1.5, 4.5]) {
    const light = new THREE.PointLight(0xffe8c3, 2.0, 7, 2);
    light.position.set(side * 1.95, 2.15, z);
    illumination.add(light);
  }
}
const sun = new THREE.DirectionalLight(0xffebca, 1.3);
sun.position.set(-5, 8, 3);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.camera.left = -8;
sun.shadow.camera.right = 8;
sun.shadow.camera.top = 8;
sun.shadow.camera.bottom = -8;
sun.shadow.camera.near = 0.1;
sun.shadow.camera.far = 30;
sun.shadow.normalBias = 0.015;
sun.shadow.bias = -0.00012;
scene.add(sun);
const fill = new THREE.DirectionalLight(0xc9d4dd, 0.30);
fill.position.set(4, 3, -2);
scene.add(fill);

const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const ssao = new SSAOPass(scene, camera, 800, 600);
ssao.kernelRadius = 0.12;
ssao.minDistance = 0.001;
ssao.maxDistance = 0.16;
composer.addPass(ssao);
composer.addPass(new OutputPass());

const studio = new THREE.Group();
studio.visible = false;
scene.add(studio);
const ground = new THREE.Mesh(
  new THREE.PlaneGeometry(200, 200),
  new THREE.MeshStandardMaterial({ color: 0x726851, roughness: 1 }),
);
ground.rotation.x = -Math.PI / 2;
ground.position.y = 0.068;
ground.receiveShadow = true;
studio.add(ground);

let train, seatInspection, manifest, currentMode = 'interior', currentCamera = 'Window_Bay';
let ready = false, selectedSeat, selectionBox;
let seatModules = [];
const mirrors = [];
const materialNames = [
  ['walnut-panels', 'Dark walnut panels'], ['walnut-trim', 'Figured walnut frames'],
  ['olive-velvet', 'Olive velvet'], ['runner-carpet', 'Woven Persian runner'],
  ['aged-brass', 'Patinated brass'], ['ivory-ceiling', 'Ivory ceiling'],
  ['brown-leather', 'Luggage leather'], ['carved-walnut', 'Carved walnut relief'],
  ['frosted-glass', 'Frosted milk glass'], ['oak-floor', 'Oak floorboards'],
  ['woven-canvas', 'Woven rack cords & blanket'], ['countryside', 'Countryside backdrop'],
];
for (const [id, name] of materialNames) {
  const button = document.createElement('button');
  button.className = 'swatch';
  button.title = name;
  button.setAttribute('aria-label', 'Preview ' + name + ' texture');
  const image = document.createElement('img');
  image.src = '/textures/' + id + '_basecolor.png';
  image.alt = '';
  button.append(image);
  button.addEventListener('click', () => {
    $('#material-title').textContent = name;
    $('#material-preview').src = image.src;
    $('#material-preview').alt = name + ' texture generated with imagegen';
    $('#texture-download').href = image.src;
    $('#material-dialog').showModal();
  });
  $('#material-grid').append(button);
}
for (const b of document.querySelectorAll('[data-close]')) {
  b.addEventListener('click', () => document.getElementById(b.dataset.close).close());
}
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
    }
  });
}
$('#render-gallery').addEventListener('click', () => $('#gallery-dialog').showModal());

function fromBlender(p) { return new THREE.Vector3(p[0], p[2], -p[1]); }

function setCamera(name, animate = true) {
  if (!manifest) return;
  currentCamera = name;
  const view = manifest.cameras.find((item) => item.name === name);
  if (!view) return;
  const p = fromBlender(view.blenderPosition);
  const t = fromBlender(view.blenderTarget);
  if (animate && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    transition = { start: performance.now(), from: camera.position.clone(), to: p, targetFrom: controls.target.clone(), targetTo: t };
  } else { camera.position.copy(p); controls.target.copy(t); }
  camera.fov = name === 'Cutaway' ? 40 : name === 'Seat_Detail' ? 41 : name === 'Aisle' ? 59 : 53;
  camera.updateProjectionMatrix();
  needsRender = true;
  document.querySelectorAll('[data-camera]').forEach((b) => b.classList.toggle('active', b.dataset.camera === name));
}

let transition;
function setMode(mode) {
  if (!ready) return;
  currentMode = mode;
  transition = undefined;
  clearSelection();
  studio.visible = mode === 'seat';
  train.visible = mode !== 'seat';
  $('#seats-visible').checked = true;
  $('#roof-visible').checked = mode === 'interior';
  $('#wall-visible').checked = mode === 'interior';
  $('#partitions-visible').checked = mode === 'interior';
  if (mode === 'seat') {
    camera.position.set(2.05, 1.75, 2.8);
    controls.target.set(0, 0.83, 0);
    camera.fov = 42;
    scene.background.set(0x958a72);
    scene.environmentIntensity = 0.45;
    sun.intensity = 1.8;
    illumination.visible = false;
    $('.camera-bar').style.visibility = 'hidden';
  } else {
    scene.background.set(mode === 'cutaway' ? 0xb0a58c : 0xb7ad94);
    scene.environmentIntensity = mode === 'cutaway' ? 0.40 : 0.25;
    sun.intensity = mode === 'cutaway' ? 1.7 : 1.3;
    illumination.visible = true;
    $('.camera-bar').style.visibility = 'visible';
    setCamera(mode === 'cutaway' ? 'Cutaway' : 'Window_Bay', false);
  }
  camera.updateProjectionMatrix();
  document.querySelectorAll('.mode').forEach((b) => {
    const active = b.dataset.mode === mode;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
  $('#view-label').textContent = mode === 'seat' ? '03 — MODULAR SEAT' : mode === 'cutaway' ? '02 — CARRIAGE CUTAWAY' : '01 — INTERIOR';
  updateVisibility();
  controls.update();
  needsRender = true;
}

function updateVisibility() {
  if (!train) return;
  train.getObjectByName('Seats_Modular').visible = $('#seats-visible').checked;
  train.getObjectByName('Roof_Clerestory').visible = $('#roof-visible').checked;
  train.getObjectByName('Wall_Right').visible = $('#wall-visible').checked;
  train.getObjectByName('Compartment_Partitions').visible = $('#partitions-visible').checked;
  train.getObjectByName('Outside_Backdrop').visible = currentMode === 'interior';
  const mirrorGroup = train.getObjectByName('Realtime_Mirrors');
  if (mirrorGroup) mirrorGroup.visible = currentMode === 'interior' && $('#partitions-visible').checked;
  for (const group of ['Brass_Fittings', 'Luggage_Racks', 'Luggage_Props']) {
    train.getObjectByName(group).children.forEach((ob) => {
      const box = new THREE.Box3().setFromObject(ob);
      ob.visible = currentMode !== 'cutaway' || box.getCenter(new THREE.Vector3()).x < 0;
    });
  }
  if (selectionBox) selectionBox.visible = $('#seats-visible').checked;
  renderer.shadowMap.needsUpdate = true;
  needsRender = true;
}

for (const b of document.querySelectorAll('[data-mode]')) b.addEventListener('click', () => setMode(b.dataset.mode));
for (const b of document.querySelectorAll('[data-camera]')) {
  b.addEventListener('click', () => {
    if (!ready) return;
    if (currentMode !== 'interior') setMode('interior');
    setCamera(b.dataset.camera);
  });
}
$('#reset-camera').addEventListener('click', () => {
  if (currentMode === 'seat') setMode('seat');
  else setCamera(currentMode === 'cutaway' ? 'Cutaway' : currentCamera);
});
for (const id of ['seats-visible', 'roof-visible', 'wall-visible', 'partitions-visible']) {
  $('#' + id).addEventListener('change', updateVisibility);
}
$('#wireframe').addEventListener('change', (event) => {
  scene.traverse((ob) => {
    if (!ob.isMesh || ob === ground) return;
    for (const mat of Array.isArray(ob.material) ? ob.material : [ob.material]) mat.wireframe = event.target.checked;
  });
  needsRender = true;
});
$('#exposure').addEventListener('input', (event) => {
  renderer.toneMappingExposure = Number(event.target.value);
  $('#exposure-value').value = Number(event.target.value).toFixed(1);
  needsRender = true;
});

function clearSelection() {
  selectedSeat = undefined;
  $('#seat-selection').hidden = true;
  if (selectionBox) { scene.remove(selectionBox); selectionBox.geometry.dispose(); selectionBox.material.dispose(); selectionBox = undefined; }
  needsRender = true;
}
const ray = new THREE.Raycaster();
let pointerStart;
canvas.addEventListener('pointerdown', (e) => { pointerStart = [e.clientX, e.clientY]; });
canvas.addEventListener('pointerup', (e) => {
  if (!ready || currentMode === 'seat' || !pointerStart || Math.hypot(e.clientX - pointerStart[0], e.clientY - pointerStart[1]) > 4) return;
  const rect = canvas.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1), camera);
  const hits = ray.intersectObjects(train.children, true);
  const hit = hits.find((h) => {
    let o = h.object;
    while (o && o !== train) { if (!o.visible) return false; o = o.parent; }
    return true;
  });
  clearSelection();
  if (!hit) return;
  let seat = hit.object;
  while (seat && !seat.name.startsWith('Seat_')) seat = seat.parent;
  if (!seat || !seatModules.includes(seat)) return;
  selectedSeat = seat;
  selectionBox = new THREE.BoxHelper(seat, 0xdbc590);
  scene.add(selectionBox);
  $('#seat-selection').hidden = false;
  $('#selected-name').textContent = seat.name.replaceAll('_', ' ');
  needsRender = true;
});
$('#inspect-seat').addEventListener('click', () => setMode('seat'));

const keys = new Set();
canvas.addEventListener('keydown', (event) => {
  if (['w', 'a', 's', 'd', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
    keys.add(event.key); event.preventDefault(); transition = undefined;
  }
});
window.addEventListener('keyup', (e) => keys.delete(e.key));
window.addEventListener('blur', () => keys.clear());
controls.addEventListener('start', () => { transition = undefined; });

const resize = () => {
  const w = stage.clientWidth, h = stage.clientHeight;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h, false);
  composer.setSize(w, h);
  needsRender = true;
};
new ResizeObserver(resize).observe(stage);
resize();

function createMirrors() {
  const group = new THREE.Group();
  group.name = 'Realtime_Mirrors';
  train.add(group);
  function addMirror(x, y, z, width, height, facing) {
    const mirror = new Reflector(new THREE.PlaneGeometry(width, height), {
      color: 0xd8d2bf, textureWidth: 768, textureHeight: 512, clipBias: 0.003,
    });
    mirror.position.copy(fromBlender([x, y, z]));
    if (facing > 0) mirror.rotation.y = Math.PI;
    mirror.userData.normal = new THREE.Vector3(0, 0, -facing);
    mirror.castShadow = false;
    const original = mirror.onBeforeRender.bind(mirror);
    mirror.onBeforeRender = (r, s, c, ...rest) => {
      if (c !== camera || s.overrideMaterial) return;
      // Only one mirror is rendered recursively; the rest use the physical
      // underlying silver surfaces while this reflection is being captured.
      const visible = mirrors.map((m) => m.visible);
      for (const other of mirrors) if (other !== mirror) other.visible = false;
      original(r, s, c, ...rest);
      mirrors.forEach((m, i) => { if (m !== mirror) m.visible = visible[i]; });
    };
    group.add(mirror);
    mirrors.push(mirror);
  }
  for (const y of [-5.5, -2.75, 0, 2.75, 5.5]) {
    for (const side of [-1, 1]) {
      for (const facing of [-1, 1]) addMirror(side * 0.965, y + facing * 0.067, 1.96, 0.798, 0.458, facing);
    }
  }
  for (const side of [-1, 1]) {
    for (const x of [-0.995, 0.995]) addMirror(x, side * 6.232, 1.74, 0.668, 0.888, -side);
  }
}
const mirrorFrustum = new THREE.Frustum();
const mirrorProjection = new THREE.Matrix4();
function updateMirrors() {
  if (!ready || currentMode !== 'interior') return;
  camera.updateMatrixWorld();
  mirrorProjection.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  mirrorFrustum.setFromProjectionMatrix(mirrorProjection);
  const visible = mirrors.filter((mirror) =>
    mirror.userData.normal.dot(camera.position.clone().sub(mirror.position)) > 0
    && mirrorFrustum.containsPoint(mirror.position),
  ).sort((a, b) => camera.position.distanceToSquared(a.position) - camera.position.distanceToSquared(b.position))
    .slice(0, innerWidth < 680 ? 1 : 2);
  for (const mirror of mirrors) mirror.visible = visible.includes(mirror);
}

async function load() {
  try {
    const response = await fetch('/models/scene-manifest.json');
    if (!response.ok) throw new Error('The scene manifest could not be loaded.');
    manifest = await response.json();
    const loader = new GLTFLoader();
    const gltf = await loader.loadAsync('/models/train-interior.glb', (e) => {
      const pct = e.total ? Math.min(92, e.loaded / e.total * 92) : 25;
      $('#loading-progress').style.width = pct + '%';
      $('#loading-text').textContent = e.total ? 'Opening the carriage… ' + Math.round(pct) + '%' : 'Opening the carriage…';
    });
    train = gltf.scene;
    scene.add(train);
    const anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    train.traverse((ob) => {
      if (!ob.isMesh) return;
      ob.castShadow = true;
      ob.receiveShadow = true;
      for (const material of Array.isArray(ob.material) ? ob.material : [ob.material]) {
        if (material.map) material.map.anisotropy = anisotropy;
        if (material.normalMap) material.normalMap.anisotropy = anisotropy;
        if (material.name.includes('Clear carriage')) { ob.castShadow = false; material.roughness = 0.03; }
        if (material.name.includes('Antique silver')) { material.envMapIntensity = 0.25; }
      }
    });
    train.getObjectByName('Outside_Backdrop').traverse((ob) => { if (ob.isMesh) ob.castShadow = false; });
    seatModules = train.getObjectByName('Seats_Modular').children;
    seatInspection = seatModules[0].clone(true);
    seatInspection.position.set(0, 0, 0);
    seatInspection.quaternion.identity();
    studio.add(seatInspection);
    createMirrors();
    ready = true;
    $('#geometry-label').textContent = manifest.separateSeatObjects + ' SEAT MODULES · ' + (manifest.evaluatedTriangles / 1000).toFixed(0) + 'K TRIANGLES';
    $('#loading-progress').style.width = '100%';
    setMode('interior');
    $('#loading').classList.add('loaded');
    $('#loading').setAttribute('aria-hidden', 'true');
    window.trainViewer = {
      ready: true, manifest, scene, camera, controls, train,
      seatModules, setMode, setCamera,
      snapshot: () => ({
        mode: currentMode, camera: currentCamera, seats: seatModules.length,
        shellContainsSeats: !!train.getObjectByName('Train_Shell').getObjectByName('Seats_Modular'),
        seatGeometryShared: seatModules.every((s) => {
          const a = []; s.traverse((o) => { if (o.isMesh) a.push(o.geometry.uuid); });
          const b = []; seatModules[0].traverse((o) => { if (o.isMesh) b.push(o.geometry.uuid); });
          return JSON.stringify(a) === JSON.stringify(b);
        }),
        render: { calls: renderer.info.render.calls, triangles: renderer.info.render.triangles },
        viewport: [stage.clientWidth, stage.clientHeight],
      }),
    };
  } catch (error) {
    console.error(error);
    $('#loading-text').textContent = 'The model could not be opened. ' + error.message;
    $('#loading').setAttribute('role', 'alert');
  }
}
load();
let previous = performance.now();
renderer.setAnimationLoop((now) => {
  const dt = Math.min((now - previous) / 1000, 0.05); previous = now;
  if (!ready) return;
  if (transition) {
    const t = Math.min(1, (now - transition.start) / 850);
    const s = t * t * (3 - 2 * t);
    camera.position.lerpVectors(transition.from, transition.to, s);
    controls.target.lerpVectors(transition.targetFrom, transition.targetTo, s);
    if (t === 1) transition = undefined;
  }
  if (keys.size && currentMode === 'interior') {
    const forward = new THREE.Vector3(); camera.getWorldDirection(forward); forward.y = 0; forward.normalize();
    const right = new THREE.Vector3().crossVectors(forward, camera.up).normalize();
    const movement = new THREE.Vector3();
    if (keys.has('w') || keys.has('ArrowUp')) movement.add(forward);
    if (keys.has('s') || keys.has('ArrowDown')) movement.sub(forward);
    if (keys.has('d')) movement.add(right);
    if (keys.has('a')) movement.sub(right);
    movement.multiplyScalar(dt * 1.6);
    camera.position.add(movement); controls.target.add(movement);
  }
  const changed = controls.update();
  if (!needsRender && !changed && !transition && keys.size === 0) return;
  updateMirrors();
  renderer.info.reset();
  composer.render();
  needsRender = false;
});
