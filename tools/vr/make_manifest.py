"""Scan public/vr/media and write manifest.json for the viewer + comparison page.

  python make_manifest.py public/vr/media
Clip titles / order / recommended model come from clips.json next to this script.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
MODEL_LABELS = {
    "dav2_l": "Depth Anything V2 Large",
    "depthpro": "Apple Depth Pro",
    "vda_l": "Video Depth Anything Large",
    "da3": "Depth Anything 3",
    "depthcrafter": "DepthCrafter",
    "dvd": "DVD (video diffusion prior)",
    "stereopilot": "StereoPilot direct · 3D film",
    "stereopilot_wide": "StereoPilot direct · wide (2× baseline)",
    "stereopilot_par": "StereoPilot direct · parallel",
    "stereopilot_sr": "StereoPilot direct · 3D film · AI upscale",
}
MODEL_KIND = {
    "dav2_l": "per-frame", "depthpro": "per-frame (metric)", "vda_l": "video", "da3": "multi-view",
    "depthcrafter": "video diffusion", "dvd": "video diffusion",
    "stereopilot": "depth-free video DiT (right eye generated)",
    "stereopilot_wide": "depth-free video DiT, both eyes generated (mirror trick, 2× baseline)",
    "stereopilot_par": "depth-free video DiT (right eye generated)",
    "stereopilot_sr": "depth-free video DiT + SeedVR2-7B upscaled right eye",
}
ORDER = ["vda_l", "depthcrafter", "dvd", "da3", "dav2_l", "depthpro"]
# Depth-free models: they output a stereo pair (<model>_sbs.mp4), never a depth map, so no _rgbd.mp4.
# The viewer offers them in Stereo (and Flat) mode only.
SBS_ONLY = ["stereopilot_wide", "stereopilot", "stereopilot_sr", "stereopilot_par"]


def main():
    media = Path(sys.argv[1])
    cfg = json.loads((HERE / "clips.json").read_text())
    metrics = json.loads((media / "metrics.json").read_text()) if (media / "metrics.json").exists() else {}
    clips = []
    for c in cfg["clips"]:
        d = media / c["id"]
        if not d.exists():
            continue
        models = [m for m in ORDER if (d / f"{m}_rgbd.mp4").exists()]
        if not models:
            continue
        sbs = [m for m in models if (d / f"{m}_sbs.mp4").exists()]
        sbs_only = [m for m in SBS_ONLY if (d / f"{m}_sbs.mp4").exists()]
        sbsd = [m for m in list(dict.fromkeys(sbs + SBS_ONLY)) if (d / f"{m}_sbsd.mp4").exists()]
        sbsd_stats = {}
        for m in sbsd:
            jp = d / f"{m}_sbsd.json"
            if jp.exists():
                j = json.loads(jp.read_text(encoding="utf-8"))
                p2, p50, p98 = j["disp_px_p2_p50_p98"]
                sbsd_stats[m] = dict(p2=p2, p50=p50, p98=p98, w=j["eye"][0])
        models += sbs_only
        sbs += sbs_only
        rec = c.get("recommended") if c.get("recommended") in models else models[0]
        clips.append(dict(id=c["id"], title=c["title"], subtitle=c.get("subtitle", ""), models=models, sbs=sbs, sbsd=sbsd, sbsdStats=sbsd_stats, sbsOnly=sbs_only,
                          recommended=rec, depthRange=c.get("depthRange", [1.3, 7]), grid=(d / "compare_grid.mp4").exists(),
                          env=(f"/vr/env/{c['id']}.jpg" if (media.parent / "env" / f"{c['id']}.jpg").exists() else None),
                          metrics=metrics.get(c["id"], {})))
    used = sorted({m for c in clips for m in c["models"]}, key=(ORDER + SBS_ONLY).index)
    out = dict(clips=clips, models={m: dict(label=MODEL_LABELS[m], kind=MODEL_KIND[m]) for m in used})
    (media / "manifest.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2)[:1500])


if __name__ == "__main__":
    main()
