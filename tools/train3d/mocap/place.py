"""Put the four GEM-X takes into one shared, gravity-aligned world using the camera-space prediction.

RGB MoCap's GEM-X result is a 'world rollout' that starts every person at the origin and lets the root drift.
The network also predicts camera-space root pose (not saved by the app; dumped by gemx_incam.py), which for a
static camera gives drift-free, mutually consistent placement. This script
  * derives one camera->world rotation (Y up from the model's own gravity estimate, camera looking along -Z),
  * low-passes the root depth along the viewing ray (monocular depth jitter),
  * rewrites only the root channels of the app's BVH export (all joint rotations are left untouched),
  * writes per-person npz (raw SOMA parameters, placed joint transforms, 2D keypoints) and camera/placement json.

  python place.py <projects_dir> <incam_dir> <app_export_dir> <out_dir> [--prefix hd_]
"""
import sys, os, json, glob
import numpy as np
from scipy.spatial.transform import Rotation as R
from scipy.ndimage import gaussian_filter1d

projects, incam, exports, out = sys.argv[1:5]
prefix = sys.argv[sys.argv.index('--prefix') + 1] if '--prefix' in sys.argv else 'hd_'
PEOPLE = ['cellist', 'violin_left', 'viola_right', 'violin_right']
FPS_NUM, FPS_DEN = 30000, 1001          # true source rate; frame i of the motion == frame i of the source clip
SIGMA_RAY, SIGMA_LAT = 10.0, 1.0         # frames; root smoothing along the viewing ray / across it

def inv(M):
    Rm, t = M[..., :3, :3], M[..., :3, 3]
    o = np.zeros_like(M); o[..., :3, :3] = np.swapaxes(Rm, -1, -2); o[..., :3, 3] = -np.einsum('...ji,...j->...i', Rm, t); o[..., 3, 3] = 1
    return o

D = {}
for p in PEOPLE:
    proj = glob.glob(os.path.join(projects, prefix + p, 'gemx', 'results', '*', ''))[0]
    d = dict(np.load(os.path.join(incam, prefix + p + '.npz')))
    d['world_app'] = np.load(os.path.join(proj, 'soma-world.npy')).astype(np.float64)
    d['rig'] = dict(np.load(os.path.join(proj, 'soma-rig.npz')))
    d['receipt'] = json.load(open(os.path.join(proj, 'soma-result.json')))
    d['T'] = d['incam_joints'][:, 0].astype(np.float64) @ inv(d['world_app'][:, 0])   # app world -> camera, per frame
    D[p] = d
n = len(D['cellist']['T'])

# camera -> shared world: Y = model gravity-up seen from the camera, -Z = viewing direction, X = image right
ups = np.concatenate([d['T'][:, :3, 1] for d in D.values()])
u = ups.mean(0); u /= np.linalg.norm(u)
print('model gravity-up in camera coords', u.round(4), '(roll %.2f deg ignored: the floor/wall line is level in the image)' % np.degrees(np.arctan2(u[0], -u[1])))
u[0] = 0; u /= np.linalg.norm(u)
per = {p: (lambda v: v / np.linalg.norm(v))(D[p]['T'][:, :3, 1].mean(0)) for p in PEOPLE}
z = -(np.array([0, 0, 1.]) - u[2] * u); z /= np.linalg.norm(z)
x = np.cross(u, z)
RW = np.stack([x, u, z])                 # world = RW @ cam
tilt = np.degrees(np.arccos(np.clip(-u[1], -1, 1)))
print('camera up in camera coords', u.round(4), 'tilt from level %.2f deg' % tilt)
for p in PEOPLE:
    print('  up from', p, per[p].round(4), 'angle to mean %.2f deg' % np.degrees(np.arccos(np.clip(per[p] @ u, -1, 1))))

# smoothed camera-space root
for p, d in D.items():
    c = d['T'].copy()
    hips = d['incam_joints'][:, 0, :3, 3].astype(np.float64)
    ray = hips.mean(0); ray /= np.linalg.norm(ray)
    along = hips @ ray; lat = hips - along[:, None] * ray
    sm = gaussian_filter1d(along, SIGMA_RAY, mode='nearest')[:, None] * ray + gaussian_filter1d(lat, SIGMA_LAT, axis=0, mode='nearest')
    d['root_shift_cam'] = sm - hips
    c[:, :3, 3] += d['root_shift_cam']
    d['Tsm'] = c
    d['cam_joints_sm'] = np.einsum('fij,fkjl->fkil', c, d['world_app'])

