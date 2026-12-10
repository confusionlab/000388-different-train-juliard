"""Assemble the simulated garments (PC2 caches -> Mesh Cache modifiers), check them, render QA, export Alembic for Unreal.

    blender -b T:/unreal/metahuman/cloth/work/garments.blend -P bl_cloth_export.py -- [--tag T] [--qa NAME f,f,..] [--check step] [--abc] [--cycles]

--check S : penetration statistics every S animation frames (cloth vertices inside the skin / the cello, by depth) -> cloth/work/check<tag>.json
--qa      : Workbench QA renders at the given SIM frames (bl_cloth_qa.render_set)
--abc     : Alembic per garment group, animation frames 0..N_ANIM-1 (sim frames T0..), already in Unreal space (cm, (x,-y,z)) -> cloth/abc/*.abc
"""
import bpy, sys, os, json
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bl_cloth_lib import *

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
TAG = A[A.index("--tag") + 1] if "--tag" in A else ""
NEXP = int(A[A.index("--nframes") + 1]) if "--nframes" in A else N_ANIM      # --nframes: short test export
SIM = ["g_skirt", "g_bodice", "g_sleeve_l", "g_sleeve_r"]
UV_SCALE = 2.5        # exported UV = metres / UV_SCALE (keep in sync with mh_cloth.UV_SCALE)
SOLID = {"g_skirt": 0.0009, "g_bodice": 0.0006, "g_collar": 0.0011, "g_cuff_l": 0.0012, "g_cuff_r": 0.0012}
GROUPS = {"blouse": ["g_bodice", "g_collar", "g_cuff_l", "g_cuff_r", "g_buttons"], "sleeves": ["g_sleeve_l", "g_sleeve_r"],
          "skirt": ["g_skirt"], "tights": ["g_tights"]}
SOLID_APPLY = ["g_collar", "g_cuff_l", "g_cuff_r"]
CHECK = SIM + ["g_collar", "g_cuff_l", "g_cuff_r"]
_gj = os.path.join(WORK, "work", "garments.json")
_ex = json.load(open(_gj)).get("export") if os.path.exists(_gj) else None
if _ex:                                   # builders other than the cellist's write their garment set here (bl_suit_build.py)
    SIM, SOLID, GROUPS = _ex["sim"], _ex["solid"], _ex["groups"]
    SOLID_APPLY = _ex.get("solid_apply", []); CHECK = _ex.get("check", SIM)
sc = bpy.context.scene
nframes = {}
# --skinned-cache g_scollar,g_lapels: skinned pieces with a push-out cache from bl_skinned_fix.py (<cache>/<obj><tag>.pc2, written on the
# piece WITH its export thickness applied): the thickness goes into the base mesh here (same Solidify settings), the Armature is dropped and
# the cache plays like a simulated garment's ([integration] round 2: collar / lapels out of the violin and the raised shoulder)
SKINNED_CACHE = [n for n in (A[A.index("--skinned-cache") + 1].split(",") if "--skinned-cache" in A else []) if n]


def prep_skinned_cache():
    global SIM
    for nm in SKINNED_CACHE:
        ob = bpy.data.objects.get(nm)
        if ob is None or not os.path.exists(os.path.join(CACHE, nm + TAG + ".pc2")):
            log("skinned cache: none for", nm); continue
        for m in list(ob.modifiers):
            if m.type == "SOLIDIFY": ob.modifiers.remove(m)
        if nm in SOLID_APPLY and nm in SOLID:
            s = ob.modifiers.new("Solidify", "SOLIDIFY"); s.thickness = SOLID[nm]; s.offset = -1.0; s.use_even_offset = False
            s.use_quality_normals = True; s.thickness_clamp = 1.0
            with bpy.context.temp_override(object=ob, active_object=ob):
                bpy.ops.object.modifier_move_to_index(modifier=s.name, index=0)
                bpy.ops.object.modifier_apply(modifier=s.name)
        SOLID.pop(nm, None)
        if nm in SOLID_APPLY: SOLID_APPLY.remove(nm)
        if nm not in SIM: SIM = SIM + [nm]
        log("skinned cache:", nm, len(ob.data.vertices), "verts")


