# Look development for the 3D quartet, step 2b: material masks for each character, in UV0 space (side-car textures:
# the characters have one mesh and one texture for skin, hair, eyes, clothes and shoes).
#   python tools/train3d/look_masks.py [--work T:/dt-work/lookdev] [--person P] [--size 2048] [--debug]
# Needs look_dump.py's output (<work>/tex). Per character:
#   1. the UV0 atlas is rasterised: per texel the triangle, its rest position and its dominant bone;
#   2. the head: a face-parsing network (SegFormer, jonathandinu/face-parsing, public weights) labels the unlit head
#      renders (19 directions); the UV render of the same view carries every label back to its texel; texels vote;
#      texels no view saw take the label of the nearest labelled texel (in 3D);
#   3. the body: skin by colour where the bones say it can be skin (hands, legs, neck); shoes; the cellist's sheer sleeves;
#   4. eyes: from the frontal view, each eye's opening (two parabolas in a frame on the eyeball), the iris place and colour
#      -> the real-time shader draws iris, pupil, limbal ring and the wet highlight procedurally in the rest pose.
# Output: <work>/tex/<person>_m1.png  R skin, G hair, B eye opening, A (thinness, added by look_encode.py)
#         <work>/tex/<person>_m2.png  R lips, G sheer sleeve, B gloss (shoes, pearls, buttons), A brows / lashes
#         <work>/tex/<person>_region.png  R face, G hair, B hands (for the 4K tiles)
#         <work>/tex/<person>_eyes.json
import sys, os, json
os.environ['OPENCV_IO_ENABLE_OPENEXR'] = '1'
os.environ.setdefault('HF_HOME', 'T:/dt-work/hf_cache')
import cv2
import numpy as np
from scipy.spatial import cKDTree

def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
WORK = arg('--work', 'T:/dt-work/lookdev')
PEOPLE = [arg('--person')] if arg('--person') else ['cellist', 'violin_left', 'viola_right', 'violin_right']
S = int(arg('--size', '2048'))
DEBUG = '--debug' in sys.argv
TEX = f'{WORK}/tex'
NV = 19


def read_exr(path):
    """RGBA float image, channels in R, G, B, A order."""
    if not os.path.exists(path): return None
    import OpenEXR
    with OpenEXR.File(path) as f:
        ch = f.channels()
        if 'RGBA' in ch: return np.asarray(ch['RGBA'].pixels, np.float32)
        if 'RGB' in ch:
            a = np.asarray(ch['RGB'].pixels, np.float32)
            return np.concatenate([a, np.ones_like(a[..., :1])], -1)
        return np.stack([np.asarray(ch[k].pixels, np.float32) for k in 'RGBA'], -1)


