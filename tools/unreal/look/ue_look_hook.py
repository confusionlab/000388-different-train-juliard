"""[look] runtime overrides inside the -game Movie Render Queue run (look-dev variants without saving any asset).
Loaded by the MH project's Content/Python/init_unreal.py when MH_RT is set:
    MH_RT=look  MH_RT_HOOK=<repo>/tools/unreal/look/ue_look_hook.py  LK_OPS=<ops.json>   then mh_render.ps1 ...
ops.json = list of operations, applied once per world (after the MetaHumans exist), re-applied when the map reloads:
  {"op": "mat", "owner": "BP_MHC_", "comp": "Face", "slot": "head", "mat": "/Game/Look/Diag/M_LK_Flat", "vec": {"Color": [0,1,0]}, "sc": {...}}
      every live mesh component whose owner CLASS contains `owner`, whose name contains `comp` (optional; "*" = any), on the slots whose
      current material name contains `slot` (optional): the material `mat` (a MID when vec / sc given), or with no `mat` a MID of the
      current material with vec / sc / tex parameters set
  {"op": "cls", "cls": "GeometryCacheComponent", ...same keys}    match on the component class instead of the owner
  {"op": "vis", "owner": "...", "comp": "...", "on": false}
  {"op": "light", "cls": "DirectionalLight|RectLight|SkyLight|...", "set": {"intensity": 5.0, "temperature": 5200}}
  {"op": "pp", "set": {"auto_exposure_bias": 1.0, ...}, "override": true}   every PostProcessVolume's settings (bOverride_* set with override)
  {"op": "cine", "set": {"current_aperture": 2.8, ...}}                     every CineCameraComponent
  {"op": "cvar", "name": "r.xxx", "value": "1"}
  {"op": "spawn", "mesh": "/Game/...", "loc": [x, y, z], "rot": [roll, pitch, yaw], "scale": [...], "mats": {"0": "/Game/..."}}
  light / pp: optional "level" (substring of the actor's level, e.g. "DT_Look_Warm"); light: optional "label" (actor name substring);
  mat: optional "slotpath" (substring of the current material's path or of a parent's); values that are "/Game/..." strings load assets
Log lines start with [LK]."""
import json, os, traceback
import unreal

OPS = json.load(open(os.environ["LK_OPS"])) if os.environ.get("LK_OPS") else []
S = {"ticks": 0, "world": None, "err": 0, "done": False, "n": 0}


def say(*a):
    unreal.log("[LK] " + " ".join(str(x) for x in a))


def live(o):
    try:
        return o is not None and not o.get_name().startswith("Default__") and o.get_world() is not None
    except Exception:
        return False


def lc(v):
    return unreal.LinearColor(v[0], v[1], v[2], v[3] if len(v) > 3 else 1.0)


def set_params(mid, op):
    for k, v in (op.get("vec") or {}).items(): mid.set_vector_parameter_value(k, lc(v))
    for k, v in (op.get("sc") or {}).items(): mid.set_scalar_parameter_value(k, float(v))
    for k, v in (op.get("tex") or {}).items(): mid.set_texture_parameter_value(k, unreal.load_asset(v))


def comp_match(c, op):
    own = c.get_owner()
    if own is None: return False
    if op["op"] == "cls":
        if op["cls"] not in c.get_class().get_name(): return False
    elif op.get("owner") and op["owner"] not in own.get_class().get_name():
        return False
    if op.get("comp", "*") != "*" and op["comp"] not in c.get_name(): return False
    return True


def chain(m):
    """name and path of a material and its parents (a MID made by an earlier op still matches its source's name / path)"""
    out = []
    while m is not None and len(out) < 6:
        try: out += [m.get_name(), m.get_path_name()]
        except Exception: break
        m = m.get_editor_property("parent") if isinstance(m, unreal.MaterialInstance) else None
    return " ".join(out)


def lvl_name(a):
    try:
        l = a.get_level(); return l.get_outer().get_name() if l else ""
    except Exception:
        return ""


def val(v):
    if isinstance(v, list): return lc(v)
    if isinstance(v, str) and v.startswith("/"): return unreal.load_asset(v)
    return v


def do_spawn(op, w):
    """{"op": "spawn", "mesh": "/Game/...", "loc": [x, y, z] cm, "rot": [roll, pitch, yaw], "scale": [..], "mats": {"0": "/Game/..."}}"""
    xf = unreal.Transform(unreal.Vector(*op.get("loc", [0, 0, 0])), unreal.Rotator(*op.get("rot", [0, 0, 0])), unreal.Vector(*op.get("scale", [1, 1, 1])))
    a = unreal.GameplayStatics.begin_deferred_actor_spawn_from_class(w, unreal.StaticMeshActor, xf)
    a = unreal.GameplayStatics.finish_spawning_actor(a, xf)
    c = a.static_mesh_component
    c.set_mobility(unreal.ComponentMobility.MOVABLE)
    c.set_static_mesh(unreal.load_asset(op["mesh"]))
    for i, m in (op.get("mats") or {}).items(): c.set_material(int(i), unreal.load_asset(m))
    return a