def assemble():
    prep_skinned_cache()
    for nm in SIM:
        ob = bpy.data.objects[nm]
        p = os.path.join(CACHE, nm + TAG + ".pc2")
        if not os.path.exists(p):
            log("no cache for", nm, "(skinned only)"); continue
        data, start = pc2_read(p); nframes[nm] = len(data)
        for m in list(ob.modifiers):
            if m.type in ("ARMATURE", "CLOTH"): ob.modifiers.remove(m)
        mc = ob.modifiers.new("MeshCache", "MESH_CACHE")
        mc.cache_format = "PC2"; mc.filepath = p; mc.frame_start = 0.0; mc.play_mode = "SCENE"; mc.deform_mode = "OVERWRITE"
        mc.interpolation = "LINEAR"; mc.forward_axis = "POS_Y"; mc.up_axis = "POS_Z"
        log("cache", nm, len(data), "frames")
    for nm, t in SOLID.items():
        ob = bpy.data.objects[nm]
        if not any(m.type == "SOLIDIFY" for m in ob.modifiers):
            s = ob.modifiers.new("Solidify", "SOLIDIFY"); s.thickness = t; s.offset = -1.0; s.use_even_offset = False; s.use_quality_normals = True; s.thickness_clamp = 1.0
    sc.render.fps = FPS


def check(step):
    """depth of cloth vertices inside the skin / the cello (signed distance to the nearest face, outward normals)"""
    skin = bpy.data.objects["c_skin"]; cel = bpy.data.objects[INSTR_NAME]; bow = bpy.data.objects[BOW_NAME]
    res = {}
    last = min([nframes.get(n, T0 + N_ANIM) for n in SIM]) - 1
    frames = list(range(T0, min(T0 + N_ANIM, last + 1), step))
    for nm in CHECK:
        res[nm] = dict(skin_mm=[], cello_mm=[], skin_n2=[], cello_n2=[])
    for f in frames:
        sc.frame_set(f)
        Vs = world_verts(skin, True); ts = bvh(Vs, tris_of(skin.data))
        Vc = world_verts(cel, True); tc = bvh(Vc, tris_of(cel.data))
        for nm in res:
            ob = bpy.data.objects[nm]
            mods = [m for m in ob.modifiers if m.type == "SOLIDIFY"]
            for m in mods: m.show_viewport = False
            P_ = world_verts(ob, True)
            for m in mods: m.show_viewport = True
            for key, tree in (("skin", ts), ("cello", tc)):
                L, N, Fi, D = nearest(tree, P_, 0.05)
                sd = np.where(Fi >= 0, ((P_ - L) * N).sum(1), 1.0)
                inside = sd[sd < 0]
                res[nm][key + "_mm"].append(round(float(-inside.min() * 1000) if len(inside) else 0.0, 2))
                res[nm][key + "_n2"].append(int((sd < -0.002).sum()))
        log("check frame", f - T0)
    out = {nm: dict(frames=len(frames), skin_max_mm=max(r["skin_mm"]), skin_frames_over2mm=int(sum(1 for x in r["skin_n2"] if x > 0)),
                    skin_verts_over2mm_max=max(r["skin_n2"]), cello_max_mm=max(r["cello_mm"]),
                    cello_frames_over2mm=int(sum(1 for x in r["cello_n2"] if x > 0)), cello_verts_over2mm_max=max(r["cello_n2"]))
           for nm, r in res.items()}
    json.dump(dict(summary=out, per_frame=res, frames=[f - T0 for f in frames]), open(os.path.join(WORK, "work", "check%s.json" % TAG), "w"), indent=1)
    log("CHECK", json.dumps(out, indent=1))
    return out


