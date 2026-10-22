"""Write portable OBJ materials, including image colors multiplied by a tint.

Blender's stock OBJ writer does not follow the modern ShaderNodeMix color
multiplier used by the glTF materials. Preserve those diffuse maps explicitly.
"""
from pathlib import Path


def write_materials(path, materials):
    lines=["# Different Train: portable OBJ material library",
           "# RGB tangent normal maps use the norm directive.", ""]
    for mat in materials:
        if mat is None:
            continue
        nodes=mat.node_tree.nodes
        p=nodes.get("Principled BSDF")
        base=nodes.get("Imagegen base color")
        rough=nodes.get("Baked roughness")
        normal=nodes.get("Baked tangent normal")
        factor=(1,1,1)
        mix=next((n for n in nodes if n.type=="MIX" and n.blend_type=="MULTIPLY"),None)
        if mix:
            factor=tuple(mix.inputs[7].default_value[:3])
        name=mat.name.replace(" ","_")
        lines.extend([
            "newmtl "+name,
            "Kd "+" ".join("%.6f"%c for c in factor),
            "Ks 0.250000 0.250000 0.250000",
            "Ni %.6f"%p.inputs["IOR"].default_value,
            "d 1.000000",
            "illum 2",
            "Pm %.6f"%p.inputs["Metallic"].default_value,
            "Ps %.6f"%p.inputs["Sheen Weight"].default_value,
            "Pc %.6f"%min(1,p.inputs["Coat Weight"].default_value),
            "Pcr %.6f"%p.inputs["Coat Roughness"].default_value,
        ])
        for keyword,node in (("map_Kd",base),("map_Pr",rough),("norm",normal)):
            if node and node.image:
                lines.append(keyword+" ../textures/"+Path(node.image.filepath).name)
        if normal and normal.image:
            # Blender's OBJ importer reads RGB normals through map_Bump.
            lines.append("map_Bump -bm 1.000000 ../textures/"+Path(normal.image.filepath).name)
        lines.append("")
    Path(path).write_text("\n".join(lines).rstrip()+"\n")


if __name__=="__main__":
    import bpy
    root=Path(__file__).resolve().parents[1]
    seat=bpy.data.objects["Seats_Modular"].children[0]
    write_materials(root/"public"/"models"/"seat-module.mtl",seat.data.materials)
    print("OBJ_MATERIALS_WRITTEN",flush=True)
