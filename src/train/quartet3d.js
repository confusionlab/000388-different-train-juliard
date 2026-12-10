// The quartet as four animated 3D characters (the alternative to the stereo video layers in main.js).
//
// Assets: public/train/quartet3d/<person>.glb (skinned character + instrument and bow on two extra bones, one
// baked clip of the whole performance segment, one key per source frame, Draco geometry, KTX2 textures),
// quartet.json (seats, scale, segment) and audio.m4a (the segment's sound). The motion is captured from the footage
// (tools/train3d/perf_*.py) and built by quartet3d_{dump,build,pack}.py; see docs/TRAIN.md, "3D quartet".
//
// Clock. The 3D quartet has its own clock and sound: `audio` (public/train/quartet3d/audio.m4a), which covers the whole
// captured segment and loops. The keyed video of main.js covers only part of it: segment time = video time +
// meta.segment.video_offset_s (0: both start at 94.0 s of the take). main.js hands play state and time over when the
// mode changes; until the audio can play (or if it is missing) the video element is the clock, as before.
//
// Interface (main.js):
//   const q3d = createQuartet3D({ renderer, world, video, base, gradeUniforms, GRADE_GLSL, compUniforms, COMP_GLSL, addGrade });
//   await q3d.load(coachLayout)      // lazy: first time the 3D quartet is shown
//   q3d.setVisible(on)
//   q3d.update(probe)                // per frame: pose from the clock (q3d.audio, else the video), light from the ambient probe
//   q3d.audio                        // HTMLAudioElement of the segment (null until loaded); q3d.videoOffset (s)
//   q3d.renderMatte(scene)           // the players into main.js's shadow matte (R aisle seat, G window seat)
//   q3d.button                       // in-world "Video | 3D" switch for VR (a mesh; main.js ray-tests it)
//
// Light (no scene lights; the coach is lightmapped, so everything is done in the material, in coach space):
//   * fill: the ambient probe's light on things facing the aisle, shaped by the normal (more from the windows
//     across the aisle and from above, less from the floor);
//   * key: the window wall right behind the players (+z), as a wrapped diffuse term plus a real specular lobe;
//     on skin the wrap is wider and its terminator turns warm (a cheap stand-in for subsurface scattering);
//   * reflections: the coach's HDR reflection probe as specular radiance (and on the instruments' varnish);
//   * the aisle-seat players shade the window-seat players through the same matte that shades the coach;
//   * the shared film print: filmGrade() last, like every coach material.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { DRACOLoader } from 'three/addons/loaders/DRACOLoader.js';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { EXRLoader } from 'three/addons/loaders/EXRLoader.js';
import { createHumanizer, HUMANIZE_DEFAULTS, HUMANIZE_LAYERS } from './humanize.js';
import { createCorrector, CORRECTOR_KEYS } from './corrector.js';
import { createProcPlay, PROCPLAY_KEYS } from './procplay.js';

const MATTE_LAYER = 3;

