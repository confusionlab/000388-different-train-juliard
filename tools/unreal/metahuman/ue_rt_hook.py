"""Runtime hook for the -game Movie Render Queue run (replaces the editor-side ue_probe_pose.py, which looped forever on
"RegisterComponentWithWorld ... invalid or cleaned up world" while Sequencer toggled the look sub-levels in the editor world).

It runs INSIDE the real render (the same process, world, Sequencer evaluation, warm-up and sub-frame sampling the PNGs come from):
    set MH_RT=probe|mask[,probe]  MH_RT_OUT=<file prefix>   then
    mh_render.ps1 -Map /Game/DT/Maps/DT_Main -Extra "-ExecutePythonScript=<repo>/tools/unreal/metahuman/ue_rt_hook.py"
probe: after every engine tick (Slate post-tick = after the world tick that produced the frame being rendered) it records the
       pipeline's root frame number + segment state, the level-sequence player's time (with sub-frame), every Body bone and the Face's
       non-facial bones (component space), the Body / Face / cache components' world transforms and each cache's animation time.
       -> <prefix>.bin (float64 records) + <prefix>.json (header: bone names, record layout, component settings, notes).
mask:  swaps materials at runtime for the skin-visibility metric (rt_mask.py reads the PNGs): everything black (unlit), the garments
       black, the skin that the garments must cover = pure red, the skin that may show (face, hands, legs) = green. Material assets
       come from ue_mask_mats.py (/Game/MH/R3/M_R3_*).
Errors are counted and only the first few are logged (the earlier probe produced a 9 GB log).
"""
import array
import json
import os
import time
import traceback

import unreal

MODES = set(os.environ.get("MH_RT", "probe").split(","))
OUT = os.environ.get("MH_RT_OUT", "T:/unreal/metahuman/logs/rt_probe")
RTS_C = unreal.RelativeTransformSpace.RTS_COMPONENT
GC_REC = 9
S = {"ticks": 0, "rec": 0, "err": 0, "pipe": None, "body": None, "face": None, "gcs": None, "lsa": None, "hdr": None, "fh": None,
     "masked": False, "t0": time.time(), "last_seen": time.time(), "done": False}


def say(*a):
    unreal.log("[RT] " + " ".join(str(x) for x in a))


def T(t):
    q = t.rotation
    return [t.translation.x, t.translation.y, t.translation.z, q.x, q.y, q.z, q.w, t.scale3d.x, t.scale3d.y, t.scale3d.z]


def live(o):
    try:
        return o is not None and not o.get_name().startswith("Default__") and o.get_world() is not None
    except Exception:
        return False


def find_scene():
    pipe = next((p for p in unreal.ObjectIterator(unreal.MoviePipeline) if not p.get_name().startswith("Default__")), None)
    body = face = None
    for c in unreal.ObjectIterator(unreal.SkeletalMeshComponent):
        if c.get_name() not in ("Body", "Face") or not live(c):
            continue
        own = c.get_owner()
        if own is None or "BP_MHC_" not in own.get_class().get_name():
            continue
        if c.get_name() == "Body":
            body = c
        else:
            face = c
    gcs = []
    for c in unreal.ObjectIterator(unreal.GeometryCacheComponent):
        if live(c) and c.get_owner() is not None:
            gcs.append(c)
    lsa = next((a for a in unreal.ObjectIterator(unreal.LevelSequenceActor) if live(a)), None)
    return pipe, body, face, sorted(gcs, key=lambda c: c.get_owner().get_name()), lsa


def prop(o, k):
    try:
        v = o.get_editor_property(k)
        if hasattr(v, "get_path_name"):
            return v.get_path_name()
        return str(v)
    except Exception as e:
        return "ERR " + str(e)[:60]


