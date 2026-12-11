"""Every dimension of the enclosure, in millimetres. The other scripts read them from here.

Coordinates: X to the right, Y to the back (the user sits at -Y), Z up. Z = 0 is the bottom of the base plate
and of the cover's rim; the rubber feet stand below it.

The module sizes are typical ones. Measure your modules with calipers and change the numbers here before
printing: boards of the same name differ by a millimetre or two from seller to seller.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Box:
    """A part as a box: size along X, Y, Z and the centre of its bottom face."""
    sx: float
    sy: float
    sz: float
    cx: float = 0.0
    cy: float = 0.0
    z0: float = 0.0


# ---- Outer shape (surface model) ----
PLAN_A = 53.0          # half the width (X): the plan is the superellipse |x/A|^N + |y/B|^N = 1
PLAN_B = 40.5          # half the depth (Y)
PLAN_N = 4.5           # 2 - an ellipse, larger - closer to a rectangle; the curve stays curvature-continuous
PLAN_SAMPLES = 64      # points of the periodic fit spline that carries the plan

# The top surface along the middle (X = 0) is built from slopes: a nearly flat deck in front (the knob), a flat
# facet at FACET_ANGLE (the screen), a flat top at the back. Between them the slope changes along a quintic, so the
# profile is curvature-continuous (G2) and so is the top surface. The CAD model takes it as a fit spline through
# points every PROFILE_STEP mm, from PROFILE_OVERRUN mm before the plan to as far behind it.
DECK_Z = 21.2          # height of the top at the front wall (Y = -PLAN_B), before the edge blend
DECK_ANGLE = 3.0       # degrees, rising towards the back
FACET_ANGLE = 35.0     # the screen's facet
FACET_Y = (5.0, 23.0)  # where the facet is straight
BLEND_LOW = 10.0       # deck -> facet
BLEND_HIGH = 12.0      # facet -> top
PROFILE_STEP = 2.0
PROFILE_OVERRUN = 6.0
CROWN = 2.5            # the top is this much lower at X = +-CROWN_X than in the middle (a loft through 3 profiles)
CROWN_X = 60.0         # the side profiles of the loft are this far from the middle, outside the plan
TOP_FILLET = 6.5       # the blend between the walls and the top
RIM_CHAMFER = 0.6      # outer edge of the rim, against the elephant's foot of the first layers

WALL = 2.0             # skin of the cover (the shell is made inwards)
CLEAR = 0.25           # gap between the base plate and the cover's wall

# ---- Knob and encoder (KY-040: EC11 with an M7x0.75 threaded bushing, D shaft 6 mm) ----
KNOB_X = 0.0
KNOB_Y = -16.4
SEAT_Z = 20.4          # floor of the knob well: the encoder's nut sits on it
WELL_D = 31.0          # the well around the knob (the knob's skirt hides the nut)
WELL_FILLET = 1.5
BUSHING_HOLE_D = 7.4   # M7 bushing
ENC_PCB = Box(19.0, 26.5, 1.6)        # KY-040 board; its pin header points to +Y
ENC_BODY = Box(12.6, 13.4, 6.6)       # EC11 body under the panel
ENC_AXIS_DY = -4.0     # the encoder's axis from the board's centre, along Y (the header end is +Y)
ENC_HEADER_LEN = 7.0   # the bent pin header with soldered wires, beyond the board's +Y edge

KNOB_D = 28.5          # knob
KNOB_H = 19.5
KNOB_GAP = 1.0         # the knob's bottom above the well floor
NUT_RECESS_D = 15.0    # under the knob: room for the nut, the washer and the bushing's end
NUT_RECESS_H = 4.5
KNOB_DISH = 1.2        # finger dish in the knob's top
KNOB_FLUTES = 24       # grip grooves round the knob
SHAFT_D = 6.0          # encoder shaft
SHAFT_FLAT = 4.5       # across the flat of a D shaft
SHAFT_LEN = 12.5       # how deep the shaft can go into the knob
SHAFT_FIT = 0.15       # radial play of the bore

# ---- Screen (0.96" OLED SSD1306 128x64, I2C, 4 pins) ----
SCREEN_Y = 15.0        # the window's centre along Y at X = 0 (on the slope)
POCKET_W = 38.0        # the flat bezel pocket cut into the slope
POCKET_H = 28.0
POCKET_R = 5.0
POCKET_DEPTH = 1.2     # floor of the pocket below the surface, at its centre
# The screen's sizes come from a holder printed and tried with the module (along = up the slope, the pin header's
# side is +; offsets are from the board's centre).
WINDOW_W = 24.86       # through the bezel (the visible area is 21.7 x 10.9)
WINDOW_H = 14.41
WINDOW_R = 1.0
WINDOW_CHAMFER = 0.6   # outward bevel of the window (the bezel round it is WALL - GLASS_POCKET_DEPTH thick)
OLED_AA_DY = -2.78     # the window's centre from the board's centre
OLED_PCB = Box(28.4, 30.85, 1.2)     # the board (the holder's pocket for it is 28.62 x 31.05)
OLED_GLASS = Box(26.7, 19.26, 1.26)  # the panel's glass
OLED_GLASS_DY = -0.9   # the glass's centre (its top edge 0.1 mm inside the recess's top edge)
GLASS_POCKET = (26.82, 22.93)  # a recess in the bezel's inner face for the glass and the bend of its ribbon
GLASS_POCKET_DY = -2.64
GLASS_POCKET_DEPTH = 0.95
OLED_HOLES = (21.75, 23.3)  # the board's 4 mounting holes, centre to centre: across, along
OLED_HOLES_DY = -0.78
PIN_D = 1.8            # 4 guide pins through the board's holes; melt their tips with a soldering iron or glue them
PIN_H = 3.5            # from the bezel's inner face: the board's back is 1.5 mm from it, so 2 mm stick out
PIN_TIP = 0.4          # chamfer of the pins' tips
OLED_STACK = 4.5       # depth behind the inner face of the bezel: glass, board, parts on its back
OLED_HEADER = (6.0, 9.0)  # the pin header's strip along the board's top edge and how deep its wires go

# ---- Boards on the base plate: they lie flat, their USB-C sockets in the side walls ----
ESP_PCB = Box(25.5, 18.0, 1.0)        # Waveshare ESP32-C6-Zero; its USB-C faces -X (left wall)
TP_PCB = Box(28.0, 17.6, 1.6)         # TP4056 with protection, USB-C version; its socket faces +X (right wall)
USB_OVERHANG = 0.9     # the socket sticks out past the board's edge
USB_H = 3.2            # socket height above the board
BOARD_Y = -16.0        # both boards' centre along Y (the side walls are straight enough here for their corners)
BOARD_LIFT = 3.0       # the boards' bottom above the base plate (a platform: the USB openings move up)
BOARD_PARTS_H = 4.0    # parts and wires above the board
USB_CUT_W = 13.0       # opening in the wall for a USB-C plug (the plug's overmould is about 12 x 6.5)
USB_CUT_H = 7.5
BOARD_FIT = 0.3        # play round a board in its seat
SEAT_RING_T = 1.6      # the seat: a ring under the board's edge, BOARD_LIFT high, with a lip round it
SEAT_LEDGE = 1.0       # how far the ring reaches under the board
SEAT_LIP = 1.0
VENT = (1.6, 11.0)     # slots in the base under the boards (the TP4056 warms up while charging)

# ---- Battery: a 1x18650 holder ----
HOLDER = Box(78.5, 21.5, 20.5, 0.0, 22.0)   # the holder with the cell in it; cy - its centre along Y
CRADLE_WALL = 1.6
CRADLE_H = 7.0
HOLDER_SINK = 0.8      # the holder sits in a pocket of the base plate this deep
TIE_SLOT = (4.2, 2.2)  # slots for a cable tie around the holder

# ---- Power switch (SS12D00 mini slide switch) on the right wall ----
SWITCH_Y = 3.0
SWITCH_Z = 11.0
SWITCH_BODY = (8.7, 3.8, 3.7)          # along Y, into the case (X), along Z
SWITCH_SLOT = (4.4, 2.4)               # lever travel 2 mm + lever 1.5 mm + play
SWITCH_FRAME_T = 1.2                   # a frame round the body on the inner wall (a drop of glue holds it)

# ---- Base plate and screws ----
BASE_T = 2.4
BASE_CHAMFER = 0.5
# The base is held by 4 countersunk M3 screws from below (ISO 10642, M3x8 or M3x10) in brass heat-set inserts
# pressed into the cover's bosses: M3 x 5.7 with a 4.6 mm knurl, the common size (Ruthex, CNC Kitchen and the like)
SCREWS: tuple[tuple[float, float], ...] = ((-19.0, -34.2), (19.0, -34.2), (-46.6, 15.0), (46.6, 15.0))
SCREW_HEAD_GAP = 0.2   # the countersink is the head's diameter plus this on each side
BOSS_D = 8.0           # 2 mm of plastic round the insert's hole
INSERT = (4.6, 5.7)    # the insert's knurl diameter and length
INSERT_HOLE_D = 4.0    # the hole the insert makers give for it
INSERT_DEPTH = 7.0     # the insert's length and room for the plastic it pushes ahead of it
INSERT_CHAMFER = 0.5   # lead-in at the hole's mouth; it also takes the plastic pushed back up
SCREW_CLEAR_D = 3.4    # beyond the insert, room for the end of a longer screw
SCREW_DEPTH = 11.0     # its full width from the boss's bottom, then a 90° cone (an M3x10 reaches 7.8, an M3x12 9.8)
CSINK_D = 6.6
FEET: tuple[tuple[float, float], ...] = ((-35.0, -30.5), (35.0, -30.5), (-35.0, 31.0), (35.0, 31.0))
FOOT_D = 8.6           # recesses for 8 mm self-adhesive rubber bumpers
FOOT_DEPTH = 0.8
