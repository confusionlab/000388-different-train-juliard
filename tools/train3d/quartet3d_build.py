# The 3D quartet, steps 1 / 3 / 4 in Blender 5.2 (headless):
#   blender --background --factory-startup --python tools/train3d/quartet3d_build.py -- <stage> [options]
# stages
#   prep    import each character, add the `instrument` and `bow` bones with the (decimated) instrument and bow
#           parented to them, apply the seated corrective (<work>/solve/<person>_fix.npz, if present)  -> <work>/blend/<person>.blend
#   preview --person P --frames 0,200 : pose from <work>/solve/<person>.npz, render check views        -> <work>/preview/
#   export  key every frame of the solve, write <work>/glb/<person>.glb (Draco, textures as they are; quartet3d_pack.py
#           shrinks them). --loop N (default 20): the last N frames ease into frame 0 so the clip loops cleanly
#   scene   the four players at their mocap places with the source camera, render --frames             -> <work>/verify/
#           (--range a,b,step renders a sequence at --res WxH into <work>/verify/seq_<sub>/ for the side-by-side video)
#   --sub solve|solve_raw : which solve to use (perf_solve.py writes both: with and without the humanising pass)
# options: --work T:/dt-work/quartet3d  --assets tools/train3d/quartet3d_assets.json  --mocap T:/dt-work/mocap/out  --person P
import bpy, sys, os, json, math
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
STAGE = argv[0] if argv else 'prep'
def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default
WORK = arg('--work', 'T:/dt-work/quartet3d')
ASSETS = json.load(open(arg('--assets', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'quartet3d_assets.json'))))
MOCAP = arg('--mocap', 'T:/dt-work/mocap/out')
PEOPLE = [arg('--person')] if arg('--person') else [k for k in ASSETS if not k.startswith('_')]
FRAMES = [int(x) for x in arg('--frames', '200').split(',')]
SUB = arg('--sub', 'solve')
for d in ('blend', 'preview', 'glb', 'verify'):
    os.makedirs(f'{WORK}/{d}', exist_ok=True)


