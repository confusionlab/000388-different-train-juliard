"""Run with Blender --background --factory-startup scene.blend --python this file."""
import bpy
import json
from pathlib import Path

root=Path(__file__).resolve().parents[1]
scene_root=bpy.data.objects["Train_Interior"]
shell=bpy.data.objects["Train_Shell"]
seats=bpy.data.objects["Seats_Modular"].children
assert len(seats)==16
assert all(o.type=="MESH" for o in seats)
assert len({o.data.as_pointer() for o in seats})==1
assert not any(o in shell.children_recursive for o in seats)
assert all(o.data.uv_layers for o in scene_root.children_recursive if o.type=="MESH")
files=[image for image in bpy.data.images if image.source=="FILE"]
assert len(files)>=34
assert all(image.packed_file or len(image.packed_files)>0 for image in files),"Unpacked source texture"
for mat in bpy.data.materials:
    if mat.name.startswith(("Olive Velvet","Walnut","Aged Brass","Runner Carpet")):
        assert any(n.type=="NORMAL_MAP" for n in mat.node_tree.nodes),"Missing tangent normal"
report={
    "blenderVersion":bpy.app.version_string,
    "seatObjects":len(seats),"sharedSeatMeshes":1,"seatIndependentFromShell":True,
    "allMeshObjectsUVmapped":True,"packedImages":len(files),
    "cameras":[o.name for o in bpy.context.scene.objects if o.type=="CAMERA"],
}
(root/".work"/"blender-verification.json").write_text(json.dumps(report,indent=2)+"\n")
print("NATIVE_VERIFICATION_PASS",json.dumps(report),flush=True)
