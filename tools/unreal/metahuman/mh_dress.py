"""Spawn the dressed cellist MetaHuman in a level (used by ue_studio.py and ue_mh_scene.py; assets from ue_dress.py, list in <work>/dress.json).

  actor, hat_actor = spawn(skin="mh"|"photo", loc, rot, hat=False)
skin   "mh" = Option 1, MetaHuman synthesized skin (BP_MHC_cellist); "photo" = Option 2, delit photo albedo (BP_MHC_cellist_Photo)
hat    pillbox hat + rose attached to the face's 'head' socket; the groom switches to the variant without the flyaways under the hat.
The hat mesh is modelled in the character's reference-pose space, so its transform relative to the 'head' socket is the reference head
bone's inverse; it is measured once on a freshly spawned (un-animated, reference pose) actor and kept in <work>/hair/hat_attach.json."""
import json, os
import unreal
from mh_common import ROOT, PV, WORK, log

EAS = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
# the cellist: dress.json / hair/hat_attach.json (ue_dress.py); the other players: dress_<p>.json / hair/<p>_hat_attach.json, where the
# "hat" is any head accessory attached to the face's 'head' socket (viola_right's glasses: bl_glasses.py + ue_accessory.py)
_DF = f"{WORK}/dress.json" if PV == "cellist" else f"{WORK}/dress_{PV}.json"
DRESS = json.load(open(_DF)) if os.path.exists(_DF) else {}
ATTACH = f"{WORK}/hair/hat_attach.json" if PV == "cellist" else f"{WORK}/hair/{PV}_hat_attach.json"
# head joint of the final head in the reference pose (Blender (x, y, z) m of body/cellist_mh_head.fbx -> Unreal (x, -y, z) cm)
HEAD_REF_CM = (0.868, 9.985, 132.602)


def comps(actor):
    return {c.get_name(): c for c in actor.get_components_by_class(unreal.SceneComponent)}


def _ref_cs(comp, bone):
    """component-space transform of a bone on a freshly spawned, un-animated actor (= the mesh's reference pose; checked against
    HEAD_REF_CM by the caller). Measured once by ue_hat_measure.py and cached in hair/hat_attach.json."""
    return comp.get_socket_transform(bone, unreal.RelativeTransformSpace.RTS_COMPONENT)


def _rel_from_ref(face):
    """socket-relative transform of the hat, from the reference pose (actor at the origin, not animated)"""
    if os.path.exists(ATTACH):
        d = json.load(open(ATTACH))
        return unreal.Transform(unreal.Vector(*d["loc"]), unreal.Rotator(*d["rot"]), unreal.Vector(1, 1, 1))
    st = _ref_cs(face, "head")
    loc = st.translation
    err = ((loc.x - HEAD_REF_CM[0]) ** 2 + (loc.y - HEAD_REF_CM[1]) ** 2 + (loc.z - HEAD_REF_CM[2]) ** 2) ** 0.5
    log("head socket (component space)", loc, "reference head joint", HEAD_REF_CM, "distance cm", round(err, 3))
    if err > 0.5 and PV == "cellist":
        raise RuntimeError("the face is not in its reference pose; cannot measure the hat attachment")
    rel = st.inverse()                         # hat mesh space == component space at the reference pose
    r = rel.rotation.rotator()
    json.dump({"loc": [rel.translation.x, rel.translation.y, rel.translation.z], "rot": [r.roll, r.pitch, r.yaw],
               "note": "hat mesh transform relative to the face 'head' socket (inverse of the reference head bone, component space)"}, open(ATTACH, "w"), indent=1)
    return unreal.Transform(rel.translation, r, unreal.Vector(1, 1, 1))


def hat_rel():
    """the hat mesh's transform relative to the face 'head' socket (measured by ue_hat_measure.py)"""
    d = json.load(open(ATTACH))
    return unreal.Vector(*d["loc"]), unreal.Rotator(*d["rot"])


def bp_path(skin="mh", hat=False):
    if skin.startswith("bp:"):                 # any blueprint of the build, e.g. groom candidates (ue_groom_test.py)
        return f"{ROOT}/built/MHC_{PV}/{skin[3:]}"
    if skin == "clothed":                      # the other players: the carriage variant with the clothed body (ue_dress_stock.py MH_CLOTHED_COPY)
        return f"{ROOT}/built/MHC_{PV}/BP_MHC_{PV}_Clothed"
    return f"{ROOT}/built/MHC_{PV}/BP_MHC_{PV}" + ("_Photo" if skin == "photo" else "") + ("_Hat" if hat and PV == "cellist" else "")


def spawn(skin="mh", loc=unreal.Vector(0, 0, 0), rot=unreal.Rotator(0, 0, 0), hat=False, label=None, static_hat=True):
    """-> (character actor, hat actor or None). static_hat: the hat is placed in the character's reference-pose space (correct for an
    un-animated actor: the studio); for animated shots attach it to the 'head' socket in the sequence instead (ue_mh_scene.py)."""
    p = bp_path(skin, hat)
    bp = unreal.load_asset(p)
    if bp is None:
        raise RuntimeError("missing " + p + " (run ue_dress.py)")
    a = EAS.spawn_actor_from_object(bp, loc, rot)
    a.set_actor_label(label or f"MH_{PV}_{skin}" + ("_hat" if hat else ""))
    h = None
    if hat:
        h = EAS.spawn_actor_from_object(unreal.load_asset(DRESS["hat"].split(".")[0]), loc, rot)
        h.set_actor_label(a.get_actor_label() + "_hatmesh")
        h.static_mesh_component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    acc = spawn_acc(a, loc, rot)
    log("spawned", a.get_actor_label(), p, "hat", hat, "accessories", [x.get_actor_label() for x in acc])
    return a, h


