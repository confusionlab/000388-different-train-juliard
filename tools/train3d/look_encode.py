# Look development for the 3D quartet, step 3: the baked light and the masks as web assets.
#   python tools/train3d/look_encode.py [--work T:/dt-work/lookdev] [--out public/train/quartet3d/look] [--no-ktx] [--preview]
# From look_bake.py's .npy files (and look_masks.py's masks):
#   * per player an SH9 of the coach's light at the chest (from the panorama, in three.js coach axes), stored so that
#       B(n) = c0 + c1 y + c2 z + c3 x + c4 xy + c5 yz + c6 (3 z^2 - 1) + c7 xz + c8 (x^2 - y^2)   is irradiance / pi;
#   * per player and part a transfer map in UV0:  V = mean over the baked frames of (path-traced irradiance / pi)
#       divided by the mean of B(n) at the baked normals. At run time the light on a texel is V(uv) * B(current normal):
#       shadows, occlusion, bounce colour and the place in the coach come from the path tracer, the response to motion
#       from the normal. RGB = sRGB(V / vmax), A = ambient occlusion (for the specular);
#   * masks: m1 (R skin, G hair, B eye opening, A thinness), m2 (R lips, G sheer, B gloss, A brows); the grafted hands
#     (hand_graft.py) have their own: <person>_hands_m1 / _m2 and a transfer map <person>_hands_lm (part 'hands');
#   * <person>_hi.ktx2: the 4K base colour of face, hands and hair as packed tiles (see hi_tiles);
#   * the players' shadow on the coach: ratio of the coach lightmap with and without the players (near seats, near shell);
#   * look.json: SH, vmax, eyes, files.
import sys, os, json, subprocess, glob
import numpy as np
import cv2

def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
WORK = arg('--work', 'T:/dt-work/lookdev')
OUT = arg('--out', os.path.join(ROOT, 'public', 'train', 'quartet3d', 'look'))
BAKE, TEX = arg('--bake-dir', f'{WORK}/bake'), f'{WORK}/tex'
PANO = BAKE if os.path.exists(f'{BAKE}/pano_cellist.exr') else f'{WORK}/bake'      # the light field's panoramas (each lighting has its own)
PNG = f'{WORK}/png'
os.makedirs(OUT, exist_ok=True); os.makedirs(PNG, exist_ok=True)
PEOPLE = ['cellist', 'violin_left', 'viola_right', 'violin_right']
PARTS = ['body', 'instrument', 'bow', 'hands']          # hands: the grafted hands' own slot (hand_graft.py), own UV space
VMAX = 3.0
M1_SIZE = int(arg('--m1', '1024'))
# --preset warm|noir : which lighting the --bake-dir was baked under (look_bake.py --light); look.json collects them


def read_exr(path):
    import OpenEXR
    with OpenEXR.File(path) as f:
        ch = f.channels()
        k = 'RGBA' if 'RGBA' in ch else 'RGB'
        return np.asarray(ch[k].pixels, np.float32)[..., :3]


def srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def sh_basis(d):
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    return np.stack([0.282095 * np.ones_like(x), 0.488603 * y, 0.488603 * z, 0.488603 * x, 1.092548 * x * y, 1.092548 * y * z,
                     0.315392 * (3 * z * z - 1), 1.092548 * x * z, 0.546274 * (x * x - y * y)], -1)


