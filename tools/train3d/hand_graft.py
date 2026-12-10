# Blender 5.2: new hands for the four players, grafted at the wrist (after arm_lengthen.py, before the rig dump).
#   blender --background --factory-startup --python tools/train3d/hand_graft.py -- [kit|graft|all] [--person P] [--force]
#           [--assets tools/train3d/quartet3d_assets.json] [--kit T:/dt-work/quartet3d/hands_quality/kit]
#           [--masks-out T:/dt-work/lookdev/tex] [--report <json>]
# Reads quartet3d_assets.json: per player `character_arms` (arm_lengthen.py's output) -> writes `character` (what every later
# stage reads); `_hand_source` = the source asset (below), per player optional `hand_width` (radial scale of the fingers and
# the palm's thickness against the hand's own scale, default 1).
#
# Why: the Meshy characters' hands were coarse (fused "mitten" fingers, ~2.5-4.5k triangles a hand, 2-3 % of a 4K atlas,
# smeared texture) and the procedural engine now plays them note by note in close-up.
#
# Source asset: "Hand - Realistic" of Blender Studio's Human Base Meshes bundle v1.4.1 (asset licence CC0, author Dan Ulrich;
# https://download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.4.1.zip, a public download).
# A right hand with forearm, 820 quads + one multires level; its face sets separate every phalanx and the nails.
#
# kit (once, the same for every player; -> <kit>/kit.blend, kit.json, kit_maps.npz, kit_normal.png):
#   multires applied (level 1: ~3.3k quads), the forearm cut 5.5 cm above the wrist, UVs re-packed; landmarks from the face
#   sets (PIP / DIP = the boundary between phalanx sets, the tip = the farthest skin point, MCP from the middle phalanx with the
#   anatomical ratio 0.47 / 0.29 that arm_lengthen.py places the rig's joints with; thumb CMC / MCP / IP likewise; wrist = the
#   narrowest section between forearm and palm); per vertex finger / phalanx / nail labels. The skin detail is authored as a
#   height field in UV space (numpy): dorsal joint wrinkles, palmar flexion creases, palm lines, wrist creases, nail plates
#   with cuticles and folds, knuckle pads, extensor tendons and veins on the back of the hand, fingerprint ridges, fine
#   cross-hatching -> a tangent-space normal map (2048, MikkTSpace-style frame from the UV gradients, OpenGL green) and the
#   maps the albedo is composed from.
# graft (per player; -> `character`, <masks-out>/<person>_hands_m1.png / _m2.png):
#   * the kit hand (mirrored for the left) is fitted to the rig's joints, which arm_lengthen.py placed anatomically: palm by
#     an affine fit to wrist, knuckles and thumb base (thickness from the in-plane scale x hand_width), each phalanx by a
#     rotation + scale onto its bone (lengths exact, so fingertip pads stay where the rig data expects them), blended across
#     the joints;
#   * the old hand is cut at a plane across the forearm: 4 mm beyond the cuff / watch (from the look's skin mask), or 4.5 cm
#     above the wrist on a bare arm; the new forearm stub is matched to the old cross-section there (radius per angle) and
#     zipped to it with a 3 mm band, so the surface is closed (no gap, no see-through cuff);
#   * skin weights: phalanges from the labels with +-3.5 mm joint blends (MCP 6 mm), the thumb's metacarpal region and the
#     thenar blended to Thumb1, wrist blend -20 / +10 mm, the stub takes the old skin's weights at the seam;
#   * material "<person>_hands" (a second slot of the body mesh; same node layout as Meshy's: base colour, normal map,
#     metal-rough through Separate Color): albedo per player from the old hand's own skin tones (back of hand, palm,
#     forearm at the seam) with nails (bed, lunula, free edge), knuckle and fingertip redness, creases, veins and mottling;
#     roughness with glossy nails; the shared normal map. 2048 here (Unreal); quartet3d_pack.py takes 1024 / 512 for the web.
#   * look side-cars for the hands slot (the look and Unreal key on them): m1 R skin, G hair 0, B eye 0, A thin (look_encode.py
#     fills it from the bake); m2 R lips 0, G sheer 0, B gloss = nails, A brows 0.
# Bone names, finger chains and joint positions are unchanged (corrector_rigs / procplay_rigs stay valid); everything but the
# hands keeps its vertices, UVs and material.
import bpy, bmesh, sys, os, json, math, time
import numpy as np
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default
STAGE = argv[0] if argv and not argv[0].startswith('--') else 'all'
HERE = os.path.dirname(os.path.abspath(__file__))
APATH = arg('--assets', os.path.join(HERE, 'quartet3d_assets.json'))
ASSETS = json.load(open(APATH))
PEOPLE = [arg('--person')] if arg('--person') else [k for k in ASSETS if not k.startswith('_')]
KIT = arg('--kit', 'T:/dt-work/quartet3d/hands_quality/kit')
MASKS_OUT = arg('--masks-out', 'T:/dt-work/lookdev/tex')
SKIN_MASKS = arg('--skin-masks', 'T:/dt-work/lookdev/tex')          # the look's m1 (R = skin) per player, to find cuffs
HAND_SRC = ASSETS.get('_hand_source', {}).get('file', 'T:/dt-work/quartet3d/hands_quality/dl_hbm/x/human-base-meshes-bundle-v1.4.1/human_base_meshes_bundle.blend')
HAND_OBJ = ASSETS.get('_hand_source', {}).get('object', 'Hand  - Realistic')
FORCE = '--force' in argv
TEXN = 2048
T0 = time.time()
def log(*a):
    print(f'[hand_graft {time.time() - T0:6.1f}s]', *a, flush=True)
os.makedirs(KIT, exist_ok=True)

FING = ('Thumb', 'Index', 'Middle', 'Ring', 'Pinky')
# face sets of the source asset (v1.4.1): proximal / middle / distal phalanx (thumb: metacarpal region / proximal / distal)
FS = {'Thumb': (23, 22, 21), 'Index': (19, 16, 3), 'Middle': (18, 15, 4), 'Ring': (17, 14, 5), 'Pinky': (13, 12, 11)}
FS_NAIL, FS_PALM = 10, 24
SEG = (0.47, 0.29, 0.24)                # arm_lengthen.py's phalanx ratios (thumb from its CMC: 0.43 / 0.31 / 0.26)
SEG_T = (0.43, 0.31, 0.26)
Z_KEEP = 0.062                          # forearm kept above the source's wrist (m)
S_PLANE = -0.035                        # on a bare forearm the old skin is cut this far above the wrist (m)


# ----------------------------------------------------------------------------------------------------------- small helpers
def nrm(v):
    v = np.asarray(v, np.float64); n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-12)

def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)

def rot_between(a, b):
    """Minimal rotation matrix taking unit vector a to unit vector b."""
    a = nrm(a); b = nrm(b); v = np.cross(a, b); c = float(np.dot(a, b))
    if c < -0.999999:
        p = nrm(np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0]))
        return 2 * np.outer(p, p) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)

def polar_rot(M):
    U, _, Vt = np.linalg.svd(M)
    R = U @ Vt
    if np.linalg.det(R) < 0: U[:, -1] *= -1; R = U @ Vt
    return R

def blur(a, sig):
    """Separable Gaussian blur (numpy only; Blender has no scipy), reflect border."""
    if sig <= 0: return a
    r = int(sig * 3 + 1); x = np.arange(-r, r + 1); k = np.exp(-x * x / (2 * sig * sig)); k /= k.sum()
    out = a.astype(np.float32)
    for ax in (0, 1):
        pad = [(0, 0)] * out.ndim; pad[ax] = (r, r)
        p = np.pad(out, pad, mode='reflect'); acc = np.zeros_like(out)
        for i, w in enumerate(k):
            sl = [slice(None)] * out.ndim; sl[ax] = slice(i, i + out.shape[ax]); acc += w * p[tuple(sl)]
        out = acc
    return out

def push_pull(img, valid):
    """Fill texels outside the islands from the islands (pyramid push-pull), so mips and filtering never pull in black."""
    w = valid.astype(np.float32)
    c = img * (w[..., None] if img.ndim == 3 else w)
    levels = [(c, w)]
    while min(levels[-1][1].shape) > 1:
        c0, w0 = levels[-1]
        h, ww = (w0.shape[0] + 1) // 2, (w0.shape[1] + 1) // 2
        def down(x):
            x = np.pad(x, [(0, x.shape[0] % 2), (0, x.shape[1] % 2)] + [(0, 0)] * (x.ndim - 2), mode='edge')
            return 0.25 * (x[0::2, 0::2] + x[1::2, 0::2] + x[0::2, 1::2] + x[1::2, 1::2])
        levels.append((down(c0), down(w0)))
    cu, wu = levels[-1]
    cu = cu / np.maximum(wu[..., None] if cu.ndim == 3 else wu, 1e-6)
    for c0, w0 in reversed(levels[:-1]):
        up = np.repeat(np.repeat(cu, 2, 0), 2, 1)[:c0.shape[0], :c0.shape[1]]
        wc = w0[..., None] if c0.ndim == 3 else w0
        a = np.clip(wc * 4, 0, 1)
        cu = (c0 / np.maximum(wc, 1e-6)) * a + up * (1 - a)
    return cu

def save_png(path, rgba, srgb=False):
    """rgba: (H, W, 4|3) float 0..1, row 0 = top."""
    h, w = rgba.shape[:2]
    if rgba.shape[2] == 3: rgba = np.concatenate([rgba, np.ones((h, w, 1), np.float32)], -1)
    img = bpy.data.images.new(os.path.basename(path), w, h, alpha=True)
    img.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'
    img.pixels.foreach_set(np.ascontiguousarray(np.clip(rgba[::-1], 0, 1), np.float32).ravel())
    img.filepath_raw = path; img.file_format = 'PNG'; img.save()
    return img

def load_png(path):
    img = bpy.data.images.load(path, check_existing=False)
    img.colorspace_settings.name = 'Non-Color'
    w, h = img.size; px = np.empty(w * h * img.channels, np.float32); img.pixels.foreach_get(px)
    a = px.reshape(h, w, img.channels)[::-1].copy(); bpy.data.images.remove(img)
    return a

def mesh_arrays(me):
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
    return co.reshape(-1, 3)


# ----------------------------------------------------------------------------------------------------------- the kit
def append_source():
    with bpy.data.libraries.load(HAND_SRC, link=False) as (src, dst):
        if HAND_OBJ not in src.objects: raise SystemExit(f'{HAND_OBJ!r} not in {HAND_SRC}')
        dst.objects = [HAND_OBJ]
    o = dst.objects[0]
    bpy.context.scene.collection.objects.link(o)
    lic = getattr(o.asset_data, 'license', '') if o.asset_data else ''
    if lic != 'CC0': raise SystemExit(f'source hand licence is {lic!r}, expected CC0')
    return o