def comp_info(c):
    d = {"name": c.get_name(), "class": c.get_class().get_name(), "owner": c.get_owner().get_name(), "owner_class": c.get_owner().get_class().get_path_name()}
    try:
        p = c.get_attach_parent(); d["attach_parent"] = p.get_name() if p else None
        d["rel"] = T(c.get_relative_transform())
    except Exception:
        pass
    if isinstance(c, unreal.SkinnedMeshComponent):
        for k in ("skeletal_mesh_asset", "leader_pose_component", "disable_post_process_blueprint", "forced_lod_model", "min_lod_model",
                  "animation_mode", "anim_class", "visibility_based_anim_tick_option", "enable_update_rate_optimizations",
                  "use_ref_pose_on_init_anim", "skin_cache_usage", "per_bone_motion_blur", "update_animation_in_editor"):
            d[k] = prop(c, k)
        for f in ("get_anim_instance", "get_post_process_instance"):
            try:
                ai = getattr(c, f)(); d[f] = ai.get_class().get_path_name() if ai else None
            except Exception as e:
                d[f] = "ERR " + str(e)[:60]
        try:
            d["anim_mode_now"] = str(c.get_animation_mode())
        except Exception:
            pass
        try:
            d["num_bones"] = c.get_num_bones()
        except Exception:
            pass
        try:
            d["tick_group"] = str(c.get_editor_property("primary_component_tick").get_editor_property("tick_group"))
        except Exception:
            pass
    if isinstance(c, unreal.GeometryCacheComponent):
        d["cache"] = prop(c, "geometry_cache")
        for f in ("get_duration", "get_number_of_frames", "get_playback_speed", "is_looping", "is_playing"):
            try:
                d[f] = getattr(c, f)()
            except Exception as e:
                d[f] = "ERR " + str(e)[:60]
        for k in ("looping", "running", "manual_tick", "start_time_offset", "playback_speed"):
            d[k] = prop(c, k)
    return d


def header():
    body, face = S["body"], S["face"]
    bb = [str(body.get_bone_name(i)) for i in range(body.get_num_bones())]
    fb = [str(face.get_bone_name(i)) for i in range(face.get_num_bones())]
    fb = [b for b in fb if not b.startswith("FACIAL_")]
    h = {"layout": "per record: meta[12], body_world[10], face_world[10], gc_world[10*ngc], gc_state[9*ngc], body_bones[10*nb], face_bones[10*nf]",
         "gc_rec": GC_REC, "gc_state": ["anim_time", "elapsed", "playing", "lo_x", "lo_y", "lo_z", "hi_x", "hi_y", "hi_z"],
         "meta": ["wall", "tick", "root_frame", "shot_frame", "pipe_state", "seg_state", "seq_frame", "seq_sub", "seq_rate_num", "seq_rate_den", "body_lod", "face_lod"],
         "bone_rec": "component space: px py pz qx qy qz qw sx sy sz (cm)", "bone_n": 10, "body_bones": bb, "face_bones": fb,
         "gcs": [c.get_owner().get_name() for c in S["gcs"]], "components": {}, "modes": sorted(MODES)}
    own = body.get_owner()
    h["actor"] = {"name": own.get_name(), "class": own.get_class().get_path_name(), "world": T(own.get_actor_transform())}
    for c in own.get_components_by_class(unreal.SceneComponent):
        try:
            h["components"][c.get_name()] = comp_info(c)
        except Exception as e:
            h["components"][c.get_name()] = {"ERR": str(e)[:100]}
    for c in S["gcs"]:
        h["components"]["GC:" + c.get_owner().get_name()] = comp_info(c)
        h["components"]["GC:" + c.get_owner().get_name()]["actor_world"] = T(c.get_owner().get_actor_transform())
    return h


def enum_i(v):
    try:
        return float(int(v))
    except Exception:
        try:
            return float(v.value)
        except Exception:
            return -1.0


def record():
    body, face, pipe = S["body"], S["face"], S["pipe"]
    L = getattr(unreal, "MoviePipelineLibrary", None) or getattr(unreal, "MoviePipelineBlueprintLibrary")
    meta = [time.time() - S["t0"], float(S["ticks"]), -1, -1, -1, -1, -1, 0, 0, 1, -1, -1]
    if pipe is not None:
        try:
            meta[2] = float(L.get_root_frame_number(pipe).value)
            meta[3] = float(L.get_current_shot_frame_number(pipe).value)
            meta[4] = enum_i(L.get_pipeline_state(pipe))
            meta[5] = enum_i(L.get_current_segment_state(pipe))
        except Exception:
            pass
    if S["lsa"] is not None:
        try:
            qt = S["lsa"].sequence_player.get_current_time()
            meta[6] = float(qt.time.frame_number.value); meta[7] = float(qt.time.sub_frame)
            meta[8] = float(qt.rate.numerator); meta[9] = float(qt.rate.denominator)
        except Exception:
            pass
    for i, c in ((10, body), (11, face)):
        try:
            meta[i] = float(c.get_predicted_lod_level())
        except Exception:
            pass
    a = array.array("d", meta)
    a.extend(T(body.get_world_transform())); a.extend(T(face.get_world_transform()))
    for c in S["gcs"]:
        a.extend(T(c.get_world_transform()))
    for c in S["gcs"]:                       # GC_REC values per cache: animation time, elapsed time, running, local bounds min / max
        v = [-1.0] * GC_REC
        try:
            v[0] = float(c.get_animation_time()); v[1] = float(c.get_elapsed_time()); v[2] = float(c.is_playing())
        except Exception:
            pass
        try:
            lo, hi = c.get_local_bounds()
            v[3:9] = [lo.x, lo.y, lo.z, hi.x, hi.y, hi.z]
        except Exception:
            pass
        a.extend(v)
    for c, names in ((body, S["hdr"]["body_bones"]), (face, S["hdr"]["face_bones"])):
        for b in names:
            t = c.get_socket_transform(b, RTS_C)
            q = t.rotation
            a.extend((t.translation.x, t.translation.y, t.translation.z, q.x, q.y, q.z, q.w, t.scale3d.x, t.scale3d.y, t.scale3d.z))
    a.tofile(S["fh"])
    S["rec"] += 1


