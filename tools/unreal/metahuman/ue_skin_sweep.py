"""Sweep MetaHuman skin synthesis on a scratch copy of the character: exports the synthesized face albedo per setting.
  mh.ps1 ue_skin_sweep.py -Set "MH_SWEEP=tone;MH_INDEX=34"          -> <work>/look/sweep/tone_u{u}_v{v}.png  (u, v grid)
  mh.ps1 ue_skin_sweep.py -Set "MH_SWEEP=index;MH_U=0.2;MH_V=0.1;MH_INDICES=0,8,..."  -> <work>/look/sweep/idx_{i}.png
The scratch character /Game/MH/MHC_sweep (copy of MHC_cellist) is deleted at the end."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

OUT = f"{WORK}/look/sweep" if PV == "cellist" else f"{WORK}/look/sweep_{PV}"
os.makedirs(OUT, exist_ok=True)


MEL = unreal.MaterialEditingLibrary
RL = unreal.RenderingLibrary
_rt = {}


def export(tex, f):
    """The synthesized textures are transient (no source data, the PNG exporter asserts): draw them into a float render target
    through an unlit material and export that (.hdr, linear)."""
    if not _rt:
        mp = f"{ROOT}/Materials/M_TexDump"
        if not EAL.does_asset_exist(mp):
            m = TOOLS.create_asset("M_TexDump", f"{ROOT}/Materials", unreal.Material, unreal.MaterialFactoryNew())
            m.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
            ts = MEL.create_material_expression(m, unreal.MaterialExpressionTextureSampleParameter2D, -400, 0)
            ts.set_editor_property("parameter_name", "T")
            ts.set_editor_property("sampler_type", unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
            ts.set_editor_property("texture", unreal.load_asset("/Engine/EngineResources/DefaultTexture"))
            MEL.connect_material_property(ts, "RGB", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
            MEL.recompile_material(m); EAL.save_asset(mp)
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
        _rt["world"] = world
        _rt["mid"] = unreal.MaterialLibrary.create_dynamic_material_instance(world, unreal.load_asset(mp))
        _rt["rt"] = RL.create_render_target2d(world, 1024, 1024, unreal.TextureRenderTargetFormat.RTF_RGBA16F)
    _rt["mid"].set_texture_parameter_value("T", tex)
    RL.clear_render_target2d(_rt["world"], _rt["rt"])
    RL.draw_material_to_render_target(_rt["world"], _rt["rt"], _rt["mid"])
    d, n = os.path.split(f)
    RL.export_render_target(_rt["world"], _rt["rt"], d, os.path.splitext(n)[0] + ".hdr")
    return True


try:
    tmp = f"{ROOT}/MHC_sweep"
    if EAL.does_asset_exist(tmp):
        EAL.delete_asset(tmp)
    EAL.duplicate_asset(f"{ROOT}/MHC_{PV}", tmp)
    ch = unreal.load_asset(tmp)
    mode = os.environ.get("MH_SWEEP", "tone")
    jobs = []
    if mode == "tone":
        idx = int(os.environ.get("MH_INDEX", "34"))
        us = [float(v) for v in os.environ.get("MH_US", "0,0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,1.0").split(",")]
        vs = [float(v) for v in os.environ.get("MH_VS", "0,0.2,0.4,0.6,0.8,1.0").split(",")]
        jobs = [(idx, u, v, f"tone_u{u:.2f}_v{v:.2f}") for u in us for v in vs]
    else:
        u, v = float(os.environ.get("MH_U", "0.2")), float(os.environ.get("MH_V", "0.1"))
        jobs = [(int(i), u, v, f"idx_{int(i):03d}") for i in os.environ.get("MH_INDICES", "8,34").split(",")]
    with Editing(ch) as s:
        first = True
        for idx, u, v, name in jobs:
            sk = ch.skin_settings
            q = sk.skin
            q.u = u; q.v = v; q.face_texture_index = idx
            sk.skin = q
            s.commit_skin_settings(ch, sk)
            tx = ch.synthesized_face_textures
            if first:
                log("synthesized_face_textures", type(tx).__name__, [str(k) for k in (tx.keys() if hasattr(tx, "keys") else [])])
                first = False
            items = list(tx.items()) if hasattr(tx, "items") else []
            done = False
            for k, t in items:
                if t and "ALBEDO" in str(k).upper() and "BASECOLOR" not in str(k).upper():
                    pass
                if t and ("BASECOLOR" in str(k).upper() or "ALBEDO" in str(k).upper()) and not done:
                    export(t, f"{OUT}/{name}.png"); done = True
            if not done and items:
                k, t = items[0]
                export(t, f"{OUT}/{name}.png")
            log("sweep", name, done)
    EAL.delete_asset(tmp)
    log("SWEEP OK", len(jobs))
except Exception:
    log("SWEEP FAILED\n" + traceback.format_exc())
