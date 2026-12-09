"""Re-run GEM-X on an RGB MoCap GEM-X working clip and keep what the app does not save:
camera-space SOMA parameters, camera-space joint transforms, native77 2D keypoints, boxes and intrinsics.

  <app>\runtime_gemx\<gen>\Scripts\python.exe -I -X utf8 -B gemx_incam.py <app_root> <clip_30fps.mp4> <out.npz>

Uses the same pinned config/weights as mocap/gemx_pipeline.py (static camera, image batch 4, no smoothing).
"""
import os, sys, shutil
from pathlib import Path
from tempfile import TemporaryDirectory

app, clip, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
sys.path.insert(0, str(app))
from mocap.gemx_runtime import activate
cfg = activate()
cache = app / 'cache/gemx/warp'
cache.mkdir(parents=True, exist_ok=True)
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', WARP_CACHE_PATH=str(cache))
import numpy as np
import torch
from gem.inference.body_video import build_body_conditions, load_body_video_config
from gem.inference.motion import load_predictor, run_motion
from gem.inference.video import VideoFrames
from gem.motion.geometry import MotionGeometry

M = app / 'models/gemx'
config = load_body_video_config(cfg['engine'] / 'docs/configs/body_video_native77.yaml')
config['pose']['checkpoint'] = str(M / 'body_s240000.ckpt')
config['observations']['checkpoint'] = str(M / 'vitpose.pth')
config['detector']['checkpoint'] = str(M / 'yolox_humanart.onnx')
config['motion']['checkpoint'] = str(M / 'motion_native77_e774_s292175.ckpt')
config['motion']['stats'] = str(M / 'motion_stats_raw.npz')
config['camera']['mode'] = 'static'
for s in ('pose', 'observations'):
    config[s]['batch_size'] = 4
with VideoFrames(clip) as frames:
    sequence, tracks, _ = build_body_conditions(frames, config, device='cuda', progress=lambda m: print(m, flush=True))
predictor = load_predictor(config['motion']['checkpoint'], config['motion'], stats_path=config['motion']['stats'], device='cuda')
result = run_motion(predictor, sequence, device='cuda')
save = dict(kp2d=sequence['kp2d_native77'][0].cpu().numpy(), K=sequence['K_fullimg'][0, 0].cpu().numpy(),
            boxes_xyxy=np.asarray(tracks.boxes_xyxy), observed=np.asarray(tracks.observed_primary),
            n_other=np.array([len(b) for b in tracks.other_person_boxes]))
n = save['kp2d'].shape[0]
params = {}
for space in ('incam', 'global'):
    p = {k: v.detach().cpu() for k, v in result['pred_soma_params_' + space].items()}
    for k in ('identity_coeffs', 'scale_params'):
        if p[k].shape[:2] != (1, n):
            p[k] = p[k][:, None].expand(1, n, p[k].shape[-1])
    params[space] = {k: v[0].contiguous() for k, v in p.items()}
    for k, v in params[space].items():
        save[f'{space}_{k}'] = v.numpy()
del predictor
torch.cuda.empty_cache()
with TemporaryDirectory(prefix='soma-', dir=cache) as d:
    for name in ('SOMA_neutral.npz', 'SOMA_template_rig.usda', 'SOMA_procedural_transforms.json', 'correctives_model.pt'):
        try:
            os.link(M / name, Path(d) / name)
        except OSError:
            shutil.copyfile(M / name, Path(d) / name)
    engine = MotionGeometry(str(d), device='cuda', chunk_size=16)
    for space in ('incam', 'global'):
        T = []
        for a in range(0, n, 16):
            args = {k: v[a:a + 16].to('cuda', torch.float32) for k, v in params[space].items()}
            with torch.inference_mode():
                r = engine.body_model(**args, pose2rot=True, apply_correctives=True, repose_to_bind_pose=True)
            T.append(r['transforms'][:, 1:].cpu().numpy())
        save[f'{space}_joints'] = np.concatenate(T).astype(np.float32)
    save['names'] = np.array(engine.body_model.runtime.public_joint_names[1:])
    del engine
np.savez_compressed(out, **save)
print('saved', out, n, 'frames')