def export_abc():
    """one .abc per garment group, Blender world metres, animation frame k = Alembic frame k (time k/30 s).
    Unreal import (mh_cloth.import_cache): rotation (90, 0, 0) then scale (100, -100, 100) -> (x, -y, z) cm = the character's component space.
    The rigid shoes go out as a static FBX (posed at frame 0; the feet move < 0.1 mm over the take)."""
    os.makedirs(os.path.join(WORK, "abc"), exist_ok=True)
    groups = GROUPS
    # undo the sim's T0 shift: rig actions back to animation time, caches offset accordingly
    shift_all_actions(-T0)              # rig, source rig and a keyed instrument / bow ([motion] bakes), each action once
    for nm in SIM:
        for m in bpy.data.objects[nm].modifiers:
            if m.type == "MESH_CACHE": m.frame_start = -float(T0)
    # constant topology for Alembic (only deform modifiers -> positions per frame): no Solidify on the cached sheets,
    # collar / cuffs get their thickness applied to the base mesh (before the Armature), n-gons triangulated in the base meshes
    import bmesh
    for nm in sorted({n for g in GROUPS.values() for n in g}):
        ob = bpy.data.objects.get(nm)
        if ob is None: continue
        for m in list(ob.modifiers):
            if m.type == "SOLIDIFY":
                if nm in SOLID_APPLY:
                    with bpy.context.temp_override(object=ob, active_object=ob):
                        bpy.ops.object.modifier_move_to_index(modifier=m.name, index=0)
                        bpy.ops.object.modifier_apply(modifier=m.name)
                else:
                    ob.modifiers.remove(m)
        # UVs into [0, 1] (Unreal's geometry cache codec mangles UVs outside it: round dots came out as dashes): every texture is a
        # tiled fabric, so islands may overlap; per object: placket island back from u+5, shift to 0, divide by UV_SCALE (materials' TileM / UV_SCALE)
        if ob.data.uv_layers:
            lay = ob.data.uv_layers.active
            uv = np.empty(len(ob.data.loops) * 2, np.float32); lay.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
            uv[uv[:, 0] > 4.0, 0] -= 5.0
            uv = (uv - uv.min(0)) / UV_SCALE
            lay.data.foreach_set("uv", uv.astype(np.float32).ravel())
            log("uv", nm, "range", uv.max(0).round(3))
        bm = bmesh.new(); bm.from_mesh(ob.data)
        ng = [f for f in bm.faces if len(f.verts) > 4]
        if ng:
            bmesh.ops.triangulate(bm, faces=ng); bm.to_mesh(ob.data); log("triangulated", len(ng), "n-gons of", nm)
        bm.free()
    sc.frame_start = 0; sc.frame_end = NEXP - 1
    out = {}
    for gname, objs in groups.items():
        for o in bpy.data.objects: o.select_set(False)
        sel = []
        for nm in objs:
            o = bpy.data.objects.get(nm)
            if o is None: continue
            o.select_set(True); sel.append(nm)
        p = os.path.join(WORK, "abc", "%s_%s.abc" % (PLAYER, gname))
        bpy.ops.wm.alembic_export(filepath=p, start=0, end=NEXP - 1, selected=True, flatten=True, packuv=False, init_scene_frame_range=False,
                                  as_background_job=False, uvs=True, normals=True, face_sets=True, apply_subdiv=False, global_scale=1.0,
                                  evaluation_mode="RENDER", export_hair=False, export_particles=False, triangulate=False)
        out[gname] = dict(objects=sel, file=p, mb=round(os.path.getsize(p) / 1e6, 1))
        log("ABC", gname, out[gname])
    # shoes: static FBX at animation frame 0
    sc.frame_set(0)
    sh = bpy.data.objects.get("g_shoes")
    if sh is not None:
        dg = bpy.context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(sh.evaluated_get(dg))
        st = bpy.data.objects.new(PLAYER + "_shoes", me); sc.collection.objects.link(st); st.matrix_world = sh.matrix_world.copy()
        for o in bpy.data.objects: o.select_set(False)
        st.select_set(True); bpy.context.view_layer.objects.active = st
        p = os.path.join(WORK, "abc", PLAYER + "_shoes.fbx")
        bpy.ops.export_scene.fbx(filepath=p, use_selection=True, object_types={"MESH"}, apply_unit_scale=True, apply_scale_options="FBX_SCALE_UNITS",
                                 mesh_smooth_type="FACE", add_leaf_bones=False, bake_space_transform=False)
        out["shoes"] = dict(objects=["g_shoes"], file=p, static=True)
        log("FBX shoes", p)
    json.dump(out, open(os.path.join(WORK, "abc", "abc.json"), "w"), indent=1)
    return out


def flip_group():
    g = bpy.data.node_groups.get("FlipUE")
    if g: return g
    g = bpy.data.node_groups.new("FlipUE", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    i = g.nodes.new("NodeGroupInput"); o = g.nodes.new("NodeGroupOutput"); f = g.nodes.new("GeometryNodeFlipFaces")
    g.links.new(i.outputs[0], f.inputs[0]); g.links.new(f.outputs[0], o.inputs[0])
    return g


if __name__ == "__main__":
    assemble()
    if "--check" in A:
        check(int(A[A.index("--check") + 1]))
    if "--qa" in A:
        import bl_cloth_qa
        i = A.index("--qa")
        bl_cloth_qa.render_set(A[i + 1], [int(x) for x in A[i + 2].split(",")], cycles="--cycles" in A)
    if "--save" in A:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "work", "garments_sim%s.blend" % TAG), compress=False)
    if "--abc" in A:
        export_abc()
    log("EXPORT DONE")
