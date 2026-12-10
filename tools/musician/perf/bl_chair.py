"""[integration] round 2: a simple coach chair for the players moved off the bench into the aisle (cellist, viola_right; seats too close
on the shared two-seat bench, docs/MUSICIAN.md "Integration: seats").

    blender -b -P tools/musician/perf/bl_chair.py -- <out dir>
-> <out>/SM_MH_Chair.fbx (static mesh; material slots Mohair / DarkSteel = the coach's MI_Mohair / MI_DarkSteel) and
   <out>/chair_retarget.npz (v, f: the same surface for the garment sims' contact zones, in place of bench_retarget.npz).
Frame: the player's retarget frame = the MetaHuman actor's local space in Blender axes, metres (x lateral, -y forward, z up; Unreal
component = (x, -y, z) x 100), so the chair actor takes the MetaHuman actor's transform. The cushion top is the bench seat's height under
the pelvis (46.6 cm, bench_retarget.npz of the cellist / viola_right), its front edge where the bench's is (31 cm in front of the seat
point), 44 cm wide; a steel frame with four legs and a low backrest where the bench's backrest starts (13-19 cm behind)."""
import bpy, bmesh, sys, os
import numpy as np

out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "."
os.makedirs(out, exist_ok=True)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)

TOP, THICK = 0.45, 0.075             # cushion top (m), cushion thickness (bench seat 46.6 cm at the centre, 39 cm at its rounded front)
X0, X1 = -0.22, 0.22                 # lateral
YF, YB = -0.31, 0.12                 # front / back edge (-y = forward)
TUBE = 0.012                         # steel tube radius


def mat(name):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    return m


def box(bm, lo, hi, bevel=0.0):
    r = bmesh.ops.create_cube(bm, size=1.0)
    vs = r["verts"]
    c = [(a + b) / 2 for a, b in zip(lo, hi)]; s = [b - a for a, b in zip(lo, hi)]
    for v in vs:
        v.co.x = c[0] + v.co.x * s[0]; v.co.y = c[1] + v.co.y * s[1]; v.co.z = c[2] + v.co.z * s[2]
    if bevel > 0:
        edges = list({e for v in vs for e in v.link_edges})
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=3, affect="EDGES", profile=0.5)
    return vs


def tube(bm, a, b, r=TUBE, seg=10):
    a, b = np.array(a, float), np.array(b, float)
    d = b - a; L = np.linalg.norm(d); d /= L
    u = np.cross(d, [0, 0, 1.0] if abs(d[2]) < 0.9 else [1.0, 0, 0]); u /= np.linalg.norm(u); w = np.cross(d, u)
    ring = lambda c: [bm.verts.new(tuple(c + r * (np.cos(t) * u + np.sin(t) * w))) for t in np.linspace(0, 2 * np.pi, seg, endpoint=False)]
    r0, r1 = ring(a), ring(b)
    for i in range(seg):
        j = (i + 1) % seg
        bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    bm.faces.new(r0[::-1]); bm.faces.new(r1)


def make(name, build, material):
    me = bpy.data.meshes.new(name); bm = bmesh.new(); build(bm)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    me.materials.append(mat(material))
    # box-projected UVs in metres (the coach's tiled fabric / paint materials)
    me.uv_layers.new(name="UVMap")
    uv = me.uv_layers.active.data
    for poly in me.polygons:
        n = poly.normal; ax = int(np.argmax(np.abs([n.x, n.y, n.z])))
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            uv[li].uv = (co.y, co.z) if ax == 0 else (co.x, co.z) if ax == 1 else (co.x, co.y)
    return ob


def cushion_shape(bm):
    vs = box(bm, (X0, YF, TOP - THICK), (X1, YB, TOP), bevel=0.03)
    for v in bm.verts:                               # the front third rolls down like the bench's front (the thighs leave the seat there)
        t = max(0.0, min(1.0, (YF + 0.14 - v.co.y) / 0.14))
        if v.co.z > TOP - THICK + 0.01: v.co.z -= 0.035 * t * t


cushion = make("chair_cushion", cushion_shape, "Mohair")
back = make("chair_back", lambda bm: box(bm, (X0 + 0.02, YB + 0.035, TOP + 0.17), (X1 - 0.02, YB + 0.07, TOP + 0.40), bevel=0.012), "Mohair")


def frame(bm):
    z0 = TOP - THICK
    # legs inset under the cushion (the cellist's calves pass the front corners with the cello between the knees)
    for x in (X0 + 0.07, X1 - 0.07):
        tube(bm, (x, YF + 0.14, 0.0), (x, YF + 0.12, z0))                 # front legs
        tube(bm, (x, YF + 0.12, z0 - 0.01), (x, YB + 0.04, z0 - 0.01))    # side rails under the cushion
        tube(bm, (x, YF + 0.14, 0.12), (x, YB + 0.025, 0.12))             # low side stretchers
    for x in (X0 + 0.03, X1 - 0.03):
        tube(bm, (x, YB + 0.02, 0.0), (x, YB + 0.05, TOP + 0.42))         # back legs up into the backrest uprights
        tube(bm, (x, YB + 0.04, z0 - 0.01), (X0 + 0.07 if x < 0 else X1 - 0.07, YB + 0.04, z0 - 0.01))
    tube(bm, (X0 + 0.07, YF + 0.12, z0 - 0.01), (X1 - 0.07, YF + 0.12, z0 - 0.01))
    tube(bm, (X0 + 0.03, YB + 0.04, z0 - 0.01), (X1 - 0.03, YB + 0.04, z0 - 0.01))


steel = make("chair_frame", frame, "DarkSteel")
# one object, two material slots
for o in bpy.data.objects: o.select_set(o.type == "MESH")
bpy.context.view_layer.objects.active = cushion
bpy.ops.object.join()
ch = bpy.context.view_layer.objects.active; ch.name = "SM_MH_Chair"
bpy.ops.export_scene.fbx(filepath=os.path.join(out, "SM_MH_Chair.fbx"), use_selection=True, object_types={"MESH"}, apply_unit_scale=True,
                         apply_scale_options="FBX_SCALE_ALL", mesh_smooth_type="FACE", use_mesh_modifiers=True, use_tspace=False,
                         axis_forward="-Z", axis_up="Y", embed_textures=False, bake_anim=False, use_custom_props=False)
me = ch.data; me.calc_loop_triangles()
V = np.array([v.co[:] for v in me.vertices]); F = np.array([t.vertices[:] for t in me.loop_triangles])
np.savez(os.path.join(out, "chair_retarget.npz"), v=V, f=F)
print("CHAIR", V.shape, F.shape, V.min(0).round(3), V.max(0).round(3))
