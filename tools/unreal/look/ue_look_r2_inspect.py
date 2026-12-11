"""[look] round 2: read-only inventory of DT_Main for the photoreal pass (nothing is saved).
Coach material instances (parent, texture / scalar / vector parameters), coach + player actor transforms, look-sublevel lights / fog /
post settings, face / body / eye / garment material parameters of the four players.
    powershell -File tools/unreal/metahuman/mh.ps1 ../look/ue_look_r2_inspect.py -Cmd
-> T:/unreal/musician/look/r2/ue_inspect.json"""
import json, os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log
MEL = unreal.MaterialEditingLibrary
OUT = os.environ.get("LK_OUT", "T:/unreal/musician/look/r2/ue_inspect.json")
R = {"mats": {}, "actors": {}, "lights": {}, "post": {}, "people": {}}


def nm(o): return o.get_path_name() if o else None


def plain(v):
    if isinstance(v, (unreal.LinearColor, unreal.Color)): return [round(v.r, 4), round(v.g, 4), round(v.b, 4), round(v.a, 4)]
    if isinstance(v, unreal.Vector): return [round(v.x, 3), round(v.y, 3), round(v.z, 3)]
    if isinstance(v, unreal.Rotator): return [round(v.roll, 2), round(v.pitch, 2), round(v.yaw, 2)]
    if isinstance(v, (int, float, bool, str)) or v is None: return v
    if isinstance(v, unreal.Object): return nm(v)
    return str(v)[:200]


def mat_params(m):
    d = {"class": m.get_class().get_name(), "path": nm(m)}
    try:
        if isinstance(m, unreal.MaterialInstance):
            d["parent"] = nm(m.get_editor_property("parent"))
            d["sc"] = {str(p.parameter_info.name): round(p.parameter_value, 4) for p in m.get_editor_property("scalar_parameter_values")}
            d["vec"] = {str(p.parameter_info.name): plain(p.parameter_value) for p in m.get_editor_property("vector_parameter_values")}
            d["tex"] = {str(p.parameter_info.name): nm(p.parameter_value) for p in m.get_editor_property("texture_parameter_values")}
        base = m if isinstance(m, unreal.Material) else m.get_base_material()
        d["base"] = nm(base)
        d["base_sc"] = [str(x) for x in MEL.get_scalar_parameter_names(base)]
        d["base_vec"] = [str(x) for x in MEL.get_vector_parameter_names(base)]
        d["base_tex"] = [str(x) for x in MEL.get_texture_parameter_names(base)]
        d["shading"] = plain(base.get_editor_property("shading_model")); d["blend"] = plain(base.get_editor_property("blend_mode"))
        d["two_sided"] = base.get_editor_property("two_sided")
    except Exception as e:
        d["err"] = str(e)[:300]
    return d


try:
    for n in ("WallCream", "WallOlive", "PaintGreige", "Floor", "Glass", "DoorGlass", "Chrome", "Aluminium", "Brass", "DarkSteel", "Rubber",
              "Black", "Ceiling", "Mohair", "Piping", "LampGlobe"):
        m = unreal.load_asset(f"/Game/DT/Mat/MI_{n}")
        if m: R["mats"][n] = mat_params(m)
    unreal.EditorLoadingAndSavingUtils.load_map("/Game/DT/Maps/DT_Main")
    EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for a in EAS.get_all_level_actors():
        lab = a.get_actor_label(); lvl = a.get_level().get_outer().get_name() if a.get_level() else None
        e = {"class": a.get_class().get_name(), "level": lvl, "loc": plain(a.get_actor_location()), "rot": plain(a.get_actor_rotation()),
             "scale": plain(a.get_actor_scale3d()), "hidden": a.is_hidden_ed()}
        smc = a.get_component_by_class(unreal.StaticMeshComponent)
        if smc:
            e["mesh"] = nm(smc.get_editor_property("static_mesh"))
            e["mats"] = [nm(smc.get_material(i)) for i in range(smc.get_num_materials())]
        if isinstance(a, unreal.CineCameraActor):
            c = a.get_cine_camera_component()
            e["cam"] = {k: plain(c.get_editor_property(k)) for k in ("current_focal_length", "current_aperture")}
        lc = a.get_component_by_class(unreal.LightComponentBase)
        if lc:
            L = {}
            for k in ("intensity", "light_color", "temperature", "use_temperature", "source_angle", "source_radius", "source_width", "source_height",
                      "attenuation_radius", "cast_shadows", "volumetric_scattering_intensity", "intensity_units", "indirect_lighting_intensity",
                      "barn_door_angle", "barn_door_length", "specular_scale"):
                try: L[k] = plain(lc.get_editor_property(k))
                except Exception: pass
            L["level"] = lvl; L["rot"] = plain(a.get_actor_rotation()); L["loc"] = plain(a.get_actor_location()); L["class"] = lc.get_class().get_name()
            R["lights"][f"{lvl}/{lab}"] = L
        if isinstance(a, unreal.ExponentialHeightFog):
            fc = a.get_component_by_class(unreal.ExponentialHeightFogComponent)
            F = {}
            for k in ("fog_density", "fog_height_falloff", "enable_volumetric_fog", "volumetric_fog_scattering_distribution",
                      "volumetric_fog_extinction_scale", "volumetric_fog_albedo", "start_distance", "fog_inscattering_luminance", "fog_inscattering_color"):
                try: F[k] = plain(fc.get_editor_property(k))
                except Exception: pass
            R["lights"][f"{lvl}/{lab}"] = F
        if isinstance(a, unreal.PostProcessVolume):
            s = a.get_editor_property("settings"); d = {}
            for k in dir(s):
                if k.startswith("override_"):
                    try:
                        if s.get_editor_property(k): d[k[9:]] = plain(s.get_editor_property(k[9:]))
                    except Exception: pass
            R["post"][f"{lvl}/{lab}"] = d
        if lab.startswith("coach_") or "bench" in lab or "glass" in lab or lab.startswith("MH_") or "BP_MHC" in lab or lab.startswith("Cam") or lab.startswith("Land") or lab.startswith("Ext"):
            R["actors"][f"{lvl}/{lab}"] = e
        if a.get_component_by_class(unreal.GeometryCacheComponent):
            R["actors"][f"{lvl}/{lab}"] = e
            gm = {}
            for c in a.get_components_by_class(unreal.GeometryCacheComponent):
                for i in range(c.get_num_materials()):
                    m = c.get_material(i)
                    if m and m.get_name() not in R["people"].get("_cloth", {}): gm[m.get_name()] = mat_params(m)
            R["people"].setdefault("_cloth", {}).update(gm)
        if "BP_MHC" in a.get_class().get_name() or lab.startswith("MH_"):
            pe = {}
            for c in a.get_components_by_class(unreal.MeshComponent):
                for i in range(c.get_num_materials()):
                    m = c.get_material(i)
                    if m is None: continue
                    k = f"{c.get_name()}:{i}:{m.get_name()}"
                    if c.get_name() in ("Face", "Body") or "cloth" in m.get_name().lower() or "Eye" in m.get_name() or "Hair" in c.get_name() or i < 2:
                        pe[k] = mat_params(m)
            R["people"][lab] = pe
    log("LOOK R2 INSPECT OK", len(R["actors"]), len(R["lights"]), len(R["people"]))
except Exception:
    R["error"] = traceback.format_exc(); log("LOOK R2 INSPECT FAILED", R["error"][-400:])
os.makedirs(os.path.dirname(OUT), exist_ok=True)
json.dump(R, open(OUT, "w"), indent=1)
