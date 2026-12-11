"""[look] physically based instrument wood (replaces the Meshy painted albedo of the instrument bodies).

    mh.ps1 ../look/ue_look_instruments.py -Cmd [-Set "LK_ASSIGN=1"]

M_LK_Wood (clear coat): everything procedural in the instrument's mesh frame (Blender metres: x across, y along the length towards the
scroll, z up = the top plate; from the static mesh's local position, u = 100 diag(1,-1,1) b):
  * region from position + local normal: TOP (spruce: normal up, above the ribs' mid-plane ZMid, y below BodyYMax = the top plate's
    upper edge), everything else MAPLE (back, ribs, neck, scroll);
  * spruce: annual rings straight along y, ring pitch growing from the centre joint outwards (PitchC -> PitchE), thin dark latewood,
    gentle wander; maple: book-matched flame (mirror at x = 0) slanting FlameAngle, pitch FlamePitch, warped, with chatoyance (the
    flame's light / dark bands swap with the viewing direction like real curl);
  * varnish: base colours are the wood seen through an amber / orange-brown varnish (linear), mottled thickness, clear coat with
    roughness variation; rubbed-thin wear patches (WearA / WearB as in M_MI_Body), rosin dust under the strings (RosinBox);
  * the Meshy albedo is used only as a MASK: its near-black parts (pegs, chinrest, f-hole openings, purfling, the ebony nut / saddle
    remnants) become polished ebony; its painted highlights / colours are gone;
  * the shading normal is the mesh's own (the Meshy normal map is dropped).
MI_LK_Wood_<Kind>: per instrument (ZMid, BodyYMax, pitches scaled by the instrument's size, Albedo, rosin / wear zones copied from
MI_MI_Body_<Kind>). LK_ASSIGN=1 puts it on slot 0 (<Kind>_Body) of /Game/Musician/Instruments/SM_<Kind> (the previous material name is
logged; back = MI_MI_Body_<Kind>)."""
import os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "metahuman"))
import unreal
from mh_common import log
from lk_mat import *

D = "/Game/Look/Instruments"
MEL_ = unreal.MaterialEditingLibrary
# measured on <kind>_built.blend (T:/unreal/musician/look/diag/measure_<kind>.json): rib mid-plane z, top plate upper edge y, size factor
KIND = {"cello": dict(ZMid=0.0002, BodyYMax=1.075, BodyYMin=0.325, BodyHalfW=0.217, K=2.1, FootC=(0.0377, 0.6856, 0.0)),
        "violin": dict(ZMid=-0.0057, BodyYMax=0.357, BodyYMin=-0.004, BodyHalfW=0.104, K=1.0, FootC=(0.0136, 0.1676, 0.0)),
        "viola": dict(ZMid=-0.0072, BodyYMax=0.408, BodyYMin=-0.004, BodyHalfW=0.122, K=1.14, FootC=(0.0176, 0.1915, 0.0))}
# FootC: bridge foot centre (|x|, y) on the top, measured on instrument_r2/<kind>_r2.blend (M_BridgeMaple soles)


