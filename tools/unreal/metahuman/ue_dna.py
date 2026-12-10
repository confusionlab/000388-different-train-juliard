"""Face DNA round trip of a MetaHuman Character (characters round 5: face shape past the Creator's identity model).
    mh.ps1 ue_dna.py -NoLock -Set "MH_PLAYER=viola_right[;MH_VARIANT=T];MH_DNA_MODE=export"
        -> <work>/dna/<pv>/  (export_dna: head + body .dna of the character's current state) + geometry export (body/<pv>_mh_head.fbx)
    mh.ps1 ue_dna.py -NoLock -Set "MH_PLAYER=viola_right;MH_VARIANT=T;MH_DNA_MODE=import;MH_DNA_FILE=T:/.../head_edit.dna[;MH_DNA_ALIGN=NONE]"
        -> import_from_face_dna(import_whole_rig=True): the head's mesh, joints, skin weights and blend shapes come from the file
           (a fixed head, no longer refitted by the identity model), then commit + geometry export.
The DNA itself is edited outside the engine with Epic's dna / dnacalib Python modules (dna_face_edit.py, Python 3.10)."""
import glob, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

MODE = os.environ.get("MH_DNA_MODE", "export")
try:
    ch = character(create=False)
    if MODE == "export":
        out = os.environ.get("MH_DNA_OUT", f"{WORK}/dna/{PV}")
        os.makedirs(out, exist_ok=True)
        p = unreal.MetaHumanDNAExportParams()
        p.set_editor_property("external_path", out)
        p.set_editor_property("dna_head", True)
        p.set_editor_property("dna_body", True)
        with Editing(ch) as s:
            unreal.MetaHumanCharacterExportBlueprintLibrary.export_dna(ch, p)
            export_geometry(ch)
        files = sorted(glob.glob(out + "/*.dna"))
        log("dna export:", [(os.path.basename(f), os.path.getsize(f)) for f in files])
        if not files:
            raise RuntimeError("export_dna wrote no .dna into " + out)
    elif MODE == "import":
        f = os.environ["MH_DNA_FILE"]
        p = unreal.ImportFromDNAParams()
        p.set_editor_property("import_whole_rig", os.environ.get("MH_DNA_WHOLE", "1") == "1")
        p.set_editor_property("isolate_head_from_body", os.environ.get("MH_DNA_ISOLATE", "0") == "1")
        p.set_editor_property("alignment_options", getattr(unreal.MetaHumanAlignmentOptions, os.environ.get("MH_DNA_ALIGN", "NONE")))
        with Editing(ch) as s:
            r = s.import_from_face_dna(ch, f, p)
            log("dna import:", f, "->", r, "fixed_body_type", ch.get_editor_property("fixed_body_type"))
            if "SUCCESS" not in str(r).upper() and "NONE" not in str(r).upper():
                raise RuntimeError(f"import_from_face_dna returned {r}")
            EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)      # save first: later calls can crash a -nullrhi editor
            log("dna import: saved")
            if os.environ.get("MH_DNA_POST", "0") == "1":
                s.commit_face_state(ch)
                export_geometry(ch)
                EAL.save_asset(ch.get_path_name(), only_if_is_dirty=False)
    log("DNA OK", MODE, ch.get_name())
except Exception:
    log("DNA FAILED\n" + traceback.format_exc())