def apply_mask():
    import mh_rt_mask
    n, rep = mh_rt_mask.apply(S["body"], S["face"], S["gcs"])
    say("mask materials applied to", n, "components; MetaHuman slots", rep)


def tick(dt):
    if S["done"]:
        return
    S["ticks"] += 1
    try:
        if S["body"] is None or S["ticks"] % 30 == 0 and S["pipe"] is None:
            pipe, body, face, gcs, lsa = find_scene()
            if body is not None and face is not None and S["body"] is None:
                S.update(pipe=pipe, body=body, face=face, gcs=gcs, lsa=lsa, masked=False, gcran=False, ppdone=False)
                os.makedirs(os.path.dirname(OUT), exist_ok=True)
                S["hdr"] = header()
                S["hdr"]["first_tick"] = S["ticks"]
                S["hdr"]["records_before"] = S["rec"]
                json.dump(S["hdr"], open(OUT + ".json", "w"), indent=1)
                if S["fh"] is None:
                    S["fh"] = open(OUT + ".bin", "wb")
                say("found MetaHuman", body.get_owner().get_name(), "gcs", len(gcs), "pipeline", pipe is not None, "-> " + OUT)
            elif pipe is not None and S["pipe"] is None:
                S["pipe"] = pipe
            if S["body"] is not None and lsa is not None:
                S["lsa"] = lsa
        if S["body"] is None:
            return
        if "ppon" in MODES and not S.get("ppdone"):        # test: body post-process anim BP (RigLogic correctives) ON at render time
            S["ppdone"] = True
            b = S["body"]
            try:
                b.set_disable_post_process_blueprint(False)
            except Exception as e:
                b.set_editor_property("disable_post_process_blueprint", False); say("ppon via property", e)
            try:
                pp = b.get_post_process_instance(); pn = pp.get_class().get_name() if pp else None
            except Exception:
                pn = "?"
            say("ppon: body post-process enabled; instance", pn, "disabled flag", b.get_editor_property("disable_post_process_blueprint"))
        if "gcstop" in MODES and not S.get("gcran"):       # reproduce the pre-fix level (caches not running) for the 'before' metric
            S["gcran"] = True
            for c in S["gcs"]:
                c.set_editor_property("running", False)
            say("gcstop: caches set NOT running", [c.is_playing() for c in S["gcs"]])
        if "gcrun" in MODES and not S.get("gcran"):        # experiment: let Sequencer's TickAtThisTime reach the caches (bRunning)
            S["gcran"] = True
            for c in S["gcs"]:
                try:
                    c.set_editor_property("running", True)
                except Exception as e:
                    say("running prop", e)
                    c.play()
            say("gcrun: caches set running", [c.is_playing() for c in S["gcs"]])
        if "mask" in MODES and not S["masked"]:
            S["masked"] = True
            apply_mask()
        if "probe" in MODES and S["fh"] is not None:
            if not live(S["body"]) or not live(S["face"]):
                say("components gone (map reload?); records so far", S["rec"])
                S.update(body=None, face=None, pipe=None, lsa=None, gcs=None)
                if S["fh"]:
                    S["fh"].flush()
                return
            record()
            if S["rec"] % 500 == 0:
                S["fh"].flush(); say("records", S["rec"])
    except Exception:
        S["err"] += 1
        if S["err"] <= 5:
            say("hook error", S["err"], traceback.format_exc()[-1500:])
        elif S["err"] == 6:
            say("further hook errors suppressed")
        if S["err"] > 200:
            S["done"] = True
            say("too many hook errors: hook off")


import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    S["handle"] = unreal.register_slate_post_tick_callback(tick)
    say("hook registered", sorted(MODES), OUT)
except Exception:
    say("hook registration failed", traceback.format_exc()[-800:])
