# Performance capture of the quartet, the whole chain from the camera original to the web assets.
#   python tools/train3d/perf_run.py --source T:/dt-work/gs/287_0880.MXF --start 94.0 --end 108.7
#          [--work T:/dt-work/quartet3d/perf] [--mocap-out T:/dt-work/mocap/out_perf] [--stages cut,labels,...] [--humanise 1.0]
# Stages (default: all, in this order; any subset can be rerun, each reads the previous ones' files):
#   cut      <work>/seg/perf_1080.mp4 (16:9 crop, Lanczos 1080p, the two camera mic channels), perf_4k.mp4, audio.wav
#   labels   SAM 2.1 masks of the four players and their instruments (composite_masks.py), in chunks of --sam-chunk
#            frames; a later chunk is prompted from the previous chunk's last masks          -> <work>/labels.mp4
#   tracks   CoTracker3 point tracks (perf_tracks.py)                                        -> <work>/tracks/points.npz
#   bow2d    bow lines and tips (perf_bow2d.py)                                              -> <work>/bow2d/
#   gemx     GEM-X body capture per player (mocap/run_quartet.ps1), in chunks of --gemx-chunk frames (GEM-X takes
#            at most 1800) with --gemx-overlap frames of overlap, stitched in the first chunk's world -> <mocap-out>
#   dump     rest data of the rigs and instruments (quartet3d_dump.py, Blender)               -> <rigdata>
#   solve    perf_solve.py (capture + humanising pass)                                        -> <work>/solve, solve_raw
#   verify   perf_verify.py overlay / timing / checks                                         -> <work>/verify
#   build    quartet3d_build.py prep + export (Blender)                                       -> <work>/glb
#   pack     quartet3d_pack.py (KTX2 textures, quartet.json, audio.m4a)                       -> public/train/quartet3d
#   stills   ten sampled frames, footage above the render from the footage camera             -> <work>/verify/sbs_still_*.jpg
#   (render: optional full side-by-side videos, not in the default list)                     -> <work>/verify/sbs_*.mp4
# The click prompts (tools/train3d/people_clicks.json) and the tracked points / regions (perf_config.json) are for
# frame 0 of a segment that starts at 94.0 s of take 287_0880 (the players do not move their chairs; a segment that
# starts later in the same take works with the same file as long as everybody is in playing position at its frame 100,
# where the track points are placed; otherwise re-place them with perf_tracks.py --preview).
import sys, os, json, subprocess, shutil
import numpy as np

