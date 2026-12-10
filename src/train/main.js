// Different Trains — the quartet in a 3D railway coach (WebXR: Quest 3 / Vision Pro).
//
// Coach: src/train/coach.js (the environment). It calls addGrade() on its materials and filmGrade() in its
// window shader; both are defined here.
// Quartet: green-screen footage, keyed with CorridorKey, stereoscopic (StereoPilot wide), split into an
// aisle-seat layer and a window-seat layer (SAM 2) and packed by tools/train3d/composite_pack.py;
// public/train/people.json places the layers in the coach. See docs/TRAIN.md, "The composite".
//
// The composite, in the order light travels:
//   * the players are relit in scene-linear light by an ambient probe of the coach (level and white balance),
//     get a light wrap from the windows behind them, and shade each other;
//   * a small matte of the players (rendered every frame, mip-blurred) is projected into every coach material:
//     contact shadows on cushions, backrests and floor, and soft shadows cast by the window light;
//   * one film print for everything: AgX, grade, grain. With post-processing (desktop, and XR through three's
//     output pipeline) a film pass adds halation and bloom from the windows; without it the same tone curve,
//     grade and grain run inside every material, so the headset shows the same picture either way.
import '../vr/style.css';
import * as THREE from 'three';
import { createCoach } from './coach.js';
import { CORRECTOR_PARAMS } from './corrector.js';
import { PROCPLAY_PARAMS } from './procplay.js';
import { createQuartet3D } from './quartet3d.js';
import { createQuartetLook } from './quartet3d_look.js';
import { createSideBySide } from './sbs.js';
import { createTrainMotion } from './trainshake_layer.js';
import { initTrainMotionUI } from './trainshake_ui.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { initSimple, SIMPLE, setCurrentDemo, goToDemo, currentDemo } from '../simple/simple.js';
import { createXrMenu } from '../simple/xrmenu.js';

const $ = (s) => document.querySelector(s);
// VITE_ASSET_BASE: where the large media live (the hosted site serves them from Vercel Blob; empty = this server)
const ASSETS = import.meta.env.VITE_ASSET_BASE || '';
const BASE = `${ASSETS}/train`;
const query = new URLSearchParams(location.search);

const params = { grade: 1, exposure: 1, speed: 22, people: true, post: query.get('post') !== '0', look: query.get('look') === 'noir' ? 'noir' : 'warm', quartet: query.get('quartet') === '3d' ? '3d' : 'video' };
// where the viewer sits: across the aisle from the quartet, looking at the far (window) wall (+z)
const VIEW = new THREE.Vector3(0.95, 1.2, -0.42); // standing in the aisle, at its near edge

// ------------------------------------------------------------------ renderer / scene
const canvas = $('#xr-canvas');
// HalfFloat output buffer: three renders the scene (also each XR eye) into an HDR target and resolves it
// through renderer.setEffects(); with no effects and no tone mapping it draws straight to the screen / headset.
const renderer = new THREE.WebGLRenderer({
  canvas, antialias: true, powerPreference: 'high-performance', outputBufferType: THREE.HalfFloatType,
});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.xr.enabled = true;
renderer.xr.setFoveation(0.3);
renderer.toneMapping = THREE.NoToneMapping; // the film print (below) does the tone mapping in both paths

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
const worldInv = new THREE.Matrix4();

// ------------------------------------------------------------------ the film print (shared GLSL)
// uGradeMode 0: materials write scene-linear light and the film pass prints it (post-processing path).
// uGradeMode 1: every material prints itself (straight to the screen or the headset, no post-processing).
const gradeUniforms = {
  uGrade: { value: 1 }, uTime: { value: 0 }, uExposure: { value: 1 },
  uGradeMode: { value: 1 }, uEyeW: { value: 1e6 }, uGrain: { value: 0.05 },
  // the print's numbers (a look preset sets them; these are the warm print): saturation, toe gamma, contrast, gain; lift; tint of toe / of mids and highs; grain
  uPrintA: { value: new THREE.Vector4(0.84, 1, 1, 0.905) }, uPrintLift: { value: new THREE.Vector3(0.046, 0.041, 0.032) },
  uPrintLo: { value: new THREE.Vector3(1, 1, 1.02) }, uPrintHi: { value: new THREE.Vector3(1.05, 1, 0.915) }, uPrintGrain: { value: 1 },
};
const GRADE_GLSL = /* glsl */ `
  uniform float uGrade, uTime, uExposure, uGradeMode, uEyeW, uGrain, uPrintGrain; uniform vec4 uPrintA; uniform vec3 uPrintLift, uPrintLo, uPrintHi;
  vec3 compSrgbToLin(vec3 c) { c = max(c, 0.0); return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }
  vec3 compLinToSrgb(vec3 c) { c = max(c, 0.0); return mix(c * 12.92, 1.055 * pow(c, vec3(0.41666)) - 0.055, step(0.0031308, c)); }
  // AgX, as in three's tonemapping_pars_fragment (the coach is authored for it)
  vec3 compAgX(vec3 color) {
    const mat3 toRec2020 = mat3(vec3(0.6274, 0.0691, 0.0164), vec3(0.3293, 0.9195, 0.0880), vec3(0.0433, 0.0113, 0.8956));
    const mat3 fromRec2020 = mat3(vec3(1.6605, -0.1246, -0.0182), vec3(-0.5876, 1.1329, -0.1006), vec3(-0.0728, -0.0083, 1.1187));
    const mat3 inset = mat3(vec3(0.856627153315983, 0.137318972929847, 0.11189821299995),
      vec3(0.0951212405381588, 0.761241990602591, 0.0767994186031903), vec3(0.0482516061458583, 0.101439036467562, 0.811302368396859));
    const mat3 outset = mat3(vec3(1.1271005818144368, -0.1413297634984383, -0.14132976349843826),
      vec3(-0.11060664309660323, 1.157823702216272, -0.11060664309660294), vec3(-0.016493938717834573, -0.016493938717834257, 1.2519364065950405));
    color = inset * (toRec2020 * color);
    color = clamp((log2(max(color, 1e-10)) + 12.47393) / 16.5, 0.0, 1.0);
    vec3 x2 = color * color, x4 = x2 * x2;
    color = 15.5 * x4 * x2 - 40.14 * x4 * color + 31.96 * x4 - 6.868 * x2 * color + 0.4298 * x2 + 0.1191 * color - 0.00232;
    color = pow(max(vec3(0.0), outset * color), vec3(2.2));
    return clamp(fromRec2020 * color, 0.0, 1.0);
  }
  float compGrain(vec2 fc) {
    // the same grain in both eyes (it sits at the screen, not in front of things), a new pattern 24 times a second
    vec2 p = vec2(mod(fc.x, uEyeW), fc.y) + floor(uTime * 24.0) * vec2(37.0, 17.0);
    vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z) - 0.5;
  }
  // the print: d is display-referred sRGB; warm, slightly faded, lifted blacks, soft whites, grain
  vec3 filmLook(vec3 d, vec2 fc) {
    float l = dot(d, vec3(0.2126, 0.7152, 0.0722));
    vec3 g = mix(vec3(l), d, uPrintA.x);
    g = (pow(max(g, 0.0), vec3(uPrintA.y)) - 0.42) * uPrintA.z + 0.42;                  // toe and contrast (1, 1: none)
    g *= mix(uPrintLo, uPrintHi, smoothstep(0.0, 0.6, l));                              // warm print: cool toe, warm mids and highs
    g = max(g, 0.0) * uPrintA.w + uPrintLift;
    g += compGrain(fc) * uGrain * uPrintGrain * (1.1 - 0.6 * l);
    return g;
  }
  // scene-linear light -> what the material writes
  vec3 filmFinish(vec3 lin) {
    if (uGradeMode < 0.5) return lin;
    vec3 d = compLinToSrgb(compAgX(lin * uExposure));
    return mix(d, filmLook(d, gl_FragCoord.xy), uGrade);
  }
  // for materials: c is the colour the material is about to write, after its own colour-space conversion
  vec3 filmGrade(vec3 c) {
    if (uGradeMode < 0.5) return c;            // scene-linear into the HDR buffer: the film pass prints it
    return filmFinish(compSrgbToLin(c));       // straight to the screen: c is sRGB-encoded scene light
  }
  // for shaders that hand over a finished display colour (no tone mapping of their own): keep that colour,
  // as the scene light that prints to it (an approximate inverse of AgX)
  vec3 filmGradeDisplay(vec3 c) {
    if (uGradeMode > 0.5) return mix(c, filmLook(c, gl_FragCoord.xy), uGrade);
    vec3 l = clamp(compSrgbToLin(c), 0.0, 0.97);
    return 0.45 * pow(l, vec3(0.736)) / pow(1.0 - l, vec3(1.107)) / uExposure;
  }
`;

