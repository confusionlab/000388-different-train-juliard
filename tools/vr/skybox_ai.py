"""Generate the viewer's 360° backdrops with Blockade Labs Skybox AI (https://docs.blockadelabs.com/api/).

  python tools/vr/skybox_ai.py check                         # key + plan check, lists styles (no credits used)
  python tools/vr/skybox_ai.py generate [clip ...]           # generate, download, install, update manifest
        [--mode auto|image2pano|prompt] [--style ID] [--variant 1|2] [--seed N] [--dry-run]

Modes
  image2pano  Model 4 "Image2Pano": the clip's reference frame (tools/vr/env_refs/<clip>.jpg) is turned into
              a full panorama around it, so the backdrop continues the actual footage. 3 credits; needs a
              Standard or Business plan.
  prompt      text-only generation from tools/vr/env_prompts.json. Model 3 = 1 credit and 8K output (works
              on Essential); with --style pointing at a Model 4 style, 3 credits (Balance) or 6 (Detail).
  auto        image2pano, falling back to prompt (Model 3) if the plan has no Model 4 access (HTTP 403).

The API key is read, in order, from: the BLOCKADE_API_KEY environment variable; the same variable in the
Windows user environment (so `setx BLOCKADE_API_KEY ...` works without restarting anything); or the file
C:/Users/Kiha Ahn/code/dt-work/secrets/blockade_api_key.txt. The key is never printed or written anywhere else.

Outputs: .work/env_gen/<clip>_skybox.jpg (+ _depth.jpg, _skybox.json); public/vr/env/<clip>.jpg (via
make_env.py); public/vr/env/prompts.json (what was generated, from what); then make_manifest.py runs.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
GEN = ROOT / ".work" / "env_gen"
ENV_DIR = ROOT / "public" / "vr" / "env"
API = "https://backend.blockadelabs.com/api/v1"
KEY_FILE = Path("C:/Users/Kiha Ahn/code/dt-work/secrets/blockade_api_key.txt")
UA = "different-trains-vr/1.0"


# ----------------------------------------------------------------------------- key / http
def find_key():
    k = os.environ.get("BLOCKADE_API_KEY", "").strip()
    if k:
        return k, "environment"
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as h:
                k = str(winreg.QueryValueEx(h, "BLOCKADE_API_KEY")[0]).strip()
            if k:
                return k, "Windows user environment"
        except OSError:
            pass
    if KEY_FILE.exists():
        k = KEY_FILE.read_text(encoding="utf-8").strip()
        if k:
            return k, str(KEY_FILE)
    return None, None


class ApiError(RuntimeError):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body[:400]}")
        self.status = status


def session(key):
    s = requests.Session()
    s.headers.update({"x-api-key": key, "User-Agent": UA, "Accept": "application/json"})
    return s


def call(s, method, path, **kw):
    r = s.request(method, f"{API}{path}", timeout=120, **kw)
    if r.status_code >= 400:
        raise ApiError(r.status_code, r.text)
    return r.json()


# ----------------------------------------------------------------------------- styles
def styles(s):
    out = {}
    for mv in ("4", "3"):
        try:
            out[mv] = call(s, "GET", "/skybox/styles", params={"model_version": mv})
        except ApiError as e:
            out[mv] = {"error": str(e)}
    GEN.mkdir(parents=True, exist_ok=True)
    (GEN / "skybox_styles.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


PREFERRED = re.compile(r"photo|realis|cinema|film|vintage|interior|archival|documentary", re.I)


def pick_style(style_list):
    if not isinstance(style_list, list) or not style_list:
        return None
    good = [st for st in style_list if PREFERRED.search(st.get("name", ""))]
    pool = good or style_list
    return sorted(pool, key=lambda st: st.get("sort_order", 0))[0]


# ----------------------------------------------------------------------------- generation
def b64(path):
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def submit(s, payload, image_field=None, image_path=None):
    """POST /skybox. With an image: multipart upload first, then JSON base64 (raw, then data URI)."""
    if not image_field:
        return call(s, "POST", "/skybox", json=payload)
    errors = []
    try:
        with open(image_path, "rb") as f:
            data = {k: (str(v).lower() if isinstance(v, bool) else str(v)) for k, v in payload.items()}
            return call(s, "POST", "/skybox", data=data, files={image_field: (Path(image_path).name, f, "image/jpeg")})
    except ApiError as e:
        if e.status in (401, 403, 429):
            raise
        errors.append(f"multipart: {e}")
    for enc in (b64(image_path), "data:image/jpeg;base64," + b64(image_path)):
        try:
            return call(s, "POST", "/skybox", json={**payload, image_field: enc})
        except ApiError as e:
            if e.status in (401, 403, 429):
                raise
            errors.append(f"json: {e}")
    raise RuntimeError("image upload rejected in every encoding:\n  " + "\n  ".join(errors))


def wait(s, rid, timeout=1200):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        req = call(s, "GET", f"/imagine/requests/{rid}")["request"]
        st = req.get("status")
        if st != last:
            print(f"    status: {st}" + (f" (queue {req.get('queue_position')})" if st == "pending" else ""), flush=True)
            last = st
        if st == "complete":
            return req
        if st in ("abort", "error"):
            raise RuntimeError(f"generation {st}: {req.get('error_message')}")
        time.sleep(6)
    raise TimeoutError(f"request {rid} not complete after {timeout}s")


def download(url, dst):
    r = requests.get(url, timeout=300, headers={"User-Agent": UA})
    r.raise_for_status()
    Path(dst).write_bytes(r.content)
    return dst


def install(clip, raw):
    subprocess.run([sys.executable, str(HERE / "make_env.py"), "--in", str(raw), "--clip", clip,
                    "--width", "4096", "--no-fix"], check=True)


def record(clip, entry):
    ENV_DIR.mkdir(parents=True, exist_ok=True)
    p = ENV_DIR / "prompts.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    data[clip] = entry
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def generate(a):
    cfg = json.loads((HERE / "env_prompts.json").read_text(encoding="utf-8"))
    clips = a.clips or list(cfg["clips"])
    key, src = find_key()
    if not key and not a.dry_run:
        raise SystemExit("No API key: set BLOCKADE_API_KEY (see --help).")
    s = session(key or "DRY-RUN")
    st = {"4": [{"id": 0, "name": "<model 4 style>"}], "3": [{"id": 0, "name": "<model 3 style>"}]} if a.dry_run else styles(s)
    m4, m3 = pick_style(st.get("4")), pick_style(st.get("3"))
    GEN.mkdir(parents=True, exist_ok=True)
    for clip in clips:
        c = cfg["clips"][clip]
        ref = HERE / c["ref"]
        modes = {"auto": ["image2pano", "prompt"], "image2pano": ["image2pano"], "prompt": ["prompt"]}[a.mode]
        req = None
        for mode in modes:
            if mode == "image2pano":
                style = a.style or (m4 or {}).get("id")
                payload = {"skybox_style_id": style, "prompt": c["prompt"]}
                field, image = "image_to_pano_init_image", ref
            else:
                style = a.style or (m3 or {}).get("id")
                payload = {"skybox_style_id": style, "prompt": c["prompt"], "negative_text": cfg["negative"]}
                if a.variant:
                    payload["variant_id"] = a.variant
                field, image = None, None
            if a.seed:
                payload["seed"] = a.seed
            if style is None:
                print(f"  [{clip}] no style available for {mode}")
                continue
            print(f"[{clip}] {mode}  style {style}" + (f"  ref {ref.name}" if image else ""), flush=True)
            if a.dry_run:
                print("  payload:", json.dumps(payload)[:300], "+ image" if image else "")
                req = "dry"
                break
            try:
                job = submit(s, payload, field, image)
                print(f"  submitted id {job.get('id')}  {job.get('model')}  cost {job.get('credit_cost')} credits", flush=True)
                req = wait(s, job["id"])
                break
            except ApiError as e:
                if e.status == 403 and mode == "image2pano" and len(modes) > 1:
                    print("  Model 4 / Image2Pano not available on this plan (403); falling back to prompt mode")
                    continue
                raise
        if req in (None, "dry"):
            continue
        raw = download(req["file_url"], GEN / f"{clip}_skybox.jpg")
        if req.get("depth_map_url"):
            download(req["depth_map_url"], GEN / f"{clip}_skybox_depth.jpg")
        meta = {k: req.get(k) for k in ("id", "obfuscated_id", "skybox_style_id", "skybox_style_name", "model",
                                        "credit_cost", "seed", "prompt", "file_url", "depth_map_url")}
        meta.update(mode=mode, reference=c["ref"] if mode == "image2pano" else None, generated_with="Blockade Labs Skybox AI")
        (GEN / f"{clip}_skybox.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        install(clip, raw)
        record(clip, meta)
    if not a.dry_run:
        subprocess.run([sys.executable, str(HERE / "make_manifest.py"), str(ROOT / "public" / "vr" / "media")],
                       check=True, stdout=subprocess.DEVNULL)
        print("manifest updated")


def check(_a):
    key, src = find_key()
    if not key:
        print("No API key found. Set BLOCKADE_API_KEY (environment, `setx`, or the key file).")
        return 1
    print(f"API key found in: {src} (length {len(key)})")
    s = session(key)
    st = styles(s)
    for mv in ("4", "3"):
        lst = st[mv]
        if isinstance(lst, dict):
            print(f"Model {mv} styles: {lst['error']}")
            continue
        best = pick_style(lst)
        names = ", ".join(f"{x['id']}:{x['name']}" for x in sorted(lst, key=lambda x: x.get("sort_order", 0))[:12])
        print(f"Model {mv}: {len(lst)} styles; auto-pick -> {best['id']}:{best['name']}\n   {names}{' …' if len(lst) > 12 else ''}")
    print(f"full list saved to {GEN / 'skybox_styles.json'}")
    try:
        hist = call(s, "GET", "/imagine/myRequests", params={"limit": 1})
        print(f"account OK (history reachable, {hist.get('totalCount', '?')} past generations)")
    except ApiError as e:
        print(f"history check failed: {e}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    g = sub.add_parser("generate")
    g.add_argument("clips", nargs="*")
    g.add_argument("--mode", choices=["auto", "image2pano", "prompt"], default="auto")
    g.add_argument("--style", type=int)
    g.add_argument("--variant", type=int, choices=[1, 2])
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sys.exit(check(a) if a.cmd == "check" else generate(a) or 0)


if __name__ == "__main__":
    main()