def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
SRC = arg('--source', 'T:/dt-work/gs/287_0880.MXF')
START = float(arg('--start', '94.0')); END = float(arg('--end', '108.7'))
WORK = arg('--work', 'T:/dt-work/quartet3d/perf')
MOCAP_OUT = arg('--mocap-out', 'T:/dt-work/mocap/out_perf')
RIGDATA = arg('--rigdata', 'T:/dt-work/quartet3d/data')
MOCAP_ROOT = arg('--mocap-root', 'T:/dt-work/mocap')
PY = arg('--python', sys.executable)
BLENDER = arg('--blender', 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe')
CLICKS = arg('--clicks', os.path.join(HERE, 'people_clicks.json'))
CLICK_REF = arg('--click-ref', 'T:/dt-work/gs/seg/eye_L.mp4')      # the video the clicks were made on ('' = the segment itself)
SAM_CHUNK = int(arg('--sam-chunk', '600')); GEMX_CHUNK = int(arg('--gemx-chunk', '1700')); GEMX_OVER = int(arg('--gemx-overlap', '100'))
HUMANISE = arg('--humanise', '1.0')
ALL = ['cut', 'labels', 'tracks', 'bow2d', 'gemx', 'dump', 'solve', 'verify', 'build', 'pack', 'stills']
STAGES = arg('--stages', ','.join(ALL)).split(',')
PEOPLE = ['cellist', 'violin_left', 'viola_right', 'violin_right']
FPS = 30000 / 1001
os.makedirs(f'{WORK}/seg', exist_ok=True)


def run(cmd, **kw):
    print('>', ' '.join(str(c) for c in cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)

def log(msg):
    with open(os.path.join(os.path.dirname(WORK.rstrip('/')), 'PROGRESS.md') if os.path.basename(WORK.rstrip('/')) == 'perf' else f'{WORK}/PROGRESS.md', 'a') as f:
        f.write(f'- perf_run: {msg}\n')

def nframes(path):
    import cv2
    c = cv2.VideoCapture(path); n = int(c.get(cv2.CAP_PROP_FRAME_COUNT)); c.release(); return n

def cut_frames(src, dst, a, b, lossless_gray=False):
    """Frames [a, b) of src as a new clip (re-encoded, frame accurate)."""
    vf = f"select='between(n,{a},{b - 1})',setpts=N/FRAME_RATE/TB"
    enc = ['-c:v', 'libx264', '-qp', '0', '-preset', 'veryfast', '-pix_fmt', 'gray'] if lossless_gray else ['-c:v', 'libx264', '-crf', '12', '-preset', 'fast', '-pix_fmt', 'yuv420p']
    run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vf', vf, '-an', *enc, dst])


def stage_cut():
    T = END - START
    sj = f'{WORK}/seg/segment.json'
    if os.path.exists(sj) and '--force' not in sys.argv:
        j = json.load(open(sj))
        if abs(j['start_s'] - START) < 1e-6 and abs(j['end_s'] - END) < 1e-6 and os.path.exists(f'{WORK}/seg/perf_4k.mp4'):
            print('cut: already done'); return
    run(['ffmpeg', '-v', 'error', '-y', '-ss', str(START), '-t', str(T), '-i', SRC, '-filter_complex',
         '[0:v:0]crop=3840:2160:128:0,scale=1920:1080:flags=lanczos[v];[0:1][0:2]amerge=inputs=2,loudnorm=I=-16:TP=-1.5[a]',
         '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-crf', '12', '-preset', 'medium', '-pix_fmt', 'yuv420p',
         '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', f'{WORK}/seg/perf_1080.mp4'])
    run(['ffmpeg', '-v', 'error', '-y', '-ss', str(START), '-t', str(T), '-i', SRC, '-filter_complex', '[0:v:0]crop=3840:2160:128:0[v]',
         '-map', '[v]', '-an', '-c:v', 'libx264', '-crf', '13', '-preset', 'fast', '-g', '15', '-pix_fmt', 'yuv420p', f'{WORK}/seg/perf_4k.mp4'])
    run(['ffmpeg', '-v', 'error', '-y', '-i', f'{WORK}/seg/perf_1080.mp4', '-vn', '-ac', '1', '-ar', '22050', f'{WORK}/seg/audio.wav'])
    for f in ('bg4k.npy',):
        if os.path.exists(f'{WORK}/{f}'): os.remove(f'{WORK}/{f}')
    json.dump({'source': SRC, 'start_s': START, 'end_s': END, 'frames': nframes(f'{WORK}/seg/perf_1080.mp4')}, open(f'{WORK}/seg/segment.json', 'w'))


def clicks_from_labels(label_frame, out_json):
    """Prompts for the next chunk: a few points deep inside each object's mask in the given label frame."""
    import cv2
    base = json.load(open(CLICKS)); people = []
    for k, pp in enumerate(base['people'], 1):
        m = (np.abs(label_frame.astype(int) - 25 * k) < 10).astype(np.uint8)
        pos = []
        if m.sum() > 50:
            d = cv2.distanceTransform(m, cv2.DIST_L2, 5)
            for _ in range(5):
                y, x = np.unravel_index(np.argmax(d), d.shape)
                if d[y, x] < 3: break
                pos.append([int(x), int(y)]); cv2.circle(d, (int(x), int(y)), int(max(25, d[y, x] * 1.5)), 0, -1)
        people.append({**pp, 'pos': pos or pp['pos'], 'neg': []})
    json.dump({**base, 'people': people}, open(out_json, 'w'))


def stage_labels():
    import cv2
    src = f'{WORK}/seg/perf_1080.mp4'; n = nframes(src); tmp = f'{WORK}/labels_tmp'; os.makedirs(tmp, exist_ok=True)
    cm = os.path.join(HERE, 'composite_masks.py')
    if os.path.exists(f'{WORK}/labels.mp4') and nframes(f'{WORK}/labels.mp4') == n and '--force' not in sys.argv:
        print('labels: already done'); return
    if n <= SAM_CHUNK:
        ref = ['--ref', CLICK_REF] if CLICK_REF else []
        run([PY, cm, src, CLICKS, f'{WORK}/labels.mp4', *ref, '--preview', f'{WORK}/labels_preview.jpg']); return
    parts = []; a = 0; k = 0; clicks = CLICKS
    while a < n - 1:
        b = min(n, a + SAM_CHUNK)
        clip = f'{tmp}/src_{k:03d}.mp4'; lab = f'{tmp}/lab_{k:03d}.mp4'
        ref = ['--ref', CLICK_REF] if (k == 0 and CLICK_REF) else []
        if not (os.path.exists(lab + '.done') and nframes(lab) == b - a):          # resumable per chunk
            cut_frames(src, clip, a, b)
            run([PY, cm, clip, clicks, lab, *ref])
            open(lab + '.done', 'w').write('ok')
        parts.append((lab, 0 if k == 0 else 1))               # later chunks start on the previous chunk's last frame
        c = cv2.VideoCapture(lab); last = None
        while True:
            ok, f = c.read()
            if not ok: break
            last = f[..., 0]
        clicks = f'{tmp}/clicks_{k + 1:03d}.json'; clicks_from_labels(last, clicks)
        a = b - 1; k += 1
    # join (dropping each later chunk's first frame)
    c0 = cv2.VideoCapture(parts[0][0]); w, h = int(c0.get(3)), int(c0.get(4)); c0.release()
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{w}x{h}', '-r', f'{FPS:.6f}', '-i', '-',
                            '-c:v', 'libx264', '-qp', '0', '-preset', 'veryfast', '-pix_fmt', 'gray', f'{WORK}/labels.mp4'], stdin=subprocess.PIPE)
    for lab, skip in parts:
        c = cv2.VideoCapture(lab); i = 0
        while True:
            ok, f = c.read()
            if not ok: break
            if i >= skip: enc.stdin.write(f[..., 0].tobytes())
            i += 1
    enc.stdin.close(); enc.wait()
    assert nframes(f'{WORK}/labels.mp4') == n, 'label frames do not match the segment'


