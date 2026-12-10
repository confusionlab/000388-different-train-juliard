// Body base pose: torso, head and legs from an existing MetaHuman anim JSON (the procedural performance retarget,
// T:/unreal/metahuman/anim/<player>_body_anim.json, read-only), as rig-frame local rotations. For the demo a single seated
// frame with calm synthetic breathing and sway; for the real performance the frames themselves (time-mapped).
import { m3, quat, v3, DEG } from './math.js';

export const TORSO = ['pelvis', 'spine_01', 'spine_02', 'spine_03', 'spine_04', 'spine_05', 'neck_01', 'neck_02', 'head'];
export const LEGS = ['thigh_l', 'calf_l', 'foot_l', 'ball_l', 'thigh_r', 'calf_r', 'foot_r', 'ball_r'];

// Unreal local (cm, mirrored) -> rig local
export const fromUEQuat = (q) => quat.toM3([-q[0], q[1], -q[2], q[3]]);
export const fromUEPos = (p) => [p[0] / 100, -p[1] / 100, p[2] / 100];

export class BasePose {
  // anim: parsed anim JSON; opts.frame: a fixed frame (demo) or null (follow the frames: t * fps); opts.sway: amplitude scale
  constructor(rig, anim, opts = {}) {
    this.rig = rig;
    this.anim = anim;
    this.fps = anim.fps || 30;
    this.frame = opts.frame ?? null;
    this.sway = opts.sway ?? 1;
    this.lean = opts.lean ?? 7;          // deg: the trunk inclined forward over the instrument (spine_02..04 share it)
    this.neutralHead = opts.neutralHead ?? false;   // neck and head at the rig's rest relation (facing forward), not the source's
    this.bones = [...TORSO, ...LEGS, 'clavicle_l', 'clavicle_r'].filter((n) => anim.bones[n]);
  }
  _frameLocals(f) {
    const n = this.anim.frames;
    const fi = Math.max(0, Math.min(n - 1, f));
    const f0 = Math.floor(fi), f1 = Math.min(n - 1, f0 + 1), t = fi - f0;
    const R = {}, P = {};
    for (const b of this.bones) {
      const tr = this.anim.bones[b];
      const q = quat.slerp(tr.q[f0], tr.q[f1], t);
      R[b] = fromUEQuat(q);
      if (b === 'pelvis') P[b] = fromUEPos(v3.lerp(tr.p[f0], tr.p[f1], t));
    }
    return { R, P };
  }
  // locals at time t (s)
  at(t) {
    const f = this.frame !== null ? this.frame : t * this.fps;
    const { R, P } = this._frameLocals(f);
    if (this.neutralHead) for (const b of ['neck_01', 'neck_02', 'head']) R[b] = this.rig.bone(b).lR;
    if (this.lean) {
      for (const b of ['spine_02', 'spine_03', 'spine_04']) {
        const bb = this.rig.bone(b), pb = this.rig.bone(bb.parent);
        R[b] = m3.mul(m3.axisAngle(m3.tmulv(pb.R, [1, 0, 0]), (this.lean / 3) * DEG), R[b]);
      }
    }
    if (this.sway > 0) {
      // breathing (0.23 Hz): the upper spine extends a little and the chest rises; slow sway of the trunk (0.11 / 0.07 Hz),
      // a softer counter-motion of the head so the gaze stays calm. Amplitudes in degrees, small (a seated player at rest).
      const s = this.sway, br = Math.sin(2 * Math.PI * 0.23 * t), sw1 = Math.sin(2 * Math.PI * 0.11 * t + 0.7), sw2 = Math.sin(2 * Math.PI * 0.07 * t + 2.1);
      const rot = (b, axisW, deg) => {
        // rotate bone b's local by deg about a world axis expressed in the parent's rest frame (approximation: rest frames)
        const bb = this.rig.bone(b), pb = this.rig.bone(bb.parent);
        const ax = m3.tmulv(pb.R, axisW);
        R[b] = m3.mul(m3.axisAngle(ax, deg * DEG * s), R[b]);
      };
      // world axes of the rig frame: x = character's left, -y forward, z up
      rot('spine_03', [1, 0, 0], -0.6 * br);       // extension with the breath (about the left-right axis)
      rot('spine_05', [1, 0, 0], -0.5 * br);
      rot('spine_02', [0, -1, 0], 0.9 * sw1);       // side sway
      rot('spine_02', [0, 0, 1], 0.7 * sw2);        // slow twist
      rot('neck_01', [0, -1, 0], -0.5 * sw1);
      rot('head', [1, 0, 0], 0.35 * br);
    }
    return { R, P };
  }
}

// landmark (rest position in the rig frame) carried rigidly by a bone of a posed skeleton
export function carry(rig, pose, bone, restPoint) {
  const b = rig.bone(bone);
  return v3.add(pose.p.get(bone), m3.mulv(pose.R.get(bone), m3.tmulv(b.R, v3.sub(restPoint, b.p))));
}
