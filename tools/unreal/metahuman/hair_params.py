"""Parameters shared by the groom generator (venv Python) and the Blender scripts (hat, render). Pure Python, metres, Blender world space
of T:/unreal/metahuman/body/cellist_B_mh_head.fbx (character faces -Y, her left = +X, Z up)."""

# --- hair mask (from the scan-like mesh's texture on the B head's skin)
MASK_LUM = 0.30          # darker than this = hair
MASK_ZMIN = 1.268        # nothing below this height (collar)
HAIRLINE_LO, HAIRLINE_HI = 0.36, 0.60     # smoothed mask value where the root density starts / is full (soft hairline)

SCALP_TINT = (0.80, 0.76, 0.74)    # QA renders: scalp colour = face skin tone * this

# --- centre part
PART_OFFSET = 0.000      # x offset of the part from the mid plane
PART_END_Y = -0.055      # the part fades out here (crown), world y
PART_FALLOFF = 0.016     # sideways combing decays with this distance from the part
PART_PUSH = 1.1          # strength of the sideways term against the flow
PART_GAP = 0.0009        # half width of the thinned root zone on the part (scalp faintly visible)

# --- bun (the sheet is the authority for its size: about 8 cm across, 6 cm deep, centre at mouth height)
BUN_CENTRE = (0.0087, -0.010, 1.292)
SINK_R = 0.020           # sleek hair ends under the bun inside this radius around the bun's foot on the scalp
BUN_R1, BUN_R2 = 0.0262, 0.0165     # coil radius of the first ring (against the head) and of the second, smaller turn on top
BUN_TUBE1, BUN_TUBE2 = 0.0155, 0.0118   # rope radius
BUN_TURNS = 2.45 
BUN_H1, BUN_H2 = 0.0150, 0.0345     # height of the rope centre above the foot for the first ring / the top turn
BUN_TWIST_PITCH = 0.12   # one rope twist per this centre line length
BUN_THETA0 = 1.5         # where the rope leaves the foot (angle about the bun axis, 0 = up)
BUN_DIR = 1.0            # +1 / -1: winding direction

# --- counts
N_GUIDES = 4500
N_SLEEK = 80000
N_BUN = 20000
N_BABY = 2600 
N_FLY = 1250
N_BUN_STRAY = 260
N_UE_GUIDES_SLEEK, N_UE_GUIDES_BUN, N_UE_GUIDES_FLY = 1300, 350, 60   # curves flagged groom_guide = 1
WISPS_SIDEBURN, SINGLES_SIDEBURN = 3, 14
WISPS_BEHIND_EAR, SINGLES_BEHIND_EAR = 3, 12

# --- sleek layer
THICK_K = 0.022          # layer thickness = THICK_K * |grad u| (hair cross-section per scalp area / packing)
THICK_MIN, THICK_MAX, THICK_MAX_BUN = 0.0005, 0.0038, 0.0085
CLUMP_LO, CLUMP_HI = 0.10, 0.50 # how far a child keeps its root offset from its guide (small = tight clump)
FRIZZ = 0.00035          # sideways noise amplitude (m)
STRAY_FRAC = 0.05        # crossing hairs

# --- widths (cm, Unreal's groom_width)
W_ROOT, W_TIP = 0.0080, 0.0030
W_FINE_ROOT, W_FINE_TIP = 0.0055, 0.0020

# --- hat (pillbox + rose). Frame: origin = centre of the bottom rim plane, axis = hat up.
HAT_CENTRE = (0.0087, -0.105, 1.452)      # refined by bl_hair_hat.py (drops it onto the head); see cellist_hat.json for the final values
HAT_TILT_FWD_DEG = 1.5 # extra tilt on top of the fitted resting plane: front edge lower
HAT_TILT_SIDE_DEG = 3.0                   # her-left side lower (sheet close-up)
HAT_RX, HAT_RY = 0.0675, 0.0695 # half width (x) / half depth (y) of the bottom rim
HAT_HEIGHT = 0.042 
HAT_FRONT_GAP = 0.022 # front edge of the rim sits this far behind the front hairline
HAT_SHIFT_X = 0.0
HAT_SINK_Q = 0.85 # the rim plane sits at this quantile of the scalp heights under the rim (higher = lower gaps, more conform)
HAT_HAIR_GAP = 0.0022                     # rim rests this far above the scalp (flattened hair)
HAT_TAPER = 0.93                          # top radius / bottom radius
HAIR_UNDER_HAT_MAX = 0.0018               # the sleek layer stays within this height above the scalp under the hat
HAT_RIM_DROP = 0.008                      # the felt rim may dip this far below its plane to follow the head (sides)
ROSE_XY = (0.021, 0.030)                  # rose centre on the crown, hat-local (x = her left, y = back)
ROSE_TILT_DEG = 14.0                      # the rose leans outwards (back-left)
PART_DENSITY_BOOST = 1.0                  # extra root density next to the part (x this at the part, fading over 1.5 cm)
MASK_SMOOTH = 8                           # smoothing passes of the scan-derived hair mask (the scan's hairline is jagged)
BABY_LIFT = (0.02, 0.16)                  # baby hair tip lift as a fraction of its length
BABY_WILD = 0.05                          # fraction of baby hairs with a random direction
SCALP_UNDERCOAT = 0.78                    # QA shader: how strongly the haired scalp is darkened (0 = bare skin tone)
SCALP_UNDERCOAT_COL = (0.035, 0.028, 0.024)
PART_WOBBLE = (0.0019, 95.0, 0.0011, 230.0)   # part line: amplitude (m) / spatial frequency (rad per m) of two sine terms
CLUMP_HEIGHT = (0.72, 1.12)               # per-clump layer height factor (ridges between comb streaks)

