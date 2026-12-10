"""Stages `scene` and `sequences`.

scene      /Game/DT/Maps/DT_Main: coach (static meshes at the origin), the four players at their seats, three cine cameras.
           One always-loaded sublevel per look in looks.json (DT_Look_<Name>): sun, sky dome + sky light, haze, the moving
           land outside (three scrolling layers per side + ground), lamps, post-process volume.
sequences  /Game/DT/Seq/SEQ_<Look>_<Camera>: animation of the four players (30 fps keys played at 0.999 so that key k
           falls on frame k of the 29.97 fps timeline), audio, camera cut, and a level-visibility track that shows the
           look's sublevel and hides the others.
Coach frame: the web scene's (x, y up, z) in metres is Unreal (x, z, y) * 100.
"""
import json
import os

import unreal

from dt_common import CFG, EAL, HERE, MEL, ROOT, SRC, TOOLS, create, exists, load, log, save, state
from ue_materials import instance, MAT
import importlib
import ue_trainshake                                      # train motion (only when <src>/trainshake/car_body.json exists)
importlib.reload(ue_trainshake)

MAPS = ROOT + "/Maps"
MAIN = MAPS + "/DT_Main"
SEQ = ROOT + "/Seq"
LOOKS = json.load(open(os.path.join(HERE, "looks.json")))
def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


# Per-renderer trims: a look with a "pathtraced" block gets a second sublevel and sequences, <Name>_PT, built from the
# look with those values laid over it (the path tracer carries more light into the coach than Lumen does).
for _k in [k for k in LOOKS if not k.startswith("_")]:
    _pt = LOOKS[_k].pop("pathtraced", None)
    if _pt:
        LOOKS[_k + "_PT"] = _merge(LOOKS[_k], _pt)
LOOK_NAMES = [k for k in LOOKS if not k.startswith("_")]

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
V = unreal.Vector
R = unreal.Rotator


def web(p):
    """web coach frame (x, y up, z) in metres -> Unreal cm"""
    return V(p[0] * 100.0, p[2] * 100.0, p[1] * 100.0)


def col(c, a=1.0):
    return unreal.LinearColor(c[0], c[1], c[2], a)


def spawn(cls_or_asset, loc=V(0, 0, 0), rot=R(0, 0, 0), label=None, folder=None):
    if isinstance(cls_or_asset, unreal.Class) or isinstance(cls_or_asset, type):
        a = EAS.spawn_actor_from_class(cls_or_asset, loc, rot)
    elif isinstance(cls_or_asset, unreal.StaticMesh):          # spawn_actor_from_object does not work in a commandlet
        a = EAS.spawn_actor_from_class(unreal.StaticMeshActor, loc, rot)
        a.static_mesh_component.set_static_mesh(cls_or_asset)
    elif isinstance(cls_or_asset, unreal.SkeletalMesh):
        a = EAS.spawn_actor_from_class(unreal.SkeletalMeshActor, loc, rot)
        a.skeletal_mesh_component.set_skeletal_mesh_asset(cls_or_asset)
    else:
        raise RuntimeError(f"cannot spawn {cls_or_asset}")
    if a is None:
        raise RuntimeError(f"could not spawn {cls_or_asset}")
    if label:
        a.set_actor_label(label)
    if folder:
        a.set_folder_path(folder)
    return a


def clear_current_world():
    n = 0
    for a in EAS.get_all_level_actors():
        cn = a.get_class().get_name()
        if cn in ("WorldSettings", "Brush", "WorldDataLayers", "WorldPartitionMiniMap", "LevelBounds", "DefaultPhysicsVolume", "LevelScriptActor"):
            continue
        try:
            if EAS.destroy_actor(a):
                n += 1
        except Exception:
            pass
    return n


