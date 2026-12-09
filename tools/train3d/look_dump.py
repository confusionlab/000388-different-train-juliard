# Look development for the 3D quartet, step 2a (Blender 5.2): what look_masks.py needs from each character.
#   blender --background --factory-startup --python tools/train3d/look_dump.py -- [--work T:/dt-work/lookdev] [--person P] [--no-render]
# From <work>/src/<person>_anim.blend, in the rest pose, without instrument and bow:
#   <work>/tex/<person>_<part>_{albedo,normal,mr}.png   the source textures (4K body, 2K instrument and bow)
#   <work>/tex/<person>_mesh.npz                        triangles in UV0 with rest positions (glTF axes), the dominant bone per vertex
#   <work>/tex/heads/<person>_<view>_{rgb.png,uv.exr,pos.exr}   the head from 14 directions: unlit colour, UV0, rest position
#                                                       (face parsing runs on the colour, the UV picture carries its labels back)
import bpy, sys, os, math
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
def arg(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default
WORK = arg('--work', 'T:/dt-work/lookdev')
PEOPLE = [arg('--person')] if arg('--person') else ['cellist', 'violin_left', 'viola_right', 'violin_right']
os.makedirs(f'{WORK}/tex/heads', exist_ok=True)
VIEWS = [(yaw, 0) for yaw in range(0, 360, 30)] + [(0, 35), (180, 50), (0, -25), (90, 40), (270, 40), (45, 20), (315, 20)]
RES = 768


def save_image(img, path):
    if os.path.exists(path): return
    img = img.copy()
    img.filepath_raw = path; img.file_format = 'PNG'; img.save()
    bpy.data.images.remove(img)


def emission(name, build):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    em = nt.nodes.new('ShaderNodeEmission'); out = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(build(nt), em.inputs['Color']); nt.links.new(em.outputs[0], out.inputs['Surface'])
    return m


def dump(person):
    bpy.ops.wm.open_mainfile(filepath=f'{WORK}/src/{person}_anim.blend')
    sc = bpy.context.scene
    arm = bpy.data.objects[person]
    arm.data.pose_position = 'REST'
    bpy.context.view_layer.update()
    # textures
    for part in ('body', 'instrument', 'bow'):
        o = bpy.data.objects[f'{person}_{part}']
        nt = o.material_slots[0].material.node_tree
        b = nt.nodes['Principled BSDF']
        def image_of(sock):
            n = b.inputs[sock].links[0].from_node if b.inputs[sock].links else None
            while n and n.bl_idname != 'ShaderNodeTexImage':
                ins = [l.from_node for i in n.inputs for l in i.links]
                n = ins[0] if ins else None
            return n.image if n else None
        for sock, tag in (('Base Color', 'albedo'), ('Normal', 'normal'), ('Roughness', 'mr')):
            img = image_of(sock)
            if img: save_image(img, f'{WORK}/tex/{person}_{part}_{tag}.png')
    body = bpy.data.objects[f'{person}_body']
    me = body.data
    me.calc_loop_triangles()
    M = np.array(body.matrix_world)
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
    no = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get('normal', no)
    no = no.reshape(-1, 3) @ M[:3, :3].T
    tri_loops = np.empty(len(me.loop_triangles) * 3, dtype=np.int32); me.loop_triangles.foreach_get('loops', tri_loops)
    tri_verts = np.empty(len(me.loop_triangles) * 3, dtype=np.int32); me.loop_triangles.foreach_get('vertices', tri_verts)
    tri_mat = np.empty(len(me.loop_triangles), dtype=np.int32); me.loop_triangles.foreach_get('material_index', tri_mat)
    uv = np.empty(len(me.loops) * 2, dtype=np.float32); me.uv_layers[0].data.foreach_get('uv', uv)
    uv = uv.reshape(-1, 2)
    groups = [g.name for g in body.vertex_groups]
    top = np.zeros(len(me.vertices), dtype=np.int32)
    for v in me.vertices:
        if v.groups: top[v.index] = max(v.groups, key=lambda g: g.weight).group
    bones = {b.name: list(arm.matrix_world @ b.head_local) for b in arm.data.bones}
    yup = lambda a: np.stack([a[..., 0], a[..., 2], -a[..., 1]], -1)      # Blender -> glTF axes
    np.savez(f'{WORK}/tex/{person}_mesh.npz', pos=yup(co), normal=yup(no), tri_verts=tri_verts.reshape(-1, 3), tri_uv=uv[tri_loops].reshape(-1, 3, 2),
             tri_mat=tri_mat, top=top, groups=np.array(groups), bone_names=np.array(list(bones)),
             bone_heads=yup(np.array(list(bones.values()), dtype=np.float32)))
    print('mesh', person, len(me.vertices), len(me.loop_triangles), flush=True)
    if '--no-render' in argv: return
    # head renders
    for part in ('instrument', 'bow'):
        bpy.data.objects[f'{person}_{part}'].hide_render = True
    head = Vector(bones['mixamorig:Head']); top_ = Vector(bones['mixamorig:HeadTop_End'])
    centre = head + (top_ - head) * 0.55
    span = max(0.34, (top_ - head).length * 2.6)
    sc.render.engine = 'CYCLES'; sc.cycles.device = 'CPU'
    sc.cycles.use_denoising = False; sc.cycles.use_adaptive_sampling = False     # data passes: a denoiser would move the values
    sc.cycles.max_bounces = 0
    sc.render.film_transparent = True
    sc.render.resolution_x = sc.render.resolution_y = RES; sc.render.resolution_percentage = 100
    w = bpy.data.worlds.new('w'); sc.world = w
    cam = bpy.data.cameras.new('c'); cam.type = 'ORTHO'; cam.ortho_scale = span
    cam_o = bpy.data.objects.new('c', cam); sc.collection.objects.link(cam_o); sc.camera = cam_o
    base_img = body.material_slots[0].material.node_tree.nodes['Principled BSDF'].inputs['Base Color'].links[0].from_node.image
    def m_rgb(nt):
        t = nt.nodes.new('ShaderNodeTexImage'); t.image = base_img; return t.outputs['Color']
    def m_uv(nt):
        return nt.nodes.new('ShaderNodeUVMap').outputs['UV']
    def m_pos(nt):      # + 10 m: emission cannot be negative
        add = nt.nodes.new('ShaderNodeVectorMath'); add.operation = 'ADD'; add.inputs[1].default_value = (10, 10, 10)
        nt.links.new(nt.nodes.new('ShaderNodeNewGeometry').outputs['Position'], add.inputs[0])
        return add.outputs[0]
    mats = {'rgb': emission('rgb', m_rgb), 'uv': emission('uv', m_uv), 'pos': emission('pos', m_pos)}
    orig = [s.material for s in body.material_slots]
    for vi, (yaw, pitch) in enumerate(VIEWS):
        # yaw 0 = from the front (the characters face -y in Blender), positive towards the character's left
        y, p = math.radians(yaw), math.radians(pitch)
        d = Vector((math.sin(y) * math.cos(p), -math.cos(y) * math.cos(p), math.sin(p)))
        cam_o.location = centre + d * 2.0
        cam_o.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
        for tag, m in mats.items():
            out = f'{WORK}/tex/heads/{person}_{vi:02d}_{tag}.' + ('png' if tag == 'rgb' else 'exr')
            if os.path.exists(out): continue
            body.material_slots[0].material = m
            if tag == 'rgb':
                sc.cycles.samples = 16; sc.cycles.pixel_filter_type = 'BLACKMAN_HARRIS'; sc.cycles.filter_width = 1.5
                sc.render.image_settings.file_format = 'PNG'; sc.render.image_settings.color_mode = 'RGBA'; sc.render.image_settings.color_depth = '8'
                sc.view_settings.view_transform = 'Standard'
            else:
                sc.cycles.samples = 1; sc.cycles.pixel_filter_type = 'BOX'; sc.cycles.filter_width = 0.01
                sc.render.image_settings.file_format = 'OPEN_EXR'; sc.render.image_settings.color_mode = 'RGBA'; sc.render.image_settings.color_depth = '32'
            sc.render.filepath = out
            bpy.ops.render.render(write_still=True)
    for s, m in zip(body.material_slots, orig): s.material = m
    print('heads', person, flush=True)


for person in PEOPLE:
    dump(person)
