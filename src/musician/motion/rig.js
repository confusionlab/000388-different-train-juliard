// MetaHuman rig for the motion layer: skeleton (rest pose, FK), the real hand skin (linear-blend skinning of the hand and wrist
// vertices), per-phalanx pads, the anatomical joint frames of fingers and thumb, and the conversion to Unreal local bone
// transforms (the format of T:/unreal/metahuman/anim/<player>_body_anim.json, read by tools/unreal/metahuman/ue_anim.py).
//
// Rig frame = the rig file's frame (tools/musician/bl_rig_extract.py): metres, +x = character's left, -y = forward, +z up.
// A pose is { R: Map(bone -> world rotation 3x3), p: Map(bone -> world position) } computed by FK from local rotations
// (relative to the parent's world frame) and the rest local offsets.
import { v3, m3, quat, slerpM3 } from './math.js';

export const FINGERS = ['thumb', 'index', 'middle', 'ring', 'pinky'];

export class Rig {
  constructor(json) {
    this.json = json;
    this.name = json.character;
    this.bones = json.bones.map((b) => ({ name: b.name, parent: b.parent, p: b.p, R: m3.fromRows(b.R) }));
    this.index = new Map(this.bones.map((b, i) => [b.name, i]));
    this.byName = new Map(this.bones.map((b) => [b.name, b]));
    // rest locals
    for (const b of this.bones) {
      const pa = b.parent ? this.byName.get(b.parent) : null;
      b.lR = pa ? m3.tmul(pa.R, b.R) : b.R;
      b.lp = pa ? m3.tmulv(pa.R, v3.sub(b.p, pa.p)) : b.p.slice();
    }
    this.children = new Map();
    for (const b of this.bones) if (b.parent) (this.children.get(b.parent) || this.children.set(b.parent, []).get(b.parent)).push(b.name);
    // "half" helper bones: <f>_0k_half_<s> is a child of <f>_0k_<s>; Unreal's MetaHuman rig logic turns it back by half of the
    // joint's rotation (so its skin sits halfway between the two phalanges); the same approximation is used for skinning here
    this.halfOf = new Map();
    for (const b of this.bones) {
      const m = /^(.*)_half_([lr])$/.exec(b.name);
      if (m) this.halfOf.set(b.name, `${m[1]}_${m[2]}`);
    }
    this.hands = {};
    for (const sd of ['l', 'r']) {
      const h = json.hands[sd];
      const n = h.count, V = new Float64Array(n * 3), Nn = new Float64Array(n * 3), B = new Int32Array(n * 4).fill(-1), Wt = new Float64Array(n * 4);
      h.verts.forEach((row, i) => {
        V[i * 3] = row[0]; V[i * 3 + 1] = row[1]; V[i * 3 + 2] = row[2];
        Nn[i * 3] = row[3]; Nn[i * 3 + 1] = row[4]; Nn[i * 3 + 2] = row[5];
        for (let k = 0; 6 + 2 * k < row.length; k++) { B[i * 4 + k] = row[6 + 2 * k]; Wt[i * 4 + k] = row[7 + 2 * k]; }
      });
      this.hands[sd] = { n, V, N: Nn, B, W: Wt, segments: json.segments[sd], palm: json.palm[sd], palmar: json.palmar[sd].rig };
    }
    this.body = json.body;
    this._chains = {};
  }

  bone(n) { return this.byName.get(n); }

  // FK. locals: Map/obj bone -> local rotation (3x3, relative to the parent's frame); optional localP: bone -> local offset;
  // root: {R, p} world transform of the root bone (pelvis) if given in world terms. Bones without an entry keep their rest local.
  fk(locals, localP = null, only = null) {
    const R = new Map(), p = new Map();
    const get = (m, k) => (m instanceof Map ? m.get(k) : m[k]);
    for (const b of this.bones) {
      if (only && !only.has(b.name)) continue;
      let lR = get(locals, b.name);
      if (!lR && this.halfOf.has(b.name)) {
        const j = this.byName.get(this.halfOf.get(b.name));
        const jl = get(locals, j.name);
        if (jl) lR = m3.mul(slerpM3(m3.I(), m3.T(m3.tmul(j.lR, jl)), 0.5), b.lR);   // half of the joint's delta, undone
      }
      lR = lR || b.lR;
      const lp = (localP && get(localP, b.name)) || b.lp;
      if (!b.parent) { R.set(b.name, lR); p.set(b.name, lp); continue; }
      const PR = R.get(b.parent), Pp = p.get(b.parent);
      if (!PR) continue;
      R.set(b.name, m3.mul(PR, lR));
      p.set(b.name, v3.add(Pp, m3.mulv(PR, lp)));
    }
    return { R, p };
  }

