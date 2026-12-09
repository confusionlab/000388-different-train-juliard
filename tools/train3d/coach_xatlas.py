"""Lightmap UVs for one coach group with xatlas (run by build_coach.py in the work venv: pip install xatlas).

  python tools/train3d/coach_xatlas.py in.npz out.npy --res 4096 [--padding 3]
in.npz: positions (N, 3) float32, indices (M, 3) uint32.  out.npy: (M, 3, 2) float32 UVs per triangle corner.
"""
import sys
import time

import numpy as np
import xatlas

src, dst = sys.argv[1], sys.argv[2]
res = int(sys.argv[sys.argv.index("--res") + 1]) if "--res" in sys.argv else 4096
pad = int(sys.argv[sys.argv.index("--padding") + 1]) if "--padding" in sys.argv else 3
d = np.load(src)
t0 = time.time()
atlas = xatlas.Atlas()
atlas.add_mesh(np.ascontiguousarray(d["positions"], np.float32), np.ascontiguousarray(d["indices"], np.uint32))
co = xatlas.ChartOptions()
co.max_iterations = 2
co.normal_deviation_weight = 2.0
co.max_cost = 2.0
po = xatlas.PackOptions()
po.resolution = res
po.padding = pad
po.bilinear = True
po.rotate_charts = True
po.bruteForce = False
atlas.generate(chart_options=co, pack_options=po)
vmapping, indices, uvs = atlas[0]
assert len(indices) == len(d["indices"]), (len(indices), len(d["indices"]))
out = uvs[indices].astype(np.float32)
np.save(dst, out)
print(f"xatlas: {atlas.chart_count} charts, {atlas.atlas_count} atlas(es) {atlas.width}x{atlas.height}, "
      f"utilization {atlas.utilization}, {time.time() - t0:.0f}s", flush=True)
