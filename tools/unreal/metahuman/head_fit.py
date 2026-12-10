"""Prepare a scanned / generated head mesh as the target of MetaHuman's "From Custom Mesh" conform (ue_face_conform.py).

  python head_fit.py prep [--player cellist] [--mesh <work>/head/meshy_a/model.glb] [--tag a] [--crop neck|face]
Steps (Blender via bl_head.py, MediaPipe via mp_landmarks.py):
  1. front renders of the current MetaHuman head (<work>/body/<player>_mh_head.fbx) and of the target mesh, 468 landmarks each, lifted to 3D;
  2. similarity transform target -> MetaHuman head space from the landmarks (Umeyama; the scale makes the face the size of the MetaHuman's);
  3. the transformed target: vertices / triangles in Unreal axes (cm) cut below the neck (or to the face), and a textured perspective
     portrait with its camera for the engine's landmark tracker.
Out: <work>/head/<tag>_target.json {vertices, indices, camera {location, rotation, fov}, image, image_size}, <tag>_xform.json, QA images.
"""
import argparse, json, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "mh_config.json")))
ap = argparse.ArgumentParser()
ap.add_argument("cmd"); ap.add_argument("--player", default=CFG["player"]); ap.add_argument("--mesh"); ap.add_argument("--tag", default="a")
ap.add_argument("--crop", default="neck"); ap.add_argument("--zmin", default="0.45")
ap.add_argument("--drop-proud", type=float, default=0.0, help="mm: drop target vertices standing out more than this from the MetaHuman head above the nose tip (fringe, glasses frames fused into the mesh)")
ap.add_argument("--portrait-eyes", action="store_true", help="centre the portrait camera on the eyes (full-body source meshes, e.g. the players' character.glb)")
a = ap.parse_args()
W = CFG["work"]; H = f"{W}/head"
mesh = a.mesh or f"{H}/meshy_{a.tag}/model.glb"

def blender(*args):
    r = subprocess.run([CFG["blender"], "-b", "--factory-startup", "-P", f"{HERE}/bl_head.py", "--", *[str(x) for x in args]], capture_output=True, text=True)
    tail = [l for l in r.stdout.splitlines() if l.startswith(("rendered", "lifted", "dumped"))]
    if not tail:
        print(r.stdout[-3000:], r.stderr[-2000:]); raise SystemExit("blender step failed")
    print(" ", tail[-1][:160])

def mp(img, out):
    r = subprocess.run([CFG["python"], f"{HERE}/mp_landmarks.py", img, out], capture_output=True, text=True)
    print(" ", (r.stdout.strip().splitlines() or ["?"])[-1])
    if r.returncode:
        raise SystemExit("no face found in " + img)

def lm3d(mesh_file, prefix, extra=()):
    if os.environ.get("HEAD_FIT_REUSE") and os.path.exists(prefix + "_lm3d.json"):
        return json.load(open(prefix + "_lm3d.json"))
    blender("render", mesh_file, prefix + "_front.png", prefix + "_cam.json", "--clay", "--res", 1536, *extra)
    mp(prefix + "_front.png", prefix + "_lm2d.json")
    blender("lift", mesh_file, prefix + "_cam.json", prefix + "_lm2d.json", prefix + "_lm3d.json", *[e for e in extra if e not in ("--clay",)])
    d = json.load(open(prefix + "_lm3d.json"))
    return d

def umeyama(P, Q):
    pc, qc = P.mean(0), Q.mean(0)
    Hm = (P - pc).T @ (Q - qc) / len(P)
    U, S, Vt = np.linalg.svd(Hm)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    s = (S * [1, 1, d]).sum() / ((P - pc) ** 2).sum() * len(P)
    M = np.eye(4); M[:3, :3] = s * R; M[:3, 3] = qc - s * R @ pc
    return M, s

