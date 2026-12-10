// Coach environment for train.html: geometry, materials, baked lighting, windows (landscape behind the glass).
// Owned by the environment work; main.js only calls createCoach() / load() / update().
//
// Interface (keep stable; main.js depends on it):
//   const coach = createCoach({ addGrade, gradeUniforms, GRADE_GLSL, base });   // `renderer` is optional
//   await coach.load(world)        // adds the coach to `world` (a THREE.Group, metres, y up, floor at y = 0)
//   coach.update(dt, params)       // per frame; params.speed (m/s) drives the landscape
//   coach.layout                   // public/train/coach.json once loaded (bays, benches, dimensions, materials)
// addGrade(material) installs the shared film grade on a built-in material (it may be a no-op if the
// grade moves to post-processing); GRADE_GLSL defines vec3 filmGrade(vec3) for custom shaders.
//
// How it is drawn (tools/train3d/build_coach.py, encode_lightmap.py, make_coach_textures.py):
//   * coach.glb (Draco) holds three lightmap groups (near seats, near shell, the rest) with two UV sets and
//     materials by name; coach.json maps each material to a KTX2 texture set (albedo + packed normal/roughness);
//   * diffuse light = albedo x path-traced lightmap (KTX2, one atlas per group, wear and grime multiplied in);
//   * specular = an HDR reflection probe rendered in the coach (equirect, mip chain as roughness blur),
//     occluded by the lightmap so crevices do not shine; mohair gets a grazing-angle sheen;
//   * windows: far / mid / near landscape layers intersected along the real view ray (parallax, per-layer motion
//     blur), under dusty glass that reflects the interior;
//   * life: soft shadows of passing trees drift through the baked light. The camera and the world never move.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { DRACOLoader } from 'three/addons/loaders/DRACOLoader.js';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { EXRLoader } from 'three/addons/loaders/EXRLoader.js';

const EXPOSURE = 4.0; // scene-linear gain on the baked light, the probe and the exterior (AgX at exposure 1)

