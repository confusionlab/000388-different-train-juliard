"""Reproject the camera-space GEM-X joints of all four musicians onto the source video.
  python overlay.py <source.mp4> <incam_dir> <out_dir> [--prefix hd_]
Writes overlay.mp4 (all frames), sheet_<frame>.jpg stills and hands_<person>.jpg close-ups.
"""
import sys, os, subprocess
import cv2, numpy as np
src, incam, out = sys.argv[1:4]
prefix = sys.argv[sys.argv.index('--prefix') + 1] if '--prefix' in sys.argv else 'hd_'
os.makedirs(out, exist_ok=True)
PEOPLE = {'cellist': (60, 60, 255), 'violin_left': (255, 140, 40), 'violin_right': (60, 230, 60), 'viola_right': (40, 220, 255)}
data = {p: np.load(os.path.join(incam, prefix + p + '.npz')) for p in PEOPLE}
any_ = data['cellist']; names = list(any_['names'])
# parents from names is not stored: rebuild from the app rig
import glob
rig = np.load(glob.glob('T:/dt-work/mocap/projects/' + prefix + 'cellist/gemx/results/*/soma-rig.npz')[0])
parents = rig['parents']
cap = cv2.VideoCapture(src); W, H = int(cap.get(3)), int(cap.get(4)); n = int(cap.get(7))
proj = {}
for p, d in data.items():
    X = d['incam_joints'][:, :, :3, 3]; K = d['K'] * (W / (2 * d['K'][0, 2]))
    K[2, 2] = 1
    uv = X @ K.T; proj[p] = uv[..., :2] / uv[..., 2:]
enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', '30000/1001', '-i', '-',
                        '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', os.path.join(out, 'overlay.mp4')], stdin=subprocess.PIPE)
stills = [0, 66, 132, 198, 264, 330, 395]
hand_frames = [30, 150, 270, 390]
hands = {p: [] for p in PEOPLE}
for i in range(n):
    ok, f = cap.read()
    if not ok: break
    raw = f.copy()
    for p, col in PEOPLE.items():
        uv = proj[p][i]
        for j, pa in enumerate(parents):
            if pa >= 0:
                a, b = uv[pa], uv[j]
                cv2.line(f, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), col, 2 if j < 67 and ('Hand' in names[j] and names[j] not in ('LeftHand', 'RightHand')) is False else 1, cv2.LINE_AA)
        for j in (0, 6, 14, 42, 69, 74):
            cv2.circle(f, (int(uv[j][0]), int(uv[j][1])), 4, col, -1, cv2.LINE_AA)
        cv2.putText(f, p, (int(uv[6][0]) - 60, int(uv[6][1]) - 70), 0, 0.8, col, 2, cv2.LINE_AA)
    cv2.putText(f, str(i), (20, 50), 0, 1.4, (255, 255, 255), 3)
    enc.stdin.write(f.tobytes())
    if i in stills:
        cv2.imwrite(os.path.join(out, f'sheet_{i:03d}.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if i in hand_frames:
        for p, col in PEOPLE.items():
            uv = proj[p][i]; tiles = []
            for wrist, lo, hi in ((14, 14, 39), (42, 42, 67)):
                c = uv[lo:hi].mean(0); s = 90
                x0, y0 = int(np.clip(c[0] - s, 0, W - 2 * s)), int(np.clip(c[1] - s, 0, H - 2 * s))
                crop = cv2.resize(raw[y0:y0 + 2 * s, x0:x0 + 2 * s], (360, 360), interpolation=cv2.INTER_CUBIC)
                clean = crop.copy()
                for j in range(lo + 1, hi):
                    a, b = (uv[parents[j]] - (x0, y0)) * 2, (uv[j] - (x0, y0)) * 2
                    cv2.line(crop, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), col, 1, cv2.LINE_AA)
                kp = data[p]['kp2d'][i, lo:hi]
                for q in kp:
                    cv2.circle(crop, (int((q[0] * W / (2 * data[p]['K'][0, 2]) - x0) * 2), int((q[1] * W / (2 * data[p]['K'][0, 2]) - y0) * 2)), 2, (255, 255, 255), -1)
                cv2.putText(crop, f"{'L' if wrist == 14 else 'R'} f{i}", (6, 22), 0, 0.6, (255, 255, 255), 2)
                tiles += [clean, crop]
            hands[p].append(np.hstack(tiles))
enc.stdin.close(); enc.wait()
for p in PEOPLE:
    cv2.imwrite(os.path.join(out, f'hands_{p}.jpg'), np.vstack(hands[p]), [cv2.IMWRITE_JPEG_QUALITY, 88])
# reprojection error of the 3D joints against the model's own 2D keypoints (confident joints), per person
for p, d in data.items():
    s = W / (2 * d['K'][0, 2]); kp = d['kp2d']; conf = kp[..., 2] > 0.5
    e = np.linalg.norm(proj[p] - kp[..., :2] * s, axis=-1)
    body = [j for j, nm in enumerate(names) if 'Hand' not in nm or nm in ('LeftHand', 'RightHand')]
    fing = [j for j in range(77) if j not in body]
    print(f"{p:13s} observed {int(d['observed'].sum())}/{len(kp)}  reproj px body {np.median(e[:, body][conf[:, body]]):.1f} fingers {np.median(e[:, fing][conf[:, fing]]):.1f}  "
          f"kp conf body {kp[:, body, 2].mean():.2f} fingers {kp[:, fing, 2].mean():.2f}  hips cam xyz {d['incam_joints'][:, 0, :3, 3].mean(0).round(2)} std {d['incam_joints'][:, 0, :3, 3].std(0).round(3)}")
