"""[look-inst] body-slot height maps (top-down / bottom-up ray casts) + albedo + mesh dump for bl_inst_plan2d.py.
    blender -b <kind>_built.blend -P bl_inst_dump.py -- <kind> <workdir> <grid step x 0.5 mm>"""
import bpy, sys, numpy as np, os
from mathutils.bvhtree import BVHTree
from mathutils import Vector
A=sys.argv[sys.argv.index("--")+1:]; KIND=A[0]; KC=KIND.capitalize(); OUT=A[1]
ob=bpy.data.objects[f"SM_{KC}"]; me=ob.data
im=bpy.data.images["Image_0"]; im.filepath_raw=f"{OUT}/{KIND}_albedo.png"; im.file_format="PNG"; im.save()
me.calc_loop_triangles()
nt=len(me.loop_triangles)
tv=np.empty(nt*3,np.int32); me.loop_triangles.foreach_get("vertices",tv); tv=tv.reshape(-1,3)
tl=np.empty(nt*3,np.int32); me.loop_triangles.foreach_get("loops",tl); tl=tl.reshape(-1,3)
tm=np.empty(nt,np.int32); me.loop_triangles.foreach_get("material_index",tm)
tp=np.empty(nt,np.int32); me.loop_triangles.foreach_get("polygon_index",tp)
co=np.empty(len(me.vertices)*3); me.vertices.foreach_get("co",co); co=co.reshape(-1,3)
uv=np.empty(len(me.loops)*2); me.uv_layers[0].data.foreach_get("uv",uv); uv=uv.reshape(-1,2)
names=[m.name for m in me.materials]
# heightmaps of the body slot
b=tm==0
bt=BVHTree.FromPolygons([Vector(c) for c in co],[list(t) for t in tv[b]])
H=0.0005*float(A[2]) if len(A)>2 else 0.0005
bc=co[np.unique(tv[b])]
x0,y0=bc[:,0].min()-0.004,bc[:,1].min()-0.004; x1,y1=bc[:,0].max()+0.004,bc[:,1].max()+0.004
xs=np.arange(x0,x1,H); ys=np.arange(y0,y1,H)
ztop=np.full((len(ys),len(xs)),np.nan); zbot=ztop.copy(); ntop=ztop.copy(); nbot=ztop.copy()
zt=bc[:,2].max()+0.05; zb=bc[:,2].min()-0.05
for j,y in enumerate(ys):
    for i,x in enumerate(xs):
        h=bt.ray_cast(Vector((x,y,zt)),Vector((0,0,-1)))
        if h[0] is not None: ztop[j,i]=h[0].z; ntop[j,i]=h[1].z
        h=bt.ray_cast(Vector((x,y,zb)),Vector((0,0,1)))
        if h[0] is not None: zbot[j,i]=h[0].z; nbot[j,i]=h[1].z
np.savez_compressed(f"{OUT}/{KIND}_dump.npz",co=co,tv=tv,tl=tl,tm=tm,tp=tp,uv=uv,names=np.array(names),xs=xs,ys=ys,ztop=ztop,zbot=zbot,ntop=ntop,nbot=nbot)
print("DUMP",KIND,len(xs),len(ys))