// ------------------------------------------------------------------ the players' matte in the coach's light
// A small picture of the players seen from the aisle (R = aisle-seat layer, G = window-seat layer), rendered
// every frame from the left eye and mip-blurred. Coach materials look it up to shade themselves.
const MATTE = { x0: -0.7, x1: 2.9, y0: -0.06, y1: 1.74, w: 384, h: 192 };
const matteRT = new THREE.WebGLRenderTarget(MATTE.w, MATTE.h, {
  depthBuffer: false, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter,
});
const matteScene = new THREE.Scene();
const matteCam = new THREE.OrthographicCamera(
  -(MATTE.x1 - MATTE.x0) / 2, (MATTE.x1 - MATTE.x0) / 2, (MATTE.y1 - MATTE.y0) / 2, -(MATTE.y1 - MATTE.y0) / 2, 0.1, 20);
matteCam.position.set((MATTE.x0 + MATTE.x1) / 2, (MATTE.y0 + MATTE.y1) / 2, -5);
matteCam.lookAt((MATTE.x0 + MATTE.x1) / 2, (MATTE.y0 + MATTE.y1) / 2, 0);
const compUniforms = {
  uCompMatte: { value: matteRT.texture },
  uCompRect: { value: new THREE.Vector4(MATTE.x1, MATTE.y0, 1 / (MATTE.x1 - MATTE.x0), 1 / (MATTE.y1 - MATTE.y0)) },
  uCompZ: { value: new THREE.Vector4(0.45, 1.0, 1, 0) }, // z of the front layer, z of the back layer, strength, on
  uCompWorldInv: { value: worldInv },
};
const COMP_GLSL = /* glsl */ `
  uniform sampler2D uCompMatte; uniform vec4 uCompRect, uCompZ;
  vec2 compUv(vec2 xy) { return vec2((uCompRect.x - xy.x) * uCompRect.z, (xy.y - uCompRect.y) * uCompRect.w); }
`;
const COMP_SHADE_GLSL = COMP_GLSL + /* glsl */ `
  varying vec3 vCompP;
  // how much light the players take away from the coach surface at P (coach space)
  float compShade(vec3 P) {
    if (uCompZ.w < 0.5 || P.x < -0.9 || P.x > 3.1 || P.y > 1.9 || P.z < -0.7) return 1.0;
    vec3 dx = dFdx(P), dy = dFdy(P);
    vec3 N = normalize(cross(dx, dy) + vec3(0.0, 1e-6, 0.0));  // geometric normal, towards the viewer
    vec3 L = normalize(vec3(0.0, 0.62, 1.0));                  // the window wall behind the players
    float ndl = clamp(dot(N, L) * 1.6 + 0.25, 0.0, 1.0);
    float occ = 0.0;
    for (int i = 0; i < 2; i++) {
      float z = i == 0 ? uCompZ.x : uCompZ.y;
      // contact: the body (a slab around its plane) just off the surface
      vec3 q = P + N * 0.09;
      float dz = abs(q.z - z);
      vec2 m = textureLod(uCompMatte, compUv(q.xy), 2.2 + dz * 5.0).rg;
      occ += (i == 0 ? m.r : m.g) * (1.0 - smoothstep(0.04, 0.40, dz)) * 0.75;
      // cast: the window light is behind the players, so their shadows fall towards the aisle
      float t = (z - P.z) / L.z;
      if (t > 0.0) {
        vec3 hp = P + L * t;
        vec2 s = textureLod(uCompMatte, compUv(hp.xy), 1.6 + t * 3.2).rg;
        occ += (i == 0 ? s.r : s.g) * ndl * exp(-t * 0.9) * 0.55;
      }
    }
    return 1.0 - clamp(occ, 0.0, 0.8) * uCompZ.z;
  }
`;

// addGrade(material): the film print, and the players' shadows, for a built-in three.js material
function addGrade(material) {
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, gradeUniforms);
    let f = shader.fragmentShader;
    if (shader.vertexShader.includes('#include <project_vertex>') && f.includes('#include <tonemapping_fragment>')) {
      Object.assign(shader.uniforms, compUniforms);
      shader.vertexShader = 'uniform mat4 uCompWorldInv;\nvarying vec3 vCompP;\n' + shader.vertexShader.replace(
        '#include <project_vertex>', /* glsl */ `#include <project_vertex>
        {
          vec4 compW = vec4(transformed, 1.0);
          #ifdef USE_INSTANCING
            compW = instanceMatrix * compW;
          #endif
          vCompP = (uCompWorldInv * (modelMatrix * compW)).xyz;
        }`);
      f = COMP_SHADE_GLSL + f.replace('#include <tonemapping_fragment>',
        'gl_FragColor.rgb *= compShade(vCompP);\n#include <tonemapping_fragment>');
    }
    shader.fragmentShader = GRADE_GLSL + f.replace(
      '#include <colorspace_fragment>',
      '#include <colorspace_fragment>\n gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);',
    );
  };
  material.customProgramCacheKey = () => 'film2';
  return material;
}

// ------------------------------------------------------------------ coach (src/train/coach.js)
const coach = createCoach({ addGrade, gradeUniforms, GRADE_GLSL, base: BASE, renderer });
let coachLoaded = false;
// a coach shader that calls filmGrade() on a display colour without three's tonemapping chunk (the first
// coach.js did) is switched to filmGradeDisplay(), so its windows keep their brightness under the print
function adoptCoachShaders() {
  world.traverse((o) => {
    for (const m of [].concat(o.material || [])) {
      if (!m.isShaderMaterial || m.userData.film || !m.fragmentShader.startsWith(GRADE_GLSL)) continue;
      m.userData.film = true;
      if (m.fragmentShader.includes('tonemapping_fragment')) continue;
      m.fragmentShader = GRADE_GLSL + m.fragmentShader.slice(GRADE_GLSL.length).replaceAll('filmGrade(', 'filmGradeDisplay(');
      m.needsUpdate = true;
    }
  });
}

// ------------------------------------------------------------------ quartet (stereo video layers)
const video = document.createElement('video');
video.crossOrigin = 'anonymous';
video.playsInline = true;
video.setAttribute('playsinline', '');
video.loop = true;
video.preload = 'auto';
video.muted = true;
const vtex = new THREE.VideoTexture(video);
vtex.colorSpace = THREE.NoColorSpace; // the shader linearises the colour tile itself; the matte tile is data
vtex.minFilter = vtex.magFilter = THREE.LinearFilter;
vtex.generateMipmaps = false;
const peopleGroup = new THREE.Group();
world.add(peopleGroup);
const lookUniforms = {
  uKey: { value: new THREE.Color(1, 1, 1) },       // light on the players (scene-linear), from the ambient probe
  uWinCol: { value: new THREE.Color(3, 3.2, 3.5) }, // what the windows send (light wrap)
  uAmbCol: { value: new THREE.Color(0.3, 0.3, 0.3) },
  uWin: { value: new THREE.Vector4(0.8, 1.82, 0.4, 1.0) },   // sill, top, half width, pitch
  uWall: { value: new THREE.Vector4(1.45, 0.5, 0.2, 0.8) }, // wall z, bay offset, wrap strength, light at the floor
  uEdge: { value: new THREE.Vector4(0.05, 0.9, 0.6, 3.0) }, // matte choke lo / hi, soften radius, wrap radius (px)
  uShadeBack: { value: 0.15 },
  uTone: { value: new THREE.Vector2(1.15, 1.12) }, // contrast, saturation of the footage
  uRimMax: { value: 0.35 }, uRimOff: { value: 0.2 }, // how far the light wrap may go, and how much of it where no window is behind (look presets: back light)
};
const extUniform = { value: new THREE.Vector2(0.8, 1.0) };
const PEOPLE_VERT = /* glsl */ `
  uniform vec4 uFrame; uniform mat4 uToCoach;
  varying vec2 vF; varying vec3 vCoach;
  void main() {
    vF = uFrame.xy + uv * uFrame.zw;                   // position in the eye frame (v up)
    vCoach = (uToCoach * vec4(position, 1.0)).xyz;     // position in the coach
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }`;
const PEOPLE_MATTE_GLSL = /* glsl */ `
  uniform sampler2D map; uniform vec4 tM; uniform float uKind, uShift; uniform vec2 uExt;
  varying vec2 vF;
  vec3 matteAt(vec2 f) { return texture2D(map, tM.xy + clamp(f, 0.002, 0.998) * tM.zw).rgb; }
  // G = everybody, B = a (0.5 + 0.5 front), R = a (1 - 0.5 behind): see tools/train3d/composite_pack.py
  float layerAlpha(vec3 m) {
    float a = m.g, ia = 1.0 / max(a, 0.04);
    float front = smoothstep(0.15, 0.85, (m.b * ia - 0.5) * 2.0);   // dead zones: codec noise must not thin a layer
    // how far the back players are continued behind the front ones (seen when the viewer moves off axis)
    float behind = smoothstep(uExt.x, uExt.y, clamp((1.0 - m.r * ia) * 2.0, 0.0, 1.0));
    return uKind < 0.5 ? a * front : a * (1.0 - front * (1.0 - behind));
  }`;
