"""Blender (5.x) script: take RGB MoCap's native GEM-X FBX exports (T-pose rest, world-rollout root), replace the root
motion by the shared-world placement from place.py, and write per-person FBX, one .blend and one .glb with all four.

  blender -b --factory-startup --python fbx_place.py -- <app_export_dir> <placed_dir>
"""
import bpy, sys, os, json
import numpy as np
from mathutils import Matrix

src, out = sys.argv[sys.argv.index('--') + 1:][:2]
PEOPLE = ['cellist', 'violin_left', 'viola_right', 'violin_right']
C = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1.]])     # Y-up world -> Blender Z-up
bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete()
sc = bpy.context.scene
sc.render.fps, sc.render.fps_base = 30, 1.001
sc.unit_settings.system = 'METRIC'; sc.unit_settings.scale_length = 1.0

def bone_heads(arm, names):
    return np.array([np.array(arm.matrix_world @ arm.pose.bones[n].matrix)[:3, 3] for n in names])

arms = {}
for p in PEOPLE:
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=os.path.join(src, p + '.fbx'), use_anim=True, anim_offset=1.0, automatic_bone_orientation=False,
                             use_prepost_rot=True, ignore_leaf_bones=True)
    new = [o for o in bpy.data.objects if o not in before]
    arm = next(o for o in new if o.type == 'ARMATURE')
    for o in new:
        if o is not arm:
            bpy.data.objects.remove(o)
    arm.name = p; arm.data.name = p
    act = arm.animation_data.action; act.name = p + '_motion'
    f0, f1 = (int(round(v)) for v in act.frame_range)
    z = np.load(os.path.join(out, p, p + '_soma.npz'))
    A = z['root_world_from_rollout'].astype(np.float64); names = [str(s) for s in z['joint_names']]; Jw = z['joints_world'][:, :, :3, 3].astype(np.float64)
    n = len(A)
    print(p, 'action frames', f0, f1, 'expected', n, 'armature scale', tuple(round(v, 4) for v in arm.scale), 'rotation mode', arm.pose.bones['Hips'].rotation_mode)
    assert f1 - f0 + 1 == n, 'frame count differs'
    pb = arm.pose.bones['Hips']
    old = []
    for i in range(n):
        sc.frame_set(f0 + i)
        old.append(np.array(arm.matrix_world @ pb.matrix))
    old = np.array(old)
    new_world = np.einsum('ij,fjk,kl,flm->fim', C, A, np.linalg.inv(C), old)
    inv_obj = np.linalg.inv(np.array(arm.matrix_world))
    prev = None
    for i in range(n):
        sc.frame_set(f0 + i)
        pb.matrix = Matrix((inv_obj @ new_world[i]).tolist())
        if pb.rotation_mode == 'QUATERNION':
            q = pb.rotation_quaternion.copy()
            if prev is not None and q.dot(prev) < 0:
                q.negate(); pb.rotation_quaternion = q
            prev = q
            pb.keyframe_insert('rotation_quaternion', frame=f0 + i)
        else:
            pb.keyframe_insert('rotation_euler', frame=f0 + i)
        pb.keyframe_insert('location', frame=f0 + i)
    err = 0
    for i in (0, n // 3, n // 2, n - 1):
        sc.frame_set(f0 + i); bpy.context.view_layer.update()
        err = max(err, np.abs(bone_heads(arm, names) - (Jw[i] @ C[:3, :3].T)).max())
    print(p, 'placed armature vs npz joints: max error %.3f mm' % (err * 1000))
    arms[p] = (arm, f0, f1, names, Jw)
sc.frame_start, sc.frame_end = f0, f1

# camera matching camera.json
cam = json.load(open(os.path.join(out, 'camera.json')))
cd = bpy.data.cameras.new('source_camera'); co = bpy.data.objects.new('source_camera', cd); sc.collection.objects.link(co)
cd.sensor_fit = 'HORIZONTAL'; cd.sensor_width = 36.0; cd.lens = cam['fx'] * 36.0 / cam['image_size'][0]
M = np.eye(4); M[:3, :3] = np.array(cam['R_cam_to_world']) @ np.diag([1, -1, -1.]); M[:3, 3] = cam['position']
co.matrix_world = Matrix((C @ M).tolist()); sc.camera = co
sc.render.resolution_x, sc.render.resolution_y = cam['image_size']

def joint_mesh(arm, names):
    """One vertex per joint, skinned 1:1. Without a skinned mesh Blender's FBX exporter writes no bind pose and the
    T-pose rest would be lost on import (the first animation frame would become the rest pose)."""
    bones = arm.data.bones
    me = bpy.data.meshes.new(arm.name + '_joints')
    me.from_pydata([tuple(bones[n].head_local) for n in names], [(i, names.index(bones[n].parent.name)) for i, n in enumerate(names) if bones[n].parent], [])
    ob = bpy.data.objects.new(arm.name + '_joints', me); sc.collection.objects.link(ob)
    ob.parent = arm
    for i, n in enumerate(names):
        ob.vertex_groups.new(name=n).add([i], 1.0, 'REPLACE')
    ob.modifiers.new('Armature', 'ARMATURE').object = arm
    return ob

sticks = {p: joint_mesh(a[0], a[3]) for p, a in arms.items()}
for p, (arm, f0, f1, names, Jw) in arms.items():
    bpy.ops.object.select_all(action='DESELECT'); arm.select_set(True); sticks[p].select_set(True); bpy.context.view_layer.objects.active = arm
    bpy.ops.export_scene.fbx(filepath=os.path.join(out, p, p + '.fbx'), use_selection=True, object_types={'ARMATURE', 'MESH'}, add_leaf_bones=False, mesh_smooth_type='OFF',
                             bake_anim=True, bake_anim_use_all_bones=True, bake_anim_use_nla_strips=False, bake_anim_use_all_actions=False,
                             bake_anim_force_startend_keying=True, bake_anim_step=1.0, bake_anim_simplify_factor=0.0,
                             axis_forward='-Z', axis_up='Y')
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, 'quartet.blend'))
try:
    bpy.ops.object.select_all(action='DESELECT')
    for arm, *_ in arms.values():
        arm.select_set(True)
    bpy.ops.export_scene.gltf(filepath=os.path.join(out, 'quartet.glb'), export_format='GLB', use_selection=True, export_animations=True,
                              export_yup=True, export_force_sampling=True, export_frame_range=True, export_optimize_animation_size=False)
