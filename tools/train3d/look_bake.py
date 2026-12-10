# Look development for the 3D quartet, step 1: path-traced light for the players, baked in the coach (Blender 5.2, Cycles).
#   blender --background --factory-startup --python tools/train3d/look_bake.py -- <stage> [options]
# The players sit in fixed places under fixed light, so their lighting is baked with the real coach around them
# (.work/train3d/coach.blend from build_coach.py: sky portals at the windows, lamps, all coach materials):
#   scene    coach + the four animated players (<work>/src/<person>_anim.blend, copies of quartet3d_build.py's export
#            scenes) at their seats (public/train/quartet3d/quartet.json)                      -> <work>/bake/scene.blend
#   preview  path-traced still(s) from the viewer: --frames 200 [--cam x,y,z --look x,y,z --lens mm] [--name n]
#            (the reference picture for the real-time look)                                    -> <work>/bake/preview_*.png
#   probes   an equirect HDR panorama at each player's chest, players hidden (light field for the SH)  -> <work>/bake/pano_<person>.exr
#   bake     per player and part (body, instrument, bow, hands = the grafted hands' slot of the body, hand_graft.py), per frame of --frames, in UV0 space:
#            irr = diffuse irradiance / pi (direct + indirect, all players present), nrm = coach-space shading normal,
#            ao = ambient occlusion, thick (body, one frame) = thinness for back-lit ears and fingers
#                                                                                 -> <work>/bake/<person>_<part>_<kind>_<frame>.npy
#   coach    the near seat and shell lightmap groups, with (per frame) and without the players, at --lm 1024:
#            their ratio is the players' path-traced shadow on the coach               -> <work>/bake/coach_<group>_{with_<f>,without}.npy
# Everything is resumable (finished files are skipped); look_encode.py turns the .npy files into the web assets.
#   --light warm|noir : the lighting preset (see open_scene); give each preset its own --bake-dir
# options: --work T:/dt-work/lookdev  --person P  --parts body,instrument,bow  --kinds irr,nrm,ao,thick  --frames 40,130,220,310,400
#          --size 1024 (body; instrument 512, bow 256)  --samples 192  --gpu  --bake-dir <dir for the .npy files>
import bpy, sys, os, json, math, time
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
STAGE = argv[0] if argv else 'scene'
def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
WORK = arg('--work', 'T:/dt-work/lookdev')
BAKE = f'{WORK}/bake'                       # scene.blend lives here
OUTD = arg('--bake-dir', BAKE)              # where the .npy files go (a second, finer bake can sit next to the first)
os.makedirs(OUTD, exist_ok=True)
os.makedirs(BAKE, exist_ok=True)
META = json.load(open(os.path.join(ROOT, 'public', 'train', 'quartet3d', 'quartet.json')))
PEOPLE = [arg('--person')] if arg('--person') else ['cellist', 'violin_left', 'viola_right', 'violin_right']
PARTS = arg('--parts', 'body,instrument,bow,hands').split(',')
KINDS = arg('--kinds', 'irr,nrm,ao,thick').split(',')
FRAMES = [int(x) for x in arg('--frames', '40,130,220,310,400').split(',')]
SIZE = int(arg('--size', '1024'))
SAMPLES = int(arg('--samples', '192'))
PART_SIZE = {'body': SIZE, 'instrument': SIZE // 2, 'bow': SIZE // 4, 'hands': SIZE // 2}
T0 = time.time()
def log(*a):
    print(f'[{time.time() - T0:7.1f}s]', *a, flush=True)


def cycles(samples, denoise=False):
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    if '--gpu' in argv:
        prefs = bpy.context.preferences.addons['cycles'].preferences
        for dev_type in ('OPTIX', 'CUDA'):
            try:
                prefs.compute_device_type = dev_type; prefs.get_devices()
                for d in prefs.devices: d.use = d.type == dev_type
                break
            except Exception:
                continue
        sc.cycles.device = 'GPU'
    else:
        sc.cycles.device = 'CPU'           # the GPU is shared with the capture pipeline; 32 threads do these small bakes fine
    sc.render.threads_mode = 'AUTO'
    sc.cycles.samples = samples
    sc.cycles.use_adaptive_sampling = False
    sc.cycles.use_denoising = denoise
    sc.cycles.max_bounces = 8
    sc.cycles.diffuse_bounces = 5
    sc.cycles.sample_clamp_indirect = 8.0


def build_scene():
    bpy.ops.wm.open_mainfile(filepath=os.path.join(ROOT, '.work', 'train3d', 'coach.blend'))
    sc = bpy.context.scene
    bpy.data.objects['Glass'].hide_render = True     # the sky portals light the coach; the glass would block them
    bpy.data.objects['Lamps'].hide_render = True
    s = META.get('scale', 1.0)
    for person in ['cellist', 'violin_left', 'viola_right', 'violin_right']:
        with bpy.data.libraries.load(f'{WORK}/src/{person}_anim.blend') as (src, dst):
            dst.objects = list(src.objects)
        for o in dst.objects:
            sc.collection.objects.link(o)
        arm = bpy.data.objects[person]
        sx, sz = META['players'][person]['seat']
        # three.js: root at (sx, 0, sz), turned 90 degrees about y, scaled; Blender coach = (x, -z, y) of three.js
        arm.matrix_world = Matrix.Translation((sx, -sz, 0)) @ Matrix.Rotation(math.radians(90), 4, 'Z') @ Matrix.Scale(s, 4)
        for o in dst.objects:
            if o.type != 'MESH': continue
            o['look_person'] = person
            for slot in o.material_slots:
                m = slot.material
                if not m or not m.node_tree: continue
                b = m.node_tree.nodes.get('Principled BSDF')
                if b:   # a diffuse lobe everywhere (Meshy's metal map has stray metal; the bake wants irradiance)
                    for l in list(b.inputs['Metallic'].links): m.node_tree.links.remove(l)
                    b.inputs['Metallic'].default_value = 0.0
    sc.frame_start = 0; sc.frame_end = META['frames'] - 1
    sc.frame_set(200)
    bpy.ops.wm.save_as_mainfile(filepath=f'{BAKE}/scene.blend')
    log('scene saved', [o.name for o in bpy.data.objects if o.get('look_person')])


LIGHT = arg('--light', 'warm')

def open_scene():
    """The bake scene under one of the lighting presets:
    warm  as build_coach.py lit the coach: overcast sky through both window walls, dim warm lamps;
    noir  back light only: the blinds are down on the viewer's side (y > 0) and the lamps are off, so all the light
          comes through the windows behind the players."""
    bpy.ops.wm.open_mainfile(filepath=f'{BAKE}/scene.blend')
    if LIGHT == 'noir':
        for o in list(bpy.data.objects):
            if o.type != 'LIGHT': continue
            if o.data.type == 'POINT': o.hide_render = True                       # lamps off
            elif o.data.type == 'AREA' and o.location.y > 0: o.hide_render = True   # no sky portal behind a blind
        m = bpy.data.materials.new('LOOK_BLIND'); m.use_nodes = True
        b = m.node_tree.nodes['Principled BSDF']
        b.inputs['Base Color'].default_value = (0.02, 0.02, 0.02, 1); b.inputs['Roughness'].default_value = 0.9
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 1.45 + 0.012, 1.31), rotation=(math.radians(90), 0, 0))
        blind = bpy.context.active_object; blind.name = 'LOOK_BLINDS'; blind.scale = (14.2, 1.3, 1)
        blind.data.materials.append(m)


