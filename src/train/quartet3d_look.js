// The look of the 3D quartet: path-traced light, skin, eyes, hair, cloth and varnish for the four characters of
// quartet3d.js, the players' shadow on the coach, dust in the air, and the lens (depth of field, contact shading)
// for the desktop "ultra" tier.
//
// Assets (public/train/quartet3d/look, made by tools/train3d/look_{bake,dump,masks,encode}.py; all side-cars in the
// meshes' own UV0, so the GLBs stay as the animation pipeline exports them; keyed on node names <person>_body /
// _instrument / _bow and on UVs, never on vertex order):
//   look.json                  per player: SH9 of the coach's light at the chest, eyes, files; coach shadow maps
//   <person>_<part>_lm.ktx2    RGB = transfer V (sRGB, / vmax), A = ambient occlusion
//   <person>_m1.ktx2           R skin, G hair, B eye region, A thinness (ears, fingers)
//   <person>_m2.ktx2           R lips, G sheer sleeve, B gloss (shoes, pearls), A brows
//   <person>_hi.ktx2           ultra / high: the 4K base colour of face, hands and hair as packed tiles (look.json lists them)
//   <person>_hands_{lm,m1,m2}  the grafted hands (tools/train3d/hand_graft.py: own material '<person>_hands', own UV space): their
//                              transfer map and masks (m1 R skin, A thin; m2 B nail gloss); no 4K tiles (their own map is sharp)
//   detail.ktx2                RG weave normal, BA pore normal (tiling)
//   coach_shadow_<g>.ktx2      lightmap ratio with / without the players (the coach's second UV set)
//
// Light. Nothing is lit by scene lights. For every texel the path tracer (Cycles, the real coach around the seated
// players, five poses of the performance) gave the diffuse irradiance; divided by what an unoccluded surface with the
// same normal would get from the coach's light field at the player's chest (SH9), that is the transfer V. At run time
//     irradiance / pi = V(uv) * B(n now)        B = the SH9, n = the animated, normal-mapped normal in coach space
// so shadows, contact occlusion, the green bounce of the seats and the place in the coach are path traced, and the
// shading still follows the motion. Specular light is the coach's reflection probe, occluded by the baked AO and V.
//
// Materials (masks): skin (red light travels further: the red channel reads a blurred V and a smoother normal, thin
// parts glow when lit from behind, two specular lobes, pores), eyes (the opening is known in the rest pose, as two
// parabolas on the eyeball: inside it the painted eye gets the ball's own smooth normal, a wet highlight that mirrors the
// windows and the lid's shadow; the upper lid comes down to blink), hair (two shifted Kajiya-Kay lobes
// from the two window walls, shells with alpha-to-coverage strands at the silhouette), cloth (sheen at grazing
// angles, weave, little specular), sheer sleeves, leather, and the instruments' varnish (a clear coat over the wood).
//
// Interface:
//   const look = createQuartetLook({ renderer, base, gradeUniforms, GRADE_GLSL, tier, preset });   // tier: 'ultra' | 'high' | 'quest' | null (auto)
//   await look.load();                               // look.json, masks, and the preset's textures
//   look.applyTo(root, name);                        // a player's loaded GLB scene (before or after it is added)
//   look.patchCoach(world);                          // the coach, once loaded: the players' baked shadow; the handles a preset needs
//   await look.setPreset('warm' | 'noir');           // one look for the whole scene, also in Video mode (see "presets" below):
//                                                    // look.preset, look.presetParams { exposure, film, matte, ... }, look.onPreset(fn)
//   look.addAtmosphere(world);                       // dust motes
//   look.button                                      // in-world Warm | Noir switch for VR (add it to the world; ray-test it on select)
//   look.setProbe(texture, mips);                    // the coach's reflection probe (equirect, as coach.js / quartet3d.js load it)
//   look.update(dt, { world, camera, active });      // per frame (active: the 3D quartet is shown)
//   look.lens                                        // ultra: { prepare(scene, camera), uniforms, GLSL } for the film pass
import * as THREE from 'three';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { EXRLoader } from 'three/addons/loaders/EXRLoader.js';

const TIERS = {
  //        hair shells, skin blur taps, eyes, detail normals, 4K face / hands / hair tiles, lens (depth of field + contact shading), motes, anisotropy
  ultra: { shells: 8, sss: 2, eyes: true, detail: true, hi: true, lens: true, motes: 260, aniso: 16 },
  high: { shells: 4, sss: 2, eyes: true, detail: true, hi: true, lens: false, motes: 160, aniso: 8 },
  quest: { shells: 0, sss: 1, eyes: true, detail: false, hi: false, lens: false, motes: 0, aniso: 2 },
};

export function pickTier(renderer) {
  const q = new URLSearchParams(location.search).get('q');
  if (q && TIERS[q]) return q;
  const ua = navigator.userAgent;
  if (/OculusBrowser|Quest|Pico|Android/i.test(ua)) return 'quest';
  if (/Macintosh|VisionOS|iPhone|iPad/i.test(ua) && navigator.maxTouchPoints > 1) return 'high';   // Vision Pro, iPad
  return 'ultra';
}

