"""Read the runtime-hook records (ue_rt_hook.py): load(prefix) -> header dict, meta (N,12), comp dict of arrays."""
import json
import numpy as np


def load(prefix):
    h = json.load(open(prefix + ".json"))
    nb, nf, ng = len(h["body_bones"]), len(h["face_bones"]), len(h["gcs"])
    gr = h.get("gc_rec", 1)
    bn_ = h.get("bone_n", 7)
    rl = 12 + 20 + 10 * ng + gr * ng + bn_ * (nb + nf)
    a = np.fromfile(prefix + ".bin", dtype=np.float64)
    n = len(a) // rl
    a = a[: n * rl].reshape(n, rl)
    o = 0
    def take(k):
        nonlocal o
        r = a[:, o:o + k]; o += k; return r
    d = {"meta": take(12), "body_w": take(10), "face_w": take(10)}
    d["gc_w"] = take(10 * ng).reshape(n, ng, 10)
    d["gc_t"] = take(gr * ng).reshape(n, ng, gr)
    d["body"] = take(bn_ * nb).reshape(n, nb, bn_)
    d["face"] = take(bn_ * nf).reshape(n, nf, bn_)
    return h, d


if __name__ == "__main__":
    import sys
    h, d = load(sys.argv[1])
    print({k: (v if not isinstance(v, (list, dict)) else len(v)) for k, v in h.items()})
    for k, c in h["components"].items():
        print(k, {kk: vv for kk, vv in c.items() if kk not in ("rel",)})
    np.set_printoptions(suppress=True, linewidth=200, precision=3)
    print("meta", h["meta"])
    for i in range(len(d["meta"])):
        print(d["meta"][i], "gc_t", d["gc_t"][i])