if a.cmd == "prep":
    mh_fbx = f"{W}/body/{a.player}_mh_head.fbx"
    print("MetaHuman head landmarks")
    mh = lm3d(mh_fbx, f"{H}/{a.player}_mh")
    print("target landmarks")
    tg = lm3d(mesh, f"{H}/{a.tag}_tgt", ("--zmin", a.zmin))
    ok = [i for i in range(468) if mh["pts"][i] is not None and tg["pts"][i] is not None]
    lm2 = json.load(open(f"{H}/{a.tag}_tgt_lm2d.json"))
    R = lm2["regions"]
    rigid = sorted(set(R["eyes"] + R["nose"] + R["brows"] + R["oval"]) & set(ok))      # not the mouth
    P = np.array([tg["pts"][i] for i in rigid]); Q = np.array([mh["pts"][i] for i in rigid])
    M, s = umeyama(P, Q)
    # the lifted oval landmarks sit on steep surfaces: refit on the inliers
    for _ in range(3):
        res = np.linalg.norm((P @ M[:3, :3].T + M[:3, 3]) - Q, axis=1)
        keep = res < np.percentile(res, 75)
        M, s = umeyama(P[keep], Q[keep])
    res = np.linalg.norm((P @ M[:3, :3].T + M[:3, 3]) - Q, axis=1)
    print(f"similarity: scale {s:.4f}, landmark residual median {np.median(res) * 1000:.1f} mm, p90 {np.percentile(res, 90) * 1000:.1f} mm ({len(rigid)} landmarks)")
    json.dump(M.tolist(), open(f"{H}/{a.tag}_xform.json", "w"))
    xf = ("--xform", f"{H}/{a.tag}_xform.json")
    # transformed target: geometry + portrait
    blender("dump", mesh, f"{H}/{a.tag}_tgt_mesh.json", *xf)
    g = json.load(open(f"{H}/{a.tag}_tgt_mesh.json"))
    V = np.array(g["v"]); T = np.array(g["t"])
    T3 = (P @ M[:3, :3].T + M[:3, 3])
    lmT = {i: np.array(tg["pts"][i]) @ M[:3, :3].T + M[:3, 3] for i in ok}
    chin = lmT[152] if 152 in lmT else None
    eye_mid = np.mean([lmT[i] for i in R["eyes"] if i in lmT], axis=0)
    if a.crop == "neck":
        zcut = (chin[2] if chin is not None else eye_mid[2] - 0.12) - 0.075          # keep the neck, drop collar and shoulders
        keepv = V[:, 2] > zcut
    else:                                                                          # face: in front of the ears, below the hairline
        oval = np.array([lmT[i] for i in lm2["oval"] if i in lmT])
        top = oval[:, 2].max() + 0.005; back = oval[:, 1].max() + 0.035
        keepv = (V[:, 2] < top) & (V[:, 2] > chin[2] - 0.04) & (V[:, 1] < back) & (np.abs(V[:, 0] - eye_mid[0]) < (oval[:, 0].max() - oval[:, 0].min()) / 2 + 0.02)
    if a.drop_proud > 0:                      # hair / glasses fused into the source mesh: not skin, do not conform to them
        from scipy.spatial import cKDTree
        blender("dump", mh_fbx, f"{H}/{a.player}_mh_mesh.json")
        gm = json.load(open(f"{H}/{a.player}_mh_mesh.json")); MV = np.array(gm["v"]); MT = np.array(gm["t"])
        fn = np.cross(MV[MT[:, 1]] - MV[MT[:, 0]], MV[MT[:, 2]] - MV[MT[:, 0]]); MN = np.zeros_like(MV)
        for k in range(3): np.add.at(MN, MT[:, k], fn)
        MN /= np.linalg.norm(MN, axis=1, keepdims=True) + 1e-12
        d, j = cKDTree(MV).query(V)
        sd = ((V - MV[j]) * MN[j]).sum(1)
        nose = lmT[1] if 1 in lmT else eye_mid - np.array([0, 0, 0.04])
        proud = (sd > a.drop_proud / 1000.0) & (V[:, 2] > nose[2])
        keepv &= ~proud
        print(f"dropped {int(proud.sum())} proud vertices (> {a.drop_proud} mm above the MetaHuman head, above the nose tip)")
    keept = keepv[T].all(1)
    remap = -np.ones(len(V), int); remap[keepv] = np.arange(keepv.sum())
    V2 = V[keepv]; T2 = remap[T[keept]]
    ue_v = np.stack([V2[:, 0], -V2[:, 1], V2[:, 2]], 1) * 100.0
    ue_t = T2          # Blender order after the y mirror = Unreal winding (reversing it tears the solve: normals would point inwards)
    # portrait: perspective camera 1 m in front of the eyes
    dist, fov, res = 1.0, 20.0, 2048
    ctr = ("--center", ",".join(str(float(c)) for c in eye_mid)) if a.portrait_eyes else ()
    blender("render", mesh, f"{H}/{a.tag}_portrait.png", f"{H}/{a.tag}_portrait_cam.json", *xf, "--persp", dist, fov, "--res", res, "--zmin", 0.0, *ctr)
    cam = json.load(open(f"{H}/{a.tag}_portrait_cam.json"))
    out = {"vertices": np.round(ue_v, 4).tolist(), "indices": ue_t.ravel().tolist(), "image": f"{H}/{a.tag}_portrait.png", "image_size": [res, res],
           "camera": {"location": [cam["loc"][0] * 100, -cam["loc"][1] * 100, cam["loc"][2] * 100], "rotation": {"pitch": 0.0, "yaw": -90.0, "roll": 0.0}, "fov": fov},
           "scale_applied": s, "crop": a.crop, "source": mesh, "eye_mid_ue": [eye_mid[0] * 100, -eye_mid[1] * 100, eye_mid[2] * 100]}
    json.dump(out, open(f"{H}/{a.tag}_target.json", "w"))
    print("target:", len(ue_v), "verts", len(ue_t), "tris ->", f"{H}/{a.tag}_target.json")