def stitch_gemx(chunks, n):
    """chunks: [(start_frame, out_dir)]. All chunks are brought into the first chunk's world through the (static)
    camera, and cross-faded over the overlaps. Writes MOCAP_OUT/<p>/<p>_soma.npz and camera.json."""
    from scipy.spatial.transform import Rotation as Rot, Slerp
    os.makedirs(MOCAP_OUT, exist_ok=True)
    cams = [json.load(open(f'{d}/camera.json')) for _, d in chunks]
    shutil.copyfile(f'{chunks[0][1]}/camera.json', f'{MOCAP_OUT}/camera.json')
    if os.path.exists(f'{chunks[0][1]}/placement.json'): shutil.copyfile(f'{chunks[0][1]}/placement.json', f'{MOCAP_OUT}/placement.json')
    R0 = np.array(cams[0]['R_cam_to_world']); p0 = np.array(cams[0]['position'])
    for p in PEOPLE:
        parts = [np.load(f'{d}/{p}/{p}_soma.npz', allow_pickle=True) for _, d in chunks]
        J = parts[0]['joints_world'].shape[1]
        G = np.zeros((n, J, 4, 4), np.float32); K2 = np.zeros((n,) + parts[0]['keypoints2d'].shape[1:], np.float32); W = np.zeros(n)
        Gq = None
        for (a, _), d, cam in zip(chunks, parts, cams):
            A = np.eye(4); Rk = np.array(cam['R_cam_to_world']); pk = np.array(cam['position'])
            A[:3, :3] = R0 @ Rk.T; A[:3, 3] = p0 - R0 @ Rk.T @ pk                   # chunk world -> first chunk's world
            g = np.einsum('ij,ntjk->ntik', A, d['joints_world'].astype(np.float64))
            m = len(g); w = np.ones(m)
            if a > 0: w[:GEMX_OVER] = np.linspace(0, 1, GEMX_OVER + 2)[1:-1]
            b = min(n, a + m); g = g[:b - a]; w = w[:b - a]
            for t in range(b - a):
                if W[a + t] == 0: G[a + t] = g[t]
                else:
                    x = w[t]                                                         # ease from the earlier chunk into this one
                    G[a + t, :, :3, 3] = (1 - x) * G[a + t, :, :3, 3] + x * g[t, :, :3, 3]
                    qa = Rot.from_matrix(G[a + t, :, :3, :3].astype(np.float64)).as_quat(); qb = Rot.from_matrix(g[t, :, :3, :3]).as_quat()
                    qb[np.sum(qa * qb, 1) < 0] *= -1
                    q = (1 - x) * qa + x * qb; q /= np.linalg.norm(q, axis=1, keepdims=True)
                    G[a + t, :, :3, :3] = Rot.from_quat(q).as_matrix()
                W[a + t] = 1
            K2[a:b] = d['keypoints2d'][:b - a]
        os.makedirs(f'{MOCAP_OUT}/{p}', exist_ok=True)
        np.savez_compressed(f'{MOCAP_OUT}/{p}/{p}_soma.npz', joints_world=G, keypoints2d=K2, joint_names=parts[0]['joint_names'],
                            joint_parents=parts[0]['joint_parents'], rest_joint_to_world=parts[0]['rest_joint_to_world'],
                            K=parts[0]['K'], image_size=parts[0]['image_size'], fps=parts[0]['fps'],
                            stitched_from=np.array([a for a, _ in chunks]))
        print('stitched', p, G.shape)


