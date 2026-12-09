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
//
// Presentation effects (independent toggles, all modes)
//   edge  : 'hard' (thin feather), 'soft' (cloudy, Vision-Pro-style: the border band blurs progressively
//           and fades out through drifting fbm noise), or 'splat' (the border dissolves into Gaussian splat
//           particles that take the video's colour, drift outward and fade; in depth mode they sit at the
//           reconstructed depth).
//   backdrop : what surrounds the frame
//           'void'   dark room with a floor glow
//           'extend' "infinite edges": every direction takes the colour of the nearest video edge (the video is
//                    reduced to a tiny blurred image each frame and sampled clamp-to-edge on a sphere), so the
//                    world continues the frame's colours instead of black
//           'env'    a static 360° equirectangular panorama per clip (public/vr/env/<clip>.jpg), generated to
//                    extend the scene of the footage
import './style.css';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { initSimple, SIMPLE, setCurrentDemo, goToDemo, currentDemo } from '../simple/simple.js';
import { createXrMenu } from '../simple/xrmenu.js';

const $ = (s) => document.querySelector(s);
// VITE_ASSET_BASE: where the large media live (the hosted site serves them from Vercel Blob; empty = this server)
const ASSETS = import.meta.env.VITE_ASSET_BASE || '';
const MEDIA = `${ASSETS}/vr/media`;

// ------------------------------------------------------------------ state
const params = {
  clip: null,
  model: null,
  mode: 'depth',
  strength: 1, // 0 = flat card, 1 = full reconstructed depth, 2 = exaggerated
  distance: 1, // uniform world scale around the viewer
  fov: 68, // horizontal angular size of the image, degrees
  layered: true, // front layer + background fill layer for disocclusions
  // Vision Pro cursor: 'head' = always-visible cursor that follows your head (click with pinch / mouse click);
  // 'eyes' = native look + pinch. visionOS gives WebXR pages no mouse movement in immersive mode.
  pointer: 'eyes', // native visionOS look + tap by default; 'head' cursor is opt-in (panel or ?pointer=head)
  wiggle: true,
  aspect: 16 / 9, // of one eye / the colour image; read from the video
  near: 1.3, // metres for disparity = 1 (closest thing in the clip)
  far: 7.0, // metres for disparity = 0
  edge: 'soft', // 'hard' | 'soft' | 'splat'
  // soft/splat edge: how far the fade reaches in from each side (image-height units; 0 = crisp edge)
  crop: { t: 0.12, b: 0.3, l: 0.3, r: 0.3 },
  // stereo (SBS) depth. sbsGain 1 = every stereo source scaled to the same strong depth range (2.2% of the
  // width); pop = extra convergence shift (fraction of eye width) on top of the automatic one, which puts
  // the nearest subjects ~1% in front of the screen
  sbsGain: 1.0,
  pop: 0.0,
  backdrop: 'void', // 'void' | 'extend' | 'env'
};
const EDGE_MODES = ['hard', 'soft', 'splat'];
const BACKDROPS = ['void', 'extend', 'env'];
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
  floor.renderOrder = -5; // before the (transparent, edge-faded) video surfaces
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

// ------------------------------------------------------------------ edge treatment (shared GLSL)
const edgeUniforms = {
  edgeMode: { value: 1 }, // 0 hard, 1 soft, 2 splat
  edgeW: { value: 0.3 }, // fade band width in units of image height (set per mode in layout)
  cornerR: { value: 0.45 }, // corner radius of the rounded "blob" outline, image-height units (max 0.5)
  blurR: { value: 0.05 }, // max blur radius at the outer edge, image-height units
  edgeWs: { value: new THREE.Vector4(0.3, 0.3, 0.3, 0.12) }, // per-side band width L, R, B, T (image-height units)
  uTime: { value: 0 },
  vAspect: { value: 16 / 9 },
};
// SAMPLE(uv) must be #defined by the including shader (colour lookup in [0,1]² image space).
const EDGE_GLSL = /* glsl */ `
  uniform float edgeMode, edgeW, cornerR, blurR, uTime, vAspect;
  uniform vec4 edgeWs;
  float hash12(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * 0.1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }
  float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1.0, 0.0)), f.x), mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0, 1.0)), f.x), f.y);
  }
  float fbm(vec2 p) { float s = 0.0, a = 0.5; for (int i = 0; i < 4; i++) { s += a * vnoise(p); p = p * 2.03 + 17.1; a *= 0.5; } return s; }
  // distance to the nearest frame edge, in units of image height
  float edgeDist(vec2 uv) { return min(min(uv.x, 1.0 - uv.x) * vAspect, min(uv.y, 1.0 - uv.y)); }
  // distance inside a rounded rectangle that fills the frame: the soft/splat outline is a blob, not a rectangle
  float blobDist(vec2 uv) {
    vec2 b = vec2(vAspect * 0.5, 0.5);
    float r = min(cornerR, 0.5);
    vec2 d = abs(uv * vec2(vAspect, 1.0) - b) - b + r;
    return -(length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - r);
  }
  // 1 inside, 0 at the frame edge; each side has its own band width (edgeWs = L, R, B, T), the corners
  // round off where two bands meet. pull (fraction of the band) moves the fade inward, k scales the ramp.
  float bandT(vec2 uv, float pull, float k) {
    vec2 q = uv * vec2(vAspect, 1.0);
    vec4 d = vec4(q.x, vAspect - q.x, uv.y, 1.0 - uv.y);
    vec4 w = max(edgeWs, vec4(0.004));
    vec4 u = clamp(1.0 - (d - pull * w) / (k * w), 0.0, 1.0);
    return clamp(1.0 - length(vec2(max(u.x, u.y), max(u.z, u.w))), 0.0, 1.0);
  }
  // x = alpha, y = blur amount (0..1), z = haze amount (0..1)
  vec3 edgeFade(vec2 uv) {
    if (edgeMode < 0.5) return vec3(smoothstep(0.0, 0.018, edgeDist(uv)), 0.0, 0.0);
    float e = blobDist(uv);
    vec2 q = uv * vec2(vAspect, 1.0);
    if (edgeMode < 1.5) {
      // soft: cloudy boundary (slowly drifting fbm, it only ever pulls the fade inward so alpha is 0 at the
      // frame edge), blur ramps up and alpha ramps down toward the edge
      float n = fbm(q * 1.5 + vec2(uTime * 0.018, -uTime * 0.014));
      float t = bandT(uv, n * 0.4, 0.8);
      float a = t * t * (3.0 - 2.0 * t);
      return vec3(a, 1.0 - smoothstep(0.0, 0.9, t), 1.0 - t);
    }
    // splat: the image itself breaks up in blotches halfway into the band; particles carry the rest
    float n = fbm(q * 7.0 + vec2(0.0, uTime * 0.05)) * 0.7 + fbm(q * 1.5 + uTime * 0.015) * 0.3;
    float t = bandT(uv, 0.0, 1.0);
    return vec3(smoothstep(0.12, 0.5, t + (n - 0.5) * 0.4) * smoothstep(0.0, 0.2, t), 0.0, 0.0);
  }
  vec3 blurColor(vec2 uv, float amt) {
    vec3 c = SAMPLE(uv);
    if (amt < 0.01) return c;
    float r = amt * blurR;
    vec3 acc = c;
    for (int i = 0; i < 16; i++) {
      float fi = float(i) + 0.5;
      float ang = fi * 2.39996; // golden-angle disc
      vec2 o = vec2(cos(ang) / vAspect, sin(ang)) * sqrt(fi / 16.0) * r;
      acc += SAMPLE(clamp(uv + o, vec2(0.002), vec2(0.998)));
    }
    return acc / 17.0;
  }
  vec4 edgeShade(vec2 uv, vec3 base, vec2 colorUv) {
    vec3 f = edgeFade(uv);
    if (f.x < 0.004) discard; // fully faded: write neither colour nor depth
    vec3 c = f.y > 0.01 ? blurColor(colorUv, f.y) : base;
    c = mix(c, c * 0.82 + vec3(0.07), f.z * 0.35); // faint mist toward the edge
    return vec4(c, f.x);
  }
`;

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
  ...edgeUniforms,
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
  fragmentShader: DEPTH_COMMON + '#define SAMPLE(uv) colorAt(uv)\n' + EDGE_GLSL + /* glsl */ `
    void main() {
      if (edgeCut > 0.0 && vStretch > edgeCut) discard;
      gl_FragColor = edgeShade(vUv, colorAt(vUv), vUv);
    }`,
  transparent: true,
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
  fragmentShader: DEPTH_COMMON + '#define SAMPLE(uv) colorAt(uv)\n' + EDGE_GLSL + /* glsl */ `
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
      gl_FragColor = edgeShade(vUv, colorAt(best), best);
    }`,
  transparent: true,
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
    uniforms: { map: { value: videoTex }, rect: { value: new THREE.Vector4(...uvRect) }, ...edgeUniforms },
    vertexShader: /* glsl */ `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D map; uniform vec4 rect; varying vec2 vUv;
      #define SAMPLE(uv) texture2D(map, rect.xy + (uv) * rect.zw).rgb
      ${EDGE_GLSL}
      void main(){
        gl_FragColor = edgeShade(vUv, SAMPLE(vUv), vUv);
      }`,
    transparent: true,
    depthWrite: false, // faded border must not hide what is behind it
  });
}
// Stereo screen with live depth scaling. <model>_sbsd.mp4 carries each eye's disparity (x_left - x_right,
// eye px, 128 + d * 127 / 64) in a strip under the pair (see tools/vr/make_sbsd.py). Each eye is resampled
// so the disparity becomes gain * d + pop: left eye x_src = x - (a * d(x_src) + pop / 2), right eye
// x_src = x + (a * d(x_src) + pop / 2), a = (gain - 1) / 2, solved by fixed-point iteration.
const SBS_DMAX_PX = 64;
const SBS_TARGET_RANGE = 0.022; // disparity range (p2..p98) at sbsGain 1, fraction of eye width
const SBS_NEAR_TARGET = 0.01; // nearest subjects (p98) sit this far in front of the screen
let sbsStats = null; // { p2, p50, p98, w } of the loaded _sbsd video (from the manifest)
function stereoGainPop() {
  if (!sbsStats || !stereoUniforms.useDisp.value) return { gain: 1, pop: params.pop };
  const w = sbsStats.w;
  const range = Math.max(sbsStats.p98 - sbsStats.p2, 4);
  const gain = Math.min(8, Math.max(0.25, (params.sbsGain * SBS_TARGET_RANGE * w) / range));
  const pop = (SBS_NEAR_TARGET * w - gain * sbsStats.p98) / w + params.pop;
  return { gain, pop };
}
const stereoUniforms = { gain: { value: 2 }, pop: { value: 0 }, dmaxU: { value: SBS_DMAX_PX / 1920 }, useDisp: { value: 0 } };
function stereoMaterial(eyeSign) {
  return new THREE.ShaderMaterial({
    uniforms: {
      map: { value: videoTex },
      rect: { value: new THREE.Vector4(eyeSign > 0 ? 0 : 0.5, 0, 0.5, 1) },
      drect: { value: new THREE.Vector4(eyeSign > 0 ? 0 : 0.5, 0, 0.5, 1 / 3) },
      eyeSign: { value: eyeSign },
      ...stereoUniforms,
      ...edgeUniforms,
    },
    vertexShader: /* glsl */ `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D map; uniform vec4 rect, drect; uniform float eyeSign, gain, pop, dmaxU, useDisp; varying vec2 vUv;
      #define SAMPLE(uv) texture2D(map, rect.xy + clamp(uv, vec2(0.0005), vec2(0.9995)) * rect.zw).rgb
      ${EDGE_GLSL}
      float dispU(float x, float y) {
        vec2 uv = drect.xy + vec2(clamp(x, 0.001, 0.999), clamp(y, 0.01, 0.99)) * drect.zw;
        return (texture2D(map, uv).r * 255.0 - 128.0) / 127.0 * dmaxU;
      }
      void main(){
        vec2 uv = vUv;
        if (useDisp > 0.5) {
          float a = (gain - 1.0) * 0.5;
          float xs = uv.x;
          for (int i = 0; i < 4; i++) xs = vUv.x - eyeSign * (a * dispU(xs, vUv.y) + pop * 0.5);
          uv.x = xs;
        } else {
          uv.x = vUv.x - eyeSign * pop * 0.5;
        }
        gl_FragColor = edgeShade(vUv, SAMPLE(uv), uv);
      }`,
    transparent: true,
    depthWrite: false,
  });
}
const screenGeo = new THREE.PlaneGeometry(1, 1);
const sbsLeft = new THREE.Mesh(screenGeo, stereoMaterial(1));
const sbsRight = new THREE.Mesh(screenGeo, stereoMaterial(-1));
sbsLeft.layers.set(1); // three.js WebXR: left eye camera renders layer 1, right eye layer 2
sbsRight.layers.set(2);
const flatScreen = new THREE.Mesh(screenGeo, screenMaterial([0, 0.5, 1, 0.5]));
stage.add(sbsLeft, sbsRight, flatScreen);

