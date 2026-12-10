"""Shared Blender helpers for the groom scripts (imported by bl_hair_render.py / bl_hair_hat.py): the B head with a QA albedo,
the strands as a Curves object with a hair BSDF, studio light, the reference camera."""
import json, math, os, sys
import bpy
import numpy as np
from mathutils import Matrix, Vector

W = "T:/unreal/metahuman"
HAIR = f"{W}/hair"
PLAYER = os.environ.get("HAIR_PLAYER", "cellist")      # the other players: hair/<player>/tmp, grown on body/<player>_built_face.fbx (hair_quiff.py)
if PLAYER == "cellist":
    TMP = f"{HAIR}/tmp"
    HEAD_FBX = f"{W}/body/cellist_B_mh_head.fbx"
else:
    TMP = f"{HAIR}/{PLAYER}/tmp"
    HEAD_FBX = os.environ.get("HAIR_HEAD", f"{W}/body/{PLAYER}_built_face.fbx")


def load_head(albedo=True):
    """-> head mesh object, armature, joints dict (world metres). Helper shells (M_Hide*) removed, vertex colours 'albedo' set."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=HEAD_FBX, automatic_bone_orientation=False)
    bpy.context.view_layer.update()
    new = [o for o in bpy.data.objects if o not in before]
    arm = next(o for o in new if o.type == "ARMATURE")
    head = max((o for o in new if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    J = {n: np.array(arm.matrix_world @ arm.data.bones[n].head_local) for n in ("head", "FACIAL_L_Eye", "FACIAL_R_Eye")}
    J["head_matrix"] = np.array(arm.matrix_world @ arm.data.bones["head"].matrix_local)
    if albedo:
        if PLAYER == "cellist":
            col = np.load(f"{TMP}/head_col.npy")
        else:      # source colours on the head; the haired scalp toned down (undercoat via 'cover' = hair mask)
            gz = np.load(f"{TMP}/geo.npz"); col = np.concatenate([gz["head_col"], np.zeros((len(gz["head_col"]), 1), np.float32)], 1)
            if os.environ.get("HAIR_QA_PLAINSKIN"):    # QA: the source's painted hair would hide bare scalp; use one skin tone (median of the face)
                hc = gz["head_col"]; hv_ = gz["head_v"]; e_ = (gz["j_leye"] + gz["j_reye"]) / 2
                face = (hv_[:, 1] < e_[1] + 0.02) & (hv_[:, 2] < e_[2] - 0.01) & (hv_[:, 2] > e_[2] - 0.08)
                col[:, :3] = np.median(hc[face], 0)
            if os.path.exists(f"{TMP}/cover.npy"):
                col[:, 3] = np.load(f"{TMP}/cover.npy")
        if len(col) != len(head.data.vertices):
            raise RuntimeError("head colour count mismatch %d vs %d" % (len(col), len(head.data.vertices)))
        rgba = np.concatenate([col[:, :3], np.ones((len(col), 1), np.float32)], 1)
        ca = head.data.color_attributes.new("albedo", "FLOAT_COLOR", "POINT")
        ca.data.foreach_set("color", rgba.ravel())
        cv = head.data.attributes.new("cover", "FLOAT", "POINT")
        cv.data.foreach_set("value", col[:, 3].copy() if col.shape[1] > 3 else np.zeros(len(col), np.float32))
        import bmesh
        hide = [i for i, m in enumerate(head.data.materials) if m and "Hide" in m.name]
        bm = bmesh.new(); bm.from_mesh(head.data)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in hide], context="FACES")
        bm.to_mesh(head.data); bm.free()
        mat = bpy.data.materials.new("qa_skin"); mat.use_nodes = True
        nt = mat.node_tree; b = nt.nodes["Principled BSDF"]
        at = nt.nodes.new("ShaderNodeVertexColor"); at.layer_name = "albedo"
        b.inputs["Roughness"].default_value = 0.5
        b.inputs["Subsurface Weight"].default_value = 0.2
        b.inputs["Subsurface Radius"].default_value = (0.012, 0.006, 0.004)
        b.inputs["Subsurface Scale"].default_value = 0.3
        # scalp undercoat: the haired scalp is darkened (as a MetaHuman scalp texture is), except on the part line
        import hair_params as HP
        hf = json.load(open(f"{TMP}/head_frame.json"))
        N = nt.nodes.new
        def math_(op, a_, b_=None, c_=None):
            n = N("ShaderNodeMath"); n.operation = op
            for k, v in enumerate((a_, b_, c_)):
                if v is None:
                    continue
                if isinstance(v, (int, float)):
                    n.inputs[k].default_value = v
                else:
                    nt.links.new(v, n.inputs[k])
            return n.outputs[0]
        tc = N("ShaderNodeTexCoord"); sep = N("ShaderNodeSeparateXYZ"); nt.links.new(tc.outputs["Object"], sep.inputs[0])
        sx = 1.0 / head.matrix_world.to_scale()[0]                     # object space -> metres
        x = math_("DIVIDE", sep.outputs[0], sx); y = math_("DIVIDE", sep.outputs[1], sx)
        a1, f1, a2, f2 = HP.PART_WOBBLE
        yy = math_("SUBTRACT", y, hf["eye_y"])
        wob = math_("ADD", math_("MULTIPLY", math_("SINE", math_("MULTIPLY", yy, f1)), a1),
                    math_("MULTIPLY", math_("SINE", math_("ADD", math_("MULTIPLY", yy, f2), 1.3)), a2))
        dx = math_("ABSOLUTE", math_("SUBTRACT", math_("SUBTRACT", x, hf["xc"] + HP.PART_OFFSET), wob))
        mr = N("ShaderNodeMapRange"); mr.interpolation_type = "SMOOTHSTEP"; nt.links.new(dx, mr.inputs[0])
        mr.inputs[1].default_value = 0.0006; mr.inputs[2].default_value = 0.0032; mr.inputs[3].default_value = 0.0; mr.inputs[4].default_value = 1.0
        mr2 = N("ShaderNodeMapRange"); nt.links.new(y, mr2.inputs[0])                    # the part ends at the crown
        mr2.inputs[1].default_value = HP.PART_END_Y - 0.03; mr2.inputs[2].default_value = HP.PART_END_Y; mr2.inputs[3].default_value = 0.0; mr2.inputs[4].default_value = 1.0
        off_part = math_("MAXIMUM", mr.outputs[0], mr2.outputs[0]) if PLAYER == "cellist" else 1.0
        cvn = N("ShaderNodeAttribute"); cvn.attribute_name = "cover"
        fac = math_("MULTIPLY", math_("MULTIPLY", cvn.outputs["Fac"], off_part), HP.SCALP_UNDERCOAT)
        mix = N("ShaderNodeMix"); mix.data_type = "RGBA"
        nt.links.new(fac, mix.inputs[0]); nt.links.new(at.outputs["Color"], mix.inputs[6]); mix.inputs[7].default_value = (*HP.SCALP_UNDERCOAT_COL, 1)
        nt.links.new(mix.outputs[2], b.inputs["Base Color"])
        for i in range(len(head.data.materials)):
            head.data.materials[i] = mat
        for p in head.data.polygons:
            p.use_smooth = True
    return head, arm, J


def hair_material(name="qa_hair", melanin=0.93, redness=0.42, roughness=0.24, radial=0.40):
    mat = bpy.data.materials.new(name); mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    h = nt.nodes.new("ShaderNodeBsdfHairPrincipled")
    h.parametrization = "MELANIN"
    h.inputs["Melanin"].default_value = melanin
    h.inputs["Melanin Redness"].default_value = redness
    h.inputs["Roughness"].default_value = roughness
    h.inputs["Radial Roughness"].default_value = radial
    h.inputs["Coat"].default_value = 0.0
    h.inputs["IOR"].default_value = 1.55
    h.inputs["Random Color"].default_value = 0.06
    h.inputs["Random Roughness"].default_value = 0.12
    nt.links.new(h.outputs["BSDF"], out.inputs["Surface"])
    return mat


def build_hair(npz=None, groups=(0, 1, 2, 3), name="cellist_hair", mat=None):
    """Curves object from strands.npz (poly curves, radius from the widths)."""
    z = np.load(npz or f"{TMP}/strands.npz")
    pts, counts, group, width = z["pts"], z["counts"], z["group"], z["width_cm"]
    keepc = np.isin(group, groups)
    keepp = np.repeat(keepc, counts)
    pts, width, counts, group = pts[keepp], width[keepp], counts[keepc], group[keepc]
    cu = bpy.data.hair_curves.new(name)
    cu.add_curves([int(c) for c in counts])
    cu.attributes["position"].data.foreach_set("vector", pts.astype(np.float32).ravel())
    r = cu.attributes.get("radius") or cu.attributes.new("radius", "FLOAT", "POINT")
    r.data.foreach_set("value", (width * 0.005).astype(np.float32))           # cm width -> m radius
    ct = cu.attributes.get("curve_type") or cu.attributes.new("curve_type", "INT8", "CURVE")
    ct.data.foreach_set("value", np.ones(len(counts), np.int8))               # poly, as Unreal will see them
    a = cu.attributes.new("groom_group_id", "INT", "CURVE"); a.data.foreach_set("value", group.astype(np.int32))
    ob = bpy.data.objects.new(name, cu); bpy.context.scene.collection.objects.link(ob)
    cu.materials.append(mat or hair_material())
    return ob


def studio(sc, eye, samples=96, res=(1100, 1466)):
    """Cycles on the GPU, neutral soft light, light grey backdrop as in the references."""
    sc.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for dev in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = dev; prefs.get_devices()
            for d in prefs.devices:
                d.use = d.type == dev
            sc.cycles.device = "GPU"; break
        except Exception:
            pass
    sc.cycles.samples = samples; sc.cycles.use_denoising = True
    sc.cycles.use_adaptive_sampling = True; sc.cycles.adaptive_threshold = 0.02
    sc.cycles.max_bounces = 10; sc.cycles.transparent_max_bounces = 32
    sc.cycles_curves.shape = "RIBBONS" if hasattr(sc, "cycles_curves") else None
    sc.render.resolution_x, sc.render.resolution_y = res; sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "Standard"; sc.view_settings.look = "None"
    sc.render.film_transparent = False
    w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
    nt = w.node_tree; bg = nt.nodes["Background"]
    # camera sees the backdrop grey, the scene is lit by a dimmer uniform sky (soft fill)
    lp = nt.nodes.new("ShaderNodeLightPath"); mix = nt.nodes.new("ShaderNodeMixShader"); bg2 = nt.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.9, 0.9, 0.9, 1); bg.inputs[1].default_value = 0.16
    bg2.inputs[0].default_value = (0.69, 0.69, 0.68, 1); bg2.inputs[1].default_value = 1.0
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0]); nt.links.new(bg.outputs[0], mix.inputs[1]); nt.links.new(bg2.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], nt.nodes["World Output"].inputs["Surface"])
    def area(name, loc, size, energy):
        l = bpy.data.objects.new(name, bpy.data.lights.new(name, "AREA")); sc.collection.objects.link(l)
        l.data.size = size; l.data.energy = energy; l.location = loc
        d = Vector((eye[0], eye[1] + 0.09, eye[2])) - Vector(loc)
        l.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        return l
    # lights stay with the camera (the head turns), as in a turnaround shoot
    area("key", (eye[0] + 0.5, eye[1] - 1.7, eye[2] + 0.75), 1.6, 26)
    area("fill", (eye[0] - 1.2, eye[1] - 1.0, eye[2] + 0.2), 1.6, 7)
    area("top", (eye[0], eye[1] - 0.2, eye[2] + 1.5), 1.4, 12)
    area("spec", (eye[0] + 0.25, eye[1] - 1.2, eye[2] + 1.25), 0.45, 14)      # smaller source: sheen on the hair


def ref_camera(sc, eye):
    """The references' framing: 85 mm, frame 40 cm tall, eyes 44.75 % from the top, the head turns about a vertical pivot."""
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
    cam.data.lens = 85; cam.data.sensor_width = 36; cam.data.sensor_height = 24; cam.data.sensor_fit = "VERTICAL"
    cam.data.clip_start = 0.05; cam.data.clip_end = 20
    dist = 0.40 * 85 / 24
    centre = Vector((eye[0], eye[1] + 0.09, eye[2] - 0.021))
    cam.location = (centre.x, centre.y - dist, centre.z); cam.rotation_euler = (math.pi / 2, 0, 0)
    pivot = bpy.data.objects.new("pivot", None); sc.collection.objects.link(pivot)
    pivot.location = (eye[0], eye[1] + 0.09, 0)
    return cam, pivot, centre, dist


def parent_to_pivot(pivot, skip):
    bpy.context.view_layer.update()
    for o in bpy.data.objects:
        if o.parent is None and o not in skip and o.type not in ("LIGHT", "CAMERA") and o is not pivot:
            mw = o.matrix_world.copy(); o.parent = pivot; o.matrix_parent_inverse = pivot.matrix_world.inverted(); o.matrix_world = mw