function peopleMaterial(cfg, layer, eye, frame) {
  const tile = ([x, y, w, h]) => new THREE.Vector4(x / cfg.size[0], 1 - (y + h) / cfg.size[1], w / cfg.size[0], h / cfg.size[1]);
  const uniforms = {
    map: { value: vtex },
    tC: { value: tile(cfg.tiles.colour[eye]) }, tM: { value: tile(cfg.tiles.matte[eye]) }, tP: { value: tile(cfg.tiles.plate[eye]) },
    uFrame: { value: new THREE.Vector4(...frame) },
    uToCoach: { value: new THREE.Matrix4() },
    uKind: { value: layer.kind === 'back' ? 1 : 0 },
    // each eye shows its picture moved by half the player's mean disparity: the player sits AT the plane
    uShift: { value: (eye ? 0.5 : -0.5) * (layer.disparity || 0) },
    uPx: { value: new THREE.Vector2(1 / 1920, 1 / 1080) },
    uExt: extUniform,
  };
  const material = new THREE.ShaderMaterial({
    uniforms: { ...uniforms, ...lookUniforms, ...gradeUniforms, ...compUniforms },
    vertexShader: PEOPLE_VERT,
    fragmentShader: GRADE_GLSL + COMP_GLSL + PEOPLE_MATTE_GLSL + /* glsl */ `
      uniform vec4 tC, tP, uWin, uWall, uEdge; uniform vec2 uPx; uniform vec3 uKey, uWinCol, uAmbCol;
      uniform float uShadeBack, uRimMax, uRimOff; uniform vec2 uTone; uniform mat4 uCompWorldInv;
      varying vec3 vCoach;
      void main() {
        vec2 f = vF + vec2(uShift, 0.0);
        vec3 m0 = matteAt(f);
        // matte: a little softer than the keyer left it, then choked (no fringe, no crisp cut-out edge)
        vec2 o = uPx * uEdge.z;
        float a = layerAlpha(m0) * 2.0
          + layerAlpha(matteAt(f + o * vec2(1.0, 0.4))) + layerAlpha(matteAt(f + o * vec2(-0.4, 1.0)))
          + layerAlpha(matteAt(f + o * vec2(-1.0, -0.4))) + layerAlpha(matteAt(f + o * vec2(0.4, -1.0)));
        float alpha = clamp((a / 6.0 - uEdge.x) / (uEdge.y - uEdge.x), 0.0, 1.0);
        if (alpha < 0.004) discard;
        // how close to the outer silhouette (of everybody, so no rim where one player covers another)
        vec2 w = uPx * uEdge.w;
        float wide = 0.25 * (matteAt(f + w * vec2(1.0, 0.3)).g + matteAt(f + w * vec2(-0.3, 1.0)).g
          + matteAt(f + w * vec2(-1.0, -0.3)).g + matteAt(f + w * vec2(0.3, -1.0)).g);
        float edge = clamp(0.9 - wide * 1.3, 0.0, 1.0);

        vec2 cuv = clamp(f, 0.001, 0.999);
        vec3 col = texture2D(map, tC.xy + cuv * tC.zw).rgb;
        if (uKind > 0.5) {
          float ia = 1.0 / max(m0.g, 0.04);
          col = mix(col, texture2D(map, tP.xy + cuv * tP.zw).rgb, smoothstep(0.15, 0.85, (m0.b * ia - 0.5) * 2.0));
        }
        // relight: the coach's ambient light, dimmer towards the floor; the front players shade the back ones
        // a contrast and saturation trim on the footage (AgX flattens it otherwise), then into linear light
        col = clamp((col - 0.45) * uTone.x + 0.45, 0.0, 1.0);
        col = mix(vec3(dot(col, vec3(0.2126, 0.7152, 0.0722))), col, uTone.y);
        vec3 lit = compSrgbToLin(col) * uKey * mix(uWall.w, 1.0, smoothstep(0.05, 1.05, vCoach.y));
        if (uKind > 0.5) lit *= 1.0 - uShadeBack * textureLod(uCompMatte, compUv(vCoach.xy), 3.2).r * uCompZ.w;
        // light wrap: what is behind this edge on the window wall, as light
        vec3 cam = (uCompWorldInv * vec4(cameraPosition, 1.0)).xyz;
        vec3 d = vCoach - cam;
        vec3 hp = cam + d * ((uWall.x - cam.z) / max(d.z, 1e-3));
        float wx = abs(fract((hp.x - uWall.y) / uWin.w + 0.5) - 0.5) * uWin.w;
        float win = smoothstep(uWin.z + 0.1, uWin.z - 0.1, wx) * smoothstep(uWin.x - 0.1, uWin.x + 0.1, hp.y)
          * smoothstep(uWin.y + 0.1, uWin.y - 0.1, hp.y);
        vec3 behind = mix(uAmbCol, uWinCol, win);
        // a thin rim on the outermost pixels of the silhouette, nothing further in
        lit = mix(lit, behind, clamp(edge * uWall.z * mix(uRimOff, 1.0, win), 0.0, uRimMax));
        gl_FragColor = vec4(filmFinish(lit) * alpha, alpha);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor,
    blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
  });
  material.userData.own = uniforms;
  return material;
}
function matteMaterial(cfg, layer, frame, toCoach) {
  const [x, y, w, h] = cfg.tiles.matte[0];
  return new THREE.ShaderMaterial({
    uniforms: {
      map: { value: vtex }, tM: { value: new THREE.Vector4(x / cfg.size[0], 1 - (y + h) / cfg.size[1], w / cfg.size[0], h / cfg.size[1]) },
      uFrame: { value: new THREE.Vector4(...frame) }, uToCoach: { value: toCoach },
      uKind: { value: layer.kind === 'back' ? 1 : 0 }, uShift: { value: -0.5 * (layer.disparity || 0) }, uExt: extUniform,
    },
    vertexShader: PEOPLE_VERT,
    fragmentShader: PEOPLE_MATTE_GLSL + /* glsl */ `
      void main() { float a = layerAlpha(matteAt(vF + vec2(uShift, 0.0))); gl_FragColor = uKind < 0.5 ? vec4(a, 0.0, 0.0, 1.0) : vec4(0.0, a, 0.0, 1.0); }`,
    blending: THREE.AdditiveBlending, depthTest: false, depthWrite: false, transparent: true,
  });
}
let peopleCfg = null;
const videoZ = new THREE.Vector2(0.45, 1.0); // z of the video layers (people.json), for the coach's shadows

// ------------------------------------------------------------------ quartet as 3D characters (src/train/quartet3d.js)
// the look of the 3D players and the scene's look presets (src/train/quartet3d_look.js)
//   ?look=warm|noir (the Look control; in VR the floor switch next to Video | 3D); ?q=ultra|high|quest: the tier; ?fx=0: without the module
const qlook = query.get('fx') === '0' ? null : createQuartetLook({ renderer, base: BASE, gradeUniforms, GRADE_GLSL, addGrade, tier: query.get('q'), preset: params.look });
if (qlook) world.add(qlook.button);
// a preset also sets the scene-wide numbers main.js owns: exposure, bloom, vignette, matte shadow strength, and the video players' trims
let lookPreset = qlook?.presetParams || null;
let filmBase = null;
function applyLookVideo() {
  const base = peopleCfg?.look || {}, v = lookPreset?.video || {};
  filmBase ||= { ...film };
  Object.assign(film, filmBase, base.film || {}, lookPreset?.film || {});    // bloom, vignette: the page's, then people.json's, then the preset's
  lookUniforms.uWall.value.z = (base.wrap ?? 0.2) * (v.wrap ?? 1);          // light wrap: a window rim on the players
  lookUniforms.uEdge.value.w = (base.edge?.[3] ?? 3.0) * (v.rimPx ?? 1);    // ... its width (pixels of the footage)
  lookUniforms.uRimMax.value = v.rimMax ?? 0.35;
  lookUniforms.uRimOff.value = v.rimOff ?? 0.2;
  const t = base.tone || [1.15, 1.12], k = v.tone || [1, 1];
  lookUniforms.uTone.value.set(t[0] * k[0], t[1] * k[1]);
  applyProbe();                                                             // (the key: less front light under noir)
}
qlook?.onPreset((name, p) => { lookPreset = p; params.look = name; applyLookVideo(); sync(); });
// a new preset changes the coach's light: the ambient probe is measured afresh on the next frame (also in VR)
let probePending = false;
function setLook(name) { params.look = name; qlook?.setPreset(name).then(() => { probePending = true; }); }
addEventListener('keydown', (e) => { if (e.code === 'KeyL' && qlook) setLook(qlook.nextPreset()); });
const q3d = createQuartet3D({ renderer, world, video, base: BASE, gradeUniforms, GRADE_GLSL, compUniforms, COMP_GLSL, addGrade, look: qlook });
// train motion (src/train/trainshake_layer.js, model in trainshake.js): the coach on its suspension, the land on the track, the
// passengers' response as the last animation layer, VR comfort. ?shake=0|1, ?shake_<param>=, ?shake_json=<url>
const motion = createTrainMotion({ world, coach, q3d, addGrade, VIEW, getSpeed: () => params.speed, query });
q3d.postLayers.push(motion.layer);
q3d.trainshake = motion.layer;
const is3d = () => params.quartet === '3d' && q3d.ready;
// The clock and the sound: the keyed video in Video mode, the 3D quartet's own (longer) audio track in 3D mode.
// Segment time = video time + q3d.videoOffset. On a mode change the play state and the time go to the other one.
const media = () => (is3d() && q3d.audio ? q3d.audio : video);
let mediaWas = video;
function handover() {
  const m = media();
  if (m === mediaWas) return;
  const from = mediaWas;
  mediaWas = m;
  const playing = !from.paused;
  const seg = from === video ? (video.currentTime || 0) + q3d.videoOffset : from.currentTime || 0;
  from.pause();
  const t = m === video ? seg - q3d.videoOffset : seg;
  const dur = Number.isFinite(m.duration) && m.duration > 0 ? m.duration : 0;
  try { m.currentTime = dur ? ((t % dur) + dur) % dur : Math.max(t, 0); } catch { /* not seekable yet */ }
  m.muted = from.muted;
  if (playing) m.play().catch(() => {});
  for (const ev of ['play', 'pause']) m.addEventListener(ev, sync);
}
function setQuartet(mode) {
  params.quartet = mode === '3d' ? '3d' : 'video';
  // the video layers stay up until the characters have loaded
  if (params.quartet === '3d' && !q3d.ready) q3d.load(coach.layout).then(sync, (e) => { console.error('3D quartet failed to load', e); params.quartet = 'video'; sync(); });
  sync();
}
async function loadPeople() {
  const cfg = await fetch(`${BASE}/people.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  if (!cfg) return;
  peopleCfg = cfg;
  video.src = `${BASE}/${cfg.video}`;
  const [FW, FH] = cfg.frame_m;
  const look = cfg.look || {};
  if (look.edge) lookUniforms.uEdge.value.fromArray(look.edge);
  if (look.wrap != null) lookUniforms.uWall.value.z = look.wrap;
  if (look.floor != null) lookUniforms.uWall.value.w = look.floor;
  if (look.shade_back != null) lookUniforms.uShadeBack.value = look.shade_back;
  if (look.shadow != null) compUniforms.uCompZ.value.z = look.shadow;
  if (look.behind) extUniform.value.fromArray(look.behind);
  Object.assign(film, look.film || {});
  if (look.tone) lookUniforms.uTone.value.fromArray(look.tone);
  // each layer shows a rectangle of the eye frame (u, v from the top left) on a plane; `anchor` is the frame
  // point that stands at `at` in the coach, `scale` enlarges the players who sat further from the camera
  for (const layer of cfg.layers) {
    const [u0, v0, u1, v1] = layer.uv;
    const s = layer.scale || 1;
    const geo = new THREE.PlaneGeometry((u1 - u0) * FW * s, (v1 - v0) * FH * s);
    const frame = [u0, 1 - v1, u1 - u0, v1 - v0];
    const [au, av] = layer.anchor;
    const pos = new THREE.Vector3(
      layer.at[0] - ((u0 + u1) / 2 - au) * FW * s,   // the picture's u runs towards -x (the viewer looks along +z)
      layer.at[1] - ((v0 + v1) / 2 - av) * FH * s,
      layer.at[2]);
    if (layer.kind === 'back') videoZ.y = layer.at[2];
    else videoZ.x = layer.at[2];
    for (const eye of [0, 1]) {
      const mesh = new THREE.Mesh(geo, peopleMaterial(cfg, layer, eye, frame));
      mesh.layers.set(eye + 1); // three.js WebXR: the left eye renders layer 1, the right eye layer 2
      mesh.position.copy(pos);
      mesh.rotation.y = Math.PI; // face the viewer (who looks along +z)
      mesh.renderOrder = layer.kind === 'back' ? 5 : 6;
      mesh.updateMatrix();
      mesh.material.userData.own.uToCoach.value.copy(mesh.matrix);
      mesh.name = `${layer.name} ${eye ? 'R' : 'L'}`;
      peopleGroup.add(mesh);
      if (eye === 0) {
        const m = new THREE.Mesh(geo, matteMaterial(cfg, layer, frame, mesh.matrix.clone()));
        m.applyMatrix4(mesh.matrix);
        m.frustumCulled = false;
        matteScene.add(m);
      }
    }
  }
}
function renderOffscreen(target, fn) {
  const xr = renderer.xr.enabled;
  const prev = renderer.getRenderTarget();
  renderer.xr.enabled = false; // an ordinary camera, also during an XR frame
  renderer.setRenderTarget(target);
  fn();
  renderer.setRenderTarget(prev);
  renderer.xr.enabled = xr;
}

// ------------------------------------------------------------------ ambient probe: the coach's light on the players
// A tiny HDR render of the coach from the aisle, without the players. The middle of its brightness range is
// the light on seats and walls (level and tint for the players); the top of it is the windows (light wrap).
// It follows whatever the environment does to its materials and lighting.
const probeRT = new THREE.WebGLRenderTarget(64, 40, { type: THREE.HalfFloatType });
const probeCam = new THREE.PerspectiveCamera(72, 64 / 40, 0.05, 100);
probeCam.position.copy(VIEW);
probeCam.lookAt(VIEW.x, 1.0, 1.45);
probeCam.layers.enableAll();
const probeBuf = new Uint16Array(64 * 40 * 4);
const probe = { amb: new THREE.Color(0.25, 0.25, 0.25), win: new THREE.Color(2, 2, 2), ok: false, n: 0 };
function updateProbe(force = false) {
  if (!coachLoaded || (renderer.xr.isPresenting && !force)) return;
  const on = compUniforms.uCompZ.value.w;
  const mode = gradeUniforms.uGradeMode.value;
  const vis = peopleGroup.visible, vis3d = q3d.group.visible;
  const bg = scene.background;
  // in VR the coach is moved onto the viewer (recenter()); the probe looks at it from its own place, so for a
  // forced probe (a look preset changed in the headset) the coach goes back to the origin for this one render
  const moved = renderer.xr.isPresenting ? [world.position.clone(), world.rotation.clone()] : null;
  const place = (pos, rot) => { world.position.copy(pos); world.rotation.copy(rot); world.updateMatrixWorld(true); worldInv.copy(world.matrixWorld).invert(); coach.update(0, params); };
  if (moved) place(new THREE.Vector3(), new THREE.Euler());
  compUniforms.uCompZ.value.w = 0;
  gradeUniforms.uGradeMode.value = 0; // scene-linear
  peopleGroup.visible = false;
  q3d.group.visible = false;
  scene.background = null;
  try {
    renderOffscreen(probeRT, () => renderer.render(scene, probeCam));
    renderer.readRenderTargetPixels(probeRT, 0, 0, 64, 40, probeBuf);
    // sort the pixels into glass (by the window layout) and everything else
    const L = coach.layout || {};
    const sill = L.sill ?? 0.8, top = L.win_top ?? 1.82, hw = (L.win_w ?? 0.8) / 2, pitch = L.pitch ?? 1;
    const wallZ = L.half_width ?? 1.45, bay = L.bays ? ((L.bays[0] % 1) + 1) % 1 : 0.5;
    const px = [], glass = [];
    const ray = new THREE.Vector3();
    for (let j = 0; j < 40; j++) for (let i = 0; i < 64; i++) {
      const o = (j * 64 + i) * 4;
      const r = THREE.DataUtils.fromHalfFloat(probeBuf[o]);
      const g = THREE.DataUtils.fromHalfFloat(probeBuf[o + 1]);
      const b = THREE.DataUtils.fromHalfFloat(probeBuf[o + 2]);
      if (!Number.isFinite(r + g + b)) continue;
      ray.set(((i + 0.5) / 64) * 2 - 1, ((j + 0.5) / 40) * 2 - 1, 0.5).unproject(probeCam).sub(probeCam.position);
      const t = (wallZ - probeCam.position.z) / Math.max(ray.z, 1e-4);
      const hx = probeCam.position.x + ray.x * t, hy = probeCam.position.y + ray.y * t;
      const wx = Math.abs(((((hx - bay) / pitch + 0.5) % 1) + 1) % 1 - 0.5) * pitch;
      const e = [0.2126 * r + 0.7152 * g + 0.0722 * b, r, g, b];
      if (wx < hw - 0.06 && hy > sill + 0.06 && hy < top - 0.06) glass.push(e);
      else if (wx > hw + 0.06 || hy < sill - 0.06 || hy > top + 0.06) px.push(e);
    }
    px.sort((a, b) => a[0] - b[0]);
    glass.sort((a, b) => a[0] - b[0]);
    const mean = (arr, lo, hi) => {
      const s = [0, 0, 0];
      const a = Math.floor(arr.length * lo), b = Math.max(a + 1, Math.floor(arr.length * hi));
      for (let i = a; i < b && i < arr.length; i++) for (let k = 0; k < 3; k++) s[k] += arr[i][k + 1] / (b - a);
      return s;
    };
    // the brightest quarter of the interior is pale paint and steel facing the aisle: about 60% of the light
    // that falls on it, which is the light that falls on the players' near side
    const amb = mean(px, 0.72, 0.97).map((v) => v / 0.6);
    const win = glass.length > 8 ? mean(glass, 0.3, 0.95) : mean(px, 0.97, 1.0);
    if (amb[1] > 1e-4) {
      const k = probe.ok ? 0.35 : 1;
      probe.amb.lerp(new THREE.Color(...amb), k);
      probe.win.lerp(new THREE.Color(...win.map((v) => Math.min(v, 12))), k);
      probe.ok = true;
      probe.n++;
    }
  } catch (e) {
    console.warn('ambient probe failed', e);
  }
  if (moved) place(...moved);
  compUniforms.uCompZ.value.w = on;
  gradeUniforms.uGradeMode.value = mode;
  peopleGroup.visible = vis;
  q3d.group.visible = vis3d;
  scene.background = bg;
  applyProbe();
}
const lumOf = (c) => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;
function applyProbe() {
  const look = peopleCfg?.look || {};
  const gain = (look.key ?? 1.0) * (lookPreset?.video?.key ?? 1);   // trim on the probe's estimate of the light on the players (x the look preset's)
  const tint = look.tint ?? 0.45;        // how much of the coach's colour the light on the players takes
  const la = Math.max(lumOf(probe.amb), 1e-4);
  const key = lookUniforms.uKey.value.copy(probe.amb).multiplyScalar(1 / la).lerp(new THREE.Color(1, 1, 1), 1 - tint);
  key.multiplyScalar(la * gain);
  lookUniforms.uAmbCol.value.copy(probe.amb).multiplyScalar(0.5);
  // the wrap is a soft rim, not a light source: the glass counts as at most a few times the light on the players
  const lw = Math.max(lumOf(probe.win), 1e-4);
  lookUniforms.uWinCol.value.copy(probe.win).multiplyScalar(Math.min(1, ((look.window ?? 3.0) * (lookPreset?.video?.window ?? 1) * la * gain) / lw));
  const L = coach.layout;
  if (L) {
    lookUniforms.uWin.value.set(L.sill ?? 0.8, L.win_top ?? 1.82, (L.win_w ?? 0.8) / 2, L.pitch ?? 1);
    lookUniforms.uWall.value.x = L.half_width ?? 1.45;
    lookUniforms.uWall.value.y = L.bays ? ((L.bays[0] % 1) + 1) % 1 : 0.5;
  }
}

// ------------------------------------------------------------------ film pass (post-processing path)
// renderer.setEffects([filmPass]): three renders the scene (in XR: both eyes, side by side) into its HDR
// buffer and hands it to this pass. Quarter- and eighth-resolution blurs of the HDR picture give the halation
// and bloom of the windows; then the same print as filmFinish(), plus a vignette on the desktop.
const fsGeo = new THREE.BufferGeometry();
fsGeo.setAttribute('position', new THREE.Float32BufferAttribute([-1, 3, 0, -1, -1, 0, 3, -1, 0], 3));
fsGeo.setAttribute('uv', new THREE.Float32BufferAttribute([0, 2, 0, 0, 2, 0], 2));
const fsCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const fsMesh = new THREE.Mesh(fsGeo, null);
fsMesh.frustumCulled = false;
const FS_VERT = /* glsl */ `varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;
// in XR the buffer holds the two eyes side by side: blurs must not reach across the middle
const EYE_CLAMP = /* glsl */ `
  uniform float uStereo; varying vec2 vUv;
  vec2 eyeClamp(vec2 uv, float pad) {
    if (uStereo < 0.5) return uv;
    float h = step(0.5, vUv.x) * 0.5;
    return vec2(clamp(uv.x, h + pad, h + 0.5 - pad), uv.y);
  }`;
const fsMat = (fragmentShader, uniforms) => new THREE.ShaderMaterial({
  uniforms, vertexShader: FS_VERT, fragmentShader, depthTest: false, depthWrite: false, toneMapped: false,
});
const filmU = {
  tScene: { value: null }, tA: { value: null }, tB: { value: null }, uTexel: { value: new THREE.Vector2() },
  uDir: { value: new THREE.Vector2() }, uStereo: { value: 0 }, uBloom: { value: 0.06 }, uVignette: { value: 0 },
  uKnee: { value: new THREE.Vector2() }, // bloom threshold (scene-linear, at exposure 1) and how much above it counts
  uFlicker: { value: 1 }, ...gradeUniforms, ...(qlook?.lens ? qlook.lens.uniforms : {}),
};
const downMat = fsMat(EYE_CLAMP + /* glsl */ `
  uniform sampler2D tScene; uniform vec2 uTexel, uKnee;
  void main() {
    vec3 c = vec3(0.0);
    for (int i = 0; i < 4; i++) {
      vec2 o = vec2(i < 2 ? -1.0 : 1.0, mod(float(i), 2.0) < 0.5 ? -1.0 : 1.0) * uTexel;
      vec3 s = texture2D(tScene, eyeClamp(vUv + o, uTexel.x)).rgb;
      // uKnee.x > 0: keep only what is brighter than the threshold (window highlights), and not all of that
      c += uKnee.x > 0.0 ? min(max(s - uKnee.x, 0.0), vec3(uKnee.y)) : s;
    }
    gl_FragColor = vec4(c * 0.25, 1.0);
  }`, filmU);
const blurMat = fsMat(EYE_CLAMP + /* glsl */ `
  uniform sampler2D tScene; uniform vec2 uDir;
  void main() {
    float pad = abs(uDir.x) * 0.5 + 1e-4;
    vec3 c = texture2D(tScene, eyeClamp(vUv, pad)).rgb * 0.2270270;
    c += (texture2D(tScene, eyeClamp(vUv + uDir * 1.3846154, pad)).rgb + texture2D(tScene, eyeClamp(vUv - uDir * 1.3846154, pad)).rgb) * 0.3162162;
    c += (texture2D(tScene, eyeClamp(vUv + uDir * 3.2307692, pad)).rgb + texture2D(tScene, eyeClamp(vUv - uDir * 3.2307692, pad)).rgb) * 0.0702703;
    gl_FragColor = vec4(c, 1.0);
  }`, filmU);
const printMat = fsMat(GRADE_GLSL + EYE_CLAMP + (qlook?.lens ? qlook.lens.GLSL : 'vec3 lookLens(sampler2D s, vec2 uv, vec3 c) { return c; }') + /* glsl */ `
  uniform sampler2D tScene, tA, tB; uniform vec2 uTexel; uniform float uBloom, uVignette, uFlicker;
  void main() {
    vec3 c = lookLens(tScene, vUv, texture2D(tScene, vUv).rgb);    // ultra: depth of field, contact shading (quartet3d_look.js)
    vec2 q = eyeClamp(vUv, uTexel.x * 4.0);
    // the highlights' excess, spread a little: a tight bloom and a wider, warmer and weaker halation
    c += (texture2D(tA, q).rgb * 0.7 + texture2D(tB, q).rgb * vec3(0.36, 0.3, 0.24)) * uBloom;
    c *= uFlicker;
    vec3 d = compLinToSrgb(compAgX(c * uExposure));
    d = mix(d, filmLook(d, gl_FragCoord.xy), uGrade);
    vec2 v = (vUv - 0.5) * vec2(1.0, 0.8);
    d *= 1.0 - uVignette * smoothstep(0.25, 0.85, length(v) * 1.4);
    gl_FragColor = vec4(compSrgbToLin(d), 1.0);   // three's output pass encodes to sRGB
  }`, filmU);
// trims (people.json look.film): bloom strength, threshold and range, desktop vignette and flicker
const film = { bloom: 0.06, bloomKnee: 2.0, bloomRange: 3.0, vignette: 0.06, flicker: 0 };
const bloomOpts = { type: THREE.HalfFloatType, depthBuffer: false };
const bloomRT = [0, 1, 2, 3].map(() => new THREE.WebGLRenderTarget(4, 4, bloomOpts));
const filmPass = {
  enabled: true,
  needsSwap: true,
  setSize() {},
  render(r, writeBuffer, readBuffer) {
    const W = readBuffer.width, H = readBuffer.height;
    const w4 = Math.max(2, Math.round(W / 4)), h4 = Math.max(2, Math.round(H / 4));
    const w8 = Math.max(2, Math.round(W / 8)), h8 = Math.max(2, Math.round(H / 8));
    if (bloomRT[0].width !== w4 || bloomRT[0].height !== h4) {
      bloomRT[0].setSize(w4, h4); bloomRT[1].setSize(w4, h4); bloomRT[2].setSize(w8, h8); bloomRT[3].setSize(w8, h8);
    }
    const pass = (mat, src, dst, tx, ty, dx = 0, dy = 0, knee = 0) => {
      filmU.uKnee.value.set(knee / gradeUniforms.uExposure.value, film.bloomRange / gradeUniforms.uExposure.value);
      filmU.tScene.value = src.texture;
      filmU.uTexel.value.set(tx, ty);
      filmU.uDir.value.set(dx, dy);
      fsMesh.material = mat;
      r.setRenderTarget(dst);
      r.render(fsMesh, fsCam);
    };
    pass(downMat, readBuffer, bloomRT[0], 1 / W, 1 / H, 0, 0, film.bloomKnee); // 1/4: 4 bilinear taps = a 4x4 box
    pass(blurMat, bloomRT[0], bloomRT[1], 1 / w4, 1 / h4, 1 / w4, 0);
    pass(blurMat, bloomRT[1], bloomRT[0], 1 / w4, 1 / h4, 0, 1 / h4);
    pass(downMat, bloomRT[0], bloomRT[2], 0.5 / w4, 0.5 / h4);    // 1/8
    pass(blurMat, bloomRT[2], bloomRT[3], 1 / w8, 1 / h8, 1.5 / w8, 0);
    pass(blurMat, bloomRT[3], bloomRT[2], 1 / w8, 1 / h8, 0, 1.5 / h8);
    filmU.tA.value = bloomRT[0].texture;
    filmU.tB.value = bloomRT[2].texture;
    pass(printMat, readBuffer, writeBuffer, 1 / W, 1 / H);
  },
};
let postOn = null;
function setPost(on) {
  if (on === postOn) return;
  postOn = on;
  renderer.setEffects(on ? [filmPass] : []);
  gradeUniforms.uGradeMode.value = on ? 0 : 1;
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

// the film pass costs two full-resolution passes per frame; if the headset cannot hold its frame rate with
// it, fall back to the in-material print (same grade and grain, no bloom)
const xrStats = { frames: 0, acc: 0, avg: 0, fellBack: false };
function xrGovernor(dt) {
  xrStats.frames++;
  if (xrStats.frames <= 90) return;
  xrStats.acc += dt;
  if (xrStats.frames !== 270) return;
  xrStats.avg = xrStats.acc / 180;
  const rate = renderer.xr.getSession()?.frameRate || 72;
  if (params.post && query.get('post') !== '1' && xrStats.avg > 1.3 / rate) {
    params.post = false;
    xrStats.fellBack = true;
    sync();
  }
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
    media().muted = false;
    media().play().catch(() => {});
    updateProbe();
    const IS_VISIONOS = /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1;
    const session = await navigator.xr.requestSession('immersive-vr', {
      optionalFeatures: IS_VISIONOS ? ['local-floor'] : ['local-floor', 'hand-tracking'],
    });
    xrSpace = await session.requestReferenceSpace('local-floor').then(() => 'local-floor', () => 'local');
    renderer.xr.setReferenceSpaceType(xrSpace);
    await renderer.xr.setSession(session);
    recenterPending = true;
    xrStats.frames = 0;
    xrStats.acc = 0;
    enterBtn.textContent = 'Exit VR';
    session.addEventListener('end', () => {
      enterBtn.textContent = 'Enter VR';
      world.position.set(0, 0, 0);
      world.rotation.set(0, 0, 0);
      resize(); // the HDR buffer was sized for the headset
    });
  });
  // select (trigger / pinch): play-pause; squeeze or a second hand: recenter
  for (const i of [0, 1, 2, 3]) {
    const c = renderer.xr.getController(i);
    c.addEventListener('select', () => xrSelect(c));
    c.addEventListener('squeeze', () => (recenterPending = true));
    scene.add(c);
  }
}

// select in VR: pointing at the floor switch (or a quick second select, which also undoes the first one's
// play / pause) swaps Video <-> 3D; anything else is play / pause
const xrRay = new THREE.Raycaster();
let lastSelect = -1e9;
function xrSelect(c) {
  if (xrMenu?.select(c)) return; // the simple page's VR menu took it
  const now = performance.now();
  c.updateWorldMatrix(true, false);
  xrRay.ray.origin.setFromMatrixPosition(c.matrixWorld);
  xrRay.ray.direction.set(0, 0, -1).transformDirection(c.matrixWorld);
  if (qlook?.button.visible && xrRay.intersectObject(qlook.button, false).length > 0) { setLook(qlook.nextPreset()); lastSelect = -1e9; return; }
  if (q3d.animButton?.visible && xrRay.intersectObject(q3d.animButton, false).length > 0) { q3d.setAnim(q3d.animMode === 'procedural' ? 'captured' : 'procedural'); if ($('#anim-mode')) $('#anim-mode').value = q3d.animMode; lastSelect = -1e9; return; }
  if (motion.button.visible && xrRay.intersectObject(motion.button, false).length > 0) { motion.toggle(); lastSelect = -1e9; return; }
  if (q3d.corrButton.visible && xrRay.intersectObject(q3d.corrButton, false).length > 0) { q3d.setCorrector(!q3d.corrOn); if ($('#corr-mode')) $('#corr-mode').value = q3d.corrOn ? 'live' : 'off'; lastSelect = -1e9; return; }
  const hit = q3d.button.visible && xrRay.intersectObject(q3d.button, false).length > 0;
  const twice = now - lastSelect < 450;
  lastSelect = twice ? -1e9 : now;
  if (!hit) togglePlay();
  if (hit || twice) setQuartet(params.quartet === '3d' ? 'video' : '3d');
}

// the simple page's VR menu (src/simple/xrmenu.js): 5-6 switch in place, 1-4 open vr.html; Warm / Noir
const xrMenu = SIMPLE ? createXrMenu({
  renderer, scene, looks: !!qlook, current: currentDemo()?.id,
  onPick: (d) => { if (d.page === '/train.html') { setQuartet(d.q.quartet); setCurrentDemo(d); } else goToDemo(d, true); },
  onLook: (name) => setLook(name), getLook: () => params.look,
  onPlay: () => togglePlay(), isPlaying: () => !media().paused,
}) : null;

// ------------------------------------------------------------------ UI
function togglePlay() {
  const m = media();
  m.muted = false;
  if (m.paused) m.play().catch(() => {});
  else m.pause();
}
function sync() {
  $('#grade-v').textContent = params.grade.toFixed(2);
  $('#exposure-v').textContent = params.exposure.toFixed(2);
  $('#speed-v').textContent = `${params.speed} m/s`;
  handover();
  $('#play').textContent = media().paused ? 'Play' : 'Pause';
  if ($('#post')) $('#post').checked = params.post;
  gradeUniforms.uGrade.value = params.grade;
  gradeUniforms.uExposure.value = params.exposure * (lookPreset?.exposure ?? 1);
  if ($('#look-mode')) $('#look-mode').value = params.look;
  peopleGroup.visible = params.people && !is3d();
  q3d.setVisible(params.people && is3d());
  if ($('#quartet-mode')) $('#quartet-mode').value = params.quartet;
  q3d.drawButton(params.quartet, params.quartet === '3d' && !q3d.ready);
}
for (const [id, key] of [['grade', 'grade'], ['exposure', 'exposure'], ['speed', 'speed']]) {
  $(`#${id}`).addEventListener('input', (e) => { params[key] = +e.target.value; sync(); });
}
$('#people').addEventListener('change', (e) => { params.people = e.target.checked; sync(); });
$('#post')?.addEventListener('change', (e) => { params.post = e.target.checked; sync(); });
$('#quartet-mode')?.addEventListener('change', (e) => setQuartet(e.target.value));
$('#look-mode')?.addEventListener('change', (e) => setLook(e.target.value));
// the live humanizer of the 3D quartet: mode, amount, seed and one gain per layer
if ($('#hz-mode')) {
  $('#hz-mode').value = q3d.hzMode;
  $('#hz-mode').addEventListener('change', (e) => q3d.setHumanize(e.target.value));
  $('#hz-amount').value = q3d.hzParams.amount;
  $('#hz-amount').addEventListener('input', (e) => { q3d.hzParams.amount = +e.target.value; $('#hz-amount-v').textContent = (+e.target.value).toFixed(2); });
  $('#hz-amount-v').textContent = q3d.hzParams.amount.toFixed(2);
  const box = $('#hz-layers');
  const add = (key, min, max, step) => {
    const l = document.createElement('label');
    l.className = 'field slider';
    l.innerHTML = `${key} <input type="range" min="${min}" max="${max}" step="${step}" value="${q3d.hzParams[key]}" /><output>${q3d.hzParams[key]}</output>`;
    l.querySelector('input').addEventListener('input', (e) => { q3d.hzParams[key] = +e.target.value; l.querySelector('output').textContent = e.target.value; });
    box.appendChild(l);
  };
  add('seed', 1, 99, 1);
  for (const k of ['breath', 'cue', 'glance', 'viewer', 'sway', 'nod', 'scapula', 'follow', 'shifts', 'asym', 'drift', 'tremor']) add(k, 0, k === 'viewer' ? 1 : 3, 0.05);
}
// the live corrector (third layer): Live / Off, and a panel with every parameter (global, per group, per player) and
// Copy / Download of the whole parameter object (JSON; load it back with ?corr_json=<url> or corrector.importParams)
if ($('#corr-mode')) {
  $('#corr-mode').value = q3d.corrOn ? 'live' : 'off';
  $('#corr-mode').addEventListener('change', (e) => q3d.setCorrector(e.target.value === 'live'));
  const box = $('#corr-box');
  let scope = 'all';
  const build = () => {
    const c = q3d.corrector;
    box.textContent = '';
    if (!c) { box.textContent = 'Switch the quartet to 3D first.'; return; }
    const head = document.createElement('div');
    head.style.cssText = 'display:flex;gap:8px;align-items:center;flex-basis:100%';
    const sel = document.createElement('select');
    for (const s of ['all', 'chin', 'cello', ...c.players]) { const o = document.createElement('option'); o.value = s; o.textContent = s === 'chin' ? 'violins + viola' : s; sel.appendChild(o); }
    sel.value = scope;
    sel.addEventListener('change', () => { scope = sel.value; build(); });
    const btn = (label, fn) => { const b = document.createElement('button'); b.className = 'btn'; b.textContent = label; b.addEventListener('click', fn); return b; };
    const json = () => JSON.stringify(c.exportParams(), null, 1);
    head.append(sel,
      btn('Copy JSON', () => navigator.clipboard?.writeText(json()).catch(() => {})),
      btn('Download JSON', () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([json()], { type: 'application/json' })); a.download = 'corrector_params.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }),
      btn('Defaults', () => { c.reset(); build(); }));
    box.appendChild(head);
    const add = (key, min, max, step, value, onInput, label) => {
      const l = document.createElement('label');
      l.className = 'field slider';
      l.title = label || key;
      l.innerHTML = `${key} <input type="range" min="${min}" max="${max}" step="${step}" value="${value}" /><output>${+(+value).toFixed(3)}</output>`;
      l.querySelector('input').addEventListener('input', (e) => { onInput(+e.target.value); l.querySelector('output').textContent = +(+e.target.value).toFixed(3); });
      box.appendChild(l);
    };
    add('amount', 0, 1, 0.05, c.params.amount, (v) => { c.params.amount = v; }, 'how much of the correction is applied');
    const grp = scope === 'all' ? null : scope === 'chin' || scope === 'cello' ? scope : (c.get('instAz', scope) === undefined ? 'cello' : 'chin');
    for (const p of CORRECTOR_PARAMS) {
      if (grp && p.group !== 'both' && p.group !== grp) continue;
      const read = scope === 'all' ? (p.group === 'cello' ? 'cello' : 'chin') : scope;
      if (p.key === 'strokeModel') {
        const h = document.createElement('div');
        h.style.cssText = 'flex-basis:100%;margin-top:6px;opacity:.75;font-size:12px';
        h.textContent = "Bow-stroke model: the bow's travel and the bow arm from the capture's events (bow changes, strokes, strings, rests)";
        box.appendChild(h);
      }
      add(p.key, p.min, p.max, p.step, c.get(p.key, read), (v) => c.set(p.key, v, scope), p.label);
    }
  };
  $('#corr-panel').addEventListener('toggle', (e) => { if (e.target.open) build(); });
}
// the animation mode of the 3D quartet: Captured (clip, humanizer, corrector) or Procedural (procplay.js), and a panel
// with the procedural engine's parameters (one JSON object: Copy / Download; load it back with ?pp_json=<url>)
if ($('#anim-mode')) {
  $('#anim-mode').value = q3d.animMode;
  $('#anim-mode').addEventListener('change', (e) => q3d.setAnim(e.target.value));
  const box = $('#pp-box');
  let scope = 'all';
  const build = () => {
    const pp = q3d.procplay;
    box.textContent = '';
    if (!pp) { box.textContent = 'Switch the quartet to 3D first.'; return; }
    const head = document.createElement('div');
    head.style.cssText = 'display:flex;gap:8px;align-items:center;flex-basis:100%';
    const sel = document.createElement('select');
    for (const s of ['all', ...pp.players]) { const o = document.createElement('option'); o.value = s; o.textContent = s; sel.appendChild(o); }
    sel.value = scope;
    sel.addEventListener('change', () => { scope = sel.value; build(); });
    const btn = (label, fn) => { const b = document.createElement('button'); b.className = 'btn'; b.textContent = label; b.addEventListener('click', fn); return b; };
    const json = () => JSON.stringify(pp.exportParams(), null, 1);
    head.append(sel,
      btn('Copy JSON', () => navigator.clipboard?.writeText(json()).catch(() => {})),
      btn('Download JSON', () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([json()], { type: 'application/json' })); a.download = 'procplay_params.json'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }),
      btn('Defaults', () => { pp.reset(); build(); }));
    box.appendChild(head);
    for (const p of PROCPLAY_PARAMS) {
      const l = document.createElement('label');
      l.className = 'field slider';
      l.title = p.label;
      const v = pp.get(p.key, scope);
      l.innerHTML = `${p.key} <input type="range" min="${p.min}" max="${p.max}" step="${p.step}" value="${v}" /><output>${+(+v).toFixed(3)}</output>`;
      l.querySelector('input').addEventListener('change', (e) => pp.set(p.key, +e.target.value, scope));
      l.querySelector('input').addEventListener('input', (e) => { l.querySelector('output').textContent = +(+e.target.value).toFixed(3); });
      box.appendChild(l);
    }
  };
  $('#pp-panel').addEventListener('toggle', (e) => { if (e.target.open) build(); });
}
initTrainMotionUI(motion);
$('#play').addEventListener('click', togglePlay);
video.addEventListener('play', sync);
video.addEventListener('pause', sync);
addEventListener('keydown', (e) => { if (e.code === 'Space') { e.preventDefault(); togglePlay(); } });