// ------------------------------------------------------------------ edge splats (Gaussian particles)
// Each particle is born in the border band, takes the video colour at its birth pixel, drifts outward past
// the frame edge while it grows, and fades out: the frame dissolves into a halo of soft Gaussian splats.
const SPLAT_COUNT = 14000;
const splatUniforms = {
  map: { value: videoTex },
  colorRect: { value: new THREE.Vector4(0, 0.5, 1, 0.5) },
  useDepth: { value: 1 },
  viewportH: { value: 1000 },
  opacity: { value: 0 },
  near: depthUniforms.near, far: depthUniforms.far, screenZ: depthUniforms.screenZ, strength: depthUniforms.strength,
  scale: depthUniforms.scale, tanX: depthUniforms.tanX, tanY: depthUniforms.tanY, texel: depthUniforms.texel,
  ...edgeUniforms,
};
const splatGeo = new THREE.BufferGeometry();
{
  const seeds = new Float32Array(SPLAT_COUNT * 4);
  for (let i = 0; i < seeds.length; i++) seeds[i] = Math.random();
  splatGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(SPLAT_COUNT * 3), 3));
  splatGeo.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 4));
}
const splatMat = new THREE.ShaderMaterial({
  uniforms: splatUniforms,
  vertexShader: /* glsl */ `
    uniform sampler2D map;
    uniform vec4 colorRect;
    uniform float useDepth, viewportH, opacity, near, far, screenZ, strength, scale, tanX, tanY, edgeW, cornerR, uTime, vAspect;
    uniform vec2 texel;
    attribute vec4 aSeed;
    varying vec3 vColor;
    varying float vAlpha;
    float disp(vec2 uv) {
      vec2 d = vec2(clamp(uv.x, texel.x, 1.0 - texel.x), clamp(uv.y * 0.5, texel.y, 0.5 - 2.0 * texel.y));
      return texture2D(map, d).r;
    }
    float zOf(float d) {
      float inv = mix(1.0 / screenZ, d * (1.0 / near - 1.0 / far) + 1.0 / far, strength);
      return 1.0 / max(inv, 1e-3);
    }
    // point + outward normal on the rounded-rectangle outline (q-space: x in [0, aspect], y in [0, 1]),
    // parameterised by arc length so particles are spread evenly along it
    void contour(float u, out vec2 p, out vec2 n) {
      float r = min(cornerR, 0.5);
      vec2 b = vec2(vAspect * 0.5, 0.5);
      float sx = b.x - r, sy = b.y - r, arc = 1.5707963 * r;
      float L = 4.0 * (sx + sy) + 4.0 * arc;
      float s = u * L;
      vec2 c = b; // centre
      if (s < 2.0 * sx) { p = c + vec2(-sx + s, b.y); n = vec2(0.0, 1.0); return; } s -= 2.0 * sx;
      if (s < arc) { float a = 1.5707963 - s / max(r, 1e-4); n = vec2(cos(a), sin(a)); p = c + vec2(sx, sy) + n * r; return; } s -= arc;
      if (s < 2.0 * sy) { p = c + vec2(b.x, sy - s); n = vec2(1.0, 0.0); return; } s -= 2.0 * sy;
      if (s < arc) { float a = -s / max(r, 1e-4); n = vec2(cos(a), sin(a)); p = c + vec2(sx, -sy) + n * r; return; } s -= arc;
      if (s < 2.0 * sx) { p = c + vec2(sx - s, -b.y); n = vec2(0.0, -1.0); return; } s -= 2.0 * sx;
      if (s < arc) { float a = -1.5707963 - s / max(r, 1e-4); n = vec2(cos(a), sin(a)); p = c + vec2(-sx, -sy) + n * r; return; } s -= arc;
      if (s < 2.0 * sy) { p = c + vec2(-b.x, -sy + s); n = vec2(-1.0, 0.0); return; } s -= 2.0 * sy;
      float a = 3.1415926 - s / max(r, 1e-4); n = vec2(cos(a), sin(a)); p = c + vec2(-sx, sy) + n * r;
    }
    void main() {
      vec2 q, n;
      contour(aSeed.x, q, n);
      float inward = aSeed.z * edgeW * 0.8;
      q -= n * inward;
      float h1 = fract(aSeed.w * 13.71), h2 = fract(aSeed.w * 91.37), h3 = fract(aSeed.z * 57.13);
      float life = fract(uTime * (0.055 + 0.05 * h1) + aSeed.w * 7.0);
      vec2 t = vec2(-n.y, n.x);
      vec2 qp = q + n * life * edgeW * (0.25 + 0.75 * h2)
                  + t * ((h3 - 0.5) * 0.05 * life + sin(uTime * 0.6 + aSeed.y * 40.0) * 0.004);
      vec2 uv0 = clamp(q / vec2(vAspect, 1.0), vec2(0.002), vec2(0.998));
      vec2 uvp = qp / vec2(vAspect, 1.0);
      vColor = texture2D(map, colorRect.xy + uv0 * colorRect.zw).rgb;
      float z = useDepth > 0.5 ? zOf(disp(uv0)) : screenZ;
      z *= 1.0 + (h3 - 0.5) * 0.08 * life; // a little volume
      vec3 p = vec3((uvp.x - 0.5) * 2.0 * tanX * z, (uvp.y - 0.5) * 2.0 * tanY * z, -z) * scale;
      vec4 mv = modelViewMatrix * vec4(p, 1.0);
      gl_Position = projectionMatrix * mv;
      float sizeH = (0.008 + 0.024 * life * (0.4 + h1)) * (1.0 + inward / edgeW); // image-height units
      float world = sizeH * 2.0 * tanY * z * scale;
      gl_PointSize = clamp(world * projectionMatrix[1][1] * viewportH * 0.5 / -mv.z, 1.0, 160.0);
      vAlpha = opacity * sin(3.14159 * life) * (0.55 + 0.45 * (1.0 - inward / edgeW));
    }`,
  fragmentShader: /* glsl */ `
    varying vec3 vColor;
    varying float vAlpha;
    void main() {
      vec2 c = gl_PointCoord * 2.0 - 1.0;
      float r2 = dot(c, c);
      if (r2 > 1.0) discard;
      gl_FragColor = vec4(vColor, vAlpha * exp(-r2 * 4.5)); // isotropic Gaussian footprint
    }`,
  transparent: true,
  depthWrite: false,
  depthTest: false, // an overlay around the frame: never hidden by the (partly faded) video surface
});
const splats = new THREE.Points(splatGeo, splatMat);
splats.frustumCulled = false;
splats.renderOrder = 2;
splats.visible = false;
stage.add(splats);