def player_objects(person=None):
    return [o for o in bpy.data.objects if o.type == 'MESH' and o.get('look_person') and (person is None or o['look_person'] == person)]


def preview():
    open_scene()
    sc = bpy.context.scene
    cycles(int(arg('--samples', '96')), denoise=True)
    cam = bpy.data.cameras.new('Cam'); cam_o = bpy.data.objects.new('Cam', cam); sc.collection.objects.link(cam_o)
    pos = [float(v) for v in arg('--cam', '0.95,1.2,-0.42').split(',')]      # three.js coordinates, like the page
    look = [float(v) for v in arg('--look', '0.95,0.85,1.0').split(',')]
    b = lambda p: Vector((p[0], -p[2], p[1]))
    cam_o.location = b(pos)
    cam_o.rotation_euler = (b(look) - b(pos)).to_track_quat('-Z', 'Y').to_euler()
    cam.sensor_fit = 'VERTICAL'; cam.sensor_height = 24
    cam.lens = float(arg('--lens', str(12 / math.tan(math.radians(33)))))   # the page's 66 degree vertical field of view
    cam.clip_start = 0.03
    sc.camera = cam_o
    rx, ry = [int(v) for v in arg('--res', '1280x720').split('x')]
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = rx, ry, 100
    sc.render.image_settings.file_format = 'PNG'; sc.render.image_settings.color_depth = '8'
    sc.view_settings.view_transform = 'AgX'; sc.view_settings.exposure = float(arg('--exposure', '2.0'))
    if '--sss' in argv:     # skin as a path tracer does it: a target for the real-time skin
        for o in player_objects():
            if not o.name.endswith('_body'): continue
            b_ = o.material_slots[0].material.node_tree.nodes.get('Principled BSDF')
            b_.subsurface_method = 'RANDOM_WALK'
            b_.inputs['Subsurface Weight'].default_value = 0.35
            b_.inputs['Subsurface Radius'].default_value = (1.0, 0.35, 0.2)
            b_.inputs['Subsurface Scale'].default_value = 0.006
    for f in FRAMES:
        sc.frame_set(f)
        sc.render.filepath = f"{OUTD}/preview_{arg('--name', 'view')}_{f:03d}.png"
        bpy.ops.render.render(write_still=True)
        log('preview', sc.render.filepath)