def import_glb(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def prep(person):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs = import_glb(ASSETS[person]['character'])
    arm = next(o for o in objs if o.type == 'ARMATURE')
    mesh = max((o for o in objs if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    for o in objs:                                   # bone-shape helpers of the importer
        if o.type == 'MESH' and o is not mesh:
            bpy.data.objects.remove(o)
    for pb in arm.pose.bones:
        pb.custom_shape = None
        pb.rotation_mode = 'QUATERNION'
    arm.name = person; mesh.name = f'{person}_body'
    # seated corrective: new rest positions for the vertices the solver moved (skirts, hems, flesh on the cushion)
    fix = f'{WORK}/solve/{person}_fix.npz'
    if os.path.exists(fix):
        d = np.load(fix)
        co = np.zeros(len(mesh.data.vertices) * 3); mesh.data.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3); assert len(co) == len(d['V'])
        Minv = np.array(mesh.matrix_world.inverted())
        co[:] = d['V'] @ Minv[:3, :3].T + Minv[:3, 3]
        mesh.data.vertices.foreach_set('co', co.ravel()); mesh.data.update()
        print('corrective applied', person, int(d['moved'].sum()), 'vertices')
    # bones for the instrument and the bow (rest = identity: bone along +Y, roll 0)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    for n in ('instrument', 'bow'):
        eb = arm.data.edit_bones.new(n)
        eb.head = (0, 0, 0); eb.tail = (0, 0.1, 0); eb.roll = 0
    bpy.ops.object.mode_set(mode='OBJECT')
    for bone in ('instrument', 'bow'):
        new = import_glb(ASSETS[person][bone])
        meshes = [x for x in new if x.type == 'MESH']
        for x in new:
            if x.type != 'MESH': bpy.data.objects.remove(x)   # marker empties
        if len(meshes) > 1:                                  # e.g. the cello and its endpin rod
            bpy.ops.object.select_all(action='DESELECT')
            for x in meshes: x.select_set(True)
            bpy.context.view_layer.objects.active = meshes[0]
            bpy.ops.object.join()
        o = meshes[0]
        o.name = f'{person}_{bone}'
        target = ASSETS[person].get(bone + '_tris')
        o.data.calc_loop_triangles(); n = len(o.data.loop_triangles)
        if target and n > target * 1.05:
            m = o.modifiers.new('dec', 'DECIMATE'); m.ratio = target / n
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.modifier_apply(modifier='dec')
        bpy.context.view_layer.update()
        W = o.matrix_world.copy()
        o.parent = arm; o.parent_type = 'BONE'; o.parent_bone = bone
        bpy.context.view_layer.update()
        o.matrix_world = W
        arm.pose.bones[bone].rotation_mode = 'QUATERNION'
    bpy.ops.wm.save_as_mainfile(filepath=f'{WORK}/blend/{person}.blend')
    print('prep', person, [(o.name, o.type) for o in bpy.data.objects])


def pose_frame(arm, sol, t, loop=0):
    """Set the armature to frame t of the solve (armature-space bone matrices).
    loop: over the last `loop` frames every bone eases into its pose of frame 0, so the clip repeats without a jump."""
    names = [str(n) for n in sol['names']]
    def mats(k):
        M = {n: Matrix(sol['bones'][k, i].tolist()) for i, n in enumerate(names)}
        M['instrument'] = Matrix(sol['instrument'][k].tolist()); M['bow'] = Matrix(sol['bow'][k].tolist())
        return M
    M = mats(t)
    n_all = sol['bones'].shape[0]
    if loop and t > n_all - 1 - loop:
        x = (t - (n_all - 1 - loop)) / loop; w = x * x * (3 - 2 * x)
        M0 = mats(0)
        for k in M:
            la, qa, _ = M[k].decompose(); lb, qb, _ = M0[k].decompose()
            M[k] = Matrix.Translation(la.lerp(lb, w)) @ qa.slerp(qb, w).to_matrix().to_4x4()
    for b in arm.data.bones:                         # parents come first
        pb = arm.pose.bones[b.name]
        if b.name not in M:
            continue
        if b.parent:
            base = M[b.parent.name] @ b.parent.matrix_local.inverted() @ b.matrix_local
        else:
            base = b.matrix_local
        basis = base.inverted() @ M[b.name]
        loc, rot, _ = basis.decompose()
        pb.rotation_quaternion = rot
        pb.location = loc if (b.parent is None) else Vector((0, 0, 0))
        pb.scale = (1, 1, 1)


def studio(seat=None):
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True
    bg = w.node_tree.nodes['Background']; bg.inputs[0].default_value = (0.75, 0.78, 0.8, 1); bg.inputs[1].default_value = 0.9
    sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sun.data.energy = 2.5; sun.data.angle = 0.3
    sun.rotation_euler = (math.radians(50), 0, math.radians(120)); sc.collection.objects.link(sun)
    sc.view_settings.view_transform = 'Standard'
    sc.render.film_transparent = False


def box(name, lo, hi, col):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.active_object; o.name = name
    o.scale = [h - l for l, h in zip(lo, hi)]; o.location = [(l + h) / 2 for l, h in zip(lo, hi)]
    m = bpy.data.materials.new(name); m.diffuse_color = col; m.use_nodes = True
    m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = col
    o.data.materials.append(m)
    return o


def camera(name, pos, look, lens=50):
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name)); bpy.context.scene.collection.objects.link(cam)
    cam.location = pos; cam.data.lens = lens; cam.data.clip_start = 0.05
    d = Vector(look) - Vector(pos)
    cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    return cam