export function createQuartet3D({ renderer, world, video, base = '/train', gradeUniforms, GRADE_GLSL, compUniforms, COMP_GLSL, addGrade, look: fx = null }) {
  const DIR = `${base}/quartet3d`;
  const group = new THREE.Group();
  group.name = 'quartet3d';
  group.visible = false;
  world.add(group);

  const look = { key: 1.7, fill: 1.0, window: 1.25, wrap: 0.35, floor: 0.75, spec: 0.7, shade_back: 0.3, rough_min: 0.5, wood: 0.85, varnish: 0.5 };
  const uniforms = {
    uQAmb: { value: new THREE.Color(0.3, 0.3, 0.3) },        // light on things facing the aisle (E / pi)
    uQWin: { value: new THREE.Color(0.5, 0.5, 0.5) },        // the window key (E / pi)
    uQLook: { value: new THREE.Vector4(look.wrap, look.floor, look.spec, look.shade_back) },
    uQRot: { value: new THREE.Matrix3() },                   // world -> coach directions
    uQWorldInv: { value: new THREE.Matrix4() },
    uQProbe: { value: null }, uQProbeGain: { value: 4.0 }, uQProbeMips: { value: 8 },
  };
  const m4 = new THREE.Matrix4();

  // ---------------------------------------------------------------- materials
  function playerMaterial(src, { body, back }) {
    const m = src; // GLTFLoader's MeshStandardMaterial / MeshPhysicalMaterial (instrument varnish has clearcoat)
    m.envMapIntensity = 0;
    if (body) m.metalness = 0;
    else {
      // instruments and bows: a little quieter than authored (the probe has very bright windows in it)
      m.color.multiplyScalar(look.wood);
      m.metalness = Math.min(m.metalness, 0.5);
      if (m.clearcoat) { m.clearcoat *= look.varnish; m.clearcoatRoughness = Math.max(m.clearcoatRoughness, 0.22); }
    }
    m.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, uniforms, gradeUniforms, compUniforms);
      shader.vertexShader = shader.vertexShader
        .replace('#include <common>', '#include <common>\nuniform mat4 uQWorldInv;\nvarying vec3 vQPos;')
        .replace('#include <project_vertex>', /* glsl */ `#include <project_vertex>
          vQPos = (uQWorldInv * (modelMatrix * vec4(transformed, 1.0))).xyz;`);
      let f = shader.fragmentShader;
      f = f.replace('#include <common>', /* glsl */ `#include <common>
        uniform vec3 uQAmb, uQWin; uniform vec4 uQLook; uniform mat3 uQRot;
        uniform sampler2D uQProbe; uniform float uQProbeGain, uQProbeMips;
        varying vec3 vQPos;
        float qSkin = 0.0;`);
      if (body) {
        // skin by colour (one texture holds skin, hair and cloth): warm, not dark
        f = f.replace('#include <map_fragment>', /* glsl */ `#include <map_fragment>
          {
            vec3 a = diffuseColor.rgb; float l = dot(a, vec3(0.2126, 0.7152, 0.0722));
            qSkin = smoothstep(0.03, 0.12, a.r - a.b) * smoothstep(0.01, 0.06, a.r - a.g) * smoothstep(0.10, 0.28, l);
            diffuseColor.rgb = diffuseColor.rgb * 0.95 + 0.016;   // black cloth is not a black hole
          }`);
        f = f.replace('#include <roughnessmap_fragment>', /* glsl */ `#include <roughnessmap_fragment>
          roughnessFactor = max(roughnessFactor, mix(${look.rough_min.toFixed(2)}, 0.46, qSkin));`);
      } else {
        f = f.replace('#include <roughnessmap_fragment>', /* glsl */ `#include <roughnessmap_fragment>
          roughnessFactor = max(roughnessFactor, 0.3);`);
      }
      f = f.replace('#include <lights_fragment_maps>', /* glsl */ `#include <lights_fragment_maps>
        {
          vec3 nC = normalize(uQRot * inverseTransformDirection(normal, viewMatrix));
          vec3 Lfar = normalize(vec3(0.15, 0.45, 1.0));      // their own window wall
          vec3 Lnear = normalize(vec3(0.0, 0.35, -1.0));     // the windows across the aisle
          float wrap = uQLook.x + 0.25 * qSkin;
          float near = clamp((dot(nC, Lnear) + 0.6) / 1.6, 0.0, 1.0);
          float farH = clamp(dot(nC, Lfar), 0.0, 1.0);
          float farW = clamp((dot(nC, Lfar) + wrap) / (1.0 + wrap), 0.0, 1.0);
          float h = mix(uQLook.y, 1.0, smoothstep(0.05, 1.05, vQPos.y));
          float shade = 1.0;
          ${back ? 'shade -= uQLook.w * textureLod(uCompMatte, compUv(vQPos.xy), 3.2).r * uCompZ.w;' : ''}
          vec3 fill = uQAmb * (0.34 + 0.16 * nC.y + 0.62 * near * shade) * h;
          // the wrapped part of the key only (the hard part comes with the specular lobe below);
          // where it reaches past the terminator on skin it is red: light that went through the skin
          vec3 sss = mix(vec3(1.0), vec3(1.0, 0.42, 0.30), qSkin * clamp(1.0 - farH * 4.0, 0.0, 1.0));
          vec3 key = uQWin * (farW * farW - farH) * sss * h;
          irradiance += (fill + max(key, 0.0)) * PI;
          IncidentLight qL;
          qL.direction = normalize((viewMatrix * vec4(transpose(uQRot) * Lfar, 0.0)).xyz);
          qL.color = uQWin * PI * h;
          qL.visible = true;
          RE_Direct(qL, geometryPosition, geometryNormal, geometryViewDir, geometryClearcoatNormal, material, reflectedLight);
          // the coach's reflection probe (equirect, coach space)
          vec3 rC = normalize(uQRot * inverseTransformDirection(reflect(-geometryViewDir, normal), viewMatrix));
          vec2 puv = vec2(atan(rC.z, rC.x) * 0.15915494 + 0.5, asin(clamp(rC.y, -1.0, 1.0)) * 0.31830989 + 0.5);
          float lod = clamp(material.roughness * 1.35, 0.0, 1.0) * uQProbeMips;
          radiance += textureLod(uQProbe, puv, lod).rgb * uQProbeGain * uQLook.z * h * mix(1.0, 0.55, qSkin) * ${body ? '1.0' : '0.6'};
          #ifdef USE_CLEARCOAT
            vec3 rcC = normalize(uQRot * inverseTransformDirection(reflect(-geometryViewDir, geometryClearcoatNormal), viewMatrix));
            vec2 cuv = vec2(atan(rcC.z, rcC.x) * 0.15915494 + 0.5, asin(clamp(rcC.y, -1.0, 1.0)) * 0.31830989 + 0.5);
            clearcoatRadiance += textureLod(uQProbe, cuv, clamp(material.clearcoatRoughness * 1.35, 0.0, 1.0) * uQProbeMips + 1.0).rgb * uQProbeGain * uQLook.z * h;
          #endif
        }`);
      shader.fragmentShader = GRADE_GLSL + COMP_GLSL + f.replace(
        '#include <colorspace_fragment>',
        '#include <colorspace_fragment>\n gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);');
    };
    m.customProgramCacheKey = () => `q3d:${body ? 1 : 0}:${back ? 1 : 0}`;
    m.needsUpdate = true;
    return m;
  }
  const matteMat = [new THREE.MeshBasicMaterial({ color: 0xff0000 }), new THREE.MeshBasicMaterial({ color: 0x00ff00 })];
  for (const m of matteMat) { m.toneMapped = false; m.blending = THREE.AdditiveBlending; m.depthTest = false; m.depthWrite = false; m.transparent = true; }
  const matteCam = new THREE.OrthographicCamera();
  let matteCamSet = false;

  // ---------------------------------------------------------------- in-world switch (VR)
  const btnCanvas = document.createElement('canvas');
  btnCanvas.width = 512; btnCanvas.height = 160;
  const btnTex = new THREE.CanvasTexture(btnCanvas);
  btnTex.colorSpace = THREE.SRGBColorSpace;
  const button = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.1), addGrade(new THREE.MeshBasicMaterial({ map: btnTex })));
  button.name = 'quartet switch';
  button.position.set(0.95, 0.16, 0.34);          // on the floor of the aisle, in front of the viewer, tipped up to face them
  button.rotation.set(-Math.PI * 0.32, Math.PI, 0, 'YXZ');
  button.visible = false;
  world.add(button);
  function drawButton(mode, busy) {
    const g = btnCanvas.getContext('2d');
    g.fillStyle = '#14130f'; g.fillRect(0, 0, 512, 160);
    g.strokeStyle = '#6f6a58'; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
    g.font = '600 44px system-ui, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'center';
    for (const [label, x, on] of [['Video', 140, mode === 'video'], [busy ? 'loading…' : '3D', 372, mode === '3d']]) {
      if (on) { g.fillStyle = '#d8c79a'; g.fillRect(x - 112, 22, 224, 116); }
      g.fillStyle = on ? '#14130f' : '#a9a48f';
      g.fillText(label, x, 82);
    }
    btnTex.needsUpdate = true;
  }
  drawButton('video', false);
  // in-world "Corrector: On | Off" switch for VR, next to the other two
  const corrCanvas = document.createElement('canvas');
  corrCanvas.width = 512; corrCanvas.height = 160;
  const corrTex = new THREE.CanvasTexture(corrCanvas);
  corrTex.colorSpace = THREE.SRGBColorSpace;
  const corrButton = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.1), addGrade(new THREE.MeshBasicMaterial({ map: corrTex })));
  corrButton.name = 'corrector switch';
  corrButton.position.set(1.31, 0.16, 0.34);
  corrButton.rotation.set(-Math.PI * 0.32, Math.PI, 0, 'YXZ');
  corrButton.visible = false;
  world.add(corrButton);
  function drawCorrButton(on) {
    const g = corrCanvas.getContext('2d');
    g.fillStyle = '#14130f'; g.fillRect(0, 0, 512, 160);
    g.strokeStyle = '#6f6a58'; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
    g.font = '600 30px system-ui, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'center';
    g.fillStyle = '#a9a48f'; g.fillText('Corrector', 256, 34);
    g.font = '600 40px system-ui, sans-serif';
    for (const [label, x, sel] of [['On', 140, on], ['Off', 372, !on]]) {
      if (sel) { g.fillStyle = '#d8c79a'; g.fillRect(x - 100, 60, 200, 84); }
      g.fillStyle = sel ? '#14130f' : '#a9a48f';
      g.fillText(label, x, 103);
    }
    corrTex.needsUpdate = true;
  }

  // in-world "Captured | Procedural" switch for VR, next to the corrector's
  const animCanvas = document.createElement('canvas');
  animCanvas.width = 512; animCanvas.height = 160;
  const animTex = new THREE.CanvasTexture(animCanvas);
  animTex.colorSpace = THREE.SRGBColorSpace;
  const animButton = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.1), addGrade(new THREE.MeshBasicMaterial({ map: animTex })));
  animButton.name = 'animation switch';
  animButton.position.set(1.67, 0.16, 0.34);
  animButton.rotation.set(-Math.PI * 0.32, Math.PI, 0, 'YXZ');
  animButton.visible = false;
  world.add(animButton);
  function drawAnimButton(mode) {
    const g = animCanvas.getContext('2d');
    g.fillStyle = '#14130f'; g.fillRect(0, 0, 512, 160);
    g.strokeStyle = '#6f6a58'; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
    g.font = '600 30px system-ui, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'center';
    g.fillStyle = '#a9a48f'; g.fillText('Animation', 256, 34);
    g.font = '600 34px system-ui, sans-serif';
    for (const [label, x, sel] of [['Captured', 140, mode !== 'procedural'], ['Procedural', 372, mode === 'procedural']]) {
      if (sel) { g.fillStyle = '#d8c79a'; g.fillRect(x - 112, 60, 224, 84); }
      g.fillStyle = sel ? '#14130f' : '#a9a48f';
      g.fillText(label, x, 103);
    }
    animTex.needsUpdate = true;
  }

  // ---------------------------------------------------------------- load
  const players = [];
  let loading = null;
  let ready = false;
  let meta = null;
  let audio = null;
  // Two animation layers: the GLB clip <person>_play is the correction layer (the capture with all constraints); the
  // humanizer (humanize.js) adds the life live on top of it. mode: 'live' (default) | 'off' (correction only) |
  // 'baked' (the clip <person>_human, humanising baked in offline: the fallback).
  // URL: ?humanize=1|0|baked  &hz=<amount>  &hz_seed=<n>  &hz_<layer>=<gain>
  const qs = new URLSearchParams(location.search);
  const hzParams = { ...HUMANIZE_DEFAULTS };
  if (qs.has('hz')) hzParams.amount = +qs.get('hz');
  if (qs.has('hz_seed')) hzParams.seed = +qs.get('hz_seed');
  if (qs.has('hz_bowLF')) hzParams.bowLF = +qs.get('hz_bowLF');            // 0: bow-arm driver tracks unsmoothed (as before)
  for (const k of HUMANIZE_LAYERS) if (qs.has(`hz_${k}`)) hzParams[k] = +qs.get(`hz_${k}`);
  const hq = qs.get('humanize');
  let hzMode = hq === 'baked' ? 'baked' : hq === '0' || hq === 'off' ? 'off' : 'live';
  let humanizer = null;
  // Third layer, last: the live posture corrector (corrector.js) holds instrument, bow, hands, head and feet by logic.
  // URL: ?corr=1|0  &corr_amount=<0..1>  &corr_<param>=<v> (both groups)  &corr_chin_<param>= / &corr_cello_<param>=
  //      &corr_<player>_<param>=<v> (one player)  &corr_json=<url of a saved parameter object>
  const corrParams = { chin: {}, cello: {}, players: {} };
  if (qs.has('corr')) corrParams.enabled = !/^(0|off|false)$/.test(qs.get('corr'));
  if (qs.has('corr_amount')) corrParams.amount = +qs.get('corr_amount');
  for (const [k, v] of qs) {
    const m = /^corr_(?:(chin|cello|[a-z]+_[a-z]+|cellist)_)?([A-Za-z]+)$/.exec(k);
    if (!m || !CORRECTOR_KEYS.includes(m[2])) continue;
    if (!m[1]) { corrParams.chin[m[2]] = +v; corrParams.cello[m[2]] = +v; }
    else if (m[1] === 'chin' || m[1] === 'cello') corrParams[m[1]][m[2]] = +v;
    else (corrParams.players[m[1]] ||= {})[m[2]] = +v;
  }
  let corrector = null;
  // Animation mode: 'captured' (clip -> humanizer -> corrector, above) or 'procedural' (procplay.js: every joint
  // synthesised live from the capture's events, public/train/quartet3d/procplay.json). URL: ?anim=procedural|captured
  // &pp_<param>=<v>  &pp_json=<url of a saved parameter object>
  const ppParams = {};
  for (const [k, v] of qs) { const m = /^pp_([A-Za-z]+)$/.exec(k); if (m && PROCPLAY_KEYS.includes(m[1])) ppParams[m[1]] = +v; }
  let animMode = qs.get('anim') === 'procedural' ? 'procedural' : 'captured';
  let procplay = null;
  // post-processing layers, applied after the whole animation (captured or procedural) every frame, the LAST thing that
  // touches the bones (e.g. the train-motion passenger response, trainshake_layer.js): { apply(segSeconds, ctx), restore() }
  const postLayers = [];
  queueMicrotask(() => { drawCorrButton(corrParams.enabled !== false); drawAnimButton(animMode); });
  const hzClock = new THREE.Clock();
  const camPos = new THREE.Vector3();
  function applyMode() {
    for (const p of players) {
      const baked = hzMode === 'baked' && p.actionBaked;
      p.action.setEffectiveWeight(baked ? 0 : 1);
      if (p.actionBaked) p.actionBaked.setEffectiveWeight(baked ? 1 : 0);
    }
    lastT = -1;
  }
  async function load(layout) {
    if (loading) return loading;
    loading = (async () => {
      const LIBS = `${base}/coach_libs`;
      const draco = new DRACOLoader().setDecoderPath(`${LIBS}/draco/`);
      const ktx2 = new KTX2Loader().setTranscoderPath(`${LIBS}/basis/`).detectSupport(renderer);
      const loader = new GLTFLoader().setDRACOLoader(draco).setKTX2Loader(ktx2);
      meta = await fetch(`${DIR}/quartet.json`).then((r) => r.json());
      Object.assign(look, meta.look || {});
      if (meta.audio) {
        audio = new Audio();
        audio.crossOrigin = 'anonymous';
        audio.preload = 'auto';
        audio.loop = true;
        audio.src = `${DIR}/${meta.audio}`;
        audio.addEventListener('error', () => { audio = null; });   // no sound file: the video stays the clock
      }
      uniforms.uQLook.value.set(look.wrap, look.floor, look.spec, look.shade_back);
      const names = Object.keys(meta.players);
      // (fx: the look module, src/train/quartet3d_look.js; without its assets the plain materials below are used)
      const fxLoad = fx ? fx.load().catch((e) => { console.warn('look assets failed to load', e); fx = null; }) : null;
      const [probe, drivers, strokes, ppEvents, ppNotes, ...gltfs] = await Promise.all([
        new EXRLoader().loadAsync(`${base}/${layout?.probe || 'coach_probe.exr'}`),
        meta.drivers ? fetch(`${DIR}/${meta.drivers}`).then((r) => (r.ok ? r.json() : null)).catch(() => null) : null,
        // bow-stroke events for the corrector's bow-stroke model (tools/train3d/perf_strokes.py); optional
        fetch(`${DIR}/${meta.strokes || 'strokes.json'}`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
        // events for the procedural playing engine (tools/train3d/procplay_events.py); optional
        fetch(`${DIR}/${meta.procplay || 'procplay.json'}`).then((r) => (r.ok ? r.json() : null)).catch(() => null),
        // notes per player for the procedural engine's fingering and hands: a score (tools/train3d/score_notes.py) when there
        // is one, else the transcription (tools/train3d/procplay_notes.py); ?pp_notes=<url> to try another file
        (async () => {
          const tryJ = (f) => fetch(f).then((r) => (r.ok && /json/.test(r.headers.get('content-type') || '') ? r.json() : null)).catch(() => null);
          return (qs.get('pp_notes') ? await tryJ(qs.get('pp_notes')) : null) || (await tryJ(`${DIR}/score_notes.json`)) || (await tryJ(`${DIR}/procplay_notes.json`));
        })(),
        ...names.map((n) => loader.loadAsync(`${DIR}/${meta.players[n].file}`)),
      ]);
      if (drivers) humanizer = createHumanizer(drivers, hzParams);
      // ?corr_json=<url>: a saved parameter object (the panel's Download JSON); the URL's own corr_ params go on top
      const saved = qs.get('corr_json') ? await fetch(qs.get('corr_json')).then((r) => (r.ok ? r.json() : null)).catch(() => null) : null;
      const cp = saved ? { ...saved, ...('enabled' in corrParams ? { enabled: corrParams.enabled } : {}), ...('amount' in corrParams ? { amount: corrParams.amount } : {}),
        chin: { ...saved.chin, ...corrParams.chin }, cello: { ...saved.cello, ...corrParams.cello }, players: { ...saved.players } } : corrParams;
      if (saved) for (const [n, o] of Object.entries(corrParams.players)) cp.players[n] = { ...cp.players[n], ...o };
      corrector = createCorrector(drivers, cp, { strokes });
      if (ppEvents) {
        const ppSaved = qs.get('pp_json') ? await fetch(qs.get('pp_json')).then((r) => (r.ok ? r.json() : null)).catch(() => null) : null;
        procplay = createProcPlay(ppEvents, { ...(ppSaved || {}), ...ppParams, enabled: animMode === 'procedural' }, { notes: ppNotes });
      }
      await fxLoad;
      probe.mapping = THREE.UVMapping;
      probe.wrapS = THREE.RepeatWrapping;
      probe.wrapT = THREE.ClampToEdgeWrapping;
      probe.generateMipmaps = true;
      probe.minFilter = THREE.LinearMipmapLinearFilter;
      probe.magFilter = THREE.LinearFilter;
      probe.needsUpdate = true;
      uniforms.uQProbe.value = probe;
      uniforms.uQProbeMips.value = Math.log2(probe.image.width) - 2.5;
      fx?.setProbe(probe, uniforms.uQProbeMips.value);
      const aniso = /OculusBrowser|Quest|Macintosh.*Mobile|VisionOS/i.test(navigator.userAgent) ? 2 : 8;
      const zs = names.map((n) => meta.players[n].seat[1]);
      const zMid = (Math.min(...zs) + Math.max(...zs)) / 2;
      names.forEach((name, i) => {
        const info = meta.players[name];
        const gltf = gltfs[i];
        const root = gltf.scene;
        const back = info.seat[1] > zMid;
        root.position.set(info.seat[0], 0, info.seat[1]);
        root.rotation.y = Math.PI / 2;             // the characters face +z in the file, +x in the coach
        root.scale.setScalar(meta.scale || 1);     // footage metres -> the size the video composite shows them at
        const seen = new Map();
        const mattes = [];
        root.traverse((o) => {
          if (!o.isMesh) return;
          o.frustumCulled = false;                 // the rest-pose bounds mean nothing once seated
          const body = !!o.isSkinnedMesh;
          for (const k of ['map', 'normalMap', 'roughnessMap']) if (o.material[k]) o.material[k].anisotropy = aniso;
          if (!seen.has(o.material)) seen.set(o.material, fx ? o.material : playerMaterial(o.material, { body, back }));
          // a twin on the matte layer, for the shadows on the coach
          const twin = body ? new THREE.SkinnedMesh(o.geometry, matteMat[back ? 1 : 0]) : new THREE.Mesh(o.geometry, matteMat[back ? 1 : 0]);
          if (body) twin.bind(o.skeleton, o.bindMatrix);
          twin.frustumCulled = false;
          twin.layers.set(MATTE_LAYER);
          mattes.push([o, twin]);
        });
        fx?.applyTo(root, name);                   // path-traced light, skin, eyes, hair, cloth, varnish (quartet3d_look.js)
        for (const [o, twin] of mattes) {
          twin.position.copy(o.position); twin.quaternion.copy(o.quaternion); twin.scale.copy(o.scale);
          o.parent.add(twin);
        }
        const mixer = new THREE.AnimationMixer(root);
        const clip = gltf.animations.find((a) => a.name === info.clip) || gltf.animations[0];
        const clipBaked = gltf.animations.find((a) => a.name === info.clip_baked && a !== clip) || null;
        const action = mixer.clipAction(clip);
        action.setLoop(THREE.LoopOnce); action.clampWhenFinished = true; action.play();
        let actionBaked = null;
        if (clipBaked) { actionBaked = mixer.clipAction(clipBaked); actionBaked.setLoop(THREE.LoopOnce); actionBaked.clampWhenFinished = true; actionBaked.play(); }
        group.add(root);
        players.push({ name, root, mixer, clip, back, action, actionBaked });
        humanizer?.attach(name, root);
        corrector?.attach(name, root, { instrument: info.instrument, clip });
        if (procplay) {                            // the static base pose and slow sway are read from the clip (correction layer)
          if (actionBaked) actionBaked.setEffectiveWeight(0);
          const k = (meta.fps[0] / meta.fps[1]) / 30;
          procplay.attach(name, root, { instrument: info.instrument, duration: Math.min(procplay.T, clip.duration / k), sample: (sec) => mixer.setTime(Math.min(sec * k, clip.duration - 1e-3)) });
        }
      });
      draco.dispose();
      ktx2.dispose();
      ready = true;
      applyMode();
    })();
    return loading;
  }

  // ---------------------------------------------------------------- per frame
  let lastT = -1;
  const lum = (c) => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;
  function update(probe, camera) {
    const hdt = hzClock.getDelta();
    if (!ready || !group.visible) return;
    // one clip key per source frame, stamped at frame / 30; segment time from the segment's own sound, or from the
    // video (which shows the segment from video_offset_s on) while there is no sound to follow
    const seg = audio ? audio.currentTime || 0 : (video.currentTime || 0) + videoOffset();
    const t = seg * ((meta.fps[0] / meta.fps[1]) / 30);
    const live = hzMode === 'live' && humanizer && humanizer.params.amount > 0;
    for (let i = postLayers.length - 1; i >= 0; i--) postLayers[i].restore?.();   // post-layers first (applied last)
    corrector?.restore();                                  // undo last frame's corrections, then the live offsets, before the mixers write
    humanizer?.restore();
    if (Math.abs(t - lastT) > 1e-4 && !(animMode === 'procedural' && procplay)) {
      lastT = t;
      for (const p of players) p.mixer.setTime(Math.min(t, p.clip.duration - 1e-3));
    }
    if (animMode === 'procedural' && procplay) {
      lastT = -1;                                          // the mixers rewrite every bone when Captured comes back
      procplay.update(seg);
    } else {
    corrector?.captureBase();                              // the clip's feet (the humanizer turns the hips)
    if (live) {
      if (camera) camera.getWorldPosition(camPos);
      humanizer.update(seg, hdt, camera ? camPos : null);
    }
    corrector?.update(seg, hdt, { hz: live ? humanizer : null });
    }
    for (const L of postLayers) L.apply(seg, { live: true });
    world.updateWorldMatrix(true, false);
    uniforms.uQWorldInv.value.copy(world.matrixWorld).invert();
    uniforms.uQRot.value.setFromMatrix4(m4.extractRotation(uniforms.uQWorldInv.value));
    if (probe?.ok) {
      const la = Math.max(lum(probe.amb), 1e-4);
      uniforms.uQAmb.value.copy(probe.amb).multiplyScalar(look.key * look.fill);
      // the key has the windows' colour and a level tied to the interior's (the glass itself is far brighter)
      const lw = Math.max(lum(probe.win), 1e-4);
      uniforms.uQWin.value.copy(probe.win).multiplyScalar((la / lw) * look.key * look.window);
    }
  }
  function renderMatte(scene, MATTE) {
    if (!matteCamSet) {
      const w = MATTE.x1 - MATTE.x0, h = MATTE.y1 - MATTE.y0;
      matteCam.left = -w / 2; matteCam.right = w / 2; matteCam.top = h / 2; matteCam.bottom = -h / 2;
      matteCam.near = 0.1; matteCam.far = 20;
      matteCam.updateProjectionMatrix();
      matteCam.layers.set(MATTE_LAYER);
      matteCamSet = true;
    }
    // the matte camera looks along +z of the coach, from the aisle side, whatever the world's VR recentring
    const cx = (MATTE.x0 + MATTE.x1) / 2, cy = (MATTE.y0 + MATTE.y1) / 2;
    matteCam.position.set(cx, cy, -5).applyMatrix4(world.matrixWorld);
    matteCam.up.set(0, 1, 0);
    matteCam.lookAt(new THREE.Vector3(cx, cy, 0).applyMatrix4(world.matrixWorld));
    const bg = scene.background;
    scene.background = null;
    const prevColor = renderer.getClearColor(new THREE.Color()), prevAlpha = renderer.getClearAlpha();
    renderer.setClearColor(0x000000, 1);
    renderer.render(scene, matteCam);
    renderer.setClearColor(prevColor, prevAlpha);
    scene.background = bg;
  }

  const videoOffset = () => meta?.segment?.video_offset_s || 0;
  return {
    group, button, look, uniforms, players,
    postLayers, trainshake: null,                  // trainshake: the train-motion layer (main.js sets it; the bake looks for it)
    get corrDefaults() { return corrector ? null : corrParams; },
    get audio() { return audio; },
    get videoOffset() { return videoOffset(); },
    get meta() { return meta; },
    // the humanizer: mode 'live' | 'off' | 'baked', live parameters (amount, seed, per-layer gains), cost and stability
    get humanizer() { return humanizer; },
    // the live corrector: params (one JSON object: exportParams / importParams / set / get), cost, metrics
    get corrector() { return corrector; },
    corrParams,
    setCorrector(on) {
      const v = !!on && on !== 'off' && on !== '0';
      if (corrector) corrector.params.enabled = v; else corrParams.enabled = v;
      drawCorrButton(v);
    },
    corrButton,
    // the animation mode: 'captured' | 'procedural' (procplay.js; its parameters: procplay.params / set / exportParams)
    get animMode() { return animMode; },
    get procplay() { return procplay; },
    setAnim(mode) {
      animMode = mode === 'procedural' ? 'procedural' : 'captured';
      if (procplay) procplay.params.enabled = animMode === 'procedural';
      lastT = -1;
      drawAnimButton(animMode);
    },
    animButton,
    get corrOn() { return corrector ? corrector.params.enabled : corrParams.enabled !== false; },
    hzParams,
    get hzMode() { return hzMode; },
    setHumanize(mode) { hzMode = mode === 'baked' ? 'baked' : mode === 'off' || mode === '0' || mode === false ? 'off' : 'live'; if (ready) applyMode(); },
    load, update, renderMatte, drawButton,
    get ready() { return ready; },
    get seatZ() {                                  // z of the aisle-seat and window-seat players (for the coach's shadows)
      if (!meta) return [0.68, 1.12];
      const zs = Object.values(meta.players).map((p) => p.seat[1]);
      return [Math.min(...zs), Math.max(...zs)];
    },
    setVisible(on) { group.visible = on && ready; },
  };
}
