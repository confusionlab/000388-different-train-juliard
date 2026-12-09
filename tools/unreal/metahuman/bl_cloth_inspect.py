"""Dump what the garment build needs to know about cellist_retarget.blend (read-only)."""
import bpy, numpy as np, json
sc = bpy.context.scene
print("FRAMES", sc.frame_start, sc.frame_end, sc.render.fps, "unit", sc.unit_settings.scale_length)
for o in bpy.data.objects:
    print("OBJ", o.name, o.type, "parent", o.parent.name if o.parent else None, "loc", [round(v, 4) for v in o.location], "rot", [round(v, 4) for v in o.rotation_euler], "scale", [round(v, 4) for v in o.scale],
          "hide", o.hide_viewport, o.hide_render)
    if o.type == "MESH":
        me = o.data
        print("   verts", len(me.vertices), "polys", len(me.polygons), "tris", sum(1 for p in me.polygons if len(p.vertices) == 3), "quads", sum(1 for p in me.polygons if len(p.vertices) == 4),
              "uv", [u.name for u in me.uv_layers], "mats", [m.name if m else None for m in me.materials], "vg", len(o.vertex_groups), "sk", bool(me.shape_keys),
              "mods", [(m.type, m.name) for m in o.modifiers], "attrs", [a.name for a in me.attributes][:20])
    if o.animation_data and o.animation_data.action:
        print("   action", o.animation_data.action.name, list(o.animation_data.action.frame_range))
mh = bpy.data.objects["mh_cellist"]; body = bpy.data.objects["mh_cellist_body"]
MW = np.array(mh.matrix_world)
print("MH world", np.round(MW, 4).tolist())
print("BODY world", np.round(np.array(body.matrix_world), 4).tolist(), "parent", body.parent, body.parent_type)
names = ["root","pelvis","spine_01","spine_02","spine_03","spine_04","spine_05","neck_01","neck_02","head","clavicle_l","upperarm_l","lowerarm_l","hand_l","thigh_l","calf_l","foot_l","ball_l","clavicle_r","upperarm_r","lowerarm_r","hand_r","thigh_r","calf_r","foot_r","ball_r"]
print("NBONES", len(mh.data.bones))
for n in names:
    b = mh.data.bones.get(n)
    if b: print("BONE", n, "parent", b.parent.name if b.parent else None, "head_w", np.round((MW @ np.append(np.array(b.head_local), 1))[:3], 4).tolist())
print("ALLBONES", [b.name for b in mh.data.bones])
co = np.array([body.matrix_world @ v.co for v in body.data.vertices])
print("BODY bbox", co.min(0).round(4).tolist(), co.max(0).round(4).tolist())
# weights summary
vg = {g.index: g.name for g in body.vertex_groups}
tot = {}
for v in body.data.vertices:
    for g in v.groups:
        tot[vg[g.group]] = tot.get(vg[g.group], 0) + g.weight
print("WEIGHT SUMS", {k: round(v, 1) for k, v in sorted(tot.items(), key=lambda kv: -kv[1])})
act = bpy.data.actions["cellist_mh"]
paths = set()
try:
    fcs = act.layers[0].strips[0].channelbags[0].fcurves
except Exception:
    fcs = act.fcurves
for fc in fcs: paths.add(fc.data_path.split('"')[1])
print("ANIMATED", sorted(paths))
for f in (0, 200, 761, 1300, 1699):
    sc.frame_set(f)
    out = {}
    for n in ["pelvis","spine_05","neck_01","head","upperarm_l","lowerarm_l","hand_l","upperarm_r","lowerarm_r","hand_r","thigh_l","calf_l","foot_l","ball_l","thigh_r","calf_r","foot_r","ball_r"]:
        out[n] = np.round((MW @ np.array(mh.pose.bones[n].matrix))[:3, 3], 3).tolist()
    print("POSE", f, json.dumps(out))
for n in ("cellist_instrument", "cellist_bow", "cellist_body"):
    o = bpy.data.objects[n]
    dg = bpy.context.evaluated_depsgraph_get(); e = o.evaluated_get(dg); m = e.to_mesh()
    c = np.array([e.matrix_world @ v.co for v in m.vertices]); print("EVAL", n, len(c), c.min(0).round(3).tolist(), c.max(0).round(3).tolist(), "mods", [(md.type) for md in o.modifiers], "parent", o.parent.name if o.parent else None, o.parent_type, o.parent_bone)