def sh_from_pano(path):
    """Coefficients c[9][3] with B(n) = sum c_i * poly_i(n) = irradiance / pi, n in three.js coach axes."""
    img = read_exr(path)
    h, w = img.shape[:2]
    v = 1 - (np.arange(h) + 0.5) / h; u = (np.arange(w) + 0.5) / w
    lat = (v - 0.5) * np.pi; lon = (u - 0.5) * 2 * np.pi
    # the panorama camera of build_coach.py / look_bake.py: image centre = +x; the page reads it as
    # uv = (atan(z, x) / 2pi + 0.5, asin(y) / pi + 0.5)
    d = np.stack([np.cos(lat)[:, None] * np.cos(lon)[None], np.sin(lat)[:, None] * np.ones(w)[None], np.cos(lat)[:, None] * np.sin(lon)[None]], -1)
    dw = (np.cos(lat) * (np.pi / h) * (2 * np.pi / w))[:, None]
    Y = sh_basis(d)
    L = np.einsum('hwc,hwk,hw->kc', np.minimum(img, 50.0), Y, np.broadcast_to(dw, (h, w)))
    A = np.array([np.pi, 2 * np.pi / 3, 2 * np.pi / 3, 2 * np.pi / 3, np.pi / 4, np.pi / 4, np.pi / 4, np.pi / 4, np.pi / 4])
    K = np.array([0.282095, 0.488603, 0.488603, 0.488603, 1.092548, 1.092548, 0.315392, 1.092548, 0.546274])
    return L * (A * K / np.pi)[:, None]


def sh_eval(c, n):
    x, y, z = n[..., 0], n[..., 1], n[..., 2]
    P = np.stack([np.ones_like(x), y, z, x, x * y, y * z, 3 * z * z - 1, x * z, x * x - y * y], -1)
    return np.maximum(P @ c, 1e-4)