# ------------------------------------------------------------------------------------------------------------ main level
def build_main():
    man = json.load(open(SRC + "/coach/coach_manifest.json"))
    for obj, d in man["objects"].items():
        a = spawn(load(f"{ROOT}/Coach/coach_{obj}"), label=obj[3:], folder="Coach/" + d["group"])
        c = a.static_mesh_component
        c.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
        if d["group"] in ("Glass", "Lamps"):
            c.set_editor_property("cast_shadow", False)
        if d["group"] == "Glass":
            c.set_editor_property("affect_dynamic_indirect_lighting", False)
            c.set_editor_property("visible_in_ray_tracing", True)
    log("coach placed:", len(man["objects"]), "actors")

    place = json.load(open(SRC + "/players/placement.json"))
    st = state()["players"]
    still_t = CFG["still_frame"] / CFG["anim_fps"]
    for p in CFG["players"]:
        seat = place["players"][p]["seat"]
        a = spawn(load(st[p]["mesh"]), web((seat[0], 0.0, seat[1])), R(0, 0, -90.0), label=p, folder="Players")   # roll, pitch, yaw
        a.set_actor_scale3d(V(place["scale"], place["scale"], place["scale"]))
        c = a.skeletal_mesh_component
        c.set_editor_property("bounds_scale", 3.0)
        c.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
        try:
            d = c.get_editor_property("animation_data")
            d.set_editor_property("anim_to_play", load(st[p]["anim"]))
            d.set_editor_property("saved_looping", True)
            d.set_editor_property("saved_playing", False)
            d.set_editor_property("saved_position", still_t)
            c.set_editor_property("animation_data", d)
        except Exception as e:
            log("animation preview pose not set:", e)
        for k, v in (("cast_shadow", True), ("cast_inset_shadow", False), ("visible_in_ray_tracing", True)):
            try:
                c.set_editor_property(k, v)
            except Exception:
                pass
    log("players placed", {p: place["players"][p]["seat"] for p in CFG["players"]}, "scale", place["scale"])

    for name, d in CFG["cameras"].items():
        pos, look = web(d["pos"]), web(d["look"])
        rot = unreal.MathLibrary.find_look_at_rotation(pos, look)
        a = spawn(unreal.CineCameraActor, pos, rot, label="Cam_" + name, folder="Cameras")
        c = a.get_cine_camera_component()
        fb = c.get_editor_property("filmback")
        fb.set_editor_property("sensor_width", 36.0)
        fb.set_editor_property("sensor_height", 20.25)
        c.set_editor_property("filmback", fb)
        ls = c.get_editor_property("lens_settings")
        for k, v in (("min_focal_length", 8.0), ("max_focal_length", 300.0), ("min_f_stop", 1.2), ("max_f_stop", 22.0), ("diaphragm_blade_count", 9)):
            ls.set_editor_property(k, v)
        c.set_editor_property("lens_settings", ls)
        c.set_editor_property("current_focal_length", float(d["focal"]))
        c.set_editor_property("current_aperture", float(d["fstop"]))
        fs = c.get_editor_property("focus_settings")
        fs.set_editor_property("focus_method", unreal.CameraFocusMethod.MANUAL)
        fs.set_editor_property("manual_focus_distance", (web(d["focus"]) - pos).length())
        c.set_editor_property("focus_settings", fs)
    log("cameras placed:", list(CFG["cameras"]))
    ue_trainshake.rig_scene(spawn)                     # coach, players, coach-mounted cameras onto the moving CoachRig


# ------------------------------------------------------------------------------------------------------------ looks
def set_post(settings, values):
    for k, v in values.items():
        try:
            cur = settings.get_editor_property(k)
        except Exception:
            log("!! post-process: no property", k)
            continue
        if isinstance(cur, unreal.Vector4):
            v = unreal.Vector4(*v)
        elif isinstance(cur, unreal.LinearColor):
            v = unreal.LinearColor(*v)
        elif isinstance(cur, unreal.EnumBase):
            v = getattr(type(cur), v)
        elif isinstance(cur, bool):
            v = bool(v)
        elif isinstance(cur, int):
            v = int(v)
        elif isinstance(cur, float):
            v = float(v)
        settings.set_editor_property(k, v)
        for flag in ("override_" + k, "b_override_" + k):
            try:
                settings.set_editor_property(flag, True)
                break
            except Exception:
                continue
        else:
            log("!! post-process: no override flag for", k)


