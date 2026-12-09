"""Shared helpers for the Unreal build scripts (run inside UnrealEditor-Cmd, see ue_build.py)."""
import json
import os
import time

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "dt_config.json")))
SRC = os.environ.get("DT_SRC", CFG["src"]).replace("\\", "/")
LOGFILE = os.environ.get("DT_LOG", CFG["log"])
ROOT = "/Game/DT"
STATE = SRC + "/state.json"

EAL = unreal.EditorAssetLibrary
MEL = unreal.MaterialEditingLibrary
TOOLS = unreal.AssetToolsHelpers.get_asset_tools()
T0 = time.time()


def log(*a):
    s = " ".join(str(x) for x in a)
    unreal.log("[DT] " + s)
    try:
        with open(LOGFILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')} {time.time() - T0:6.1f}s] {s}\n")
    except Exception:
        pass


def state(update=None):
    d = json.load(open(STATE)) if os.path.exists(STATE) else {}
    if update:
        d.update(update)
        json.dump(d, open(STATE, "w"), indent=1)
    return d


def load(path):
    a = unreal.load_asset(path)
    if a is None:
        raise RuntimeError("missing asset " + path)
    return a


def exists(path):
    return EAL.does_asset_exist(path)


def save(obj_or_path):
    p = obj_or_path if isinstance(obj_or_path, str) else obj_or_path.get_path_name()
    EAL.save_asset(p, only_if_is_dirty=False)


def import_files(files, dest, options=None, factory=None):
    """Import files into `dest`; returns one list of imported object paths per file."""
    tasks = []
    for f in files:
        t = unreal.AssetImportTask()
        t.set_editor_property("filename", f)
        t.set_editor_property("destination_path", dest)
        t.set_editor_property("automated", True)
        t.set_editor_property("replace_existing", True)
        t.set_editor_property("save", True)
        if options is not None:
            t.set_editor_property("options", options)
        if factory is not None:
            t.set_editor_property("factory", factory)
        tasks.append(t)
    TOOLS.import_asset_tasks(tasks)
    return [[str(p) for p in t.get_editor_property("imported_object_paths")] for t in tasks]


def texture(file, dest, kind, flip_green=False, name=None):
    """Import one texture (skipped when the asset is newer than the file). kind: color | masks | normal | alpha."""
    stem = name or os.path.splitext(os.path.basename(file))[0]
    path = f"{dest}/{stem}"
    stamp = state().get("tex", {})
    key = f"{path}|{kind}|{flip_green}|wrap"
    mt = os.path.getmtime(file)
    if exists(path) and stamp.get(key) == mt:
        return load(path)
    if name and name != os.path.splitext(os.path.basename(file))[0]:
        raise RuntimeError("texture rename is not supported: " + file)
    import_files([file], dest)
    t = load(path)
    C = unreal.TextureCompressionSettings
    props = {"never_stream": True, "address_x": unreal.TextureAddress.TA_WRAP, "address_y": unreal.TextureAddress.TA_WRAP}
    if kind == "color":
        props.update(srgb=True, compression_settings=C.TC_DEFAULT)
    elif kind == "alpha":                                   # colour with a real alpha channel
        props.update(srgb=True, compression_settings=C.TC_BC7)
    elif kind == "masks":
        props.update(srgb=False, compression_settings=C.TC_MASKS)
    elif kind == "normal":
        props.update(srgb=False, compression_settings=C.TC_NORMALMAP, flip_green_channel=bool(flip_green))
    t.set_editor_properties(props)
    save(path)
    stamp[key] = mt
    state({"tex": stamp})
    return t


def create(name, folder, cls, factory):
    path = f"{folder}/{name}"
    if exists(path):
        return load(path), False
    return TOOLS.create_asset(name, folder, cls, factory), True