// ------------------------------------------------------------------ 360° environment
const envLoader = new THREE.TextureLoader();
const envTextures = new Map();
// The panoramas are registered to the clip at the default size (tools/vr/align_env.py, ENV_FOV wide,
// straight ahead). When the image is resized, the front of the panorama is zoomed by the same perspective
// factor so it keeps continuing the frame exactly; the correction eases out by ~85° (the back is untouched).
const ENV_FOV = 68;
const envMat = new THREE.ShaderMaterial({
  uniforms: { map: { value: null }, zoom: { value: 1 }, tint: { value: 0.79 } },
  vertexShader: /* glsl */ `varying vec3 vDir; void main(){ vDir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: /* glsl */ `
    uniform sampler2D map; uniform float zoom, tint; varying vec3 vDir;
    void main() {
      vec3 d = normalize(vDir);            // stage space: x right, y up, -z ahead
      vec3 f = vec3(d.x, d.y, -d.z);       // z forward
      if (f.z > 0.02 && zoom != 1.0) {
        float ang = degrees(acos(clamp(f.z, -1.0, 1.0)));
        float t = clamp((ang - 50.0) / 35.0, 0.0, 1.0);
        float w = 1.0 - t * t * (3.0 - 2.0 * t);
        vec3 g = normalize(vec3(f.xy / f.z * zoom, 1.0));
        f = normalize(mix(f, g, w));
      }
      float lon = atan(f.x, f.z);
      float lat = asin(clamp(f.y, -1.0, 1.0));
      vec2 uv = vec2(lon / 6.2831853 + 0.5, 0.5 + lat / 3.1415927);
      gl_FragColor = vec4(textureLod(map, uv, 0.0).rgb * tint, 1.0);
      #include <colorspace_fragment>
    }`,
  side: THREE.BackSide,
  depthTest: false,
  depthWrite: false,
});
const envGeo = new THREE.SphereGeometry(1, 96, 48);
const envSphere = new THREE.Mesh(envGeo, envMat);
envSphere.renderOrder = -10;
envSphere.frustumCulled = false;
envSphere.visible = false;
stage.add(envSphere);
function envUrl(clip = clipInfo()) {
  return clip && clip.env ? (clip.env.startsWith('/') ? ASSETS + clip.env : clip.env) : null;
}
// ---- "infinite edges": the frame's border colours extended over the whole surroundings
const AMB_W = 48;
const AMB_H = 27;
const ambRT = new THREE.WebGLRenderTarget(AMB_W, AMB_H, {
  minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false,
});
ambRT.texture.wrapS = ambRT.texture.wrapT = THREE.ClampToEdgeWrapping;
const ambScene = new THREE.Scene();
const ambCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const ambDownMat = new THREE.ShaderMaterial({
  uniforms: { map: { value: videoTex }, rect: { value: new THREE.Vector4(0, 0.5, 1, 0.5) } },
  vertexShader: /* glsl */ `varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`,
  fragmentShader: /* glsl */ `
    uniform sampler2D map; uniform vec4 rect; varying vec2 vUv;
    void main() {
      vec3 acc = vec3(0.0);
      for (int j = -2; j <= 2; j++)
        for (int i = -2; i <= 2; i++) {
          vec2 uv = clamp(vUv + vec2(float(i) / ${AMB_W}.0, float(j) / ${AMB_H}.0) * 0.45, 0.002, 0.998);
          acc += texture2D(map, rect.xy + uv * rect.zw).rgb;
        }
      gl_FragColor = vec4(acc / 25.0, 1.0);
    }`,
  depthTest: false,
  depthWrite: false,
});
ambScene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), ambDownMat));
const ambUniforms = { amb: { value: ambRT.texture }, halfH: { value: 0.6 }, halfV: { value: 0.35 }, brightness: { value: 0.9 } };
const ambSphere = new THREE.Mesh(
  new THREE.SphereGeometry(1, 64, 32),
  new THREE.ShaderMaterial({
    uniforms: ambUniforms,
    vertexShader: /* glsl */ `varying vec3 vDir; void main(){ vDir = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D amb; uniform float halfH, halfV, brightness; varying vec3 vDir;
      vec3 S(vec2 uv) { return texture2D(amb, clamp(uv, 0.0, 1.0)).rgb; }
      void main() {
        vec3 d = normalize(vDir);
        float th = atan(d.x, -d.z);                 // azimuth, 0 = straight at the frame
        float ph = asin(clamp(d.y, -1.0, 1.0));     // elevation
        vec2 uv = vec2(0.5 + 0.5 * th / halfH, 0.5 + 0.5 * ph / halfV);
        vec3 c = S(uv);                             // clamp-to-edge: the nearest border colour
        float vv = clamp(uv.y, 0.0, 1.0);
        c = mix(c, 0.5 * (S(vec2(0.0, vv)) + S(vec2(1.0, vv))), smoothstep(halfH, 3.14159, abs(th))); // meet behind
        vec3 top = vec3(0.0), bot = vec3(0.0);
        for (int i = 0; i < 8; i++) { float u = (float(i) + 0.5) / 8.0; top += S(vec2(u, 1.0)); bot += S(vec2(u, 0.0)); }
        c = mix(c, top / 8.0, smoothstep(halfV, 1.5708, ph));   // no pinch at the zenith / nadir
        c = mix(c, bot / 8.0, smoothstep(halfV, 1.5708, -ph));
        float away = length(vec2(max(abs(th) - halfH, 0.0), max(abs(ph) - halfV, 0.0)));
        gl_FragColor = vec4(c * brightness * mix(1.0, 0.6, smoothstep(0.0, 1.6, away)), 1.0);
      }`,
    side: THREE.BackSide,
    depthTest: false,
    depthWrite: false,
  }),
);
ambSphere.renderOrder = -10;
ambSphere.frustumCulled = false;
ambSphere.visible = false;
stage.add(ambSphere);
function renderAmbient() {
  if (!ambSphere.visible || video.readyState < 2) return;
  const xrEnabled = renderer.xr.enabled;
  const prev = renderer.getRenderTarget();
  renderer.xr.enabled = false; // plain 2D pass into the tiny target (same pattern as three's Reflector)
  renderer.setRenderTarget(ambRT);
  renderer.render(ambScene, ambCam);
  renderer.setRenderTarget(prev);
  renderer.xr.enabled = xrEnabled;
}

function updateEnv() {
  const url = envUrl();
  if (params.backdrop === 'env' && !url) params.backdrop = 'void';
  const on = params.backdrop === 'env';
  envSphere.visible = on;
  ambSphere.visible = params.backdrop === 'extend';
  floor.visible = params.backdrop === 'void';
  if (!on) return;
  let tex = envTextures.get(url);
  if (!tex) {
    tex = envLoader.load(url);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;
    envTextures.set(url, tex);
  }
  envMat.uniforms.map.value = tex;
  envMat.uniforms.zoom.value = Math.tan(THREE.MathUtils.degToRad(ENV_FOV) / 2) / Math.tan(THREE.MathUtils.degToRad(params.fov) / 2);
}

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
  placePanel();
  // edge treatment + splats
  edgeUniforms.edgeMode.value = EDGE_MODES.indexOf(params.edge);
  edgeUniforms.edgeW.value = params.edge === 'splat' ? 0.24 : 0.3;
  edgeUniforms.vAspect.value = params.aspect;
  const ck = params.edge === 'splat' ? 0.8 : 1;
  edgeUniforms.edgeWs.value.set(params.crop.l * ck, params.crop.r * ck, params.crop.b * ck, params.crop.t * ck);
  const gp = stereoGainPop();
  stereoUniforms.gain.value = gp.gain;
  stereoUniforms.pop.value = gp.pop;
  const sbsSrc = /_sbsd?\.mp4$/.test(video.dataset.src || '');
  const sbsdSrc = (video.dataset.src || '').endsWith('_sbsd.mp4');
  splats.visible = params.edge === 'splat';
  splatUniforms.opacity.value = 1;
  splatUniforms.useDepth.value = params.mode === 'depth' ? 1 : 0;
  splatUniforms.colorRect.value.set(...(sbsdSrc ? [0, 1 / 3, 0.5, 2 / 3] : sbsSrc ? [0, 0, 0.5, 1] : [0, 0.5, 1, 0.5]));
  ambDownMat.uniforms.rect.value.copy(splatUniforms.colorRect.value);
  ambUniforms.halfH.value = Math.atan(tanX);
  ambUniforms.halfV.value = Math.atan(tanY);
  // backdrop at a bit beyond the clip's far depth (it is drawn behind everything regardless)
  const R = Math.max(params.far * 1.15, D * 1.6) * (params.mode === 'depth' ? params.distance : 1);
  envSphere.scale.setScalar(R);
  ambSphere.scale.setScalar(R);
  updateEnv();
}

// ------------------------------------------------------------------ media loading
function clipInfo() {
  return manifest.clips.find((c) => c.id === params.clip);
}
function hasSbs(clip = clipInfo(), model = params.model) {
  return clip.sbs.includes(model);
}
function hasSbsd(clip = clipInfo(), model = params.model) {
  return (clip.sbsd || []).includes(model);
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
  return `${MEDIA}/${params.clip}/${params.model}_${sbs ? (hasSbsd() ? 'sbsd' : 'sbs') : 'rgbd'}.mp4`;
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
      const sbsd = src.endsWith('_sbsd.mp4');
      const sbs = sbsd || src.endsWith('_sbs.mp4');
      const eyeH = sbsd ? (video.videoHeight * 2) / 3 : sbs ? video.videoHeight : video.videoHeight / 2;
      params.aspect = (sbs ? video.videoWidth / 2 : video.videoWidth) / eyeH;
      const colorY = sbsd ? 1 / 3 : 0;
      const colorH = sbsd ? 2 / 3 : 1;
      sbsLeft.material.uniforms.rect.value.set(0, colorY, 0.5, colorH);
      sbsRight.material.uniforms.rect.value.set(0.5, colorY, 0.5, colorH);
      stereoUniforms.useDisp.value = sbsd ? 1 : 0;
      sbsStats = sbsd ? (clipInfo().sbsdStats || {})[params.model] || null : null;
      stereoUniforms.dmaxU.value = SBS_DMAX_PX / (video.videoWidth / 2);
      flatScreen.material.uniforms.rect.value.set(...(sbs ? [0, colorY, 0.5, colorH] : [0, 0.5, 1, 0.5]));
      depthUniforms.texel.value.set(1 / video.videoWidth, 1 / video.videoHeight);
      layout();
      syncDom();
      if (keepTime && t > 0 && t < video.duration) video.currentTime = t;
      if (wasPlaying) video.play().catch(() => {});
    },
    { once: true },
  );
}

// ------------------------------------------------------------------ in-VR panel
const PANEL_W = 640;
const PANEL_H = 1690;
const PANEL_WIDTH_M = 0.42; // ~0.66 mm per canvas px: 104 px buttons are ~6.8 cm tall
const panelCanvas = document.createElement('canvas');
panelCanvas.width = PANEL_W;
panelCanvas.height = PANEL_H;
const pctx = panelCanvas.getContext('2d');
const panelTex = new THREE.CanvasTexture(panelCanvas);
panelTex.colorSpace = THREE.SRGBColorSpace;
panelTex.anisotropy = 8;
const panel = new THREE.Mesh(
  new THREE.PlaneGeometry(PANEL_WIDTH_M, (PANEL_WIDTH_M * PANEL_H) / PANEL_W),
  new THREE.MeshBasicMaterial({ map: panelTex, transparent: true }),
);
panel.renderOrder = 10;
panel.visible = false;
stage.add(panel);
// to the right of the image, vertically centred at eye level, turned to face the viewer
function placePanel() {
  const a = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(params.fov / 2 + 10, 35, 55));
  const d = 1.3;
  panel.position.set(Math.sin(a) * d, 0, -Math.cos(a) * d);
  panel.rotation.set(0, -a, 0);
}

let buttons = [];
let hoverId = null;
let pressId = null; // button under an active press (pinch / trigger held)
const tapFlash = { id: null, until: 0 }; // keeps a brief highlight after a quick tap
function fitText(g, text, maxW, size, weight = 600) {
  let px = size;
  g.font = `${weight} ${px}px system-ui, sans-serif`;
  while (px > 18 && g.measureText(text).width > maxW) {
    px -= 2;
    g.font = `${weight} ${px}px system-ui, sans-serif`;
  }
  if (g.measureText(text).width <= maxW) return text;
  let t = text;
  while (t.length > 1 && g.measureText(t + '…').width > maxW) t = t.slice(0, -1);
  return t + '…';
}
function drawPanel() {
  const g = pctx;
  g.clearRect(0, 0, PANEL_W, PANEL_H);
  g.fillStyle = 'rgba(12,14,13,0.88)';
  roundRect(g, 4, 4, PANEL_W - 8, PANEL_H - 8, 48);
  g.fill();
  g.strokeStyle = 'rgba(236,230,214,0.18)';
  g.lineWidth = 3;
  g.stroke();
  const clip = clipInfo();
  const model = manifest.models[params.model];

  const X = 32;
  const W = PANEL_W - 2 * X;
  const H = 104;
  const GAP = 12;
  let y = 40;
  buttons = [];
  const btn = (id, label, x, w, on = false, disabled = false) => buttons.push({ id, label, x, y, w, h: H, on, disabled });
  const cols = (n) => (W - GAP * (n - 1)) / n;
  const colX = (i, n) => X + i * (cols(n) + GAP);
  const nextRow = () => (y += H + GAP);
  const section = (label) => {
    g.fillStyle = '#9a958a';
    g.font = '600 26px system-ui, sans-serif';
    g.fillText(label, X + 6, y + 26);
    y += 40;
  };

  g.fillStyle = '#d9b26a';
  g.font = '600 28px system-ui, sans-serif';
  g.fillText('DIFFERENT TRAINS', X + 6, y + 30);
  y += 58;

  btn('play', video.paused ? '▶  Play' : '❚❚  Pause', X, W - 140 - GAP);
  btn('restart', '⟲', X + W - 140, 140);
  nextRow();

  section('CLIP');
  btn('clip-', '◀', X, 96);
  btn('clip', clip.title, X + 96 + GAP, W - 2 * (96 + GAP));
  btn('clip+', '▶', X + W - 96, 96);
  nextRow();

  section('DEPTH MODEL');
  btn('model-', '◀', X, 96);
  btn('model', model.label, X + 96 + GAP, W - 2 * (96 + GAP));
  btn('model+', '▶', X + W - 96, 96);
  nextRow();

  const sbsMode = params.mode === 'sbs';
  const depthLabel = sbsMode ? `VIEW  ·  depth ${params.sbsGain.toFixed(1)} (×${stereoGainPop().gain.toFixed(1)})  ·  pop ${params.pop >= 0 ? '+' : ''}${(params.pop * 100).toFixed(1)}%`
    : params.mode === 'depth' ? `VIEW  ·  depth ${params.strength.toFixed(1)}` : 'VIEW';
  section(depthLabel);
  btn('mode-depth', 'Depth 6DoF', colX(0, 3), cols(3), params.mode === 'depth', !hasRgbd());
  btn('mode-sbs', 'Stereo', colX(1, 3), cols(3), params.mode === 'sbs', !hasSbs());
  btn('mode-flat', 'Flat', colX(2, 3), cols(3), params.mode === 'flat');
  nextRow();
  btn('depth-', 'Depth −', colX(0, 2), cols(2), false, params.mode === 'flat');
  btn('depth+', 'Depth +', colX(1, 2), cols(2), false, params.mode === 'flat');
  nextRow();
  btn('pop-', 'Pop −', colX(0, 4), cols(4), false, !sbsMode);
  btn('pop+', 'Pop +', colX(1, 4), cols(4), false, !sbsMode);
  btn('dist-', 'Farther', colX(2, 4), cols(4));
  btn('dist+', 'Closer', colX(3, 4), cols(4));
  nextRow();

  section('EDGES');
  btn('edge-hard', 'Hard', colX(0, 3), cols(3), params.edge === 'hard');
  btn('edge-soft', 'Soft', colX(1, 3), cols(3), params.edge === 'soft');
  btn('edge-splat', 'Splat', colX(2, 3), cols(3), params.edge === 'splat');
  nextRow();

  const c = params.crop;
  const noCrop = params.edge === 'hard';
  section(`EDGE CROP  ·  T ${c.t.toFixed(2)}  B ${c.b.toFixed(2)}  L ${c.l.toFixed(2)}  R ${c.r.toFixed(2)}`);
  btn('crop-t-', 'Top −', colX(0, 4), cols(4), false, noCrop);
  btn('crop-t+', 'Top +', colX(1, 4), cols(4), false, noCrop);
  btn('crop-b-', 'Bot −', colX(2, 4), cols(4), false, noCrop);
  btn('crop-b+', 'Bot +', colX(3, 4), cols(4), false, noCrop);
  nextRow();
  btn('crop-l-', 'Left −', colX(0, 4), cols(4), false, noCrop);
  btn('crop-l+', 'Left +', colX(1, 4), cols(4), false, noCrop);
  btn('crop-r-', 'Right −', colX(2, 4), cols(4), false, noCrop);
  btn('crop-r+', 'Right +', colX(3, 4), cols(4), false, noCrop);
  nextRow();

  section('BACKDROP');
  btn('bg-void', 'Void', colX(0, 3), cols(3), params.backdrop === 'void');
  btn('bg-extend', 'Extend', colX(1, 3), cols(3), params.backdrop === 'extend');
  btn('bg-env', '360°', colX(2, 3), cols(3), params.backdrop === 'env', !envUrl());
  nextRow();

  y += 10;
  if (IS_VISIONOS) {
    btn('recenter', 'Recenter', colX(0, 3), cols(3));
    btn('pointer', params.pointer === 'head' ? 'Head ptr' : 'Look+tap', colX(1, 3), cols(3), params.pointer === 'head');
    btn('exit', '✕ Exit', colX(2, 3), cols(3));
  } else {
    btn('recenter', 'Recenter', colX(0, 2), cols(2));
    btn('exit', '✕ Exit', colX(1, 2), cols(2));
  }

  for (const b of buttons) {
    g.globalAlpha = b.disabled ? 0.3 : 1;
    const pressed = !b.disabled && (pressId === b.id || tapFlash.id === b.id);
    const hovered = !b.disabled && hoverId === b.id;
    g.fillStyle = pressed
      ? 'rgba(255,236,190,0.95)'
      : b.on
        ? 'rgba(217,178,106,0.92)'
        : hovered
          ? 'rgba(236,230,214,0.30)'
          : 'rgba(236,230,214,0.09)';
    roundRect(g, b.x, b.y, b.w, b.h, 26);
    g.fill();
    if (hovered || pressed) {
      g.strokeStyle = pressed ? '#ffffff' : 'rgba(217,178,106,0.95)';
      g.lineWidth = 6;
      roundRect(g, b.x + 3, b.y + 3, b.w - 6, b.h - 6, 23);
      g.stroke();
    }
    g.fillStyle = b.on || pressed ? '#17130b' : '#ece6d6';
    const text = fitText(g, b.label, b.w - 24, b.label.length <= 2 ? 52 : 38);
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(text, b.x + b.w / 2, b.y + b.h / 2 + 2);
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
    case 'depth-':
      if (params.mode === 'sbs') params.sbsGain = Math.max(0.25, +(params.sbsGain - 0.1).toFixed(2));
      else params.strength = Math.max(0, +(params.strength - 0.2).toFixed(2));
      break;
    case 'depth+':
      if (params.mode === 'sbs') params.sbsGain = Math.min(2.5, +(params.sbsGain + 0.1).toFixed(2));
      else params.strength = Math.min(2, +(params.strength + 0.2).toFixed(2));
      break;
    case 'pop-': params.pop = Math.max(-0.03, +(params.pop - 0.004).toFixed(3)); break;
    case 'pop+': params.pop = Math.min(0.03, +(params.pop + 0.004).toFixed(3)); break;
    case 'crop-t-': case 'crop-t+': case 'crop-b-': case 'crop-b+':
    case 'crop-l-': case 'crop-l+': case 'crop-r-': case 'crop-r+': {
      const side = id[5];
      const v = params.crop[side] + (id.endsWith('+') ? 0.04 : -0.04);
      params.crop[side] = +Math.min(0.5, Math.max(0, v)).toFixed(2);
      break;
    }
    case 'dist-': params.distance = Math.min(2.5, +(params.distance + 0.15).toFixed(2)); break;
    case 'dist+': params.distance = Math.max(0.5, +(params.distance - 0.15).toFixed(2)); break;
    case 'recenter': recenterPending = true; break;
    case 'exit': renderer.xr.getSession()?.end(); break;
    case 'pointer': params.pointer = params.pointer === 'head' ? 'eyes' : 'head'; vlog('pointer-mode', { mode: params.pointer }); break;
    case 'edge-hard': case 'edge-soft': case 'edge-splat': params.edge = id.slice(5); break;
    case 'bg-void': case 'bg-extend': case 'bg-env': params.backdrop = id.slice(3); break;
  }
  layout();
  syncDom();
}

// ------------------------------------------------------------------ XR controllers / hands / transient pointers
// Input model
//   Quest controllers / hands ('tracked-pointer'): a short ray plus a cursor on the panel; click on trigger/pinch.
//   Vision Pro ('transient-pointer', look + pinch): no rays. Works like a mouse pointer: pinch to show the
//   cursor where you look, move the pinched hand to nudge it, release to click under the cursor.
//   visionOS only reveals gaze at pinch time (privacy), so the cursor can't hover before you pinch.
// visionOS Safari reports a Mac UA with touch points (iPadOS does too, but it has no immersive-vr).
const IS_VISIONOS = /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1;

// --- remote input log (dev server only): POSTs to /__vrlog -> .work/vrlog.jsonl on the PC
const vlogQueue = [];
function vlog(type, data = {}) {
  if (import.meta.env.MODE === 'site') return; // the public site has no log endpoint
  vlogQueue.push({ t: Math.round(performance.now()), type, ...data });
}
if (import.meta.env.MODE !== 'site') setInterval(() => {
  if (!vlogQueue.length) return;
  const batch = vlogQueue.splice(0, vlogQueue.length);
  fetch('/__vrlog', { method: 'POST', body: JSON.stringify(batch), keepalive: true }).catch(() => {});
}, 1000);
const srcInfo = (src) => src && {
  mode: src.targetRayMode, hand: src.handedness, profiles: src.profiles, isHand: !!src.hand, gamepad: !!src.gamepad,
};
vlog('boot', { ua: navigator.userAgent, touch: navigator.maxTouchPoints, visionos: IS_VISIONOS, pointerLock: 'pointerLockElement' in document });
addEventListener('error', (e) => vlog('error', { msg: String(e.message), at: `${e.filename}:${e.lineno}` }));
addEventListener('unhandledrejection', (e) => vlog('rejection', { msg: String(e.reason) }));
{
  // throttle noisy DOM events: first 5 of each kind in full, then a per-second count
  const counts = {};
  const seen = {};
  const domLog = (e) => {
    const k = e.type;
    seen[k] = (seen[k] || 0) + 1;
    if (seen[k] <= 5) {
      vlog('dom', { ev: k, xr: renderer.xr.isPresenting, ptype: e.pointerType, btn: e.button, mx: e.movementX, my: e.movementY,
        cx: e.clientX, cy: e.clientY, dx: e.deltaX, dy: e.deltaY, key: e.key, target: e.target?.id || e.target?.tagName });
    } else counts[k] = (counts[k] || 0) + 1;
  };
  for (const ev of ['pointermove', 'pointerdown', 'pointerup', 'pointercancel', 'pointerrawupdate', 'mousemove', 'mousedown',
    'mouseup', 'click', 'wheel', 'keydown', 'touchstart', 'gesturestart']) {
    addEventListener(ev, domLog, { capture: true, passive: true });
  }
  setInterval(() => {
    if (Object.keys(counts).length) vlog('dom-counts', { ...counts, xr: renderer.xr.isPresenting });
    for (const k in counts) delete counts[k];
  }, 1000);
}
const raycaster = new THREE.Raycaster();
const tmpMat = new THREE.Matrix4();
const panelQuat = new THREE.Quaternion();
const panelNormal = new THREE.Vector3();

function makeCursor() {
  const g = new THREE.Group();
  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.0085, 0.012, 32),
    new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.95, depthTest: false }),
  );
  const dot = new THREE.Mesh(
    new THREE.CircleGeometry(0.0045, 24),
    new THREE.MeshBasicMaterial({ color: 0xd9b26a, transparent: true, opacity: 0.95, depthTest: false }),
  );
  ring.renderOrder = dot.renderOrder = 999; // always on top of the panel
  g.add(ring, dot);
  g.visible = false;
  g.userData = { ring, dot };
  scene.add(g);
  return g;
}

const headCursor = makeCursor();
const headOrigin = new THREE.Vector3();
const headDir = new THREE.Vector3();
const headQ = new THREE.Quaternion();
const headSmooth = new THREE.Vector3();
let headHit = null;
function headRayHit() {
  const cam = renderer.xr.getCamera();
  cam.getWorldPosition(headOrigin);
  cam.getWorldQuaternion(headQ);
  headDir.set(0, 0, -1).applyQuaternion(headQ);
  raycaster.ray.origin.copy(headOrigin);
  raycaster.ray.direction.copy(headDir);
  const hit = panel.visible ? raycaster.intersectObject(panel, false)[0] : null;
  return hit ? { onPanel: true, point: hit.point, button: buttonAt(hit.uv) } : null;
}
const useHeadCursor = () => IS_VISIONOS && params.pointer === 'head' && !mouse.active;

// four slots: on visionOS with hands enabled, transient pointers arrive after the two hand sources
const controllers = [0, 1, 2, 3].map((i) => {
  const c = renderer.xr.getController(i);
  const ray = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, -1)]),
    new THREE.LineBasicMaterial({ color: 0xd9b26a, transparent: true, opacity: 0.55 }),
  );
  ray.scale.z = 3;
  ray.visible = false;
  c.add(ray);
  c.userData = { ray, cursor: makeCursor(), source: null, pressed: false, pressedHit: undefined, last: null };
  c.addEventListener('connected', (e) => {
    c.userData.source = e.data;
    vlog('xr-connected', { slot: i, ...srcInfo(e.data) });
    ray.visible = !IS_VISIONOS && e.data.targetRayMode === 'tracked-pointer';
  });
  c.addEventListener('disconnected', () => {
    c.userData.source = null;
    c.userData.pressed = false;
    ray.visible = false;
    c.userData.cursor.visible = false;
  });
  c.addEventListener('selectstart', () => {
    vlog('xr-selectstart', { slot: i, mode: c.userData.source?.targetRayMode });
    c.userData.pressed = true;
    c.userData.pressedHit = undefined; // resolved in the next frame, when the pose is valid
  });
  c.addEventListener('select', () => {
    if (xrMenu?.select(c)) { c.userData.pressed = false; return; } // the simple page's VR menu took it
    if (performance.now() - mouse.lastClick < 350) return; // same click already handled as a DOM mouse click
    const transient = c.userData.source?.targetRayMode === 'transient-pointer';
    // mouse-like: transient pointers click where the cursor is on release; controllers where they pressed
    let last = c.userData.last ?? pointerHit(c);
    if (transient && useHeadCursor()) {
      last = headRayHit();
      c.userData.pressedHit = last;
    }
    const btn = c.userData.pressedHit?.button ?? last?.button; // what you looked at when you pinched
    const onPanel = !!(last?.onPanel || c.userData.pressedHit?.onPanel);
    vlog('xr-select', { slot: i, mode: c.userData.source?.targetRayMode, btn: btn?.id ?? null, onPanel, hadLast: !!c.userData.last });
    if (btn) {
      tapFlash.id = btn.id;
      tapFlash.until = performance.now() + 260;
      act(btn.id);
    }
    else if (!onPanel) { if (SIMPLE) togglePlay(); else panel.visible = !panel.visible; } // select empty space toggles the panel (simple page: play / pause)
    mouse.lastClick = performance.now();
    c.userData.pressed = false;
  });
  c.addEventListener('selectend', () => {
    c.userData.pressed = false;
  });
  scene.add(c);
  return c;
});
// the simple page's VR menu (src/simple/xrmenu.js): approaches 1-4 switch in place, 5-6 open train.html
function applyDemo(q) {
  params.model = q.model;
  params.mode = q.mode;
  params.backdrop = q.backdrop;
  fixMode();
  loadVideo();
  layout();
  syncDom();
}
const xrMenu = SIMPLE ? createXrMenu({
  renderer, scene, rays: false, current: currentDemo()?.id,
  onPick: (d) => { if (d.page === '/vr.html') { applyDemo(d.q); setCurrentDemo(d); } else goToDemo(d, true); },
  onPlay: () => togglePlay(), isPlaying: () => !video.paused,
}) : null;
function pointerHit(c) {
  if (!panel.visible || !c.userData.source) return null;
  tmpMat.identity().extractRotation(c.matrixWorld);
  raycaster.ray.origin.setFromMatrixPosition(c.matrixWorld);
  raycaster.ray.direction.set(0, 0, -1).applyMatrix4(tmpMat);
  const hit = raycaster.intersectObject(panel, false)[0];
  if (!hit) return null;
  return { onPanel: true, point: hit.point, distance: hit.distance, button: buttonAt(hit.uv) };
}
function updatePointers() {
  let newHover = null;
  panel.getWorldQuaternion(panelQuat);
  panelNormal.set(0, 0, 1).applyQuaternion(panelQuat);
  for (const c of controllers) {
    const { source, cursor, ray } = c.userData;
    if (!source) continue;
    const transient = source.targetRayMode === 'transient-pointer';
    const hit = pointerHit(c);
    c.userData.last = hit;
    if (c.userData.pressed && c.userData.pressedHit === undefined) c.userData.pressedHit = hit;
    // transient pointers only exist while pinched; tracked pointers hover continuously
    const show = !!hit && !transient; // transient (look + tap) pointers draw no cursor, like native visionOS
    cursor.visible = show;
    if (show) {
      cursor.position.copy(hit.point).addScaledVector(panelNormal, 0.002);
      cursor.quaternion.copy(panelQuat);
      const s = c.userData.pressed ? 0.8 : 1; // shrink while pressed, like a click
      cursor.scale.setScalar(s);
      if (hit.button) newHover = hit.button.id;
    }
    if (ray.visible) ray.scale.z = hit ? hit.distance : 3;
  }
  newHover = updateMouse() ?? newHover;
  let newPress = null;
  for (const c of controllers) {
    if (!c.userData.source || !c.userData.pressed) continue;
    // visionOS exposes gaze only once a tap starts: highlight what you looked at as soon as it does
    const h = c.userData.pressedHit ?? c.userData.last;
    if (h?.button) newPress = h.button.id;
  }
  if (tapFlash.id && performance.now() > tapFlash.until) {
    tapFlash.id = null;
    drawPanel();
  }
  if (newPress !== pressId) {
    pressId = newPress;
    drawPanel();
  }
  if (useHeadCursor()) {
    headHit = headRayHit();
    headCursor.visible = true;
    const pressed = controllers.some((c) => c.userData.pressed);
    if (headHit) {
      headSmooth.lerp(headHit.point, headSmooth.lengthSq() ? 0.5 : 1); // damp head jitter
      headCursor.position.copy(headSmooth).addScaledVector(panelNormal, 0.002);
      headCursor.quaternion.copy(panelQuat);
      if (headHit.button) newHover = headHit.button.id;
    } else {
      headSmooth.set(0, 0, 0);
      headCursor.position.copy(headOrigin).addScaledVector(headDir, 1.5); // floats ahead when off the panel
      headCursor.lookAt(headOrigin);
    }
    headCursor.scale.setScalar((headHit ? 1 : 1.6) * (pressed ? 0.8 : 1));
  } else headCursor.visible = false;
  if (newHover !== hoverId) {
    hoverId = newHover;
    drawPanel();
  }
}

// ------------------------------------------------------------------ mouse / trackpad in VR (e.g. Magic Mouse on Vision Pro)
// If the headset delivers ordinary pointer events to the page during the immersive session, they drive a
// virtual cursor like a desktop mouse: movement steers a ray from the head (relative to the stage, so it stays
// put when you turn your head), click presses the panel button under it, click on empty space toggles the panel.
const mouse = { active: false, az: 0, el: -0.53, pressed: false, lastMove: 0, lastClick: 0, hit: null, cursor: makeCursor() };
const mouseDir = new THREE.Vector3();
const mouseOrigin = new THREE.Vector3();
const stageQuat = new THREE.Quaternion();
const mouseEuler = new THREE.Euler(0, 0, 0, 'YXZ');
const MOUSE_GAIN = 0.0022; // radians per CSS pixel of movement
let lastClient = null;
function onMouseMove(e) {
  if (!renderer.xr.isPresenting || e.pointerType === 'touch') return;
  let dx = e.movementX || 0;
  let dy = e.movementY || 0;
  if (!dx && !dy && lastClient && Number.isFinite(e.clientX)) {
    dx = e.clientX - lastClient.x; // no movementX (no pointer lock): fall back to client deltas
    dy = e.clientY - lastClient.y;
  }
  if (Number.isFinite(e.clientX)) lastClient = { x: e.clientX, y: e.clientY };
  if (!dx && !dy) return;
  mouse.active = true;
  mouse.lastMove = performance.now();
  mouse.az = THREE.MathUtils.clamp(mouse.az - dx * MOUSE_GAIN, -1.4, 1.4);
  mouse.el = THREE.MathUtils.clamp(mouse.el - dy * MOUSE_GAIN, -1.2, 1.0);
}
function mouseRayHit() {
  renderer.xr.getCamera().getWorldPosition(mouseOrigin);
  stage.getWorldQuaternion(stageQuat);
  mouseEuler.set(mouse.el, mouse.az, 0, 'YXZ');
  mouseDir.set(0, 0, -1).applyEuler(mouseEuler).applyQuaternion(stageQuat);
  raycaster.ray.origin.copy(mouseOrigin);
  raycaster.ray.direction.copy(mouseDir);
  const hit = panel.visible ? raycaster.intersectObject(panel, false)[0] : null;
  return hit ? { onPanel: true, point: hit.point, button: buttonAt(hit.uv) } : null;
}
function updateMouse() {
  const idle = performance.now() - mouse.lastMove > 8000;
  if (!mouse.active || idle) {
    mouse.cursor.visible = false;
    return null;
  }
  mouse.hit = mouseRayHit();
  const cur = mouse.cursor;
  cur.visible = true;
  if (mouse.hit) {
    cur.position.copy(mouse.hit.point).addScaledVector(panelNormal, 0.002);
    cur.quaternion.copy(panelQuat);
  } else {
    // floating cursor 1.2 m out along the ray so it can always be found
    cur.position.copy(mouseOrigin).addScaledVector(mouseDir, 1.2);
    cur.lookAt(mouseOrigin);
  }
  cur.scale.setScalar(mouse.pressed ? 0.8 : 1.15);
  return mouse.hit?.button?.id ?? null;
}
window.addEventListener('pointermove', onMouseMove);
// some browsers only send legacy mouse events
window.addEventListener('mousemove', (e) => { if (!window.PointerEvent) onMouseMove(e); });
window.addEventListener('pointerdown', (e) => {
  if (!renderer.xr.isPresenting || e.pointerType === 'touch' || e.button !== 0) return;
  mouse.pressed = true;
});
window.addEventListener('pointerup', (e) => {
  if (!renderer.xr.isPresenting || e.pointerType === 'touch' || e.button !== 0) return;
  mouse.pressed = false;
  if (!mouse.active) return; // no movement seen yet: let the XR select path handle this click
  if (performance.now() - mouse.lastClick < 350) return; // already handled as an XR select
  mouse.lastClick = performance.now();
  const hit = mouseRayHit();
  if (hit?.button) act(hit.button.id);
  else if (!hit) { if (SIMPLE) togglePlay(); else panel.visible = !panel.visible; }
});

// ------------------------------------------------------------------ recentering
const headPos = new THREE.Vector3();
const headQuat = new THREE.Quaternion();
const euler = new THREE.Euler();
let recenterTries = 0;
// Read the head pose straight from this frame's XRViewerPose. renderer.xr.getCamera() only gets this
// frame's pose inside renderer.render(), so on the first XR frame it still sits at the origin (floor
// level in local-floor), which anchored the whole scene ~1.6 m too low.
function recenter() {
  const frame = renderer.xr.getFrame();
  const ref = renderer.xr.getReferenceSpace();
  const pose = frame && ref ? frame.getViewerPose(ref) : null;
  if (!pose) return false;
  const { position: p, orientation: o } = pose.transform;
  // local-floor: a head below 0.5 m is not a real pose yet (tracking still settling) -- retry next frame
  if (xrSpace === 'local-floor' && p.y < 0.5 && recenterTries++ < 90) return false;
  headPos.set(p.x, p.y, p.z);
  headQuat.set(o.x, o.y, o.z, o.w);
  euler.setFromQuaternion(headQuat, 'YXZ');
  stage.position.copy(headPos);
  stage.rotation.set(0, euler.y, 0);
  floor.position.y = xrSpace === 'local-floor' ? -headPos.y + 0.001 : -1.4;
  vlog('recenter', { x: +p.x.toFixed(3), y: +p.y.toFixed(3), z: +p.z.toFixed(3), yaw: +euler.y.toFixed(3), tries: recenterTries, space: xrSpace });
  recenterTries = 0;
  return true;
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
    if (IS_VISIONOS && canvas.requestPointerLock) {
      try {
        const r = canvas.requestPointerLock();
        if (r && r.catch) r.catch((err) => vlog('pointerlock-error', { msg: String(err) }));
      } catch (err) {
        vlog('pointerlock-error', { msg: String(err) });
      }
    }
    video.muted = false;
    video.dataset.wantPlay = '1';
    video.play().catch(() => {});
    const session = await navigator.xr.requestSession('immersive-vr', {
      // no hand-tracking on visionOS: hand sources there draw rays but never click; look + pinch is the input
      optionalFeatures: IS_VISIONOS ? ['local-floor'] : ['local-floor', 'hand-tracking'],
    });
    // some runtimes don't grant local-floor; 'local' works everywhere (we recenter on the head anyway)
    const space = await session.requestReferenceSpace('local-floor').then(() => 'local-floor', () => 'local');
    renderer.xr.setReferenceSpaceType(space);
    xrSpace = space;
    await renderer.xr.setSession(session);
    vlog('xr-session', { space, features: session.enabledFeatures ? [...session.enabledFeatures] : null, sources: [...session.inputSources].map(srcInfo) });
    session.addEventListener('inputsourceschange', (e) => vlog('xr-sources', { added: e.added.map(srcInfo), removed: e.removed.map(srcInfo) }));
    session.addEventListener('visibilitychange', () => vlog('xr-visibility', { state: session.visibilityState }));
    recenterPending = true;
    panel.visible = !SIMPLE; // the simple page has no panel in VR: select = play / pause
    enterBtn.textContent = 'Exit VR';
    session.addEventListener('end', () => {
      enterBtn.textContent = 'Enter VR';
      stage.position.set(0, 1.6, 0);
      stage.rotation.set(0, 0, 0);
      floor.position.y = -1.6;
      panel.visible = false;
      for (const c of controllers) c.userData.cursor.visible = false;
      mouse.active = false;
      mouse.cursor.visible = false;
      headCursor.visible = false;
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
  $('#sbsgain').value = params.sbsGain;
  const warp = stereoGainPop().gain;
  $('#sbsgain-v').textContent = params.mode === 'sbs' && stereoUniforms.useDisp.value ? `${params.sbsGain.toFixed(2)} (×${warp.toFixed(1)})` : params.sbsGain.toFixed(2);
  $('#pop').value = params.pop;
  $('#pop-v').textContent = `${params.pop >= 0 ? '+' : ''}${(params.pop * 100).toFixed(1)}%`;
  for (const k of ['t', 'b', 'l', 'r']) $(`#crop-${k}`).value = params.crop[k];
  $('#play').textContent = video.paused ? 'Play' : 'Pause';
  $('#edge').value = params.edge;
  $('#backdrop').value = params.backdrop;
  $('#backdrop option[value="env"]').disabled = !envUrl();
  const u = new URL(location.href);
  u.searchParams.set('clip', params.clip);
  u.searchParams.set('model', params.model);
  u.searchParams.set('mode', params.mode);
  u.searchParams.set('edge', params.edge);
  u.searchParams.set('backdrop', params.backdrop);
  u.searchParams.set('sg', params.sbsGain);
  u.searchParams.set('pop', params.pop);
  u.searchParams.set('crop', ['t', 'b', 'l', 'r'].map((k) => params.crop[k]).join(','));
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
$('#sbsgain').addEventListener('input', (e) => { params.sbsGain = +e.target.value; layout(); syncDom(); });
$('#pop').addEventListener('input', (e) => { params.pop = +e.target.value; layout(); syncDom(); });
for (const k of ['t', 'b', 'l', 'r']) {
  $(`#crop-${k}`).addEventListener('input', (e) => { params.crop[k] = +e.target.value; layout(); syncDom(); });
}
$('#edgecut').addEventListener('change', (e) => { params.layered = e.target.checked; layout(); });
$('#wiggle').addEventListener('change', (e) => { params.wiggle = e.target.checked; });
$('#edge').addEventListener('change', (e) => { params.edge = e.target.value; layout(); syncDom(); });
$('#backdrop').addEventListener('change', (e) => { params.backdrop = e.target.value; layout(); syncDom(); });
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
  if (e.key === 'e') act(`edge-${cycle(EDGE_MODES, params.edge, 1)}`);
  if (e.key === 'b') act(`bg-${cycle(BACKDROPS.filter((b) => b !== 'env' || envUrl()), params.backdrop, 1)}`);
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
const drawSize = new THREE.Vector2();
renderer.setAnimationLoop(() => {
  const t = clock.getElapsedTime();
  edgeUniforms.uTime.value = t;
  if (renderer.xr.isPresenting) {
    const eye = renderer.xr.getCamera().cameras[0];
    splatUniforms.viewportH.value = eye && eye.viewport ? eye.viewport.w : 1600;
  } else {
    splatUniforms.viewportH.value = renderer.getDrawingBufferSize(drawSize).y;
  }
  if (renderer.xr.isPresenting) {
    if (recenterPending && recenter()) recenterPending = false; // retried each frame until a valid pose exists
    updatePointers();
    xrMenu?.update();
  } else {
    if (params.wiggle) {
      // gentle sway so the depth reads on a flat monitor
      camera.position.set(Math.sin(t * 0.9) * 0.1, 1.6 + Math.sin(t * 0.45) * 0.03, 0);
      camera.lookAt(controls.target);
    } else {
      controls.update();
    }
  }
  renderAmbient();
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
  if (['head', 'eyes'].includes(q.get('pointer'))) params.pointer = q.get('pointer');
  const clip = manifest.clips.find((c) => c.id === q.get('clip')) || manifest.clips[0];
  params.clip = clip.id;
  params.model = clip.models.includes(q.get('model')) ? q.get('model') : clip.recommended || clip.models[0];
  [params.near, params.far] = clip.depthRange || [1.3, 7];
  depthUniforms.near.value = params.near;
  depthUniforms.far.value = params.far;
  const mode = q.get('mode');
  // default experience: stereo with StereoPilot wide (both eyes generated, 2x baseline), when available
  const DEFAULT_STEREO = 'stereopilot_wide';
  if (!mode && !q.get('model') && clip.models.includes(DEFAULT_STEREO)) {
    params.model = DEFAULT_STEREO;
    params.mode = 'sbs';
  } else if (mode === 'sbs' && hasSbs()) params.mode = 'sbs';
  else if (mode === 'flat') params.mode = 'flat';
  fixMode();
  if (EDGE_MODES.includes(q.get('edge'))) params.edge = q.get('edge');
  if (q.has('sg') && Number.isFinite(+q.get('sg'))) params.sbsGain = Math.min(2.5, Math.max(0.25, +q.get('sg')));
  if (q.has('pop') && Number.isFinite(+q.get('pop'))) params.pop = Math.min(0.03, Math.max(-0.03, +q.get('pop')));
  if (q.has('crop')) {
    const v = q.get('crop').split(',').map(Number);
    ['t', 'b', 'l', 'r'].forEach((k, i) => { if (Number.isFinite(v[i])) params.crop[k] = Math.min(0.5, Math.max(0, v[i])); });
  }
  if (BACKDROPS.includes(q.get('backdrop'))) params.backdrop = q.get('backdrop');
  loadVideo({ keepTime: false });
  layout();
  syncDom();
  initXR();
  const hint = $('#hint');
  hint.innerHTML = isSecureContext
    ? 'Quest 3 / Vision Pro: open this page in the headset browser and press <b>Enter VR</b>. In VR, Quest: point + trigger (or pinch). Vision Pro: look at a button and tap your fingers together. The panel sits to the right of the image; select empty space to show/hide it.'
    : `WebXR needs a secure context. On the headset open <code>https://&lt;this-PC-IP&gt;:3881/vr.html</code> (run <code>npm run dev:vr</code>) and accept the certificate.`;
}
initSimple();
boot();

// test hook (used by tools/vr/check_vr.mjs)
window.__vr = { params, camera, controls, video, scene, renderer, layout, setMode, setModel, setClip, act, syncDom, panelCanvas, panel, drawPanel,
  // test helper: panel crop with one button hovered and one pressed
  debugPanelStates() {
    hoverId = 'mode-sbs';
    pressId = 'dist+';
    drawPanel();
    const c = document.createElement('canvas');
    c.width = PANEL_W;
    c.height = 700;
    c.getContext('2d').drawImage(panelCanvas, 0, 560, PANEL_W, 700, 0, 0, PANEL_W, 700);
    hoverId = pressId = null;
    drawPanel();
    return c.toDataURL('image/png');
  },
  get manifest() { return manifest; } };

document.addEventListener('pointerlockchange', () => vlog('pointerlock', { locked: !!document.pointerLockElement }));
document.addEventListener('pointerlockerror', () => vlog('pointerlock-error', { msg: 'pointerlockerror event' }));