def travel_m():
    """How far the land runs during the clip."""
    n = json.load(open(SRC + "/players/placement.json"))["frames"]
    return CFG["train_speed_mps"] * n * CFG["fps"][1] / CFG["fps"][0]


def card(label, look, mesh, mat, side, dist_m, bottom_m, height_m, length_m):
    length_m += travel_m()                                   # starts at +travel/2, the sequence moves it to -travel/2
    a = spawn(mesh, V(travel_m() * 50.0, side * dist_m * 100.0, (bottom_m + height_m / 2) * 100.0), R(90.0, 0, 0),
              label=f"Ext_{label}_{'far' if side > 0 else 'near'}side_{look}", folder="Exterior")
    a.set_actor_scale3d(V(length_m, height_m, 1.0))
    c = a.static_mesh_component
    c.set_material(0, mat)
    c.set_editor_property("cast_shadow", False)
    c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    return a


def build_look(name):
    d = LOOKS[name]
    speed = CFG["train_speed_mps"] * 100.0
    plane = load("/Engine/BasicShapes/Plane")
    tex = lambda n: load(f"{ROOT}/Tex/Coach/{n}")
    F = "Look_" + name

    # sun
    s = d["sun"]
    sun = spawn(unreal.DirectionalLight, V(0, 0, 400), unreal.MathLibrary.make_rot_from_x(V(*s["dir"])), "Sun", F)
    c = sun.light_component
    c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    c.set_intensity(s["lux"])
    c.set_light_color(col(s["color"]))
    for k, v in (("light_source_angle", s["source_angle"]), ("volumetric_scattering_intensity", s["volumetric"]),
                 ("indirect_lighting_intensity", s["indirect"]), ("atmosphere_sun_light", False), ("cast_shadows", True),
                 ("shadow_source_angle_factor", 1.0)):
        try:
            c.set_editor_property(k, v)
        except Exception as e:
            log("sun property", k, "skipped:", e)

    # sky dome (IsSky, feeds the real-time sky light capture) + sky light
    k = d["sky"]
    sky_mi = instance(f"MI_Sky_{name}", load(MAT + "/M_Sky"), dict(Brightness=k["brightness"]),
                      dict(Horizon=k["horizon"], Zenith=k["zenith"], Ground=k["ground"]))
    dome = spawn(load("/Engine/BasicShapes/Sphere"), V(0, 0, 0), R(0, 0, 0), "SkyDome", F)
    dome.set_actor_scale3d(V(60000, 60000, 60000))          # 30 km radius
    dc = dome.static_mesh_component
    dc.set_material(0, sky_mi)
    dc.set_editor_property("cast_shadow", False)
    for kk, vv in (("affect_dynamic_indirect_lighting", False), ("visible_in_ray_tracing", False)):
        try:
            dc.set_editor_property(kk, vv)
        except Exception:
            pass
    sl = spawn(unreal.SkyLight, V(0, 0, 300), R(0, 0, 0), "SkyLight", F)
    lc = sl.light_component
    lc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    lc.set_editor_property("real_time_capture", True)
    lc.set_intensity(k["skylight"])
    try:
        lc.set_editor_property("volumetric_scattering_intensity", 1.0)
    except Exception:
        pass

    # haze
    f = d["fog"]
    fog = spawn(unreal.ExponentialHeightFog, V(0, 0, 0), R(0, 0, 0), "Haze", F)
    fc = fog.component
    fc.set_fog_density(f["density"])
    fc.set_fog_height_falloff(f["falloff"])
    fc.set_fog_max_opacity(f["max_opacity"])
    fc.set_fog_cutoff_distance(f["cutoff"])
    fc.set_fog_inscattering_color(col(f["inscatter"]))
    fc.set_volumetric_fog(True)
    fc.set_volumetric_fog_scattering_distribution(f["scattering"])
    fc.set_volumetric_fog_albedo(unreal.Color(int(f["albedo"][2] * 255), int(f["albedo"][1] * 255), int(f["albedo"][0] * 255), 255))
    fc.set_volumetric_fog_extinction_scale(f["extinction"])
    fc.set_volumetric_fog_distance(f["distance"])

    # the land outside: far panorama, tree line, trackside (per side), ground
    e = d["exterior"]
    # name, texture, masked, distance, height, image row (0 top .. 1 bottom) that lies at eye height, brightness, visible length
    layers = (("Far", "ext_far", False, 1500.0, 900.0, 0.62, e["far"], 14000.0),
              ("Mid", "ext_mid", True, 75.0, 27.0, 0.80, e["mid"], 1500.0),
              ("Near", "ext_near", True, 9.5, 8.5, 0.66, e["near"], 400.0))
    eye = 1.35
    for lname, tname, masked, dist, height, horizon, bright, length in layers:
        t = tex(tname)
        aspect = t.blueprint_get_size_x() / t.blueprint_get_size_y()
        bottom = eye - (1.0 - horizon) * height                       # the image's horizon row at eye height
        for side in (1, -1):
            mi = instance(f"MI_Ext_{lname}_{name}_{'F' if side > 0 else 'N'}", load(MAT + ("/M_ExteriorMasked" if masked else "/M_Exterior")),
                          dict(TileLength=aspect * height * 100.0, Bottom=bottom * 100.0, Height=height * 100.0,
                               Brightness=bright, Offset=0.0 if side > 0 else 0.37,
                               Wash=e.get("wash", [0, 0, 0])[("Far", "Mid", "Near").index(lname)]),
                          dict(Tint=e["tint"], WashColor=e.get("wash_color", [0.9, 0.9, 0.9])), dict(Image=t))
            card(lname, name, plane, mi, side, dist, bottom, height, length)
    gmi = instance(f"MI_Ground_{name}", load(MAT + "/M_Ground"), None, dict(Color=e["ground"]))
    g = spawn(plane, V(0, 0, -150.0), R(0, 0, 0), "Ground", "Exterior")
    g.set_actor_scale3d(V(30000, 30000, 1))
    g.static_mesh_component.set_material(0, gmi)
    g.static_mesh_component.set_editor_property("cast_shadow", False)

    # lamps
    lm = d["lamps"]
    man = json.load(open(SRC + "/coach/coach_manifest.json"))["layout"]
    if lm["candela"] > 0:
        n = int(man["length"] / 2)
        for i in range(n):
            x = -man["length"] / 2 + 1.0 + i * 2.0
            pl = spawn(unreal.PointLight, V(x * 100, 0, (man["apex"] - 0.14) * 100), R(0, 0, 0), f"Lamp_{i}", F + "/Lamps")
            pc = pl.light_component
            pc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
            pc.set_editor_property("intensity_units", unreal.LightUnits.CANDELAS)
            pc.set_intensity(lm["candela"])
            pc.set_light_color(col(lm["color"]))
            pc.set_editor_property("source_radius", 8.0)
            pc.set_editor_property("attenuation_radius", 600.0)
            pc.set_editor_property("cast_shadows", i in (3, 4))        # only the lamps near the quartet

    # window lights: soft sources in the window openings (rim light from the windows, independent of the sun)
    wl = d.get("window_lights")
    if wl:
        for i, bx in enumerate(man["bays"]):
            if not (wl["x_range"][0] <= bx <= wl["x_range"][1]):
                continue
            side = wl["side"]
            zc = (man["sill"] + man["win_top"]) / 2
            rl = spawn(unreal.RectLight, V(bx * 100, side * (man["half_width"] - 0.03) * 100, zc * 100), R(0, 0, -90.0 * side), f"Window_{i}", F + "/Windows")
            rc = rl.light_component
            rc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
            rc.set_editor_property("intensity_units", unreal.LightUnits.CANDELAS)
            rc.set_intensity(wl["candela"])
            rc.set_light_color(col(wl["color"]))
            for k, v in (("source_width", man["win_w"] * 100), ("source_height", (man["win_top"] - man["sill"]) * 100), ("attenuation_radius", 450.0),
                         ("barn_door_angle", wl.get("barn_angle", 88.0)), ("barn_door_length", wl.get("barn_length", 20.0)),
                         ("volumetric_scattering_intensity", wl.get("volumetric", 1.0)), ("cast_shadows", True), ("specular_scale", 1.0)):
                try:
                    rc.set_editor_property(k, v)
                except Exception as e:
                    log("window light property", k, "skipped:", e)

    # post-process (film look, exposure, renderer quality)
    pp = spawn(unreal.PostProcessVolume, V(0, 0, 0), R(0, 0, 0), "Look", F)
    pp.set_editor_property("unbound", True)
    pp.set_editor_property("priority", 1.0)
    ps = pp.get_editor_property("settings")
    set_post(ps, d["post"])
    pp.set_editor_property("settings", ps)
    log("look built:", name)


