"""Direct face-shape edit past the Creator's identity model (characters round 4): read the head's vertices in the conforming order
(get_mesh_data_for_conforming on the exported head geometry), optionally add a per-vertex displacement, and fit the face state to them
with the high-frequency delta ON (fit_state_to_target_vertices, bDisableHighFrequencyDelta=False, no alignment), then export.
    mh.ps1 ue_face_fitverts.py -NoLock -Set "MH_PLAYER=viola_right;MH_VARIANT=T[;MH_FIT_DELTA=T:/.../delta.json]"
MH_FIT_DELTA: {"delta": [[dx, dy, dz], ...]} cm, one per vertex of <work>/head/<pv>_fitverts.json (written by a run without it).
Use on a duplicate (ue_dup.py) first."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

try:
    ch = character(create=False)
    with Editing(ch) as s0:                         # the exported geometry assets are not kept between sessions: export now
        export_geometry(ch)
    geo = unreal.load_asset(f"{ROOT}/{PV}/geo/{ch.get_name()}_Head")
    if geo is None:
        raise RuntimeError("no exported head geometry; run ue_face_eval.py / ue_face_lm.py on this character first")
    S = subsystem()
    r = S.get_mesh_data_for_conforming(geo)
    verts, tris = (r[0], r[1]) if isinstance(r, tuple) else (r.out_vertices, r.out_triangle_indices)
    V = [[v.x, v.y, v.z] for v in verts]
    log("fitverts: head geometry", geo.get_path_name(), "verts", len(V), "tris", len(tris) // 3)
    json.dump({"verts": V, "tris": list(tris)}, open(f"{WORK}/head/{PV}_fitverts.json", "w"))
    f = os.environ.get("MH_FIT_DELTA")
    if f:
        D = json.load(open(f))["delta"]
        if len(D) != len(V):
            raise RuntimeError(f"delta has {len(D)} entries, head {len(V)}")
        V = [[a[0] + b[0], a[1] + b[1], a[2] + b[2]] for a, b in zip(V, D)]
    if f or os.environ.get("MH_FIT_IDENTITY") == "1":
        p = unreal.MetaHumanCharacterFitToVerticesParams()
        o = p.get_editor_property("options")
        o.set_editor_property("disable_high_frequency_delta", False)
        try:
            E = type(o.get_editor_property("alignment_options"))
            log("fitverts: alignment enum", E.__name__, [k for k in dir(E) if k.isupper()])
            o.set_editor_property("alignment_options", getattr(E, "NONE"))
        except Exception as e:
            log("fitverts: alignment NONE not available:", str(e)[:200], "options", o.export_text())
        p.set_editor_property("options", o)
        p.set_editor_property("head_vertices", [unreal.Vector3f(*v) for v in V])
        with Editing(ch) as s:
            ok = s.fit_state_to_target_vertices(ch, p)
            log("fitverts: fit returned", ok)
            log("fitverts: face eval after fit", ch.get_editor_property("face_evaluation_settings").export_text())
            s.commit_face_state(ch)
            export_geometry(ch)
        EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    log("FITVERTS OK", ch.get_name())
except Exception:
    log("FITVERTS FAILED\n" + traceback.format_exc())