def wood():
    g = G(f"{D}/M_LK_Wood", unreal.MaterialShadingModel.MSM_CLEAR_COAT)
    lp = g.local_pos()
    bx = g.mul(g.mask(lp, "r"), 0.01); by = g.mul(g.mask(lp, "g"), -0.01); bz = g.mul(g.mask(lp, "b"), 0.01)
    K = g.scalar("K", 1.0)
    nl = g.node(E.MaterialExpressionTransform, transform_source_type=unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_WORLD,
                transform_type=unreal.MaterialVectorCoordTransform.TRANSFORM_LOCAL)
    g.link(g.vnormal_ws(), nl, "")
    nz = g.mask(nl, "b")
    # region: top plate (spruce)
    top = g.mul(g.smooth(0.15, 0.45, nz), g.smooth(-0.002, 0.004, g.sub(bz, g.scalar("ZMid", 0.0))))
    top = g.mul(top, g.smooth(0.004, -0.004, g.sub(by, g.scalar("BodyYMax", 0.36))))
    ax = g.abs(bx)
    # ---- spruce rings: phase across x, pitch PitchC at the joint -> PitchE at |x| = HalfW
    pc = g.mul(g.scalar("PitchC", 0.0014), g.sqrt(K) if hasattr(g, "sqrt") else K); pe = g.mul(g.scalar("PitchE", 0.0028), g.sqrt(K) if hasattr(g, "sqrt") else K)
    hw = g.mul(g.scalar("HalfW", 0.11), K)
    # phase = integral of 1/pitch(x) ~ |x| / (pc + (pe - pc) |x| / (2 hw))
    pitch_mid = g.add(pc, g.mul(g.sub(pe, pc), g.div(ax, g.mul(hw, 2.0))))
    wander = g.noise(g.append(g.mul(by, 3.0), g.mul(ax, 6.0)), scale=1.0, levels=3, out_min=-1.0, out_max=1.0)
    ph = g.add(g.div(ax, pitch_mid), g.mul(wander, 1.6))
    t = g.frac(ph)
    late = g.mul(g.smooth(0.62, 0.86, t), g.smooth(1.0, 0.9, t))
    # anti-aliasing: rings per pixel from the screen-space derivative of the phase; above ~0.35 rings / px the lines fade to their mean
    fw = g.add(g.abs(g.op(E.MaterialExpressionDDX, ("Value",), ph)), g.abs(g.op(E.MaterialExpressionDDY, ("Value",), ph)))
    aa = g.sat(g.sub(1.6, g.mul(fw, 4.0)))
    late = g.lerp(0.2, late, aa)
    spr_e = g.vector("SpruceEarly", (0.42, 0.20, 0.065)); spr_l = g.vector("SpruceLate", (0.17, 0.068, 0.02))
    spruce = g.lerp(spr_e, spr_l, g.mul(late, g.scalar("LateAmount", 0.8)))
    # ---- maple flame (round 3): long, continuous book-matched stripes (chevrons mirrored at the joint), slanted FlameAngle, pitch
    # FlamePitch x K; the stripes wander only slowly along the length (1D warp) and their width varies along each stripe; constant
    # contrast (round 2 modulated it with noise blobs, which read as burl at distance); chatoyance with the view direction
    fa = g.scalar("FlameAngle", 0.42)
    cs = g.op(E.MaterialExpressionCosine, ("",), fa, period=6.283185307); sn = g.sin(fa)
    fp = g.mul(g.scalar("FlamePitch", 0.0055), K)
    wy = g.noise(g.append(g.div(by, g.mul(K, 0.06)), 0.37), scale=1.0, levels=2, out_min=-1.0, out_max=1.0)       # along the length only
    wx = g.noise(g.append(g.div(ax, g.mul(K, 0.012)), g.div(by, g.mul(K, 0.08))), scale=1.0, levels=2, out_min=-1.0, out_max=1.0)
    fph = g.add(g.add(g.div(g.add(g.mul(by, cs), g.mul(ax, sn)), fp), g.mul(wy, g.scalar("FlameWarp", 2.2))), g.mul(wx, 0.35))
    sw = g.sin(g.mul(fph, 6.283185307), period=6.283185307)
    thr = g.mul(g.noise(g.append(g.div(ax, g.mul(K, 0.02)), g.mul(fph, 0.21)), scale=1.0, levels=2, out_min=-1.0, out_max=1.0), 0.45)
    stripe = g.smooth(-0.55, 0.55, g.add(sw, thr))
    ffw = g.add(g.abs(g.op(E.MaterialExpressionDDX, ("Value",), fph)), g.abs(g.op(E.MaterialExpressionDDY, ("Value",), fph)))
    stripe = g.lerp(0.5, stripe, g.sat(g.sub(1.6, g.mul(ffw, 4.0))))
    cam = g.node(E.MaterialExpressionCameraVectorWS)
    cl = g.node(E.MaterialExpressionTransform, transform_source_type=unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_WORLD,
                transform_type=unreal.MaterialVectorCoordTransform.TRANSFORM_LOCAL)
    g.link(cam, cl, "")
    vy = g.mask(cl, "g")                                       # view component along the length: the curl's light bands swap
    chat = g.sat(g.add(g.mul(vy, -4.0), 0.5))
    flame = g.lerp(stripe, g.sub(1.0, stripe), chat)
    neck = g.smooth(g.scalar("BodyYMax", 0.36), g.add(g.scalar("BodyYMax", 0.36), g.mul(K, 0.01)), by)       # neck / scroll: milder figure
    fstr = g.mul(g.scalar("FlameAmount", 0.55), g.sub(1.0, g.mul(neck, 0.45)))
    mpl_d = g.vector("MapleDark", (0.20, 0.060, 0.016)); mpl_l = g.vector("MapleLight", (0.46, 0.19, 0.055))
    maple = g.lerp(mpl_d, mpl_l, g.lerp(0.45, flame, g.sat(fstr)))
    # colour variation that follows the wood: along the flame for maple, streaky along the grain for spruce (+-6 %)
    mv = g.noise(g.append(g.mul(fph, 0.12), g.div(ax, g.mul(K, 0.05))), scale=1.0, levels=2, out_min=-1.0, out_max=1.0)
    maple = g.mul(maple, g.add(1.0, g.mul(mv, 0.06)))
    sv = g.noise(g.append(g.div(ax, g.mul(K, 0.004)), g.div(by, g.mul(K, 0.15))), scale=1.0, levels=2, out_min=-1.0, out_max=1.0)
    spruce = g.mul(spruce, g.add(1.0, g.mul(sv, 0.07)))
    base = g.lerp(maple, spruce, top)
    # varnish: shaded towards the edges and into the fluting, lighter (worn / sun-faded) in the middle of the bouts; no isotropic blobs
    yc = g.mul(g.add(g.scalar("BodyYMin", 0.0), g.scalar("BodyYMax", 0.36)), 0.5)
    hl = g.mul(g.sub(g.scalar("BodyYMax", 0.36), g.scalar("BodyYMin", 0.0)), 0.5)
    ex = g.div(ax, g.scalar("BodyHalfW", 0.104)); ey = g.div(g.sub(by, yc), hl)
    er = g.sqrt(g.add(g.mul(ex, ex), g.mul(ey, ey)))
    anz = g.abs(nz)
    flute = g.mul(g.smooth(0.97, 0.75, anz), g.smooth(0.2, 0.45, anz))
    edge = g.sat(g.add(g.mul(g.smooth(0.55, 1.05, er), g.sub(1.0, neck)), g.mul(flute, 0.6)))
    base = g.mul(base, g.lerp((1.0, 1.0, 1.0), g.vector("EdgeShade", (0.70, 0.60, 0.55)), g.mul(edge, g.scalar("EdgeAmount", 0.8))))
    base = g.mul(base, g.lerp((1.0, 1.0, 1.0), (1.10, 1.08, 1.04), g.mul(g.smooth(0.6, 0.1, er), g.sub(1.0, neck))))
    base = g.mul(base, g.vector("Tint", (1, 1, 1)))
    # wear (varnish rubbed thin: lighter, more honey) and rosin (as M_MI_Body)
    def wear(name):
        w = g.vector(name, (9.0, 9.0, 0.01))
        d = g.op(E.MaterialExpressionDistance, ("A", "B"), g.append(bx, by), g.mask(w, "rg"))
        return g.sat(g.sub(1.0, g.div(d, g.mask(w, "b"))))
    wz = g.smooth(g.scalar("WearZMin", 9.0), g.add(g.scalar("WearZMin", 9.0), 0.003), bz)
    wn = g.noise(g.mul(g.append(bx, by), 60.0), scale=1.0, levels=3)
    wm = g.mul(g.mul(g.mx(wear("WearA"), wear("WearB")), wz), g.sat(g.add(g.mul(wn, 1.8), -0.5)))
    wm = g.mul(wm, g.scalar("Wear", 0.6))
    base = g.lerp(base, g.mul(base, (1.5, 1.32, 1.05)), wm)
    rb = g.vector("RosinBox", (0.03, 0.0, 0.0)); rxh, ry0, ry1 = g.mask(rb, "r"), g.mask(rb, "g"), g.mask(rb, "b")
    fx = g.sat(g.div(g.sub(rxh, ax), g.mul(rxh, 0.9)))
    fy = g.sat(g.mul(g.mul(g.div(g.sub(by, ry0), g.sub(ry1, ry0)), g.div(g.sub(ry1, by), g.sub(ry1, ry0))), 2.5))
    rn = g.noise(g.append(g.mul(bx, 300.0), g.mul(by, 25.0)), scale=1.0, levels=3)
    rosin = g.mul(g.mul(g.mul(fx, fy), top), g.mul(g.scalar("Rosin", 0.25), g.sat(g.add(g.mul(rn, 1.2), -0.3))))
    # round 3: rosin dust and grime collect round the bridge feet (also breaks up the grazing highlight of the plate's seat correction)
    fc = g.vector("FootC", (0.0136, 0.1676, 0.0))
    fdx = g.sat(g.sub(g.abs(g.sub(ax, g.mask(fc, "r"))), g.mul(K, 0.0055)))
    fdy = g.sat(g.sub(g.abs(g.sub(by, g.mask(fc, "g"))), g.mul(K, 0.0025)))
    fd = g.sqrt(g.add(g.mul(fdx, fdx), g.mul(fdy, fdy)))
    fn_ = g.noise(g.append(g.mul(bx, 900.0), g.mul(by, 900.0)), scale=1.0, levels=2)
    footd = g.mul(g.mul(g.smooth(g.mul(K, g.scalar("FootR", 0.007)), 0.0, fd), top), g.mul(g.scalar("FootDirt", 0.8), g.add(0.6, g.mul(fn_, 0.4))))
    base = g.mul(base, g.lerp((1.0, 1.0, 1.0), (0.80, 0.78, 0.76), g.mul(footd, 0.6)))
    rosin = g.mx(rosin, g.mul(footd, 0.55))
    base = g.lerp(base, (0.42, 0.37, 0.30), rosin)
    # ebony from the Meshy albedo's near-black parts
    alb = g.tex("Albedo", unreal.load_asset("/Engine/EngineResources/WhiteSquareTexture"), ST.SAMPLERTYPE_COLOR, g.uv())
    lum = g.dot((alb, "RGB"), (0.2126, 0.7152, 0.0722))
    eb = g.smooth(g.scalar("EbonyLumHi", 0.045), g.scalar("EbonyLumLo", 0.022), lum)
    eb = g.mul(eb, g.sub(1.0, g.mul(top, g.scalar("EbonyOnTop", 1.0))))  # (EbonyOnTop 1: the top keeps only real holes; set 0 to allow)
    eb_col = g.mul((alb, "RGB"), 0.6)
    base = g.lerp(base, g.lerp((0.012, 0.010, 0.009), eb_col, 0.3), eb)
    g.out(base, MP.MP_BASE_COLOR)
    g.out(g.lerp(g.lerp(g.scalar("BaseRough", 0.42), 0.6, rosin), 0.35, eb), MP.MP_ROUGHNESS)
    g.out(g.lerp(g.scalar("Specular", 0.5), 0.5, eb), MP.MP_SPECULAR)
    cn = g.noise(g.mul(g.append(bx, by), 220.0), scale=1.0, levels=3)
    g.out(g.lerp(g.scalar("ClearCoat", 1.0), 0.5, g.mx(rosin, g.mul(wm, 0.6))), MP.MP_CUSTOM_DATA0)
    coat_r = g.add(g.scalar("CoatRough", 0.06), g.mul(cn, g.scalar("CoatRoughVar", 0.06)))
    g.out(g.lerp(coat_r, 0.32, g.mx(wm, rosin)), MP.MP_CUSTOM_DATA1)
    return g.done()


