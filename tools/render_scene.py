"""Render actual 3D views from the saved .blend, never the imagegen reference."""
import bpy
import json
import math
import sys
from pathlib import Path
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/"public"/"renders"
OUTPUT.mkdir(parents=True,exist_ok=True)
scene=bpy.context.scene
scene.render.engine="CYCLES"
scene.cycles.use_denoising=True
scene.cycles.samples=96
scene.cycles.max_bounces=8
scene.cycles.transparent_max_bounces=8
scene.cycles.transmission_bounces=6
try:
    prefs=bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type="METAL"
    prefs.get_devices()
    for d in prefs.devices:
        d.use=d.type=="METAL"
    scene.cycles.device="GPU"
except Exception:
    scene.cycles.device="CPU"
args=sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
draft="--draft" in args
if draft:
    OUTPUT=ROOT/".work"/"renders"
    OUTPUT.mkdir(parents=True,exist_ok=True)
scene.render.resolution_x=1080 if draft else 1600
scene.render.resolution_y=810 if draft else 1200
scene.cycles.samples=24 if draft else 96
views=["Window_Bay","Aisle","Reverse_Bay","Seat_Detail"]
if "--studio-only" in args:
    views=[]
if "--view" in args:
    views=[args[args.index("--view")+1]]
for name in views:
    scene.camera=bpy.data.objects[name]
    scene.render.filepath=str(OUTPUT/(name.lower()+("-draft" if draft else "")+".png"))
    print("RENDER_START",name,flush=True)
    bpy.ops.render.render(write_still=True)
    print("RENDER_COMPLETE",name,flush=True)

if "--all" in args or "--studio-only" in args:
    # A separate studio view proves that the seat is an independent reusable mesh.
    for obj in list(scene.objects):
        if obj.type=="MESH":
            obj.hide_render=True
        elif obj.type=="LIGHT":
            obj.hide_render=True
    seats=bpy.data.objects["Seats_Modular"]
    source=seats.children[0]
    seat=source.copy()
    seat.data=source.data
    seat.parent=None
    scene.collection.objects.link(seat)
    seat.location=(0,0,0)
    seat.rotation_euler=(0,0,0)
    seat.hide_render=False
    background=scene.world.node_tree.nodes.get("Background")
    for link in list(background.inputs["Color"].links):
        scene.world.node_tree.links.remove(link)
    background.inputs["Color"].default_value=(0.15,0.13,0.10,1)
    background.inputs["Strength"].default_value=0.30
    bpy.ops.mesh.primitive_plane_add(size=200)
    ground=bpy.context.object
    ground.location.z=0.065
    mat=bpy.data.materials.new("Studio warm stone")
    mat.diffuse_color=(0.13,0.115,0.09,1)
    mat.use_nodes=True
    p=mat.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value=(0.13,0.115,0.09,1)
    p.inputs["Roughness"].default_value=0.9
    ground.data.materials.append(mat)
    def area(name,position,energy,size):
        data=bpy.data.lights.new(name,"AREA");data.energy=energy;data.size=size
        ob=bpy.data.objects.new(name,data);scene.collection.objects.link(ob)
        ob.location=position
        ob.rotation_euler=(Vector((0,0,0.8))-ob.location).to_track_quat("-Z","Y").to_euler()
    area("Studio key",(-2,-3,4),420,3)
    area("Studio fill",(3,-1,3),240,2.5)
    area("Studio rim",(0,2,3),320,2)
    cam=bpy.data.objects["Seat_Detail"]
    cam.location=(2.15,-2.8,1.95)
    cam.rotation_euler=(Vector((0,0,0.85))-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.data.lens=54
    scene.camera=cam
    scene.render.filepath=str(OUTPUT/"modular-seat.png")
    bpy.ops.render.render(write_still=True)
    print("RENDER_COMPLETE Modular_Seat",flush=True)
