"""Build the final MetaHuman character of a player from the chosen face candidate.

  mh.ps1 ue_character.py -Set "MH_FROM=MHC_cellist_B;MH_STEPS=dup,body,look,rig,textures,assemble"
dup       copy the chosen candidate (MH_FROM) to MHC_<player>
body      body constraints of <work>/body/<player>_body.json, export head / body FBX (<work>/body/<player>_mh_*.fbx)
look      skin tone + texture variant, eyes, lashes, brows / peach-fuzz grooms from <work>/look/<player>_look.json
rig       Epic service: face rig with joints and blend shapes        textures  Epic service: texture sources
assemble  cinematic pipeline -> /Game/MH/built/MHC_<player> (BP_MHC_<player>), list in <work>/assembled_MHC_<player>.json
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

steps = os.environ.get("MH_STEPS", "dup,body,look,rig,textures,assemble").split(",")
name = "MHC_" + PV
path = f"{ROOT}/{name}"


def set_look(ch, s, look):
    pre = unreal.load_asset(f"/MetaHumanCharacter/Optional/Presets/{look['preset']}") if look.get("preset") else None
    sk = ch.skin_settings
    if pre:                                           # tone and texture variant of a preset with a similar complexion
        p = pre.skin_settings.skin
        q = sk.skin
        for k in ("u", "v", "face_texture_index", "body_texture_index", "roughness"):
            setattr(q, k, getattr(p, k))
        sk.skin = q
        log("skin from preset", look["preset"], {k: getattr(p, k) for k in ("u", "v", "face_texture_index", "body_texture_index", "roughness")})
    q = sk.skin
    for k, v in look.get("skin", {}).items():
        setattr(q, k, v)
    q.show_top_underwear = False
    sk.skin = q
    fr = sk.freckles                                  # MetaHuman freckles / regional accents (all synthesized, no baked light)
    for k, v in look.get("freckles", {}).items():
        setattr(fr, k, getattr(unreal.MetaHumanCharacterFrecklesMask, v) if k == "mask" else v)
    sk.freckles = fr
    ac = sk.accents
    for region, props in look.get("accents", {}).items():
        r = getattr(ac, region)
        for k, v in props.items():
            setattr(r, k, v)
        setattr(ac, region, r)
    sk.accents = ac
    log("freckles", look.get("freckles"), "accents", look.get("accents"))
    if look.get("texture_res"):                       # {"face_albedo": "RES4K", ...}: resolution of the texture sources Epic's service returns
        tr = sk.desired_texture_sources_resolutions
        for k, v in look["texture_res"].items():
            setattr(tr, k, getattr(unreal.RequestTextureResolution, v))
        sk.desired_texture_sources_resolutions = tr
    ch.preview_material_type = unreal.MetaHumanCharacterSkinPreviewMaterial.EDITABLE
    s.commit_skin_settings(ch, sk)
    if look.get("makeup"):
        mk = ch.makeup_settings
        for part, props in look["makeup"].items():
            m = getattr(mk, part)
            for k, v in props.items():
                if k == "type":
                    v = getattr({"eyes": unreal.MetaHumanCharacterEyeMakeupType, "blush": unreal.MetaHumanCharacterBlushMakeupType,
                                 "lips": unreal.MetaHumanCharacterLipsMakeupType}[part], v)
                elif k == "color":
                    v = unreal.LinearColor(*v)
                setattr(m, k, v)
            setattr(mk, part, m)
        s.commit_makeup_settings(ch, mk)
        log("makeup", look["makeup"])
    es = pre.eyes_settings if pre else ch.eyes_settings
    for side in ("eye_left", "eye_right"):
        e = getattr(es, side)
        ir = e.iris
        for k, v in look.get("iris", {}).items():
            setattr(ir, k, v)
        e.iris = ir
        setattr(es, side, e)
    s.commit_eyes_settings(ch, es)
    hm = ch.head_model_settings
    el = hm.eyelashes
    el.type = getattr(unreal.MetaHumanCharacterEyelashesType, look.get("eyelashes", "SHORT_FINE"))
    el.enable_grooms = True
    el.melanin = 1.0; el.redness = 0.0; el.salt_and_pepper = 0.0; el.lightness = 0.0
    hm.eyelashes = el
    s.commit_head_model_settings(ch, hm)
    col = ch.internal_collection
    for slot, wi in look.get("grooms", {}).items():
        folder = {"Eyebrows": "Eyebrows", "Peachfuzz": "Peachfuzz", "Hair": "Hair", "Beard": "Beards", "Mustache": "Mustaches"}[slot]
        item = unreal.load_asset(f"/MetaHumanCharacter/Optional/Grooms/Bindings/{folder}/{wi}")
        if item is None:
            log("missing wardrobe item", wi); continue
        keys = list(col.get_item_keys_for_wardrobe_item(item))
        key = keys[0] if keys else col.try_add_item_from_wardrobe_item(slot, item)
        # REPLACE the slot's selection (try_add_slot_selection only appends, and the build then keeps the first one)
        ok = col.default_instance.set_single_slot_selection(slot, key)
        log("groom", slot, wi, "selected" if ok is not False else "selection FAILED")
    for slot in look.get("clear_slots", []):           # e.g. ["Beard", "Mustache"]: drop earlier selections (removing a groom from "grooms" keeps it)
        keys = list(col.get_item_keys_for_slot(slot))
        done = []
        for key in keys:
            for fn in ("try_remove_item", "remove_item"):
                if hasattr(col, fn):
                    try:
                        getattr(col, fn)(key); done.append(fn); break
                    except Exception as e:
                        log("clear", slot, fn, str(e)[:120])
        for fn, args in (("clear_slot_selection", (slot,)), ("set_single_slot_selection", (slot, unreal.MetaHumanPaletteItemKey()))):
            if hasattr(col.default_instance, fn):
                try:
                    getattr(col.default_instance, fn)(*args); done.append(fn)
                except Exception as e:
                    log("clear", slot, fn, str(e)[:120])
        log("cleared slot", slot, len(keys), "items via", done, "left", len(list(col.get_item_keys_for_slot(slot))))
    try:
        s.assemble_for_preview(character=ch)
        for slot in look.get("grooms", {}):
            for key in col.get_item_keys_for_slot(slot):
                ps = col.default_instance.get_instance_parameters(item_path=unreal.MetaHumanPaletteItemPath(item_key=key))
                log(slot, "params", [str(p.name) for p in ps])
                for p in ps:
                    v = look.get("groom_params", {}).get(str(p.name))
                    if v is not None:
                        p.set_float(value=float(v))
    except Exception as e:
        log("groom parameters:", str(e)[:300])


try:
    if "dup" in steps:
        src = os.environ["MH_FROM"]
        if EAL.does_asset_exist(path):
            EAL.delete_asset(path)
        EAL.duplicate_asset(f"{ROOT}/{src}", path)
        log("copied", src, "->", name)
    ch = character(name, create=False)
    with Editing(ch) as s:
        if "body" in steps:
            res = apply_body(ch, s)
            json.dump(res, open(f"{WORK}/body/{PV}_body_result.json", "w"), indent=1)
            export_geometry(ch)
            log("body", {k: res[k]["value"] for k in ("Height", "Shoulder Height", "Inseam", "Across Shoulder")})
        if "look" in steps:
            set_look(ch, s, json.load(open(f"{WORK}/look/{PLAYER}_look.json")))
        if "rig" in steps:
            rq = unreal.MetaHumanCharacterAutoRiggingRequestParams()
            rq.blocking = True; rq.report_progress = False
            rq.rig_type = unreal.MetaHumanRigType.JOINTS_AND_BLEND_SHAPES
            log("auto-rig ...")
            s.request_auto_rigging(ch, rq)
        if "textures" in steps:
            tq = unreal.MetaHumanCharacterTextureRequestParams()
            tq.blocking = True; tq.report_progress = False
            log("texture sources ...")
            s.request_texture_sources(ch, tq)
            log("high-res textures:", ch.has_high_resolution_textures)
        EAL.save_asset(path, only_if_is_dirty=False)
        if "assemble" in steps:
            if not s.can_build_meta_human(ch, True):
                raise RuntimeError("character cannot be built (see the engine log)")
            bp = unreal.MetaHumanCharacterEditorBuildParameters()
            bp.pipeline_type = unreal.MetaHumanDefaultPipelineType.CINEMATIC
            bp.pipeline_quality = unreal.MetaHumanQualityLevel.CINEMATIC
            bp.absolute_build_path = f"{ROOT}/built"
            bp.common_folder_path = f"{ROOT}/built/Common"
            bp.enable_wardrobe_item_validation = False
            log("assemble ...")
            try:
                s.build_meta_human(character=ch, params=bp)
            except Exception as e:                 # "cannot break link" messages of the duplicated Common control rigs arrive as errors
                log("build raised (continuing):", str(e)[:200])
    EAL.save_asset(path, only_if_is_dirty=False)
    if "assemble" in steps:
        EAL.save_directory(f"{ROOT}/built", only_if_is_dirty=True, recursive=True)
        assets = sorted(str(a) for a in EAL.list_assets(f"{ROOT}/built/{name}", recursive=True))
        json.dump({"assets": assets}, open(f"{WORK}/assembled_{name}.json", "w"), indent=1)
        log("assembled", len(assets), "assets")
    log("CHARACTER OK", steps)
except Exception:
    log("CHARACTER FAILED\n" + traceback.format_exc())