def push_pull(img, valid):
    """Fill everything outside the UV islands from the islands (pyramid push-pull), so mip levels never pull in black."""
    w = valid.astype(np.float32)
    c = img * (w[..., None] if img.ndim == 3 else w)
    levels = [(c, w)]
    while min(levels[-1][0].shape[:2]) > 1:
        c0, w0 = levels[-1]
        c1 = cv2.resize(c0, (max(1, c0.shape[1] // 2), max(1, c0.shape[0] // 2)), interpolation=cv2.INTER_AREA)
        w1 = cv2.resize(w0, (max(1, w0.shape[1] // 2), max(1, w0.shape[0] // 2)), interpolation=cv2.INTER_AREA)
        levels.append((c1, w1))
    cu, wu = levels[-1]
    cu = cu / np.maximum(wu[..., None] if cu.ndim == 3 else wu, 1e-6)
    for c0, w0 in reversed(levels[:-1]):
        up = cv2.resize(cu, (c0.shape[1], c0.shape[0]), interpolation=cv2.INTER_LINEAR)
        if up.ndim < c0.ndim: up = up[..., None]
        wc = w0[..., None] if c0.ndim == 3 else w0
        a = np.clip(wc * 4, 0, 1)
        cu = (c0 / np.maximum(wc, 1e-6)) * a + up * (1 - a)
    return cu


def denoise(img):
    try:
        import oidn
    except ImportError:
        return cv2.bilateralFilter(img, 5, 0.1, 2)
    h, w = img.shape[:2]
    src = np.ascontiguousarray(img, dtype=np.float32); dst = np.zeros_like(src)
    dev = oidn.NewDevice(); oidn.CommitDevice(dev)
    f = oidn.NewFilter(dev, 'RTLightmap')
    oidn.SetSharedFilterImage(f, 'color', src, oidn.FORMAT_FLOAT3, w, h)
    oidn.SetSharedFilterImage(f, 'output', dst, oidn.FORMAT_FLOAT3, w, h)
    oidn.CommitFilter(f); oidn.ExecuteFilter(f)
    oidn.ReleaseFilter(f); oidn.ReleaseDevice(dev)
    return dst


def hi_tiles(person, G=32, T=128, GUT=4, N=15, SIZE=2048):
    """The 4K base colour where a close look goes (the GLBs carry it at 2K): the atlas is cut into G x G tiles, the tiles
    with face, then hands, then hair are packed (with a gutter of real neighbours) into one SIZE^2 texture; look.json
    lists them and the shader looks a tile up through a small indirection texture. R face, G hair, B hands in the region mask."""
    src = cv2.imread(f'{TEX}/{person}_body_albedo.png'); reg = cv2.imread(f'{TEX}/{person}_region.png')
    if src is None or reg is None or src.shape[0] != G * T: return None
    t = reg.shape[0] // G
    count = lambda ch: (reg[..., ch] > 0).reshape(G, t, G, t).sum((1, 3))
    face, hair, hands = count(2), count(1), count(0)
    order = []
    for c, thr in ((face, 12), (hands, 12), (hair, 40)):
        ty, tx = np.nonzero(c > thr)
        rank = np.argsort(-c[ty, tx])
        order += [(int(tx[i]), int(ty[i])) for i in rank if (int(tx[i]), int(ty[i])) not in order]
    order = order[:N * N]
    SL = T + 2 * GUT
    pad = cv2.copyMakeBorder(src, GUT, GUT, GUT, GUT, cv2.BORDER_REPLICATE)
    atlas = np.zeros((SIZE, SIZE, 3), np.uint8)
    tiles = []
    for i, (tx, ty) in enumerate(order):
        sx, sy = i % N, i // N
        atlas[sy * SL:(sy + 1) * SL, sx * SL:(sx + 1) * SL] = pad[ty * T:ty * T + SL, tx * T:tx * T + SL]
        tiles.append([tx, ty, sx, sy])
    filled = atlas[:((len(order) - 1) // N + 1) * SL]
    atlas[atlas.sum(-1) == 0] = filled.reshape(-1, 3).mean(0).astype(np.uint8)      # (unused slots: flat, cheap to compress)
    png = f'{PNG}/{person}_hi.png'
    cv2.imwrite(png, atlas)
    if '--no-masks' not in sys.argv: jobs.append((png, f'{OUT}/{person}_hi.ktx2', True, True))
    print('  4K tiles', person, len(order), 'of', N * N, 'slots: face', int((face > 12).sum()), 'hands', int((hands > 12).sum()), 'hair', int((hair > 40).sum()), flush=True)
    return dict(file=f'{person}_hi.ktx2', grid=G, tile=T, gutter=GUT, slot=SL, atlas=SIZE, tiles=tiles)


PRESET = arg('--preset', 'warm')
SUB = '' if PRESET == 'warm' else PRESET + '/'          # warm files sit in the look folder itself, other presets in a sub-folder
os.makedirs(f'{OUT}/{SUB}', exist_ok=True); os.makedirs(f'{PNG}/{SUB}', exist_ok=True)
jobs = []          # (png, ktx2, srgb?, clamp?)
meta_path = f'{OUT}/look.json'
meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
if meta.get('version') != 2: meta = {}
meta.update(version=2, exposure=4.0, vmax=VMAX, note='see tools/train3d/look_encode.py; presets: the lighting each look was baked under')
meta.setdefault('players', {}); meta.setdefault('presets', {})
pre = meta['presets'][PRESET] = dict(players={}, coach_shadow={})
stats = []
for person in PEOPLE:
    sh = sh_from_pano(f'{PANO}/pano_{person}.exr')
    ax = {'+x': (1, 0, 0), '-x': (-1, 0, 0), '+y': (0, 1, 0), '-y': (0, -1, 0), '+z window': (0, 0, 1), '-z aisle': (0, 0, -1)}
    print(person, 'B(n):', {k: round(float(sh_eval(sh, np.array(v, np.float32)).mean()), 4) for k, v in ax.items()}, flush=True)
    info = dict(sh=[[round(float(v), 5) for v in row] for row in sh], parts={})
    for part in PARTS:
        files = sorted(glob.glob(f'{BAKE}/{person}_{part}_irr_*.npy'))
        files = [f for f in files if os.path.exists(f.replace('_irr_', '_ao_')) and os.path.exists(f.replace('_irr_', '_nrm_'))]
        if not files: continue
        frames = [os.path.basename(f)[:-4].rsplit('_', 1)[1] for f in files]   # any number of digits
        irr = np.mean([np.load(f).astype(np.float32) for f in files], 0)
        ao = np.mean([np.load(f'{BAKE}/{person}_{part}_ao_{k}.npy').astype(np.float32) for k in frames], 0).mean(-1)
        nrm = [np.load(f'{BAKE}/{person}_{part}_nrm_{k}.npy').astype(np.float32) for k in frames]
        valid = np.abs(nrm[0]).sum(-1) > 0.5
        den = np.zeros_like(irr)
        for n in nrm:
            n = n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-6)
            den += sh_eval(sh, n) / len(nrm)
        irr = np.maximum(denoise(push_pull(irr, valid)), 0)
        V = irr / np.maximum(den, 1e-3)
        V[~valid] = 0
        stats.append(V[valid].mean(-1))
        V = push_pull(np.minimum(V, VMAX * 1.5), valid)
        ao = push_pull(ao, valid)
        if part == 'hands':
            # the bake poses are the captured clip's; procedural fingers move differently, so the hands keep only the broad
            # baked light (which side of the coach, shade of the seat and the body): per hand a heavy blur with a little of
            # the detail, darkness and occlusion floored
            h_ = V.shape[1] // 2 if V.shape[1] == 2 * V.shape[0] else V.shape[1]
            sig = V.shape[0] / 40.0
            for a_, b_ in ((0, h_), (h_, V.shape[1])):
                vb = cv2.GaussianBlur(V[:, a_:b_], (0, 0), sig); ab = cv2.GaussianBlur(ao[:, a_:b_], (0, 0), sig)
                vh = 0.3 * V[:, a_:b_] + 0.7 * vb
                V[:, a_:b_] = np.maximum(vh, 0.55 * vb + 0.1 * np.median(vb[valid[:, a_:b_]]))
                ao[:, a_:b_] = np.maximum(0.3 * ao[:, a_:b_] + 0.7 * ab, 0.6)
            if V.shape[0] > 512:                                         # (smooth now: half the size is plenty)
                V = cv2.resize(V, (V.shape[1] // 2, V.shape[0] // 2), interpolation=cv2.INTER_AREA)
                ao = cv2.resize(ao, (ao.shape[1] // 2, ao.shape[0] // 2), interpolation=cv2.INTER_AREA)
                valid = cv2.resize(valid.astype(np.uint8), (valid.shape[1] // 2, valid.shape[0] // 2), interpolation=cv2.INTER_NEAREST) > 0
        rgba = np.concatenate([srgb(V[..., ::-1] / VMAX), np.clip(ao, 0, 1)[..., None]], -1)
        png = f'{PNG}/{SUB}{person}_{part}_lm.png'
        cv2.imwrite(png, (rgba * 255 + 0.5).astype(np.uint8))
        jobs.append((png, f'{OUT}/{SUB}{person}_{part}_lm.ktx2', True, True))
        info['parts'][part] = dict(lm=f'{SUB}{person}_{part}_lm.ktx2', size=int(V.shape[0]), frames=[int(k) for k in frames])
        print('  ', part, V.shape[0], 'frames', len(frames), 'V mean %.3f p99 %.3f  ao %.3f' % (V[valid].mean(), np.percentile(V[valid], 99), ao[valid].mean()), flush=True)
        if '--preview' in sys.argv:
            cv2.imwrite(f'{WORK}/shots/lm_{PRESET}_{person}_{part}.jpg', (rgba[..., :3] * 255).astype(np.uint8))
    pre['players'][person] = info
    # masks and eyes do not depend on the lighting
    m1 = cv2.imread(f'{TEX}/{person}_m1.png', cv2.IMREAD_UNCHANGED)
    if m1 is not None and (PRESET == 'warm' or person not in meta['players']):
        tf = sorted(glob.glob(f'{WORK}/bake/{person}_body_thick_*.npy'))
        if tf:
            t = np.load(tf[0]).astype(np.float32).mean(-1)
            nv = np.abs(np.load(tf[0].replace('thick', 'nrm')).astype(np.float32)).sum(-1) > 0.5
            thin = push_pull(np.clip(1 - t, 0, 1), nv)
            thin = cv2.GaussianBlur(thin, (0, 0), 1.2)
            m1[..., 3] = (np.clip(cv2.resize(thin, (m1.shape[1], m1.shape[0]), interpolation=cv2.INTER_LINEAR), 0, 1) * 255).astype(np.uint8)
        if m1.shape[0] != M1_SIZE: m1 = cv2.resize(m1, (M1_SIZE, M1_SIZE), interpolation=cv2.INTER_AREA)
        cv2.imwrite(f'{PNG}/{person}_m1.png', m1)
        m2 = cv2.resize(cv2.imread(f'{TEX}/{person}_m2.png', cv2.IMREAD_UNCHANGED), (1024, 1024), interpolation=cv2.INTER_AREA)
        cv2.imwrite(f'{PNG}/{person}_m2.png', m2)
        if '--no-masks' not in sys.argv:
            jobs += [(f'{PNG}/{person}_m1.png', f'{OUT}/{person}_m1.ktx2', False, True), (f'{PNG}/{person}_m2.png', f'{OUT}/{person}_m2.ktx2', False, True)]
        ej = json.load(open(f'{TEX}/{person}_eyes.json'))
        meta['players'][person] = dict(m1=f'{person}_m1.ktx2', m2=f'{person}_m2.ktx2', eyes=ej['eyes'], lid_colour=ej.get('lid_colour'))
        hi = hi_tiles(person)
        if hi: meta['players'][person]['hi'] = hi
        # the grafted hands (hand_graft.py): their own side-car masks in their own UV space (m1: skin, A = thinness from the
        # bake; m2: B = nail gloss)
        hm1 = cv2.imread(f'{TEX}/{person}_hands_m1.png', cv2.IMREAD_UNCHANGED)
        if hm1 is not None:
            tf = sorted(glob.glob(f'{WORK}/bake/{person}_hands_thick_*.npy'))
            if tf and os.path.exists(tf[0].replace('thick', 'nrm')):
                t = np.load(tf[0]).astype(np.float32).mean(-1)
                nv = np.abs(np.load(tf[0].replace('thick', 'nrm')).astype(np.float32)).sum(-1) > 0.5
                if t.shape[1] == 2 * t.shape[0]:                         # (one half per hand, look_bake.py: average them)
                    h_ = t.shape[1] // 2; w_ = nv.astype(np.float32)
                    t = (t[:, :h_] * w_[:, :h_] + t[:, h_:] * w_[:, h_:]) / np.maximum(w_[:, :h_] + w_[:, h_:], 1e-6)
                    nv = nv[:, :h_] | nv[:, h_:]
                thin = cv2.GaussianBlur(push_pull(np.clip(1 - t, 0, 1), nv), (0, 0), 1.2)
                hm1[..., 3] = (np.clip(cv2.resize(thin, (hm1.shape[1], hm1.shape[0]), interpolation=cv2.INTER_LINEAR), 0, 1) * 255).astype(np.uint8)
            cv2.imwrite(f'{PNG}/{person}_hands_m1.png', hm1)
            cv2.imwrite(f'{PNG}/{person}_hands_m2.png', cv2.imread(f'{TEX}/{person}_hands_m2.png', cv2.IMREAD_UNCHANGED))
            if '--no-masks' not in sys.argv:
                jobs += [(f'{PNG}/{person}_hands_m1.png', f'{OUT}/{person}_hands_m1.ktx2', False, True), (f'{PNG}/{person}_hands_m2.png', f'{OUT}/{person}_hands_m2.ktx2', False, True)]
            meta['players'][person]['hands'] = dict(m1=f'{person}_hands_m1.ktx2', m2=f'{person}_hands_m2.ktx2')
allv = np.concatenate(stats)
print('V over everything: mean %.3f p99.9 %.3f (vmax %.1f)' % (allv.mean(), np.percentile(allv, 99.9), VMAX), flush=True)

# the players' shadow on the coach: lightmap with the players / without
for g in ('S1', 'N', 'S2'):
    wf = sorted(glob.glob(f'{BAKE}/coach_{g}_with_*.npy'))
    if not wf or not os.path.exists(f'{BAKE}/coach_{g}_without.npy'): continue
    without = np.load(f'{BAKE}/coach_{g}_without.npy').astype(np.float32)
    valid = without.sum(-1) > 1e-6
    a = denoise(push_pull(np.mean([np.load(f).astype(np.float32) for f in wf], 0), valid))
    b = denoise(push_pull(without, valid))
    floor_ = max(float(np.percentile(b.mean(-1)[valid], 20)) * 0.05, 1e-5)       # in the dark the ratio is noise: fade to 1
    ratio = np.clip((a.mean(-1) + floor_) / (b.mean(-1) + floor_), 0, 1.25)
    ratio[np.abs(ratio - 1) < 0.02] = 1.0                       # sampling noise far from the players
    ratio = cv2.GaussianBlur(push_pull(ratio, valid), (0, 0), 0.7)
    png = f'{PNG}/{SUB}coach_shadow_{g}.png'
    cv2.imwrite(png, (np.clip(ratio / 1.25, 0, 1) * 255 + 0.5).astype(np.uint8))
    jobs.append((png, f'{OUT}/{SUB}coach_shadow_{g}.ktx2', False, True))
    pre['coach_shadow']['Coach_' + g] = dict(file=f'{SUB}coach_shadow_{g}.ktx2', scale=1.25)
    print('coach shadow', g, without.shape[0], 'mean ratio %.3f min %.3f' % (ratio[valid].mean(), ratio[valid].min()), flush=True)

# a preset with its own lighting brings its own coach lightmaps (as encode_lightmap.py makes the coach's) and reflection probe
if PRESET != 'warm':
    CW = os.path.join(ROOT, '.work', 'train3d')
    data = {}
    for g in ('S1', 'S2', 'N', 'B1', 'B2'):
        f = f'{BAKE}/coach_{g}_without.npy'
        if not os.path.exists(f): continue
        lm = np.load(f).astype(np.float32)
        gr = np.load(f'{CW}/grime_{g}.npy').astype(np.float32)
        gr = cv2.resize(gr, (lm.shape[1], lm.shape[0]), interpolation=cv2.INTER_AREA)
        valid = gr.sum(-1) > 1e-4
        den = np.maximum(denoise(push_pull(lm, valid)), 0) * np.clip(push_pull(gr, valid) * 2.0, 0, 2.0)
        data[g] = (den, valid)
    if data:
        lum = np.concatenate([d.mean(-1)[v] for d, v in data.values()])
        lmax = float(np.percentile(lum, 99.9)) * 1.1
        pre['coach'] = dict(lmax=round(lmax, 5), lightmaps={})
        for g, (den, valid) in data.items():
            png = f'{PNG}/{SUB}coach_lm_{g}.png'
            cv2.imwrite(png, (srgb(den[..., ::-1] / lmax) * 255 + 0.5).astype(np.uint8))
            jobs.append((png, f'{OUT}/{SUB}coach_lm_{g}.ktx2', True, True))
            pre['coach']['lightmaps']['Coach_' + g] = f'{SUB}coach_lm_{g}.ktx2'
            print('coach lightmap', g, den.shape[0], 'mean %.4f' % den[valid].mean(), flush=True)
        if os.path.exists(f'{BAKE}/probe.exr'):
            import OpenEXR
            pr = read_exr(f'{BAKE}/probe.exr')
            knee = float(np.percentile(pr.mean(-1), 60)) * 12.0
            l = pr.max(-1, keepdims=True)
            pr = pr * np.where(l > knee, (knee + (l - knee) / (1 + (l - knee) / (2 * knee))) / np.maximum(l, 1e-6), 1.0)
            pr = cv2.resize(pr, (512, 256), interpolation=cv2.INTER_AREA)
            with OpenEXR.File({'compression': OpenEXR.ZIP_COMPRESSION, 'type': OpenEXR.scanlineimage}, {'RGB': np.ascontiguousarray(pr).astype(np.float16)}) as f:
                f.write(f'{OUT}/{SUB}probe.exr')
            pre['coach']['probe'] = f'{SUB}probe.exr'
            print('probe', pr.shape, 'mean %.4f knee %.3f' % (pr.mean(), knee), flush=True)


def detail_texture(n=256):
    """Tiling detail normals: RG = a plain weave (cloth), BA = pores and fine wrinkles (skin)."""
    y, x = np.mgrid[0:n, 0:n].astype(np.float32) / n
    def wblur(a, sig):      # Gaussian blur that wraps (the texture tiles)
        return cv2.GaussianBlur(np.tile(a, (3, 3)), (0, 0), sig)[n:2 * n, n:2 * n]
    N = 24
    cx, cy = np.floor(x * N), np.floor(y * N)
    over = ((cx + cy) % 2) < 1
    warp = np.abs(np.sin(np.pi * x * N)) ** 0.7 * (0.55 + 0.45 * np.cos(2 * np.pi * (y * N - 0.5)) * 0.5)
    weft = np.abs(np.sin(np.pi * y * N)) ** 0.7 * (0.55 + 0.45 * np.cos(2 * np.pi * (x * N - 0.5)) * 0.5)
    h = np.where(over, warp, weft)
    rng = np.random.RandomState(3)
    h += wblur(rng.rand(n, n).astype(np.float32), 0.7) * 0.35    # fibres
    def nrm(h, k):
        gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * k; gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * k
        l = np.sqrt(gx * gx + gy * gy + 1)
        return -gx / l, -gy / l
    wx, wy = nrm(h, 1.6)
    p = np.zeros((n, n), np.float32)
    for _ in range(900):                                             # pores: small pits
        px_, py_ = rng.randint(0, n, 2); r = rng.uniform(0.8, 1.8)
        yy, xx = np.mgrid[-4:5, -4:5]
        d = np.exp(-(xx * xx + yy * yy) / (2 * r * r)) * rng.uniform(0.4, 1.0)
        p[(py_ + yy) % n, (px_ + xx) % n] -= d
    lines = wblur(rng.rand(n, n).astype(np.float32), 2.5)
    p += (np.abs(lines - lines.mean()) < 0.004) * -0.8               # fine creases between the pores
    p = wblur(p, 0.6)
    sx, sy = nrm(p, 1.4)
    img = np.stack([sx, wy, wx, sy], -1) * 0.5 + 0.5                 # OpenCV order B G R A  ->  R = weave x, G = weave y, B = pore x, A = pore y
    cv2.imwrite(f'{PNG}/detail.png', (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8))
    jobs.append((f'{PNG}/detail.png', f'{OUT}/detail.ktx2', False, False))
    meta['detail'] = 'detail.ktx2'

detail_texture()
json.dump(meta, open(f'{OUT}/look.json', 'w'), indent=1)
if '--masks-only' in sys.argv: jobs = [j for j in jobs if j[1].endswith(('_m1.ktx2', '_m2.ktx2', '_hi.ktx2'))]
if '--only-hands' in sys.argv: jobs = [j for j in jobs if '_hands_' in os.path.basename(j[1])]      # (look.json is still rewritten in full)      # (look.json is still rewritten in full)
if '--no-ktx' not in sys.argv:
    # (coach_ktx2.cjs: --clamp is a global switch, so tiling textures go in their own run)
    r = None
    for clamp in (True, False):
        args = ['node', os.path.join(HERE, 'coach_ktx2.cjs')] + (['--clamp'] if clamp else [])
        for png, ktx, s, c in jobs:
            if c == clamp: args += ['--srgb' if s else '--linear', '--rdo', '1.0', png, ktx]
        r2 = subprocess.run(args, capture_output=True, text=True)
        r = r2 if r is None else subprocess.CompletedProcess(args, 0, r.stdout + r2.stdout, r.stderr + r2.stderr)
    print('\n'.join(l for l in r.stdout.splitlines() if ' MB in ' in l or 'failed' in l), r.stderr[-400:])
    print('total MB', round(sum(os.path.getsize(j[1]) for j in jobs) / 1e6, 2))