def to_world(M, origin):
    o = M.copy(); o[..., :3, :] = np.einsum('ij,...jk->...ik', RW, M[..., :3, :]); o[..., :3, 3] -= origin
    return o

zero = np.zeros(3)
names = list(D['cellist']['names'])
feet = [names.index(k) for k in ('LeftToeBase', 'RightToeBase', 'LeftFoot', 'RightFoot', 'LeftToeEnd', 'RightToeEnd')]
tmp = {p: to_world(d['cam_joints_sm'], zero) for p, d in D.items()}
info = {}
for p in PEOPLE:
    J = tmp[p][:, :, :3, 3]
    info[p] = dict(hips=J[:, 0].mean(0), toe=np.median(J[:, [names.index('LeftToeBase'), names.index('RightToeBase')], 1], 0).min(),
                   head=J[:, names.index('Head')].mean(0))
# floor: toe-base joints of the two front (unoccluded) players, joint sits ~2 cm above the sole
floor = float(np.mean([info[p]['toe'] for p in ('cellist', 'viola_right')]) - 0.02)
centre = np.mean([info[p]['hips'] for p in PEOPLE], 0)
origin = np.array([centre[0], floor, centre[2]])
cam_pos = -origin                        # camera centre in the shared world
print('floor y (before shift) %.3f' % floor, 'origin', origin.round(3))

os.makedirs(out, exist_ok=True)
placement = dict(units='metres', axes='right-handed, +Y up, +X = image right, +Z = towards the camera (camera looks along -Z, tilted %.2f deg)' % tilt,
                 fps=FPS_NUM / FPS_DEN, fps_rational=[FPS_NUM, FPS_DEN], frames=n, people={})
