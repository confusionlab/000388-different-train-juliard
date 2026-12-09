"""Generate the coach's source material photographs and exterior imagery with FLUX 3 Image Klein (text to image).

Raw images go to <work>/coach/tex_raw; tools/train3d/make_coach_textures.py turns them into seamless PBR sets.

  <work>/envs/flux3/Scripts/python.exe tools/train3d/gen_coach_textures.py [name ...] [--seed 3] [--steps 16]
"""
import argparse
import time
from pathlib import Path

import torch
from filelock import FileLock

WEIGHTS = "C:/Users/Kiha Ahn/code/dt-work/models/flux3-klein"
GPU_LOCK = "C:/Users/Kiha Ahn/code/dt-work/gpu.lock"
RAW = Path("C:/Users/Kiha Ahn/code/dt-work/coach/tex_raw")

FLAT = (" Photographed perfectly flat and square-on, filling the entire frame edge to edge with the same material at the "
        "same scale everywhere, under even, shadowless, diffuse studio light. Sharp focus across the whole frame, high "
        "resolution texture scan, no vignette, no perspective, no objects, no border, no text.")

# name: (prompt, width, height)
JOBS = {
    "mohair": ("A texture scan of worn olive-khaki mohair plush upholstery from a 1940s railway carriage seat, about 40 cm "
               "across. Short dense velvet pile, dull greenish khaki-brown, faded and slightly threadbare in soft irregular "
               "patches, with faint darker soiling and brushed pile-direction marks." + FLAT, 2048, 2048),
    "paint_greige": ("A texture scan of old warm-grey greige enamel paint on a steel panel from a 1940s railway carriage, about "
                     "60 cm across. Thick slightly glossy brushed-on paint with small chips showing dark steel and red-brown "
                     "primer, fine scratches, scuffs, and light grime." + FLAT, 2048, 2048),
    "paint_cream": ("A texture scan of old cream off-white enamel paint on a steel wall panel from a 1940s railway carriage, about "
                    "1 metre across. Slightly yellowed, with faint vertical grime streaks, hairline scratches, a few tiny chips "
                    "and subtle uneven sheen. Mostly clean and uniform." + FLAT, 2048, 2048),
    "paint_olive": ("A texture scan of old dark olive-brown enamel paint on a steel wall panel from a 1940s railway carriage, "
                    "about 1 metre across. Scuffed and dusty, with pale scratches, kick marks, small chips showing grey primer, "
                    "and dull worn patches." + FLAT, 2048, 2048),
    "floor_wood": ("A texture scan of the worn floor of a 1940s railway carriage: very dark brown stained hardwood, wood grain "
                   "running horizontally, the varnish worn away in dull grey-brown scuffed patches, ground-in dirt, scratches and "
                   "small pale scrapes. One continuous wood surface with no gaps between boards." + FLAT, 2048, 2048),
    "aluminium": ("A texture scan of an old cast aluminium window frame surface from a 1940s railway carriage, about 30 cm "
                  "across. Dull silver-grey satin metal with fine brushing, light oxidation spots, smudges and small scratches."
                  + FLAT, 1024, 1024),
    "grunge": ("A black and white texture scan of dirt and water stains on a white surface: soft irregular grey blotches, drip "
               "streaks, speckles of dust and fine scratches, medium contrast." + FLAT, 2048, 2048),
    "glass_dust": ("A dirty train window pane photographed against a pure black background: a thin uneven film of pale dust, "
                   "dried rain streaks and water spots, a few smudges and fine wiping scratches, denser dirt toward the corners "
                   "and edges. Only the dust and marks are visible, everything else is black." + FLAT, 2048, 2048),
    "ext_far_a": ("A very wide panoramic photograph taken square-on from the window of a moving train in the 1940s, faded colour "
                  "film. The upper two thirds are a bright overcast sky, almost white, with soft pale blue-grey cloud bands. A "
                  "perfectly level horizon. Below it, far away, flat open farmland, pale fields, a distant line of low wooded "
                  "hills and a few tiny far-off farm buildings in bluish haze. Nothing in the foreground, no trees close to the "
                  "camera, no train, no people, no text.", 2560, 832),
    "ext_far_b": ("A very wide panoramic photograph taken square-on from the window of a moving train in the 1940s, faded colour "
                  "film. The upper two thirds are a bright overcast sky, almost white, with soft pale blue-grey cloud bands. A "
                  "perfectly level horizon. Below it, far away, a wide calm river and flat meadows, a distant small town with a "
                  "church spire and low hills in bluish haze. Nothing in the foreground, no trees close to the camera, no train, "
                  "no people, no text.", 2560, 832),
    "ext_mid_a": ("A long horizontal row of deciduous trees, hedgerows and bushes of different heights seen square-on from the "
                  "side, with a strip of pale dry grass along the bottom edge, isolated on a pure flat white background. Muted "
                  "olive and grey-green foliage, soft overcast light, faded 1940s colour film. The white background fills "
                  "everything above and between the trees. No sky, no clouds, no text.", 2560, 832),
    "ext_mid_b": ("A long horizontal row seen square-on from the side: scattered trees, a small wooden farm shed, a wooden fence, "
                  "bushes and tall grass, with a strip of pale dry grass along the bottom edge, isolated on a pure flat white "
                  "background. Muted olive, brown and grey-green colours, soft overcast light, faded 1940s colour film. The white "
                  "background fills everything above and between the objects. No sky, no clouds, no text.", 2560, 832),
    "ext_near": ("A long horizontal row seen square-on from the side: wooden telegraph poles with crossarms and sagging wires, "
                 "spaced far apart, with scrubby trackside bushes, tall weeds and a low embankment of grass and gravel along the "
                 "bottom, isolated on a pure flat white background. Dark muted brown and olive colours, soft overcast light. The "
                 "white background fills everything above and between the poles. No sky, no clouds, no text.", 2560, 832),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--steps", type=int, default=16)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    names = a.names or list(JOBS)
    RAW.mkdir(parents=True, exist_ok=True)
    names = [n for n in names if a.force or not (RAW / f"{n}{'' if a.seed == 3 else f'_s{a.seed}'}.png").exists()]
    if not names:
        return
    import subprocess
    while True:   # the GPU is shared: wait until the model (~28 GB) fits
        used = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True).stdout.split()[0])
        if used < 21000:
            break
        print(f"waiting for the GPU ({used} MiB in use)", flush=True)
        time.sleep(30)
    from diffusers import ModularPipeline
    with FileLock(GPU_LOCK):
        t0 = time.time()
        blocks = ModularPipeline.from_pretrained(WEIGHTS).blocks
        blocks.sub_blocks.pop("prompt_upsampler")
        pipe = blocks.init_pipeline(WEIGHTS)
        pipe.load_components(dtype={"vae": torch.float32, "default": torch.bfloat16})
        pipe.to("cuda")
        # The GPU is shared, so keep only the module that is working on it: the text encoder leaves when the
        # transformer starts, and the transformer leaves while the VAE decodes.
        te, tr, vae = pipe.text_encoder, pipe.transformer, pipe.vae
        def te_out(module, args):
            if next(te.parameters()).device.type == "cuda":
                te.to("cpu"); torch.cuda.empty_cache()
        def tr_out(module, args):
            if next(tr.parameters()).device.type == "cuda":
                tr.to("cpu"); torch.cuda.empty_cache()
        tr.register_forward_pre_hook(te_out)
        vae.decoder.register_forward_pre_hook(tr_out)
        print(f"loaded in {time.time() - t0:.0f}s", flush=True)
        for n in names:
            prompt, w, h = JOBS[n]
            t1 = time.time()
            te.to("cuda"); tr.to("cuda")
            img = pipe(prompt=prompt, height=h, width=w, num_inference_steps=a.steps,
                       generator=torch.Generator().manual_seed(a.seed), output="images")[0]
            suffix = "" if a.seed == 3 else f"_s{a.seed}"
            img.save(RAW / f"{n}{suffix}.png")
            print(f"[{n}] {img.size} in {time.time() - t1:.0f}s", flush=True)


if __name__ == "__main__":
    main()