def face_sets(me):
    return np.array([d.value for d in me.attributes['.sculpt_face_set'].data])

def landmarks(me):
    """Joints of the source hand (mesh space, right hand) from its face sets."""
    co = mesh_arrays(me); fs = face_sets(me)
    fverts = [list(p.vertices) for p in me.polygons]
    def verts_of(*sets):
        return sorted({v for i, p in enumerate(fverts) if fs[i] in sets for v in p})
    def boundary(a, b):
        A = set(verts_of(a)); B = set(verts_of(b)); S = sorted(A & B)
        if not S: raise SystemExit(f'face sets {a} / {b} do not touch')
        return co[S].mean(0)
    nail_v = np.array(verts_of(FS_NAIL))
    L = {}
    for f, (s1, s2, s3) in FS.items():
        web = boundary(FS_PALM, s1); j2 = boundary(s1, s2); j3 = boundary(s2, s3)
        dist = co[verts_of(s3)]
        d3 = nrm(dist.mean(0) - j3)
        cand = np.concatenate([dist, co[nail_v[np.linalg.norm(co[nail_v] - dist.mean(0), axis=1) < 0.02]]])
        tip = cand[np.argmax((cand - j3) @ d3)]
        if f == 'Thumb':        # j2 = MCP, j3 = IP; CMC back along the metacarpal region with the rig's ratio
            dm = nrm(j2 - web)
            j1 = j2 - dm * np.linalg.norm(j3 - j2) * SEG_T[0] / SEG_T[1]
        else:                   # j2 = PIP, j3 = DIP; MCP back from the PIP with the rig's ratio
            d1 = nrm(j2 - web)
            j1 = j2 - d1 * np.linalg.norm(j3 - j2) * SEG[0] / SEG[1]
        L[f] = dict(J=[j1, j2, j3, tip], web=web)
    # forearm axis: a line through the centroids of the sections above the palm; wrist on it, by the rig's own rule
    # (arm_lengthen.py: hand length = middle MCP-tip / 0.51, measured from the wrist joint to the middle fingertip)
    cents = []
    for z in np.arange(0.005, 0.075, 0.005):
        sl = co[np.abs(co[:, 2] - z) < 0.002]
        if len(sl) >= 8: cents.append(sl.mean(0))
    cents = np.array(cents); cf = cents.mean(0)
    ax = np.linalg.svd(cents - cf)[2][0]
    if ax[2] < 0: ax = -ax                                           # towards the elbow (+z in the source)
    tipM, mcpM = L['Middle']['J'][3], L['Middle']['J'][0]
    HL = np.linalg.norm(tipM - mcpM) / 0.51
    t_ = np.dot(tipM - cf, -ax) - HL                                 # (tip - W).(-ax) = HL, W on the line
    W = cf - ax * t_
    L['wrist'] = W; L['forearm_axis'] = ax
    return L

def palm_frame(W, mcp, dorsal_hint):
    """Origin W; y: wrist -> knuckles, x: pinky -> index knuckle (in plane), z = x cross y (sign as it falls: a mirrored hand
    gets the mirrored frame); dorsal = which side of z the back of the hand is on."""
    y = nrm(np.mean([mcp[f] for f in ('Index', 'Middle', 'Ring', 'Pinky')], 0) - W)
    x = mcp['Index'] - mcp['Pinky']; x = nrm(x - y * np.dot(x, y))
    z = np.cross(x, y)
    return np.stack([x, y, z], 1), (1.0 if np.dot(z, dorsal_hint) > 0 else -1.0)

def vertex_labels(me):
    """Per vertex: finger index (0 thumb .. 4 pinky, -1 palm), segment (0..2), nail share (0..1)."""
    fs = face_sets(me)
    nv = len(me.vertices)
    fin = np.full(nv, -1); seg = np.zeros(nv, int); nail = np.zeros(nv); cnt = np.zeros(nv)
    rank = {}
    for fi, f in enumerate(FING):
        for si, s in enumerate(FS[f]): rank[s] = (fi, si)
    best = np.full(nv, -1)
    for p in me.polygons:
        s = fs[p.index]
        for v in p.vertices:
            cnt[v] += 1
            if s == FS_NAIL: nail[v] += 1
            if s in rank:
                fi, si = rank[s]
                if 3 * fi + si > best[v]: best[v] = 3 * fi + si      # (on a boundary: the more distal set)
    for v in range(nv):
        if best[v] >= 0: fin[v], seg[v] = divmod(best[v], 3)
    nail = nail / np.maximum(cnt, 1)
    return fin, seg, nail

def nail_owner(me, co, L):
    """Nail-set vertices belong to the finger whose distal set is nearest."""
    pass

def build_kit():
    out_blend = f'{KIT}/kit.blend'
    if os.path.exists(out_blend) and os.path.exists(f'{KIT}/kit_maps.npz') and not FORCE:
        log('kit exists'); return
    bpy.ops.wm.read_factory_settings(use_empty=True)
    o = append_source()
    o.location = (0, 0, 0); o.rotation_euler = (0, 0, 0); o.scale = (1, 1, 1)
    bpy.context.view_layer.objects.active = o; o.select_set(True)
    mr = next(m for m in o.modifiers if m.type == 'MULTIRES')
    mr.levels = mr.total_levels
    bpy.ops.object.modifier_apply(modifier=mr.name)
    for m in list(o.modifiers): o.modifiers.remove(m)
    me = o.data
    L0 = landmarks(me)
    # cut the forearm Z_KEEP above the wrist
    bm = bmesh.new(); bm.from_mesh(me)
    Wc, fac = L0['wrist'], L0['forearm_axis']
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if np.dot(np.array(v.co[:]) - Wc, fac) > Z_KEEP], context='VERTS')
    bm.to_mesh(me); bm.free()
    # UVs: re-pack the islands into the whole square (the cut forearm's space back)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.select_all(action='SELECT')
    bpy.ops.uv.pack_islands(rotate=True, margin=0.006)
    bpy.ops.object.mode_set(mode='OBJECT')
    L = landmarks(me)
    fin, seg, nail = vertex_labels(me)
    co = mesh_arrays(me)
    # nail vertices -> the finger whose distal phalanx they sit on
    for v in np.nonzero((nail > 0) & (fin < 0))[0]:
        dists = [np.linalg.norm(co[v] - L[f]['J'][3]) for f in FING]
        fin[v] = int(np.argmin(dists)); seg[v] = 2
    for name, data, kind in (('hg_finger', fin, 'INT'), ('hg_seg', seg, 'INT'), ('hg_nail', nail, 'FLOAT')):
        a = me.attributes.get(name) or me.attributes.new(name, kind, 'POINT')
        a.data.foreach_set('value', data.astype(np.int32 if kind == 'INT' else np.float32))
    o.name = me.name = 'HAND_KIT'
    # the back of the hand: the nails' side
    dors = nrm(np.mean([p.normal[:] for p in me.polygons if face_sets(me)[p.index] == FS_NAIL], 0))
    kit = dict(source=HAND_SRC, object=HAND_OBJ, license='CC0', wrist=L['wrist'].tolist(), forearm_axis=L['forearm_axis'].tolist(),
               dorsal=dors.tolist(), fingers={f: dict(J=[j.tolist() for j in L[f]['J']], web=L[f]['web'].tolist()) for f in FING},
               verts=len(me.vertices), faces=len(me.polygons))
    json.dump(kit, open(f'{KIT}/kit.json', 'w'), indent=1)
    kit_textures(me, kit)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    log('kit', len(me.vertices), 'verts', len(me.polygons), 'faces')


# ----------------------------------------------------------------------------------------------------------- texture space
def triangles(me):
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tv = np.empty(nt * 3, np.int32); me.loop_triangles.foreach_get('vertices', tv)
    tl = np.empty(nt * 3, np.int32); me.loop_triangles.foreach_get('loops', tl)
    uv = np.empty(len(me.loops) * 2); me.uv_layers[0].data.foreach_get('uv', uv)
    return tv.reshape(-1, 3), uv.reshape(-1, 2)[tl.reshape(-1, 3)]

def vertex_normals(me):
    n = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('normal', n)
    return n.reshape(-1, 3)