  // locals from a world pose (for bones present in pose)
  localsFromWorld(pose, names) {
    const out = {};
    for (const n of names) {
      const b = this.byName.get(n);
      const R = pose.R.get(n);
      out[n] = b.parent ? m3.tmul(pose.R.get(b.parent), R) : R;
    }
    return out;
  }

  // skin matrices of a world pose: per bone index, M = Rw * Rrest^T, t = pw - M prest
  skinMats(pose) {
    const mats = new Array(this.bones.length);
    this.bones.forEach((b, i) => {
      const R = pose.R.get(b.name);
      if (!R) return;
      const M = m3.mul(R, m3.T(b.R));
      mats[i] = { M, t: v3.sub(pose.p.get(b.name), m3.mulv(M, b.p)) };
    });
    return mats;
  }

  // skinned positions (and normals) of hand vertices; ids = vertex indices or null for all
  skinHand(sd, mats, ids = null, normals = false) {
    const h = this.hands[sd];
    const list = ids || Array.from({ length: h.n }, (_, i) => i);
    const P = new Float64Array(list.length * 3), Nn = normals ? new Float64Array(list.length * 3) : null;
    list.forEach((i, k) => {
      let x = 0, y = 0, z = 0, nx = 0, ny = 0, nz = 0;
      const vx = h.V[i * 3], vy = h.V[i * 3 + 1], vz = h.V[i * 3 + 2];
      for (let j = 0; j < 4; j++) {
        const bi = h.B[i * 4 + j];
        if (bi < 0) break;
        const w = h.W[i * 4 + j], S = mats[bi];
        if (!S) continue;
        const M = S.M;
        x += w * (M[0][0] * vx + M[1][0] * vy + M[2][0] * vz + S.t[0]);
        y += w * (M[0][1] * vx + M[1][1] * vy + M[2][1] * vz + S.t[1]);
        z += w * (M[0][2] * vx + M[1][2] * vy + M[2][2] * vz + S.t[2]);
        if (normals) {
          const ax = h.N[i * 3], ay = h.N[i * 3 + 1], az = h.N[i * 3 + 2];
          nx += w * (M[0][0] * ax + M[1][0] * ay + M[2][0] * az); ny += w * (M[0][1] * ax + M[1][1] * ay + M[2][1] * az); nz += w * (M[0][2] * ax + M[1][2] * ay + M[2][2] * az);
        }
      }
      P[k * 3] = x; P[k * 3 + 1] = y; P[k * 3 + 2] = z;
      if (normals) { const l = Math.hypot(nx, ny, nz) || 1; Nn[k * 3] = nx / l; Nn[k * 3 + 1] = ny / l; Nn[k * 3 + 2] = nz / l; }
    });
    return { P, N: Nn, ids: list };
  }

  // the rigid vertices of a phalanx in that bone's REST frame (for fast rigid evaluation)
  segmentLocal(sd, seg) {
    const key = `${sd}:${seg}`;
    if (this._segLocal?.[key]) return this._segLocal[key];
    this._segLocal = this._segLocal || {};
    const s = this.hands[sd].segments[seg], b = this.byName.get(s.bone), h = this.hands[sd];
    const pts = s.verts.map((i) => m3.tmulv(b.R, v3.sub([h.V[i * 3], h.V[i * 3 + 1], h.V[i * 3 + 2]], b.p)));
    const nrm = s.verts.map((i) => m3.tmulv(b.R, [h.N[i * 3], h.N[i * 3 + 1], h.N[i * 3 + 2]]));
    return (this._segLocal[key] = { bone: s.bone, pts, nrm });
  }

  // a looser vertex set of a phalanx (weight >= thr on the phalanx bone and all its helper children except the next phalanx), in
  // the bone's REST frame: for contacts on phalanges whose rigid set is tiny (the middle phalanx: most of its skin blends with
  // the joint helpers)
  segmentLoose(sd, f, k, thr = 0.5) {
    const key = `${sd}:${f}${k}:${thr}`;
    this._segLoose = this._segLoose || {};
    if (this._segLoose[key]) return this._segLoose[key];
    const bn = `${f}_0${k}_${sd}`, b = this.byName.get(bn), h = this.hands[sd];
    const next = k < 3 ? `${f}_0${k + 1}_${sd}` : null;
    const group = new Set();
    const walk = (n) => { if (n === next) return; group.add(this.index.get(n)); for (const c of this.children.get(n) || []) walk(c); };
    walk(bn);
    const pts = [];
    for (let i = 0; i < h.n; i++) {
      let w = 0;
      for (let j = 0; j < 4; j++) { const bi = h.B[i * 4 + j]; if (bi >= 0 && group.has(bi)) w += h.W[i * 4 + j]; }
      if (w >= thr) pts.push(m3.tmulv(b.R, v3.sub([h.V[i * 3], h.V[i * 3 + 1], h.V[i * 3 + 2]], b.p)));
    }
    return (this._segLoose[key] = { bone: bn, pts });
  }

