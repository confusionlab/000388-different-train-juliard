"""Build the carriage from authored geometry and imagegen texture scans.

Blender 5.2:
  blender --background --factory-startup --python tools/build_scene.py
  blender models/train-interior.blend --background --python tools/render_scene.py

This runs in a separate background process, never in an existing Blender session.
All lengths are metres; Z up, carriage along Y, seat faces local -Y.
"""

import bpy
import json
import math
import os
import random
import sys
import time
from pathlib import Path
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "public" / "textures"
OUT = ROOT / "public" / "models"
SOURCE = OUT
for folder in (TEX, OUT, SOURCE, ROOT / ".work"):
    folder.mkdir(parents=True, exist_ok=True)
random.seed(388)
START = time.time()


def log(message):
    print("[TRAIN %.1fs] %s" % (time.time() - START, message), flush=True)


bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
for datablocks in (bpy.data.materials, bpy.data.meshes, bpy.data.curves, bpy.data.cameras):
    for block in list(datablocks):
        if block.users == 0:
            datablocks.remove(block)

scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.length_unit = "METERS"
scene.render.engine = "CYCLES"
scene.cycles.samples = 64
scene.cycles.use_denoising = True
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices()
    for device in prefs.devices:
        device.use = device.type == "METAL"
    scene.cycles.device = "GPU"
except Exception as error:
    log("Using CPU: %s" % error)
scene.view_settings.view_transform = "AgX"
scene.render.image_settings.file_format = "PNG"
scene.render.resolution_x = 1440
scene.render.resolution_y = 1080
scene.render.resolution_percentage = 100
scene.render.film_transparent = False
scene.world.use_nodes = True
wn = scene.world.node_tree.nodes
wn.clear()
sky = wn.new("ShaderNodeTexSky")
sky.sky_type = "MULTIPLE_SCATTERING"
sky.sun_elevation = math.radians(32)
sky.sun_rotation = math.radians(145)
sky.sun_intensity = 0.35
sky.altitude = 0.2
bg = wn.new("ShaderNodeBackground")
bg.inputs["Strength"].default_value = 0.22
wo = wn.new("ShaderNodeOutputWorld")
scene.world.node_tree.links.new(sky.outputs["Color"], bg.inputs["Color"])
scene.world.node_tree.links.new(bg.outputs[0], wo.inputs["Surface"])

MATERIALS = {}
MATERIAL_METADATA = []


def image_node(nodes, path, name, noncolor=False):
    node = nodes.new("ShaderNodeTexImage")
    node.name = node.label = name
    node.image = bpy.data.images.load(str(path), check_existing=True)
    if noncolor:
        node.image.colorspace_settings.name = "Non-Color"
    node.interpolation = "Linear"
    node.extension = "REPEAT"
    return node