def probes():
    open_scene()
    sc = bpy.context.scene
    cycles(int(arg('--samples', '256')), denoise=True)
    for o in player_objects(): o.hide_render = True
    cam = bpy.data.cameras.new('Pano'); cam.type = 'PANO'; cam.panorama_type = 'EQUIRECTANGULAR'
    cam_o = bpy.data.objects.new('Pano', cam); sc.collection.objects.link(cam_o)
    cam_o.rotation_euler = (math.radians(90), 0, math.radians(-90))    # as build_coach.py's probe: image centre = +x
    sc.camera = cam_o
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 256, 128, 100
    sc.render.image_settings.file_format = 'OPEN_EXR'; sc.render.image_settings.color_depth = '32'
    for person in PEOPLE:
        sx, sz = META['players'][person]['seat']
        cam_o.location = (sx + 0.1, -sz, 1.0)       # the chest (the players face +x)
        sc.render.filepath = f'{OUTD}/pano_{person}.exr'
        bpy.ops.render.render(write_still=True)
        log('pano', person)
    if LIGHT != 'warm':     # the reflection probe of this lighting, as build_coach.py renders the coach's own
        bpy.data.objects['Lamps'].hide_render = LIGHT == 'noir'
        cam_o.location = (0.95, 0.15, 1.25)
        sc.render.resolution_x, sc.render.resolution_y = 1024, 512
        sc.render.image_settings.color_depth = '16'
        sc.render.filepath = f'{OUTD}/probe.exr'
        bpy.ops.render.render(write_still=True)
        log('probe')


def float_image(name, w, h=None):
    img = bpy.data.images.new(name, w, h or w, float_buffer=True, alpha=False)
    for cs in ('Linear Rec.709', 'Linear'):
        try:
            img.colorspace_settings.name = cs; break
        except TypeError:
            continue
    return img


def read_image(img):
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32); img.pixels.foreach_get(px)
    return px.reshape(h, w, 4)[::-1, :, :3]          # rows top first


