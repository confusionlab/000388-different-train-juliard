"""Read-only parity dump (round 4): the train motion and the cellist's animation as BUILT in a project, for comparing the MetaHuman project
with the main project (and both with the bake). Nothing is saved.
    MH:    mh.ps1 ue_parity.py -Cmd -Set "DT_SRC=T:/unreal/metahuman/src;MH_PARITY_OUT=T:/unreal/metahuman/r4/parity_mh.json"
    main:  UnrealEditor-Cmd <DifferentTrains.uproject> -run=pythonscript -script=<this> (env MH_PARITY_OUT=...; read-only)
Writes: CoachRig transform keys of SEQ_<look>_<cam> (default Warm_Close) at every frame 0..1700 (loc cm + rotator), the cellist player's
AnimSequence (state.json) bone LOCAL rotations / translations for a few bones at every frame, and - if the project has it - the MetaHuman's
A_cellist_body (hand_l, hand_r, spine_03, head, pelvis)."""
import json, os, sys
import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from dt_common import state

OUT = os.environ.get("MH_PARITY_OUT", "T:/unreal/metahuman/r4/parity.json")
SEQ = os.environ.get("MH_PARITY_SEQ", "/Game/DT/Seq/SEQ_Warm_Close")
out = {"project": unreal.Paths.get_project_file_path(), "seq": SEQ, "rig": {}, "player": {}, "mh": {}}
seq = unreal.load_asset(SEQ)
for b in seq.get_bindings():
    if str(b.get_display_name()) != "CoachRig":
        continue
    for tr in b.get_tracks():
        for sec in tr.get_sections():
            vals = {}
            for i, c in enumerate(sec.get_all_channels()[:6]):
                for k in c.get_keys():
                    ft = k.get_time()
                    f = int(round(ft.frame_number.value + ft.sub_frame))
                    vals.setdefault(f, [0.0] * 6)[i] = k.get_value()
            out["rig"] = {f: v for f, v in sorted(vals.items())}


def bones(anim, names, n):
    res = {}
    for nm in names:
        try:
            unreal.AnimationLibrary.get_bone_pose_for_frame(anim, nm, 0, False)
        except Exception:
            continue
        rows = []
        for f in range(n):
            t = unreal.AnimationLibrary.get_bone_pose_for_frame(anim, nm, f, False)
            q, p = t.rotation, t.translation
            rows.append([q.x, q.y, q.z, q.w, p.x, p.y, p.z])
        if any(abs(rows[0][j] - rows[-1][j]) > 1e-9 for j in range(7)) or nm == "instrument":
            res[nm] = rows
    return res


st = state()["players"]["cellist"]
pa = unreal.load_asset(st["anim"])
out["player_anim"] = st["anim"]
out["player"] = bones(pa, ["Spine", "Spine2", "Head", "LeftHand", "RightHand", "LeftForeArm", "LeftHandIndex3", "mixamorig_Spine", "mixamorig_Head", "mixamorig_LeftHand", "mixamorig_RightHand", "mixamorig_LeftForeArm", "mixamorigSpine", "mixamorig:Spine", "mixamorigHead", "mixamorig:Head", "mixamorigLeftHand", "mixamorig:LeftHand",
                           "mixamorigRightHand", "mixamorig:RightHand", "instrument", "bow"], 1700)
mh = "/Game/MH/cellist/anim/A_cellist_body"
if unreal.EditorAssetLibrary.does_asset_exist(mh):
    out["mh"] = bones(unreal.load_asset(mh), ["pelvis", "spine_03", "head", "hand_l", "hand_r", "index_03_l", "thumb_03_l"], 1700)
json.dump(out, open(OUT, "w"))
unreal.log("[MH] PARITY dump -> %s rig keys %d player bones %s mh bones %s" % (OUT, len(out["rig"]), list(out["player"]), list(out["mh"])))