def do_mat(op):
    n = 0
    base = unreal.load_asset(op["mat"]) if op.get("mat") else None
    for c in unreal.ObjectIterator(unreal.MeshComponent):
        if not live(c) or not comp_match(c, op): continue
        for i in range(c.get_num_materials()):
            cur = c.get_material(i)
            cn = cur.get_name() if cur else ""
            if "Invisible" in cn or cn == "M_Hide": continue
            if op.get("slot") and op["slot"].lower() not in chain(cur).lower(): continue
            if op.get("slotpath") and op["slotpath"] not in chain(cur): continue
            if base is not None and not (op.get("vec") or op.get("sc") or op.get("tex")):
                c.set_material(i, base)
            else:
                mid = c.create_dynamic_material_instance(i, base or cur)
                set_params(mid, op)
            n += 1
    return n


def apply_all():
    rep = []
    for op in OPS:
        try:
            k = op["op"]
            if k in ("mat", "cls"):
                rep.append((k, op.get("owner") or op.get("cls"), op.get("comp"), do_mat(op)))
            elif k == "vis":
                n = 0
                for c in unreal.ObjectIterator(unreal.PrimitiveComponent):
                    if live(c) and comp_match(c, op): c.set_visibility(bool(op.get("on", False))); n += 1
                rep.append(("vis", n))
            elif k == "light":
                n = 0
                for c in unreal.ObjectIterator(unreal.LightComponentBase):
                    if live(c) and op["cls"] in c.get_owner().get_class().get_name() and (not op.get("level") or op["level"] in lvl_name(c.get_owner()))                             and (not op.get("label") or op["label"] in c.get_owner().get_name()):
                        for p, v in op["set"].items():
                            c.set_editor_property(p, val(v))
                        n += 1
                rep.append(("light", op["cls"], n))
            elif k == "pp":
                n = 0
                for v in unreal.ObjectIterator(unreal.PostProcessVolume):
                    if not live(v): continue
                    s = v.get_editor_property("settings")
                    if op.get("level") and op["level"] not in lvl_name(v): continue
                    for p, v_ in op["set"].items():
                        if p.startswith("color_") and isinstance(v_, list): v_ = unreal.Vector4(*(v_ + [1.0] * (4 - len(v_))))
                        else: v_ = val(v_)
                        s.set_editor_property(p, v_)
                        if op.get("override", True):
                            try: s.set_editor_property("override_" + p, True)
                            except Exception: pass
                    v.set_editor_property("settings", s); n += 1
                rep.append(("pp", n))
            elif k == "cine":
                n = 0
                for c in unreal.ObjectIterator(unreal.CineCameraComponent):
                    if not live(c): continue
                    for p, cv in op["set"].items():
                        if p.startswith("focus."):
                            fs = c.get_editor_property("focus_settings"); fs.set_editor_property(p[6:], cv); c.set_editor_property("focus_settings", fs)
                        else:
                            c.set_editor_property(p, cv)
                    n += 1
                rep.append(("cine", n))
            elif k == "comp":          # any component class in a level: {"op": "comp", "cls": "ExponentialHeightFogComponent", "level": "...", "set": {...}}
                n = 0
                for c in unreal.ObjectIterator(getattr(unreal, op["cls"])):
                    if not live(c) or (op.get("level") and op["level"] not in lvl_name(c.get_owner())): continue
                    for p, v_ in op["set"].items(): c.set_editor_property(p, val(v_))
                    n += 1
                rep.append(("comp", op["cls"], n))
            elif k == "spawn":
                do_spawn(op, S["world"]); rep.append(("spawn", op["mesh"].split("/")[-1]))
            elif k == "cvar":
                unreal.SystemLibrary.execute_console_command(None, f"{op['name']} {op['value']}"); rep.append(("cvar", op["name"]))
        except Exception:
            S["err"] += 1
            if S["err"] < 6: say("op error", op, traceback.format_exc()[-600:])
    say("applied", rep)


def tick(dt):
    if S["done"]: return
    S["ticks"] += 1
    if S["ticks"] % 10: return
    try:
        bodies = [c for c in unreal.ObjectIterator(unreal.SkeletalMeshComponent)
                  if c.get_name() == "Body" and live(c) and c.get_owner() and "BP_MHC_" in c.get_owner().get_class().get_name()]
        if len(bodies) < int(os.environ.get("LK_NMH", "4")): return
        w = bodies[0].get_world()
        if S["world"] is None or S["world"] != w:
            S["world"] = w; S["n"] += 1
            apply_all()
            if S["n"] > 50: S["done"] = True
    except Exception:
        S["err"] += 1
        if S["err"] < 6: say("tick error", traceback.format_exc()[-600:])


try:
    S["handle"] = unreal.register_slate_post_tick_callback(tick)
    say("hook registered", len(OPS), "ops")
except Exception:
    say("hook registration failed", traceback.format_exc()[-600:])