except Exception as e:
    print('GLB export failed:', e)

# re-import every delivered FBX into an empty scene and compare with the npz joints
for p, (_, f0, f1, names, Jw) in arms.items():
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete()
    bpy.ops.import_scene.fbx(filepath=os.path.join(out, p, p + '.fbx'), use_anim=True, anim_offset=1.0, automatic_bone_orientation=False,
                             use_prepost_rot=True, ignore_leaf_bones=False)
    arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
    a0, a1 = (int(round(v)) for v in arm.animation_data.action.frame_range)
    err = 0
    for i in range(0, len(Jw), 15):
        bpy.context.scene.frame_set(a0 + i); bpy.context.view_layer.update()
        err = max(err, np.abs(bone_heads(arm, names) - (Jw[i] @ C[:3, :3].T)).max())
    rest = arm.data.bones
    span = (arm.matrix_world @ rest['LeftHand'].head_local - arm.matrix_world @ rest['RightHand'].head_local).length
    me = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    bpy.context.scene.frame_set(a0 + 200); dg = bpy.context.evaluated_depsgraph_get()
    ev = me[0].evaluated_get(dg); vv = np.array([np.array(ev.matrix_world @ v.co) for v in ev.data.vertices])
    print('   skinned joint mesh vs npz at frame 200: %.3f mm' % (np.abs(vv - Jw[200] @ C[:3, :3].T).max() * 1000))
    print('REIMPORT', p, 'frames', a0, a1, 'bones', len(arm.data.bones), 'scale', tuple(round(v, 4) for v in arm.scale),
          'max joint error vs npz %.3f mm' % (err * 1000), 'rest wrist span %.3f m' % span,
          'rest hips z %.3f' % (arm.matrix_world @ rest['Hips'].head_local).z)