# --- per-player styles for hair_quiff.py (the other players; the cellist's values above are hers only). Metres unless noted.
# Frame: Blender world space of body/<player>_built_face.fbx (faces -Y, his left = +X, Z up), relative to the eye midpoint E.
STYLES = {
    "violin_right": {
        "desc": "brown-blond curly textured quiff on top (7-12 cm, swept up and back, leaning to his right), clipper-faded short sides and back",
        # hair mask from the source model's colour over the scalp (shell colour): hair = red < MASK_R and blue/red < MASK_BR
        "MASK_R": 0.86, "MASK_BR": 0.70, "MASK_SMOOTH": 6, "HAIRLINE": (0.30, 0.62),
        "EAR_Y": 0.075, "FRONT_Y": 0.055, "FRONT_Z": 0.06, "BACK_TOP_Z": 0.06, "SIDEBURN_Z": -0.025, "NAPE_Z": -0.105,     # mask limits rel. to E (sideburn bottom in front of the ears, nape)
        # zones: top where the source's hair shell is thicker than TOP_SHELL (soft over the range), sides elsewhere
        "TOP_SHELL": (0.010, 0.026), "TOP_ZMIN": 0.035,       # top zone not below E.z + TOP_ZMIN
        "N_TOP": 42000, "N_SIDE": 70000, "N_GUIDES_TOP": 450, "N_STRAY": 1500,
        # side fade: length = SIDE_LEN[0] at SIDE_Z[0] (nape / above the ears, rel. to E.z) .. SIDE_LEN[1] at SIDE_Z[1]
        "SIDE_LEN": (0.0035, 0.016), "SIDE_Z": (-0.085, 0.045), "SIDE_LIFT_DEG": (28, 6), "SIDE_FLOW": (0.0, 0.55, -1.0),
        # top: length range, start angle from the normal (front / back), envelope = source shell * layer (LAYER range) + ENV_PAD
        "TOP_LEN": (0.10, 0.16), "TOP_LEN_K": 2.6, "TOP_LEN_B": 0.04,   # guide length = K * shell at the root + B, clipped
        "TOP_ANGLE_DEG": (8, 55), "LAYER": (0.35, 1.0), "ENV_PAD": 0.010, "ENV_SCALE": 1.45,
        "TOP_FLOW": (-0.22, 1.0, 0.0), "TOP_BACK_DROP": 0.0,    # flow: back and a little to his right; behind the crown it turns down
        # curls: helix radius / wavelength per clump (top), ramp from the root, child jitter; clump tightening towards the tip
        "CURL_R": (0.009, 0.015), "CURL_LAMBDA": (0.048, 0.068), "CURL_RAMP": 0.012, "CURL_JIT": 0.12, "CURL_PHASE_JIT": 0.2, "FRONT_UP": 1.0,
        "CLUMP_TIP": 0.8, "FRIZZ": 0.0003, "SIDE_WAVE": 0.0003,
        "CV_TOP": 30, "CV_SIDE": 5,
        "W_ROOT": 0.0075, "W_TIP": 0.0025,
        # QA shader (Blender Principled Hair, melanin parametrisation) and the Unreal MI_Hair values (look/<p>_hair_look.json)
        "QA_MELANIN": 0.22, "QA_REDNESS": 0.15, "SIDE_MELANIN": 0.55,
        "UE_HAIR": {"hairMelanin": 0.45, "hairRedness": 0.06, "HairRoughness": 0.38, "RoughnessOverall": 0.5,
                    "MelaninVariationFine": 0.45, "MelaninVariationRough": 0.3, "Desat": 0.2},
    },
    # hair_fringe.py (straight hair). Angles: azimuth about a vertical axis through E + (0, AZ_CENTRE_Y), 0 = front, 90 = the ear,
    # 180 = the back; tables are (|azimuth| deg, z rel. to E.z) pairs, linearly interpolated (symmetric left/right unless *_ASYM).
    "violin_left": {
        "desc": "dark-brown straight hair, soft centre-left part, curtain fringe falling to both sides in broad soft ribbon pieces (forehead visible in a narrow "
                "inverted V at the part), volume on top, full sides (temples covered, sideburn to mid-ear, hair over the ear top), soft nape taper",
        "MASK_LUM": 0.42, "MASK_SMOOTH": 6, "HAIRLINE": (0.30, 0.62), "AZ_CENTRE_Y": 0.09,
        # roots: scalp above this line (and dark in the source's nearest colour, holes filled ROOT_FILL above the line)
        "ROOT_Z": [(0, 0.080), (20, 0.076), (32, 0.066), (40, 0.052), (44, 0.025), (48, -0.008), (52, -0.020), (62, -0.022), (65, 0.032),
                   (116, 0.034), (122, 0.000), (130, -0.040), (145, -0.072), (165, -0.088), (180, -0.092)],
        "ROOT_FILL": 0.004,
        # strand ends: a strand stops when it drops below this line (fringe tips, over the ears, nape); END_TAPER = per-guide jitter (m)
        "END_Z": [(0, 0.062), (2, 0.054), (5, 0.042), (9, 0.035), (14, 0.030), (20, 0.025), (28, 0.019), (36, 0.015), (44, 0.007), (50, -0.010), (58, -0.020), (63, -0.012), (68, 0.004), (100, 0.005), (110, 0.000), (118, -0.022), (128, -0.055), (142, -0.078), (152, -0.098),
                  (165, -0.110), (180, -0.116)],
        "TUCK": (0.35, 0.045, 135),   # envelope factor at the cut line, rising to 1 over this height above it, only where |azimuth| < this
        "END_ASYM": 0.0,          # + lowers the fringe on the sweep side (his right, -X) by this at the front, fading to 0 at 90 deg
        "END_TAPER": (-0.016, 0.010), "MIN_LEN": 0.012, "MAX_LEN": 0.26, "STEP": 0.003,
        # combing: away from the whorl (crown) horizontally, split at the part (his left of the mid plane), swept to his right in front
        "WHORL": (0.012, 0.135), "PART_X": 0.010, "PART_PUSH": 0.45, "PART_FALLOFF": 0.015, "SWEEP": 0.05, "CURTAIN": 0.05, "CURTAIN_GROW": (0.10, 0.02, 0.06, 0.04), "CURTAIN_FALL": 0.04, "FWD": 0.8, "TEMPLE_X": (0.056, 0.072), "TEMPLE_ZTOP": 0.065, "TEMPLE_BACK": 2.0, "TEMPLE_DOWN": 0.4, "PART_FRONT": 0.1, "PART_Y": (0.03, 0.08),
        "K_FLOW": 0.20, "G_BASE": 0.02, "G_LEN": 1.6, "LIFT_DEG": (55, 72),   # lift from the normal at the root: top / sides+back
        # envelope: strands stay below shell * ENV_SCALE + ENV_PAD (the source's outer surface), layer per guide
        "ENV_SCALE": 1.05, "ENV_FRONT": 1.40, "FRONT_ZONE": (0.01, 0.08), "LIFT_FRONT_DEG": 22, "FLOOR": (0.25, 0.55), "FLOOR_TOP": 0.55, "TOP_ADD": 0.007, "TEMPLE_ENV": 0.7, "SIDE_ENV": (1.0, 52, 66, 120, 145, 0.04), "TOP_Z": (0.07, 0.13), "ENV_PAD": 0.006, "LAYER": (0.45, 1.0), "CLEAR": 0.0008,
        "N_GUIDES": 5000, "N_HAIR": 100000, "N_STRAY": 1500, "CV": 18,
        "CLUMP_TIP": (0.35, 0.65), "CLUMP_FRONT": 0.5, "CLUMP_EXP_FRONT": 1.6, "CLUMP_KEEP_FRONT": 0.3, "N_LOCKS": 18, "LOCK_STRENGTH": (0.45, 0.75), "LOCK_EXP": 1.3, "LOCK_TRIM": (0.82, 1.0), "CURL_OUT": 0.015, "LOCK_KEEP": 0.28, "LOCK_ROUND": 0.30, "LOCK_SIDE": True, "LOCK_EVEN": True, "N_CLUMPS": 900, "TRIM": (0.88, 1.0), "FRINGE_TRIM": (0.86, 1.0),
        "WAVE_A": (0.0008, 0.0022), "WAVE_LAMBDA": (0.05, 0.09), "FRIZZ": 0.00025,
        "W_ROOT": 0.0070, "W_TIP": 0.0025,
        "QA_MELANIN": 0.70, "QA_REDNESS": 0.05,
        "UE_HAIR": {"hairMelanin": 0.70, "hairRedness": 0.05, "HairRoughness": 0.36, "RoughnessOverall": 0.5,
                    "MelaninVariationFine": 0.35, "MelaninVariationRough": 0.25, "Desat": 0.2},
    },
}
