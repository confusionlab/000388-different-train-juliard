"""[integration] round 2: move the players' seats in DT_Main (MetaHuman project DifferentTrains_MH only) and give the players moved off the
bench a chair; the coach-mounted cameras that frame them move with them.

    mh.ps1 ../../musician/perf/ue_perf_seats.py -NoGpu -Set "MH_SEATS_STEP=list|chair|apply;MH_SEATS_TO=<placement.json>"
  list   read-only: actors per player (label, attach parent, world location), cameras and their transform keys in the SEQ_* -> seats_list.json
  chair  import SM_MH_Chair (bl_chair.py FBX) to /Game/MH/Props/SM_MH_Chair with the coach's MI_Mohair / MI_DarkSteel
  apply  per player: the old (hidden) Meshy actor <p>, MH_<p> and every MH_<p>_* actor not attached to one of them (garments, hat, accessories,
         props: their sequence tracks are relative to the MetaHuman) move by (target seat - current location) in the coach frame (the
         actors ride CoachRig; the move is a world offset at the rig's rest pose, so it is the same in the rig's frame); a chair
         MH_<p>_chair (placement "chair": true) at the MetaHuman's transform, riding CoachRig; cameras (CAMS below) move by their offset
         and every transform key of their binding in /Game/DT/Seq/SEQ_* (operator shake = absolute relative-location keys) moves with them.
         Idempotent: the players move to the target (a second run moves nothing); the cameras' applied offsets are recorded in
         <seats dir>/seats_applied.json and only the remainder is applied.
The re-run of ue_mh_scene.py keeps the new seats (it spawns MH_<p> at the old actor's location)."""
import json, os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "unreal", "metahuman"))
import unreal
from mh_common import EAL, TOOLS, log, ride_coach

LES = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
MAIN = "/Game/DT/Maps/DT_Main"
STEP = os.environ.get("MH_SEATS_STEP", "list")
TO = os.environ.get("MH_SEATS_TO", "T:/unreal/musician/integration/seats/placement_r4.json")
DIR = os.path.dirname(TO)
CHAIR_FBX = os.environ.get("MH_SEATS_CHAIR_FBX", DIR + "/SM_MH_Chair.fbx")
CHAIR = "/Game/MH/Props/SM_MH_Chair"
PLAYERS = ["cellist", "violin_left", "viola_right", "violin_right"]
# camera offsets (cm, coach frame) = how the players they frame moved: Default / Aisle look at the whole quartet (mean lateral move of the
# four), Close frames the cellist, HandsL / HandsR the viola player's hands
place_to = json.load(open(TO))
place_from = json.load(open(os.environ.get("MH_SEATS_FROM", "T:/unreal/metahuman/src/players/placement.json")))
dy = {p: (place_to["players"][p]["seat"][1] - place_from["players"][p]["seat"][1]) * 100 for p in PLAYERS}
dx = {p: (place_to["players"][p]["seat"][0] - place_from["players"][p]["seat"][0]) * 100 for p in PLAYERS}
mean = lambda d: sum(d.values()) / len(d)
CAMS = {"Cam_Default": (mean(dx), mean(dy)), "Cam_Aisle": (mean(dx), mean(dy)), "Cam_Close": (dx["cellist"], dy["cellist"]),
        "Cam_HandsL": (dx["viola_right"], dy["viola_right"]), "Cam_HandsR": (dx["viola_right"], dy["viola_right"])}
# explicit offsets win: [dx, dy] or [dx, dy, dz, dpitch] (cm, cm, cm, deg)
CAMS.update({k: tuple(v) for k, v in place_to.get("cameras", {}).items() if k.startswith("Cam_")})
CAMS = {k: tuple(list(v) + [0.0] * (4 - len(v))) for k, v in CAMS.items()}
V = unreal.Vector


def vec(v):
    return [round(v.x, 3), round(v.y, 3), round(v.z, 3)]


def parent_label(a):
    p = a.get_attach_parent_actor()
    return p.get_actor_label() if p else None