export function createCoach({ addGrade, gradeUniforms, GRADE_GLSL, base = '/train', renderer = null }) {
  const BASE = base;
  const TEX = `${BASE}/coach_tex`;
  const LIBS = `${BASE}/coach_libs`;

  // ------------------------------------------------------------------ loaders
  const draco = new DRACOLoader().setDecoderPath(`${LIBS}/draco/`);
  const gltfLoader = new GLTFLoader().setDRACOLoader(draco);
  const ktx2 = new KTX2Loader().setTranscoderPath(`${LIBS}/basis/`);
  if (renderer) ktx2.detectSupport(renderer);
  else {
    // compressed-texture support is a property of the GPU: probe it on a scratch context
    const gl = document.createElement('canvas').getContext('webgl2');
    ktx2.detectSupport({ extensions: { has: (n) => !!(gl && gl.getExtension(n)), get: (n) => gl && gl.getExtension(n) } });
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
  }
  const maxAniso = /OculusBrowser|Quest|Macintosh.*Mobile|VisionOS/i.test(navigator.userAgent) ? 4 : 8;
  async function tex(url, { srgb = true, repeat = true, clampT = false, aniso = maxAniso } = {}) {
    const t = await ktx2.loadAsync(url);
    t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    t.wrapS = repeat ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
    t.wrapT = repeat && !clampT ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
    t.anisotropy = aniso;
    return t;
  }

  // ------------------------------------------------------------------ shared uniforms
  const coachUniforms = {
    uProbe: { value: null },
    uProbeGain: { value: EXPOSURE },
    uProbeMips: { value: 8 },
    uCoachRot: { value: new THREE.Matrix3() }, // world -> coach directions (the world group turns on VR recentre)
    uLife: { value: new THREE.Vector4(0, 0, 0.05, 0.03) }, // scroll (m), time, shadow depth, drift depth
  };
  const worldInv = new THREE.Matrix4();
  // the track frame (where the land outside stands): the coach's own frame unless the train motion (trainshake_layer.js)
  // moves the coach on its suspension; it writes the inverse here every frame, after update()
  const trackInv = new THREE.Matrix4();
  let worldRef = null;

  // ------------------------------------------------------------------ coach materials
  // MeshStandardMaterial without lights or envMap: the lightmap is the diffuse light, and this patch adds
  // the probe as specular radiance, the packed normal/roughness map, sheen, and the drifting shadows.
  function coachMaterial(def, lightMap, lmIntensity) {
    const m = new THREE.MeshStandardMaterial({
      color: new THREE.Color().setRGB(...(def.color || [1, 1, 1])),
      roughness: def.rough ?? 0.6,
      metalness: def.metal ?? 0,
    });
    m.lightMap = lightMap;
    m.lightMapIntensity = lmIntensity;
    const flags = { nr: !!def._nr, sheen: def.sheen || 0 };
    if (def._map) m.map = def._map;
    if (def._nr) {
      m.normalMap = def._nr;
      const ns = (def.metal ?? 0) > 0.5 ? 0.2 : 0.45; // gentle: the probe has very bright windows in it
      m.normalScale.set(ns, -ns); // (negative y: glTF UVs without tangents)
    }
    addGrade(m);
    const gradeHook = m.onBeforeCompile;
    const gradeKey = m.customProgramCacheKey;
    m.onBeforeCompile = (shader, r) => {
      Object.assign(shader.uniforms, coachUniforms);
      shader.vertexShader = shader.vertexShader
        .replace('#include <common>', '#include <common>\nvarying vec3 vCoachPos;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvCoachPos = position;');
      let f = shader.fragmentShader;
      f = f.replace('#include <common>', /* glsl */ `#include <common>
        uniform sampler2D uProbe; uniform float uProbeGain, uProbeMips; uniform mat3 uCoachRot; uniform vec4 uLife;
        varying vec3 vCoachPos;
        float coachHash(float n) { return fract(sin(n) * 43758.5453); }
        float coachNoise(float x) { float i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f); return mix(coachHash(i), coachHash(i + 1.0), f); }`);
      if (flags.nr) {
        f = f.replace('#include <roughnessmap_fragment>', /* glsl */ `
          vec4 nrTexel = texture2D( normalMap, vNormalMapUv );
          float roughnessFactor = roughness * nrTexel.b;`);
        f = f.replace('#include <normal_fragment_maps>', /* glsl */ `
          vec3 mapN = vec3( nrTexel.rg * 2.0 - 1.0, 0.0 );
          mapN.xy *= normalScale;
          mapN.z = sqrt( max( 1.0 - dot( mapN.xy, mapN.xy ), 0.0 ) );
          normal = normalize( tbn * mapN );`);
      }
      f = f.replace('#include <lights_fragment_maps>', /* glsl */ `#include <lights_fragment_maps>
        {
          // life: soft shadows of trees and poles sliding along the coach, and slow cloud drift
          float sx = vCoachPos.x + uLife.x;
          float band = coachNoise(sx * 0.21) * 0.6 + coachNoise(sx * 0.57 + 7.0) * 0.4;
          float wall = smoothstep(0.2, 1.45, abs(vCoachPos.z));      // stronger near the windows
          float life = 1.0 - uLife.z * (0.35 + 0.65 * wall) * smoothstep(0.35, 0.8, band)
                           + uLife.w * (coachNoise(uLife.y * 0.13) - 0.5);
          irradiance *= life;
          // reflection probe (equirect, coach space); the lightmap occludes it in crevices
          vec3 rW = inverseTransformDirection( reflect( - geometryViewDir, normal ), viewMatrix );
          vec3 rL = normalize( uCoachRot * rW );
          vec2 puv = vec2( atan( rL.z, rL.x ) * 0.15915494 + 0.5, asin( clamp( rL.y, -1.0, 1.0 ) ) * 0.31830989 + 0.5 );
          float lod = clamp( material.roughness * 1.35, 0.0, 1.0 ) * uProbeMips;
          vec3 probe = textureLod( uProbe, puv, lod ).rgb * uProbeGain;
          float lmLum = dot( irradiance, vec3( 0.333 ) ) / max( lightMapIntensity, 1e-4 );
          float occ = smoothstep( 0.0, 0.16, lmLum );
          radiance += probe * occ * life;
          ${flags.sheen > 0 ? `float rim = pow( 1.0 - saturate( dot( normal, geometryViewDir ) ), 2.2 );
          irradiance *= 1.0 + ${flags.sheen.toFixed(3)} * 2.2 * rim;` : ''}
        }`);
      shader.fragmentShader = f;
      gradeHook?.call(m, shader, r);
    };
    m.customProgramCacheKey = () => `coach:${flags.nr ? 1 : 0}:${flags.sheen}:${gradeKey ? gradeKey.call(m) : ''}`;
    return m;
  }

  // ------------------------------------------------------------------ windows
  // The glass is opaque: it draws the landscape behind it. Three layers (far panorama, tree line, trackside)
  // stand on planes parallel to the track; each fragment's view ray is intersected with them, so they shift
  // against each other and against the frames as the head (and each eye) moves. Each layer is blurred along
  // the track by the distance it travels during the shutter. Dust and the interior's reflection sit on top.
  const glassUniforms = {
    uFar: { value: null }, uMid: { value: null }, uNear: { value: null }, uDust: { value: null },
    uProbe: coachUniforms.uProbe, uProbeGain: coachUniforms.uProbeGain,
    uScroll: { value: 0 }, uShutter: { value: 1.2 }, uGain: { value: EXPOSURE },
    uWorldInv: { value: worldInv }, uTrackInv: { value: trackInv },
    ...gradeUniforms,
  };
  const glassMaterial = new THREE.ShaderMaterial({
    uniforms: glassUniforms,
    vertexShader: /* glsl */ `
      uniform mat4 uTrackInv;
      varying vec3 vLocal, vTrack;
      void main() { vLocal = position; vTrack = (uTrackInv * (modelMatrix * vec4(position, 1.0))).xyz; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: GRADE_GLSL + /* glsl */ `
      uniform sampler2D uFar, uMid, uNear, uDust, uProbe;
      uniform float uScroll, uShutter, uGain, uProbeGain;
      uniform mat4 uWorldInv;
      uniform mat4 uTrackInv;   // (quartet3d_look.js extends the line above: keep it on its own)
      varying vec3 vLocal, vTrack;
      float hash12(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
      // layer on the plane z = side * dist: strip of width w and height h (metres), its base at y = y0
      vec4 layer(sampler2D map, vec3 o, vec3 d, float side, float dist, float w, float h, float y0, float taps, float jitter, float ground, out float t) {
        t = (side * dist - o.z) / d.z;
        vec3 p = o + d * t;
        float u = (p.x + uScroll) / w;
        u = side > 0.0 ? u : 0.37 - u;                       // the other side of the track is not a copy
        float v = clamp((p.y - y0) / h, 0.004, 0.996);
        float blur = uShutter / w;                           // metres travelled during the shutter
        float under = ground * step(p.y, y0 + h * 0.03);     // below the strip: its ground colour, smooth
        vec4 acc = vec4(0.0);
        for (float i = 0.0; i < 8.0; i++) {
          if (i >= taps) break;
          acc += texture2D(map, vec2(u + ((i + jitter) / taps - 0.5) * blur, 1.0 - max(v, under * 0.03)), under * 6.0);
        }
        acc /= taps;
        acc.a = mix(acc.a, 1.0, under);
        acc.a *= max(ground, step(y0, p.y)) * step(p.y, y0 + h * 0.996) * step(0.0, t);
        return acc;
      }
      void main() {
        // the view ray in the track frame: the land stands on the track, the window moves with the coach
        vec3 o = (uTrackInv * vec4(cameraPosition, 1.0)).xyz;
        vec3 d = normalize(vTrack - o);
        float side = d.z >= 0.0 ? 1.0 : -1.0;
        if (abs(d.z) < 1e-4) d.z = 1e-4 * side;
        float jit = hash12(gl_FragCoord.xy + fract(uTime) * 61.0);
        float t;
        // far: sky, clouds, horizon (its horizon row sits at eye level)
        vec3 haze = vec3(0.90, 0.94, 1.0);
        vec3 col = layer(uFar, o, d, side, 900.0, 3600.0, 675.0, o.y - 0.38 * 675.0, 3.0, jit, 0.0, t).rgb;
        float up = clamp(d.y / length(d.xz), 0.0, 1.0);
        col = mix(col, haze, 0.12 + 0.6 * smoothstep(1500.0, 9000.0, t));
        col = mix(col, vec3(0.78, 0.86, 1.0), smoothstep(0.30, 0.8, up) * 0.6);       // above the photograph: zenith
        // ground between the layers (below the horizon the far photograph already shows fields)
        vec4 m = layer(uMid, o, d, side, 150.0, 264.0, 33.0, -4.5, 6.0, jit, 1.0, t);
        m.rgb = mix(m.rgb, haze, 0.16);
        col = mix(col, m.rgb, m.a * (1.0 - smoothstep(600.0, 2500.0, t)));
        vec4 n = layer(uNear, o, d, side, 16.0, 52.0, 13.0, -4.4, 8.0, jit, 1.0, t);
        n.rgb = mix(n.rgb, haze, 0.06);
        col = mix(col, n.rgb, n.a * (1.0 - smoothstep(120.0, 500.0, t)));
        float lum = dot(col, vec3(0.2126, 0.7152, 0.0722));
        col = mix(vec3(lum), col, 1.7);                                              // the print fades colours; keep the sky's blue
        col = pow(max(col, 0.0), vec3(1.25)) * vec3(0.94, 0.98, 1.08) * uGain * 1.05;  // bright overcast day
        // glass: dust film (lit by the sky behind it and the interior), reflection of the interior
        vec2 pane = vec2(vLocal.x, vLocal.y);
        float bay = floor(vLocal.x + 0.5 * step(0.0, side)) + side * 17.0;
        float dust = texture2D(uDust, pane * vec2(0.95, 0.95) + vec2(hash12(vec2(bay, 1.0)), hash12(vec2(bay, 2.0)))).r;
        float graze = 1.0 - abs(d.z);
        dust = clamp(dust * (0.55 + 1.6 * graze), 0.0, 1.0);
        col = mix(col, vec3(0.62, 0.64, 0.62) * uGain * 0.9, dust * 0.16);
        vec3 r = reflect(d, vec3(0.0, 0.0, -side));
        vec2 puv = vec2(atan(r.z, r.x) * 0.15915494 + 0.5, asin(clamp(r.y, -1.0, 1.0)) * 0.31830989 + 0.5);
        float fres = 0.045 + 0.955 * pow(graze, 5.0);
        col += textureLod(uProbe, puv, 1.5).rgb * uProbeGain * fres;
        gl_FragColor = vec4(col, 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
        gl_FragColor.rgb = filmGrade(gl_FragColor.rgb);
      }`,
  });

  // ------------------------------------------------------------------ load
  async function loadCoach(world, layout) {
    const sets = [...new Set(Object.values(layout.materials).map((d) => d.tex).filter(Boolean))];
    const needNr = new Set(Object.values(layout.materials).filter((d) => d.nr).map((d) => d.tex));
    const groups = Object.entries(layout.groups);
    const [gltf, lmMeta, probe, maps, nrs, lms, far, mid, near, dust] = await Promise.all([
      gltfLoader.loadAsync(`${BASE}/coach.glb`),
      fetch(`${BASE}/coach_lightmap.json`).then((r) => r.json()),
      new EXRLoader().loadAsync(`${BASE}/${layout.probe}`),
      Promise.all(sets.map((s) => tex(`${TEX}/${s}_albedo.ktx2`))),
      Promise.all(sets.map((s) => (needNr.has(s) ? tex(`${TEX}/${s}_nr.ktx2`, { srgb: false }) : null))),
      Promise.all(groups.map(([, g]) => tex(`${BASE}/${g.lightmap}`, { repeat: false, aniso: 2 }))),
      tex(`${TEX}/ext_far.ktx2`, { clampT: true, aniso: 1 }),
      tex(`${TEX}/ext_mid.ktx2`, { clampT: true, aniso: 1 }),
      tex(`${TEX}/ext_near.ktx2`, { clampT: true, aniso: 1 }),
      tex(`${TEX}/glass_dust.ktx2`, { srgb: false, aniso: 2 }),
    ]);
    probe.mapping = THREE.UVMapping;
    probe.wrapS = THREE.RepeatWrapping;
    probe.wrapT = THREE.ClampToEdgeWrapping;
    probe.generateMipmaps = true;
    probe.minFilter = THREE.LinearMipmapLinearFilter;
    probe.magFilter = THREE.LinearFilter;
    probe.needsUpdate = true;
    coachUniforms.uProbe.value = probe;
    coachUniforms.uProbeMips.value = Math.log2(probe.image.width) - 2.5;
    Object.assign(glassUniforms, {});
    glassUniforms.uFar.value = far;
    glassUniforms.uMid.value = mid;
    glassUniforms.uNear.value = near;
    glassUniforms.uDust.value = dust;
    const lmIntensity = lmMeta.lmax * Math.PI * EXPOSURE; // the bake stores radiance / albedo = E / pi
    const lightMaps = {};
    groups.forEach(([, g], i) => {
      lms[i].channel = 1; // second UV set ("LM")
      lightMaps[g.mesh] = lms[i];
    });
    const texOf = Object.fromEntries(sets.map((s, i) => [s, { map: maps[i], nr: nrs[i] }]));
    const cache = new Map();
    const lampMat = addGrade(new THREE.MeshBasicMaterial({ color: new THREE.Color(1.0, 0.84, 0.62).multiplyScalar(1.5 * EXPOSURE) }));
    gltf.scene.traverse((o) => {
      if (!o.isMesh) return;
      // the mesh of a multi-material object is split into primitives under a group named after the object
      const owner = [o.name, o.parent?.name || ''].find((n) => /^(Coach_|Glass|Lamps)/.test(n)) || o.name;
      const name = o.material.name;
      if (/^Glass/.test(owner) || name === 'Glass') o.material = glassMaterial;
      else if (/^Lamps/.test(owner) || name === 'LampGlobe') o.material = lampMat;
      else {
        const group = owner.replace(/_\d+$/, '');
        const key = `${group}|${name}`;
        if (!cache.has(key)) {
          const def = { ...(layout.materials[name] || {}) };
          const t = texOf[def.tex];
          def._map = t?.map || null;
          def._nr = def.nr ? t?.nr : null;
          const m = coachMaterial(def, lightMaps[group] || null, lmIntensity);
          m.name = name;
          cache.set(key, m);
        }
        o.material = cache.get(key);
      }
      o.frustumCulled = false; // each group surrounds the viewer
      o.matrixAutoUpdate = false;
      o.updateMatrix();
    });
    world.add(gltf.scene);
    draco.dispose();
    ktx2.dispose();
  }

  const m4 = new THREE.Matrix4();
  return {
    layout: null,
    trackInv,
    async load(world) {
      worldRef = world;
      this.layout = await fetch(`${BASE}/coach.json`).then((r) => r.json());
      await loadCoach(world, this.layout);
    },
    update(dt, params) {
      const speed = params.speed ?? 22;
      glassUniforms.uScroll.value = (glassUniforms.uScroll.value + speed * dt) % 46800; // common period of the layers
      glassUniforms.uShutter.value = speed * 0.05; // a slow shutter: the trackside streaks like the composite
      coachUniforms.uLife.value.x = (coachUniforms.uLife.value.x + speed * dt) % 6000;
      coachUniforms.uLife.value.y += dt;
      coachUniforms.uLife.value.z = 0.055 * Math.min(1, speed / 8); // no passing shadows when the train stands
      if (worldRef) {
        worldRef.updateWorldMatrix(true, false);
        worldInv.copy(worldRef.matrixWorld).invert();
        trackInv.copy(worldInv);
        coachUniforms.uCoachRot.value.setFromMatrix4(m4.extractRotation(worldInv));
      }
    },
  };
}