try:
    M = wood()
    out = {}
    for kind, P in KIND.items():
        KC = kind.capitalize()
        src = unreal.load_asset(f"/Game/Musician/Instruments/Materials/MI_MI_Body_{KC}")
        tex = {}; vec = {}; sc = {}
        try:
            t = MEL_.get_material_instance_texture_parameter_value(src, "Albedo")
            if t: tex["Albedo"] = t
        except Exception as e: log("albedo", e)
        for k in ("RosinBox", "WearA", "WearB"):
            try:
                c = MEL_.get_material_instance_vector_parameter_value(src, k); vec[k] = (c.r, c.g, c.b)
            except Exception as e: log(k, e)
        for k in ("WearZMin",):
            try: sc[k] = MEL_.get_material_instance_scalar_parameter_value(src, k)
            except Exception as e: log(k, e)
        sc.update({k: P[k] for k in ("ZMid", "BodyYMax", "BodyYMin", "BodyHalfW", "K")}); vec["FootC"] = P["FootC"]
        sc.update({k[3:]: float(v) for k, v in os.environ.items() if k.startswith("LK_" ) and k[3:] in ("FlameAmount", "Rosin", "Wear", "CoatRough", "BaseRough")})
        mi = instance(f"{D}/MI_LK_Wood_{KC}", M, sc, vec, tex)
        out[kind] = mi.get_path_name()
        if os.environ.get("LK_ASSIGN") == "1":
            sm = unreal.load_asset(f"/Game/Musician/Instruments/SM_{KC}")
            for i, s in enumerate(sm.static_materials):
                if str(s.material_slot_name).endswith("_Body"):
                    log("instrument slot", KC, i, "was", s.material_interface.get_path_name() if s.material_interface else None)
                    sm.set_material(i, mi)
            EAL.save_asset(sm.get_path_name(), only_if_is_dirty=False)
    log("LOOK INSTRUMENTS OK", out)
except Exception:
    log("LOOK INSTRUMENTS FAILED", traceback.format_exc())