def player_actors(actors, p):
    lab = "MH_" + p
    own = {l: a for l, a in actors.items() if l == p or l == lab or l.startswith(lab + "_")}
    return {l: a for l, a in own.items() if parent_label(a) not in own}, own


def sequences():
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    out = []
    for d in reg.get_assets_by_path("/Game/DT/Seq", recursive=True):
        if str(d.asset_class_path.asset_name) == "LevelSequence":
            out.append(unreal.load_asset(str(d.package_name)))
    return out


def cam_sections(seq, cam_label):
    secs = []
    for b in seq.get_bindings():
        if str(b.get_display_name()) != cam_label:
            continue
        for t in b.get_tracks():
            if isinstance(t, unreal.MovieScene3DTransformTrack):
                secs += list(t.get_sections())
    return secs


def chan_info(sec):
    ch = sec.get_all_channels()[:6]
    res = []
    for c in ch:
        ks = c.get_keys()
        res.append(dict(name=str(c.get_name()), n=len(ks), first=round(ks[0].get_value(), 3) if ks else None, default=round(c.get_default(), 3) if c.has_default() else None))
    return res


def do_list(actors):
    out = {"players": {}, "cameras": {}, "rig": None}
    rig = actors.get("CoachRig")
    if rig:
        out["rig"] = dict(loc=vec(rig.get_actor_location()), rot=[round(x, 4) for x in (rig.get_actor_rotation().roll, rig.get_actor_rotation().pitch, rig.get_actor_rotation().yaw)])
    for p in PLAYERS:
        top, own = player_actors(actors, p)
        out["players"][p] = {l: dict(parent=parent_label(a), world=vec(a.get_actor_location()), moves=l in top, folder=str(a.get_folder_path())) for l, a in sorted(own.items())}
    seqs = sequences()
    for c in CAMS:
        a = actors.get(c)
        if not a:
            continue
        r = a.get_editor_property("root_component")
        out["cameras"][c] = dict(world=vec(a.get_actor_location()), relative=vec(r.get_editor_property("relative_location")), parent=parent_label(a), offset=CAMS[c],
                                 seqs={s.get_name(): [chan_info(x) for x in cam_sections(s, c)] for s in seqs if cam_sections(s, c)})
    json.dump(out, open(DIR + "/seats_list.json", "w"), indent=1)
    log("SEATS LIST", json.dumps(out)[:3000])


def do_chair():
    if EAL.does_asset_exist(CHAIR):
        EAL.delete_asset(CHAIR)
    t = unreal.AssetImportTask()
    t.filename, t.destination_path, t.destination_name = CHAIR_FBX, "/Game/MH/Props", "SM_MH_Chair"
    t.replace_existing = True; t.automated = True; t.save = True
    o = unreal.FbxImportUI()
    o.import_mesh = True; o.import_as_skeletal = False; o.import_animations = False; o.import_materials = False; o.import_textures = False
    o.mesh_type_to_import = unreal.FBXImportType.FBXIT_STATIC_MESH
    sm = o.static_mesh_import_data
    sm.combine_meshes = True; sm.auto_generate_collision = False; sm.generate_lightmap_u_vs = False
    sm.normal_import_method = unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS
    t.options = o
    TOOLS.import_asset_tasks([t])
    m = unreal.load_asset(CHAIR)
    if m is None:
        raise RuntimeError("chair import failed")
    for i, slot in enumerate(m.get_editor_property("static_materials")):
        nm = str(slot.get_editor_property("material_slot_name"))
        mi = unreal.load_asset("/Game/DT/Mat/MI_Mohair" if "Mohair" in nm else "/Game/DT/Mat/MI_DarkSteel")
        m.set_material(i, mi)
    EAL.save_asset(CHAIR, only_if_is_dirty=False)
    b = m.get_bounding_box()
    log("chair imported", CHAIR, "bounds", vec(b.min), vec(b.max))


def offset_keys(sec, d):
    """d = (dx, dy, dz, droll, dpitch, dyaw) added to the location / rotation channels (operator shake keys are absolute values)"""
    ch = sec.get_all_channels()[:6]
    for c, v in zip(ch, d):
        if abs(v) < 1e-6:
            continue
        for k in c.get_keys():
            k.set_value(k.get_value() + v)
        if c.has_default():
            c.set_default(c.get_default() + v)