def hands_slots(o):
    """Material slots of the grafted hands (hand_graft.py: '<person>_hands'; their own UV space and side-cars)."""
    return {i for i, s_ in enumerate(o.material_slots) if s_.material and s_.material.name.split('.')[0].endswith('_hands')}


def hands_uv(o, hands):
    """The grafted hands share one UV layout (mirrored); for the bake each hand gets its own half of a 2:1 image: a UV map
    'LOOK_HANDS' = UVMap with u * 0.5 (+ 0.5 for the hand on the rest pose's +x side). quartet3d_look.js reads it the same way."""
    me = o.data
    if 'LOOK_HANDS' not in me.uv_layers:
        src = me.uv_layers[0]; lay = me.uv_layers.new(name='LOOK_HANDS')
        uv = np.empty(len(me.loops) * 2, np.float32); src.data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)
        for p_ in me.polygons:
            if p_.material_index not in hands: continue
            for li in p_.loop_indices:
                x = me.vertices[me.loops[li].vertex_index].co.x
                uv[li, 0] = uv[li, 0] * 0.5 + (0.5 if x > 0 else 0.0)
        lay.data.foreach_set('uv', uv.ravel())
        me.uv_layers.active = me.uv_layers[0]
    return 'LOOK_HANDS'


def set_targets(o, img, dummy, part='body', hands=None):
    """The body's own material bakes into img; other slots (the modelled glasses) into a throw-away image. Part 'hands' (the
    body object's hands slot) bakes into its own image, and the body bake leaves the hands slot out."""
    hands = hands_slots(o) if hands is None else hands
    for i, slot in enumerate(o.material_slots):
        nt = slot.material.node_tree
        n = nt.nodes.get('BAKE_TARGET') or nt.nodes.new('ShaderNodeTexImage')
        n.name = 'BAKE_TARGET'
        if part == 'hands':
            n.image = img if i in hands else dummy
        else:
            n.image = dummy if (slot.material.name.split('.')[0] in ('glasses_frame', 'cello_endpin', 'LOOK_THICK') and i > 0) or i in hands else img
        for other in nt.nodes: other.select = False
        n.select = True; nt.nodes.active = n


def run_on(o, fn):
    bpy.ops.object.select_all(action='DESELECT')
    o.select_set(True); bpy.context.view_layer.objects.active = o
    return fn()


def thick_material():
    m = bpy.data.materials.new('LOOK_THICK'); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    ao = nt.nodes.new('ShaderNodeAmbientOcclusion'); ao.inside = True; ao.only_local = True; ao.samples = 32
    ao.inputs['Distance'].default_value = 0.035
    em = nt.nodes.new('ShaderNodeEmission'); out = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(ao.outputs['AO'], em.inputs['Color']); nt.links.new(em.outputs[0], out.inputs['Surface'])
    return m


