# Blender 5.2: give every player anthropometric arm lengths and hands, at the source (the character GLBs every later stage reads).
# Hands (after the arms; --no-hands to skip): see the hand stage below (`hand` in quartet3d_assets.json, default 0.108 x stature).
#   blender --background --factory-startup --python tools/train3d/arm_lengthen.py -- [--assets tools/train3d/quartet3d_assets.json] [--person P]
# Reads quartet3d_assets.json: per player `character_src` (the original character) and `arms` (fractions of the stature:
# upper arm = shoulder joint -> elbow, forearm = elbow -> wrist; defaults 0.186 / 0.146, Winter's segment table), writes
# `character` (the lengthened GLB, next to the original).
#
# The Meshy / Mixamo rigs came with upper arms 25-43 % short of human proportions (forearms about right), so the bow arm
# could not reach the bow: the corrector compensated with shortened strokes, a frog-biased bow region and an extra shoulder
# reach. Here the armature's upper arm and forearm get their lengths (both sides, the same lengths) and the mesh follows:
#   * each vertex moves by the skin-weighted blend of its bones' moves: the upper arm stretches along its own axis (a
#     vertex at fraction t of the bone moves by t x the extra length), the forearm is carried by the upper arm's extra
#     length and stretches along its axis, the hand and fingers are only carried (their size is unchanged), every other
#     bone stays. Shoulder, elbow and wrist vertices blend continuously, so skinning stays clean (weights are unchanged).
#   * mesh, material and image names, UVs and vertex order are kept (the look's baked maps key on UVs; the solver's
#     seated corrective keys on vertex order).
# Stature = HeadTop_End above the lowest vertex of the body mesh, in the rest pose.
import bpy, sys, os, json
from mathutils import Vector

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default
HERE = os.path.dirname(os.path.abspath(__file__))
APATH = arg('--assets', os.path.join(HERE, 'quartet3d_assets.json'))
ASSETS = json.load(open(APATH))
PEOPLE = [arg('--person')] if arg('--person') else [k for k in ASSETS if not k.startswith('_')]
report = {}

