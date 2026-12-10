"""Task 6 (port the MetaHuman cellist into the MAIN project), step 2 - plain Python, no Unreal running on either project.
    python port_main.py [--deps T:/unreal/metahuman/port/port_packages.json] [--backup T:/unreal/backup_main_pre_metahuman] [--dry]
* backs up the main project's Content/DT, the .uproject and Config/DefaultEngine.ini (once; an existing backup is kept);
* --exclude <pattern>: packages left out (kept as they are in the main project);
* copies every package of the dependency closure (ue_port_deps.py, run in the MetaHuman project) from DifferentTrains_MH/Content to
  DifferentTrains/Content under the SAME /Game path (/Game/MH/...), i.e. what the editor's Migrate does, keeping references intact;
  packages under /Game/DT are never copied (the main project has its own build of them);
* enables the MetaHuman project's plugins in the main .uproject (MetaHuman, MetaHumanCharacter, MetaHumanSDK, MetaHumanCoreTech, RigLogic,
  ControlRig, IKRig, GeometryCache, AlembicImporter, AlembicHairImporter, Chaos cloth / outfit assets) - merged, nothing removed;
* adds [GeometryCacheStreamerSettings] (garment caches streamed ahead) to the main DefaultEngine.ini if missing;
* installs Content/Python/init_unreal.py (the runtime-probe loader; inert unless MH_RT + MH_RT_HOOK are set in a -game run).
Writes <work>/port/port_main.json (files, bytes)."""
import argparse, fnmatch, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MHC = json.load(open(os.path.join(HERE, "mh_config.json")))
DTC = json.load(open(os.path.join(HERE, "..", "dt_config.json")))
ap = argparse.ArgumentParser()
ap.add_argument("--deps", default=MHC["work"] + "/port/port_packages.json")
ap.add_argument("--backup", default="T:/unreal/backup_main_pre_metahuman")
ap.add_argument("--dry", action="store_true")
ap.add_argument("--exclude", action="append", default=[], help="fnmatch pattern of /Game packages NOT to copy, e.g. '/Game/MH/*/anim/*' "
                "(round 4: the MH project's A_<p>_body are the musician-engine carriage bake; the main project keeps its procplay ones)")
a = ap.parse_args()
src_proj, dst_proj = MHC["project"], DTC["project"]
SRC, DST = os.path.join(os.path.dirname(src_proj), "Content"), os.path.join(os.path.dirname(dst_proj), "Content")
EXT = (".uasset", ".umap", ".uexp", ".ubulk", ".uptnl")

# backups
if not a.dry and not os.path.exists(a.backup):
    os.makedirs(a.backup)
    shutil.copytree(os.path.join(DST, "DT"), os.path.join(a.backup, "Content_DT"))
    shutil.copy2(dst_proj, a.backup)
    shutil.copy2(os.path.join(os.path.dirname(dst_proj), "Config", "DefaultEngine.ini"), a.backup)
    print("backup ->", a.backup)

deps = json.load(open(a.deps))
files, nbytes, missing, skipped = [], 0, [], []
for pkg in deps["packages"]:
    if pkg.startswith("/Game/DT/") or any(fnmatch.fnmatch(pkg, x) for x in a.exclude):
        skipped.append(pkg); continue
    rel = pkg[len("/Game/"):].replace("/", os.sep)
    found = False
    for e in EXT:
        s = os.path.join(SRC, rel + e)
        if os.path.exists(s):
            d = os.path.join(DST, rel + e)
            found = True
            files.append(d); nbytes += os.path.getsize(s)
            if not a.dry:
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)
    if not found:
        missing.append(pkg)

# plugins
up = json.load(open(dst_proj)); mp = json.load(open(src_proj))
have = {p["Name"]: p for p in up["Plugins"]}
added = []
for p in mp["Plugins"]:
    if p["Name"] not in have:
        up["Plugins"].insert(len(up["Plugins"]) - 1 if up["Plugins"] and up["Plugins"][-1]["Name"] == "ModelingToolsEditorMode" else len(up["Plugins"]), dict(p)); added.append(p["Name"])
    elif p.get("Enabled") and not have[p["Name"]].get("Enabled") and p["Name"] != "ModelingToolsEditorMode":
        have[p["Name"]]["Enabled"] = True; added.append(p["Name"] + " (enabled)")
if added and not a.dry:
    open(dst_proj, "w", newline="\r\n").write(json.dumps(up, indent="\t") + "\n")

# engine ini
ini = os.path.join(os.path.dirname(dst_proj), "Config", "DefaultEngine.ini")
s = open(ini, encoding="utf-8").read()
ini_added = False
if "GeometryCacheStreamerSettings" not in s and not a.dry:
    s = s.rstrip("\r\n") + "\n\n[/Script/GeometryCacheStreamer.GeometryCacheStreamerSettings]\n; MetaHuman garment caches (57 s): stream the whole take ahead\nLookAheadBuffer=60.0\nMaxMemoryAllowed=16384.0\n"
    open(ini, "w", encoding="utf-8", newline="\r\n").write(s.replace("\r\n", "\n")); ini_added = True   # CRLF like the rest of the file

# python init
py_dst = os.path.join(DST, "Python", "init_unreal.py")
if not a.dry:
    os.makedirs(os.path.dirname(py_dst), exist_ok=True)
    shutil.copy2(os.path.join(HERE, "project", "init_unreal.py"), py_dst)

rep = dict(packages=len(deps["packages"]), copied_files=len(files), gb=round(nbytes / 1e9, 2), missing=missing, skipped_dt=skipped,
           plugins_added=added, ini_added=ini_added, outside_game=deps.get("outside_game", [])[:50], dry=a.dry)
os.makedirs(MHC["work"] + "/port", exist_ok=True)
json.dump(rep, open(MHC["work"] + "/port/port_main.json", "w"), indent=1)
print(json.dumps({k: v for k, v in rep.items() if k != "outside_game"}, indent=1))
