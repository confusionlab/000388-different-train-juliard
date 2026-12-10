# The 3D quartet, step 5: shrink the exported GLBs for the web.
#   python tools/train3d/quartet3d_pack.py [--work T:/dt-work/quartet3d] [--out public/train/quartet3d] [--only cellist] [--rdo 1.5]
# Each <work>/glb/<person>.glb (Blender export: Draco geometry, baked animation, original 4K textures) gets its
# textures downscaled (character base colour and normal 2048, metal-rough 1024; instrument 1024 / 512; bow 512 / 256) and
# re-encoded as KTX2 / UASTC with the repo's Basis encoder (tools/train3d/coach_ktx2.cjs), referenced through
# KHR_texture_basisu. Also writes <out>/quartet.json (seats, frame count, files, scale, segment) for src/train/quartet3d.js
# and, with --audio <clip.mp4>, the segment's sound <out>/audio.m4a (the clock of the 3D mode).
#   [--segment-start 94.0] [--video-start 94.0]: seconds in the take where the 3D segment and the keyed video start
import sys, os, io, json, struct, subprocess, tempfile
from PIL import Image
Image.MAX_IMAGE_PIXELS = None

def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
HERE = os.path.dirname(os.path.abspath(__file__))
WORK = arg('--work', 'T:/dt-work/quartet3d')
OUT = arg('--out', os.path.join(HERE, '..', '..', 'public', 'train', 'quartet3d'))
ONLY = arg('--only', None)
RDO = arg('--rdo', '1.5')
os.makedirs(OUT, exist_ok=True)
PEOPLE = ['cellist', 'violin_left', 'viola_right', 'violin_right']


def read_glb(path):
    with open(path, 'rb') as f:
        magic, ver, length = struct.unpack('<III', f.read(12))
        n, t = struct.unpack('<II', f.read(8)); js = json.loads(f.read(n))
        n, t = struct.unpack('<II', f.read(8)); bin_ = f.read(n)
    return js, bin_


def write_glb(path, js, bin_):
    jb = json.dumps(js, separators=(',', ':')).encode()
    jb += b' ' * (-len(jb) % 4); bin_ += b'\0' * (-len(bin_) % 4)
    with open(path, 'wb') as f:
        f.write(struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bin_)))
        f.write(struct.pack('<II', len(jb), 0x4E4F534A)); f.write(jb)
        f.write(struct.pack('<II', len(bin_), 0x004E4942)); f.write(bin_)