for p, d in D.items():
    A = np.zeros((n, 4, 4)); A[:, :3, :3] = np.einsum('ij,fjk->fik', RW, d['Tsm'][:, :3, :3]); A[:, :3, 3] = d['Tsm'][:, :3, 3] @ RW.T - origin; A[:, 3, 3] = 1
    d['A'] = A
    Wj = np.einsum('fij,fkjl->fkil', A, d['world_app'])
    d['world_joints'] = Wj
    J = Wj[:, :, :3, 3]
    hips = J[:, 0]
    fwd = Wj[:, 0, :3, :3] @ np.linalg.inv(d['rig']['rest'][0, :3, :3].astype(np.float64))   # rest-relative hips rotation
    facing = (fwd @ np.array([0, 0, 1.])).mean(0)
    placement['people'][p] = dict(
        hips_mean=hips.mean(0).round(4).tolist(), hips_std=hips.std(0).round(4).tolist(), hips_first=hips[0].round(4).tolist(),
        head_mean=J[:, names.index('Head')].mean(0).round(4).tolist(),
        toe_base_median_y=[float(np.median(J[:, names.index(k), 1]).round(4)) for k in ('LeftToeBase', 'RightToeBase')],
        facing_xz=[round(float(facing[0]), 3), round(float(facing[2]), 3)],
        camera_depth_mean=float(d['cam_joints_sm'][:, 0, 2, 3].mean().round(4)),
        root_depth_smoothing_rms_m=float(np.sqrt((d['root_shift_cam'] ** 2).sum(1).mean()).round(4)),
        frames_person_detected=int(d['observed'].sum()), frames=n)
    # ---- BVH: rewrite the six root channels
    lines = open(os.path.join(exports, p + '.bvh'), encoding='utf-8').read().split('\n')
    k = next(i for i, l in enumerate(lines) if l.startswith('Frame Time'))
    assert 'Zrotation Xrotation Yrotation' in lines[4] and lines[4].strip().startswith('CHANNELS 6 Xposition Yposition Zposition'), lines[4]
    lines[k] = 'Frame Time: %.9f' % (FPS_DEN / FPS_NUM)
    rows = [l.split() for l in lines[k + 1:] if l.strip()]
    assert len(rows) == n, (len(rows), n)
    root = np.array([[float(v) for v in r[:6]] for r in rows])
    assert np.abs(root[:, :3] - d['world_app'][:, 0, :3, 3]).max() < 1e-4, 'BVH root differs from the app world pose'
    M = np.zeros((n, 4, 4)); M[:, 3, 3] = 1; M[:, :3, 3] = root[:, :3]
    M[:, :3, :3] = R.from_euler('ZXY', root[:, 3:], degrees=True).as_matrix()
    M2 = A @ M
    eul = R.from_matrix(M2[:, :3, :3]).as_euler('ZXY', degrees=True)
    eul = np.degrees(np.unwrap(np.radians(eul), axis=0))
    body = ['%s %s' % (' '.join('%.9f' % v for v in np.r_[M2[i, :3, 3], eul[i]]), ' '.join(rows[i][6:])) for i in range(n)]
    pd = os.path.join(out, p); os.makedirs(pd, exist_ok=True)
    open(os.path.join(pd, p + '.bvh'), 'w', encoding='utf-8', newline='\n').write('\n'.join(lines[:k + 1] + body) + '\n')
    a = np.load(os.path.join(glob.glob(os.path.join(projects, prefix + p, 'gemx', 'results', '*', ''))[0], 'soma-parameters.npz'))
    wr = R.from_matrix(np.einsum('fij,fjk->fik', A[:, :3, :3], R.from_rotvec(a['global_orient']).as_matrix()))
    np.savez_compressed(os.path.join(pd, p + '_soma.npz'),
        body_pose=a['body_pose'], identity_coeffs=a['identity_coeffs'], scale_params=a['scale_params'],
        global_orient_rollout=a['global_orient'], transl_rollout=a['transl'],
        global_orient_cam=d['incam_global_orient'], transl_cam=d['incam_transl'],
        joint_names=d['rig']['names'], joint_parents=d['rig']['parents'], rest_joint_to_world=d['rig']['rest'],
        joints_world=Wj.astype(np.float32), joints_cam=d['incam_joints'], root_world_from_rollout=A.astype(np.float32),
        keypoints2d=d['kp2d'], boxes_xyxy=d['boxes_xyxy'], person_detected=d['observed'],
        K=d['K'], image_size=np.array([int(round(2 * d['K'][0, 2])), int(round(2 * d['K'][1, 2]))]),
        cam_to_world_R=RW, cam_position_world=cam_pos, fps=np.array([FPS_NUM, FPS_DEN]))
    np.save(os.path.join(out, '_A_' + p + '.npy'), A)
K = D['cellist']['K']
cam = dict(model='pinhole, intrinsics ASSUMED by GEM-X (focal = image diagonal in pixels), not calibrated',
           image_size=[int(round(2 * K[0, 2])), int(round(2 * K[1, 2]))], fx=float(K[0, 0]), fy=float(K[1, 1]), cx=float(K[0, 2]), cy=float(K[1, 2]),
           vertical_fov_deg=float(np.degrees(2 * np.arctan(K[1, 2] / K[1, 1]))),
           convention='x_cam = R_world_to_cam @ (X_world - position); camera axes OpenCV: +x right, +y down, +z forward',
           R_world_to_cam=RW.T.round(8).tolist(), R_cam_to_world=RW.round(8).tolist(), position=cam_pos.round(5).tolist(),
           threejs='PerspectiveCamera(fov=vertical_fov_deg, aspect=16/9); camera.position.set(...position); camera.quaternion from R_cam_to_world @ diag(1,-1,-1)',
           tilt_deg=float(tilt), source='T:/dt-work/gs/seg/quartet_gs.mp4')
json.dump(cam, open(os.path.join(out, 'camera.json'), 'w'), indent=1)
mh = np.mean([v['hips_mean'][1] for v in placement['people'].values()])
for v in placement['people'].values():
    v['seat_level_offset_y'] = round(float(mh - v['hips_mean'][1]), 4)
placement['note'] = 'seat_level_offset_y is NOT applied: add it to the root Y of a person to give all four the same mean hip height (identical chairs).'
json.dump(placement, open(os.path.join(out, 'placement.json'), 'w'), indent=1)
print(json.dumps(placement['people'], indent=1))