def bake():
    open_scene()
    sc = bpy.context.scene
    sc.render.bake.target = 'IMAGE_TEXTURES'; sc.render.bake.use_clear = True
    sc.render.bake.margin_type = 'EXTEND'
    dummy = float_image('LOOK_DUMMY', 16)
    thick = thick_material()
    for f in FRAMES:
        sc.frame_set(f)
        bpy.context.view_layer.update()
        for person in PEOPLE:
            for part in PARTS:
                o = bpy.data.objects[f'{person}_body' if part == 'hands' else f'{person}_{part}']
                hs = hands_slots(o)
                if part == 'hands' and not hs: continue
                size = PART_SIZE[part]
                uvl = hands_uv(o, hs) if part == 'hands' else None
                for kind in KINDS:
                    if kind == 'thick' and (part not in ('body', 'hands') or f != FRAMES[len(FRAMES) // 2]): continue
                    out = f'{OUTD}/{person}_{part}_{kind}_{f:03d}.npy'
                    if os.path.exists(out) and '--force' not in argv: continue
                    img = float_image('LOOK_BAKE', size * 2, size) if part == 'hands' else float_image('LOOK_BAKE', size)
                    set_targets(o, img, dummy, part, hs)
                    margin = max(2, size // 128)
                    if kind == 'irr':
                        cycles(SAMPLES)
                        run_on(o, lambda: bpy.ops.object.bake(type='DIFFUSE', pass_filter={'DIRECT', 'INDIRECT'}, margin=margin, **({'uv_layer': uvl} if uvl else {})))
                    elif kind == 'ao':
                        cycles(max(64, SAMPLES // 2))
                        sc.world.light_settings.distance = 0.30
                        run_on(o, lambda: bpy.ops.object.bake(type='AO', margin=margin, **({'uv_layer': uvl} if uvl else {})))
                    elif kind == 'nrm':
                        cycles(1)
                        sc.render.bake.normal_space = 'OBJECT'
                        run_on(o, lambda: bpy.ops.object.bake(type='NORMAL', margin=margin, **({'uv_layer': uvl} if uvl else {})))
                    elif kind == 'thick':
                        cycles(16)
                        orig = [s.material for s in o.material_slots]
                        for s in o.material_slots: s.material = thick
                        set_targets(o, img, dummy, part, hs)
                        run_on(o, lambda: bpy.ops.object.bake(type='EMIT', margin=margin, **({'uv_layer': uvl} if uvl else {})))
                        for s, m in zip(o.material_slots, orig): s.material = m
                    a = read_image(img)
                    if kind == 'nrm':   # object space -> Blender world -> three.js coach space (x, z, -y)
                        R = np.array(o.matrix_world.to_3x3().normalized())
                        n = (a * 2.0 - 1.0) @ R.T
                        valid = np.abs(a).sum(2, keepdims=True) > 1e-6
                        a = np.where(valid, np.stack([n[..., 0], n[..., 2], -n[..., 1]], -1), 0.0)
                    np.save(out, a.astype(np.float16))
                    bpy.data.images.remove(img)
                    log('baked', person, part, kind, f, size)


def coach():
    open_scene()
    sc = bpy.context.scene
    size = int(arg('--lm', '1024'))
    groups = arg('--groups', 'S1,N').split(',')
    sc.render.bake.target = 'IMAGE_TEXTURES'; sc.render.bake.use_clear = True
    sc.render.bake.margin_type = 'EXTEND'
    cycles(SAMPLES)
    for m in bpy.data.materials:        # metals bake their irradiance as if painted (as build_coach.py does)
        b = m.node_tree.nodes.get('Principled BSDF') if m.node_tree else None
        if b: b.inputs['Metallic'].default_value = 0.0
    def one(tag, g):
        out = f'{OUTD}/coach_{g}_{tag}.npy'
        if os.path.exists(out) and '--force' not in argv: return
        o = bpy.data.objects['Coach_' + g]
        img = float_image('LM', size)
        for slot in o.material_slots:
            nt = slot.material.node_tree
            n = nt.nodes.get('BAKE_TARGET') or nt.nodes.new('ShaderNodeTexImage')
            n.name = 'BAKE_TARGET'; n.image = img
            for other in nt.nodes: other.select = False
            n.select = True; nt.nodes.active = n
        run_on(o, lambda: bpy.ops.object.bake(type='DIFFUSE', pass_filter={'DIRECT', 'INDIRECT'}, margin=4, uv_layer='LM'))
        np.save(out, read_image(img).astype(np.float16))
        bpy.data.images.remove(img)
        log('coach', g, tag)
    for f in FRAMES:
        sc.frame_set(f)
        for g in groups: one(f'with_{f:03d}', g)
    for o in player_objects(): o.hide_render = True
    for g in arg('--without-groups', ','.join(groups)).split(','): one('without', g)


{'scene': build_scene, 'preview': preview, 'probes': probes, 'bake': bake, 'coach': coach}[STAGE]()
log('done', STAGE)