def preview(person):
    bpy.ops.wm.open_mainfile(filepath=f'{WORK}/blend/{person}.blend')
    arm = bpy.data.objects[person]
    sol = dict(np.load(f'{WORK}/{SUB}/{person}.npz'))
    meta = json.load(open(f'{WORK}/{SUB}/quartet.json'))['players'][person]
    studio()
    sx, sz = meta['seat']; back = 1.1 if sx > 1 else 0.1
    # the bench and the next bench's back, in the seat frame (X = -(z - seat z), Y = -(x - seat x))
    X0, X1 = sz - 1.365, sz - 0.47
    box('cushion', (X0, sx - (back + 0.54), 0.30), (X1, sx - (back + 0.04), 0.465), (0.25, 0.3, 0.2, 1))
    box('back', (X0, sx - (back + 0.06), 0.46), (X1, sx - (back - 0.09), 1.14), (0.25, 0.3, 0.2, 1))
    box('nextback', (X0, sx - (back + 1.06), 0.46), (X1, sx - (back + 0.91), 1.14), (0.25, 0.3, 0.2, 1))
    box('floor', (-2, -2, -0.02), (2, 2, 0), (0.35, 0.3, 0.25, 1))
    box('wall', (sz - 1.47, -2, 0), (sz - 1.45, 2, 2), (0.6, 0.6, 0.55, 1))
    cams = [camera('side', (3.2, -0.25, 1.05), (0, -0.25, 0.75), 60), camera('front', (0.9, -2.6, 1.25), (0, -0.1, 0.8), 55),
            camera('top', (0.3, -1.0, 2.9), (0, -0.25, 0.8), 50), camera('rightside', (-0.9, -2.2, 1.5), (0, -0.2, 0.85), 55),
            camera('hands', (0.9, -1.1, 1.35), (0.05, -0.3, 1.0), 85), camera('lh', (0, 0, 0), (0, 1, 0), 60), camera('rh', (0, 0, 0), (0, 1, 0), 60)]
    if 'wall' in bpy.data.objects and '--nowall' not in argv:
        pass
    sc = bpy.context.scene
    sc.render.resolution_x = 800; sc.render.resolution_y = 800
    views = arg('--views', 'side,front,top,rightside,hands').split(',')
    for t in FRAMES:
        pose_frame(arm, sol, t)
        for c in cams:
            if c.name not in views: continue
            bpy.data.objects['wall'].hide_render = c.name in ('rightside', 'top', 'rh')
            bpy.data.objects['nextback'].hide_render = c.name in ('front', 'hands', 'rightside', 'lh', 'rh')
            if c.name in ('lh', 'rh'):
                bpy.context.view_layer.update()
                h = arm.pose.bones['mixamorig:' + ('LeftHand' if c.name == 'lh' else 'RightHand')].matrix.translation
                off = Vector((0.30, -0.34, 0.16)) if c.name == 'lh' else Vector((-0.22, -0.40, 0.2))
                c.location = h + off; c.rotation_euler = (-off).to_track_quat('-Z', 'Y').to_euler()
            sc.camera = c
            sc.render.filepath = f'{WORK}/preview/{person}_{t:03d}_{c.name}.png'
            bpy.ops.render.render(write_still=True)


def export(person):
    bpy.ops.wm.open_mainfile(filepath=f'{WORK}/blend/{person}.blend')
    arm = bpy.data.objects[person]
    sc = bpy.context.scene
    sc.render.fps = 30; sc.render.fps_base = 1.0      # glTF keys at frame / 30; the page indexes by frame
    root = [b.name for b in arm.data.bones if b.parent is None]
    loop = int(arg('--loop', '20'))
    # Two clips in one file (same mesh and textures): <person>_play = the correction layer (solve_raw: the capture with
    # all constraints, no humanising; the page adds the humanizer live), <person>_human = the same with the humanising
    # pass baked in (fallback, ?humanize=baked). With only one solve present (older work folders) one clip is written.
    clips = [(s_, n_) for s_, n_ in (('solve_raw', 'play'), ('solve', 'human')) if os.path.exists(f'{WORK}/{s_}/{person}.npz')]
    if arg('--sub'): clips = [(SUB, 'play')]
    for ci, (sub, cname) in enumerate(clips):
        sol = dict(np.load(f'{WORK}/{sub}/{person}.npz'))
        n = sol['bones'].shape[0]
        sc.frame_start = 0; sc.frame_end = n - 1
        names = set(str(x) for x in sol['names']) | {'instrument', 'bow'}
        if arm.animation_data and arm.animation_data.action:          # keep the previous clip as an NLA strip, start a new action
            prev = arm.animation_data.action
            tr = arm.animation_data.nla_tracks.new(); tr.name = prev.name
            tr.strips.new(prev.name, 0, prev)
            arm.animation_data.action = None
        for t in range(n):
            pose_frame(arm, sol, t, loop)
            for pb in arm.pose.bones:
                if pb.name not in names: continue
                pb.keyframe_insert('rotation_quaternion', frame=t)
                if pb.name in root:
                    pb.keyframe_insert('location', frame=t)
        act = arm.animation_data.action; act.name = f'{person}_{cname}'
    bpy.ops.wm.save_as_mainfile(filepath=f'{WORK}/blend/{person}_anim.blend')
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(
        filepath=f'{WORK}/glb/{person}.glb', export_format='GLB', use_selection=True,
        export_animations=True, export_animation_mode='ACTIONS', export_force_sampling=True, export_frame_range=True,
        export_optimize_animation_size=True, export_anim_single_armature=True, export_skins=True, export_all_influences=False,
        export_def_bones=False, export_yup=True, export_apply=False, export_image_format='AUTO',
        export_draco_mesh_compression_enable=True, export_draco_mesh_compression_level=6,
        export_draco_position_quantization=14, export_draco_normal_quantization=10, export_draco_texcoord_quantization=12,
        export_draco_generic_quantization=12, export_tangents=False, export_morph=False, export_cameras=False, export_lights=False)
    tris = {}
    for o in bpy.data.objects:
        if o.type == 'MESH':
            o.data.calc_loop_triangles(); tris[o.name] = len(o.data.loop_triangles)
    json.dump(tris, open(f'{WORK}/glb/{person}_tris.json', 'w'))
    print('export', person, tris, os.path.getsize(f'{WORK}/glb/{person}.glb') / 1e6, 'MB')