  // finger chain: anatomical frames. For finger f on side sd: joints k = 1..3 (MCP, PIP, DIP; thumb: CMC, MCP, IP). Each joint
  // has, in its PARENT bone's rest frame at rest: `dir` (the segment direction), `flex` (flexion axis: positive rotation curls
  // the finger palmar) and `abd` (abduction axis). Rest flexion angles relative to a straight chain are recorded so limits are
  // anatomical (from straight), not relative to the MetaHuman A-pose.
  chain(sd, f) {
    const key = sd + f;
    if (this._chains[key]) return this._chains[key];
    const names = [1, 2, 3].map((k) => `${f}_0${k}_${sd}`);
    const parentName = this.byName.get(names[0]).parent;
    const P = names.map((n) => this.byName.get(n).p);
    const seg3 = this.hands[sd].segments[`${f}3`];
    const b3 = this.byName.get(names[2]);
    const tip = v3.add(b3.p, m3.mulv(b3.R, seg3.tip));
    const pts = [...P, tip];
    const dirs = [0, 1, 2].map((k) => v3.norm(v3.sub(pts[k + 1], pts[k])));
    // palmar reference: fingers: the hand's palmar direction; thumb: its own pad direction (towards the fingers)
    const palmarW = f === 'thumb' ? v3.norm(m3.mulv(b3.R, seg3.palmar)) : this.hands[sd].palmar;
    const joints = dirs.map((d, k) => {
      // flexion axis: perpendicular to the segment and the palmar direction; rotating the tip towards palmar is positive
      let pal = v3.norm(v3.perp(palmarW, d));
      if (f !== 'thumb') {
        // use the actual bend plane of this finger where it is curled at rest (more faithful than the hand's mean palmar)
        const dn = k < 2 ? dirs[k + 1] : null;
        if (dn) { const bend = v3.perp(dn, d); if (v3.len(bend) > 0.08) pal = v3.norm(v3.lerp(pal, v3.norm(bend), 0.5)); }
      }
      const flex = v3.norm(v3.cross(d, pal));       // right-hand rotation about flex moves d towards pal
      const abd = v3.norm(v3.cross(flex, d));       // = pal direction (axis for side-to-side) ... rotating about pal moves d sideways
      return { dirW: d, palW: pal, flexW: flex, abdW: abd };
    });
    // rest flexion of joint k: angle between dir[k-1] and dir[k] (for k=0: between the metacarpal direction and dir[0])
    const parent = this.byName.get(parentName);
    let mdir;
    if (f === 'thumb') mdir = null;
    else mdir = v3.norm(v3.sub(P[0], parent.p));
    const restFlex = dirs.map((d, k) => {
      const prev = k === 0 ? mdir : dirs[k - 1];
      if (!prev) return 0;
      const ang = Math.acos(Math.max(-1, Math.min(1, v3.dot(prev, d))));
      return v3.dot(v3.cross(prev, d), joints[k].flexW) >= 0 ? ang : -ang;
    });
    const lengths = [0, 1, 2].map((k) => v3.dist(pts[k], pts[k + 1]));
    const c = { sd, f, names, parent: parentName, joints, restFlex, lengths, restTipW: tip, pts };
    // express axes in each joint bone's own rest frame (rotation applied as local delta in that bone's parent frame)
    c.local = names.map((n, k) => {
      const pb = this.byName.get(this.byName.get(n).parent);
      return { flex: m3.tmulv(pb.R, joints[k].flexW), abd: m3.tmulv(pb.R, joints[k].abdW), dir: m3.tmulv(pb.R, joints[k].dirW) };
    });
    this._chains[key] = c;
    return c;
  }
}

// ---------------------------------------------------------------------------------------------------- Unreal conversion
// rig frame (m, right-handed, Blender bone frames) -> Unreal component / local (cm, y mirrored)
export const toUEPos = (p) => [p[0] * 100, -p[1] * 100, p[2] * 100];
export const toUEQuat = (R) => { const q = quat.fromM3(R); return [-q[0], q[1], -q[2], q[3]]; };
// a rigid transform of the rig frame (e.g. instrument frame -> rig) as a column-major 4x4 in Unreal cm (with the mirror)
export const toUEMatrix = (T) => {
  const S = (v) => [v[0], -v[1], v[2]];
  const c = T.R.map((col) => S(col));
  const p = toUEPos(T.p);
  // mirrored: M_ue = S * [R p] * S_if?  The IF stays right-handed: columns are the IF axes expressed in Unreal axes (cm per m).
  return [...c[0].map((x) => x * 100), 0, ...c[1].map((x) => x * 100), 0, ...c[2].map((x) => x * 100), 0, ...p, 1];
};
