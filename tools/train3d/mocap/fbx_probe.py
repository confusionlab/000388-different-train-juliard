import bpy, sys
for path in sys.argv[sys.argv.index('--') + 1:]:
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete()
    bpy.ops.import_scene.fbx(filepath=path, use_anim=True, anim_offset=1.0, automatic_bone_orientation=False, use_prepost_rot=True, ignore_leaf_bones=False)
    arm = next(o for o in bpy.context.scene.objects if o.type == 'ARMATURE')
    b = arm.data.bones; mw = arm.matrix_world
    g = lambda n: mw @ b[n].head_local
    print('PROBE', path.split('/')[-2:], 'bones', len(b), 'frames', tuple(arm.animation_data.action.frame_range), 'fps', bpy.context.scene.render.fps, bpy.context.scene.render.fps_base,
          'rest: hips', tuple(round(v, 3) for v in g('Hips')), 'wrist span %.3f' % (g('LeftHand') - g('RightHand')).length,
          'Lwrist', tuple(round(v, 3) for v in g('LeftHand')), 'head', tuple(round(v, 3) for v in g('Head')), 'Lfoot', tuple(round(v, 3) for v in g('LeftFoot')))