def scene():
    """All four at their mocap places, seen by the source camera (for the side-by-side with the footage)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    place = json.load(open(f'{MOCAP}/placement.json'))['people']
    camj = json.load(open(f'{MOCAP}/camera.json'))
    meta = json.load(open(f'{WORK}/{SUB}/quartet.json'))
    arms = {}
    for person in ['cellist', 'violin_left', 'viola_right', 'violin_right']:
        with bpy.data.libraries.load(f'{WORK}/blend/{person}.blend') as (src, dst):
            dst.objects = list(src.objects)
        for o in dst.objects:
            bpy.context.scene.collection.objects.link(o)
        arm = bpy.data.objects[person]
        mp = meta['players'][person]
        if 'C_origin_world' in mp:
            # perf_solve.py: C -> footage world X_w = P^T X_C + C_origin, then world (x, y up, z) -> Blender (x, -z, y)
            Pm = np.array(mp['P']); Cw = np.array(mp['C_origin_world'])
            Bm_ = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
            M4 = np.eye(4); M4[:3, :3] = Bm_ @ Pm.T; M4[:3, 3] = Bm_ @ Cw
            arm.matrix_world = Matrix(M4.tolist())
        else:
            hx, hy, hz = place[person]['hips_mean']
            # seat frame C -> mocap world (x, y up, z) -> Blender (x, -z, y):  C = (z_m, x_m, y_m)
            arm.matrix_world = Matrix(((0, 1, 0, hx), (-1, 0, 0, -hz), (0, 0, 1, 0), (0, 0, 0, 1)))
        arms[person] = (arm, dict(np.load(f'{WORK}/{SUB}/{person}.npz')))
    studio()
    sc = bpy.context.scene
    box('floor', (-4, -4, -0.02), (4, 4, 0), (0.25, 0.45, 0.25, 1))
    box('backdrop', (-4, 2.5, 0), (4, 2.6, 3), (0.25, 0.4, 0.25, 1))
    cam = bpy.data.objects.new('source_camera', bpy.data.cameras.new('source_camera')); sc.collection.objects.link(cam)
    px, py, pz = camj['position']
    R = np.array(camj['R_cam_to_world']) @ np.diag([1, -1, -1])        # Blender camera axes in the mocap world
    Bm = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])                 # mocap world -> Blender
    M = np.eye(4); M[:3, :3] = Bm @ R; M[:3, 3] = Bm @ np.array([px, py, pz])
    cam.matrix_world = Matrix(M.tolist())
    cam.data.sensor_fit = 'HORIZONTAL'; cam.data.sensor_width = 36
    cam.data.lens = camj['fx'] / camj['image_size'][0] * 36
    sc.camera = cam
    rx, ry = [int(v) for v in arg('--res', '1920x1080').split('x')]
    sc.render.resolution_x = rx; sc.render.resolution_y = ry
    frames = FRAMES; seq = arg('--range')
    if seq:
        a, b, st = [int(v) for v in seq.split(',')]
        b = min(b, meta['frames']); frames = list(range(a, b, st))
        os.makedirs(f'{WORK}/verify/seq_{SUB}', exist_ok=True)
        sc.render.image_settings.file_format = 'JPEG'; sc.render.image_settings.quality = 88
        try: sc.eevee.taa_render_samples = 8
        except Exception: pass
    for t in frames:
        out = f'{WORK}/verify/seq_{SUB}/{t:05d}.jpg' if seq else f'{WORK}/verify/render_{SUB}_{t:04d}.png'
        if seq and os.path.exists(out) and os.path.getsize(out) > 2000 and '--force' not in argv:
            continue                                  # resumable: frames already rendered are kept
        for arm, sol in arms.values():
            pose_frame(arm, sol, t)
        sc.render.filepath = out
        bpy.ops.render.render(write_still=True)
    bpy.ops.wm.save_as_mainfile(filepath=f'{WORK}/blend/quartet_scene.blend')


if STAGE == 'scene':
    scene()
else:
    for person in PEOPLE:
        {'prep': prep, 'preview': preview, 'export': export}[STAGE](person)