export function createQuartetLook({ renderer, base = '/train', gradeUniforms, GRADE_GLSL, addGrade = null, tier = null, preset = 'warm' }) {
  const DIR = `${base}/quartet3d/look`;
  const tierName = tier && TIERS[tier] ? tier : pickTier(renderer);
  const T = TIERS[tierName];
  let meta = null;
  const tex = {};
  const players = {};          // name -> { uniforms, head, eyes, blink }
  const shells = [];
  const coachMaterials = [];

  // trims (look.json "trim" overrides)
  const trim = {
    level: 1.0,        // the baked light on the players against the coach
    spec: 1.0,         // reflection probe on the players
    skinSpec: 1.0, sss: 1.0, thin: 1.0, sheen: 1.0, hairSpec: 1.0, varnish: 1.0, wood: 0.82, eyeGlint: 1.3,
    shadow: 1.0,       // the baked shadow on the coach
  };
  const shared = {
    uLookGain: { value: 4.0 },                         // coach.js EXPOSURE: scene-linear gain on all baked light
    uLookVmax: { value: 2.0 },
    uLookRot: { value: new THREE.Matrix3() },          // world -> coach directions
    uLookWorldInv: { value: new THREE.Matrix4() },
    uLookProbe: { value: null }, uLookProbeMips: { value: 7 },
    uLookDetail: { value: null },
    uLookTrim: { value: new THREE.Vector4(trim.level, trim.spec, trim.sss, trim.thin) },
    uLookTrim2: { value: new THREE.Vector4(trim.sheen, trim.hairSpec, trim.varnish, trim.eyeGlint) },
    uLookPre: { value: new THREE.Vector4(1, 0, 0, 0) },   // preset: light on surfaces turned away from the players' windows (1 = as baked), extra window rim
    uLookDebug: { value: 0 },
    uLookTime: { value: 0 },
  };
  const shadowUniforms = { uLookShadowOn: { value: 0 } };

  // ---------------------------------------------------------------- GLSL
  const COMMON_FRAG = /* glsl */ `
    uniform float uLookGain, uLookVmax, uLookProbeMips, uLookDebug, uLookTime;
    uniform mat3 uLookRot; uniform vec4 uLookTrim, uLookTrim2, uLookPre;
    uniform sampler2D uLookProbe, uLookLm;
    uniform vec3 uLookSH[9];
    varying vec3 vLookPos;
    // irradiance / pi of the coach's light on an unoccluded surface with normal n (coach axes)
    vec3 lookB(vec3 n) {
      return max(uLookSH[0] + uLookSH[1] * n.y + uLookSH[2] * n.z + uLookSH[3] * n.x + uLookSH[4] * n.x * n.y + uLookSH[5] * n.y * n.z
        + uLookSH[6] * (3.0 * n.z * n.z - 1.0) + uLookSH[7] * n.x * n.z + uLookSH[8] * (n.x * n.x - n.y * n.y), vec3(0.003));
    }
    vec3 lookProbe(vec3 rC, float rough) {
      vec2 puv = vec2(atan(rC.z, rC.x) * 0.15915494 + 0.5, asin(clamp(rC.y, -1.0, 1.0)) * 0.31830989 + 0.5);
      return textureLod(uLookProbe, puv, clamp(rough * 1.35, 0.0, 1.0) * uLookProbeMips).rgb * uLookGain;
    }
    float lookLum(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
    // how much of the mirror direction is open: the baked AO, and the baked light itself (a texel in shadow does not see the windows)
    float lookSpecOcc(float ao, float ndv, float rough, vec3 V) {
      float so = clamp(pow(ndv + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
      return so * smoothstep(0.0, 0.45, lookLum(V));
    }
    vec3 lookToCoach(vec3 viewDir) { return normalize(uLookRot * inverseTransformDirection(viewDir, viewMatrix)); }
  `;
  const VERT_PARS = /* glsl */ `
    uniform mat4 uLookWorldInv;
    varying vec3 vLookPos; varying vec3 vLookRest;
  `;

  // ---------------------------------------------------------------- body material
  function bodyMaterial(m, P, hands = false) {
    m.envMapIntensity = 0;
    m.metalness = 0;
    m.metalnessMap = null;                 // Meshy's metal channel is noise on a person
    const u = P.uniforms;
    m.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, shared, gradeUniforms, hands ? u.hands : u.body);
      shader.vertexShader = shader.vertexShader
        .replace('#include <common>', `#include <common>\n${VERT_PARS}\n uniform vec3 uEyeC[2]; varying vec3 vLookEyeN;`)
        .replace('#include <defaultnormal_vertex>', /* glsl */ `#include <defaultnormal_vertex>
          {
            vec3 eC = distance(position, uEyeC[0]) < distance(position, uEyeC[1]) ? uEyeC[0] : uEyeC[1];
            vec3 eN = normalize(position - eC);
            #ifdef USE_SKINNING
              eN = (skinMatrix * vec4(eN, 0.0)).xyz;
            #endif
            vLookEyeN = normalize(normalMatrix * eN);
          }`)
        .replace('#include <project_vertex>', /* glsl */ `#include <project_vertex>
          vLookPos = (uLookWorldInv * (modelMatrix * vec4(transformed, 1.0))).xyz;
          vLookRest = position;`);
      let f = shader.fragmentShader;
      f = f.replace('#include <common>', /* glsl */ `#include <common>
        ${COMMON_FRAG}
        uniform sampler2D uLookM1, uLookM2, uLookDetail, uLookHi, uLookHiInd;
        uniform vec3 uEyeC[2], uEyeG[2], uEyeUp[2], uEyeLo[2], uEyeCol[2]; uniform vec4 uEyeOpen[2]; uniform float uBlink; uniform vec3 uLidCol;
        varying vec3 vLookRest; varying vec3 vLookEyeN;
        vec4 lookM1 = vec4(0.0), lookM2 = vec4(0.0), lookLmS = vec4(0.0);
        vec2 lookLmUv = vec2(0.0);
        float lookEye = 0.0, lookCloth = 0.0, lookAlbL = 0.0;
        float lookHash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
      `);
      // classes, and the eyes drawn on the eyeball in the rest pose
      f = f.replace('#include <map_fragment>', /* glsl */ `#include <map_fragment>
        {
          // the grafted hands share one UV layout (mirrored); their transfer map has a half per hand (look_bake.py), picked by the
          // rest pose's side
          lookLmUv = ${hands ? 'vec2(vMapUv.x * 0.5 + (vLookRest.x > 0.0 ? 0.5 : 0.0), vMapUv.y)' : 'vMapUv'};
          lookM1 = texture2D(uLookM1, vMapUv);
          ${T.detail || T.eyes ? 'lookM2 = texture2D(uLookM2, vMapUv);' : ''}
          lookLmS = texture2D(uLookLm, lookLmUv);
          ${P.hi && !hands ? /* glsl */ `
          {
            // 4K base colour where the 2K map is being magnified (a close look at a face or a hand)
            float fw = max(length(dFdx(vMapUv)), length(dFdy(vMapUv))) * ${(P.hi.h.grid * P.hi.h.tile).toFixed(1)};
            vec2 tuv = vMapUv * ${P.hi.h.grid.toFixed(1)};
            vec4 ind = texelFetch(uLookHiInd, ivec2(tuv), 0);
            if (fw < 2.0 && ind.a > 0.5) {
              vec2 a = (floor(ind.xy * 255.0 + 0.5) * ${P.hi.h.slot.toFixed(1)} + ${P.hi.h.gutter.toFixed(1)} + fract(tuv) * ${P.hi.h.tile.toFixed(1)}) / ${P.hi.h.atlas.toFixed(1)};
              float k = ${(P.hi.h.grid * P.hi.h.tile / P.hi.h.atlas).toFixed(4)};
              vec3 hi = textureGrad(uLookHi, a, dFdx(vMapUv) * k, dFdy(vMapUv) * k).rgb;
              diffuseColor.rgb = mix(diffuseColor.rgb, diffuse * hi, 1.0 - smoothstep(1.0, 2.0, fw));
            }
          }` : ''}
          lookAlbL = lookLum(diffuseColor.rgb);
          lookCloth = clamp(1.0 - lookM1.r - lookM1.g - lookM1.b * 2.0 - lookM2.b, 0.0, 1.0);
          diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.94 + 0.012, lookCloth);     // black cloth is not a black hole
          ${T.eyes ? /* glsl */ `
          if (lookM1.b > 0.02) {
            int e = distance(vLookRest, uEyeC[0]) < distance(vLookRest, uEyeC[1]) ? 0 : 1;
            vec3 c = uEyeC[e]; vec4 o = uEyeOpen[e];
            float x = vLookRest.x - o.x, y = vLookRest.y - o.y;
            float yu = (uEyeUp[e].x * x + uEyeUp[e].y) * x + uEyeUp[e].z, yl = (uEyeLo[e].x * x + uEyeLo[e].y) * x + uEyeLo[e].z;
            float lid = mix(yu, yl - 0.0004, uBlink);                         // the upper lid comes down to blink
            float aa = max(fwidth(y), 1e-5) * 1.2;
            float inside = smoothstep(-aa, aa, lid - y) * smoothstep(-aa, aa, y - yl) * smoothstep(o.z * 1.06, o.z * 0.92, abs(x)) * step(c.z - 0.004, vLookRest.z);
            float wasOpen = smoothstep(-aa, aa, yu - y) * smoothstep(-aa, aa, y - yl) * smoothstep(o.z * 1.06, o.z * 0.92, abs(x)) * step(c.z - 0.004, vLookRest.z);
            // the painted eye stays (its iris and gaze are the character's); the lid and lashes shade the top of the ball
            vec3 eyeCol = diffuseColor.rgb * mix(0.6, 1.0, smoothstep(0.0, 0.004, lid - y)) * mix(0.85, 1.0, smoothstep(0.0, 0.0015, y - yl));
            lookEye = inside;
            vec3 lidCol = uLidCol * mix(0.55, 1.0, smoothstep(0.0, 0.0012, abs(lid - y)));          // the lash line
            diffuseColor.rgb = mix(diffuseColor.rgb, mix(lidCol, eyeCol, inside), wasOpen);
            lookM1.r = mix(lookM1.r, 1.0 - inside, wasOpen);                  // a closed lid is skin
          }` : 'lookEye = 0.0;'}
        }`);
      f = f.replace('#include <roughnessmap_fragment>', /* glsl */ `#include <roughnessmap_fragment>
        {
          float r = clamp(roughnessFactor, 0.45, 1.0);
          r = mix(r, max(r, 0.78), lookCloth);
          r = mix(r, 0.46 - 0.07 * lookM2.r + 0.2 * lookM2.a, lookM1.r);      // skin; lips wetter, brows dull
          r = mix(r, 0.62, lookM1.g);
          r = mix(r, 0.28, lookM2.b);                                         // polished leather, pearls
          r = mix(r, 0.6, lookM2.g);
          roughnessFactor = mix(r, 0.11, lookEye);
        }`);
      if (T.detail) {
        f = f.replace('#include <normal_fragment_maps>', /* glsl */ `#include <normal_fragment_maps>
          #ifdef USE_NORMALMAP_TANGENTSPACE
          {
            // weave on cloth, pores on skin: fades out with distance through the mip chain
            vec4 dt = texture2D(uLookDetail, vMapUv * 620.0);
            vec4 dp = texture2D(uLookDetail, vMapUv * ${hands ? '70.0' : '300.0'});              // (pores at the same size on the hands' own UVs)
            vec2 dn = (dt.rg * 2.0 - 1.0) * 0.55 * lookCloth * (1.0 - lookM2.g) + (dp.ba * 2.0 - 1.0) * 0.30 * lookM1.r * (1.0 - lookEye);
            normal = normalize(normal + tbn[0] * dn.x + tbn[1] * dn.y);
          }
          #endif`);
      }
      f = f.replace('#include <lights_physical_fragment>', /* glsl */ `#include <lights_physical_fragment>
        material.specularColor *= mix(1.0, 0.45, lookCloth) * mix(1.0, 0.7, lookM1.r) * mix(1.0, 0.35, lookM1.g);
        material.specularColor = mix(material.specularColor, vec3(0.03), lookEye);`);
      f = f.replace('#include <lights_fragment_maps>', /* glsl */ `#include <lights_fragment_maps>
        {
          float hair = lookM1.g, skin = lookM1.r * (1.0 - lookEye) * (1.0 - hair), thin = lookM1.a;
          vec3 nC = lookToCoach(normal);
          vec3 nG = lookToCoach(normalize(vNormal) * faceDirection);
          vec3 nE = lookToCoach(normalize(vLookEyeN));
          nC = normalize(mix(nC, nE, lookEye));
          vec3 vC = lookToCoach(geometryViewDir);
          float ndv = clamp(dot(nC, vC), 0.0, 1.0);
          vec3 V = lookLmS.rgb * uLookVmax; float ao = lookLmS.a;
          vec3 B = lookB(nC);
          vec3 E = V * B;
          // skin: red light travels a few millimetres under the surface: it reads a blurred transfer map and the
          // smooth normal, green a little of both; where the baked light is dark next to light (terminators,
          // contact shadows) the difference shows as the red bleed of real skin
          ${T.sss >= 2 ? /* glsl */ `
          vec3 Vb = texture2D(uLookLm, lookLmUv, 2.5).rgb * uLookVmax;
          vec3 Vw = texture2D(uLookLm, lookLmUv, 4.0).rgb * uLookVmax;
          vec3 Vs = vec3(mix(Vb.r, Vw.r, 0.5), mix(V.g, Vb.g, 0.6), mix(V.b, Vb.b, 0.2));` : /* glsl */ `
          vec3 Vb = texture2D(uLookLm, lookLmUv, 3.0).rgb * uLookVmax;
          vec3 Vs = vec3(Vb.r, mix(V.g, Vb.g, 0.5), V.b);`}
          vec3 Bg = lookB(nG);
          vec3 Es = Vs * vec3(Bg.r, mix(B.g, Bg.g, 0.5), B.b);
          Es = max(Es, E * 0.9);
          // thin parts (ears, nostrils, fingers) let the light of the other side through, red
          // (the thinness is read two mips down: one stray texel must not glow on its own)
          float thinS = smoothstep(0.3, 1.0, min(thin, texture2D(uLookM1, vMapUv, 2.0).a));
          vec3 back = lookB(-nG) * clamp(lookLum(Vb), 0.25, 1.0) * thinS * skin * (1.0 - hair) * vec3(1.0, 0.28, 0.14) * 0.55 * uLookTrim.w;
          E = mix(E, mix(E, Es, uLookTrim.z) + back, skin);
          // hair is a volume: light gets in between the strands, the back-lit rim glows in the hair's own colour
          E = mix(E, E * 0.85 + lookB(-nG) * lookLum(V) * 0.22 * pow(1.0 - ndv, 2.0), hair);
          // a preset may pull the players towards silhouette: less light on what is turned away from their windows,
          // and a rim where the surface turns edge-on towards them
          E *= mix(uLookPre.x, 1.0, smoothstep(-0.35, 0.45, nG.z));
          E += lookB(vec3(0.0, 0.25, 0.968)) * min(V, vec3(1.5)) * pow(1.0 - ndv, 3.0) * uLookPre.y * smoothstep(-0.6, 0.1, nG.z);
          irradiance += E * uLookGain * uLookTrim.x * PI;
          // cloth: fibres standing off the weave catch the light at grazing angles (and black wool is never a mirror)
          vec3 sheenCol = mix(vec3(0.045), material.diffuseColor * 2.0 + 0.02, 0.5);
          float graze = pow(1.0 - ndv, 3.0);
          reflectedLight.indirectDiffuse += E * uLookGain * uLookTrim.x * sheenCol * graze * 2.4 * uLookTrim2.x * (lookCloth + 0.5 * lookM2.g);
          // a sheer sleeve: more threads along a grazing view
          material.diffuseColor *= mix(1.0, mix(1.0, 0.35, pow(1.0 - ndv, 1.5)), lookM2.g);
          // specular: the coach's reflection probe, occluded; skin has a second, sharper lobe (the oily layer)
          vec3 rC = lookToCoach(reflect(-geometryViewDir, normal));
          rC = normalize(mix(rC, reflect(-vC, nE), lookEye));
          float so = lookSpecOcc(ao, ndv, material.roughness, V);
          vec3 rad = lookProbe(rC, material.roughness);
          rad = mix(rad, 0.8 * rad + 0.2 * lookProbe(rC, material.roughness * 0.55), skin) * mix(1.0, 1.35 * uLookTrim.y, skin);
          rad *= mix(1.0, uLookTrim2.w, lookEye);
          radiance += rad * so * uLookTrim.y * uLookTrim.x;
          // hair: two shifted Kajiya-Kay lobes for each window wall; strands run down from the crown
          if (hair > 0.01) {
            vec3 Tn = normalize(cross(nG, cross(vec3(0.0, 1.0, 0.0), nG)) + 1e-4);      // strands run down from the crown ...
            ${T.detail ? /* glsl */ `
            #ifdef USE_NORMALMAP_TANGENTSPACE
            {
              // ... unless the painted hair says otherwise: strands run across the texture's brightness gradient
              vec2 px = vec2(1.5 / 2048.0, 0.0);
              float gu = lookLum(texture2D(map, vMapUv + px.xy, 1.0).rgb) - lookLum(texture2D(map, vMapUv - px.xy, 1.0).rgb);
              float gv = lookLum(texture2D(map, vMapUv + px.yx, 1.0).rgb) - lookLum(texture2D(map, vMapUv - px.yx, 1.0).rgb);
              float gs = length(vec2(gu, gv)) / max(lookAlbL, 0.02);
              vec3 Tt = lookToCoach(tbn[0] * (-gv) + tbn[1] * gu + normal * 1e-5);
              Tt *= dot(Tt, Tn) < 0.0 ? -1.0 : 1.0;
              Tn = normalize(mix(Tn, Tt, smoothstep(0.08, 0.35, gs) * 0.85));
            }
            #endif` : ''}
            float jit = (lookAlbL - 0.06) * 1.6 + (lookHash(floor(vMapUv * 900.0)) - 0.5) * 0.12;
            vec3 hairSpec = vec3(0.0);
            for (int i = 0; i < 2; i++) {
              vec3 L = i == 0 ? normalize(vec3(0.1, 0.55, 1.0)) : normalize(vec3(0.0, 0.5, -1.0));
              vec3 H = normalize(L + vC);
              vec3 T1 = normalize(Tn + nG * (-0.08 + jit)), T2 = normalize(Tn + nG * (0.14 + jit));
              float d1 = dot(T1, H), d2 = dot(T2, H);
              float s1 = pow(sqrt(max(1.0 - d1 * d1, 0.0)), 90.0), s2 = pow(sqrt(max(1.0 - d2 * d2, 0.0)), 22.0);
              float wrap = smoothstep(-0.35, 0.5, dot(nG, L));
              hairSpec += lookB(L) * wrap * (s1 * 0.12 + s2 * 0.35 * (material.diffuseColor * 3.0 + 0.02));
            }
            reflectedLight.directSpecular += hairSpec * hair * ao * smoothstep(0.0, 0.5, lookLum(V)) * uLookGain * uLookTrim.x * 0.3 * uLookTrim2.y;
          }
          if (uLookDebug > 0.5) {
            vec3 dbg = uLookDebug < 1.5 ? V * 0.5 : uLookDebug < 2.5 ? vec3(ao) : uLookDebug < 3.5 ? lookM1.rgb : uLookDebug < 4.5 ? vec3(lookM1.a, lookM2.rg) : uLookDebug < 5.5 ? E * uLookGain * 2.0 : nC * 0.5 + 0.5;
            reflectedLight.indirectDiffuse = vec3(0.0); radiance = vec3(0.0); irradiance = vec3(0.0);
            reflectedLight.directSpecular = vec3(0.0);
            totalEmissiveRadiance = dbg;
          }
        }`);
      shader.fragmentShader = GRADE_GLSL + f.replace('#include <colorspace_fragment>',
        '#include <colorspace_fragment>\n gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);');
    };
    m.customProgramCacheKey = () => `look:body:${tierName}:${P.hi && !hands ? 1 : 0}:${hands ? 'h' : 'b'}`;
    m.needsUpdate = true;
    return m;
  }

  // ---------------------------------------------------------------- instruments, bows, modelled glasses, endpin
  function propMaterial(m, P, part) {
    m.envMapIntensity = 0;
    const varnished = part === 'instrument' && !!m.map;
    const hasLm = !!m.map;
    if (varnished) m.color.multiplyScalar(trim.wood);
    m.metalness = Math.min(m.metalness, 0.4);
    m.metalnessMap = null;
    const own = { uLookLm: P.lmU[part], uLookSH: P.shU };
    m.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, shared, gradeUniforms, own);
      shader.vertexShader = shader.vertexShader
        .replace('#include <common>', `#include <common>\n${VERT_PARS}`)
        .replace('#include <project_vertex>', /* glsl */ `#include <project_vertex>
          vLookPos = (uLookWorldInv * (modelMatrix * vec4(transformed, 1.0))).xyz;`);
      let f = shader.fragmentShader;
      f = f.replace('#include <common>', `#include <common>\n${COMMON_FRAG}\n vec3 lookCoat = vec3(0.0); float lookCoatF = 0.0;`);
      f = f.replace('#include <roughnessmap_fragment>', /* glsl */ `#include <roughnessmap_fragment>
        roughnessFactor = clamp(roughnessFactor, ${varnished ? '0.42' : '0.3'}, 1.0);`);
      f = f.replace('#include <lights_fragment_maps>', /* glsl */ `#include <lights_fragment_maps>
        {
          vec3 nC = lookToCoach(normal);
          vec3 nG = lookToCoach(normalize(vNormal) * faceDirection);
          vec3 vC = lookToCoach(geometryViewDir);
          float ndv = clamp(dot(nG, vC), 0.0, 1.0);
          ${hasLm ? 'vec4 lm = texture2D(uLookLm, vMapUv); vec3 V = lm.rgb * uLookVmax; float ao = lm.a;' : 'vec3 V = vec3(0.55); float ao = 0.7;'}
          vec3 E = V * lookB(nC);
          E *= mix(uLookPre.x, 1.0, smoothstep(-0.35, 0.45, nG.z));
          E += lookB(vec3(0.0, 0.25, 0.968)) * min(V, vec3(1.5)) * pow(1.0 - ndv, 3.0) * uLookPre.y * smoothstep(-0.6, 0.1, nG.z);
          irradiance += E * uLookGain * uLookTrim.x * PI;
          float so = lookSpecOcc(ao, ndv, material.roughness, V);
          radiance += lookProbe(lookToCoach(reflect(-geometryViewDir, normal)), material.roughness) * so * uLookTrim.y * uLookTrim.x * ${varnished ? '0.5' : '1.0'};
          ${varnished ? /* glsl */ `
          // varnish: a clear, smooth coat over the wood (it follows the body's shape, not the grain's normal map),
          // a little worn: its gloss varies with the wood underneath
          float wear = clamp(lookLum(material.diffuseColor) * 3.0, 0.0, 1.0);
          // its mirror image is always soft: the probe's coarse mips only (a sharp one shows window frames as hard
          // planar shapes on the plates' facets), two of them for a smooth lobe, and bright windows roll off
          float cr = mix(0.34, 0.46, wear);
          vec3 rc = reflect(-vC, normalize(mix(nG, nC, 0.25)));
          vec3 coat = 0.5 * (lookProbe(rc, cr) + lookProbe(rc, cr + 0.18));
          coat /= 1.0 + 0.6 * lookLum(coat);
          lookCoatF = (0.04 + 0.96 * pow(1.0 - ndv, 5.0)) * 0.8 * uLookTrim2.z;
          lookCoat = coat * lookSpecOcc(ao, ndv, cr, V) * lookCoatF * uLookTrim.y * uLookTrim.x;` : ''}
          if (uLookDebug > 0.5) {
            vec3 dbg = uLookDebug < 1.5 ? V * 0.5 : uLookDebug < 2.5 ? vec3(ao) : uLookDebug < 4.5 ? vec3(0.0) : uLookDebug < 5.5 ? E * uLookGain * 2.0 : nC * 0.5 + 0.5;
            radiance = vec3(0.0); irradiance = vec3(0.0); lookCoat = vec3(0.0); lookCoatF = 0.0; totalEmissiveRadiance = dbg;
          }
        }`);
      f = f.replace('#include <opaque_fragment>', 'outgoingLight = outgoingLight * (1.0 - lookCoatF) + lookCoat;\n#include <opaque_fragment>');
      shader.fragmentShader = GRADE_GLSL + f.replace('#include <colorspace_fragment>',
        '#include <colorspace_fragment>\n gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);');
    };
    m.customProgramCacheKey = () => `look:prop:${varnished ? 1 : 0}:${hasLm ? 1 : 0}`;
    m.needsUpdate = true;
    return m;
  }

  // ---------------------------------------------------------------- hair shells (soft silhouette, flyaways)
  const maskRT = new THREE.WebGLRenderTarget(512, 512, { depthBuffer: false });
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ toneMapped: false }));
  const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  function readMask(texture) {
    const prev = renderer.getRenderTarget(), xr = renderer.xr.enabled;
    renderer.xr.enabled = false;
    quad.material.map = texture; quad.material.needsUpdate = true;
    renderer.setRenderTarget(maskRT);
    renderer.render(quad, quadCam);
    const px = new Uint8Array(512 * 512 * 4);
    renderer.readRenderTargetPixels(maskRT, 0, 0, 512, 512, px);
    renderer.setRenderTarget(prev);
    renderer.xr.enabled = xr;
    return px;                 // row 0 = v 0 of the texture as sampled (KTX2: the top row of the image, glTF v = 0)
  }
  function hairShells(body, P) {
    if (!T.shells || !P.m1) return;
    const px = readMask(P.m1);
    const g = body.geometry, uv = g.attributes.uv, idx = g.index;
    const hairAt = (i) => {
      const x = Math.min(511, Math.max(0, Math.floor(uv.getX(i) * 512))), y = Math.min(511, Math.max(0, Math.floor(uv.getY(i) * 512)));
      return px[(y * 512 + x) * 4 + 1] / 255;
    };
    const w = new Float32Array(uv.count);
    for (let i = 0; i < uv.count; i++) w[i] = hairAt(i);
    const out = [];
    for (let i = 0; i < idx.count; i += 3) {
      const a = idx.getX(i), b = idx.getX(i + 1), c = idx.getX(i + 2);
      if (w[a] + w[b] + w[c] > 1.6) out.push(a, b, c);
    }
    if (out.length < 300) return;
    const sg = new THREE.BufferGeometry();
    for (const k of ['position', 'normal', 'uv', 'skinIndex', 'skinWeight']) if (g.attributes[k]) sg.setAttribute(k, g.attributes[k]);
    sg.setAttribute('aHair', new THREE.BufferAttribute(w, 1));
    sg.setIndex(out);
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...shared, ...gradeUniforms, map: { value: body.material.map }, uLookLm: P.lmU.body, uLookSH: P.shU, uShell: { value: 0 } },
      vertexShader: /* glsl */ `
        #include <common>
        #include <skinning_pars_vertex>
        uniform float uShell; uniform mat4 uLookWorldInv; uniform mat3 uLookRot;
        attribute float aHair;
        varying vec2 vUv; varying vec3 vN; varying vec3 vView; varying float vHair;
        void main() {
          vUv = uv; vHair = aHair;
          vec3 objectNormal = normal;
          #include <skinbase_vertex>
          #include <skinnormal_vertex>
          vec3 transformed = position;
          #include <skinning_vertex>
          vec4 wp = modelMatrix * vec4(transformed, 1.0);
          vec3 wn = normalize(mat3(modelMatrix) * objectNormal);
          // strands stand off the head and droop
          wp.xyz += normalize(wn + vec3(0.0, -0.55, 0.0) * uShell) * uShell * 0.0035 * smoothstep(0.5, 1.0, aHair);
          vN = normalize(uLookRot * wn);
          vView = normalize(uLookRot * (cameraPosition - wp.xyz));
          gl_Position = projectionMatrix * viewMatrix * wp;
        }`,
      fragmentShader: GRADE_GLSL + /* glsl */ `
        uniform sampler2D map, uLookLm; uniform vec3 uLookSH[9]; uniform float uShell, uLookGain, uLookVmax; uniform vec4 uLookTrim;
        varying vec2 vUv; varying vec3 vN; varying vec3 vView; varying float vHair;
        float h2(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
        float vn(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f); return mix(mix(h2(i), h2(i + vec2(1.0, 0.0)), f.x), mix(h2(i + vec2(0.0, 1.0)), h2(i + 1.0), f.x), f.y); }
        vec3 lookB(vec3 n) {
          return max(uLookSH[0] + uLookSH[1] * n.y + uLookSH[2] * n.z + uLookSH[3] * n.x + uLookSH[4] * n.x * n.y + uLookSH[5] * n.y * n.z
            + uLookSH[6] * (3.0 * n.z * n.z - 1.0) + uLookSH[7] * n.x * n.z + uLookSH[8] * (n.x * n.x - n.y * n.y), vec3(0.003));
        }
        void main() {
          // strands where the painted hair has its lighter locks, broken up by a finer noise and thinner towards
          // the tips; only where the hair is seen edge-on (the silhouette): there the shells are flyaways and fuzz,
          // elsewhere the hair's own surface is the picture
          // (edge-on triangles ask for a coarse mip, which pulls in the black between the atlas islands: clamp it)
          vec2 gx = dFdx(vUv), gy = dFdy(vUv);
          float gk = min(1.0, 0.0012 / max(max(length(gx), length(gy)), 1e-6));
          vec3 alb = textureGrad(map, vUv, gx * gk, gy * gk).rgb;
          float lock = dot(alb, vec3(0.333)) / max(dot(texture2D(map, vUv, 3.0).rgb, vec3(0.333)), 0.004);
          vec3 n = normalize(vN);
          float rim = 1.0 - abs(dot(n, normalize(vView)));
          float keep = smoothstep(0.9, 1.15, lock) * 0.45 + vn(vUv * 1700.0) * 0.3 + vn(vUv * 4300.0 + 3.1) * 0.25;
          float th = 0.4 + 0.5 * uShell;
          float a = smoothstep(th, th + 0.2, keep) * pow(1.0 - uShell, 1.2) * 0.9 * smoothstep(0.55, 0.9, vHair) * smoothstep(0.35, 0.8, rim);
          a += (fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5) * 0.22 * step(0.02, a);   // dither the coverage steps
          if (a < 0.05) discard;
          vec4 lm = texture2D(uLookLm, vUv);
          // single strands are lit from all round, and the light behind them comes through (the halo of back-lit hair)
          vec3 through = lookB(-normalize(vView)) * (alb * 1.1 + 0.01);
          vec3 E = mix(lm.rgb * uLookVmax, vec3(0.8), 0.7) * mix(lookB(n), lookB(-n), 0.4);   // flyaways stand clear of the head's own shadow
          vec3 col = (alb * E + through * 0.3) * uLookGain * uLookTrim.x;
          gl_FragColor = vec4(col, a);
          #include <colorspace_fragment>
          gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);
        }`,
      alphaToCoverage: true, side: THREE.DoubleSide,
    });
    for (let k = 1; k <= T.shells; k++) {
      const sm = new THREE.SkinnedMesh(sg, mat.clone());
      sm.material.uniforms = { ...mat.uniforms, uShell: { value: k / T.shells } };
      sm.bind(body.skeleton, body.bindMatrix);
      sm.position.copy(body.position); sm.quaternion.copy(body.quaternion); sm.scale.copy(body.scale);
      sm.frustumCulled = false;
      sm.name = `${body.name}_hair${k}`;
      sm.userData.lookShell = true;
      body.parent.add(sm);
      shells.push(sm);
    }
  }

  // ---------------------------------------------------------------- load
  let ktx2 = null;
  const texCache = new Map();
  function getTex(file, { repeat = false, aniso = 4, channel = 0 } = {}) {
    if (!file) return Promise.resolve(null);
    if (!texCache.has(file)) {
      ktx2 ||= new KTX2Loader().setTranscoderPath(`${base}/coach_libs/basis/`).detectSupport(renderer);
      texCache.set(file, ktx2.loadAsync(`${DIR}/${file}`).then((t) => {
        t.wrapS = t.wrapT = repeat ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
        t.anisotropy = Math.min(aniso, T.aniso, renderer.capabilities.getMaxAnisotropy());
        t.channel = channel;
        return t;
      }, () => null));
    }
    return texCache.get(file);
  }
  let loading = null;
  function load() {
    if (loading) return loading;
    loading = (async () => {
      meta = await fetch(`${DIR}/look.json`).then((r) => r.json());
      Object.assign(trim, meta.trim || {});
      shared.uLookGain.value = meta.exposure ?? 4.0;
      shared.uLookVmax.value = meta.vmax ?? 2.0;
      tex.white = new THREE.DataTexture(new Uint8Array([140, 140, 140, 180]), 1, 1);
      tex.white.colorSpace = THREE.SRGBColorSpace; tex.white.needsUpdate = true;
      tex.black = new THREE.DataTexture(new Uint8Array([0, 0, 0, 0]), 1, 1); tex.black.needsUpdate = true;
      tex.noShadow = new THREE.DataTexture(new Uint8Array([204, 204, 204, 255]), 1, 1); tex.noShadow.needsUpdate = true;   // 0.8 x 1.25 = 1
      const jobs = [getTex(meta.detail, { repeat: true, aniso: 16 }).then((t) => { shared.uLookDetail.value = t || tex.black; })];
      const V3 = (a) => new THREE.Vector3(...a);
      for (const [name, info] of Object.entries(meta.players)) {
        const P = players[name] = { name, info, m1: null, m2: null, blink: { next: 1 + Math.random() * 4, t: -1 } };
        // what a preset swaps: the transfer maps of the three parts and the light field
        P.lmU = { body: { value: tex.white }, instrument: { value: tex.white }, bow: { value: tex.white }, hands: { value: tex.white } };
        P.shU = { value: Array.from({ length: 9 }, (_, i) => new THREE.Vector3(i ? 0 : 0.1, i ? 0 : 0.1, i ? 0 : 0.1)) };
        jobs.push(getTex(info.m1).then((t) => { P.m1 = t; }), getTex(T.detail || T.eyes ? info.m2 : null).then((t) => { P.m2 = t; }));
        if (info.hands) jobs.push(getTex(info.hands.m1).then((t) => { P.hm1 = t; }), getTex(info.hands.m2).then((t) => { P.hm2 = t; }));
        if (T.hi && info.hi) {
          // the 4K base colour of face, hands and hair: packed tiles, found through an indirection texture
          const h = info.hi, ind = new Uint8Array(h.grid * h.grid * 4);
          for (const [tx, ty, sx, sy] of h.tiles) ind.set([sx, sy, 0, 255], (ty * h.grid + tx) * 4);
          const it = new THREE.DataTexture(ind, h.grid, h.grid);
          it.minFilter = it.magFilter = THREE.NearestFilter; it.needsUpdate = true;
          jobs.push(getTex(h.file, { aniso: 8 }).then((t) => { if (t) P.hi = { tex: t, ind: it, h }; }));
        }
      }
      await Promise.all(jobs);
      for (const P of Object.values(players)) {
        const eyes = P.info.eyes || [];
        const eye = (i) => eyes[i] || eyes[0] || { centre: [0, 9, 0], iris: [0, 9, 1], iris_colour: [0.2, 0.13, 0.08], open_centre: [0, 9], half_width: 0.012, upper: [0, 0, 0.004], lower: [0, 0, -0.004] };
        P.uniforms = {
          body: {
            uLookSH: P.shU, uLookLm: P.lmU.body, uLookM1: { value: P.m1 || tex.black }, uLookM2: { value: P.m2 || tex.black },
            uEyeC: { value: [0, 1].map((i) => V3(eye(i).centre)) },
            uEyeG: { value: [0, 1].map((i) => V3(eye(i).iris).sub(V3(eye(i).centre)).normalize()) },
            uEyeOpen: { value: [0, 1].map((i) => new THREE.Vector4(eye(i).open_centre[0], eye(i).open_centre[1], eye(i).half_width, 0)) },
            uEyeUp: { value: [0, 1].map((i) => V3(eye(i).upper)) }, uEyeLo: { value: [0, 1].map((i) => V3(eye(i).lower)) },
            uEyeCol: { value: [0, 1].map((i) => V3(eye(i).iris_colour)) },
            uBlink: { value: 0 }, uLidCol: { value: V3(P.info.lid_colour || [0.42, 0.26, 0.2]) },
            uLookHi: { value: P.hi?.tex || tex.black }, uLookHiInd: { value: P.hi?.ind || tex.black },
          },
        };
        // the grafted hands: the body's uniforms with their own transfer map and masks
        P.uniforms.hands = { ...P.uniforms.body, uLookLm: P.lmU.hands, uLookM1: { value: P.hm1 || tex.black }, uLookM2: { value: P.hm2 || tex.black },
          uLookHi: { value: tex.black }, uLookHiInd: { value: tex.black } };
      }
      await setPreset(presetName);
    })();
    return loading;
  }

  // a player's loaded GLB scene: its materials become look materials (quartet3d.js keeps everything else)
  function applyTo(root, name) {
    const P = players[name];
    if (!P) return false;
    const done = new Map();
    const bodies = [];
    root.traverse((o) => {
      if (!o.isMesh || o.userData.lookShell || o.layers.mask !== 1) return;       // not the matte twins of quartet3d.js
      const owner = [o.name, o.parent?.name || ''].find((n) => /_(body|instrument|bow)(_\d+)?$/.test(n)) || o.name;
      const part = /_instrument/.test(owner) ? 'instrument' : /_bow/.test(owner) ? 'bow' : 'body';
      const m = o.material;
      for (const k of ['map', 'normalMap', 'roughnessMap']) if (m[k]) m[k].anisotropy = Math.min(T.aniso, renderer.capabilities.getMaxAnisotropy());
      if (!done.has(m)) {
        const main = part === 'body' && o.isSkinnedMesh && !!m.map;
        const hands = main && /_hands(\.\d+)?$/.test(m.name || '');
        done.set(m, main ? bodyMaterial(m, P, hands) : propMaterial(m, P, part));
        if (main && !hands) bodies.push(o);
      }
    });
    for (const b of bodies) hairShells(b, P);
    P.root = root;
    return true;
  }

  // ---------------------------------------------------------------- the coach: the players' shadow, and what a preset changes
  // coach.js is not edited: its lightmapped materials, the glass and the lamps are found in the loaded scene.
  const coach = { mats: [], glass: null, lamp: null, lampBase: null, probeBase: null, patched: false };
  function patchCoach(world) {
    world.traverse((o) => {
      if (!o.isMesh || !o.material) return;
      const m = o.material;
      const names = [o.name, o.parent?.name || ''].map((n) => n.replace(/_\d+$/, ''));
      if (m.isShaderMaterial && m.uniforms?.uFar && m.uniforms?.uProbe && !coach.glass) {
        coach.glass = m;
        coach.probeBase = { tex: m.uniforms.uProbe.value, gain: m.uniforms.uProbeGain.value };
        // the two window walls get their own brightness (noir: the blinds are down on the viewer's side)
        const line = 'col = pow(max(col, 0.0), vec3(1.25)) * vec3(0.94, 0.98, 1.08) * uGain * 1.05;';
        if (m.fragmentShader.includes(line) && !m.uniforms.uLookWin) {
          m.uniforms.uLookWin = presetUniforms.uLookWin;
          m.fragmentShader = m.fragmentShader.replace('uniform mat4 uWorldInv;', 'uniform mat4 uWorldInv; uniform vec2 uLookWin;')
            .replace(line, `${line}\n        col *= side > 0.0 ? uLookWin.x : uLookWin.y;`);
          m.needsUpdate = true;
        }
        return;
      }
      if (m.isMeshBasicMaterial && names.some((n) => /^Lamps/.test(n)) && !coach.lamp) { coach.lamp = m; coach.lampBase = m.color.clone(); return; }
      if (!m.lightMap || m.userData.lookCoach) return;
      const owner = names.find((n) => /^Coach_/.test(n)) || names[0];
      const rec = { m, owner, baseMap: m.lightMap, baseIntensity: m.lightMapIntensity, shadowU: { value: tex.noShadow } };
      const hook = m.onBeforeCompile, key = m.customProgramCacheKey;
      m.onBeforeCompile = (shader, r) => {
        hook?.call(m, shader, r);
        Object.assign(shader.uniforms, { uLookShadow: rec.shadowU }, shadowUniforms);
        shader.fragmentShader = shader.fragmentShader
          .replace('#include <common>', '#include <common>\nuniform sampler2D uLookShadow; uniform float uLookShadowOn;')
          .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
            irradiance *= mix(1.0, min(texture2D(uLookShadow, vLightMapUv).r * 1.25, 1.15), uLookShadowOn);`);
      };
      m.customProgramCacheKey = () => `${key ? key.call(m) : ''}:lookshadow`;
      m.userData.lookCoach = true;
      m.needsUpdate = true;
      coach.mats.push(rec);
    });
    coach.patched = true;
    applyPreset();
    return coach.mats.length;
  }

  // ---------------------------------------------------------------- presets: one look for the whole scene
  // A preset names the lighting the scene was baked under (look.json presets[name]: the players' transfer maps and light
  // fields, the players' shadow on the coach, and - when the lighting differs from the coach's own - coach lightmaps and
  // a reflection probe), plus everything that is only a number: window and lamp brightness, exposure, the print.
  //   warm  the coach as built: overcast daylight from both window walls, warm faded colour print
  //   noir  back light only (blinds down on the viewer's side, lamps off): players near silhouette with a rim from
  //         their windows, deep blacks, hard black-and-white print with coarse grain, blooming windows
  // main.js applies preset.exposure (x its own exposure), preset.film (bloom, vignette, on top of people.json's),
  // preset.matte (strength of its dynamic matte shadows) and preset.video (trims for the video players: key, light
  // wrap = window rim strength / width / ceiling, how bright the glass counts, contrast); the print's numbers go straight into gradeUniforms (uPrintA, uPrintLift, uPrintLo,
  // uPrintHi, uPrintGrain - see GRADE_GLSL filmLook()).
  const PRESETS = {
    warm: {
      label: 'Warm', exposure: 1, coach: 1, window: [1, 1], probe: 1, lamps: 1, players: 1, spec: 1, matte: 0.3, fill: 1, rim: 0, varnish: 1,
      video: { key: 1, wrap: 1, rimPx: 1, rimMax: 0.35, rimOff: 0.2, window: 1, tone: [1, 1] },
      print: { sat: 0.84, gamma: 1, contrast: 1, gain: 0.905, lift: [0.046, 0.041, 0.032], lo: [1, 1, 1.02], hi: [1.05, 1, 0.915], grain: 1 },
      film: {},                          // (the page's own bloom and vignette: people.json look.film)
    },
    noir: {
      label: 'Noir', exposure: 1.6, coach: 1, window: [1.6, 0.006], probe: 1, lamps: 0, players: 1, spec: 1.0, matte: 0.2, fill: 0.5, rim: 0.7, varnish: 0.3,
      // the video players: less front light, a wider, brighter window rim where the glass is behind them, harder
      video: { key: 0.2, wrap: 2.2, rimPx: 1.8, rimMax: 0.85, rimOff: 0.0, window: 8, tone: [1.15, 1] },
      print: { sat: 0.0, gamma: 1.18, contrast: 1.2, gain: 1.0, lift: [0.016, 0.016, 0.017], lo: [1, 1, 1], hi: [1.015, 1.0, 0.975], grain: 2.2 },
      film: { bloom: 0.14, bloomKnee: 1.4, bloomRange: 8.0, vignette: 0.18 },
    },
  };
  const presetUniforms = { uLookWin: { value: new THREE.Vector2(1, 1) } };
  const presetAssets = {};
  let presetName = PRESETS[preset] ? preset : 'warm';
  let presetNow = PRESETS[presetName];
  const presetOf = (name) => {
    const j = meta?.presets?.[name] || {};
    const p = { ...PRESETS[name], ...(j.params || {}) };
    p.print = { ...PRESETS[name].print, ...(j.params?.print || {}) };
    p.film = { ...PRESETS[name].film, ...(j.params?.film || {}) };
    p.video = { ...PRESETS[name].video, ...(j.params?.video || {}) };
    return p;
  };
  async function loadPreset(name) {
    if (presetAssets[name]) return presetAssets[name];
    const j = meta.presets?.[name] || meta.presets?.warm || { players: {} };
    const A = presetAssets[name] = { players: {}, shadow: {}, lightmaps: {}, probe: null, json: j };
    const jobs = [];
    for (const [pn, info] of Object.entries(j.players || {})) {
      const pa = A.players[pn] = { sh: info.sh, lm: {} };
      for (const [part, d] of Object.entries(info.parts || {})) jobs.push(getTex(d.lm).then((t) => { pa.lm[part] = t; }));
    }
    for (const [mesh, d] of Object.entries(j.coach_shadow || {})) jobs.push(getTex(d.file, { aniso: 2, channel: 1 }).then((t) => { A.shadow[mesh] = t; }));
    for (const [mesh, file] of Object.entries(j.coach?.lightmaps || {})) jobs.push(getTex(file, { aniso: 2, channel: 1 }).then((t) => { A.lightmaps[mesh] = t; }));
    if (j.coach?.probe) {
      jobs.push(new EXRLoader().loadAsync(`${DIR}/${j.coach.probe}`).then((t) => {
        t.mapping = THREE.UVMapping; t.wrapS = THREE.RepeatWrapping; t.wrapT = THREE.ClampToEdgeWrapping;
        t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter; t.needsUpdate = true;
        A.probe = t;
      }, () => null));
    }
    await Promise.all(jobs);
    ktx2?.dispose(); ktx2 = null;
    return A;
  }
  let baseProbe = null;
  function applyPreset() {
    const A = presetAssets[presetName];
    if (!A || !meta) return;
    const p = presetNow = presetOf(presetName);
    // players
    for (const [pn, P] of Object.entries(players)) {
      const pa = A.players[pn];
      if (!pa) continue;
      pa.sh.forEach((c, i) => P.shU.value[i].set(c[0], c[1], c[2]));
      for (const part of ['body', 'instrument', 'bow', 'hands']) P.lmU[part].value = pa.lm[part] || tex.white;
    }
    shared.uLookTrim.value.set(trim.level * p.players, trim.spec * p.spec, trim.sss, trim.thin);
    shared.uLookTrim2.value.set(trim.sheen, trim.hairSpec, trim.varnish * p.varnish, trim.eyeGlint);
    shared.uLookPre.value.set(p.fill, p.rim, 0, 0);
    const probe = A.probe || baseProbe;
    if (probe) { shared.uLookProbe.value = probe; shared.uLookProbeMips.value = Math.log2(probe.image.width) - 2.5; }
    // coach
    presetUniforms.uLookWin.value.set(p.window[0], p.window[1]);
    for (const rec of coach.mats) {
      const lm = A.lightmaps[rec.owner];
      rec.m.lightMap = lm || rec.baseMap;
      rec.m.lightMapIntensity = (lm ? A.json.coach.lmax * Math.PI * shared.uLookGain.value : rec.baseIntensity) * p.coach;
      rec.shadowU.value = A.shadow[rec.owner] || tex.noShadow;
    }
    if (coach.glass) {
      const u = coach.glass.uniforms;
      u.uProbe.value = A.probe || coach.probeBase.tex;         // (the same uniform object feeds every coach material)
      u.uProbeGain.value = coach.probeBase.gain * p.probe;
    }
    if (coach.lamp) coach.lamp.color.copy(coach.lampBase).multiplyScalar(Math.max(p.lamps, 0.02));
    // the print
    const g = gradeUniforms, q = p.print;
    g.uPrintA?.value.set(q.sat, q.gamma, q.contrast, q.gain);
    g.uPrintLift?.value.fromArray(q.lift); g.uPrintLo?.value.fromArray(q.lo); g.uPrintHi?.value.fromArray(q.hi);
    if (g.uPrintGrain) g.uPrintGrain.value = q.grain;
    for (const fn of presetListeners) fn(presetName, p);
  }
  const presetListeners = [];

  // in-world "Warm | Noir" switch for VR (a mesh on the aisle floor next to quartet3d.js's Video | 3D switch; main.js ray-tests it)
  const btnCanvas = document.createElement('canvas');
  btnCanvas.width = 512; btnCanvas.height = 160;
  const btnTex = new THREE.CanvasTexture(btnCanvas);
  btnTex.colorSpace = THREE.SRGBColorSpace;
  const btnMat = new THREE.MeshBasicMaterial({ map: btnTex });
  const button = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.1), addGrade ? addGrade(btnMat) : btnMat);
  button.name = 'look switch';
  button.position.set(0.59, 0.16, 0.34);
  button.rotation.set(-Math.PI * 0.32, Math.PI, 0, 'YXZ');
  button.visible = false;
  function drawButton() {
    const g = btnCanvas.getContext('2d');
    g.fillStyle = '#14130f'; g.fillRect(0, 0, 512, 160);
    g.strokeStyle = '#6f6a58'; g.lineWidth = 6; g.strokeRect(3, 3, 506, 154);
    g.font = '600 44px system-ui, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'center';
    const names = Object.keys(PRESETS);
    names.forEach((n, i) => {
      const x = 140 + i * 232, on = n === presetName;
      if (on) { g.fillStyle = '#d8c79a'; g.fillRect(x - 112, 22, 224, 116); }
      g.fillStyle = on ? '#14130f' : '#a9a48f';
      g.fillText(PRESETS[n].label, x, 82);
    });
    btnTex.needsUpdate = true;
  }
  drawButton();
  presetListeners.push(drawButton);
  async function setPreset(name) {
    if (!PRESETS[name]) name = 'warm';
    presetName = name;
    presetNow = presetOf(name);
    if (!meta) return presetNow;                 // load() applies it
    await loadPreset(name);
    if (presetName === name) applyPreset();
    return presetNow;
  }

  // ---------------------------------------------------------------- dust in the air
  let motes = null;
  function addAtmosphere(world) {
    if (!T.motes || motes) return;
    const n = T.motes;
    const pos = new Float32Array(n * 3), seed = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      pos[i * 3] = -1.2 + Math.random() * 4.4; pos[i * 3 + 1] = 0.5 + Math.random() * 1.6; pos[i * 3 + 2] = -1.3 + Math.random() * 2.6;
      seed[i] = Math.random();
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('aSeed', new THREE.BufferAttribute(seed, 1));
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...shared, ...gradeUniforms, uScale: { value: 1 } },
      vertexShader: /* glsl */ `
        uniform float uLookTime, uScale; attribute float aSeed; varying float vA;
        void main() {
          vec3 p = position;
          float t = uLookTime * (0.02 + 0.03 * aSeed) + aSeed * 40.0;
          p += vec3(sin(t * 1.3 + aSeed * 9.0), sin(t * 0.7) * 0.6 - fract(t * 0.05) * 0.2, cos(t * 1.1 + aSeed * 5.0)) * 0.12;
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          float d = -mv.z;
          gl_PointSize = clamp(uScale * (0.0016 + 0.0022 * aSeed) / d, 1.0, 5.0);
          // motes show against the light: brighter near the window walls, fading in close to the eye and far away
          vA = (0.25 + 0.75 * smoothstep(0.3, 1.4, abs(p.z))) * smoothstep(0.15, 0.5, d) * smoothstep(3.5, 1.5, d) * (0.4 + 0.6 * sin(t * 7.0 + aSeed * 30.0) * sin(t * 7.0 + aSeed * 30.0));
        }`,
      fragmentShader: GRADE_GLSL + /* glsl */ `
        uniform float uLookGain; varying float vA;
        void main() {
          float r = length(gl_PointCoord - 0.5);
          float a = smoothstep(0.5, 0.1, r) * vA * 0.10;
          vec3 c = vec3(0.9, 0.86, 0.78) * 0.35 * uLookGain;
          gl_FragColor = vec4(c * a, a);
          #include <colorspace_fragment>
          gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);
        }`,
      transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
    });
    motes = new THREE.Points(g, mat);
    motes.frustumCulled = false;
    motes.renderOrder = 20;
    motes.name = 'look motes';
    world.add(motes);
  }

  // ---------------------------------------------------------------- lens (ultra): depth of field and contact shading in the film pass
  // A depth pre-pass at half resolution (the output pipeline keeps no depth). The film pass's print shader calls
  //   vec3 lookLens(sampler2D scene, vec2 uv, vec3 c)    // c = the scene colour at uv (scene-linear)
  const lens = T.lens ? (() => {
    const rt = new THREE.WebGLRenderTarget(4, 4, { depthBuffer: true, type: THREE.FloatType, format: THREE.RedFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
    const far = new THREE.Color(1000, 1000, 1000), prevClear = new THREE.Color();
    const depthMat = new THREE.MeshDepthMaterial({ depthPacking: THREE.BasicDepthPacking });
    depthMat.onBeforeCompile = (s) => {
      s.fragmentShader = s.fragmentShader.replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>\n gl_FragColor = vec4(vHighPrecisionZW[1], 0.0, 0.0, 1.0); return;   // view depth in metres');
    };
    const uniforms = {
      tLookDepth: { value: rt.texture }, uLookProj: { value: new THREE.Vector4() }, uLookFocus: { value: new THREE.Vector4(1.6, 0.0022, 1, 1) },
      uLookPx: { value: new THREE.Vector2() }, uLookLensOn: { value: 1 },
    };
    const size = new THREE.Vector2();
    return {
      uniforms, rt,
      // focus distance (m), circle of confusion scale, contact shading strength, chromatic aberration
      set(focus, coc, contact, ca) { uniforms.uLookFocus.value.set(focus, coc, contact, ca); },
      prepare(scene, camera) {
        renderer.getDrawingBufferSize(size);
        const w = Math.max(4, Math.round(size.x / 2)), h = Math.max(4, Math.round(size.y / 2));
        if (rt.width !== w || rt.height !== h) rt.setSize(w, h);
        const prevT = renderer.getRenderTarget(), xr = renderer.xr.enabled, bg = scene.background, prevO = scene.overrideMaterial;
        const hidden = [];
        scene.traverse((o) => { if ((o.isPoints || o.material?.transparent || o.userData.lookShell) && o.visible) { o.visible = false; hidden.push(o); } });
        renderer.xr.enabled = false; scene.background = null; scene.overrideMaterial = depthMat;
        renderer.setRenderTarget(rt);
        renderer.getClearColor(prevClear); const prevA = renderer.getClearAlpha();
        renderer.setClearColor(far, 1); renderer.clear();
        renderer.render(scene, camera);
        renderer.setClearColor(prevClear, prevA);
        scene.overrideMaterial = prevO; scene.background = bg; renderer.xr.enabled = xr;
        renderer.setRenderTarget(prevT);
        for (const o of hidden) o.visible = true;
        const p = camera.projectionMatrix.elements;
        uniforms.uLookProj.value.set(0, 0, 1 / p[0], 1 / p[5]);
        uniforms.uLookPx.value.set(1 / size.x, 1 / size.y);
      },
      GLSL: /* glsl */ `
        uniform sampler2D tLookDepth; uniform vec4 uLookProj, uLookFocus; uniform vec2 uLookPx; uniform float uLookLensOn;
        float lookZ(vec2 uv) { return texture2D(tLookDepth, uv).r; }
        float lookIGN(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
        vec3 lookLens(sampler2D scene, vec2 uv, vec3 c) {
          if (uLookLensOn < 0.5) return c;
          float z = lookZ(uv);
          float rnd = lookIGN(gl_FragCoord.xy) * 6.2831853;
          // contact shading: nearby geometry in front of this pixel, within a few centimetres (hands on instruments,
          // arms against the body, chins on chinrests: what the baked occlusion cannot follow)
          float occ = 0.0;
          vec2 rad = 0.035 / z * vec2(1.0 / uLookProj.z, 1.0 / uLookProj.w) * 0.5;
          for (int i = 0; i < 8; i++) {
            float a = rnd + float(i) * 2.399963, r = sqrt((float(i) + 0.5) / 8.0);
            float zs = lookZ(uv + vec2(cos(a), sin(a)) * r * rad);
            float dz = z - zs;
            occ += smoothstep(0.004, 0.02, dz) * smoothstep(0.14, 0.05, dz);
          }
          c *= 1.0 - uLookFocus.z * 0.55 * occ / 8.0;
          // depth of field: a gather over the circle of confusion; samples nearer than the pixel may only blur in
          // by their own blur (no sharp foreground bleeding over the background)
          float coc = clamp(abs(1.0 / z - 1.0 / uLookFocus.x) * uLookFocus.y, 0.0, 0.006);
          if (coc * 1.0 / uLookPx.y > 0.6) {
            vec3 acc = c; float wsum = 1.0;
            for (int i = 0; i < 12; i++) {
              float a = rnd + float(i) * 2.399963, r = sqrt((float(i) + 0.5) / 12.0);
              vec2 o = vec2(cos(a), sin(a)) * r * coc * vec2(uLookPx.x / uLookPx.y, 1.0);
              float zs = lookZ(uv + o);
              float cs = clamp(abs(1.0 / zs - 1.0 / uLookFocus.x) * uLookFocus.y, 0.0, 0.006);
              float w = zs < z - 0.05 ? smoothstep(0.0, coc * r, cs) : 1.0;
              acc += texture2D(scene, uv + o).rgb * w; wsum += w;
            }
            c = acc / wsum;
          }
          // a lens is never perfectly corrected: a trace of lateral colour towards the corners
          vec2 q = uv - 0.5; float k = dot(q, q) * 0.0022 * uLookFocus.w;
          c.r = mix(c.r, texture2D(scene, uv + q * k).r, 0.7); c.b = mix(c.b, texture2D(scene, uv - q * k).b, 0.7);
          return c;
        }`,
    };
  })() : null;

  // ---------------------------------------------------------------- per frame
  const m4 = new THREE.Matrix4();
  const size = new THREE.Vector2();
  function update(dt, { world, camera = null, active = true } = {}) {
    shared.uLookTime.value += dt;
    if (world) {
      shared.uLookWorldInv.value.copy(world.matrixWorld).invert();
      shared.uLookRot.value.setFromMatrix4(m4.extractRotation(shared.uLookWorldInv.value));
    }
    shadowUniforms.uLookShadowOn.value = active ? trim.shadow : 0;       // (the video players are not in the baked shadow)
    if (motes) {
      motes.visible = active;
      renderer.getDrawingBufferSize(size);
      const fov = camera?.isPerspectiveCamera ? camera.fov : 90;
      motes.material.uniforms.uScale.value = size.y / (2 * Math.tan((fov * Math.PI) / 360));
    }
    for (const s of shells) s.visible = active;
    if (!active) return;
    for (const P of Object.values(players)) {
      if (!P.uniforms) continue;
      const b = P.blink;
      b.next -= dt;
      if (b.next <= 0) { b.t = 0; b.next = 2.2 + Math.random() * 4.5 + (Math.random() < 0.15 ? -1.9 : 0); }
      if (b.t >= 0) {
        b.t += dt;
        const x = b.t / 0.2;                         // down in 70 ms, up in 130 ms
        P.uniforms.body.uBlink.value = x >= 1 ? 0 : x < 0.35 ? x / 0.35 : 1 - (x - 0.35) / 0.65;
        if (x >= 1) b.t = -1;
      }
    }
  }

  return {
    tier: tierName, T, trim, shared, players, shells, lens,
    get meta() { return meta; },
    load, applyTo, patchCoach, addAtmosphere, update, setPreset, PRESETS,
    get preset() { return presetName; }, get presetParams() { return presetNow; }, button,
    nextPreset() { const n = Object.keys(PRESETS); return n[(n.indexOf(presetName) + 1) % n.length]; },
    onPreset(fn) { presetListeners.push(fn); },
    setProbe(texture, mips) { baseProbe = texture; if (!presetAssets[presetName]?.probe) { shared.uLookProbe.value = texture; shared.uLookProbeMips.value = mips; } },
    setTrim(k, v) {
      trim[k] = v;
      applyPreset();
    },
  };
}