def raster(mesh):
    """Per texel: triangle index (-1 = empty) and the rest position."""
    tri_uv = mesh['tri_uv'].astype(np.float64)
    ids = np.full((S, S), -1, np.int32)
    px = tri_uv.copy(); px[..., 0] *= S; px[..., 1] = (1 - px[..., 1]) * S
    pts = np.round(px * 16).astype(np.int32)
    for t in range(len(pts)):
        cv2.fillConvexPoly(ids, pts[t], int(t), lineType=cv2.LINE_8, shift=4)
    yy, xx = np.nonzero(ids >= 0)
    t = ids[yy, xx]
    a, b, c = px[t, 0], px[t, 1], px[t, 2]
    p = np.stack([xx + 0.5, yy + 0.5], 1)
    v0, v1, v2 = b - a, c - a, p - a
    d = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    d = np.where(np.abs(d) < 1e-9, 1e-9, d)
    w1 = np.clip((v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / d, 0, 1)
    w2 = np.clip((v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / d, 0, 1)
    w0 = np.clip(1 - w1 - w2, 0, 1)
    tv = mesh['tri_verts'][t]
    P = mesh['pos']
    pos = np.zeros((S, S, 3), np.float32)
    pos[yy, xx] = P[tv[:, 0]] * w0[:, None] + P[tv[:, 1]] * w1[:, None] + P[tv[:, 2]] * w2[:, None]
    return ids, pos


_parser = None
def parse_faces(images):
    """19-class face parsing (CelebAMask-HQ labels) of BGR images -> label maps at the image size."""
    global _parser
    import torch
    from transformers import SegformerImageProcessor, SegformerForSemanticSegmentation
    if _parser is None:
        proc = SegformerImageProcessor.from_pretrained('jonathandinu/face-parsing')
        model = SegformerForSemanticSegmentation.from_pretrained('jonathandinu/face-parsing').eval()
        _parser = (proc, model)
    proc, model = _parser
    out = []
    with torch.no_grad():
        for im in images:
            x = proc(images=cv2.cvtColor(im, cv2.COLOR_BGR2RGB), return_tensors='pt')
            lg = model(**x).logits
            lg = torch.nn.functional.interpolate(lg, size=im.shape[:2], mode='bilinear', align_corners=False)
            out.append(lg.softmax(1)[0].numpy())
    return out, model.config.id2label


def fill(img, valid, iters=12):
    """Push values from valid texels into the gaps between UV islands (img: H x W or H x W x C)."""
    w = valid.astype(np.float32)
    wc = w if img.ndim == 2 else w[..., None]
    out = img * wc
    for _ in range(iters):
        b = cv2.blur(out, (3, 3)); bw = cv2.blur(w, (3, 3))
        new = (w == 0) & (bw > 0)
        if not new.any(): break
        out[new] = b[new] / (bw[new] if img.ndim == 2 else bw[new][:, None]); w[new] = 1
    return out


def person_masks(person):
    mesh = dict(np.load(f'{TEX}/{person}_mesh.npz'))
    ids, pos = raster(mesh)
    used = ids >= 0
    groups = [str(g) for g in mesh['groups']]
    tri_top = mesh['top'][mesh['tri_verts']]                   # dominant bone of each corner
    bone_of = np.array([g.replace('mixamorig:', '') for g in groups])
    tb = np.full((S, S), '', dtype=object)
    tb[used] = bone_of[tri_top[ids[used], 0]]
    def bones(*prefixes):
        m = np.zeros((S, S), bool)
        for g in set(bone_of):
            if any(g.startswith(p) for p in prefixes): m |= tb == g
        return m
    headish = bones('Head', 'Neck', 'Bone_', 'headfront')
    albedo = cv2.resize(cv2.imread(f'{TEX}/{person}_body_albedo.png'), (S, S), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    lin = np.where(albedo <= 0.04045, albedo / 12.92, ((albedo + 0.055) / 1.055) ** 2.4)
    B, G, R = lin[..., 0], lin[..., 1], lin[..., 2]
    lum = 0.2126 * R + 0.7152 * G + 0.0722 * B
    skin_col = (R - B > 0.03) & (R - G > 0.008) & (lum > 0.10) & (R > G) & (G > B * 0.95)

    # ---- the head: face parsing in view space, votes in texel space
    views = []
    for v in range(NV):
        rgb = cv2.imread(f'{TEX}/heads/{person}_{v:02d}_rgb.png', cv2.IMREAD_UNCHANGED)
        uv = read_exr(f'{TEX}/heads/{person}_{v:02d}_uv.exr')
        if rgb is None or uv is None: continue
        a = rgb[..., 3:4].astype(np.float32) / 255
        comp = (rgb[..., :3].astype(np.float32) * a + 190 * (1 - a)).astype(np.uint8)
        views.append((v, comp, uv))
    H = views[0][1].shape[0]
    c0, c1 = int(H * 0.12), int(H * 0.88)                       # the head fills the middle of the frame
    probs, id2label = parse_faces([cv2.resize(c[c0:c1, c0:c1], (640, 640), interpolation=cv2.INTER_CUBIC) for _, c, _ in views])
    labels = [id2label[i] for i in range(len(id2label))]
    L = {n: i for i, n in enumerate(labels)}
    votes = np.zeros((S, S, len(labels)), np.float32)
    for (v, comp, uv), pr in zip(views, probs):
        pr = np.stack([cv2.resize(pr[k], (c1 - c0, c1 - c0), interpolation=cv2.INTER_LINEAR) for k in range(len(labels))], -1)
        u = uv[c0:c1, c0:c1, 0]; vv = uv[c0:c1, c0:c1, 1]; al = uv[c0:c1, c0:c1, 3]
        ok = (al > 0.99) & (u > 1e-5) & (u < 1) & (vv > 1e-5) & (vv < 1)       # (zero: the unlit glasses frame)
        tx = np.clip((u[ok] * S).astype(np.int32), 0, S - 1); ty = np.clip(((1 - vv[ok]) * S).astype(np.int32), 0, S - 1)
        w = 2.0 if v in (0, 1, 11, 12, 14, 17, 18) else 1.0       # frontal views know faces best
        np.add.at(votes, (ty, tx), pr[ok] * w)
        if DEBUG:
            col = (np.random.RandomState(1).rand(len(labels), 3) * 255).astype(np.uint8)
            cv2.imwrite(f'{WORK}/shots/parse_{person}_{v:02d}.jpg', np.hstack([comp[c0:c1, c0:c1], col[pr.argmax(-1)]]))
    seen = votes.sum(-1) > 0
    lab = np.full((S, S), -1, np.int32)
    lab[seen] = votes[seen].argmax(-1)
    # the parser only knows heads: its labels count on the head and neck (and "cloth" / "background" never define a head texel)
    head_tex = used & headish
    known = head_tex & seen & ~np.isin(lab, [L['background']])
    unknown = head_tex & ~known
    if unknown.any() and known.any():
        tree = cKDTree(pos[known])
        _, nn = tree.query(pos[unknown], k=1)
        lab[unknown] = lab[known][nn]
    lab[~head_tex] = -1
    def cls(*names):
        return np.isin(lab, [L[n] for n in names if n in L])
    hair = cls('hair')
    eye = cls('l_eye', 'r_eye')
    brow = cls('l_brow', 'r_brow')
    lips = cls('u_lip', 'l_lip')
    face_skin = cls('skin', 'nose', 'l_ear', 'r_ear', 'neck', 'mouth', 'eye_g')      # (the modelled glasses are their own geometry: under them is skin)
    gloss = cls('ear_r', 'neck_l')
    # a dark texel the parser called skin is hair or a shadow line; a skin-coloured one it called hair is skin (ears, parting)
    hair |= face_skin & (lum < 0.035) & ~skin_col
    face_skin &= ~hair
    # stray votes: a few hair texels in the middle of a cheek or on a collar would each get a hair highlight
    def despeckle(mask, other, min_area):
        n, cc, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        small = np.isin(cc, np.nonzero(stats[:, cv2.CC_STAT_AREA] < min_area)[0]) & mask
        return mask & ~small, other | (small & cv2.dilate(other.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool))
    k = (S / 2048) ** 2
    hair, face_skin = despeckle(hair, face_skin, int(260 * k))
    face_skin, hair = despeckle(face_skin, hair, int(120 * k))
    skin = face_skin | lips | brow

    # ---- the body
    hands = bones('LeftHand', 'RightHand')
    arms = bones('LeftArm', 'RightArm', 'LeftForeArm', 'RightForeArm', 'LeftShoulder', 'RightShoulder')
    legs = bones('LeftUpLeg', 'RightUpLeg', 'LeftLeg', 'RightLeg')
    feet = bones('LeftFoot', 'RightFoot', 'LeftToe', 'RightToe')
    torso = bones('Spine', 'Hips')
    skin |= used & skin_col & (hands | legs | feet) & (lum > 0.16)
    skin |= used & skin_col & torso & (lum > 0.2) & (pos[..., 1] > mesh['bone_heads'][list(mesh['bone_names']).index('mixamorig:Spine2')][1])
    sheer = np.zeros((S, S), bool)
    if person == 'cellist':     # dotted sheer sleeves: skin tone under black net, painted on a puffed shell
        sheer = used & arms & ~hands & (R - B > 0.004) & (lum > 0.02)
        skin &= ~sheer
    else:
        skin |= used & skin_col & arms & (lum > 0.2)             # wrists
    shoes = used & feet & ~skin & (lum < 0.08)
    gloss |= shoes
    gloss |= used & ~skin & ~hair & (lum > 0.55) & (np.abs(R - B) < 0.08) & torso & (person == 'viola_right')   # pearls

    def soft(m, sig=0.8):
        f = fill(m.astype(np.float32), used)
        return np.clip(cv2.GaussianBlur(f, (0, 0), sig), 0, 1)
    m1 = np.stack([soft(eye, 0.6), soft(hair), soft(skin), np.zeros((S, S), np.float32)], -1)       # B G R A = eye hair skin thin
    m2 = np.stack([soft(gloss), soft(sheer), soft(lips), soft(brow)], -1)                             # B G R A = gloss sheer lips brow
    cv2.imwrite(f'{TEX}/{person}_m1.png', (m1 * 255 + 0.5).astype(np.uint8))
    cv2.imwrite(f'{TEX}/{person}_m2.png', (m2 * 255 + 0.5).astype(np.uint8))
    # where a close look goes (look_encode.py keeps the 4K base colour there): R face, G hair, B hands
    region = np.stack([used & hands & skin, used & hair, used & (face_skin | lips | brow | eye)], -1)
    cv2.imwrite(f'{TEX}/{person}_region.png', region.astype(np.uint8) * 255)
    vis = albedo * 0.35
    vis[..., 2] += 0.65 * m1[..., 2]; vis[..., 1] += 0.65 * m1[..., 1]; vis[..., 0] += 0.65 * (m1[..., 0] + m2[..., 1])
    vis[..., 1] += 0.5 * m2[..., 2]; vis[..., 2] += 0.5 * m2[..., 0]
    cv2.imwrite(f'{WORK}/shots/masks_{person}.jpg', (np.clip(cv2.resize(vis, (1024, 1024), interpolation=cv2.INTER_AREA), 0, 1) * 255).astype(np.uint8))

    # ---- eyes, from the frontal view (orthographic, so the position render is metric)
    eyes = []
    rgb0 = views[0][1]; pos0 = read_exr(f'{TEX}/heads/{person}_00_pos.exr')
    pr0 = np.stack([cv2.resize(probs[0][k], (c1 - c0, c1 - c0)) for k in range(len(labels))], -1).argmax(-1)
    P0 = pos0[c0:c1, c0:c1]; img0 = rgb0[c0:c1, c0:c1]
    # Blender world position (x, y, z) -> glTF (x, z, -y)
    bx, by, bz = P0[..., 0] - 10, P0[..., 1] - 10, P0[..., 2] - 10      # look_dump.py adds 10 m
    gx, gy, gz = bx, bz, -by
    for name in ('l_eye', 'r_eye'):
        m = (pr0 == L[name]) & (P0[..., 2] > 5)             # (not the glasses frame, which renders black)
        n, cc, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8))
        if n < 2: continue
        k = 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA]); m = cc == k
        ys, xs = np.nonzero(m)
        if len(xs) < 30: continue
        X, Y, Z = gx[m], gy[m], gz[m]
        cx, cy = float(np.median(X)), float(np.median(Y))
        # the opening: upper and lower lid as parabolas over the eye's width
        cols = np.unique(xs)
        xu, yu, yl = [], [], []
        for c in cols:
            col = ys[xs == c]
            xu.append(float(gx[col.min(), c])); yu.append(float(gy[col.min(), c])); yl.append(float(gy[col.max(), c]))
        xu = np.array(xu) - cx
        up = np.polyfit(xu, np.array(yu) - cy, 2); lo = np.polyfit(xu, np.array(yl) - cy, 2)
        half = float((xu.max() - xu.min()) / 2); mid = float((xu.max() + xu.min()) / 2)
        # the iris: the darkest part of the opening
        g = cv2.cvtColor(img0, cv2.COLOR_BGR2GRAY).astype(np.float32)
        thr = np.percentile(g[m], 35)
        dm = m & (g <= thr)
        ix, iy = float(np.median(gx[dm])), float(np.median(gy[dm]))
        zf = float(np.percentile(Z, 85))                       # the front of the eye surface
        iris_px = img0[m & (g > np.percentile(g[m], 15)) & (g <= np.percentile(g[m], 45))]
        iris = (iris_px.mean(0)[::-1] / 255).tolist() if len(iris_px) else [0.2, 0.13, 0.08]
        r = 0.012
        eyes.append(dict(name=name, centre=[cx + mid, cy, zf - r], radius=r, iris=[ix, iy, zf], iris_colour=[round(v, 3) for v in iris],
                         half_width=round(half, 5), upper=[round(float(v), 4) for v in up], lower=[round(float(v), 4) for v in lo],
                         open_centre=[cx + mid, cy]))
    # the colour of a closed lid: the skin just above the eyes
    lid = None
    if eyes:
        near = np.zeros((S, S), bool)
        for e in eyes:
            c = np.array([e['open_centre'][0], e['open_centre'][1] + 0.011, e['centre'][2] + 0.012], np.float32)
            near |= (np.linalg.norm(pos - c, axis=-1) < 0.008)
        near &= used & face_skin & ~eye & ~brow
        if near.sum() > 20: lid = [round(float(v), 4) for v in lin[near].mean(0)[::-1]]
    json.dump(dict(eyes=eyes, lid_colour=lid, labels=labels), open(f'{TEX}/{person}_eyes.json', 'w'), indent=1)
    print('  lid', lid, flush=True)
    print(person, 'skin %.3f hair %.3f eye %.4f lips %.4f sheer %.3f gloss %.3f' % tuple(float(x[used].mean()) for x in (skin, hair, eye, lips, sheer, gloss)),
          'eyes', [(e['name'], [round(v, 3) for v in e['centre']], e['half_width']) for e in eyes], flush=True)


for p in PEOPLE:
    person_masks(p)