def build_scene():
    if exists(MAIN):
        ok = LES.load_level(MAIN)
        n = clear_current_world()
        log("reusing", MAIN, "loaded", ok, "- removed", n, "actors")
    else:
        if not LES.new_level(MAIN):
            raise RuntimeError("could not create " + MAIN)
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    LES.set_current_level_by_name("DT_Main")
    build_main()
    have = {}
    for sl in unreal.EditorLevelUtils.get_levels(world):
        have[sl.get_outermost().get_name().split("/")[-1]] = sl
    for name in LOOK_NAMES:
        lv = f"DT_Look_{name}"
        if lv not in have:
            st = unreal.EditorLevelUtils.create_new_streaming_level(unreal.LevelStreamingAlwaysLoaded, f"{MAPS}/{lv}")
            if st is None:
                raise RuntimeError("could not create sublevel " + lv)
        if not LES.set_current_level_by_name(lv):
            raise RuntimeError("could not make current: " + lv)
        build_look(name)
    LES.set_current_level_by_name("DT_Main")
    LES.save_all_dirty_levels()
    unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
    log("levels saved:", MAIN, [f"DT_Look_{n}" for n in LOOK_NAMES])


# ------------------------------------------------------------------------------------------------------------ sequences
def near_glass(actors, cam_label):
    """the coach window pane nearest to a camera (actor label contains 'glass'; distance to its bounds centre)"""
    pos = actors[cam_label].get_actor_location()
    best, bd = None, 1e9
    for label, a in actors.items():
        if "glass" in label.lower():
            o, _ = a.get_actor_bounds(False)
            d = (o - pos).length()
            if d < bd:
                best, bd = a, d
    return best, bd


