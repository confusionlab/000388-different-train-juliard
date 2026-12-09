# Blender 5.2: dump what the solver (quartet3d_solve.py) needs from the characters and instruments.
#   blender --background --factory-startup --python tools/train3d/quartet3d_dump.py -- [--assets tools/train3d/quartet3d_assets.json] [--out T:/dt-work/quartet3d/data]
# Per character: bone names, parents, rest matrices (armature space, Blender Z up), vertices, triangles, skin weights.
# Per player's instrument / bow: marker positions and the mesh bounding box in the object's own space (Blender Z up).
import bpy, sys, os, json
import numpy as np

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
def arg(name, default):
    return argv[argv.index(name) + 1] if name in argv else default
HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = json.load(open(arg('--assets', os.path.join(HERE, 'quartet3d_assets.json'))))
OUT = arg('--out', 'T:/dt-work/quartet3d/data')
os.makedirs(OUT, exist_ok=True)
PEOPLE = [k for k in ASSETS if not k.startswith('_')]

def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)

for person in PEOPLE:
    reset()
    bpy.ops.import_scene.gltf(filepath=ASSETS[person]['character'])
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    mesh = max((o for o in bpy.data.objects if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    bones = list(arm.data.bones)
    names = [b.name for b in bones]
    parents = [names.index(b.parent.name) if b.parent else -1 for b in bones]
    rest = np.array([np.array(arm.matrix_world @ b.matrix_local) for b in bones])
    tails = np.array([np.array(arm.matrix_world @ b.tail_local) for b in bones])
    me = mesh.data
    V = np.array([np.array(mesh.matrix_world @ v.co) for v in me.vertices])
    me.calc_loop_triangles()
    F = np.array([t.vertices[:] for t in me.loop_triangles])
    gi = {g.index: names.index(g.name) for g in mesh.vertex_groups if g.name in names}
    W = np.zeros((len(V), 4)); I = np.zeros((len(V), 4), int)
    for v in me.vertices:
        gs = sorted(((g.weight, gi[g.group]) for g in v.groups if g.group in gi), reverse=True)[:4]
        for k, (w, b) in enumerate(gs):
            W[v.index, k] = w; I[v.index, k] = b
    W /= np.maximum(W.sum(1, keepdims=True), 1e-9)
    np.savez_compressed(f'{OUT}/{person}_rig.npz', names=np.array(names), parents=np.array(parents), rest=rest, tails=tails,
                        V=V, F=F, W=W, I=I, arm_world=np.array(arm.matrix_world), mesh_name=mesh.name, arm_name=arm.name)
    print(person, len(names), 'bones', len(V), 'verts', len(F), 'tris', 'arm world', np.round(np.array(arm.matrix_world), 3).tolist())

info = {}
for person in PEOPLE:
    info[person] = {}
    for kind in ('instrument', 'bow'):
        reset()
        bpy.ops.import_scene.gltf(filepath=ASSETS[person][kind])
        d = {'file': ASSETS[person][kind], 'markers': {}}
        lo = np.full(3, 1e9); hi = -lo
        ntri = 0
        for o in bpy.data.objects:
            if o.type == 'EMPTY':
                d['markers'][o.name.split('.')[0]] = [round(x, 5) for x in o.matrix_world.translation]   # v1 files: grip_neck.001 ...
            if o.type == 'MESH':
                P = np.array([np.array(o.matrix_world @ v.co) for v in o.data.vertices])
                lo = np.minimum(lo, P.min(0)); hi = np.maximum(hi, P.max(0))
                o.data.calc_loop_triangles(); ntri += len(o.data.loop_triangles)
        d['bbox'] = [lo.round(4).tolist(), hi.round(4).tolist()]; d['tris'] = ntri
        info[person][kind] = d
        print(person, kind, json.dumps(d))
json.dump(info, open(f'{OUT}/instruments.json', 'w'), indent=1)