def stage_gemx():
    src = f'{WORK}/seg/perf_1080.mp4'; n = nframes(src)
    ps1 = os.path.join(MOCAP_ROOT, 'scripts', 'run_quartet.ps1')
    if not os.path.exists(ps1): ps1 = os.path.join(HERE, 'mocap', 'run_quartet.ps1')
    tag0 = os.path.basename(WORK.rstrip('/'))
    if n <= 1800:
        run(['powershell', '-ExecutionPolicy', 'Bypass', '-File', ps1, '-Source', src.replace('/', '\\'), '-Tag', tag0, '-Out', MOCAP_OUT.replace('/', '\\'),
             '-Labels', f'{WORK}/labels.mp4'.replace('/', '\\')]); return
    tmp = f'{WORK}/gemx_tmp'; os.makedirs(tmp, exist_ok=True); chunks = []; a = 0; k = 0
    while True:
        b = min(n, a + GEMX_CHUNK)
        clip = f'{tmp}/src_{k:03d}.mp4'; lab = f'{tmp}/lab_{k:03d}.mp4'; out = f'{tmp}/out_{k:03d}'
        if not os.path.exists(f'{out}/violin_right/violin_right_soma.npz'):           # resumable
            cut_frames(src, clip, a, b); cut_frames(f'{WORK}/labels.mp4', lab, a, b, lossless_gray=True)
            run(['powershell', '-ExecutionPolicy', 'Bypass', '-File', ps1, '-Source', clip.replace('/', '\\'), '-Tag', f'{tag0}_{k:03d}',
                 '-Out', out.replace('/', '\\'), '-Labels', lab.replace('/', '\\')])
        chunks.append((a, out)); log(f'gemx chunk {k} frames {a}-{b} done')
        if b >= n: break
        a = b - GEMX_OVER; k += 1
    stitch_gemx(chunks, n)