function resize() {
  if (renderer.xr.isPresenting) return;
  const w = canvas.clientWidth || innerWidth, h = canvas.clientHeight || innerHeight;   // half the page in side-by-side
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
// side by side: the source footage left, the 3D view right, on the 3D quartet's clock (src/train/sbs.js, ?sbs=1)
const sbs = createSideBySide({ canvas, base: `${ASSETS}/`, getClock: () => (is3d() ? q3d.audio : null), onLayout: resize });
function setSbs(on) {
  if (on && params.quartet !== '3d') setQuartet('3d');
  sbs.toggle(on);
  if (on) {   // a wider view of all four players from the aisle, closer to the footage's framing (orbit freely after)
    camera.position.set(2.45, 1.35, -0.3);
    controls.target.set(1.0, 0.8, 0.9);
    controls.update();
  }
  if ($('#sbs')) $('#sbs').textContent = sbs.enabled ? 'Side by side: on' : 'Side by side';
}
$('#sbs')?.addEventListener('click', () => setSbs(!sbs.enabled));
addEventListener('resize', resize);

// ------------------------------------------------------------------ loop
const clock = new THREE.Clock();
let probeTimer = 0;
renderer.setAnimationLoop(() => {
  const raw = clock.getDelta();
  const dt = Math.min(raw, 0.1);
  const presenting = renderer.xr.isPresenting;
  gradeUniforms.uTime.value += dt;
  coach.update(dt, params);
  if (presenting) {
    if (recenterPending && recenter()) recenterPending = false;
    xrGovernor(raw);
  } else {
    controls.update();
    probeTimer -= dt;
    if (probeTimer <= 0 && coachLoaded) {
      updateProbe();
      probeTimer = probe.n < 6 ? 0.5 : 3; // textures and lightmaps may still be arriving
    }
  }
  motion.update(dt, presenting);   // the coach's motion (world), the land's track frame; the head is never moved
  world.updateMatrixWorld();
  worldInv.copy(world.matrixWorld).invert();
  setPost(params.post);
  // the print: grain wraps at the eye's width so both eyes get the same grain; finer and quieter in the headset
  const xrCam = presenting ? renderer.xr.getCamera() : null;
  gradeUniforms.uEyeW.value = xrCam?.cameras?.[0]?.viewport?.z || 1e6;
  gradeUniforms.uGrain.value = presenting ? 0.035 : 0.05;
  filmU.uStereo.value = presenting ? 1 : 0;
  filmU.uBloom.value = film.bloom;
  filmU.uVignette.value = presenting ? 0 : film.vignette;     // a vignette glued to the head is wrong in VR
  filmU.uFlicker.value = presenting ? 1 : 1 + film.flicker * Math.sin(Math.floor(gradeUniforms.uTime.value * 24) * 12.9898);
  // the players' matte for shadows
  const shade3d = params.people && is3d();
  const shade = shade3d || (params.people && peopleGroup.children.length > 0 && video.readyState >= 2);
  compUniforms.uCompZ.value.w = shade ? 1 : 0;
  const [zFront, zBack] = shade3d ? q3d.seatZ : [videoZ.x, videoZ.y];
  compUniforms.uCompZ.value.x = zFront;
  compUniforms.uCompZ.value.y = zBack;
  const switches = presenting && !SIMPLE; // the simple page has its own VR menu instead of the floor switches
  q3d.button.visible = switches;
  q3d.corrButton.visible = switches && is3d();
  if (q3d.animButton) q3d.animButton.visible = switches && is3d();
  if (qlook) qlook.button.visible = switches;
  motion.button.visible = switches;
  motion.applyVideo(peopleGroup);
  xrMenu?.update();
  q3d.update(probe, presenting ? renderer.xr.getCamera() : camera);
  sbs.update(presenting);
  // the look: baked shadows on the coach take over from most of the matte's; the lens needs the scene's depth
  if (probePending && coachLoaded) { probePending = false; probe.ok = false; updateProbe(true); }
  qlook?.update(dt, { world, camera: presenting ? xrCam : camera, active: shade3d && q3d.group.visible });
  if (qlook) compUniforms.uCompZ.value.z = (peopleCfg?.look?.shadow ?? 1) * (shade3d ? lookPreset?.matte ?? 0.3 : 1);
  if (qlook?.lens) {
    const on = !presenting && postOn && shade3d && query.get('lens') !== '0';
    qlook.lens.uniforms.uLookLensOn.value = on ? 1 : 0;
    if (on) qlook.lens.prepare(scene, camera);
  }
  if (shade3d) renderOffscreen(matteRT, () => q3d.renderMatte(scene, MATTE));
  else if (shade) renderOffscreen(matteRT, () => renderer.render(matteScene, matteCam));
  renderer.render(scene, camera);
});

// test hook
window.__train = {
  params, camera, controls, video, world, peopleGroup, sync, renderer, probe, xrStats, lookUniforms, compUniforms, gradeUniforms,
  updateProbe, applyProbe, matteRT, VIEW, film, q3d, motion, setQuartet, media, look: qlook, setLook, scene, sbs, setSbs,
  get loaded() { return coachLoaded; },
  get post() { return postOn; },
};

resize();
sync();
coach.load(world).then(() => { adoptCoachShaders(); coachLoaded = true; updateProbe(); qlook?.load().then(() => { qlook.patchCoach(world); qlook.addAtmosphere(world); probePending = qlook.preset !== 'warm'; }); }).catch((e) => console.error('coach load failed', e));
loadPeople().then(applyLookVideo);
if (params.quartet === '3d') setQuartet('3d');
if (query.get('sbs') === '1') setSbs(true);
initSimple();
initXR();
$('#hint').innerHTML = isSecureContext
  ? 'Quest 3 / Vision Pro: press <b>Enter VR</b>. Trigger / pinch: play-pause (twice quickly, or on the floor switch: Video / 3D). Squeeze: recenter.'
  : 'WebXR needs HTTPS: open <code>https://&lt;this-PC-IP&gt;:3881/train.html</code> on the headset.';
