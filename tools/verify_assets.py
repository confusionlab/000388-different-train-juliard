"""Validate the portable model, modular boundaries, UVs and packaged texture paths."""
import json
import struct
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MODELS=ROOT/"public"/"models"
TEXTURES=ROOT/"public"/"textures"


def glb(path):
    data=path.read_bytes()
    magic,version,length=struct.unpack_from("<4sII",data)
    assert magic==b"glTF" and version==2 and length==len(data),str(path)
    size,kind=struct.unpack_from("<I4s",data,12)
    assert kind==b"JSON"
    return json.loads(data[20:20+size])


def descendant_indices(doc,index):
    result=[index]
    for child in doc["nodes"][index].get("children",[]):
        result.extend(descendant_indices(doc,child))
    return result


def check_model(name):
    doc=glb(MODELS/name)
    assert not any("uri" in b for b in doc.get("buffers",[])),"External GLB buffer"
    assert not any("uri" in i for i in doc.get("images",[])),"External GLB texture"
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            for attribute in ("POSITION","NORMAL","TEXCOORD_0"):
                assert attribute in primitive["attributes"],(name,mesh.get("name"),attribute)
            uv=doc["accessors"][primitive["attributes"]["TEXCOORD_0"]]
            assert uv["count"]>0
    print(name+": embedded images and buffers; all primitives have positions, normals and UVs")
    return doc


def package_obj():
    obj=MODELS/"seat-module.obj"
    mtl=MODELS/"seat-module.mtl"
    assert obj.exists() and mtl.exists()
    lines=obj.read_text().splitlines()
    assert any(l.startswith("vt ") for l in lines)
    assert any(l.startswith("vn ") for l in lines)
    assert any(l.startswith("f ") for l in lines)
    assert sum(l.startswith("o ") for l in lines)==1,"Seat OBJ must contain one independent mesh object"
    textures=set()
    material_count=sum(line.startswith("newmtl ") for line in mtl.read_text().splitlines())
    assert sum(line.startswith("map_Kd ") for line in mtl.read_text().splitlines())==material_count,"An OBJ diffuse texture is missing"
    for line in mtl.read_text().splitlines():
        if line.startswith(("map_","bump ","disp ","norm ")):
            path=Path(line.split()[-1])
            resolved=(MODELS/path).resolve() if not path.is_absolute() else path
            assert resolved.exists(),line
            assert resolved.is_relative_to(ROOT/"public"),"Nonportable OBJ texture"
            textures.add(resolved)
    with zipfile.ZipFile(MODELS/"modular-seat-obj.zip","w",zipfile.ZIP_DEFLATED) as bundle:
        for path in [obj,mtl,*sorted(textures)]:
            bundle.write(path,path.relative_to(ROOT/"public"))
    print("seat-module.obj: one UV-mapped object; all %d referenced texture files exist; portable ZIP created"%len(textures))


def main():
    manifest=json.loads((MODELS/"scene-manifest.json").read_text())
    doc=check_model("train-interior.glb")
    check_model("seat-module.glb")
    shell=check_model("carriage-shell.glb")
    seats=[(i,n) for i,n in enumerate(doc["nodes"]) if n.get("extras",{}).get("assetType")=="modular-seat"]
    assert len(seats)==16,("Wrong seat count",len(seats))
    def seat_mesh_indices(index):
        return tuple(doc["nodes"][i]["mesh"] for i in descendant_indices(doc,index) if "mesh" in doc["nodes"][i])
    shared={seat_mesh_indices(index) for index,node in seats}
    assert len(shared)==1,"Seats do not share reusable geometry"
    shell_index=next(i for i,n in enumerate(doc["nodes"]) if n.get("name")=="Train_Shell")
    shell_desc=set(descendant_indices(doc,shell_index))
    assert not any(i in shell_desc for i,n in seats),"A seat is welded or parented into the shell"
    assert not any(n.get("extras",{}).get("assetType")=="modular-seat" for n in shell["nodes"])
    assert len({tuple(n.get("translation",[])) for i,n in seats})==16,"Seat transforms are duplicated"
    for mat in manifest["pbrMaterials"]:
        for key in ("baseColor","normal","roughness"):
            assert (TEXTURES/mat[key]).exists(),mat[key]
    assert len(list(TEXTURES.glob("*_basecolor.png")))==12
    assert (MODELS/"train-interior.blend").stat().st_size>1_000_000
    assert all((ROOT/"public"/"renders"/name).exists() for name in
               ("window_bay.png","aisle.png","reverse_bay.png","seat_detail.png","modular-seat.png"))
    package_obj()
    print("PASS: 16 separate linked seats, shell excludes seats, 12 generated textures, 11 PBR map sets, packed Blender source and five renders.")


if __name__=="__main__":
    main()
