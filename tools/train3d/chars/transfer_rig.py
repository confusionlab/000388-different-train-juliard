"""Blender: put the mesh of GLB B on the skeleton of GLB A (weights copied from A's mesh by nearest surface).
blender -b --python transfer_rig.py -- <rigA.glb> <rigB.glb> <out.glb>"""
import bpy, sys
a, b, out = sys.argv[sys.argv.index("--") + 1:][:3]
bpy.ops.wm.read_factory_settings(use_empty=True)
def imp(path):
    before = set(o.name for o in bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    names = [o.name for o in bpy.data.objects if o.name not in before]
    for n in [n for n in names if n.startswith("Icosphere")]:
        bpy.data.objects.remove(bpy.data.objects[n])
    new = [bpy.data.objects[n] for n in names if not n.startswith("Icosphere")]
    return next(o for o in new if o.type == "ARMATURE"), next(o for o in new if o.type == "MESH")
armA, meshA = imp(a)
armB, meshB = imp(b)
# detach B from its armature, keep its world transform
for m in list(meshB.modifiers):
    meshB.modifiers.remove(m)
mw = meshB.matrix_world.copy(); meshB.parent = None; meshB.matrix_world = mw
meshB.vertex_groups.clear()
bpy.data.objects.remove(armB, do_unlink=True)
for vg in meshA.vertex_groups:
    meshB.vertex_groups.new(name=vg.name)
dt = meshB.modifiers.new("dt", "DATA_TRANSFER")
dt.object = meshA; dt.use_vert_data = True; dt.data_types_verts = {"VGROUP_WEIGHTS"}
dt.vert_mapping = "POLYINTERP_NEAREST"; dt.layers_vgroup_select_src = "ALL"; dt.layers_vgroup_select_dst = "NAME"
bpy.context.view_layer.objects.active = meshB; meshB.select_set(True)
bpy.ops.object.modifier_apply(modifier="dt")
bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
meshB.parent = armA
am = meshB.modifiers.new("Armature", "ARMATURE"); am.object = armA
bpy.data.objects.remove(meshA, do_unlink=True)
bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_yup=True, export_skins=True, export_animations=False,
                          export_image_format="AUTO", export_tangents=False)
print("WROTE", out)
