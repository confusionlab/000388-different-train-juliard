# Blender 5.2: give every player anthropometric arm lengths, at the source (the character GLBs every later stage reads).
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
    src, dst = a.get('character_src', a['character']), a['character']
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