def pack(person):
    js, bin_ = read_glb(f'{WORK}/glb/{person}.glb')
    # what each image is used for
    role = {}
    for m in js['materials']:
        pbr = m.get('pbrMetallicRoughness', {})
        def tex(t, r):
            if t is not None:
                role[js['textures'][t['index']]['source']] = r
        tex(pbr.get('baseColorTexture'), 'srgb'); tex(pbr.get('metallicRoughnessTexture'), 'mr')
        tex(m.get('normalTexture'), 'normal'); tex(m.get('occlusionTexture'), 'mr'); tex(m.get('emissiveTexture'), 'srgb')
    # texture budget by what the image is on: the character 2048 (metal-rough 1024), its hands (hand_graft.py: own material,
    # one hand's texture shared by both) 1024 (512), the instrument 1024 (512), the bow 512 (256)
    budget = {}
    for node in js['nodes']:
        if 'mesh' not in node: continue
        full0, small0 = (2048, 1024) if 'skin' in node else (512, 256) if node.get('name', '').endswith('_bow') else (1024, 512)
        for prim in js['meshes'][node['mesh']]['primitives']:
            m = js['materials'][prim['material']]
            full, small = (1024, 512) if m.get('name', '').endswith('_hands') else (full0, small0)
            pbr = m.get('pbrMetallicRoughness', {})
            for t, sz in ((pbr.get('baseColorTexture'), full), (m.get('normalTexture'), full), (pbr.get('metallicRoughnessTexture'), small),
                          (m.get('occlusionTexture'), small), (m.get('emissiveTexture'), small)):
                if t is not None:
                    i = js['textures'][t['index']]['source']; budget[i] = max(budget.get(i, 0), sz)
    tmp = tempfile.mkdtemp(prefix='q3d_')
    new_images = {}
    jobs = []
    for i, im in enumerate(js['images']):
        bv = js['bufferViews'][im['bufferView']]
        data = bin_[bv.get('byteOffset', 0):bv.get('byteOffset', 0) + bv['byteLength']]
        img = Image.open(io.BytesIO(data)).convert('RGB')
        r = role.get(i, 'srgb')
        size = budget.get(i, 512)
        if max(img.size) > size:
            s = size / max(img.size)
            img = img.resize((max(4, round(img.width * s / 4) * 4), max(4, round(img.height * s / 4) * 4)), Image.LANCZOS)
        png = os.path.join(tmp, f'{i}.png'); ktx = os.path.join(tmp, f'{i}.ktx2')
        img.save(png)
        jobs.append((i, r, png, ktx, img.size))
    # KTX2 encoding is the slow part and the textures rarely change: keep encoded files by content
    import hashlib, shutil
    cache = arg('--cache', os.path.join(WORK, '..', 'ktx_cache')); os.makedirs(cache, exist_ok=True)
    args = ['node', os.path.join(HERE, 'coach_ktx2.cjs'), '--clamp']; todo = []
    for i, r, png, ktx, _ in jobs:
        rdo = RDO if r != 'normal' else str(float(RDO) * 1.6)
        key = hashlib.sha1(open(png, 'rb').read() + f'{r}:{rdo}'.encode()).hexdigest()
        hit = os.path.join(cache, key + '.ktx2')
        if os.path.exists(hit): shutil.copyfile(hit, ktx)
        else:
            args += ['--srgb' if r == 'srgb' else '--linear', '--rdo', rdo, png, ktx]; todo.append((ktx, hit))
    if todo:
        print(subprocess.run(args, capture_output=True, text=True).stdout.strip())
        for ktx, hit in todo: shutil.copyfile(ktx, hit)
    # rebuild the binary: every non-image view as it is, then the KTX2 files
    image_views = {im['bufferView'] for im in js['images']}
    out = bytearray(); views = []; remap = {}
    for vi, bv in enumerate(js['bufferViews']):
        if vi in image_views: continue
        out += b'\0' * (-len(out) % 4)
        nb = dict(bv); o = bv.get('byteOffset', 0); nb['byteOffset'] = len(out)
        out += bin_[o:o + bv['byteLength']]; remap[vi] = len(views); views.append(nb)
    sizes = {}
    for i, r, png, ktx, size in jobs:
        d = open(ktx, 'rb').read()
        out += b'\0' * (-len(out) % 4)
        views.append({'buffer': 0, 'byteOffset': len(out), 'byteLength': len(d)}); out += d
        js['images'][i] = {'name': js['images'][i].get('name', f'image{i}'), 'mimeType': 'image/ktx2', 'bufferView': len(views) - 1}
        sizes[f"{i}:{r}"] = [size[0], size[1], round(len(d) / 1e6, 2)]
    def fix(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == 'bufferView' and isinstance(v, int) and o is not None and 'mimeType' not in o:
                    o[k] = remap[v]
                else:
                    fix(v)
        elif isinstance(o, list):
            for v in o: fix(v)
    fix(js)
    js['bufferViews'] = views
    js['buffers'] = [{'byteLength': len(out) + (-len(out) % 4)}]
    for t in js['textures']:
        t['extensions'] = {'KHR_texture_basisu': {'source': t.pop('source')}}
    for k in ('extensionsUsed', 'extensionsRequired'):
        js[k] = sorted(set(js.get(k, [])) | {'KHR_texture_basisu'})
    dst = os.path.join(OUT, f'{person}.glb')
    write_glb(dst, js, bytes(out))
    tris = json.load(open(f'{WORK}/glb/{person}_tris.json'))
    mb = os.path.getsize(dst) / 1e6
    print(person, f'{mb:.2f} MB', sizes, 'tris', sum(tris.values()))
    return dict(file=f'{person}.glb', mb=round(mb, 2), triangles=sum(tris.values()), textures=sizes)


solve = json.load(open(f'{WORK}/solve/quartet.json'))
meta_path = os.path.join(OUT, 'quartet.json')
meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
meta.update({'frames': solve['frames'], 'fps': [30000, 1001], 'cushion_top': solve['cushion_top'],
             'note': 'seat = [x, z] in the coach of the floor point under the pelvis; the GLB faces +z and is turned to face +x'})
# captured performance (perf_solve.py): display scale, the segment and its sound
meta['scale'] = solve.get('scale', 1.0)
seg_start = float(arg('--segment-start', '94.0')); video_start = float(arg('--video-start', '94.0'))
meta['segment'] = {'source': '287_0880.MXF', 'source_start_s': seg_start, 'duration_s': round(solve['frames'] * 1001 / 30000, 3),
                   'video_offset_s': round(video_start - seg_start, 3),
                   'note': 'segment time = keyed video time + video_offset_s; the 3D quartet follows audio.m4a (the whole segment)'}
src_audio = arg('--audio', None)
if src_audio:
    n_s = solve['frames'] * 1001 / 30000
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src_audio, '-vn', '-t', f'{n_s:.4f}', '-af',
                    f'afade=t=in:st=0:d=0.15,afade=t=out:st={n_s - 0.35:.3f}:d=0.35', '-c:a', 'aac', '-b:a', '128k', '-ar', '48000',
                    '-movflags', '+faststart', os.path.join(OUT, 'audio.m4a')], check=True)
    meta['audio'] = 'audio.m4a'
if os.path.exists(f'{WORK}/solve/drivers.json'):
    import shutil as _sh
    _sh.copyfile(f'{WORK}/solve/drivers.json', os.path.join(OUT, 'drivers.json'))
    meta['drivers'] = 'drivers.json'
if 'bowing' in next(iter(solve['players'].values())):
    meta['motion'] = 'captured from the footage (tools/train3d/perf_*.py)'
    meta['humanise'] = solve.get('humanise')
meta.setdefault('players', {})
for person in PEOPLE:
    if ONLY and person != ONLY: continue
    info = pack(person)
    sp = solve['players'][person]
    info.update(seat=sp['seat'], instrument=sp['instrument'], clip=f'{person}_play', clip_baked=f'{person}_human')
    meta['players'][person] = info
meta['total_mb'] = round(sum(p['mb'] for p in meta['players'].values()), 2)
json.dump(meta, open(meta_path, 'w'), indent=1)
print('total', meta['total_mb'], 'MB')