def do_apply(actors):
    rig = actors.get("CoachRig")
    rest = rig.get_actor_location() if rig else V(0, 0, 0)
    done = {"players": {}, "cameras": {}, "chairs": []}
    # the rig's rest pose in the editor: the actors were placed at seat x 100 (world) and attached KEEP_WORLD -> a world offset now is
    # a coach-frame offset as long as the rig is unrotated in the editor (checked)
    if rig:
        rr = rig.get_actor_rotation()
        if max(abs(rr.roll), abs(rr.pitch), abs(rr.yaw)) > 1e-3:
            raise RuntimeError("CoachRig is rotated in the editor (%s): offsets would need its frame" % rr)
    for p in PLAYERS:
        top, own = player_actors(actors, p)
        old = actors[p]
        seat = place_to["players"][p]["seat"]
        cur = old.get_actor_location()
        d = V(seat[0] * 100.0 - cur.x, seat[1] * 100.0 - cur.y, 0.0)
        moved = []
        if d.length() > 0.01:
            for l, a in top.items():
                a.add_actor_world_offset(d, False, False); moved.append(l)
        done["players"][p] = dict(offset=vec(d), moved=moved)
        log("seat", p, "offset", vec(d), "moved", moved)
        lab = "MH_%s_chair" % p
        if lab in actors:
            EAS.destroy_actor(actors[lab])
        if place_to["players"][p].get("chair"):
            mh = actors["MH_" + p]
            ch = EAS.spawn_actor_from_object(unreal.load_asset(CHAIR), mh.get_actor_location(), mh.get_actor_rotation())
            ch.set_actor_label(lab); ch.set_folder_path("Players")
            c = ch.static_mesh_component
            for k, v in (("cast_shadow", True), ("visible_in_ray_tracing", True)):
                try: c.set_editor_property(k, v)
                except Exception: pass
            ride_coach(ch, EAS)
            done["chairs"].append(dict(label=lab, world=vec(ch.get_actor_location()), yaw=round(ch.get_actor_rotation().yaw, 3)))
    applied_f = DIR + "/seats_applied.json"
    applied = json.load(open(applied_f)) if os.path.exists(applied_f) else {"cameras": {}}
    seqs = sequences()
    touched = set()
    for c, want in CAMS.items():
        a = actors.get(c)
        if not a:
            continue
        prev = list(applied["cameras"].get(c, [])) + [0.0] * 4
        d = [want[i] - prev[i] for i in range(4)]          # dx, dy, dz, dpitch
        if max(abs(x) for x in d) < 1e-3:
            continue
        a.add_actor_world_offset(V(d[0], d[1], d[2]), False, False)
        if abs(d[3]) > 1e-6:
            r = a.get_actor_rotation(); a.set_actor_rotation(unreal.Rotator(roll=r.roll, pitch=r.pitch + d[3], yaw=r.yaw), False)
        n = 0
        for s in seqs:
            for sec in cam_sections(s, c):
                offset_keys(sec, (d[0], d[1], d[2], 0.0, d[3], 0.0)); n += 1; touched.add(s)
        applied["cameras"][c] = list(want)
        done["cameras"][c] = dict(offset=d, sections=n)
        log("camera", c, "offset", d, "sections", n)
    LES.save_current_level()
    for s in touched:
        EAL.save_loaded_asset(s, only_if_is_dirty=False)
    json.dump(applied, open(applied_f, "w"), indent=1)
    json.dump(done, open(DIR + "/seats_apply_result.json", "w"), indent=1)
    log("SEATS APPLY", json.dumps(done)[:3000])


try:
    if STEP == "chair":
        do_chair()
    else:
        LES.load_level(MAIN)
        actors = {a.get_actor_label(): a for a in EAS.get_all_level_actors()}
        do_list(actors) if STEP == "list" else do_apply(actors)
    log("PERF SEATS OK", STEP)
except Exception:
    log("PERF SEATS FAILED", traceback.format_exc())
