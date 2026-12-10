"""Task 6 (port to the main project), step 1, run in the MetaHuman project: the dependency closure of everything the carriage scene needs
from /Game/MH (hard + soft package references, recursive) -> <work>/port/port_packages.json. port_main.py copies exactly these packages.
    mh.ps1 ue_port_deps.py -Cmd [-Set MH_PORT_PLAYERS=cellist,violin_right,...]   (default: all four players that have a build)
Roots: the Option-1 blueprints (BP_MHC_<p>, BP_MHC_<p>_Hat), the character asset MHC_<p>, SEQ_MH_<p>, the garment caches / shoes / cloth
materials (cloth_ue.json), the hat and grooms (dress.json), M_Invisible, the round-3 mask materials (/Game/MH/R3, for the skin metric),
A_<p>_body and everything under /Game/MH/<p>/cloth. Packages outside /Game (plugin / engine content) are listed, not copied."""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unreal
from mh_common import *

AR = unreal.AssetRegistryHelpers.get_asset_registry()
try:
    roots = [f"{ROOT}/Materials/M_Invisible"]
    # every MetaHuman player of the carriage (MH_PORT_PLAYERS, default: those with a built blueprint); the cellist keeps her round-4 roots
    players = [p for p in os.environ.get("MH_PORT_PLAYERS", "cellist,violin_right,violin_left,viola_right").split(",") if p]
    for P_ in players:
        if not EAL.does_asset_exist(f"{ROOT}/built/MHC_{P_}/BP_MHC_{P_}"):
            log("port: no build for", P_); continue
        roots += [f"{ROOT}/built/MHC_{P_}/BP_MHC_{P_}", f"{ROOT}/built/MHC_{P_}/BP_MHC_{P_}_Hat", f"{ROOT}/built/MHC_{P_}/BP_MHC_{P_}_Clothed",
                  f"{ROOT}/MHC_{P_}", f"{ROOT}/Seq/SEQ_MH_{P_}", f"{ROOT}/{P_}/anim/A_{P_}_body"]
        cdir = f"{WORK}/cloth" if P_ == "cellist" else f"{WORK}/cloth/{P_}"
        info = json.load(open(f"{cdir}/cloth_ue.json")) if os.path.exists(f"{cdir}/cloth_ue.json") else {}
        roots += [p.split(".")[0] for p in info.get("caches", {}).values()]
        roots += [p.split(".")[0] for p in info.get("materials", {}).values()]
        if info.get("shoes"): roots.append(info["shoes"].split(".")[0])
        df = f"{WORK}/dress.json" if P_ == "cellist" else f"{WORK}/dress_{P_}.json"
        dress = json.load(open(df)) if os.path.exists(df) else {}
        def walk(v):
            if isinstance(v, str) and v.startswith("/Game/"): roots.append(v.split(".")[0])
            elif isinstance(v, dict): [walk(x) for x in v.values()]
            elif isinstance(v, list): [walk(x) for x in v]
        walk(dress)
        for d in ([f"{ROOT}/R3"] if P_ == "cellist" else []) + [f"{ROOT}/{P_}/cloth", f"{ROOT}/{P_}/hair", f"{ROOT}/{P_}/acc"]:
            if EAL.does_directory_exist(d):
                roots += [a.split(".")[0] for a in EAL.list_assets(d, recursive=True)]
    roots = sorted(set(r for r in roots if EAL.does_asset_exist(r)))
    opt = unreal.AssetRegistryDependencyOptions(include_soft_package_references=True, include_hard_package_references=True,
                                                include_searchable_names=False, include_soft_management_references=False, include_hard_management_references=False)
    seen, todo, outside, parent = set(), list(roots), set(), {}
    while todo:
        p = todo.pop()
        if p in seen: continue
        seen.add(p)
        for dep in (AR.get_dependencies(p, opt) or []):
            dep = str(dep)
            if dep.startswith("/Script/") or dep.startswith("/Engine/"):
                continue
            if not dep.startswith("/Game/"):
                outside.add(dep); continue
            if dep not in seen: todo.append(dep); parent.setdefault(dep, p)
    game = sorted(seen)
    nonmh = [p for p in game if not p.startswith(ROOT + "/")]
    entry = sorted({parent.get(q) for q in nonmh if parent.get(q, "").startswith(ROOT + "/")})   # /Game/MH packages that reference outside /Game/MH
    os.makedirs(f"{WORK}/port", exist_ok=True)
    json.dump({"roots": roots, "packages": game, "outside_game": sorted(outside), "game_not_under_mh": nonmh, "entry_points": entry, "parent": parent}, open(f"{WORK}/port/port_packages.json", "w"), indent=1)
    log("PORT DEPS OK", len(roots), "roots,", len(game), "packages under /Game;", len(nonmh), "not under", ROOT, nonmh[:10], "entry points:", entry, "; outside /Game:", sorted({o.split('/')[1] for o in outside}))
except Exception:
    log("PORT DEPS FAILED\n" + traceback.format_exc())