# ---- round 2 accessories (several rigid meshes per player, each on its own bone; bl_accessory.py -> ue_acc.py) ----
ACC_UE = f"{WORK}/acc/{PV}/acc_ue.json"          # {"items": [{name, mesh, comp, socket, loc, rot}]} written by ue_acc.py; MH_ACC=0 disables


def acc_items():
    if os.environ.get("MH_ACC", "1") == "0" or not os.path.exists(ACC_UE):
        return []
    return json.load(open(ACC_UE)).get("items", [])


def spawn_acc(actor, loc=None, rot=None):
    """accessory actors <label>_acc_<name> at the character's transform (their meshes are in its reference-pose component space;
    animated shots attach them in the sequence: attach_acc_in_sequence). Old ones with the same labels are removed first."""
    lab = actor.get_actor_label()
    for x in EAS.get_all_level_actors():
        if x.get_actor_label().startswith(lab + "_acc_"):
            EAS.destroy_actor(x)
    loc = loc if loc is not None else actor.get_actor_location()
    rot = rot if rot is not None else actor.get_actor_rotation()
    out = []
    for it in acc_items():
        m = unreal.load_asset(it["mesh"].split(".")[0])
        if m is None:
            log("accessory mesh missing", it["mesh"]); continue
        h = EAS.spawn_actor_from_object(m, loc, rot)
        h.set_actor_label(f"{lab}_acc_{it['name']}")
        c = h.static_mesh_component
        c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        c.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
        c.set_editor_property("bounds_scale", 2.0)
        out.append(h)
    return out


def _attach_track(seq, actor_binding, actor, n, comp, socket, loc, rot):
    hb = seq.add_possessable(actor)
    at = hb.add_track(unreal.MovieScene3DAttachTrack)
    asec = at.add_section(); asec.set_range(0, n)
    asec.set_constraint_binding_id(seq.get_binding_id(actor_binding))
    for k, v in (("attach_socket_name", socket), ("attach_component_name", comp)):
        asec.set_editor_property(k, v)
    tt = hb.add_track(unreal.MovieScene3DTransformTrack)
    tsec = tt.add_section(); tsec.set_range(0, n)
    for ch, v in zip(tsec.get_all_channels(), [loc[0], loc[1], loc[2], rot[0], rot[1], rot[2], 1.0, 1.0, 1.0]):
        ch.set_default(float(v))
    return hb


def attach_acc_in_sequence(seq, actor_binding, mh_label, n):
    """every <mh_label>_acc_<name> actor in the level follows its bone: attach track (component / socket from acc_ue.json) + the
    socket-relative transform (inverse of the bone's reference transform), frames 0..n. Removes earlier bindings of those actors."""
    items = {it["name"]: it for it in acc_items()}
    for b in list(seq.get_possessables()):
        if str(b.get_display_name()).startswith(mh_label + "_acc_"):
            b.remove()
    done = []
    for x in EAS.get_all_level_actors():
        lab = x.get_actor_label()
        if not lab.startswith(mh_label + "_acc_"):
            continue
        it = items.get(lab[len(mh_label) + 5:])
        if it is None:
            continue
        _attach_track(seq, actor_binding, x, n, it["comp"], it["socket"], it["loc"], it["rot"])
        done.append((lab, it["comp"], it["socket"]))
    log("accessory attach tracks", done)
    return done


def attach_hat_in_sequence(seq, actor_binding, hat_actor, n):
    """the hat follows the head in renders: attach track (Face / 'head' socket) + its socket-relative transform, frames 0..n.
    (A level-side attachment to the MetaHuman blueprint's components is lost on save: its construction script re-creates them.)"""
    hb = seq.add_possessable(hat_actor)
    at = hb.add_track(unreal.MovieScene3DAttachTrack)
    asec = at.add_section(); asec.set_range(0, n)
    asec.set_constraint_binding_id(seq.get_binding_id(actor_binding))
    for k, v in (("attach_socket_name", "head"), ("attach_component_name", "Face")):
        asec.set_editor_property(k, v)
    rl, rr = hat_rel()
    tt = hb.add_track(unreal.MovieScene3DTransformTrack)
    tsec = tt.add_section(); tsec.set_range(0, n)
    vals = [rl.x, rl.y, rl.z, rr.roll, rr.pitch, rr.yaw, 1.0, 1.0, 1.0]
    chs = tsec.get_all_channels()
    for ch, v in zip(chs, vals):
        ch.set_default(float(v))
    log("hat attach track", hat_actor.get_actor_label(), [str(c.get_name()) for c in chs][:9], [round(v, 3) for v in vals])
    return hb