for person in PEOPLE:
    a = ASSETS[person]
    src, dst = a.get('character_src', a['character']), a.get('character_arms', a['character'])
    if os.path.abspath(src) == os.path.abspath(dst): raise SystemExit(f'{person}: character_src and character must differ')
    fr = a.get('arms', {})
    f_up, f_fore = fr.get('upper', 0.186), fr.get('fore', 0.146)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=src)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    body = max((o for o in bpy.data.objects if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    pre = 'mixamorig:' if any(b.name.startswith('mixamorig:') for b in arm.data.bones) else 'mixamorig'
    Mw = arm.matrix_world; Mi = Mw.inverted()
    B = arm.data.bones
    head = lambda n: Mw @ B[pre + n].head_local                              # world (rest)
    zmin = min((body.matrix_world @ v.co).z for v in body.data.vertices)
    stature = head('HeadTop_End').z - zmin
    want_up, want_fore = f_up * stature, f_fore * stature
    rep = {'stature': round(stature, 4), 'src': src, 'dst': dst}
    moves = {}                                                               # side -> data for the mesh pass
    for side in ('Left', 'Right'):
        S, E, W = head(side + 'Arm'), head(side + 'ForeArm'), head(side + 'Hand')
        L1, L2 = (E - S).length, (W - E).length
        a1, a2 = (E - S).normalized(), (W - E).normalized()
        d1 = a1 * (want_up - L1)                                             # the elbow's move
        d2 = d1 + a2 * (want_fore - L2)                                      # the wrist's (and the whole hand's) move
        moves[side] = dict(S=S, E=E, a1=a1, a2=a2, L1=L1, L2=L2, k1=want_up / L1, k2=want_fore / L2, d1=d1, d2=d2)
        rep[side] = {'upper': [round(L1, 4), round(want_up, 4)], 'fore': [round(L2, 4), round(want_fore, 4)]}
    # --- armature (edit mode, armature space)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    R = Mi.to_3x3()
    def desc(b):
        out = []
        for c in b.children: out += [c] + desc(c)
        return out
    for side, m in moves.items():
        up, fo, ha = eb[pre + side + 'Arm'], eb[pre + side + 'ForeArm'], eb[pre + side + 'Hand']
        d1, d2 = R @ m['d1'], R @ m['d2']
        old_up_tail_at_elbow = (up.tail - fo.head).length < 1e-4
        fo_tail_at_wrist = (fo.tail - ha.head).length < 1e-4
        rolls = {b.name: b.roll for b in [up, fo, ha] + desc(ha)}
        fo.head = fo.head + d1
        fo.tail = fo.tail + (d2 if fo_tail_at_wrist else d1)
        if old_up_tail_at_elbow: up.tail = up.tail + d1
        for b in [ha] + desc(ha):
            b.head = b.head + d2; b.tail = b.tail + d2
        for b in [up, fo, ha] + desc(ha): b.roll = rolls[b.name]
    bpy.ops.object.mode_set(mode='OBJECT')
    # --- mesh: skin-weighted blend of the bones' moves (world space; weights unchanged)
    names = {g.index: g.name for g in body.vertex_groups}
    def bone_move(bname, p):
        for side, m in moves.items():
            if bname == pre + side + 'Arm':
                t = max(0.0, min(m['L1'], (p - m['S']).dot(m['a1'])))
                return m['a1'] * (t * (m['k1'] - 1))
            if bname == pre + side + 'ForeArm':
                t = max(0.0, min(m['L2'], (p - m['E']).dot(m['a2'])))
                return m['d1'] + m['a2'] * (t * (m['k2'] - 1))
            if bname.startswith(pre + side + 'Hand'):
                return m['d2']
        return None
    Mb = body.matrix_world; Mbi = Mb.inverted()
    moved = 0
    for v in body.data.vertices:
        p = Mb @ v.co
        tot = 0.0; acc = Vector((0, 0, 0)); hit = False
        for g in v.groups:
            if g.weight <= 0: continue
            tot += g.weight
            mv = bone_move(names.get(g.group, ''), p)
            if mv is not None: acc += mv * g.weight; hit = True
        if hit and tot > 0:
            v.co = Mbi @ (p + acc / tot); moved += 1
    body.data.update()
    rep['vertices_moved'] = moved
    # ================= hands: anthropometric size and joints (the auto-rig squeezed the finger joints into the middle of
    # the finger: knuckle bones ~2 cm too far out, phalanges 15-22 mm, the tip bone ~25 mm short of the fingertip; the hand
    # MESHES are about full length). Per hand: (1) uniform scale about the wrist to hand length `hand` x stature (wrist joint
    # to the middle fingertip of the skin; default 0.108), (2) each finger's joints placed along its skin from the fingertip
    # back: MCP-tip = finger length (middle 0.51 x hand length; index 0.89, ring 0.95, little 0.75 of the middle), joints at
    # the anatomical phalanx ratios (0.47 / 0.29 / 0.24 of the finger; thumb from its CMC 0.43 / 0.31 / 0.26), the tip bone
    # at the skin's tip, (3) the hand's skin weights redistributed to the joints geometrically (palm vs each finger by the
    # nearest finger axis, joint blends of +-4 mm; the share of the hand bones in each vertex and every other weight kept).
    # Mesh vertex order, names, materials and UVs are unchanged.
    if '--no-hands' not in argv:
        f_hand = a.get('hand', 0.108)
        FING = ('Thumb', 'Index', 'Middle', 'Ring', 'Pinky')
        REL = {'Index': 0.89, 'Middle': 1.0, 'Ring': 0.95, 'Pinky': 0.75}
        SEG = (0.47, 0.29, 0.24); SEG_T = (0.43, 0.31, 0.26)
        names = {g.index: g.name for g in body.vertex_groups}
        vg_by = {g.name: g for g in body.vertex_groups}
        Mb = body.matrix_world; Mbi = Mb.inverted()
        Mw = arm.matrix_world; Mi = Mw.inverted(); R3 = Mi.to_3x3()
        hrep = {}
        for side in ('Left', 'Right'):
            hb = pre + side + 'Hand'
            hand_bones = [hb] + [f'{pre}{side}Hand{f}{k}' for f in FING for k in (1, 2, 3, 4)]
            hset = set(hand_bones)
            Bn = arm.data.bones
            hw = lambda n: Mw @ Bn[n].head_local
            W = hw(hb)
            def hand_share(v):
                return sum(g.weight for g in v.groups if names.get(g.group) in hset)
            # (1) size: the middle fingertip of the skin
            dM = (hw(f'{pre}{side}HandMiddle4') - hw(f'{pre}{side}HandMiddle1')).normalized()
            def tip_of(f):
                d = (hw(f'{pre}{side}Hand{f}4') - hw(f'{pre}{side}Hand{f}1')).normalized()
                P1 = hw(f'{pre}{side}Hand{f}1'); best = None
                for v in body.data.vertices:
                    if not any(names.get(g.group) in (f'{pre}{side}Hand{f}3', f'{pre}{side}Hand{f}4') and g.weight > 0.3 for g in v.groups): continue
                    p = Mb @ v.co; r = p - P1; s = r.dot(d)
                    if (r - d * s).length > 0.015: continue
                    if best is None or s > best[0]: best = (s, p.copy())
                return best[1] if best else hw(f'{pre}{side}Hand{f}4')
            HL0 = (tip_of('Middle') - W).dot(dM)
            k = f_hand * stature / HL0
            for v in body.data.vertices:
                w = hand_share(v)
                if w <= 0: continue
                p = Mb @ v.co
                v.co = Mbi @ (p + (p - W) * ((k - 1) * min(w, 1.0)))
            body.data.update()
            bpy.ops.object.mode_set(mode='EDIT')
            eb = arm.data.edit_bones
            Wa = Mi @ W
            for n in hand_bones:
                e = eb[n]; e.head = Wa + (e.head - Wa) * k; e.tail = Wa + (e.tail - Wa) * k
            bpy.ops.object.mode_set(mode='OBJECT')
            HL = f_hand * stature
            # (2) joints along each finger's skin, from its tip back
            # each vertex's finger from its ORIGINAL weights (the finger whose bones carry most of it), and how much of it
            # the palm carried
            own = {}
            for v in body.data.vertices:
                acc = {}; wpal = 0.0
                for g in v.groups:
                    n = names.get(g.group, '')
                    if n == hb: wpal += g.weight
                    elif n in hset:
                        f = n[len(pre + side + 'Hand'):-1]; acc[f] = acc.get(f, 0.0) + g.weight
                if acc or wpal > 0:
                    f = max(acc, key=acc.get) if acc else None
                    own[v.index] = (f, acc.get(f, 0.0) if f else 0.0, wpal)
            def finger_axis(f):
                import numpy as np
                pts = [Mb @ body.data.vertices[i].co for i, (ff, wf, wp) in own.items() if ff == f and wf > 0.6]
                if len(pts) < 8: return None
                P = np.array([[p.x, p.y, p.z] for p in pts]); c = P.mean(0)
                d = np.linalg.svd(P - c)[2][0]
                d0 = hw(f'{pre}{side}Hand{f}4') - hw(f'{pre}{side}Hand{f}1')
                if d[0] * d0.x + d[1] * d0.y + d[2] * d0.z < 0: d = -d
                return Vector(c.tolist()), Vector(d.tolist()).normalized()
            axes = {}
            for f in FING:
                b1 = f'{pre}{side}Hand{f}1'
                fa = finger_axis(f)
                tip = tip_of(f)
                if fa:                                                       # the tip on the skin's own axis
                    c, d0 = fa; tip = c + d0 * (tip - c).dot(d0)
                else:
                    d0 = (hw(f'{pre}{side}Hand{f}4') - hw(b1)).normalized()
                if f == 'Thumb':
                    C = hw(b1); L = (tip - C).length; d = (tip - C).normalized(); base = C; segs = SEG_T
                else:
                    L = 0.51 * HL * REL[f]; base = tip - d0 * L; d = d0; segs = SEG
                J = [base, base + d * (L * segs[0]), base + d * (L * (segs[0] + segs[1])), tip - d * 0.002]
                axes[f] = dict(J=J, d=d, L=L, s=[0.0, L * segs[0], L * (segs[0] + segs[1])])
            bpy.ops.object.mode_set(mode='EDIT')
            eb = arm.data.edit_bones
            for f, ax in axes.items():
                bones = [eb[f'{pre}{side}Hand{f}{i}'] for i in (1, 2, 3, 4)]
                rolls = [b.roll for b in bones]
                for i, b in enumerate(bones):
                    hd = Mi @ ax['J'][i]
                    tl = Mi @ ax['J'][i + 1] if i < 3 else Mi @ (ax['J'][3] + ax['d'] * 0.006)
                    b.head = hd; b.tail = tl
                for b, r in zip(bones, rolls): b.roll = r
            # the hand bone's tail to the middle knuckle (bone direction only; the hand frame of the rig is unchanged)
            bpy.ops.object.mode_set(mode='OBJECT')
            # (3) skin weights of the hand: palm vs fingers by the nearest finger axis, joint blends
            BL = 0.004
            def ramp(x): return 0.0 if x <= -BL else 1.0 if x >= BL else (x + BL) / (2 * BL)
            # finger radius: half the distance between neighbouring knuckles
            kn = [axes[f]['J'][0] for f in ('Index', 'Middle', 'Ring', 'Pinky')]
            Rf = 0.55 * sum((kn[i + 1] - kn[i]).length for i in range(3)) / 3
            changed = 0
            for v in body.data.vertices:
                if v.index not in own: continue
                wh = hand_share(v)
                if wh <= 1e-4: continue
                p = Mb @ v.co
                f, wf, wpal = own[v.index]
                infinger, s_ = 0.0, 0.0
                if f is not None and wf >= wpal:                          # a finger vertex: stays on its finger
                    ax = axes[f]; s_ = (p - ax['J'][0]).dot(ax['d']); infinger = ramp(s_)
                else:                                                     # a palm vertex: joins a finger only inside its proximal phalanx
                    best = None
                    for ff, ax in axes.items():
                        r = p - ax['J'][0]; ss = r.dot(ax['d'])
                        if ss <= 0 or ss > ax['s'][1] + 0.005: continue
                        rad = (r - ax['d'] * ss).length
                        if rad < Rf and (best is None or rad < best[2]): best = (ff, ss, rad)
                    if best:
                        f, s_, rad = best; infinger = ramp(s_) * min(1.0, max(0.0, (Rf - rad) / (0.3 * Rf)))
                wts = {hb: 1.0 - infinger}
                if f is not None and infinger > 0:
                    ax = axes[f]; a1, a2 = ramp(s_ - ax['s'][1]), ramp(s_ - ax['s'][2])
                    wts[f'{pre}{side}Hand{f}1'] = infinger * (1 - a1); wts[f'{pre}{side}Hand{f}2'] = infinger * a1 * (1 - a2); wts[f'{pre}{side}Hand{f}3'] = infinger * a2
                for g in list(v.groups):
                    if names.get(g.group) in hset: vg_by[names[g.group]].remove([v.index])
                for n, w in wts.items():
                    if w * wh > 1e-4: vg_by[n].add([v.index], w * wh, 'REPLACE')
                changed += 1
            hrep[side] = {'hand_len_before': round(HL0, 4), 'hand_len': round(HL, 4), 'scale': round(k, 4), 'finger_len_mm': {f: round(ax['L'] * 1000, 1) for f, ax in axes.items()}, 'reweighted': changed}
        rep['hands'] = hrep
    # --- write next to the original, same names / materials / UVs; bone-shape helper meshes are not exported
    bpy.ops.object.select_all(action='DESELECT')
    arm.select_set(True); body.select_set(True)
    bpy.ops.export_scene.gltf(filepath=dst, export_format='GLB', use_selection=True, export_animations=False, export_skins=True,
                              export_all_influences=False, export_def_bones=False, export_yup=True, export_apply=False,
                              export_image_format='AUTO', export_tangents=False, export_morph=False, export_cameras=False, export_lights=False)
    rep['bytes'] = [os.path.getsize(src), os.path.getsize(dst)]
    report[person] = rep
    print('arm_lengthen', person, json.dumps(rep))

out = arg('--report', 'T:/dt-work/quartet3d/arms/arm_lengthen_report.json')
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump(report, open(out, 'w'), indent=1)
