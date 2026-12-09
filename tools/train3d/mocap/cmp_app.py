import numpy as np, sys, glob
d = np.load(sys.argv[1]); proj = glob.glob(sys.argv[2] + '/gemx/results/*/')[0]
a = np.load(proj + 'soma-parameters.npz'); w = np.load(proj + 'soma-world.npy')
for k in a.files:
    print(k, 'max|app-driver|', np.abs(a[k] - d['global_' + k]).max())
print('body_pose incam vs global', np.abs(d['incam_body_pose'] - d['global_body_pose']).max())
g = d['global_joints']; off = w[:, :, :3, 3] - g[:, :, :3, 3]
print('app world - driver global pos: mean', off.mean((0, 1)), 'std', off.std((0, 1)), 'rot diff', np.abs(w[:, :, :3, :3] - g[:, :, :3, :3]).max())
c = d['incam_joints']; print('incam hips t[0], t[-1]', c[0, 0, :3, 3], c[-1, 0, :3, 3], 'std', c[:, 0, :3, 3].std(0))
print('K', d['K']); print('kp2d', d['kp2d'].shape, d['kp2d'][0, :3]); print('observed', d['observed'].sum(), 'others max', d['n_other'].max())
