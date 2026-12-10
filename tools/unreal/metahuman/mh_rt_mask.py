"""Runtime material swap for the skin-visibility metric (imported by ue_rt_hook.py in MH_RT=mask runs; assets from ue_mask_mats.py).
Everything that is drawn becomes unlit black (it still occludes), except the MetaHuman skin: body -> MI_R3_Body, face skin -> MI_R3_Face
(red = skin a garment must cover, green = skin that may show; the body keeps its clothed opacity mask). Invisible materials stay invisible
(the old character's hidden body sections), particles and decals are switched off."""
import unreal

R3 = "/Game/MH/R3"


def _live(o):
    try:
        return o is not None and not o.get_name().startswith("Default__") and o.get_world() is not None
    except Exception:
        return False


def apply(body, face, gcs=None):
    black = unreal.load_asset(f"{R3}/M_R3_Black")
    mib = unreal.load_asset(f"{R3}/MI_R3_Body")
    mif = unreal.load_asset(f"{R3}/MI_R3_Face")
    n = 0
    report = []
    for c in unreal.ObjectIterator(unreal.PrimitiveComponent):
        if not _live(c):
            continue
        cls = c.get_class().get_name()
        if "Niagara" in cls or "ParticleSystem" in cls:
            try:
                c.set_visibility(False)
            except Exception:
                pass
            continue
        try:
            k = c.get_num_materials()
        except Exception:
            continue
        for i in range(k):
            try:
                cur = c.get_material(i)
                nm = cur.get_name() if cur else ""
                if "Invisible" in nm or nm == "M_Hide" or nm.startswith("M_Hide_"):
                    continue
                if c == body:
                    m = mib if "Body" in nm or "body" in nm else black
                    c.set_material(i, m); report.append(("Body", i, nm, m.get_name()))
                elif c == face:
                    skin = ("Skin" in nm or "Head" in nm) and not any(k in nm for k in ("Eye", "Teeth", "Lash", "Lacrimal", "Saliva"))
                    m = mif if skin else black
                    c.set_material(i, m); report.append(("Face", i, nm, m.get_name()))
                else:
                    c.set_material(i, black)
            except Exception:
                pass
        n += 1
    for d in unreal.ObjectIterator(unreal.DecalComponent):
        if _live(d):
            try:
                d.set_visibility(False)
            except Exception:
                pass
    return n, report