def material(identifier, roughness, relief, metal=0, sheen=0):
    """Bake tangent normals and roughness from the generated material scan.

    Baking here is 3D shader evaluation, not an AI-generated normal-map guess.
    The resulting image maps are shared between Blender, GLB, and the viewer.
    """
    name = identifier.replace("-", " ").title()
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    n, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = n.get("Principled BSDF")
    base = image_node(n, TEX / (identifier + "_basecolor.png"), "Imagegen base color")
    base.location = (-700, 300)
    links.new(base.outputs["Color"], bsdf.inputs["Base Color"])
    factors = {
        "walnut-panels": (0.65,0.70,0.74),
        "walnut-trim": (0.72,0.74,0.75),
        "carved-walnut": (0.70,0.75,0.76),
        "olive-velvet": (0.64,0.72,0.43),
    }
    if identifier in factors:
        tint=n.new("ShaderNodeMix")
        tint.data_type="RGBA"
        tint.blend_type="MULTIPLY"
        tint.inputs[0].default_value=1.0
        tint.inputs[7].default_value=(*factors[identifier],1)
        tint.location=(-350,300)
        links.new(base.outputs["Color"],tint.inputs[6])
        links.new(tint.outputs[2],bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Sheen Weight"].default_value = sheen
    bsdf.inputs["Sheen Roughness"].default_value = 0.5
    if identifier in ("walnut-panels", "walnut-trim", "carved-walnut"):
        bsdf.inputs["Coat Weight"].default_value = 0.27
        bsdf.inputs["Coat Roughness"].default_value = 0.28

    normal_path = TEX / (identifier + "_normal.png")
    rough_path = TEX / (identifier + "_roughness.png")
    if not normal_path.exists() or not rough_path.exists():
        bpy.ops.mesh.primitive_plane_add(size=1)
        plane = bpy.context.object
        plane.name = "_MaterialBake"
        plane.data.materials.append(mat)
        grey = n.new("ShaderNodeRGBToBW")
        links.new(base.outputs["Color"], grey.inputs[0])
        bump = n.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.6
        bump.inputs["Distance"].default_value = relief
        links.new(grey.outputs[0], bump.inputs["Height"])
        links.new(bump.outputs[0], bsdf.inputs["Normal"])
        ramp = n.new("ShaderNodeMapRange")
        ramp.inputs["From Min"].default_value = 0
        ramp.inputs["From Max"].default_value = 1
        ramp.inputs["To Min"].default_value = max(0.1, roughness - 0.09)
        ramp.inputs["To Max"].default_value = min(0.98, roughness + 0.09)
        links.new(grey.outputs[0], ramp.inputs["Value"])
        links.new(ramp.outputs["Result"], bsdf.inputs["Roughness"])
        scene.render.bake.use_clear = True
        scene.render.bake.margin = 2
        scene.cycles.samples = 1
        for typ, path in (("NORMAL", normal_path), ("ROUGHNESS", rough_path)):
            log("Baking %s %s" % (identifier, typ))
            target = bpy.data.images.new(identifier + "_" + typ.lower(), 1024, 1024, alpha=False)
            target.colorspace_settings.name = "Non-Color"
            dst = n.new("ShaderNodeTexImage")
            dst.image = target
            n.active = dst
            bpy.ops.object.bake(type=typ)
            target.filepath_raw = str(path)
            target.file_format = "PNG"
            target.save()
            n.remove(dst)
            bpy.data.images.remove(target)
        for node in (grey, bump, ramp):
            n.remove(node)
        bpy.data.objects.remove(plane, do_unlink=True)
    normal = image_node(n, normal_path, "Baked tangent normal", True)
    normal.location = (-700, -100)
    normalmap = n.new("ShaderNodeNormalMap")
    normalmap.location = (-380, -70)
    links.new(normal.outputs["Color"], normalmap.inputs["Color"])
    links.new(normalmap.outputs["Normal"], bsdf.inputs["Normal"])
    rough = image_node(n, rough_path, "Baked roughness", True)
    rough.location = (-700, -400)
    links.new(rough.outputs["Color"], bsdf.inputs["Roughness"])
    bsdf.location = (0, 150)
    mat["source"] = "imagegen base color; Blender-baked tangent normal and roughness"
    MATERIALS[identifier] = mat
    MATERIAL_METADATA.append({
        "id": identifier, "baseColor": identifier + "_basecolor.png",
        "normal": identifier + "_normal.png", "roughness": identifier + "_roughness.png",
        "metallic": metal, "roughnessCenter": roughness,
    })
    return mat


def plain_material(name, color, roughness=0.4, metal=0, transmission=0, emission=0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    p = mat.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Roughness"].default_value = roughness
    p.inputs["Metallic"].default_value = metal
    p.inputs["Transmission Weight"].default_value = transmission
    p.inputs["IOR"].default_value = 1.45
    if emission:
        p.inputs["Emission Color"].default_value = (*color, 1)
        p.inputs["Emission Strength"].default_value = emission
    return mat


def empty(name, parent=None):
    ob = bpy.data.objects.new(name, None)
    scene.collection.objects.link(ob)
    ob.empty_display_type = "PLAIN_AXES"
    ob.empty_display_size = 0.15
    ob.parent = parent
    return ob


def smooth(obj):
    if obj.type == "MESH":
        for face in obj.data.polygons:
            face.use_smooth = True


def box_uv(obj, scale=0.6):
    mesh = obj.data
    uv = mesh.uv_layers.active or mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        axis = max(range(3), key=lambda i: abs(poly.normal[i]))
        for loop in poly.loop_indices:
            p = mesh.vertices[mesh.loops[loop].vertex_index].co
            coords = (p.y, p.z) if axis == 0 else ((p.x, p.z) if axis == 1 else (p.x, p.y))
            uv.data[loop].uv = (coords[0] / scale + 0.37, coords[1] / scale + 0.19)


def cube(name, loc, dims, mat, bevel=0.008, parent=None, uv_scale=0.6):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    box_uv(ob, uv_scale)
    ob.data.materials.append(mat)
    ob.parent = parent
    if bevel:
        mod = ob.modifiers.new("Soft manufactured edges", "BEVEL")
        mod.width = bevel
        mod.segments = 2
        mod.affect = "EDGES"
        mod.harden_normals = True
        weighted = ob.modifiers.new("Face weighted normals", "WEIGHTED_NORMAL")
        weighted.keep_sharp = True
    return ob


def mesh(name, verts, faces, mat, parent=None, uv=None, smoothing=True):
    data = bpy.data.meshes.new(name + " mesh")
    data.from_pydata(verts, [], faces)
    data.update()
    ob = bpy.data.objects.new(name, data)
    scene.collection.objects.link(ob)
    ob.parent = parent
    ob.data.materials.append(mat)
    if uv:
        layer = data.uv_layers.new(name="UVMap")
        for poly in data.polygons:
            for li in poly.loop_indices:
                layer.data[li].uv = uv[data.loops[li].vertex_index]
    else:
        box_uv(ob)
    if smoothing:
        smooth(ob)
    return ob


def tube(name, points, radius, mat, parent=None, closed=False, sides=6):
    bpy.ops.object.select_all(action="DESELECT")
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 1
    curve.bevel_depth = radius
    curve.resolution_u = 1
    curve.bevel_resolution = 1 if sides <= 6 else 2
    curve.use_fill_caps = True
    s = curve.splines.new("POLY")
    s.points.add(len(points) - 1)
    for p, co in zip(s.points, points):
        p.co = (*co, 1)
    s.use_cyclic_u = closed
    ob = bpy.data.objects.new(name, curve)
    scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.convert(target="MESH")
    ob = bpy.context.object
    ob.data.materials.append(mat)
    ob.parent = parent
    ob.select_set(False)
    smooth(ob)
    if not ob.data.uv_layers:
        box_uv(ob, 0.2)
    return ob


def sphere(name, pos, scale, mat, parent=None, segments=12, rings=8):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings, location=pos)
    ob = bpy.context.object
    ob.name = name
    ob.scale = scale if hasattr(scale, "__len__") else (scale,) * 3
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ob.data.materials.append(mat)
    ob.parent = parent
    smooth(ob)
    return ob


def lathe(name, profile, mat, parent=None, sides=20, pos=(0, 0, 0)):
    verts, uv = [], []
    for j, (radius, z) in enumerate(profile):
        for i in range(sides + 1):
            angle = math.tau * i / sides
            verts.append((pos[0] + radius * math.cos(angle), pos[1] + radius * math.sin(angle), pos[2] + z))
            uv.append((i / sides, j / (len(profile) - 1)))
    faces = []
    for j in range(len(profile) - 1):
        for i in range(sides):
            a = j * (sides + 1) + i
            faces.append((a, a + 1, a + sides + 2, a + sides + 1))
    return mesh(name, verts, faces, mat, parent, uv)


def rounded_path(w, h, radius, steps=8):
    points = []
    for cx, cy, start in ((w/2-radius, h/2-radius, 0), (-w/2+radius, h/2-radius, 90),
                           (-w/2+radius, -h/2+radius, 180), (w/2-radius, -h/2+radius, 270)):
        for j in range(steps + 1):
            a = math.radians(start + j * 90 / steps)
            points.append((cx + radius * math.cos(a), cy + radius * math.sin(a)))
    return points


def ring_x(name, x, y, z, w, h, radius, mat, parent, thickness=0.06, depth=0.035):
    """Contoured wood moulding around a real window opening, in the YZ plane."""
    profiles = [(0, 0), (0.01, -0.008), (0.026, -depth), (thickness-0.009, -depth),
                (thickness, -0.012), (thickness, 0.015)]
    sign = 1 if x > 0 else -1
    verts, uv = [], []
    for inset, offset in profiles:
        for a, b in rounded_path(w - 2*inset, h - 2*inset, max(0.025, radius-inset)):
            verts.append((x + sign * offset, y + a, z + b))
            uv.append((a / 0.65 + 0.5, b / 0.65 + 0.5))
    count = len(verts) // len(profiles)
    faces = [(j*count+i, j*count+(i+1)%count, (j+1)*count+(i+1)%count, (j+1)*count+i)
             for j in range(len(profiles)-1) for i in range(count)]
    return mesh(name, verts, faces, mat, parent, uv)


def panel_x(name, x, y, z, w, h, mat, parent):
    verts = [(x, y-w/2, z-h/2), (x, y+w/2, z-h/2),
             (x, y+w/2, z+h/2), (x, y-w/2, z+h/2)]
    return mesh(name, verts, [(0,1,2,3)], mat, parent,
                [(0,0),(1,0),(1,1),(0,1)], smoothing=False)


def join_meshes(objects, name, parent=None):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objects:
        ob.hide_set(False)
        ob.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.object.convert(target="MESH")
    bpy.ops.object.join()
    ob = bpy.context.object
    ob.name = name
    bpy.context.scene.cursor.location = (0,0,0)
    bpy.ops.object.origin_set(type="ORIGIN_CURSOR")
    triangulate=ob.modifiers.new("Portable tangent-space triangles","TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=triangulate.name)
    ob.parent = parent
    return ob


def descendant_meshes(parent):
    return [o for o in parent.children_recursive if o.type == "MESH"]


def camera(name, position, target, focal=27):
    data = bpy.data.cameras.new(name)
    ob = bpy.data.objects.new(name, data)
    scene.collection.objects.link(ob)
    ob.location = position
    ob.rotation_euler = (Vector(target)-ob.location).to_track_quat("-Z", "Y").to_euler()
    data.lens = focal
    data.clip_start = 0.025
    data.clip_end = 150
    return ob


def light(name, pos, power, color, size, target=None, kind="AREA"):
    data = bpy.data.lights.new(name, kind)
    data.energy = power
    data.color = color
    if kind == "AREA":
        data.shape = "RECTANGLE"
        data.size = size
        data.size_y = size
    else:
        data.shadow_soft_size = size
    ob = bpy.data.objects.new(name, data)
    scene.collection.objects.link(ob)
    ob.location = pos
    ob.visible_camera=False
    ob.visible_glossy=False
    if target:
        ob.rotation_euler = (Vector(target)-ob.location).to_track_quat("-Z","Y").to_euler()
    return ob


def build_seat(parent):
    """One reusable two-person bench. Every copy shares this mesh, not the shell."""
    before = set(bpy.data.objects)
    wood, velvet, brass = MATERIALS["walnut-trim"], MATERIALS["olive-velvet"], MATERIALS["aged-brass"]
    dark = plain_material("Velvet seam shadow", (0.029, 0.035, 0.012), 0.92)
    cube("Seat underframe", (0,-0.04,0.43), (1.08,0.78,0.13), wood, 0.025)
    cube("Seat back frame", (0,0.335,1.03), (1.09,0.095,0.98), wood, 0.025)
    cube("Back upper crest", (0,0.335,1.51), (1.14,0.12,0.06), wood, 0.024)
    profile = [(-0.43,0.36),(-0.43,0.79),(-0.40,0.84),(-0.34,0.86),(-0.28,0.82),
               (-0.27,0.71),(-0.08,0.73),(0.11,0.86),(0.13,1.29),(0.08,1.36),
               (0.09,1.44),(0.17,1.51),(0.30,1.52),(0.39,1.47),(0.43,1.36),(0.43,0.36)]
    # Closed Catmull-Rom outline replaces an angular cutout with continuous curves.
    outline=[]
    for k in range(len(profile)):
        p0,p1,p2,p3=[Vector(profile[q%len(profile)]) for q in (k-1,k,k+1,k+2)]
        for step in range(4):
            t=step/4
            p=0.5*((2*p1)+(-p0+p2)*t+(2*p0-5*p1+4*p2-p3)*t*t+(-p0+3*p1-3*p2+p3)*t*t*t)
            outline.append(tuple(p))
    profile=outline
    for side in (-1,1):
        x = side*0.555
        verts = [(x+dx,y,z) for dx in (-0.027,0.027) for y,z in profile]
        count = len(profile)
        faces = [tuple(range(count-1,-1,-1)),tuple(range(count,2*count))]
        faces += [(i,(i+1)%count,(i+1)%count+count,i+count) for i in range(count)]
        panel = mesh("Sculpted walnut end", verts, faces, wood, smoothing=False)
        bevel = panel.modifiers.new("Rounded hand-carved edges","BEVEL")
        bevel.width, bevel.segments = 0.012, 3
        panel.modifiers.new("Walnut normals","WEIGHTED_NORMAL")
        # Raised edge follows the actual sculpted profile.
        tube("End-panel raised moulding",[(x+side*0.032,y,z) for y,z in profile],0.006,wood,closed=True)
        cube("Padded velvet arm", (x,-0.12,0.83),(0.115,0.59,0.085),velvet,0.04)
        tube("Armrest piping", [(x+a,-0.12+b,0.847) for a,b in rounded_path(0.112,0.58,0.05)],0.0023,velvet,closed=True)
        # Pierced brass grab handle on top of the polished seat end.
        tube("Brass seat-end grab",[(x+side*0.033,0.10+0.15*i/16,1.50+0.09*math.sin(math.pi*i/16))
                                    for i in range(17)],0.012,brass,sides=10)
        for y in (-0.31,0.29):
            lathe("Turned walnut leg",[(0.022,0.08),(0.031,0.09),(0.031,0.12),(0.022,0.16),
                                       (0.025,0.24),(0.035,0.30),(0.032,0.38),(0.042,0.40)],
                  wood,sides=14,pos=(x-side*0.035,y,0))
            lathe("Brass leg shoe",[(0.023,0.075),(0.024,0.09),(0.026,0.12),(0.025,0.13)],
                  brass,sides=14,pos=(x-side*0.035,y,0))
        cube("Brass end reinforcement",(x+side*0.031,0.30,0.73),(0.008,0.047,0.35),brass,0.012)
        for z in (0.59,0.72,0.86):
            sphere("Reinforcement rivet",(x+side*0.038,0.30,z),(0.004,0.009,0.009),brass,segments=8,rings=4)
        # Small rosette is a mapped carved inset, framed by actual raised timber.
        inset = panel_x("Carved seat rosette",x+side*0.030,0.255,1.26,0.18,0.18,MATERIALS["carved-walnut"],None)
        # Decorative brass tacks catch close-view highlights.
        for j in range(20):
            sphere("Arm upholstery tack",(x+side*0.050,-0.37+j*0.027,0.807),(0.004,0.004,0.004),brass,segments=6,rings=4)

    buttons = []
    for row in range(5):
        z = 0.72+row*0.17
        for col in range(5):
            x = -0.40+col*0.20+(0.10 if row%2 else 0)
            if x < 0.48:
                buttons.append((x,z))

    def back_surface(x,z):
        u=(x+0.40)/0.20+(z-0.72)/0.34
        v=(x+0.40)/0.20-(z-0.72)/0.34
        puff=abs(math.sin(math.pi*u)*math.sin(math.pi*v))**0.47
        edge=max(0,min(1,(0.515-abs(x))/0.045,(z-0.635)/0.04,(1.49-z)/0.045))
        d=min(((x-bx)/0.021)**2+((z-bz)/0.021)**2 for bx,bz in buttons)
        wrinkle=0.0012*math.sin(x*180+z*37)*math.exp(-d*0.22)
        return 0.225+0.10*(z-0.66)-edge*(0.022+0.052*puff)+0.016*math.exp(-d)+wrinkle

    verts,uv,faces=[],[],[]
    nx,nz=56,44
    for j in range(nz+1):
        z=0.645+j/nz*0.83
        for i in range(nx+1):
            x=-0.515+i/nx*1.03
            verts.append((x,back_surface(x,z),z))
            uv.append((x/0.40+0.5,z/0.40))
    for j in range(nz):
        for i in range(nx):
            a=j*(nx+1)+i
            faces.append((a,a+1,a+nx+2,a+nx+1))
    ob=mesh("Diamond-tufted velvet back",verts,faces,velvet,uv=uv)
    # Hidden back faces are supplied by the solid timber backing.
    for side in (-1,1):
        lathe("Velvet wing bolster",[(0,0),(0.035,0.015),(0.052,0.09),(0.050,0.48),
                                    (0.058,0.62),(0.045,0.69),(0,0.72)],
              velvet,sides=16,pos=(side*0.49,0.225,0.72))
    for x,z in buttons:
        sphere("Fabric-covered tuft button",(x,back_surface(x,z)-0.005,z),(0.012,0.007,0.012),velvet,segments=10,rings=6)
    tube("Back upholstery welt",[(x,back_surface(x,z)-0.002,z) for x,z in
         [(a,1.060+b) for a,b in rounded_path(1.03,0.83,0.055)]],0.0035,velvet,closed=True)

    # Rounded seat cushion with shallow stitched depressions; closed below.
    verts,uv,faces=[],[],[]
    nx,ny=40,28
    for j in range(ny+1):
        y=-0.435+j/ny*0.72
        for i in range(nx+1):
            x=-0.515+i/nx*1.03
            edge=(max(0,1-(x/0.52)**6)*max(0,1-((y+0.075)/0.36)**6))**0.4
            tuft=0.010*math.exp(-min(((x-bx)/0.05)**2+((y-by)/0.05)**2
                                  for bx in (-0.32,0,0.32) for by in (-0.23,0.10)))
            z=0.515+0.073*edge-tuft
            verts.append((x,y,z));uv.append((x/0.40,y/0.40))
    for j in range(ny):
        for i in range(nx):
            a=j*(nx+1)+i;faces.append((a,a+1,a+nx+2,a+nx+1))
    ob=mesh("Rounded velvet seat cushion",verts,faces,velvet,uv=uv)
    cube("Cushion rounded side band",(0,-0.075,0.49),(1.03,0.72,0.075),velvet,0.028)
    tube("Seat cushion piping",[(a,-0.075+b,0.52) for a,b in rounded_path(1.03,0.72,0.08)],0.0035,velvet,closed=True)
    # Tacked upholstery border, deliberately modeled at low radial resolution.
    for i in range(32):
        sphere("Front upholstery tack",(-0.48+i*0.031,-0.442,0.478),0.0038,brass,segments=6,rings=4)
    for side in (-1,1):
        for j in range(20):
            z=0.69+j*0.038
            sphere("Back upholstery tack",(side*0.507,back_surface(side*0.507,z)-0.006,z),0.0035,brass,segments=6,rings=4)
    objects=[o for o in bpy.data.objects if o not in before and o.type=="MESH"]
    result=join_meshes(objects,"Seat_Module",parent)
    result["assetType"]="modular-seat"
    result["description"]="Reusable two-person velvet bench with walnut frame; independent from carriage"
    result["pivot"]="Floor center, local -Y forward"
    result["width_m"]=1.18
    result["depth_m"]=0.88
    result["height_m"]=1.61
    return result


def build_floor(parent):
    wood=MATERIALS["walnut-trim"]
    cube("Oak floor deck",(0,0,0.025),(3.18,12.85,0.10),MATERIALS["oak-floor"],0.018,parent,0.9)
    for side in (-1,1):
        cube("Walnut skirting",(side*1.50,0,0.17),(0.10,12.6,0.22),wood,0.016,parent)
        cube("Skirting brass bead",(side*1.445,0,0.28),(0.011,12.55,0.012),MATERIALS["aged-brass"],0.004,parent)
    # A single mapped width with vertical-only repeat preserves both woven borders.
    ob=cube("Persian aisle runner",(0,0,0.087),(0.73,12.0,0.014),MATERIALS["runner-carpet"],0.005,parent)
    layer=ob.data.uv_layers.active
    for poly in ob.data.polygons:
        for li in poly.loop_indices:
            p=ob.data.vertices[ob.data.loops[li].vertex_index].co
            layer.data[li].uv=((p.x+0.365)/0.73,p.y/1.45)
    for y in (-6.12,6.12):
        cube("Brass threshold",(0,y,0.095),(0.83,0.15,0.022),MATERIALS["aged-brass"],0.008,parent)


def build_side(parent, side):
    walnut,trim,brass=MATERIALS["walnut-panels"],MATERIALS["walnut-trim"],MATERIALS["aged-brass"]
    x=side*1.56
    cube("Lower walnut wall",(x,0,0.50),(0.12,12.6,0.86),walnut,0.012,parent)
    cube("Window header board",(x,0,2.44),(0.12,12.6,0.47),walnut,0.01,parent)
    for z,thick,dep in ((0.88,0.055,0.13),(0.95,0.025,0.16),(2.23,0.06,0.15),(2.65,0.10,0.17)):
        cube("Continuous walnut moulding",(x-side*0.025,0,z),(dep,12.62,thick),trim,0.01,parent)
    pitch=1.375
    for j in range(10):
        y=-6.1875+j*pitch
        cube("Window pilaster",(x-side*0.012,y,1.60),(0.15,0.225,1.50),trim,0.018,parent)
        for offset in (-0.055,0,0.055):
            cube("Pilaster fluting",(x-side*0.092,y+offset,1.59),(0.009,0.012,1.28),walnut,0.004,parent)
    for j in range(9):
        y=-5.5+j*pitch
        ring_x("Sculpted rounded window",x-side*0.045,y,1.59,1.16,1.40,0.13,trim,parent,0.070,0.045)
        ring_x("Slim brass window gasket",x-side*0.075,y,1.59,1.025,1.265,0.070,brass,parent,0.008,0.008)
        window=panel_x("Clear window glass",x+side*0.015,y,1.59,1.02,1.26,GLASS,parent)
        window.visible_shadow=False
        for oy in (-0.44,0.44):
            cube("Window handle plate",(x-side*0.105,y+oy,1.19),(0.008,0.035,0.22),brass,0.012,parent)
            tube("Brass window pull",[(x-side*(0.11+0.035*math.sin(math.pi*i/16)),y+oy,1.10+0.17*i/16)
                                      for i in range(17)],0.007,brass,parent)
        cube("Sash latch",(x-side*0.11,y,0.978),(0.065,0.095,0.018),brass,0.008,parent)
        # Mapped raised wood inset below each opening.
        ring_x("Lower panel moulding",x-side*0.069,y,0.53,1.14,0.48,0.055,trim,parent,0.025,0.012)
        # Decorative inset above the window: normal-mapped relief on solid timber.
        panel_x("Carved acanthus overdoor",x-side*0.068,y,2.39,0.63,0.22,MATERIALS["carved-walnut"],parent)


def mirror_panel(name, center, w, h, parent, rotate=False):
    x,y,z=center
    wood=MATERIALS["walnut-trim"]
    cube(name,(x,y,z),(w,0.012,h),MIRROR,0.008,parent)
    for dx in (-w/2-0.027,w/2+0.027):
        cube("Mirror carved upright",(x+dx,y,z),(0.054,0.064,h+0.105),wood,0.012,parent)
    for dz in (-h/2-0.027,h/2+0.027):
        cube("Mirror raised rail",(x,y,z+dz),(w+0.105,0.064,0.054),wood,0.012,parent)
    for dx in (-w/2,w/2):
        cube("Mirror brass fillet",(x+dx,y-0.020,z),(0.006,0.010,h),MATERIALS["aged-brass"],0.002,parent)


def build_partitions(parent):
    # Low transverse timber dividers leave the central passage entirely open.
    for y in (-5.5,-2.75,0,2.75,5.5):
        group=empty("Compartment divider %+.2f"%y,parent)
        for side in (-1,1):
            x=side*0.965
            cube("Walnut compartment partition",(x,y,1.46),(1.10,0.085,1.94),MATERIALS["walnut-panels"],0.024,group)
            cube("Divider aisle post",(side*0.411,y,1.45),(0.070,0.12,1.98),MATERIALS["walnut-trim"],0.018,group)
            cube("Divider crown",(x,y,2.44),(1.16,0.14,0.095),MATERIALS["walnut-trim"],0.026,group)
            for facing in (-1,1):
                mirror_panel("Compartment mirror",(x,y+facing*0.058,1.96),0.80,0.46,group)
                cube("Mirror label plate",(x,y+facing*0.072,1.64),(0.12,0.012,0.027),MATERIALS["aged-brass"],0.012,group)
                cube("Partition lower inset",(x,y+facing*0.048,0.99),(0.92,0.012,0.70),MATERIALS["walnut-trim"],0.014,group)


def build_ends(parent):
    wood,trim=MATERIALS["walnut-panels"],MATERIALS["walnut-trim"]
    brass=MATERIALS["aged-brass"]
    for side in (-1,1):
        y=side*6.32
        for x in (-0.995,0.995):
            cube("End wall panel",(x,y,1.34),(1.08,0.14,2.56),wood,0.015,parent)
            mirror_panel("Vestibule mirror",(x,y-side*0.081,1.74),0.67,0.89,parent)
        cube("End lintel",(0,y,2.51),(3.14,0.14,0.29),trim,0.015,parent)
        cube("Vestibule door lower",(0,y,0.48),(0.84,0.11,0.84),trim,0.012,parent)
        for x in (-0.40,0.40):
            cube("Door stile",(x,y,1.32),(0.075,0.12,2.48),trim,0.012,parent)
        cube("Door crown",(0,y,2.42),(0.84,0.12,0.12),trim,0.01,parent)
        cube("Door glass",(0,y,1.66),(0.69,0.016,1.38),GLASS,0.035,parent)
        cube("Door bottom inset",(0,y-side*0.067,0.49),(0.62,0.025,0.56),wood,0.02,parent)
        cube("Door lock plate",(0.29,y-side*0.071,1.07),(0.065,0.018,0.18),brass,0.015,parent)
        tube("Vestibule door handle",[(0.28-0.17*i/12,y-side*0.10,1.11+0.016*math.sin(math.pi*i/12))
                                     for i in range(13)],0.012,brass,parent)
        # Cream upper wall closes the gable beneath the raised clerestory.
        cube("Cream end gable",(0,y,2.87),(3.14,0.14,0.49),MATERIALS["ivory-ceiling"],0.015,parent)
        cube("Clerestory end gable",(0,y,3.25),(0.97,0.14,0.30),trim,0.015,parent)
        clock=lathe("Round brass end-wall medallion",[(0,0),(0.12,0),(0.13,0.012),(0.12,0.028),(0.085,0.035),(0,0.035)],
                    brass,sides=40)
        clock.rotation_euler.x=math.pi/2 if side==1 else -math.pi/2
        clock.location=(0,y-side*0.10,2.87);clock.parent=parent


def roof_z(x):
    return 3.055-0.44*((abs(x)-0.46)/1.10)**1.55


def build_roof(parent):
    cream,wood=MATERIALS["ivory-ceiling"],MATERIALS["walnut-trim"]
    for side in (-1,1):
        verts,uv,faces=[],[],[]
        for j,y in enumerate((-6.38,6.38)):
            for i in range(33):
                x=side*(0.46+1.10*i/32)
                verts.append((x,y,roof_z(x)));uv.append((i/32*1.5,y/1.0))
        for i in range(32):
            faces.append((i,i+1,i+34,i+33))
        shell=mesh("Curved ivory barrel ceiling",verts,faces,cream,parent,uv)
        solid=shell.modifiers.new("Roof thickness","SOLIDIFY");solid.thickness=0.07
        for x,z in ((side*0.46,3.045),(side*1.50,2.64)):
            cube("Roof longitudinal cornice",(x,0,z),(0.075,12.77,0.075),wood,0.018,parent)
        for y in (-6.25,-4.125,-1.375,1.375,4.125,6.25):
            tube("Arched roof rib",[(side*(0.46+1.10*i/32),y,roof_z(side*(0.46+1.10*i/32))-0.025)
                                    for i in range(33)],0.023,wood,parent,sides=10)
        for j in range(9):
            y=-5.5+1.375*j
            panel_x("Frosted clerestory pane",side*0.46,y,3.205,1.21,0.255,MATERIALS["frosted-glass"],parent)
            for oy in (-0.652,0.652):
                cube("Clerestory mullion",(side*0.455,y+oy,3.205),(0.065,0.065,0.33),wood,0.008,parent)
        for z in (3.075,3.35):
            cube("Clerestory continuous rail",(side*0.46,0,z),(0.075,12.75,0.055),wood,0.01,parent)
    # Raised central ceiling rather than a painted flat roof.
    verts,uv,faces=[],[],[]
    for j,y in enumerate((-6.38,6.38)):
        for i in range(17):
            x=-0.46+i/16*0.92
            verts.append((x,y,3.39-0.04*(x/0.46)**2));uv.append((x,y))
    faces=[(i,i+1,i+18,i+17) for i in range(16)]
    ob=mesh("Raised clerestory crown",verts,faces,cream,parent,uv)
    solid=ob.modifiers.new("Crown thickness","SOLIDIFY");solid.thickness=0.06
    for y in (-5.5,-2.75,0,2.75,5.5):
        lathe("Ceiling rose",[(0,0),(0.13,0),(0.14,0.02),(0.10,0.035),(0,0.04)],MATERIALS["aged-brass"],parent,32,pos=(0,y,3.29))
        lathe("Ceiling opal glass",[(0,0),(0.04,0.005),(0.105,0.04),(0.115,0.09),(0.075,0.14),(0,0.15)],
              LAMP_GLASS,parent,32,pos=(0,y,3.15))


def build_lamp(parent, side, y):
    before=set(bpy.data.objects)
    x=side*1.45
    brass=MATERIALS["aged-brass"]
    sphere("Lamp wall rosette",(x,y,2.43),(0.016,0.065,0.065),brass,segments=24,rings=12)
    points=[(side*(1.44-0.28*t),y,2.43+0.13*math.sin(math.pi*t)-0.04*t) for t in [i/24 for i in range(25)]]
    tube("Swan-neck brass lamp arm",points,0.012,brass,sides=10)
    sx=side*1.16
    lathe("Lamp brass socket",[(0.024,0),(0.033,0.01),(0.034,0.05),(0.025,0.065)],
          brass,sides=24,pos=(sx,y,2.33))
    shade=lathe("Frosted bell shade",[(0.105,0),(0.11,0.015),(0.10,0.038),(0.080,0.08),
                                     (0.062,0.14),(0.050,0.18),(0.035,0.19)],
                LAMP_GLASS,sides=32,pos=(sx,y,2.14))
    solid=shade.modifiers.new("Glass wall thickness","SOLIDIFY");solid.thickness=0.002
    tube("Shade brass rim",[(sx+0.108*math.cos(math.tau*i/40),y+0.108*math.sin(math.tau*i/40),2.15)
                            for i in range(40)],0.003,brass,closed=True)
    sphere("Warm lamp filament",(sx,y,2.23),0.021,BULB,segments=12,rings=8)
    lamp=join_meshes([o for o in bpy.data.objects if o not in before and o.type=="MESH"],"Brass_Sconce",parent)
    lamp["assetType"]="wall-lamp"
    light("Sconce warm light",(sx,y,2.22),4,(1.0,0.73,0.42),0.06,kind="POINT")
    # Double coat hook with a genuine curved silhouette.
    for sign in (-1,1):
        pts=[]
        for i in range(13):
            t=i/12
            pts.append((side*(1.45-0.09*math.sin(t*math.pi/1.3)),y+sign*0.043*t,2.00-0.07*math.sin(t*math.pi)))
        tube("Brass double coat hook",pts,0.006,brass,parent)
        sphere("Hook finial",pts[-1],0.010,brass,parent,segments=8,rings=4)


def build_rack(parent, side, yc, index):
    before=set(bpy.data.objects)
    brass,cord=MATERIALS["aged-brass"],MATERIALS["woven-canvas"]
    for x in (side*1.48,side*1.01):
        tube("Rack brass rail",[(x,yc-1.17,2.50),(x,yc+1.17,2.50)],0.018,brass)
    for y in (yc-1.17,yc+1.17):
        tube("Rack end bar",[(side*1.48,y,2.50),(side*1.01,y,2.50)],0.013,brass)
    # Actual diamond net geometry under the bags, with two over/under directions.
    for direction in (-1,1):
        for j in range(31):
            y0=yc-1.36+j*0.09
            points=[]
            for i in range(13):
                t=i/12
                y=y0+direction*t*0.47
                if yc-1.165<=y<=yc+1.165:
                    points.append((side*(1.01+t*0.47),y,2.486+0.0025*math.sin(t*math.tau*3+direction)))
            if len(points)>1:
                tube("Woven luggage net",points,0.0027,cord)
    for y in (yc-1.08,yc,yc+1.08):
        pts=[]
        for i in range(25):
            t=i/24
            pts.append((side*(1.48-0.46*t),y,2.15+0.34*math.sin(t*math.pi/2)))
        tube("Scrolled rack bracket",pts,0.012,brass)
        sphere("Bracket wall boss",(side*1.465,y,2.18),(0.015,0.035,0.045),brass,segments=12,rings=8)
    rack=join_meshes([o for o in bpy.data.objects if o not in before and o.type=="MESH"],
                     "Luggage_Rack_%s_%02d"%("L" if side<0 else "R",index),parent)
    rack["assetType"]="luggage-rack"


def suitcase(parent, side, yc, index):
    before=set(bpy.data.objects)
    leather,brass=MATERIALS["brown-leather"],MATERIALS["aged-brass"]
    x=side*1.25
    width=0.71+0.16*(index%3)/2
    height=0.23+0.07*(index%2)
    # Oriented along the rack (long dimension Y).
    z=2.52+height/2
    cube("Leather travel case",(x,yc,z),(0.36,width,height),leather,0.035,uv_scale=0.32)
    for y in (yc-width*0.30,yc+width*0.30):
        for xx in (x-0.184,x+0.184):
            cube("Case leather retaining strap",(xx,y,z),(0.012,0.032,height+0.009),leather,0.006,uv_scale=0.3)
        cube("Case top strap",(x,y,z+height/2+0.005),(0.37,0.032,0.012),leather,0.006,uv_scale=0.3)
        cube("Suitcase clasp",(x-side*0.191,y,z+0.015),(0.018,0.048,0.042),brass,0.007)
    tube("Suitcase lid seam",[(x+a,yc+b,z+height*0.26) for a,b in rounded_path(0.36,width,0.035)],
         0.0028,leather,closed=True)
    tube("Leather case handle",[(x-side*(0.19+0.052*math.sin(math.pi*i/20)),yc-0.075+0.15*i/20,z-0.01)
                                for i in range(21)],0.012,leather)
    for yy in (yc-width/2+0.025,yc+width/2-0.025):
        for zz in (z-height/2+0.025,z+height/2-0.025):
            sphere("Case brass corner",(x-side*0.179,yy,zz),(0.009,0.025,0.025),brass,segments=10,rings=6)
    result=join_meshes([o for o in bpy.data.objects if o not in before and o.type=="MESH"],"Leather_Case_%02d"%index,parent)
    result["assetType"]="luggage"


def blanket(parent, side, y):
    before=set(bpy.data.objects)
    mat=MATERIALS["woven-canvas"]
    roll=lathe("Rolled travel blanket",[(0,0),(0.12,0),(0.13,0.02),(0.132,0.36),(0.12,0.38),(0,0.38)],mat,sides=32)
    roll.rotation_euler.x=math.pi/2
    roll.location=(side*1.25,y+0.19,2.65)
    for yy in (y-0.12,y+0.12):
        tube("Blanket leather strap",[(side*1.25+0.135*math.cos(math.tau*i/32),yy,2.65+0.135*math.sin(math.tau*i/32))
                                     for i in range(32)],0.008,MATERIALS["brown-leather"],closed=True)
    for yy in (y-0.194,y+0.194):
        tube("Rolled blanket spiral",[(side*1.25+(0.01+0.105*i/100)*math.cos(i/100*math.tau*3),yy,
                                       2.65+(0.01+0.105*i/100)*math.sin(i/100*math.tau*3))
                                      for i in range(101)],0.004,mat)
    return join_meshes([o for o in bpy.data.objects if o not in before and o.type=="MESH"],"Rolled_Blanket",parent)


def landscape(parent):
    mat=bpy.data.materials.new("Imagegen countryside backdrop")
    mat.use_nodes=True
    nodes,links=mat.node_tree.nodes,mat.node_tree.links
    p=nodes.get("Principled BSDF")
    tex=image_node(nodes,TEX/"countryside_basecolor.png","Imagegen countryside")
    links.new(tex.outputs["Color"],p.inputs["Base Color"])
    links.new(tex.outputs["Color"],p.inputs["Emission Color"])
    p.inputs["Emission Strength"].default_value=0.65
    p.inputs["Roughness"].default_value=1
    # A real curved distant backdrop, repeated at a scale that avoids huge trees.
    verts,uv,faces=[],[],[]
    for j,z in enumerate((-7.2,11.6)):
        for i in range(129):
            a=math.tau*i/128
            verts.append((32*math.cos(a),32*math.sin(a),z))
            uv.append((i/128*4, j))
    faces=[(i,i+1,i+130,i+129) for i in range(128)]
    ob=mesh("Distant countryside cyclorama",verts,faces,mat,parent,uv)
    ob.visible_shadow=False
    return ob


def export_gltf(filename, objects, cameras=False):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(OUT/filename),export_format="GLB",
        use_selection=True,export_apply=True,export_extras=True,
        export_materials="EXPORT",export_image_format="JPEG",export_image_quality=90,
        export_cameras=cameras,export_lights=False,export_animations=False,
        export_yup=True,export_texcoords=True,export_normals=True,export_tangents=True)
    log("Exported "+filename)


def main():
    global GLASS,MIRROR,LAMP_GLASS,BULB
    specs=[
        ("walnut-panels",0.38,0.0025,0,0),
        ("walnut-trim",0.30,0.0018,0,0),
        ("olive-velvet",0.88,0.0020,0,0.22),
        ("runner-carpet",0.95,0.0030,0,0.12),
        ("aged-brass",0.32,0.0006,0.88,0),
        ("ivory-ceiling",0.83,0.0006,0,0),
        ("brown-leather",0.55,0.0020,0,0),
        ("carved-walnut",0.40,0.0140,0,0),
        ("frosted-glass",0.47,0.0005,0,0),
        ("oak-floor",0.58,0.0025,0,0),
        ("woven-canvas",0.94,0.0020,0,0.2),
    ]
    for spec in specs:
        material(*spec)
    if "--materials-only" in sys.argv:
        log("MATERIALS_COMPLETE")
        return
    scene.cycles.samples=96
    GLASS=plain_material("Clear carriage glazing",(0.91,0.96,0.97),0.055,transmission=1)
    MIRROR=plain_material("Antique silver mirror",(0.83,0.86,0.84),0.065,metal=1)
    LAMP_GLASS=MATERIALS["frosted-glass"].copy()
    LAMP_GLASS.name="Opal frosted lamp glass"
    p=LAMP_GLASS.node_tree.nodes.get("Principled BSDF")
    p.inputs["Transmission Weight"].default_value=0.32
    p.inputs["Emission Color"].default_value=(1.0,0.78,0.45,1)
    p.inputs["Emission Strength"].default_value=0.35
    BULB=plain_material("Lamp filament",(1,0.70,0.34),0.3,emission=3)
    root=empty("Train_Interior")
    root["units"]="metres"
    root["reference"]="assets/train-interiors"
    shell=empty("Train_Shell",root)
    shell["assetType"]="carriage-shell"
    floor=empty("Floor",shell)
    left=empty("Wall_Left",shell)
    right=empty("Wall_Right",shell)
    roof=empty("Roof_Clerestory",shell)
    ends=empty("End_Walls",shell)
    partitions=empty("Compartment_Partitions",shell)
    seats=empty("Seats_Modular",root)
    fittings=empty("Brass_Fittings",root)
    racks=empty("Luggage_Racks",root)
    luggage=empty("Luggage_Props",root)
    outside=empty("Outside_Backdrop",root)
    log("Building carriage shell")
    build_floor(floor)
    build_side(left,-1);build_side(right,1)
    build_ends(ends);build_roof(roof);build_partitions(partitions)
    log("Building reusable seat")
    prototype=build_seat(seats)
    # Export the reusable asset at its floor-center origin before instancing it.
    export_gltf("seat-module.glb",[prototype])
    bpy.ops.object.select_all(action="DESELECT")
    prototype.select_set(True)
    bpy.context.view_layer.objects.active=prototype
    bpy.ops.wm.obj_export(filepath=str(OUT/"seat-module.obj"),export_selected_objects=True,
        export_uv=True,export_normals=True,export_materials=True,export_pbr_extensions=True,
        path_mode="RELATIVE",forward_axis="NEGATIVE_Z",up_axis="Y")
    sys.path.insert(0,str(ROOT/"tools"))
    from write_obj_mtl import write_materials
    write_materials(OUT/"seat-module.mtl",prototype.data.materials)
    i=0
    for bay,yc in enumerate((-4.125,-1.375,1.375,4.125)):
        for side in (-1,1):
            for facing in (-1,1):
                ob=prototype if i==0 else prototype.copy()
                if i:
                    scene.collection.objects.link(ob)
                ob.name="Seat_%s_Bay%02d_%s"%("L" if side<0 else "R",bay+1,"A" if facing<0 else "B")
                ob.location=(side*0.965,yc+facing*0.92,0)
                ob.rotation_euler.z=math.pi if facing<0 else 0
                ob["bay"]=bay+1
                ob["side"]="left" if side<0 else "right"
                i+=1
    log("Building lamps, woven racks and leather luggage")
    for side in (-1,1):
        for j in range(9):
            build_lamp(fittings,side,-5.5+j*1.375)
        for j,yc in enumerate((-4.125,-1.375,1.375,4.125)):
            build_rack(racks,side,yc,j)
            suitcase(luggage,side,yc-0.45,j+(4 if side>0 else 0))
            if j%2==0:
                blanket(luggage,side,yc+0.50)
    landscape(outside)
    # Soft area illumination enters through the modeled window openings.
    for side in (-1,1):
        for j,y in enumerate((-4.8,-1.7,1.7,4.8)):
            light("Window daylight %s %s"%(side,j),(side*4.0,y,4.4),850,
                  (1.0,0.91,0.76),2.6,(0,y-0.2,1.1))
    light("Clerestory soft daylight",(0,0,3.12),70,(1,0.91,0.77),6,(0,0,0))
    views=[
        ("Aisle",(0,-5.95,1.63),(0,2.8,1.65),24),
        ("Window_Bay",(0.17,-2.16,1.59),(-0.94,-0.42,1.45),29),
        ("Reverse_Bay",(-0.10,2.20,1.57),(0.98,0.40,1.42),29),
        ("Seat_Detail",(-0.12,-1.40,1.28),(-1.12,-0.43,1.08),41),
        ("Cutaway",(8.7,-10.2,7.6),(0,0,1.0),42),
    ]
    cameras=[camera(*view) for view in views]
    for cam in cameras:
        cam["assetType"]="review-camera"
    scene.camera=cameras[1]
    log("Joining structural batches, retaining named modules")
    # One mesh per structural group limits draw calls without welding seats in.
    for group in (floor,left,right,roof,ends):
        objects=descendant_meshes(group)
        if objects:
            join_meshes(objects,group.name+"_Geometry",group)
    for group in list(partitions.children):
        objects=descendant_meshes(group)
        if objects:
            join_meshes(objects,group.name+"_Geometry",group)
    # Coat hooks are batched; every sconce and rack remains a separate object.
    hooks=[o for o in descendant_meshes(fittings) if o.name.startswith(("Brass double","Hook finial"))]
    if hooks:
        join_meshes(hooks,"Coat_Hooks",fittings)
    shell_objects=[shell,*shell.children_recursive]
    export_gltf("carriage-shell.glb",shell_objects)
    export_gltf("train-interior.glb",[root,*root.children_recursive,*cameras],cameras=True)
    # Metadata records the evaluated geometry, including all placed seat instances.
    deps=bpy.context.evaluated_depsgraph_get()
    total_triangles,unique_triangles=0,0
    seen=set()
    for ob in root.children_recursive:
        if ob.type=="MESH":
            ev=ob.evaluated_get(deps)
            data=ev.to_mesh();data.calc_loop_triangles()
            count=len(data.loop_triangles)
            total_triangles+=count
            if ob.data.as_pointer() not in seen:
                unique_triangles+=count;seen.add(ob.data.as_pointer())
            ev.to_mesh_clear()
    stats={
        "units":"metres","dimensions":{"width":3.18,"length":12.85,"height":3.43},
        "separateSeatObjects":len(seats.children),"seatMeshShared":len({o.data.as_pointer() for o in seats.children})==1,
        "seatPivot":"floor center; Blender local -Y forward; GLB +Z forward",
        "evaluatedTriangles":total_triangles,"uniqueGeometryTriangles":unique_triangles,
        "meshObjects":len([o for o in root.children_recursive if o.type=="MESH"]),
        "generatedTextureCount":12,"pbrMaterials":MATERIAL_METADATA,
        "cameras":[{"name":name,"blenderPosition":pos,"blenderTarget":target,"lens":lens} for name,pos,target,lens in views],
        "files":{"scene":"train-interior.glb","seat":"seat-module.glb","seatObj":"seat-module.obj","shell":"carriage-shell.glb"},
    }
    (OUT/"scene-manifest.json").write_text(json.dumps(stats,indent=2)+"\n")
    # Pack the source so it opens on another machine without missing image paths.
    bpy.ops.file.pack_all()
    for image in bpy.data.images:
        if image.source=="FILE" and image.filepath:
            image.filepath=bpy.path.relpath(image.filepath,start=str(SOURCE))
    bpy.context.view_layer.objects.active=seats.children[0]
    bpy.ops.object.select_all(action="DESELECT")
    seats.children[0].select_set(True)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=="VIEW_3D":
                area.spaces.active.region_3d.view_perspective="CAMERA"
                area.spaces.active.clip_end=150
    bpy.ops.wm.save_as_mainfile(filepath=str(SOURCE/"train-interior.blend"),compress=True)
    # Keep recovery files, but outside the public/downloadable asset directory.
    backup=SOURCE/"train-interior.blend1"
    if backup.exists():
        history=ROOT/".work"/"backups"
        history.mkdir(parents=True,exist_ok=True)
        backup.rename(history/("train-interior-"+time.strftime("%Y%m%d-%H%M%S")+".blend"))
    log("BUILD_COMPLETE "+json.dumps({k:stats[k] for k in ("separateSeatObjects","evaluatedTriangles","uniqueGeometryTriangles","meshObjects")}))


if __name__=="__main__":
    main()