def rasterize(tri_uv, N):
    """Per texel (row 0 = top, v up in the mesh): triangle id (-1 empty) and barycentrics."""
    ids = np.full((N, N), -1, np.int32); bary = np.zeros((N, N, 3), np.float32)
    P = tri_uv * N
    for t in range(len(P)):
        a, b, c = P[t]
        x0 = int(max(0, np.floor(min(a[0], b[0], c[0]) - 1))); x1 = int(min(N - 1, np.ceil(max(a[0], b[0], c[0]) + 1)))
        y0 = int(max(0, np.floor(min(a[1], b[1], c[1]) - 1))); y1 = int(min(N - 1, np.ceil(max(a[1], b[1], c[1]) + 1)))
        if x1 < x0 or y1 < y0: continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        d = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(d) < 1e-12: continue
        l1 = ((xs - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (ys - a[1])) / d
        l2 = ((b[0] - a[0]) * (ys - a[1]) - (xs - a[0]) * (b[1] - a[1])) / d
        l0 = 1 - l1 - l2
        e = -0.6 / max(abs(d) ** 0.5, 1e-6)                             # half a texel of conservative cover
        m = (l0 >= e) & (l1 >= e) & (l2 >= e)
        if not m.any(): continue
        rows = (N - 1 - (ys[m] - 0.5)).astype(int); cols = (xs[m] - 0.5).astype(int)
        inside = (l0[m] >= 0) & (l1[m] >= 0) & (l2[m] >= 0)
        free = (ids[rows, cols] < 0) | inside
        rows, cols = rows[free], cols[free]
        ids[rows, cols] = t
        bary[rows, cols] = np.stack([l0[m][free], l1[m][free], l2[m][free]], -1)
    return ids, bary

def interp(ids, bary, tv, attr):
    valid = ids >= 0
    out = np.zeros(ids.shape + attr.shape[1:], np.float32)
    t = ids[valid]
    out[valid] = np.einsum('nk,nk...->n...', bary[valid], attr[tv[t]])
    return out, valid

def tri_frames(me, tv, tri_uv):
    """Per triangle: dP/du, dP/dv (mesh space)."""
    co = mesh_arrays(me)
    p0, p1, p2 = co[tv[:, 0]], co[tv[:, 1]], co[tv[:, 2]]
    u0, u1, u2 = tri_uv[:, 0], tri_uv[:, 1], tri_uv[:, 2]
    e1, e2 = p1 - p0, p2 - p0; d1, d2 = u1 - u0, u2 - u0
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    det = np.where(np.abs(det) < 1e-14, 1e-14, det)
    Pu = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det[:, None]
    Pv = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / det[:, None]
    return Pu, Pv


# ----------------------------------------------------------------------------------------------------------- height field
def seg_dist(p, a, b):
    """Distance from points p to segment a-b and the parameter along it (0..1)."""
    ab = b - a; t = np.clip(((p - a) @ ab) / max(np.dot(ab, ab), 1e-12), 0, 1)
    return np.linalg.norm(p - (a + t[..., None] * ab), axis=-1), t

def poly_dist(p, pts):
    best = np.full(p.shape[:-1], 1e9); tt = np.zeros(p.shape[:-1])
    n = len(pts) - 1
    for i in range(n):
        d, t = seg_dist(p, pts[i], pts[i + 1])
        m = d < best; best = np.where(m, d, best); tt = np.where(m, (i + t) / n, tt)
    return best, tt

def vnoise(p, scale, seed):
    """Smooth value noise in 3D (scale = feature size in m), -1..1."""
    rng = np.random.RandomState(seed)
    g = rng.rand(4096).astype(np.float32) * 2 - 1
    q = p / scale + rng.rand(3) * 100
    i = np.floor(q).astype(np.int64); f = q - i
    f = f * f * (3 - 2 * f)
    def h(dx, dy, dz):
        k = ((i[..., 0] + dx) * 73856093 ^ (i[..., 1] + dy) * 19349663 ^ (i[..., 2] + dz) * 83492791) & 4095
        return g[k]
    out = 0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                w = (f[..., 0] if dx else 1 - f[..., 0]) * (f[..., 1] if dy else 1 - f[..., 1]) * (f[..., 2] if dz else 1 - f[..., 2])
                out = out + w * h(dx, dy, dz)
    return out

def groove(d, depth, width):
    return -depth * np.exp(-(d / width) ** 2)

def kit_textures(me, kit):
    """Height field and the maps the albedo is composed from, in the kit's UV space."""
    N = TEXN
    tv, tri_uv = triangles(me)
    ids, bary = rasterize(tri_uv, N)
    co = mesh_arrays(me); vn = vertex_normals(me)
    fin = np.empty(len(co), np.int32); me.attributes['hg_finger'].data.foreach_get('value', fin)
    seg = np.empty(len(co), np.int32); me.attributes['hg_seg'].data.foreach_get('value', seg)
    nail = np.empty(len(co), np.float32); me.attributes['hg_nail'].data.foreach_get('value', nail)
    P, valid = interp(ids, bary, tv, co)
    Nn, _ = interp(ids, bary, tv, vn); Nn = nrm(Nn).astype(np.float32)
    NAIL, _ = interp(ids, bary, tv, nail.astype(np.float32)[:, None]); NAIL = NAIL[..., 0]
    # finger / segment per texel: the label of the texel's nearest corner (labels do not interpolate)
    near = np.argmax(np.where(valid[..., None], bary, -1), -1)
    vid = np.where(valid, tv[np.maximum(ids, 0), near], 0)
    FIN = np.where(valid, fin[vid], -2); SEGt = np.where(valid, seg[vid], 0)
    W = np.array(kit['wrist']); dor = np.array(kit['dorsal'])
    J = {f: [np.array(j) for j in kit['fingers'][f]['J']] for f in FING}
    WEB = {f: np.array(kit['fingers'][f]['web']) for f in FING}
    mcp = {f: J[f][0] for f in FING}
    F, _ = palm_frame(W, mcp, dor)
    xh, yh, zh = F[:, 0], F[:, 1], F[:, 2]
    if np.dot(zh, dor) < 0: zh = -zh
    H = np.zeros((N, N), np.float32)
    mm = 0.001
    v = valid
    p = P[v]; n = Nn[v]; fi = FIN[v]; sg = SEGt[v]; nl = NAIL[v]
    h = np.zeros(len(p), np.float32)
    rng = np.random.RandomState(7)
    cos_d_palm = n @ zh                                                 # +1 back of hand, -1 palm
    # soft label weights (one-hot labels blurred in texture space): features never step along a triangle edge
    den = np.maximum(blur(valid.astype(np.float32), 3.0), 1e-4)
    soft = {k: (blur(((FIN == k) & valid).astype(np.float32), 3.0) / den)[v] for k in range(-1, 5)}
    def wavy(pp, amp, scale, seed):                                     # a crease's own meander (m)
        return amp * vnoise(pp, scale, seed)
    # ---- fingers
    for k, f in enumerate(FING):
        Jf = J[f]
        wk = soft[k]
        m = wk > 0.01
        if not m.any(): continue
        pp = p[m]; nn = n[m]
        axes = [nrm(Jf[i + 1] - Jf[i]) for i in range(3)]
        thumb_n = nrm(n[(fi == 0) & (nl > 0.5)].mean(0)) if f == 'Thumb' else None
        def frame(dj):
            ref = thumb_n if f == 'Thumb' else zh                       # the thumb's nail faces sideways: its own back
            D = nrm(ref - dj * np.dot(dj, ref)); return D, np.cross(dj, D)
        hh = np.zeros(len(pp), np.float32)
        joints = [(1, 5.0, 0.11, 7), (2, 3.6, 0.08, 5)] if f != 'Thumb' else [(1, 4.5, 0.09, 6), (2, 4.0, 0.09, 6)]
        for (ji, sig, dep, nw) in joints:
            Jp = Jf[ji]; dj = nrm(axes[ji - 1] + axes[min(ji, 2)])
            D, Lat = frame(dj)
            r = pp - Jp; u = r @ dj
            rad = r - u[:, None] * dj[None]
            rl = np.linalg.norm(rad, axis=1) + 1e-9
            cphi = (rad @ D) / rl
            lat = rad @ Lat
            # dorsal wrinkles: arcs across the joint (convex towards the tip), uneven, broken up by noise
            env = np.exp(-(u / (sig * mm)) ** 2) * smoothstep(0.15, 0.65, cphi)
            wr = np.zeros(len(pp), np.float32)
            offs = np.linspace(-sig * 0.75, sig * 0.75, nw) + rng.uniform(-0.3, 0.3, nw)
            for o_ in offs:
                bend = 18.0 * lat ** 2 + wavy(pp, 0.25 * mm, 0.004, int(rng.randint(1e6)))
                brk = smoothstep(-0.3, 0.4, vnoise(pp, 0.0022, int(rng.randint(1e6))))
                wr += groove(u - o_ * mm - bend, dep * mm * rng.uniform(0.55, 1.1), 0.20 * mm) * brk
            hh += env * wr
            hh += 0.10 * mm * np.exp(-(u / (sig * 1.1 * mm)) ** 2) * smoothstep(0.3, 0.9, cphi)   # loose skin pad
            # palmar flexion creases: PIP (thumb MCP) double, DIP (thumb IP) single; uneven depth, meandering, fading round the sides
            pal = smoothstep(0.1, -0.45, cphi)
            mea = wavy(pp, 0.35 * mm, 0.005, 100 + 10 * k + ji)
            var = 0.65 + 0.35 * vnoise(pp, 0.003, 200 + 10 * k + ji)
            if ji == 1:
                c_ = groove(u + 0.8 * mm + mea, 0.15 * mm, 0.28 * mm) + groove(u - 0.7 * mm + 0.6 * mea, 0.10 * mm, 0.24 * mm) * smoothstep(-0.2, 0.3, vnoise(pp, 0.004, 300 + k))
            else:
                c_ = groove(u + mea, 0.13 * mm, 0.28 * mm)
            hh += pal * c_ * var
        # digital crease at the finger's base (palm side, at the web)
        if f != 'Thumb':
            D, Lat = frame(axes[0])
            r = pp - WEB[f]; u = r @ axes[0]
            rad = r - u[:, None] * axes[0][None]; rl = np.linalg.norm(rad, axis=1) + 1e-9
            cphi = (rad @ D) / rl
            hh += smoothstep(0.0, -0.45, cphi) * groove(u - 1.0 * mm + wavy(pp, 0.4 * mm, 0.006, 400 + k), 0.15 * mm, 0.34 * mm) * (0.7 + 0.3 * vnoise(pp, 0.004, 410 + k))
        # fingertip pad: fingerprint ridges (concentric round the pad's centre), palm side of the distal phalanx
        tip = Jf[3]; a3 = axes[2]; D, Lat = frame(a3)
        padc = Jf[2] + (tip - Jf[2]) * 0.55
        r = pp - padc; u = r @ a3
        rad = r - u[:, None] * a3[None]; rl = np.linalg.norm(rad, axis=1) + 1e-9
        cphi = (rad @ D) / rl
        lat = rad @ Lat
        ell = np.sqrt((u / 1.25) ** 2 + lat ** 2)
        ridge = np.sin(ell / (0.48 * mm) * 2 * np.pi + 0.8 * vnoise(pp, 0.004, 11 + k))
        hh += 0.012 * mm * ridge * smoothstep(-0.1, -0.5, cphi) * smoothstep(-0.002, 0.002, (pp - Jf[2]) @ a3) * (1 - nl[m])
        # nails: plate raised, a groove at the edge (cuticle, folds)
        nm = nl[m]
        hh += 0.10 * mm * smoothstep(0.45, 0.85, nm) - 0.09 * mm * np.exp(-((nm - 0.42) / 0.10) ** 2)
        h[m] += hh * wk[m]
    # ---- palm (palm side): creases in normalised palm coordinates
    pm = soft[-1]
    q = p - W
    xx = q @ xh; yy = q @ yh
    # palm extent: pinky knuckle .. index knuckle across, wrist .. knuckle line along
    xI = np.dot(mcp['Index'] - W, xh); xP = np.dot(mcp['Pinky'] - W, xh)
    yK = np.mean([np.dot(mcp[f] - W, yh) for f in ('Index', 'Middle', 'Ring', 'Pinky')])
    xs = (xx - xP) / (xI - xP); ys = yy / yK
    pal = smoothstep(-0.05, -0.45, cos_d_palm) * pm
    sx, sy = (xI - xP), yK
    def line(pts, depth, width, taper=0.12):
        P2 = np.stack([xs * sx, ys * sy], -1)
        pts = np.array([[a * sx, b * sy] for a, b in pts])
        d, t = poly_dist(P2, pts)
        tp = smoothstep(0.0, taper, t) * smoothstep(1.0, 1.0 - taper, t)
        return groove(d, depth * mm, width * mm) * tp
    h += pal * line([(-0.05, 0.80), (0.25, 0.80), (0.50, 0.84), (0.70, 0.92), (0.80, 0.99)], 0.17, 0.42)      # distal transverse
    h += pal * line([(1.02, 0.70), (0.80, 0.66), (0.55, 0.60), (0.30, 0.55), (0.12, 0.50)], 0.15, 0.40)       # proximal transverse
    h += pal * line([(1.00, 0.68), (0.92, 0.55), (0.85, 0.40), (0.80, 0.25), (0.76, 0.10), (0.74, 0.0)], 0.17, 0.42)   # thenar
    h += pal * line([(0.15, 0.30), (0.30, 0.40), (0.45, 0.47)], 0.06, 0.28)                                   # minor
    for yw, dep in ((-0.02, 0.09), (-0.07, 0.05)):                                              # wrist creases
        h += smoothstep(-0.0, -0.4, cos_d_palm) * groove((ys - yw) * sy, dep * mm, 0.35 * mm) * smoothstep(-0.25, 0.0, xs) * smoothstep(1.25, 1.0, xs)
    # ---- back of the hand: knuckle pads, extensor tendons, veins
    bk = smoothstep(0.1, 0.5, cos_d_palm) * (soft[-1] + soft[0])
    for f in ('Index', 'Middle', 'Ring', 'Pinky'):
        h += bk * 0.30 * mm * np.exp(-(np.linalg.norm(p - mcp[f] - zh * 0.004, axis=1) / (6.5 * mm)) ** 2)    # knuckle
        a = W + (mcp[f] - W) * 0.15 + xh * (np.dot(mcp[f] - W, xh) * 0.35)
        d, t = seg_dist(p, a, mcp[f])
        h += bk * 0.22 * mm * np.exp(-(d / (2.0 * mm)) ** 2) * smoothstep(0.2, 0.85, t) * soft[-1]
    wob = lambda s: (vnoise(p, 0.012, s) * 1.6 * mm)[:, None] * xh[None]
    vein = np.zeros(len(p), np.float32)
    veins = [[(0.95, -0.15), (0.85, 0.15), (0.70, 0.40), (0.55, 0.58), (0.40, 0.62), (0.22, 0.58), (0.05, 0.45)],
             [(0.30, -0.12), (0.32, 0.20), (0.40, 0.45), (0.45, 0.62)],
             [(0.62, 0.58), (0.66, 0.78), (0.74, 0.92)], [(0.22, 0.58), (0.20, 0.80), (0.24, 0.93)]]
    for vi, vp in enumerate(veins):
        pts = [W + xh * (xP + a * (xI - xP)) + yh * (b * yK) for a, b in vp]
        pq = p + wob(30 + vi)
        d, t = poly_dist(pq, pts)
        vv = bk * soft[-1] * np.exp(-(d / (1.25 * mm)) ** 2) * smoothstep(0.0, 0.1, t) * smoothstep(1.0, 0.85, t)
        h += 0.32 * mm * vv; vein = np.maximum(vein, vv)
    # ---- fine skin: cross-hatching on the back, low noise everywhere
    a1 = nrm(yh + xh * 0.8); a2 = nrm(yh - xh * 0.8)
    hatch = np.abs(np.sin((p @ a1) / (0.75 * mm) * np.pi + 2.0 * vnoise(p, 0.003, 41))) ** 0.3 + \
            np.abs(np.sin((p @ a2) / (0.85 * mm) * np.pi + 2.0 * vnoise(p, 0.003, 42))) ** 0.3
    h += -0.012 * mm * (2 - hatch) * smoothstep(-0.2, 0.4, cos_d_palm) * (1 - nl)
    h += 0.03 * mm * vnoise(p, 0.0025, 51) + 0.02 * mm * vnoise(p, 0.0008, 52)
    H[v] = h
    # ---- colour guides for the albedo (per player): knuckle / fingertip redness, nail coordinates, veins
    red = np.zeros(len(p), np.float32); tipf = np.zeros(len(p), np.float32); ntn = np.zeros(len(p), np.float32)
    for k, f in enumerate(FING):
        Jf = J[f]
        for ji, sig, amt in ((0, 9.0, 0.8), (1, 6.0, 1.0), (2, 4.5, 0.8)):
            if f == 'Thumb' and ji == 0: continue
            red += amt * np.exp(-(np.linalg.norm(p - Jf[ji], axis=1) / (sig * mm)) ** 2) * smoothstep(-0.1, 0.5, cos_d_palm)
        a3 = nrm(Jf[3] - Jf[2]); L3 = np.linalg.norm(Jf[3] - Jf[2])
        t3 = ((p - Jf[2]) @ a3) / L3
        tipf = np.maximum(tipf, soft[k] * smoothstep(0.35, 0.95, t3))
        mk = (soft[k] > 0.5) & (nl > 0.5)
        if mk.any():
            lo, hi = np.percentile(t3[mk], 1), np.percentile(t3[mk], 99)
            sel = soft[k] > 0.5
            ntn[sel] = np.where(nl[sel] > 0.05, np.clip((t3[sel] - lo) / max(hi - lo, 1e-6), 0, 1), ntn[sel])
    def put(a):
        o_ = np.zeros((N, N), np.float32); o_[v] = a; return o_
    RED, TIP, NTN, VEIN = put(np.clip(red, 0, 1)), put(tipf), put(ntn), put(vein)
    COSD = put(cos_d_palm)
    # ---- normal map from the height field (texture space gradients -> surface gradient -> tangent frame)
    Hf = push_pull(H, valid)
    Hu = (np.roll(Hf, -1, 1) - np.roll(Hf, 1, 1)) * 0.5 * N            # dH/du  (column -> +u)
    Hv = -(np.roll(Hf, -1, 0) - np.roll(Hf, 1, 0)) * 0.5 * N           # dH/dv  (row 0 = top = v 1)
    Pu, Pv = tri_frames(me, tv, tri_uv)
    t = np.maximum(ids, 0)
    PU = Pu[t].astype(np.float32); PV = Pv[t].astype(np.float32)
    G11 = np.einsum('...i,...i', PU, PU); G12 = np.einsum('...i,...i', PU, PV); G22 = np.einsum('...i,...i', PV, PV)
    det = np.maximum(G11 * G22 - G12 * G12, 1e-20)
    gu = (G22[..., None] * PU - G12[..., None] * PV) / det[..., None]   # dual basis: grad u, grad v on the surface
    gv = (G11[..., None] * PV - G12[..., None] * PU) / det[..., None]
    n2 = nrm(Nn - Hu[..., None] * gu - Hv[..., None] * gv)
    T = nrm(PU - np.einsum('...i,...i', PU, Nn)[..., None] * Nn)
    B = np.cross(Nn, T)
    sgn = np.sign(np.einsum('...i,...i', B, PV)); sgn[sgn == 0] = 1
    B = B * sgn[..., None]
    tn = np.stack([np.einsum('...i,...i', n2, T), np.einsum('...i,...i', n2, B), np.einsum('...i,...i', n2, Nn)], -1)
    tn[~valid] = (0, 0, 1)
    tn = push_pull(tn, valid); tn = nrm(tn)
    save_png(f'{KIT}/kit_normal.png', np.concatenate([tn * 0.5 + 0.5, np.ones(tn.shape[:2] + (1,), np.float32)], -1))
    cav = np.clip((blur(Hf, 4.0) - Hf) / (0.22 * mm), 0, 1)              # creases (0..1)
    np.savez_compressed(f'{KIT}/kit_maps.npz', P=P.astype(np.float32), N=Nn.astype(np.float16), valid=valid, fin=FIN.astype(np.int8),
                        seg=SEGt.astype(np.int8), nail=NAIL.astype(np.float16), H=H, cav=cav.astype(np.float16),
                        red=RED.astype(np.float16), tip=TIP.astype(np.float16), ntn=NTN.astype(np.float16), vein=VEIN.astype(np.float16),
                        cosd=COSD.astype(np.float16))
    log('kit textures', N, 'valid %.3f' % valid.mean(), 'H mm p1 %.3f p99 %.3f' % (np.percentile(h, 1) * 1000, np.percentile(h, 99) * 1000))

# ----------------------------------------------------------------------------------------------------------- graft
def load_kit():
    with bpy.data.libraries.load(f'{KIT}/kit.blend', link=False) as (src, dst):
        dst.objects = ['HAND_KIT']
    o = dst.objects[0]; me = o.data
    kit = json.load(open(f'{KIT}/kit.json'))
    co = mesh_arrays(me)
    def ia(name, kind):
        a = np.empty(len(co), np.int32 if kind == 'INT' else np.float32); me.attributes[name].data.foreach_get('value', a); return a
    faces = [list(p.vertices) for p in me.polygons]
    uv = np.empty(len(me.loops) * 2); me.uv_layers[0].data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
    fuv = [uv[list(p.loop_indices)] for p in me.polygons]
    K = dict(co=co, fin=ia('hg_finger', 'INT'), seg=ia('hg_seg', 'INT'), nail=ia('hg_nail', 'F'), faces=faces, fuv=fuv,
             J={f: [np.array(j) for j in kit['fingers'][f]['J']] for f in FING}, W=np.array(kit['wrist']),
             fa=np.array(kit['forearm_axis']), dor=np.array(kit['dorsal']))
    bpy.data.objects.remove(o); bpy.data.meshes.remove(me)
    return K

def mirror_kit(K):
    M = np.array([-1.0, 1.0, 1.0])
    out = dict(K)
    out['co'] = K['co'] * M
    out['J'] = {f: [j * M for j in K['J'][f]] for f in FING}
    out['W'] = K['W'] * M; out['fa'] = K['fa'] * M; out['dor'] = K['dor'] * M
    out['faces'] = [f[::-1] for f in K['faces']]
    out['fuv'] = [u[::-1] for u in K['fuv']]
    return out

def smooth_fields(fields, faces, n, iters):
    """Laplacian smoothing of per-vertex fields over the mesh (removes steps along face-set boundaries)."""
    if iters <= 0: return fields
    ii, jj = [], []
    for fv in faces:
        for a_ in range(len(fv)):
            ii += [fv[a_], fv[(a_ + 1) % len(fv)]]; jj += [fv[(a_ + 1) % len(fv)], fv[a_]]
    ii = np.array(ii); jj = np.array(jj); deg = np.bincount(ii, minlength=n).astype(float)
    out = {}
    for k_, w in fields.items():
        w = w.astype(float).copy()
        for _ in range(iters):
            w = 0.5 * w + 0.5 * np.bincount(ii, weights=w[jj], minlength=n) / np.maximum(deg, 1)
        out[k_] = w
    return out

def kit_weights(K, smooth=0):
    """Weights of the kit's vertices on the hand's maps / bones: 'Hand', 'ForeArm', (finger, segment)."""
    co, fin = K['co'], K['fin']; J, Wk, fa = K['J'], K['W'], K['fa']
    mm = 0.001; n = len(co)
    s_w = (co - Wk) @ (-fa)                                          # + towards the fingers
    hand_share = smoothstep(-0.020, 0.005, s_w)
    kn = [J[f][0] for f in ('Index', 'Middle', 'Ring', 'Pinky')]
    Rf = 0.55 * np.mean([np.linalg.norm(kn[i + 1] - kn[i]) for i in range(3)])
    segw = {}; tot = np.zeros(n)
    for k, f in enumerate(FING):
        Jf = J[f]; ax = [nrm(Jf[i + 1] - Jf[i]) for i in range(3)]
        d1 = nrm(ax[0] + ax[1]); d2 = nrm(ax[1] + ax[2])
        u0 = (co - Jf[0]) @ ax[0]; u1 = (co - Jf[1]) @ d1; u2 = (co - Jf[2]) @ d2
        b = 3.5 * mm; b0 = (8 if f == 'Thumb' else 6) * mm
        a1 = smoothstep(-b, b, u1); a2 = smoothstep(-b, b, u2)
        rad = np.linalg.norm((co - Jf[0]) - np.outer(u0, ax[0]), axis=1)
        R = Rf * (1.8 if f == 'Thumb' else 1.0)
        L1 = np.linalg.norm(Jf[1] - Jf[0])
        join = (fin == -1) * smoothstep(-b0, b0, u0) * np.clip((R - rad) / ((0.6 if f == 'Thumb' else 0.3) * R), 0, 1) * (u0 < L1 + 0.005)
        inf = np.clip((fin == k) * smoothstep(-b0, b0, u0) + join, 0, 1)
        segw[(f, 0)] = inf * (1 - a1); segw[(f, 1)] = inf * a1 * (1 - a2); segw[(f, 2)] = inf * a2
        tot += inf
    palm = np.clip(1 - tot, 0, 1)
    tot = palm + tot
    W = {'Hand': palm / tot * hand_share, 'ForeArm': 1 - hand_share}
    for key, w in segw.items(): W[key] = w / tot * hand_share
    W = smooth_fields(W, K['faces'], n, smooth)
    s_ = sum(W.values())
    return {k_: w / np.maximum(s_, 1e-9) for k_, w in W.items()}

def kit_depths(K, W):
    """Palmar pad depth (axis -> palm-side skin, 90th percentile) of every phalanx of the kit, as procplay.js models it."""
    co = K['co']; out = {}
    Fk, sk = palm_frame(K['W'], {f: K['J'][f][0] for f in FING}, K['dor'])
    dor = Fk[:, 2] * sk
    thumb_dir = None
    for f in FING:
        for i in range(3):
            a_, b_ = K['J'][f][i], K['J'][f][i + 1]; d = nrm(b_ - a_)
            m = (W[(f, i)] > 0.8) & (K['nail'] < 0.05)
            if m.sum() < 6: out[(f, i)] = None; continue
            r = co[m] - a_; r = r - np.outer(r @ d, d)
            if f == 'Thumb':                                            # palm side of the thumb: away from its nail
                nm_ = (K['fin'] == 0) & (K['nail'] > 0.5)
                tn = nrm(np.mean(co[nm_] - a_, 0)); D = nrm(tn - d * (tn @ d))
            else:
                D = nrm(dor - d * (dor @ d))
            out[(f, i)] = float(np.percentile(-(r @ D), 90))
    return out

def axis_angle_rot(axis, ang):
    """Rotation matrices (n,3,3) about one unit axis by angles ang (n,)."""
    x, y, z = axis; c = np.cos(ang); s_ = np.sin(ang); C = 1 - c
    R = np.empty((len(ang), 3, 3))
    R[:, 0, 0] = c + x * x * C; R[:, 0, 1] = x * y * C - z * s_; R[:, 0, 2] = x * z * C + y * s_
    R[:, 1, 0] = y * x * C + z * s_; R[:, 1, 1] = c + y * y * C; R[:, 1, 2] = y * z * C - x * s_
    R[:, 2, 0] = z * x * C - y * s_; R[:, 2, 1] = z * y * C + x * s_; R[:, 2, 2] = c + z * z * C
    return R

def prepose(K, T, W):
    """Bend the kit's fingers (joint by joint, proximal first) so that, relative to the palm, they point where the rig's
    fingers point in its rest pose (the Meshy rest hands are curled). Each joint bends its finger smoothly over a zone
    across the joint (a bent tube: no collapse), palm vertices that ride with a finger bend by their share of it.
    Returns a copy of K with moved vertices and joints."""
    Jk = {f: [j.copy() for j in K['J'][f]] for f in FING}
    mk = {f: K['J'][f][0] for f in FING}; mt = {f: T['J'][f][0] for f in FING}
    Fk, sk = palm_frame(K['W'], mk, K['dor']); Ft, _ = palm_frame(T['W'], mt, np.zeros(3))
    Rp = Ft @ Fk.T                                                     # palm frame kit -> target (rotation)
    co = K['co'].copy()
    mm = 0.001
    zones = (7.0, 4.0, 3.0)
    for f in FING:
        memb = W[(f, 0)] + W[(f, 1)] + W[(f, 2)]                          # how much each vertex rides with this finger
        m_after = [memb, W[(f, 1)] + W[(f, 2)], W[(f, 2)]]
        for i in range(3):
            J = Jk[f]
            d_cur = nrm(J[i + 1] - J[i])
            d_want = nrm(Rp.T @ (T['J'][f][i + 1] - T['J'][f][i]))
            v = np.cross(d_cur, d_want); sn = np.linalg.norm(v); cs = float(np.dot(d_cur, d_want))
            ang = math.atan2(sn, cs)
            if ang < 1e-4: continue
            axis = v / sn
            d_in = d_cur if i == 0 else nrm(J[i] - J[i - 1])
            u = (co - J[i]) @ d_in
            w = zones[i] * mm
            t_ = smoothstep(-w, w, u)
            # segment i and beyond ride fully once past the zone; the share comes from the weights (palm: partial)
            share = np.maximum(m_after[i], 0)
            a_v = ang * t_ * np.clip(share * 1.0, 0, 1)
            sel = a_v > 1e-6
            if sel.any():
                R = axis_angle_rot(axis, a_v[sel])
                co[sel] = J[i] + np.einsum('nij,nj->ni', R, co[sel] - J[i])
            Rf = axis_angle_rot(axis, np.array([ang]))[0]
            for jj in range(i + 1, 4): Jk[f][jj] = J[i] + Rf @ (Jk[f][jj] - J[i])
    out = dict(K); out['co'] = co; out['J'] = Jk
    return out

def fit_maps(K, T, hand_width, depths=None):
    """Per map an affine x -> A x + t, kit space -> target (world) space. T: target joints (same layout as K)."""
    J, Wk, fa, dor = K['J'], K['W'], K['fa'], K['dor']
    Jt, Wt, Et = T['J'], T['W'], T['E']
    mk = {f: J[f][0] for f in FING}; mt = {f: Jt[f][0] for f in FING}
    Fk, sk = palm_frame(Wk, mk, dor)
    Ft, _ = palm_frame(Wt, mt, np.zeros(3))
    zk = Fk[:, 2] * sk; zt = Ft[:, 2] * sk                           # the back of the hand, both (same handedness)
    src = [Wk] + [mk[f] for f in FING[1:]]; dst = [Wt] + [mt[f] for f in FING[1:]]          # (the thumb has its own maps)
    s_in = np.mean([np.linalg.norm(mt['Index'] - mt['Pinky']) / np.linalg.norm(mk['Index'] - mk['Pinky']),
                    np.linalg.norm(mt['Middle'] - Wt) / np.linalg.norm(mk['Middle'] - Wk)])
    s_hl = np.linalg.norm(Jt['Middle'][3] - Wt) / np.linalg.norm(J['Middle'][3] - Wk)          # hand length ratio
    s_rad = s_hl * hand_width
    for c, w in ((Wk, Wt), (np.mean([mk[f] for f in FING[1:]], 0), np.mean([mt[f] for f in FING[1:]], 0))):
        src.append(c + zk * 0.02); dst.append(w + zt * 0.02 * s_rad)
    S = np.array(src); D = np.array(dst)
    X, *_ = np.linalg.lstsq(np.c_[S, np.ones(len(S))], D, rcond=None)
    Ap, tp = X[:3].T, X[3]
    resid = np.linalg.norm(S @ Ap.T + tp - D, axis=1)
    Rp = polar_rot(Ap)
    maps = {'Hand': (Ap, tp)}
    dft = nrm(Et - Wt)
    Rfa = rot_between(Rp @ fa, dft) @ Rp
    maps['ForeArm'] = (Rfa * s_rad, Wt - Rfa @ (s_rad * Wk))
    seg_scale = {}
    for f in FING:
        for i in range(3):
            dk = nrm(J[f][i + 1] - J[f][i]); dt = nrm(Jt[f][i + 1] - Jt[f][i])
            Ri = rot_between(Rp @ dk, dt) @ Rp
            kax = np.linalg.norm(Jt[f][i + 1] - Jt[f][i]) / np.linalg.norm(J[f][i + 1] - J[f][i])
            # radius: procplay.js's pad depth of the phalanx (its contacts assume it), proximal phalanx 10 % thicker
            Lm = np.linalg.norm(Jt[f][2] - Jt[f][1]); Ld = np.linalg.norm(Jt[f][3] - Jt[f][2])
            want = [1.1 * np.clip(0.33 * Lm, 0.005, 0.008), np.clip(0.33 * Lm, 0.005, 0.008), np.clip(0.3 * Ld, 0.0045, 0.0075)][i] * hand_width
            kr = (want / depths[(f, i)]) if depths and depths.get((f, i)) and not (f == 'Thumb' and i == 0) else s_rad
            kr = float(np.clip(kr, 0.7 * s_rad, 1.3 * s_rad))
            seg_scale[f'{f}{i + 1}r'] = round(kr, 3)
            Si = kr * np.eye(3) + (kax - kr) * np.outer(dk, dk)
            A = Ri @ Si
            maps[(f, i)] = (A, Jt[f][i] - A @ J[f][i])
            seg_scale[f'{f}{i + 1}'] = round(float(kax), 3)
    return maps, dict(s_inplane=round(float(s_in), 4), s_hand_length=round(float(s_hl), 4), s_radial=round(float(s_rad), 4), palm_fit_mm=[round(float(x * 1000), 1) for x in resid[:5]], seg_axial=seg_scale)

def apply_maps(co, W, maps):
    out = np.zeros_like(co)
    for key, w in W.items():
        A, t = maps[key]
        out += w[:, None] * (co @ A.T + t)
    return out

def bone_name(pre, side, key):
    if key == 'Hand': return f'{pre}{side}Hand'
    if key == 'ForeArm': return f'{pre}{side}ForeArm'
    f, i = key; return f'{pre}{side}Hand{f}{i + 1}'

def polar_profile(pts, c, a, e1):
    """Angle (0..2pi) and radius of points about the axis (c, a); e1 = the angle's zero."""
    e2 = np.cross(a, e1)
    q = pts - c; q = q - np.outer(q @ a, a)
    return np.mod(np.arctan2(q @ e2, q @ e1), 2 * np.pi), np.linalg.norm(q, axis=1)

def periodic_interp(theta_q, theta, val):
    o = np.argsort(theta); th = theta[o]; vv = val[o]
    th = np.concatenate([th[-1:] - 2 * np.pi, th, th[:1] + 2 * np.pi])
    vv = np.concatenate([vv[-1:], vv, vv[:1]], 0)
    if vv.ndim == 1: return np.interp(theta_q, th, vv)
    return np.stack([np.interp(theta_q, th, vv[:, j]) for j in range(vv.shape[1])], -1)

def find_material_image(m, socket):
    b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if not b: return None
    stack = [b.inputs[socket]]
    while stack:
        s_ = stack.pop()
        for l in s_.links:
            n = l.from_node
            if n.type == 'TEX_IMAGE' and n.image: return n.image
            stack.extend(n.inputs)
    return None

def image_array(img, step=1):
    w, h = img.size; c = img.channels
    px = np.empty(w * h * c, np.float32); img.pixels.foreach_get(px)
    return px.reshape(h, w, c)[::step, ::step, :3]                  # row 0 = v 0 (bottom)

def sample(arr, uv):
    h, w = arr.shape[:2]
    x = np.clip((uv[:, 0] % 1.0) * w, 0, w - 1).astype(int); y = np.clip((uv[:, 1] % 1.0) * h, 0, h - 1).astype(int)
    return arr[y, x]

def graft(person):
    a = ASSETS[person]
    src = a.get('character_arms'); dst = a['character']
    if not src or os.path.abspath(src) == os.path.abspath(dst): raise SystemExit(f'{person}: needs character_arms -> character')
    hand_width = a.get('hand_width', 1.0)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=src)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    body = max((o for o in bpy.data.objects if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    me = body.data
    pre = 'mixamorig:' if any(b.name.startswith('mixamorig:') for b in arm.data.bones) else 'mixamorig'
    Mw = arm.matrix_world; Bn = arm.data.bones
    hw = lambda n: np.array(Mw @ Bn[pre + n].head_local)
    Mb = np.array(body.matrix_world); Mbi = np.linalg.inv(Mb)
    to_local = lambda P: P @ Mbi[:3, :3].T + Mbi[:3, 3]
    to_world = lambda P: P @ Mb[:3, :3].T + Mb[:3, 3]
    me.calc_loop_triangles(); tris_before = len(me.loop_triangles)
    K0 = load_kit()
    KW = {}
    rep = dict(src=src, dst=dst, hand_width=hand_width, sides={})
    # the old skin's colours and the look's skin mask (to find cuffs)
    mat0 = me.materials[0]
    alb_img = find_material_image(mat0, 'Base Color')
    ALB = image_array(alb_img, 2)
    m1p = f'{SKIN_MASKS}/{person}_m1.png'
    SKIN = load_png(m1p)[::-1, :, 0] if os.path.exists(m1p) else None      # (row 0 = v 0), R = skin
    names = {g.index: g.name for g in body.vertex_groups}
    gid = {g.name: g.index for g in body.vertex_groups}
    def group(n):
        if n not in gid: gid[n] = body.vertex_groups.new(name=n).index
        return gid[n]
    bm = bmesh.new(); bm.from_mesh(me)
    uvl = bm.loops.layers.uv.active; dvl = bm.verts.layers.deform.active
    bm.verts.ensure_lookup_table()
    hand_mat = len(me.materials)
    for side in ('Left', 'Right'):
        T = dict(W=hw(side + 'Hand'), E=hw(side + 'ForeArm'), J={})
        for f in FING:
            js = [hw(f'{side}Hand{f}{i}') for i in (1, 2, 3, 4)]
            js[3] = js[3] + nrm(js[3] - js[2]) * 0.002                     # the skin's tip (arm_lengthen: bone 2 mm short of it)
            T['J'][f] = js
        K = K0 if side == 'Right' else mirror_kit(K0)
        Wfit = kit_weights(K, smooth=10)                                  # (smooth: for bending the kit into the rest pose)
        Wk = kit_weights(K, smooth=2)                                     # (the skin weights: joints stay crisp)
        depths = kit_depths(K, kit_weights(K, smooth=0))
        K = prepose(K, T, Wfit)
        maps, fit_rep = fit_maps(K, T, hand_width, depths)
        P = apply_maps(K['co'], Wfit, maps)                               # the fitted hand, world space
        # -------- the cut: the old hand's skin, flood-filled from the fingers up to the cuff / watch (cloth stops it), on a bare
        # forearm up to a plane S_PLANE above the wrist (bisected there, so the edge is clean)
        Wt = T['W']; ax = nrm(T['W'] - T['E'])                           # towards the fingers
        band = 0.003
        dorsal_t = (palm_frame(Wt, {f: T['J'][f][0] for f in FING}, np.zeros(3))[0][:, 2] * palm_frame(K['W'], {f: K['J'][f][0] for f in FING}, K['dor'])[1])
        e1 = nrm(dorsal_t - ax * (dorsal_t @ ax))
        side_pfx = (f'{pre}{side}Hand', f'{pre}{side}ForeArm')
        def vstate():
            V = to_world(np.array([v.co[:] for v in bm.verts]))
            sv = (V - Wt) @ ax
            radv = np.linalg.norm((V - Wt) - np.outer(sv, ax), axis=1)
            share = np.zeros(len(V))
            for v in bm.verts:
                share[v.index] = sum(w for g_, w in v[dvl].items() if names.get(g_, '').startswith(side_pfx))
            return V, sv, (share > 0.3) & (radv < 0.08) & (sv > -0.25), share
        def fstate(sv, region):
            out = []
            for f_ in bm.faces:
                vi = [v.index for v in f_.verts]
                reg = all(region[i] for i in vi)
                sc_ = float(np.mean(sv[vi]))
                sk = True
                if reg and SKIN is not None:
                    uvs = np.array([l[uvl].uv[:] for l in f_.loops]).mean(0, keepdims=True)
                    sk = sample(SKIN[..., None], uvs)[0, 0] >= 0.5
                out.append((reg, sc_, sk))
            return out
        bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
        V, sv, region, share = vstate()
        # old skin tones: back of the hand and palm (median of skin texels), before anything is cut
        cols_d, cols_p = [], []
        for f_ in bm.faces:
            vi = [v.index for v in f_.verts]
            if not all(share[i] > 0.6 and sv[i] > 0.01 for i in vi): continue
            uvs = np.array([l[uvl].uv[:] for l in f_.loops]).mean(0, keepdims=True)
            if SKIN is not None and sample(SKIN[..., None], uvs)[0, 0] < 0.5: continue
            nw = np.array(body.matrix_world.to_3x3() @ f_.normal); nw /= max(np.linalg.norm(nw), 1e-9)
            c = sample(ALB, uvs)[0]
            if nw @ dorsal_t > 0.4: cols_d.append(c)
            elif nw @ dorsal_t < -0.4: cols_p.append(c)
        # the cuff's edge per angle (15 deg sectors): the last cloth (cuff, watch) of the sector, at least S_PLANE; a median
        # over three sectors and a light smoothing (single mislabelled texels do not move it)
        FS_ = fstate(sv, region)
        NB = 24
        cen = {}
        for f_, (reg, sc_, sk) in zip(bm.faces, FS_):
            if reg: cen[f_] = (sc_, polar_profile(to_world(np.array([f_.calc_center_median()[:]])), Wt, ax, e1)[0][0], sk)
        rim = np.full(NB, S_PLANE)
        for f_, (sc_, th_, sk) in cen.items():
            if not sk and S_PLANE < sc_ < 0.07:
                b_ = int(th_ / (2 * np.pi) * NB) % NB; rim[b_] = max(rim[b_], sc_)
        rim = np.array([np.median([rim[(i - 1) % NB], rim[i], rim[(i + 1) % NB]]) for i in range(NB)])
        rim = 0.25 * np.roll(rim, 1) + 0.5 * rim + 0.25 * np.roll(rim, -1)
        # points of the edge on the arm's surface, a plane through them (a cuff's edge is nearly planar, slanted), pushed just
        # beyond every sector's cloth: the old arm is bisected there (a clean edge), the new hand one band width further
        Pb = []
        for b_ in range(NB):
            th_b = (b_ + 0.5) * 2 * np.pi / NB
            sel = [to_world(np.array([f_.calc_center_median()[:]]))[0] for f_, (sc_, th_, sk) in cen.items()
                   if abs(sc_ - rim[b_]) < 0.004 and int(th_ / (2 * np.pi) * NB) % NB == b_]
            if sel: Pb.append(np.mean(sel, 0))
        Pb = np.array(Pb)
        if len(Pb) >= 6 and rim.max() > S_PLANE + 1e-4:
            cfit = Pb.mean(0); nP = np.linalg.svd(Pb - cfit)[2][2]
            if nP @ ax < 0: nP = -nP
            if nP @ ax < math.cos(math.radians(40)): nP = ax
            off_old = float(((Pb - cfit) @ nP).max()) + 0.0015
            pc_old = cfit + nP * off_old
        else:                                                           # bare forearm
            nP = ax; pc_old = Wt + ax * S_PLANE
        dv = lambda P_: (P_ - pc_old) @ nP
        geom_f = [f_ for f_ in cen if min(dv(V[v.index]) for v in f_.verts) < 0 < max(dv(V[v.index]) for v in f_.verts)]
        if geom_f:
            ge = set(); gv = set()
            for f_ in geom_f: ge.update(f_.edges); gv.update(f_.verts)
            bmesh.ops.bisect_plane(bm, geom=list(gv) + list(ge) + geom_f, dist=1e-7,
                                   plane_co=Vector(to_local(pc_old[None])[0]), plane_no=Vector(nrm(Mbi[:3, :3] @ nP)))
        bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
        V, sv, region, share = vstate()
        dV = dv(V)
        kill, rim_col, rim_th = set(), [], []
        for f_ in bm.faces:
            vi = [v.index for v in f_.verts]
            if not all(region[i] for i in vi) or np.mean(dV[vi]) <= 0: continue
            kill.add(f_)
            if min(abs(dV[i]) for i in vi) < 1e-5:                       # on the cut: the old skin's colour there
                uvs = np.array([l[uvl].uv[:] for l in f_.loops]).mean(0, keepdims=True)
                if SKIN is None or sample(SKIN[..., None], uvs)[0, 0] >= 0.5:
                    cw = to_world(np.array([f_.calc_center_median()[:]]))[0]
                    rim_col.append(sample(ALB, uvs)[0]); rim_th.append(polar_profile(cw[None], Wt, ax, e1)[0][0])
        old_tris = sum(len(f_.verts) - 2 for f_ in kill)
        bmesh.ops.delete(bm, geom=list(kill), context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.verts.ensure_lookup_table()
        V2 = to_world(np.array([v.co[:] for v in bm.verts]))
        on_cut = [v for v in bm.verts if v.is_boundary and abs(dv(V2[v.index])) < 1e-5 and np.linalg.norm((V2[v.index] - Wt) - ax * ((V2[v.index] - Wt) @ ax)) < 0.08]
        bmesh.ops.remove_doubles(bm, verts=on_cut, dist=2e-6)
        bm.verts.ensure_lookup_table()
        V2 = to_world(np.array([v.co[:] for v in bm.verts]))
        surv = {v for v in bm.verts if v.is_boundary and abs(dv(V2[v.index])) < 1e-5 and np.linalg.norm((V2[v.index] - Wt) - ax * ((V2[v.index] - Wt) @ ax)) < 0.08}
        adj = {v: [e.other_vert(v) for e in v.link_edges if e.is_boundary and e.other_vert(v) in surv] for v in surv}
        loops_, seen = [], set()
        for v0 in surv:
            if v0 in seen or len(adj[v0]) != 2: continue
            lp = [v0]; seen.add(v0); prev, cur = None, v0
            while True:
                nxt = [w for w in adj[cur] if w is not prev]
                if not nxt: break
                w = nxt[0]
                if w is v0 or w in seen: break
                lp.append(w); seen.add(w); prev, cur = cur, w
            loops_.append(lp)
        if not loops_: raise SystemExit(f'{person} {side}: no edge after cutting the old hand')
        L0 = max(loops_, key=lambda l: sum((l[i].co - l[i - 1].co).length for i in range(len(l))))
        if len(loops_) > 1: log(person, side, 'cut loops', [len(l) for l in loops_], '- the longest is zipped')
        P0 = to_world(np.array([v.co[:] for v in L0]))
        c0 = P0.mean(0)
        s0 = (P0 - Wt) @ ax
        w0 = [{names.get(g_, str(g_)): w for g_, w in v[dvl].items()} for v in L0]
        ring_col = np.array(rim_col) if len(rim_col) > 3 else np.tile(np.median(np.array(cols_d), 0), (4, 1))
        ring_th = np.array(rim_th) if len(rim_th) > 3 else np.linspace(0, 2 * np.pi, 4, endpoint=False)
        e1p = nrm(e1 - nP * (e1 @ nP))
        off = band
        pc = pc_old + nP * band
        # -------- the new hand in a scratch bmesh: weights ride along as float layers (bisect interpolates them)
        Wb = {}
        for key, w in Wk.items():
            nm_ = bone_name(pre, side, key); Wb[nm_] = Wb.get(nm_, 0) + w
        bnames = sorted(Wb)
        tb = bmesh.new()
        tuv = tb.loops.layers.uv.new('UVMap')
        lays = [tb.verts.layers.float.new(f'w{i}') for i in range(len(bnames))]
        tv_ = [tb.verts.new(Vector(p_)) for p_ in P]
        for vi, v in enumerate(tv_):
            for li, nm_ in enumerate(bnames): v[lays[li]] = float(Wb[nm_][vi])
        for fi_, fv in enumerate(K['faces']):
            try:
                f_ = tb.faces.new([tv_[i] for i in fv])
            except ValueError:
                continue
            for l, uv in zip(f_.loops, K['fuv'][fi_]): l[tuv].uv = uv
        r_ = bmesh.ops.bisect_plane(tb, geom=list(tb.verts) + list(tb.edges) + list(tb.faces), dist=1e-7, plane_co=Vector(pc), plane_no=Vector(nP))
        bmesh.ops.delete(tb, geom=[v for v in tb.verts if (np.array(v.co[:]) - pc) @ nP < -1e-6], context='VERTS')
        tb.verts.ensure_lookup_table(); tb.verts.index_update()
        Pn = np.array([v.co[:] for v in tb.verts])
        dn = (Pn - pc) @ nP
        ring_mask = np.array([v.is_boundary and abs(dn[v.index]) < 1e-5 for v in tb.verts])
        if ring_mask.sum() < 8: raise SystemExit(f'{person} {side}: the kit stub does not reach the rim plane')
        # short-range match of the stub to the rim: centre and radius per angle (clamped), fading over Lb
        Lb = 0.012
        fall = smoothstep(Lb, 0.0, dn)
        c1 = Pn[ring_mask].mean(0); c1 = c1 - nP * ((c1 - pc) @ nP)
        cp = pc
        Pn = Pn + np.outer(fall, (cp - c1))
        th0, r0 = polar_profile(P0 + np.outer((pc - P0) @ nP, nP), cp, nP, e1p)
        thn, rn = polar_profile(Pn, cp, nP, e1p)
        k = periodic_interp(thn, th0, r0) / np.maximum(periodic_interp(thn, thn[ring_mask], rn[ring_mask]), 1e-6)
        k = np.clip(k, 0.8, 1.25)
        scale = 1 + (k - 1) * fall
        q = Pn - cp; qa = np.outer(q @ nP, nP)
        Pn = cp + qa + (q - qa) * scale[:, None]
        # weights: the kit's, and in the stub the old skin's at the rim (by angle)
        Wn = {nm_: np.array([v[lays[li]] for v in tb.verts]) for li, nm_ in enumerate(bnames)}
        thn, _ = polar_profile(Pn, cp, nP, e1p)
        th0w, _ = polar_profile(P0, cp, nP, e1p)
        bl = smoothstep(0.0, 0.015, dn)
        allb = sorted({n_ for d in w0 for n_ in d} | set(Wn))
        old_w = np.array([[d.get(n_, 0.0) for n_ in allb] for d in w0])
        ow = periodic_interp(thn, th0w, old_w)
        Wfin = {n_: (1 - bl) * ow[:, j] + bl * Wn.get(n_, np.zeros(len(Pn))) for j, n_ in enumerate(allb)}
        # -------- add the hand to the body
        Pl = to_local(Pn)
        newv = [bm.verts.new(Vector(Pl[i])) for i in range(len(Pn))]
        bm.verts.ensure_lookup_table()
        nf = 0
        for f_ in tb.faces:
            try:
                g = bm.faces.new([newv[v.index] for v in f_.verts])
            except ValueError:
                continue
            g.material_index = hand_mat; g.smooth = True
            for l, l2 in zip(g.loops, f_.loops): l[uvl].uv = l2[tuv].uv
            nf += 1
        for vi, v in enumerate(newv):
            d = v[dvl]
            tot = sum(Wfin[n_][vi] for n_ in Wfin)
            for n_, w in Wfin.items():
                ww = w[vi] / max(tot, 1e-9)
                if ww > 1e-4: d[group(n_)] = ww
        # -------- zipper: rim (old) <-> ring (new), by angle about the rim plane's normal
        ring_v = [i for i in range(len(Pn)) if ring_mask[i]]
        thr, _ = polar_profile(Pn[ring_v], cp, nP, e1p)
        o1 = np.argsort(thr); R1 = [ring_v[i] for i in o1]; T1 = thr[o1]
        o0 = np.argsort(th0w); R0 = [L0[i] for i in o0]; T0_ = th0w[o0]
        edge_info = {}
        for e in tb.edges:
            if not e.is_boundary: continue
            a_, b_ = e.verts[0].index, e.verts[1].index
            if not (ring_mask[a_] and ring_mask[b_]): continue
            f_ = e.link_faces[0]
            uvs = {l.vert.index: np.array(l[tuv].uv[:]) for l in f_.loops}
            others = [i for i in uvs if i not in (a_, b_)]
            uo = np.mean([uvs[i] for i in others], 0); do = np.mean([dn[i] for i in others])
            ua, ub = uvs[a_], uvs[b_]
            ext = ((ua + ub) / 2 - uo) * (0.004 / max(do, 1e-4))
            edge_info[(a_, b_)] = (ua, ub, ext); edge_info[(b_, a_)] = (ub, ua, ext)
        n0, n1 = len(R0), len(R1)
        cpl = to_local(cp[None])[0]; nPl = nrm(Mbi[:3, :3] @ nP)
        zf = 0
        def tri(vs, uvs):
            nonlocal zf
            pa, pb, pc_ = (np.array(v.co[:]) for v in vs)
            nn_ = np.cross(pb - pa, pc_ - pa); cen_ = (pa + pb + pc_) / 3 - cpl; cen_ = cen_ - nPl * (cen_ @ nPl)
            if nn_ @ cen_ < 0: vs, uvs = vs[::-1], uvs[::-1]
            try:
                f_ = bm.faces.new(vs)
            except ValueError:
                return
            f_.material_index = hand_mat; f_.smooth = True
            for l, uv in zip(f_.loops, uvs): l[uvl].uv = uv
            zf += 1
        Au = np.concatenate([T0_, T0_[:1] + 2 * np.pi])
        j0 = int(np.searchsorted(T1, T0_[0], side='right')) - 1
        Bu = np.array([T1[(j0 + k_) % n1] + 2 * np.pi * ((j0 + k_) // n1) for k_ in range(n1 + 1)])
        rv = lambda k_: R1[(j0 + k_) % n1]
        def uv_old(theta, k_):
            ei = edge_info.get((rv(k_), rv(k_ + 1)))
            if ei is None: return np.zeros(2), np.zeros(2), np.zeros(2)
            ua, ub, ext = ei
            t_ = float(np.clip((theta - Bu[k_]) / max(Bu[k_ + 1] - Bu[k_], 1e-9), -0.5, 1.5))
            return ua + (ub - ua) * t_ + ext, ua, ub
        i = k_ = 0
        while i < n0 or k_ < n1:
            if k_ < n1 and (i == n0 or Bu[k_ + 1] <= Au[i + 1]):
                uo, ua, ub = uv_old(Au[i], k_)
                tri([R0[i % n0], newv[rv(k_)], newv[rv(k_ + 1)]], [uo, ua, ub]); k_ += 1
            else:
                kk = min(k_, n1 - 1)
                uo, ua, ub = uv_old(Au[i], kk); uo2, _, _ = uv_old(Au[i + 1], kk)
                tri([R0[i % n0], newv[rv(k_)], R0[(i + 1) % n0]], [uo, ua if kk == k_ else ub, uo2]); i += 1
        tb.free()
        s1 = float((pc - Wt) @ ax)
        sides_k = dict(rim_plane_tilt_deg=round(math.degrees(math.acos(min(1.0, float(nP @ ax)))), 1), band_mm=[round(float(off * 1000), 1)],
                       radial_k=[round(float(np.percentile(k[ring_mask], 5)), 3), round(float(np.percentile(k[ring_mask], 95)), 3)])
        rep['sides'][side] = dict(fit_rep, **sides_k, rim_s=[round(float(s0.min()), 4), round(float(s0.mean()), 4), round(float(s0.max()), 4)],
                                  loop_verts=len(L0), ring_verts=len(R1), old_hand_tris=old_tris, new_faces=nf, zipper_tris=zf,
                                  tone_back=np.median(cols_d, 0).round(3).tolist() if cols_d else None,
                                  tone_palm=np.median(cols_p, 0).round(3).tolist() if cols_p else None,
                                  ring_colour=np.median(ring_col, 0).round(3).tolist(), s1_kit=float(s1 / fit_rep['s_radial']),
                                  wrist_kit_s=0.0)
        KW[side] = dict(cols_d=cols_d, cols_p=cols_p, ring_col=ring_col, th0=ring_th, s1=s1, s_rad=fit_rep['s_radial'])
    # winding: zipper faces outward (compare with the radial direction), the kit's faces are already right
    bm.normal_update()
    bm.to_mesh(me); bm.free()
    me.update()
    me.calc_loop_triangles(); rep['tris'] = [tris_before, len(me.loop_triangles)]
    # -------- textures and material
    mat, tex_rep = hand_material(person, KW, rep)
    me.materials.append(mat)
    rep['textures'] = tex_rep
    # -------- export (as arm_lengthen.py)
    for o in list(bpy.data.objects):
        if o.type == 'MESH' and o is not body: bpy.data.objects.remove(o)
    bpy.ops.object.select_all(action='DESELECT')
    arm.select_set(True); body.select_set(True)
    bpy.ops.export_scene.gltf(filepath=dst, export_format='GLB', use_selection=True, export_animations=False, export_skins=True,
                              export_all_influences=False, export_def_bones=False, export_yup=True, export_apply=False,
                              export_image_format='AUTO', export_tangents=False, export_morph=False, export_cameras=False, export_lights=False)
    rep['bytes'] = [os.path.getsize(src), os.path.getsize(dst)]
    log(person, json.dumps({k: v for k, v in rep.items() if k != 'sides'}))
    for sd, r in rep['sides'].items(): log(person, sd, json.dumps(r))
    REPORT[person] = rep

def fix_zipper_winding(body, hand_mat):
    """Faces of the hand slot whose normal points into the arm are flipped (the zipper's orientation is set by angle order)."""
    me = body.data
    bm = bmesh.new(); bm.from_mesh(me)
    flip = []
    for f_ in bm.faces:
        if f_.material_index != hand_mat or len(f_.verts) != 3: continue
        # the band's outward direction: away from the centroid of its neighbours across the arm (use the face's own
        # neighbourhood: the average normal of the adjacent faces)
        nb = [g for e in f_.edges for g in e.link_faces if g is not f_]
        if not nb: continue
        avg = sum((g.normal for g in nb), Vector())
        if avg.length > 1e-9 and f_.normal.dot(avg) < 0: flip.append(f_)
    if flip: bmesh.ops.reverse_faces(bm, faces=flip)
    bm.to_mesh(me); bm.free(); me.update()
    return len(flip)


def downsample(a, k):
    h, w = a.shape[:2]
    return a.reshape(h // k, k, w // k, k, *a.shape[2:]).mean((1, 3))

def make_image(name, rgba, srgb):
    h, w = rgba.shape[:2]
    if rgba.shape[2] == 3: rgba = np.concatenate([rgba, np.ones((h, w, 1), np.float32)], -1)
    img = bpy.data.images.new(name, w, h, alpha=False)
    img.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'
    img.pixels.foreach_set(np.ascontiguousarray(np.clip(rgba[::-1], 0, 1), np.float32).ravel())
    img.file_format = 'PNG'
    img.pack()
    return img

def hand_material(person, KW, rep):
    """Albedo from the player's own skin tones + the kit's guides; roughness with nails; the kit's normal map."""
    M = np.load(f'{KIT}/kit_maps.npz')
    valid = M['valid']; P = M['P']
    f32 = lambda k: M[k].astype(np.float32)
    nail, cav, red, tip, ntn, vein, cosd = (f32(k) for k in ('nail', 'cav', 'red', 'tip', 'ntn', 'vein', 'cosd'))
    kit = json.load(open(f'{KIT}/kit.json'))
    Wk = np.array(kit['wrist']); fa = np.array(kit['forearm_axis'])
    cd = [c for s_ in KW.values() for c in s_['cols_d']]; cp = [c for s_ in KW.values() for c in s_['cols_p']]
    back = np.median(np.array(cd), 0) if len(cd) > 10 else np.array([0.78, 0.6, 0.52])
    palm = np.median(np.array(cp), 0) if len(cp) > 10 else back * np.array([1.04, 1.0, 0.98])
    # (Meshy paints the palm a little lighter: keep the player's own, but never darker than the back)
    palm = np.maximum(palm, back * 0.98)
    ring_d, ring_v = [], []
    for s_ in KW.values():
        cosr = np.cos(s_['th0'])
        ring_d += list(s_['ring_col'][cosr > 0.2]); ring_v += list(s_['ring_col'][cosr < -0.2])
    ring_d = np.median(np.array(ring_d), 0) if len(ring_d) > 3 else back
    ring_v = np.median(np.array(ring_v), 0) if len(ring_v) > 3 else palm
    s1k = float(np.mean([s_['s1'] / s_['s_rad'] for s_ in KW.values()]))
    sk = (P - Wk) @ (-fa)                                               # kit: + towards the fingers, 0 at the wrist
    pv = P[valid]
    def field(fn):
        o_ = np.zeros(valid.shape, np.float32); o_[valid] = fn(pv); return o_
    n1 = field(lambda q: vnoise(q, 0.006, 61)); n2 = field(lambda q: vnoise(q, 0.0016, 62)); n3 = field(lambda q: vnoise(q, 0.022, 63))
    n4 = field(lambda q: vnoise(q, 0.010, 64))
    tback = smoothstep(-0.35, 0.35, cosd)[..., None]
    base = palm + (back - palm) * tback
    base = base * (1 + 0.035 * n1 + 0.014 * n2 + 0.03 * n3)[..., None]
    base[..., 0] *= 1 + 0.02 * n4
    redc = np.array([1.07, 0.86, 0.84])
    rk = (0.32 * red + 0.28 * tip)[..., None]
    base = base * (1 + rk * (redc - 1))
    base = base * (1 + 0.55 * vein[..., None] * (np.array([0.88, 0.94, 1.06]) - 1))
    base = base * (1 - cav[..., None] * np.array([0.14, 0.18, 0.19]))
    nw = smoothstep(0.35, 0.75, nail)[..., None]
    lum_b = float(back @ np.array([0.3, 0.59, 0.11]))
    bed = np.clip(back * np.array([1.05, 0.92, 0.93]) * 1.05 + 0.025, 0, 1)
    lun = smoothstep(0.28, 0.02, ntn)[..., None] * 0.55
    free = smoothstep(0.90, 1.0, ntn)[..., None] * 0.8
    freec = np.clip(np.array([0.95, 0.90, 0.84]) * max(lum_b * 1.12, 0.55), 0, 1)
    nailc = bed + (np.clip(bed * 1.1 + 0.04, 0, 1) - bed) * lun
    nailc = nailc + (freec - nailc) * free
    nailc = nailc * (1 + 0.025 * n2[..., None])
    edge = np.exp(-((nail - 0.42) / 0.11) ** 2)[..., None]
    base = base + (nailc - base) * nw
    base = base * (1 - 0.16 * edge)
    # the seam: the old forearm's colour at the cut, blended over 2 cm (the band and the stub's end)
    seam = smoothstep(s1k + 0.02, s1k, sk)[..., None]
    ringc = ring_v + (ring_d - ring_v) * tback
    base = base + (ringc - base) * seam
    alb = push_pull(np.clip(base, 0, 1).astype(np.float32), valid)
    rough = 0.52 + 0.06 * (1 - tback[..., 0]) + 0.10 * cav - 0.04 * tip
    rough = rough + (0.28 + 0.08 * free[..., 0] - rough) * nw[..., 0]
    ao = 1 - 0.45 * cav
    orm = push_pull(np.stack([ao, rough, np.zeros_like(ao)], -1).astype(np.float32), valid)
    orm = downsample(orm, 2)
    imgs = dict(albedo=make_image(f'{person}_hands_albedo', alb, True), orm=make_image(f'{person}_hands_orm', orm, False))
    nimg = bpy.data.images.load(f'{KIT}/kit_normal.png', check_existing=False)
    nimg.name = f'{person}_hands_normal'; nimg.colorspace_settings.name = 'Non-Color'; nimg.pack()
    imgs['normal'] = nimg
    m = bpy.data.materials.new(f'{person}_hands'); m.use_nodes = True
    nt = m.node_tree; b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    ta = nt.nodes.new('ShaderNodeTexImage'); ta.image = imgs['albedo']; nt.links.new(ta.outputs['Color'], b.inputs['Base Color'])
    tn = nt.nodes.new('ShaderNodeTexImage'); tn.image = nimg
    nm = nt.nodes.new('ShaderNodeNormalMap'); nt.links.new(tn.outputs['Color'], nm.inputs['Color']); nt.links.new(nm.outputs['Normal'], b.inputs['Normal'])
    to = nt.nodes.new('ShaderNodeTexImage'); to.image = imgs['orm']
    sp = nt.nodes.new('ShaderNodeSeparateColor'); nt.links.new(to.outputs['Color'], sp.inputs['Color'])
    nt.links.new(sp.outputs['Green'], b.inputs['Roughness']); nt.links.new(sp.outputs['Blue'], b.inputs['Metallic'])
    # look side-cars of the hands slot: m1 (R skin, G hair, B eye, A thin <- look_encode.py), m2 (B gloss = nails)
    os.makedirs(MASKS_OUT, exist_ok=True)
    nw4 = downsample(nw[..., 0] * (1 - 0.4 * free[..., 0]), 4)
    vs4 = downsample(valid.astype(np.float32), 4)
    one = np.ones_like(nw4); zero = np.zeros_like(nw4)
    save_png(f'{MASKS_OUT}/{person}_hands_m1.png', np.stack([one, zero, zero, zero], -1))
    save_png(f'{MASKS_OUT}/{person}_hands_m2.png', np.stack([zero, zero, np.clip(nw4, 0, 1), zero], -1))
    return m, dict(albedo=list(alb.shape[:2]), normal=list(nimg.size), orm=list(orm.shape[:2]), masks=list(nw4.shape),
                   tone_back=back.round(3).tolist(), tone_palm=palm.round(3).tolist(), ring_back=np.round(ring_d, 3).tolist(),
                   ring_front=np.round(ring_v, 3).tolist(), seam_kit_s=round(s1k, 4))

REPORT = {}
if __name__ == '__main__':
    if STAGE in ('kit', 'all'): build_kit()
    if STAGE in ('graft', 'all'):
        for person in PEOPLE: graft(person)
        out = arg('--report', f'{KIT}/../hand_graft_report.json')
        old = json.load(open(out)) if os.path.exists(out) else {}
        old.update(REPORT); json.dump(old, open(out, 'w'), indent=1, default=float)