def hide_in_sequence(seq, actor, n):
    """hidden for the whole sequence only (visibility track; the level keeps it visible for every other sequence)"""
    b = seq.add_possessable(actor)
    vs = b.add_track(unreal.MovieSceneVisibilityTrack).add_section()
    vs.set_range(0, n)
    vs.get_all_channels()[0].set_default(False)


def build_sequences():
    LES.load_level(MAIN)
    actors = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
    place = json.load(open(SRC + "/players/placement.json"))
    st = state()["players"]
    n = int(place["frames"])
    fps = unreal.FrameRate(CFG["fps"][0], CFG["fps"][1])
    rate = (n / CFG["anim_fps"]) / (n * CFG["fps"][1] / CFG["fps"][0])        # 0.999: key k on timeline frame k
    wave = load(ROOT + "/Audio/quartet")
    made = []
    for look in LOOK_NAMES:
        for cam in CFG["cameras"]:
            name = f"SEQ_{look}_{cam}"
            if exists(f"{SEQ}/{name}"):
                EAL.delete_asset(f"{SEQ}/{name}")
            seq = TOOLS.create_asset(name, SEQ, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
            seq.set_display_rate(fps)
            seq.set_playback_start(0)
            seq.set_playback_end(n)
            seq.set_view_range_start(-0.5)
            seq.set_view_range_end(n / 29.97 + 0.5)
            for p in CFG["players"]:
                b = seq.add_possessable(actors[p])
                tr = b.add_track(unreal.MovieSceneSkeletalAnimationTrack)
                sec = tr.add_section()
                sec.set_range(0, n)
                prm = sec.get_editor_property("params")
                prm.set_editor_property("animation", load(st[p]["anim"]))
                try:                                         # 5.5+: the play rate is a time-warp variant
                    pr = prm.get_editor_property("play_rate")
                    pr.set_fixed_play_rate(rate)
                    prm.set_editor_property("play_rate", pr)
                except Exception:
                    prm.set_editor_property("play_rate", rate)
                sec.set_editor_property("params", prm)
            at = seq.add_track(unreal.MovieSceneAudioTrack)
            asec = at.add_section()
            asec.set_sound(wave)
            asec.set_range(0, n)
            cb = seq.add_possessable(actors["Cam_" + cam])
            ct = seq.add_track(unreal.MovieSceneCameraCutTrack)
            csec = ct.add_section()
            csec.set_range(0, n)
            csec.set_camera_binding_id(seq.get_binding_id(cb))
            ue_trainshake.key_sequence(seq, actors, n, cam, cb)  # the car body's motion (and the camera operator's)
            if CFG["cameras"][cam].get("hide_near_glass"):       # a camera outside the coach: the pane right in front of the lens mirrors
                pane, d = near_glass(actors, "Cam_" + cam)       # the bright exterior and washes the frame out -> hidden in its sequences
                if pane is not None:
                    hide_in_sequence(seq, pane, n)
                    log("near pane hidden in", name, pane.get_actor_label(), "%.0f cm from the camera" % d)
            half = travel_m() * 50.0                           # the land outside runs past: +half .. -half (cm), linear
            for label, actor in actors.items():
                if not (label.startswith("Ext_") and label.endswith("_" + look)):
                    continue
                eb = seq.add_possessable(actor)
                tt = eb.add_track(unreal.MovieScene3DTransformTrack)
                ts = tt.add_section()
                ts.set_range(0, n)
                loc, rot, sc = actor.get_actor_location(), actor.get_actor_rotation(), actor.get_actor_scale3d()
                vals = [None, loc.y, loc.z, rot.roll, rot.pitch, rot.yaw, sc.x, sc.y, sc.z]
                for ch, v in zip(ts.get_all_channels()[:9], vals):
                    if v is None:
                        ch.add_key(unreal.FrameNumber(0), half, interpolation=unreal.MovieSceneKeyInterpolation.LINEAR)
                        ch.add_key(unreal.FrameNumber(n), -half, interpolation=unreal.MovieSceneKeyInterpolation.LINEAR)
                    else:
                        ch.set_default(v)
            vt = seq.add_track(unreal.MovieSceneLevelVisibilityTrack)
            for i, other in enumerate(LOOK_NAMES):
                vs = vt.add_section()
                vs.set_range(0, n)
                vs.set_row_index(i)
                vs.set_visibility(unreal.LevelVisibility.VISIBLE if other == look else unreal.LevelVisibility.HIDDEN)
                vs.set_level_names([f"DT_Look_{other}"])
            save(seq)
            made.append(name)
    log("sequences:", made, "frames", n, "anim play rate %.5f" % rate)
