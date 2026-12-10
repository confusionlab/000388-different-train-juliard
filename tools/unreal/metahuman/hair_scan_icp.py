"""Rigid ICP of the source model's face onto the built face for the groom pipeline -> hair/<player>/tmp/scan_fix.npy (used by bl_hair_dump.py).
Run on a dump made WITHOUT scan_fix.npy (move it away), then dump again.   set HAIR_PLAYER=<p> & python hair_scan_icp.py"""
import os,sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hair_lib import *
import numpy as np
from scipy.spatial import cKDTree
g=np.load(f"{TMP}/geo.npz")
hv=g["head_v"]; ht=g["head_t"][g["head_mat"]==0]
sv=g["scan_v"]; st=g["scan_t"]
EYE=(g["j_leye"]+g["j_reye"])/2
rng=np.random.default_rng(0)
P2,_,_=dense_samples(sv,st,300000,rng)
H=Surf(hv,ht)
def region(P,ey):
    return P[(P[:,2]>ey[2]-0.10)&(P[:,2]<ey[2]+0.035)&(P[:,1]<ey[1]+0.035)]
# scan's own eye estimate unknown: start with face region centroid matching on head side
Ph,_,_=dense_samples(hv,ht,200000,rng)
Rh=region(Ph,EYE)
# initial: align the frontmost points (nose tip) + centroid x/z of scan region selected relative to scan nose tip
def nose(P,ey):
    m=(P[:,2]>ey[2]-0.09)&(P[:,2]<ey[2]-0.0); q=P[m]; return q[q[:,1].argmin()]
nh=nose(Ph,EYE)
# guess scan eye by nose offset
ns=nose(P2,EYE+np.array([0,0,0]))
t0=nh-ns
print("nose head",nh,"nose scan",ns,"t0",t0)
M=np.eye(4); M[:3,3]=t0
for it in range(40):
    Q=P2@M[:3,:3].T+M[:3,3]
    R=region(Q,EYE)
    c,_,sd,_=H.closest(R)
    keep=np.abs(sd)<np.percentile(np.abs(sd),80)
    A=R[keep]; B=c[keep]
    ca,cb=A.mean(0),B.mean(0)
    U,S,Vt=np.linalg.svd((A-ca).T@(B-cb))
    D=np.eye(3); D[2,2]=np.sign(np.linalg.det(Vt.T@U.T))
    Rm=Vt.T@D@U.T
    s=1.0
    T=np.eye(4); T[:3,:3]=Rm*s; T[:3,3]=cb-Rm@ca*s
    M=T@M
    if it%10==0 or it==39: print(it,"median |d| mm",np.median(np.abs(sd))*1000)
np.save(f"{TMP}/scan_fix.npy",M); print(M.round(4))
