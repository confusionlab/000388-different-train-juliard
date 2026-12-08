// Coach environment for train.html: geometry, materials, lightmap, windows (landscape behind the glass).
// Owned by the environment work; main.js only calls createCoach() / load() / update().
//
// Interface (keep stable; main.js depends on it):
//   const coach = createCoach({ addGrade, gradeUniforms, GRADE_GLSL, base });
//   await coach.load(world)        // adds the coach to `world` (a THREE.Group, metres, y up, floor at y = 0)
//   coach.update(dt, params)       // per frame; params.speed (m/s) drives the landscape
//   coach.layout                   // public/train/coach.json once loaded (bays, benches, dimensions)
// addGrade(material) installs the shared film grade on a built-in material (it may be a no-op if the
// grade moves to post-processing); GRADE_GLSL defines vec3 filmGrade(vec3) for custom shaders.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

export function createCoach({ addGrade, gradeUniforms, GRADE_GLSL, base = '/train' }) {
  const BASE = base;
  // ------------------------------------------------------------------ coach
  const loader = new GLTFLoader();
  const texLoader = new THREE.TextureLoader();
  let lmIntensity = 1.8;

  async function loadCoach(world) {
    const [gltf, lmMeta] = await Promise.all([
      loader.loadAsync(`${BASE}/coach.glb`),
      fetch(`${BASE}/coach_lightmap.json`).then((r) => r.json()),
    ]);
    const lm = await texLoader.loadAsync(`${BASE}/coach_lightmap.jpg`);
    lm.colorSpace = THREE.SRGBColorSpace;
    lm.flipY = false; // glTF UV convention
    lm.channel = 1; // second UV set ("LM")
    lm.anisotropy = 4;
    lmIntensity = lmMeta.lmax;
    gltf.scene.traverse((o) => {
      if (!o.isMesh) return;
      const name = (o.name || '') + ' ' + (o.parent?.name || '');
      const mats = Array.isArray(o.material) ? o.material : [o.material];
      const conv = mats.map((m) => {
        if (/Glass/i.test(name) || /Glass/i.test(m.name)) return glassMaterial;
        if (/Lamp/i.test(name) || /Lamp/i.test(m.name)) {
          return addGrade(new THREE.MeshBasicMaterial({ color: new THREE.Color(1.0, 0.86, 0.66).multiplyScalar(2.2) }));
        }
        const b = new THREE.MeshBasicMaterial({ map: m.map || null, color: m.color || new THREE.Color(1, 1, 1) });
        if (b.map) b.map.anisotropy = 8;
        b.lightMap = lm;
        b.lightMapIntensity = lmIntensity;
        return addGrade(b);
      });
      o.material = Array.isArray(o.material) ? conv : conv[0];
    });
    world.add(gltf.scene);
  }

  // ------------------------------------------------------------------ windows: moving landscape with parallax
  const landscape = texLoader.load('/textures/countryside_basecolor.png');
  landscape.colorSpace = THREE.SRGBColorSpace;
  landscape.wrapS = THREE.RepeatWrapping;
  landscape.wrapT = THREE.ClampToEdgeWrapping;
  const glassUniforms = { map: { value: landscape }, uScroll: { value: 0 }, uBlur: { value: 0.06 }, ...gradeUniforms };
  const glassMaterial = new THREE.ShaderMaterial({
    uniforms: glassUniforms,
    vertexShader: /* glsl */ `
      varying vec3 vWorld;
      void main() { vec4 w = modelMatrix * vec4(position, 1.0); vWorld = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: GRADE_GLSL + /* glsl */ `
      uniform sampler2D map; uniform float uScroll, uBlur; varying vec3 vWorld;
      void main() {
        vec3 d = normalize(vWorld - cameraPosition);
        float side = d.z >= 0.0 ? 1.0 : -1.0;
        float dist = 30.0;                                   // landscape plane outside each window wall
        float t = (side * dist - cameraPosition.z) / (abs(d.z) < 1e-3 ? 1e-3 * side : d.z);
        vec3 h = cameraPosition + d * t;
        vec2 uv = vec2(side * h.x / 70.0 + uScroll, clamp(0.5 + (h.y - 1.2) / 26.0, 0.02, 0.98));
        vec3 acc = vec3(0.0);
        for (int i = 0; i < 12; i++) acc += texture2D(map, uv + vec2((float(i) / 11.0 - 0.5) * uBlur, 0.0)).rgb;
        vec3 c = acc / 12.0;
        c = mix(c * vec3(0.85, 0.93, 1.05), vec3(0.88, 0.93, 1.0), 0.45) * 1.3; // hazy, bluish-white daylight
        gl_FragColor = vec4(filmGrade(c), 1.0);
      }`,
  });


  return {
    layout: null,
    async load(world) {
      await loadCoach(world);
      this.layout = await fetch(`${BASE}/coach.json`).then((r) => r.json()).catch(() => null);
    },
    update(dt, params) {
      glassUniforms.uScroll.value += (params.speed * dt) / 70.0;
      glassUniforms.uBlur.value = 0.004 + params.speed * 0.0028;
    },
  };
}
