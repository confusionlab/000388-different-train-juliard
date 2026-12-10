// Fingering Studio viewport (three.js): the MetaHuman body skinned from the engine's pose, the instrument and bow, hands-lab camera
// presets, A/B (previous result) as split screen or ghost, overlays (contacts, planned stops, pressed strings, bow contact).
//
// Frames: everything is placed in the ENGINE's rig frame (tools/musician/rigs/<p>.json: metres, +x the character's left, -y forward,
// +z up) inside `rigRoot`, which turns it z-up -> three's y-up. The skinned meshes (bl_export_assets.py) are in that frame, bound
// to the rig's rest pose; a frame sets each bone's world matrix in the rig frame. A frame record (solver_worker.mjs): per bone a
// column-major 3x3 + position, then T(IF -> rig) and T(BF -> rig) (12 each).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const FINGER_COL = [0xd7a13a, 0xc05a4a, 0x4f7fbf, 0x5d9a62, 0x8a5fb0];     // thumb, index, middle, ring, pinky (contacts: 1..4 then thumb)

export class Viewport {
  constructor(canvas, stage) {
    this.canvas = canvas; this.stage = stage;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xe9e6dc);
    this.camera = new THREE.PerspectiveCamera(30, 1, 0.01, 50);
    this.camera.position.set(0.3, 1.3, 2.2);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(0, 0.9, 0);
    this.controls.enableDamping = false;
    this.controls.addEventListener('start', () => { if (this.camMode !== 'Free') { this.camMode = 'Free'; this.onCamChange?.('Free'); } });
    this.scene.add(new THREE.HemisphereLight(0xfffcf2, 0x8a8478, 1.6));
    const key = new THREE.DirectionalLight(0xffffff, 1.6); key.position.set(1.5, 3, 2); this.scene.add(key);
    const fill = new THREE.DirectionalLight(0xfff0e0, 0.6); fill.position.set(-2, 1.5, -1); this.scene.add(fill);
    const floor = new THREE.Mesh(new THREE.CircleGeometry(2.5, 48), new THREE.MeshStandardMaterial({ color: 0xdcd8cc, roughness: 1 }));
    floor.rotation.x = -Math.PI / 2; this.scene.add(floor);
    this.rigRoot = new THREE.Group(); this.rigRoot.rotation.x = -Math.PI / 2; this.scene.add(this.rigRoot);
    this.rigRoot.updateMatrixWorld(true);
    this.overlay = new THREE.Group(); this.rigRoot.add(this.overlay);
    this.camMode = 'Wide'; this.abMode = 'A'; this.showOverlays = true; this.clipNear = true; this.hideRightArm = false;
    this.sets = {};      // A (current), B (previous): { root, mesh, bones, inst, bow, strings }
    this.player = null;
    new ResizeObserver(() => this.resize()).observe(stage);
    this.resize();
  }
  resize() {
    const r = this.stage.getBoundingClientRect();
    this.w = Math.max(1, r.width); this.h = Math.max(1, r.height);
    this.renderer.setSize(this.w, this.h, false);
    this.render();
  }

  // ---------------------------------------------------------------------------------------------- assets
  async loadPack(name) {
    const meta = await (await fetch(`/assets/${name}.json`)).json();
    const bin = await (await fetch(`/assets/${meta.bin}`)).arrayBuffer();
    return { meta, bin };
  }
  geom(part, bin, skinned) {
    const g = new THREE.BufferGeometry();
    const f32 = (r, n) => new THREE.BufferAttribute(new Float32Array(bin, r[0], r[1] / 4), n);
    g.setAttribute('position', f32(part.P, 3));
    g.setAttribute('normal', f32(part.N, 3));
    if (skinned) {
      g.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(new Uint16Array(bin, part.B[0], part.B[1] / 2), 4));
      g.setAttribute('skinWeight', f32(part.W, 4));
    }
    g.setIndex(new THREE.BufferAttribute(new Uint32Array(bin, part.I[0], part.I[1] / 4), 1));
    return g;
  }
  // a player: rig (rest pose), body pack, instrument and bow packs; two sets (A, B) sharing the geometry
  async setPlayer(player, kind, rig, spec) {
    if (this.player === player) return;
    this.player = player; this.kind = kind; this.rig = rig; this.spec = spec;
    for (const s of Object.values(this.sets)) this.rigRoot.remove(s.root);
    this.sets = {};
    const [body, inst, bow] = await Promise.all([this.loadPack(`body_${player}`), this.loadPack(`instrument_${kind}`), this.loadPack(`bow_${kind}`)]);
    this.NB = rig.bones.length;
    this.restM = rig.bones.map((b) => new THREE.Matrix4().set(b.R[0][0], b.R[0][1], b.R[0][2], b.t[0], b.R[1][0], b.R[1][1], b.R[1][2], b.t[1], b.R[2][0], b.R[2][1], b.R[2][2], b.t[2], 0, 0, 0, 1));
    const bodyGeoms = body.meta.parts.map((p) => ({ p, g: this.geom(p, body.bin, true) }));
    for (const { p, g } of bodyGeoms) if (p.name !== 'body') g.computeVertexNormals();     // the thinned face's exported normals are averaged across folds
    // the instrument body (for the cameras' occluders): its box in IF from the body material's vertices
    { const part = inst.meta.parts.find((q) => /_Body$/i.test(q.name)); const g = part && this.geom(part, inst.bin, false);
      this.instBody = g ? (g.computeBoundingBox(), g.boundingBox.clone()) : null; }
    // per vertex: its skin weight on the right arm (upperarm_r and everything below it) -> "Hide right arm"
    const kids = new Map(); rig.bones.forEach((b, i) => { if (b.p != null) { const pi = rig.index[b.p]; if (!kids.has(pi)) kids.set(pi, []); kids.get(pi).push(i); } });
    const arm = new Set(); const walk = (i) => { arm.add(i); for (const c of kids.get(i) || []) walk(c); }; walk(rig.index.upperarm_r);
    for (const { g } of bodyGeoms) {
      const si = g.attributes.skinIndex, sw = g.attributes.skinWeight, a = new Float32Array(si.count);
      for (let v = 0; v < si.count; v++) for (let j = 0; j < 4; j++) if (arm.has(si.getComponent(v, j))) a[v] += sw.getComponent(v, j);
      g.setAttribute('armR', new THREE.BufferAttribute(a, 1));
    }
    const instGeoms = inst.meta.parts.map((p) => ({ p, g: this.geom(p, inst.bin, false) }));
    const bowGeoms = bow.meta.parts.map((p) => ({ p, g: this.geom(p, bow.bin, false) }));
    for (const id of ['A', 'B']) {
      const ghost = id === 'B';
      const root = new THREE.Group(); this.rigRoot.add(root);
      const bones = rig.bones.map((b, i) => { const o = new THREE.Bone(); o.name = b.n; o.matrixAutoUpdate = false; o.matrix.copy(this.restM[i]); root.add(o); return o; });
      root.updateMatrixWorld(true);
      const skel = new THREE.Skeleton(bones);
      const meshes = bodyGeoms.map(({ p, g }) => {
        const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(...p.color), roughness: 0.75, metalness: 0, transparent: ghost, opacity: 1, side: THREE.DoubleSide });
        const hideArm = { value: this.hideRightArm ? 1 : 0 }; mat.userData.hideArm = hideArm;
        mat.onBeforeCompile = (sh) => {
          sh.uniforms.hideArm = hideArm;
          sh.vertexShader = 'attribute float armR;\nvarying float vArmR;\n' + sh.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvArmR = armR;');
          sh.fragmentShader = 'uniform float hideArm;\nvarying float vArmR;\n' + sh.fragmentShader.replace('#include <clipping_planes_fragment>', '#include <clipping_planes_fragment>\nif (hideArm > 0.5 && vArmR > 0.5) discard;');
        };
        const m = new THREE.SkinnedMesh(g, mat); m.frustumCulled = false; root.add(m); return m;
      });
      root.updateMatrixWorld(true);
      for (const m of meshes) m.bind(skel);         // bind pose = the rig's rest pose (the meshes are exported in it)
      const mk = (gs, strings) => {
        const grp = new THREE.Group(); grp.matrixAutoUpdate = false; root.add(grp);
        const byName = {};
        for (const { p, g } of gs) {
          const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(...p.color), roughness: /string|metal|brass/i.test(p.name) ? 0.35 : 0.6, metalness: /string|metal|brass/i.test(p.name) ? 0.5 : 0, transparent: ghost, side: THREE.DoubleSide });
          const m = new THREE.Mesh(g, mat); m.frustumCulled = false; grp.add(m); byName[p.name] = m;
        }
        return { grp, byName };
      };
      const I = mk(instGeoms), Bw = mk(bowGeoms);
      const strings = {};
      for (const s of spec.strings) { const m = I.byName[`M_String_${s.name}`]; if (m) strings[s.name] = m; }
      this.sets[id] = { root, bones, skel, meshes, inst: I.grp, bow: Bw.grp, strings, ghost };
    }
    this.setAB(this.abMode);
    this.buildOverlay();
    this.restView();
  }

  buildOverlay() {
    this.overlay.clear();
    const sph = (r, c, o = 1) => new THREE.Mesh(new THREE.SphereGeometry(r, 12, 8), new THREE.MeshBasicMaterial({ color: c, transparent: o < 1, opacity: o, depthTest: false }));
    this.ovContacts = [1, 2, 3, 4, 0].map((f) => { const m = sph(0.0035, FINGER_COL[f]); m.renderOrder = 10; this.overlay.add(m); return m; });
    this.ovTargets = [1, 2, 3, 4, 0].map((f) => { const m = new THREE.Mesh(new THREE.TorusGeometry(0.0045, 0.0009, 6, 16), new THREE.MeshBasicMaterial({ color: FINGER_COL[f], depthTest: false })); m.renderOrder = 10; this.overlay.add(m); return m; });
    this.ovBow = sph(0.004, 0xbc654f); this.ovBow.renderOrder = 10; this.overlay.add(this.ovBow);
    this.ovPick = sph(0.005, 0xff3366); this.ovPick.visible = false; this.ovPick.renderOrder = 11; this.overlay.add(this.ovPick);
  }

  setAB(mode) {
    this.abMode = mode;
    const { A, B } = this.sets;
    if (!A) return;
    A.root.visible = mode !== 'B'; B.root.visible = mode !== 'A' && !!this.frameB;
    for (const m of [...B.meshes, ...B.inst.children, ...B.bow.children]) { m.material.opacity = mode === 'ghost' ? 0.35 : 1; m.material.depthWrite = mode !== 'ghost'; }
    this.render();
  }

  // ---------------------------------------------------------------------------------------------- frames
  m4(d, o) { return new THREE.Matrix4().set(d[o], d[o + 3], d[o + 6], d[o + 9], d[o + 1], d[o + 4], d[o + 7], d[o + 10], d[o + 2], d[o + 5], d[o + 8], d[o + 11], 0, 0, 0, 1); }
  applyFrame(set, fr) {
    if (!set || !fr) return;
    const d = fr.data, NB = this.NB;
    for (let i = 0; i < NB; i++) {
      const b = set.bones[i];
      if (Number.isNaN(d[i * 12])) b.matrix.copy(this.restM[i]);
      else b.matrix.set(d[i * 12], d[i * 12 + 3], d[i * 12 + 6], d[i * 12 + 9], d[i * 12 + 1], d[i * 12 + 4], d[i * 12 + 7], d[i * 12 + 10], d[i * 12 + 2], d[i * 12 + 5], d[i * 12 + 8], d[i * 12 + 11], 0, 0, 0, 1);
    }
    set.inst.matrix.copy(this.m4(d, NB * 12));
    set.bowShown = !Number.isNaN(d[NB * 12 + 12]);
    if (set.bowShown) set.bow.matrix.copy(this.m4(d, NB * 12 + 12));
    set.bow.visible = set.bowShown && !this.hideRightArm;
    set.root.updateMatrixWorld(true);
  }
  // show frame A (and the previous result's frame B at the same take frame)
  show(frA, frB) {
    this.frameA = frA; this.frameB = frB || null;
    if (!this.sets.A) return;
    this.applyFrame(this.sets.A, frA);
    if (frB) this.applyFrame(this.sets.B, frB);
    this.sets.B.root.visible = this.abMode !== 'A' && !!frB;
    if (this.abMode === 'B' && !frB) this.sets.A.root.visible = true;
    this.updateOverlay(frA);
    this.updateCamera();
    this.render();
  }
  boneW(fr, name) { const i = this.rig.index[name]; const d = fr.data; return new THREE.Vector3(d[i * 12 + 9], d[i * 12 + 10], d[i * 12 + 11]); }
  ifM(fr) { return this.m4(fr.data, this.NB * 12); }
  updateOverlay(fr) {
    const on = this.showOverlays && fr;
    for (const m of [...(this.ovContacts || []), ...(this.ovTargets || [])]) m.visible = false;
    if (this.ovBow) this.ovBow.visible = false;
    const strCol = (s, c) => { if (!s) return; for (const mat of [s.material]) mat.emissive?.setHex(c); };
    for (const set of Object.values(this.sets)) for (const s of Object.values(set.strings)) strCol(s, 0x000000);
    if (!on) return;
    const info = fr.info;
    (info.contacts || []).forEach((c, i) => {
      if (!c || !this.ovContacts[i]) return;
      const down = i < 4 ? info.fingers[i]?.d ?? 0 : 1;
      this.ovContacts[i].position.set(c[0], c[1], c[2]); this.ovContacts[i].visible = true;
      this.ovContacts[i].material.opacity = down > 0.5 ? 1 : 0.35; this.ovContacts[i].material.transparent = true;
      this.ovContacts[i].scale.setScalar(down > 0.5 ? 1.25 : 0.8);
    });
    (info.targets || []).forEach((c, i) => {
      if (!c || !this.ovTargets[i] || (i < 4 && (info.fingers[i]?.d ?? 0) < 0.5)) return;
      this.ovTargets[i].position.set(c[0], c[1], c[2]); this.ovTargets[i].visible = true;
      this.ovTargets[i].lookAt(this.camera.position.clone().applyMatrix4(new THREE.Matrix4().copy(this.rigRoot.matrixWorld).invert()));
    });
    // pressed strings glow (the pressing fingers' strings)
    const A = this.sets.A;
    (info.fingers || []).forEach((f) => { if (f.d > 0.5 && this.spec.strings[Math.round(f.s)]) strCol(A.strings[this.spec.strings[Math.round(f.s)].name], 0x6a3a10); });
    // bow contact point on the hair
    if (info.bow && info.bow.c > 0.3 && this.spec.bow?.hair_length) {
      const T = this.m4(fr.data, this.NB * 12 + 12);
      this.ovBow.position.set(info.bow.u * this.spec.bow.hair_length, 0, 0).applyMatrix4(T); this.ovBow.visible = true;
    }
  }

  // ---------------------------------------------------------------------------------------------- cameras (hands lab presets)
  // Per window: targets and positions for every frame, smoothed forward + backward (critically damped, hl_cams.py damp()).
  // Like hl_cams.py `auto`: the offset direction is chosen once per window among rotations of the configured one (yaw 0..±60,
  // pitch 0..±40 in the offset's own frame; Fingerboard: its anchor rotated about the neck) by how many frames see the target past
  // the occluders (capsules of the body and arms, the right hand, the bow stick, the instrument neck); per frame the camera moves in
  // along its line when it would sit inside the body. Called again as frames stream in (partial windows), final when complete.
  setCams(cfg) { this.camCfg = cfg; }
  setCamMode(name) { this.camMode = name; this.controls.enabled = true; this.updateCamera(); this.render(); }
  // before any frame: the upper body and left arm from the rest pose (front-left, a little above)
  restView() {
    if (!this.rig) return;
    const P = (n) => { const b = this.rig.bones[this.rig.index[n]]; return new THREE.Vector3(...b.t); };
    const chest = P('spine_05'), hand = P('hand_l'), head = P('head');
    const look = chest.clone().lerp(hand, 0.35);
    const pos = look.clone().add(new THREE.Vector3(0.45, -1.15, 0.25));        // rig frame: +x her left, -y forward, +z up
    const w = this.rigRoot.matrixWorld;
    this.camera.position.copy(pos.applyMatrix4(w)); this.controls.target.copy(look.applyMatrix4(w));
    this.camera.up.set(0, 1, 0); this.camera.lookAt(this.controls.target); this.camera.fov = 30; this.camera.near = 0.01; this.camera.updateProjectionMatrix();
    void head;
    this.camPaths = {};
    this.render();
  }
  occluders(fr, exclude) {
    const b = (n) => this.boneW(fr, n);
    const caps = [];
    const add = (name, a, c, r) => { if (!exclude.includes(name)) caps.push([a, c, r]); };
    // hl_cams.py CAPSULES (cm radii) + the right hand + the bow stick + the instrument neck
    add('head', b('head'), b('head').add(new THREE.Vector3(0, 0, 0.09)), 0.11);
    add('neck_01', b('neck_01'), b('head'), 0.06);
    add('spine_03', b('spine_03'), b('neck_01'), 0.14);
    add('pelvis', b('pelvis'), b('spine_03'), 0.14);
    for (const sd of ['l', 'r']) {
      add(`upperarm_${sd}`, b(`upperarm_${sd}`), b(`lowerarm_${sd}`), 0.055);
      add(`lowerarm_${sd}`, b(`lowerarm_${sd}`), b(`hand_${sd}`), 0.045);
      add(`thigh_${sd}`, b(`thigh_${sd}`), b(`calf_${sd}`), 0.085);
      add(`calf_${sd}`, b(`calf_${sd}`), b(`foot_${sd}`), 0.06);
    }
    add('hand_r', b('hand_r'), b('middle_02_r'), 0.045);
    add('palm_l', b('hand_l'), b('middle_01_l'), 0.028);         // only the Thumb camera keeps this one (the others look at the hand)
    const d = fr.data, NB = this.NB;
    if (!Number.isNaN(d[NB * 12 + 12])) {
      const T = this.m4(d, NB * 12 + 12), L = this.spec.bow?.hair_length || 0.65;
      add('bow', new THREE.Vector3(-0.05, 0, 0.015).applyMatrix4(T), new THREE.Vector3(L, 0, 0.015).applyMatrix4(T), 0.012);
    }
    const fb = this.spec.fingerboard, I = this.ifM(fr);
    if (fb) add('neck', new THREE.Vector3(0, fb.end_y + 0.03, -0.015).applyMatrix4(I), new THREE.Vector3(0, fb.nut_y, -0.015).applyMatrix4(I), 0.014);
    // the instrument's body as a box in IF (its mesh bounds from the end button to the neck heel; flat, so not a capsule):
    // returned as caps.box = { inv: rig -> IF, min, max } and tested by inside()
    if (this.instBody && !exclude.includes('instrument')) {
      const b = this.instBody;
      const min = new THREE.Vector3(b.min.x, Math.max(b.min.y, this.spec.body?.end_button?.[1] ?? b.min.y), b.min.z);
      const max = new THREE.Vector3(b.max.x, Math.min(b.max.y, this.spec.neck?.heel_y ?? b.max.y), b.max.z);
      caps.box = { inv: I.clone().invert(), min, max };
    }
    return caps;
  }
  prepareCams(frames, final = true) {
    this.camPaths = {};
    if (!frames.length || !this.camCfg) return;
    const cfgs = this.camCfg[this.kind === 'cello' ? 'cello' : 'violin'];
    const b0 = frames[0];
    const L = this.boneW(b0, 'clavicle_l').sub(this.boneW(b0, 'clavicle_r')); L.z = 0; L.normalize();
    const U = new THREE.Vector3(0, 0, 1), F = new THREE.Vector3().crossVectors(U, L).normalize();
    const hands = this.boneW(b0, 'hand_l').add(this.boneW(b0, 'hand_r')).multiplyScalar(0.5).sub(this.boneW(b0, 'pelvis'));
    if (F.dot(hands) < 0) F.negate();
    const mean = (vs) => vs.reduce((a, v) => a.add(v), new THREE.Vector3()).multiplyScalar(1 / vs.length);
    const spec = this.spec;
    const stringMid = (y) => mean(spec.strings.map((s) => { const t = (y - s.bridge[1]) / (s.nut[1] - s.bridge[1]); return new THREE.Vector3(...s.bridge).lerp(new THREE.Vector3(...s.nut), t); }));
    const fb = spec.fingerboard;
    const toIF = (fr, p) => p.clone().applyMatrix4(this.ifM(fr).invert());
    const fromIF = (fr, p) => p.clone().applyMatrix4(this.ifM(fr));
    const pressing = (fr) => (fr.info.contacts || []).slice(0, 4).map((c, i) => (c && (fr.info.fingers?.[i]?.d ?? 0) > 0.5 ? new THREE.Vector3(...c) : null)).filter(Boolean);
    const target = (kind, cs) => {
      if (kind === 'body') { const m = mean(frames.map((f) => this.boneW(f, 'pelvis').add(this.boneW(f, 'head')).multiplyScalar(0.5))); return frames.map(() => m.clone()); }
      if (kind === 'chest') { const m = mean(frames.map((f) => this.boneW(f, 'spine_05'))); return frames.map(() => m.clone()); }
      // hl_cams.py: the thumb's contact (stop track) 25 % towards the middle finger's base; else the thumb tip / middle base mix
      if (kind === 'thumb_l') return frames.map((f) => { const c = f.info.contacts?.[4]; return c ? new THREE.Vector3(...c).lerp(this.boneW(f, 'middle_01_l'), 0.25) : this.boneW(f, 'thumb_03_l').multiplyScalar(0.6).add(this.boneW(f, 'middle_01_l').multiplyScalar(0.4)); });
      if (kind === 'stops_l') return frames.map((f) => {
        const hand = mean(['hand_l', 'middle_01_l', 'index_01_l'].map((n) => this.boneW(f, n)));
        const ps = pressing(f); const tips = ps.length ? mean(ps) : mean(['index_03_l', 'middle_03_l', 'ring_03_l', 'pinky_03_l'].map((n) => this.boneW(f, n)));
        return hand.lerp(tips, 0.55);
      });
      if (kind === 'board_stops') {
        let last = null; const ys = frames.map((f) => { const ps = pressing(f); if (ps.length) last = mean(ps.map((p) => toIF(f, p))).y; return last; });
        const first = ys.find((y) => y != null) ?? 0.5 * (fb.nut_y + fb.end_y);
        const k = cs.look_frac ?? 0.85;
        return frames.map((f, i) => fromIF(f, stringMid(k * Math.min(Math.max(ys[i] ?? first, fb.end_y), fb.nut_y - 0.03))));
      }
      if (kind === 'contact' || kind === 'frog') {
        let held = null;
        return frames.map((f) => {
          const T = this.m4(f.data, this.NB * 12 + 12);
          let p;
          if (kind === 'contact') p = new THREE.Vector3((f.info.bow?.u ?? 0.5) * (spec.bow?.hair_length || 0.65), 0, 0).applyMatrix4(T);
          else p = new THREE.Vector3(0, 0, 0).applyMatrix4(T).lerp(mean(['index_02_r', 'middle_02_r', 'thumb_03_r'].map((n) => this.boneW(f, n))), 0.5);
          if (Number.isNaN(p.x)) p = this.boneW(f, 'hand_r');
          const on = (f.info.bow?.c ?? 0) > 0.5;
          if (on) held = toIF(f, p);
          return on || !held ? p : fromIF(f, held);
        });
      }
      if (kind === 'hand_l_frame') {
        // motion round 8 (hl_cams.py): a box around the whole left hand - wrist, base knuckles, every fingertip (2.2 cm past the end
        // joint along the middle phalanx, the thumb 2.5 cm) and the active stops; target = its centre, extent = its half-diagonal ("fit")
        const ext = [];
        const out = frames.map((f) => {
          const pts = ['hand_l', 'index_01_l', 'pinky_01_l'].map((n) => this.boneW(f, n));
          for (const n of ['index', 'middle', 'ring', 'pinky', 'thumb']) { const p3 = this.boneW(f, `${n}_03_l`), p2 = this.boneW(f, `${n}_02_l`); pts.push(p3.clone().addScaledVector(p3.clone().sub(p2).normalize(), n === 'thumb' ? 0.025 : 0.022)); }
          pts.push(...pressing(f));
          const box = new THREE.Box3().setFromPoints(pts);
          ext.push(box.getSize(new THREE.Vector3()).length() / 2);
          return box.getCenter(new THREE.Vector3());
        });
        extents[kind] = ext;
        return out;
      }
      if (kind === 'hand_r') return frames.map((f) => this.boneW(f, 'hand_r'));
      // a target this viewer does not know (handslab.json changed): left-hand cameras fall back to the stops, never to the bow hand
      console.warn(`camera target "${kind}" unknown: using ${/_l|_l_|left|board|thumb/i.test(kind + (cs?.name || '')) ? 'stops_l' : 'hand_r'}`);
      return /_l|_l_|left|board|thumb/i.test(kind) ? target('stops_l', cs) : frames.map((f) => this.boneW(f, 'hand_r'));
    };
    const extents = {};
    const damp = (vals, follow) => {
      if (!follow || vals.length < 2) return vals;
      const w = 1 / follow, dt = 1 / 30 / 4;
      const one = (seq) => { const x = seq[0].clone(), v = new THREE.Vector3(), out = []; for (const u of seq) { for (let s = 0; s < 4; s++) { const a = u.clone().sub(x).multiplyScalar(w * w).sub(v.clone().multiplyScalar(2 * w)); v.addScaledVector(a, dt); x.addScaledVector(v, dt); } out.push(x.clone()); } return out; };
      return one(one(vals).reverse()).reverse();
    };
    const segDist = (p, a, c) => { const ac = c.clone().sub(a), t = Math.min(1, Math.max(0, p.clone().sub(a).dot(ac) / Math.max(1e-12, ac.lengthSq()))); return p.distanceTo(a.clone().addScaledVector(ac, t)); };
    // line of sight camera -> target (the last 3 cm before the target skipped), clearance of the camera itself
    const inBox = (p, box, m) => { if (!box) return false; const q = p.clone().applyMatrix4(box.inv); return q.x > box.min.x - m && q.x < box.max.x + m && q.y > box.min.y - m && q.y < box.max.y + m && q.z > box.min.z - m && q.z < box.max.z + m; };
    const clear = (p, all, m = 0.03) => all.every(([a, c, r]) => segDist(p, a, c) >= r + m) && !inBox(p, all.box, m / 3);
    // the camera itself clear of every capsule (all of them: a preset's "exclude" only relaxes the line of sight)
    const sees = (cam, tg, caps, all) => {
      if (!clear(cam, all)) return false;
      const d = tg.clone().sub(cam), Ln = d.length(); if (Ln < 0.03) return false;
      for (let i = 1; i <= 24; i++) { const t = i / 24; if (t * Ln > Ln - 0.03) break; const p = cam.clone().addScaledVector(d, t); for (const [a, c, r] of caps) if (segDist(p, a, c) < r * 0.85) return false; if (inBox(p, caps.box, -0.005)) return false; }
      return true;
    };
    const rot = (v, axis, ang) => v.clone().applyAxisAngle(axis.clone().normalize(), ang);
    const step = Math.max(1, Math.floor(frames.length / 24));
    const sample = frames.map((f, i) => i).filter((i) => i % step === 0);
    const capsCache = new Map();
    const capsAt = (i, ex) => { const key = `${i}|${ex}`; if (!capsCache.has(key)) capsCache.set(key, this.occluders(frames[i], ex ? ex.split(",") : [])); return capsCache.get(key); };
    this.camReport = {};
    for (const [name, cs] of Object.entries(cfgs)) {
      const follow = cs.follow ?? 0.25;
      const tg = ['body', 'chest'].includes(cs.target) ? target(cs.target, cs) : damp(target(cs.target, cs), follow);
      const look = cs.look ? damp(target(cs.look, cs), cs.look_follow ?? follow) : tg;
      const ex = [...(cs.exclude || []), ...(cs.target === 'thumb_l' ? [] : ['palm_l'])];
      const exKey = ex.join(',');
      // camera position for offset vector o (in the preset's own frame) at frame i
      let posOf;
      if (cs.anchor_if) {
        const base = stringMid(0);
        posOf = (o, i) => fromIF(frames[i], base.clone().add(o));
      } else {
        posOf = (o, i) => {
          const f = frames[i];
          if (cs.frame === 'if') {
            const M = this.ifM(f), X = new THREE.Vector3().setFromMatrixColumn(M, 0), Y = new THREE.Vector3().setFromMatrixColumn(M, 1), Z = new THREE.Vector3().setFromMatrixColumn(M, 2);
            let side = 1;
            if (cs.side === 'hand') side = toIF(f, this.boneW(f, 'hand_l')).x >= 0 ? 1 : -1;
            if (cs.side === 'away_head') side = toIF(f, this.boneW(f, 'head')).x >= 0 ? -1 : 1;
            return tg[i].clone().addScaledVector(X, side * o.x).addScaledVector(Y, o.y).addScaledVector(Z, o.z);
          }
          return tg[i].clone().addScaledVector(F, o.x).addScaledVector(L, o.y).addScaledVector(U, o.z);
        };
      }
      const o0 = new THREE.Vector3(...(cs.anchor_if || cs.offset)).multiplyScalar(0.01);
      // "fit" (motion round 8): the boom length per frame so the target's extent fills the frame's height with this margin
      // (vertical field from the focal length on the 20.25 mm filmback), never shorter than the configured offset
      if (cs.fit && extents[cs.target] && !cs.anchor_if) {
        const vhalf = Math.atan(0.5 * (cs.sensor_h || 20.25) / (cs.focal || 50));
        const ext = damp(extents[cs.target].map((e) => new THREE.Vector3(e, 0, 0)), follow).map((v) => v.x);
        const fitS = ext.map((e) => Math.max(1, cs.fit * e / Math.tan(vhalf) / o0.length()));
        const raw = posOf;
        posOf = (o, i) => raw(o.clone().multiplyScalar(fitS[i]), i);
      }
      const cands = [[0, 0, o0]];
      const focus = !['body', 'chest'].includes(cs.target);
      if (focus && (cs.auto || cs.anchor_if)) {
        for (const yaw of [0, -20, 20, -40, 40, -60, 60]) for (const pit of [0, -20, 20, -40, 40]) {
          if (!yaw && !pit) continue;
          let o;
          if (cs.anchor_if) { o = rot(rot(o0, new THREE.Vector3(0, 1, 0), THREE.MathUtils.degToRad(yaw)), new THREE.Vector3(1, 0, 0), THREE.MathUtils.degToRad(pit / 2)); }
          else { o = rot(o0, new THREE.Vector3(0, 0, 1), THREE.MathUtils.degToRad(yaw)); const hz = new THREE.Vector3(0, 0, 1).cross(o); o = rot(o, hz.lengthSq() > 1e-9 ? hz : new THREE.Vector3(1, 0, 0), THREE.MathUtils.degToRad(pit)); }
          cands.push([yaw, pit, o]);
        }
      }
      // the camera moved in along its line until it is clear of the body (the lab's boom shortening), at most to 40 %
      const clearPos = (o, i) => { const p0 = posOf(o, i), all = capsAt(i, 'palm_l'); for (const k of [1, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4]) { const q = look[i].clone().lerp(p0, k); if (clear(q, all)) return q; } return p0; };
      let best = cands[0], bestScore = -1;
      if (focus) for (const c of cands) {
        let vis = 0; for (const i of sample) if (sees(clearPos(c[2], i), look[i], capsAt(i, exKey), capsAt(i, 'palm_l'))) vis++;
        const score = vis / sample.length - (Math.abs(c[0]) + Math.abs(c[1])) * 0.0005;      // ties -> the configured direction
        if (score > bestScore + 1e-9) { best = c; bestScore = score; }
        if (vis === sample.length && !c[0] && !c[1]) break;
      }
      // per frame: move in along the line when the camera would sit inside the body
      let pos = frames.map((f, i) => (focus ? clearPos(best[2], i) : posOf(best[2], i)));
      pos = cs.anchor_if ? damp(pos, cs.pos_follow ?? 0.15) : cs.frame === 'if' ? damp(pos, follow) : pos;
      this.camPaths[name] = { pos, look, focal: cs.focal || 50, byK: new Map(frames.map((f, i) => [f.info.k, i])), focus, ks: frames.map((f) => f.info.k) };
      this.camReport[name] = { yaw: best[0], pitch: best[1], visible: focus ? +bestScore.toFixed(2) : null };
    }
    this.camFinal = final;
  }
  updateCamera() {
    const P = this.camPaths?.[this.camMode];
    const hfov = (f) => 2 * Math.atan(18 / f);
    this.camera.near = 0.01;
    if (P && this.frameA) {
      let i = P.byK.get(this.frameA.info.k);
      if (i == null) { i = 0; for (let j = 0; j < P.ks.length; j++) if (P.ks[j] <= this.frameA.info.k) i = j; }
      const pos = P.pos[i], look = P.look[i];
      if (pos && look) {
        const w = this.rigRoot.matrixWorld;
        this.camera.position.copy(pos).applyMatrix4(w);
        this.controls.target.copy(look).applyMatrix4(w);
        this.camera.up.set(0, 1, 0);
        this.camera.lookAt(this.controls.target);
        const aspect = this.abMode === 'split' ? this.w / 2 / this.h : this.w / this.h;
        this.camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(hfov(P.focal) / 2) / aspect));
        // near clip in front of the target: anything closer to the camera than (distance - 15 cm) is cut away (occluders)
        if (P.focus && this.clipNear) this.camera.near = Math.max(0.01, pos.distanceTo(look) - 0.15);
      }
    } else if (this.camMode === 'Free') {
      this.camera.fov = 30;
    }
    this.camera.updateProjectionMatrix();
  }
  // hide the right arm (upper arm down, by skin weight) and the bow: a clear view of the left hand whatever the bow arm does
  setHideRightArm(on) {
    this.hideRightArm = on;
    for (const set of Object.values(this.sets)) { for (const m of set.meshes) if (m.material.userData.hideArm) m.material.userData.hideArm.value = on ? 1 : 0; set.bow.visible = !on && set.bowShown !== false; }
    this.render();
  }

  // ---------------------------------------------------------------------------------------------- render, pick, screenshot
  render() {
    const r = this.renderer, { A, B } = this.sets;
    if (this.abMode === 'split' && A && B && this.frameB) {
      this.camera.aspect = this.w / 2 / this.h; this.camera.updateProjectionMatrix();
      r.setScissorTest(true);
      A.root.visible = false; B.root.visible = true; this.overlay.visible = false;
      r.setViewport(0, 0, this.w / 2, this.h); r.setScissor(0, 0, this.w / 2, this.h); r.render(this.scene, this.camera);
      A.root.visible = true; B.root.visible = false; this.overlay.visible = true;
      r.setViewport(this.w / 2, 0, this.w / 2, this.h); r.setScissor(this.w / 2, 0, this.w / 2, this.h); r.render(this.scene, this.camera);
      r.setScissorTest(false); r.setViewport(0, 0, this.w, this.h);
    } else {
      this.camera.aspect = this.w / this.h; this.camera.updateProjectionMatrix();
      r.render(this.scene, this.camera);
    }
  }
  tick() { if (this.camMode === 'Free') { this.controls.update(); } this.render(); }
  screenshot() { this.render(); return this.canvas.toDataURL('image/png'); }
  screenshotOf(mode) { const m = this.abMode; this.setAB(mode); const s = this.screenshot(); this.setAB(m); return s; }
  // a click on the body: the point (rig frame) and the bone that carries it most
  pick(clientX, clientY) {
    const r = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    const ray = new THREE.Raycaster(); ray.setFromCamera(ndc, this.camera);
    const A = this.sets.A; if (!A) return null;
    const hits = ray.intersectObjects([...A.meshes, A.inst, A.bow], true);
    if (!hits.length) return null;
    const h = hits[0];
    const inv = new THREE.Matrix4().copy(this.rigRoot.matrixWorld).invert();
    const p = h.point.clone().applyMatrix4(inv);
    let bone = null, what = 'instrument';
    if (h.object.isSkinnedMesh) {
      what = 'body';
      const g = h.object.geometry, si = g.attributes.skinIndex, sw = g.attributes.skinWeight, v = h.face.a;
      let best = 0; for (let j = 0; j < 4; j++) { const w = sw.getComponent(v, j); if (w > best) { best = w; bone = this.rig.bones[si.getComponent(v, j)].n; } }
    } else if (A.bow.children.includes(h.object)) what = 'bow';
    this.ovPick.position.copy(p); this.ovPick.visible = true; this.render();
    return { what, bone, rig_m: [p.x, p.y, p.z].map((x) => +x.toFixed(4)), ue_cm: [p.x * 100, -p.y * 100, p.z * 100].map((x) => +x.toFixed(2)) };
  }
  clearPick() { if (this.ovPick) { this.ovPick.visible = false; this.render(); } }
}
