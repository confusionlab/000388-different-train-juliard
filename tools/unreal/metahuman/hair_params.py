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
