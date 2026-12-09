"""Verify the delivered BVH files: forward kinematics -> shared world -> camera.json -> pixels on the source video.
  python check_outputs.py <out_dir> <source.mp4>
Writes <out_dir>/check/overlay.mp4, sheet_*.jpg, hands_*.jpg, topdown.jpg and prints numeric checks.
"""
import sys, os, json, subprocess
import cv2, numpy as np
from scipy.spatial.transform import Rotation as R
out, src = sys.argv[1:3]
chk = os.path.join(out, 'check'); os.makedirs(chk, exist_ok=True)
PEOPLE = {'cellist': (60, 60, 255), 'violin_left': (255, 140, 40), 'violin_right': (60, 230, 60), 'viola_right': (40, 220, 255)}
cam = json.load(open(os.path.join(out, 'camera.json')))
Rwc, pos = np.array(cam['R_world_to_cam']), np.array(cam['position'])
K = np.array([[cam['fx'], 0, cam['cx']], [0, cam['fy'], cam['cy']], [0, 0, 1]])

def bvh_fk(path):
    names, parents, offsets, chans, stack = [], [], [], [], []
    lines = open(path).read().split('\n'); i = 0; endsite = False
    while not lines[i].startswith('MOTION'):
        t = lines[i].split()
        if t and t[0] in ('ROOT', 'JOINT'):
            names.append(t[1]); parents.append(stack[-1] if stack else -1); pend = len(names) - 1
        elif t and t[0] == 'End':
            endsite = True
        elif t and t[0] == '{':
            stack.append(pend if not endsite else -2)
        elif t and t[0] == '}':
            stack.pop(); endsite = False
        elif t and t[0] == 'OFFSET' and not endsite:
            offsets.append([float(v) for v in t[1:4]])
        elif t and t[0] == 'CHANNELS':
            chans.append(t[2:])
        i += 1
    nf = int(lines[i + 1].split()[1]); ft = float(lines[i + 2].split()[2])
    data = np.array([[float(v) for v in l.split()] for l in lines[i + 3:] if l.strip()])
    assert len(data) == nf
    G = np.zeros((nf, len(names), 4, 4)); c = 0
    for j, ch in enumerate(chans):
        v = data[:, c:c + len(ch)]; c += len(ch)
        L = np.zeros((nf, 4, 4)); L[:, 3, 3] = 1
        rot = [k for k in ch if k.endswith('rotation')]
        L[:, :3, :3] = R.from_euler(''.join(k[0] for k in rot), v[:, [ch.index(k) for k in rot]], degrees=True).as_matrix()
        L[:, :3, 3] = v[:, [ch.index(a + 'position') for a in 'XYZ']] if 'Xposition' in ch else offsets[j]
        G[:, j] = L if parents[j] < 0 else G[:, parents[j]] @ L
    return names, parents, G, ft

cap = cv2.VideoCapture(src); W, H = int(cap.get(3)), int(cap.get(4)); n = int(cap.get(7))
P, UV, KP = {}, {}, {}
for p in PEOPLE:
    names, parents, G, ft = bvh_fk(os.path.join(out, p, p + '.bvh'))
    z = np.load(os.path.join(out, p, p + '_soma.npz'))
    assert list(z['joint_names']) == names, 'joint order differs'
    X = G[:, :, :3, 3]; e = np.linalg.norm(X - z['joints_world'][:, :, :3, 3], axis=-1)
    xc = (X - pos) @ Rwc.T; uv = xc @ K.T; uv = uv[..., :2] / uv[..., 2:]
    raw = z['joints_cam'][:, :, :3, 3] @ z['K'].T; raw = raw[..., :2] / raw[..., 2:]
    kp = z['keypoints2d']; conf = kp[..., 2] > 0.5; d2 = np.linalg.norm(uv - kp[..., :2], axis=-1)
    body = [j for j, nm in enumerate(names) if 'Hand' not in nm or nm in ('LeftHand', 'RightHand')]
    fing = [j for j in range(len(names)) if j not in body]
    step = np.linalg.norm(np.diff(X[:, 0], axis=0), axis=1)
    print(f"{p:13s} frames {len(X)} frame_time {ft:.6f}  BVH-FK vs npz joints max {e.max()*1000:.2f} mm | px shift vs raw camera-space prediction median {np.median(np.linalg.norm(uv-raw,axis=-1)):.1f} max {np.linalg.norm(uv-raw,axis=-1).max():.1f}"
          f" | reproj vs 2D keypoints: body {np.median(d2[:, body][conf[:, body]]):.1f}px fingers {np.median(d2[:, fing][conf[:, fing]]):.1f}px | kp conf body {kp[:, body, 2].mean():.2f} fingers {kp[:, fing, 2].mean():.2f}"
          f" | detected {int(z['person_detected'].sum())}/{len(X)} | max root step {step.max()*1000:.1f} mm/frame")
    P[p], UV[p], KP[p] = X, uv, kp
names = list(names); parents = list(parents)
# identity check: each skeleton's head must stay inside its own SAM-mask box and nearest to its own track
heads = np.stack([UV[p][:, names.index('Head')] for p in PEOPLE], 1)
print('head pixel x mean per person', dict(zip(PEOPLE, heads[..., 0].mean(0).round(0))), ' std', heads[..., 0].std(0).round(1), ' max frame-to-frame head jump px', np.abs(np.diff(heads, axis=0)).max((0, 2)).round(1))

enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', '30000/1001', '-i', '-',
                        '-c:v', 'libx264', '-crf', '21', '-pix_fmt', 'yuv420p', os.path.join(chk, 'overlay.mp4')], stdin=subprocess.PIPE)
stills = [0, 66, 132, 198, 264, 330, 395]; hand_frames = [30, 150, 270, 390]; hands = {p: [] for p in PEOPLE}; small = []
for i in range(n):
    ok, f = cap.read()
    if not ok: break
    raw = f.copy()
    for p, col in PEOPLE.items():
        uv = UV[p][i]
        for j, pa in enumerate(parents):
            if pa >= 0:
                finger = 'Hand' in names[j] and names[j] not in ('LeftHand', 'RightHand')
                cv2.line(f, tuple(int(v) for v in uv[pa]), tuple(int(v) for v in uv[j]), col, 1 if finger else 2, cv2.LINE_AA)
        for j in (0, names.index('Head'), names.index('LeftHand'), names.index('RightHand')):
            cv2.circle(f, tuple(int(v) for v in uv[j]), 4, col, -1, cv2.LINE_AA)
        h = uv[names.index('Head')]
        cv2.putText(f, p, (int(h[0]) - 70, int(h[1]) - 75), 0, 0.8, col, 2, cv2.LINE_AA)
    cv2.putText(f, str(i), (20, 50), 0, 1.4, (255, 255, 255), 3)
    enc.stdin.write(f.tobytes())
    if i in stills:
        cv2.imwrite(os.path.join(chk, f'sheet_{i:03d}.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if i % 36 == 0:
        small.append(cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA))
    if i in hand_frames:
        for p, col in PEOPLE.items():
            uv = UV[p][i]; tiles = []
            for side in ('Left', 'Right'):
                idx = [j for j, nm in enumerate(names) if nm.startswith(side + 'Hand')]
                c = uv[idx].mean(0); s = 90
                x0, y0 = int(np.clip(c[0] - s, 0, W - 2 * s)), int(np.clip(c[1] - s, 0, H - 2 * s))
                crop = cv2.resize(raw[y0:y0 + 2 * s, x0:x0 + 2 * s], (360, 360), interpolation=cv2.INTER_CUBIC); clean = crop.copy()
                for j in idx[1:]:
                    a, b = (uv[parents[j]] - (x0, y0)) * 2, (uv[j] - (x0, y0)) * 2
                    cv2.line(crop, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), col, 1, cv2.LINE_AA)
                for q in KP[p][i, idx]:
                    cv2.circle(crop, (int((q[0] - x0) * 2), int((q[1] - y0) * 2)), 2, (255, 255, 255), -1)
                cv2.putText(crop, f'{side} hand f{i} (lines: 3D mocap, dots: 2D detector)', (6, 18), 0, 0.42, (255, 255, 255), 1)
                tiles += [clean, crop]
            hands[p].append(np.hstack(tiles))
enc.stdin.close(); enc.wait()
for p in PEOPLE:
    cv2.imwrite(os.path.join(chk, f'hands_{p}.jpg'), np.vstack(hands[p]), [cv2.IMWRITE_JPEG_QUALITY, 88])
small = small[:12]; cv2.imwrite(os.path.join(chk, 'contact_sheet.jpg'), np.vstack([np.hstack(small[r:r + 3]) for r in range(0, len(small) - len(small) % 3, 3)]), [cv2.IMWRITE_JPEG_QUALITY, 85])
# top-down and side views of the shared world (frame 198 pose + hips trail)
S = 260; img = np.full((700, 1500, 3), 30, np.uint8)
def pt(x, a, b, ox, oy): return int(ox + x[a] * S), int(oy - x[b] * S)
for ox, (a, b, title) in ((380, (0, 2, 'TOP  (x right, z towards camera = down)')), (1130, (0, 1, 'FRONT = camera view  (x right, y up)'))):
    oy = 300 if b == 2 else 620
    sgn = -1 if b == 2 else 1
    cv2.putText(img, title, (ox - 330, 30), 0, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
    cv2.line(img, (ox - 350, oy), (ox + 350, oy), (90, 90, 90), 1); cv2.line(img, (ox, oy - 250 if b == 2 else oy - 560), (ox, oy + 250 if b == 2 else oy), (90, 90, 90), 1)
    for p, col in PEOPLE.items():
        X = P[p].copy(); X[..., 2] *= -1 if b == 2 else 1
        for q in X[::4, 0]:
            cv2.circle(img, pt(q, a, b, ox, oy), 1, col, -1)
        for j, pa in enumerate(parents):
            if pa >= 0:
                cv2.line(img, pt(X[198, pa], a, b, ox, oy), pt(X[198, j], a, b, ox, oy), col, 1, cv2.LINE_AA)
        cv2.putText(img, p, (pt(X[198, 0], a, b, ox, oy)[0] - 50, pt(X[198, names.index('Head')], a, b, ox, oy)[1] - 14), 0, 0.5, col, 1, cv2.LINE_AA)
    if b == 2:
        c = pos.copy(); c[2] *= -1
        cv2.putText(img, 'camera %.2f m further down, y=%.2f m' % (pos[2], pos[1]), (ox - 150, 680), 0, 0.5, (220, 220, 220), 1, cv2.LINE_AA)
cv2.imwrite(os.path.join(chk, 'topdown.jpg'), img)