def blender(script, *a):
    run([BLENDER, '--background', '--factory-startup', '--python', os.path.join(HERE, script), '--', *a])


def stage_render():
    """Side by side with the footage from the footage camera: the delivered (humanised) solve at every frame, the plain
    solve at every --raw-step frame. Resumable (rendered frames are kept; delete verify/seq_* after a new solve)."""
    n = nframes(f'{WORK}/seg/perf_1080.mp4'); raw_step = int(arg('--raw-step', '2'))
    for sub, step in (('solve', 1), ('solve_raw', raw_step)):
        blender('quartet3d_build.py', 'scene', '--work', WORK, '--mocap', MOCAP_OUT, '--sub', sub, '--range', f'0,{n},{step}', '--res', '960x540')
        lst = f'{WORK}/verify/seq_{sub}/list.txt'
        with open(lst, 'w') as f:
            for t in range(0, n, step): f.write(f"file '{t:05d}.jpg'\nduration {step * 1001 / 30000:.6f}\n")
        run(['ffmpeg', '-v', 'error', '-y', '-i', f'{WORK}/seg/perf_1080.mp4', '-f', 'concat', '-safe', '0', '-i', lst,
             '-filter_complex', f'[0:v]scale=960:540,fps=30000/{1001 * step}[a];[1:v]fps=30000/{1001 * step}[b];[a][b]hstack=inputs=2[v]', '-map', '[v]', '-map', '0:a',
             '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', f'{WORK}/verify/sbs_{sub}.mp4'])
    # per-player crops of the bow arms (footage left, render right)
    crops = {'cellist': (60, 170, 420, 410), 'violin_left': (300, 30, 520, 270), 'viola_right': (590, 0, 850, 380), 'violin_right': (520, 0, 780, 340)}
    for p, (x0, y0, x1, y1) in crops.items():
        w, h = x1 - x0, y1 - y0
        run(['ffmpeg', '-v', 'error', '-y', '-i', f'{WORK}/verify/sbs_solve.mp4', '-filter_complex',
             f'[0:v]crop={w}:{h}:{x0}:{y0},scale={w * 2}:{h * 2}[a];[0:v]crop={w}:{h}:{960 + x0}:{y0},scale={w * 2}:{h * 2}[b];[a][b]hstack=inputs=2[v]',
             '-map', '[v]', '-an', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', f'{WORK}/verify/bowarm_{p}.mp4'])


def stage_stills():
    """Ten sampled frames spread over the segment: footage above, the delivered solve rendered from the footage camera below."""
    import cv2
    n = json.load(open(f'{WORK}/solve/quartet.json'))['frames']
    fr = [int(v) for v in np.linspace(n * 0.03, n * 0.97, 10)]
    blender('quartet3d_build.py', 'scene', '--work', WORK, '--mocap', MOCAP_OUT, '--sub', 'solve', '--frames', ','.join(map(str, fr)), '--res', '1920x1080')
    cap = cv2.VideoCapture(f'{WORK}/seg/perf_1080.mp4')
    for t in fr:
        cap.set(cv2.CAP_PROP_POS_FRAMES, t); f = cap.read()[1]; r = cv2.imread(f'{WORK}/verify/render_solve_{t:04d}.png')
        cv2.putText(f, f'frame {t}  {START + t * 1001 / 30000:.2f} s', (30, 60), 0, 1.4, (255, 255, 255), 3)
        cv2.imwrite(f'{WORK}/verify/sbs_still_{t:04d}.jpg', np.vstack([f, r]), [cv2.IMWRITE_JPEG_QUALITY, 88])


common = ['--work', WORK]
LATE = ['solve', 'verify', 'build', 'pack']                  # stages with a done-marker; redoing one invalidates the later ones
for st in STAGES:
    print(f'==== {st}', flush=True)
    if st in LATE:
        mark = f'{WORK}/.done_{st}'
        if os.path.exists(mark) and '--force' not in sys.argv:
            print(f'{st}: already done (delete {mark} or pass --force to redo)'); continue
        for later in LATE[LATE.index(st):]:
            if os.path.exists(f'{WORK}/.done_{later}'): os.remove(f'{WORK}/.done_{later}')
    if st == 'cut': stage_cut()
    elif st == 'labels': stage_labels()
    elif st == 'tracks':
        done = os.path.exists(f'{WORK}/tracks/points.npz') and len(np.load(f'{WORK}/tracks/points.npz')['cello_scroll']) == nframes(f'{WORK}/seg/perf_1080.mp4')
        if done and '--force' not in sys.argv: print('tracks: already done')
        else: run([PY, os.path.join(HERE, 'perf_tracks.py'), *common])
    elif st == 'bow2d':
        import time
        n = nframes(f'{WORK}/seg/perf_1080.mp4')
        while not (os.path.exists(f'{WORK}/labels.mp4') and nframes(f'{WORK}/labels.mp4') == n):     # labels may still be running in another process
            time.sleep(20)
        # perf_bow2d.py keeps its thin maps and line candidates; --force redoes them
        run([PY, os.path.join(HERE, 'perf_bow2d.py'), *common, '--stage', 'all', '--video'] + (['--recand', '--rethin'] if '--force' in sys.argv else []))
    elif st == 'gemx': stage_gemx()
    elif st == 'dump': blender('quartet3d_dump.py', '--out', RIGDATA)
    elif st == 'solve':
        run([PY, os.path.join(HERE, 'perf_solve.py'), *common, '--rigdata', RIGDATA, '--mocap', MOCAP_OUT, '--humanise', HUMANISE]
            + (['--frames', arg('--frames')] if arg('--frames') else []))      # --frames N: only the first N frames of the cut
        for sub in ('solve', 'solve_raw'): shutil.rmtree(f'{WORK}/verify/seq_{sub}', ignore_errors=True)      # rendered frames are of the old solve
    elif st == 'verify':
        for mode in ('overlay', 'timing', 'checks'):
            run([PY, os.path.join(HERE, 'perf_verify.py'), mode, *common, '--rigdata', RIGDATA, '--mocap', MOCAP_OUT])
    elif st == 'build':
        blender('quartet3d_build.py', 'prep', '--work', WORK, '--mocap', MOCAP_OUT)
        # the four exports side by side (each: the plain clip and the baked humanised clip in one GLB)
        procs = [subprocess.Popen([BLENDER, '--background', '--factory-startup', '--python', os.path.join(HERE, 'quartet3d_build.py'), '--',
                                   'export', '--work', WORK, '--mocap', MOCAP_OUT, '--person', p],
                                  stdout=open(f'{WORK}/export_{p}.log', 'w'), stderr=subprocess.STDOUT) for p in PEOPLE]
        if any(q.wait() != 0 for q in procs) or not all(os.path.exists(f'{WORK}/glb/{p}.glb') for p in PEOPLE):
            raise SystemExit('export failed, see export_<person>.log')
    elif st == 'pack':
        run([PY, os.path.join(HERE, 'quartet3d_pack.py'), '--work', WORK, '--audio', f'{WORK}/seg/perf_1080.mp4', '--segment-start', str(START)])
    elif st == 'render': stage_render()
    elif st == 'stills': stage_stills()
    else: raise SystemExit(f'unknown stage {st}')
    if st in LATE: open(f'{WORK}/.done_{st}', 'w').write('ok')
    log(f'stage {st} done ({START}-{END} s)')
