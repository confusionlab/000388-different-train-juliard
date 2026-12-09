"""Quick workbench views of whatever .blend is open: blender -b file.blend -P bl_cloth_peek.py -- out_prefix frames(comma, 'rest' allowed) views(comma) [hide=name,name] [res=900]"""
import bpy, sys, math
from mathutils import Vector
a = sys.argv[sys.argv.index("--") + 1:]
prefix, frames, views = a[0], a[1].split(","), a[2].split(",")
kw = dict(x.split("=") for x in a[3:])
sc = bpy.context.scene
for n in kw.get("hide", "").split(","):
    if n in bpy.data.objects: bpy.data.objects[n].hide_render = True
sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading; sh.light = "STUDIO"; sh.color_type = "OBJECT"; sh.show_cavity = True; sh.cavity_type = "BOTH"; sh.show_object_outline = False
sc.render.resolution_x = sc.render.resolution_y = int(kw.get("res", 900))
sc.world = sc.world or bpy.data.worlds.new("w")
sc.view_settings.view_transform = "Standard"
cam = bpy.data.objects.new("peek_cam", bpy.data.cameras.new("peek_cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"
tgt = Vector([float(v) for v in kw.get("target", "0,-0.1,0.65").split(",")]); cam.data.ortho_scale = float(kw.get("size", 1.5))
V = {"front": (0, -1, 0), "back": (0, 1, 0), "left": (1, 0, 0), "right": (-1, 0, 0), "top": (0, -0.001, 1), "q3l": (0.7, -0.7, 0.25), "q3r": (-0.7, -0.7, 0.25), "bl": (0.7, 0.7, 0.3), "br": (-0.7, 0.7, 0.3), "under": (0, -0.3, -1)}
mh = bpy.data.objects.get("mh_cellist")
for f in frames:
    if f == "rest":
        for o in bpy.data.objects:
            if o.type == "ARMATURE": o.data.pose_position = "REST"
        sc.frame_set(0)
    else:
        for o in bpy.data.objects:
            if o.type == "ARMATURE": o.data.pose_position = "POSE"
        sc.frame_set(int(f))
    for v in views:
        d = Vector(V[v]).normalized(); cam.location = tgt + d * 5
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = f"{prefix}_{f}_{v}.png"; bpy.ops.render.render(write_still=True)
