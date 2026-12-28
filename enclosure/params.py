"""Every dimension of the enclosure, in millimetres. The other scripts read them from here.

Coordinates: X to the right, Y to the back (the user sits at -Y), Z up. Z = 0 is the cover's rim, where the base
meets it; the base goes on down to Z = -BASE_DROP and the rubber feet stand below that.

The layout: a low case with a flat top. The 18650 cell lies along X at the front, the two boards stand behind
it with their USB-C sockets in the back wall (the cables leave away from the user): the ESP32 on the left, for
flashing, the TP4056 on the right, for charging. Over the boards, in one row along X, are the screen (left, over the
ESP32) and the knob (right, its encoder over the TP4056).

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


# ---- Outer shape ----
PLAN_A = 41.5          # half the width (X): the plan is the superellipse |x/A|^N + |y/B|^N = 1
PLAN_B = 28.0          # half the depth (Y)
PLAN_N = 8.0           # 2 - an ellipse, larger - closer to a rectangle; the curve stays curvature-continuous
PLAN_SAMPLES = 96      # points of the periodic fit spline that carries the plan
TOP_Z = 24.0           # the flat top
TOP_CHAMFER = 2.5      # 45° chamfer round the top: the cover prints top down, so its edge must not overhang
WALL = 2.0             # skin of the cover
CLEAR = 0.25           # gap between the base's lip and the cover's wall

# ---- Screen and knob: one row along X over the boards ----
ROW_Y = 5.25           # the window's and the knob's centres along Y

# ---- Knob and encoder (KY-040: EC11 with an M7x0.75 threaded bushing, D shaft 6 mm) ----
KNOB_X = 18.0
KNOB_Y = ROW_Y
BUSHING_HOLE_D = 7.4   # M7 bushing; the nut and washer sit on the top, hidden under the knob
ENC_PCB = Box(19.0, 26.5, 1.6)        # KY-040 board: across, along (its pin header at one end of the length)
ENC_BODY = Box(12.6, 13.4, 6.6)       # EC11 body under the panel
ENC_AXIS_DY = -4.0     # the encoder's axis from the board's centre along its length (the header end is +)
ENC_HEADER_DIR = (-1.0, 0.0)  # where the pin header points: towards the screen, away from the walls
ENC_HEADER_LEN = 7.0   # the bent pin header with soldered wires, beyond the board's edge

KNOB_D = 28.5          # knob
KNOB_H = 19.5
KNOB_GAP = 1.0         # the knob's bottom above the top
NUT_RECESS_D = 15.0    # under the knob: room for the nut, the washer and the bushing's end
NUT_RECESS_H = 4.5
KNOB_DISH = 1.2        # finger dish in the knob's top
KNOB_FLUTES = 24       # grip grooves round the knob
SHAFT_D = 6.0          # encoder shaft: a plain round one (this encoder has no D flat)
SHAFT_LEN = 12.5       # how deep the shaft can go into the knob
SHAFT_FIT = 0.0        # radial play of the bore: none. A round shaft has nothing to drive the knob but friction, and a
                       # printed hole comes out 0.1-0.2 mm under size, so a nominal 6.0 bore is a press fit

# ---- Screen (0.96" OLED SSD1306 128x64, I2C, 4 pins), flat under the top; its pin header to the back ----
SCREEN_X = -15.0       # the window's centre
SCREEN_Y = ROW_Y
# The screen's sizes come from a holder printed and tried with the module (along = towards the pin header, i.e.
# to the back; offsets are from the board's centre).
WINDOW_W = 24.86       # through the top (the visible area is 21.7 x 10.9)
WINDOW_H = 14.41
WINDOW_R = 1.0
WINDOW_CHAMFER = 0.6   # outward bevel of the window (the bezel round it is WALL - GLASS_POCKET_DEPTH thick)
OLED_AA_DY = -2.78     # the window's centre from the board's centre
OLED_PCB = Box(28.4, 30.85, 1.2)     # the board (the holder's pocket for it is 28.62 x 31.05)
OLED_GLASS = Box(26.7, 19.26, 1.26)  # the panel's glass
OLED_GLASS_DY = -0.9   # the glass's centre (its top edge 0.1 mm inside the recess's top edge)
GLASS_POCKET = (26.82, 22.93)  # a recess in the top's inner face for the glass and the bend of its ribbon
GLASS_POCKET_DY = -2.64
GLASS_POCKET_DEPTH = 0.95
OLED_HOLES = (21.75, 23.3)  # the board's 4 mounting holes, centre to centre: across, along
OLED_HOLES_DY = -0.78
PIN_D = 1.8            # 4 guide pins through the board's holes; melt their tips with a soldering iron or glue them
PIN_H = 3.5            # from the top's inner face: the board's back is 1.5 mm from it, so 2 mm stick out
PIN_TIP = 0.4          # chamfer of the pins' tips
OLED_STACK = 4.5       # depth under the top's inner face: glass, board, parts on its back
OLED_HEADER = (6.0, 9.0)  # the pin header's strip along the board's back edge and how deep its wires go

# ---- Boards, fixed in the cover: they lie flat, lengthwise along Y, their USB-C sockets in the back wall ----
ESP_PCB = Box(25.5, 18.0, 1.0)        # Waveshare ESP32-C6-Zero: length (socket end), width, thickness
TP_PCB = Box(28.0, 17.6, 1.6)         # TP4056 with protection, USB-C version
# The boards' centres along X: the ESP32 as far left as the back-left screw boss lets it (1 mm off it), the TP4056
# under the encoder. The floor between them is free for the vent slots and the wires.
ESP_X = -20.0
TP_X = 16.0
USB_OVERHANG = 0.9     # the socket sticks out past the board's edge
USB_H = 3.2            # socket height above the board
BOARD_LIFT = 0.0       # the boards' bottom above the level of the bosses' bottoms (BASE_T)
BOARD_PARTS_H = 4.0    # parts and wires above the board
USB_OPEN = ("esp", "tp")   # the boards whose USB-C socket gets an opening: flashing and charging
# The opening fits the socket (8.94 x 3.26) with 0.3 mm round it. The socket's mouth is 0.3 mm behind a 2 mm wall,
# so a plug's overmould would stop 2.3 mm short of the 6.6 mm it needs; a recess from outside lets it in to 0.9 mm
# of the mouth. The old opening was one 13 x 7.5 hole for the overmould: it fitted every plug but looked too big.
USB_CUT_W = 9.6
USB_CUT_H = 4.0
USB_RECESS = (12.5, 7.0, 1.4)   # for the plug's overmould (about 12 x 6.5): width, height, depth from outside
VENT = (11.0, 1.6)     # slots in the base under the boards (the TP4056 warms up while charging): along X, along Y
# 45° slots through the cover's walls and the base plate, so the air goes through the case. None in front (the cell is
# right behind the wall) or in the top (dust and drops). They print without support.
# Each group: its name, the wall, where the first slot's centre line starts (X or Y along the wall and Z; on the base Y
# and X), how far it drops from there, which way it runs meanwhile (+1 towards +X or +Y; all look like "/" from outside
# the walls) and how many slots.
VENT_SLOT = (1.6, 4.5)     # a slot's width and the step between the slots along the wall
VENT_GROUPS: tuple[tuple[str, str, float, float, float, int, int], ...] = (
    ("back wall", "back", -17.5, 15.5, 9.0, 1, 4),         # between the sockets: 1.5 mm off a recess, 0.8 off a rib
    ("left wall", "left", 1.9, 14.0, 6.0, 1, 3),           # between the screw bosses
    ("over the ESP32's USB", "back", -26.5, 15.5, 4.7, 1, 2),
    ("over the charging USB", "back", 8.4, 15.5, 4.1, 1, 5),   # 1.5 mm over its recess, up to the right screw boss
    ("right wall", "right", 7.35, 18.9, 4.7, -1, 3),       # over the switch and its rails
    ("base", "base", 0.0, 2.6, 9.0, 1, 4),                 # between the boards, where nothing covers them
)

# ---- Battery: a bare 18650 cell, lying along X at the front ----
# It is fixed in the cover, under two pads of the top. The first base was a plate that carried the cell between two
# contact plates; the sizes of that bay stay here because the cover's ribs were optimised round it (S.keepouts).
CELL_D = 18.6          # 18650: 18.0-18.5 mm across, plus play
CELL_LEN = 65.5        # an unprotected cell with a button top; a protected one is 67-70 mm: measure yours
CELL_SINK = 0.6        # the cell's bottom below the level of the bosses' bottoms (BASE_T)
CELL_Y = -PLAN_B + WALL + CLEAR + CELL_D / 2 + 0.2 + 0.6   # the cell's axis: as far forward as the plate lets it
GAP_POS = 1.5          # the + plate's face to the cell's end (its dimple and the cell's button fill it)
GAP_NEG = 4.0          # the - plate's face to the cell's end: its spring, compressed
CONTACT = (12.0, 12.0, 0.5)   # a contact plate: width, height under its solder tab, thickness
CONTACT_TAB = 4.0      # the solder tab above the plate and the wire on it
CONTACT_SLOT = 1.0     # the slot the plate drops into
CONTACT_LIP = 0.8      # the lips in front of the plate's edges (they hold it in the slot)
END_WALL = 1.2         # the end block behind the slot (the cover's wall stands right behind it)
END_BLOCK_W = 14.0     # the end block along Y
SADDLE_X = 20.0        # the cover's pads' centres from the middle
CELL_PAD = (6.0, 8.0, 0.6)    # the pads under the top over the cell: along X, along Y, gap to the cell

# ---- Power switch (SS12D00 mini slide switch) on the right wall ----
SWITCH_Y = 10.25
SWITCH_Z = 9.5
SWITCH_BODY = (8.7, 3.8, 3.7)          # along Y, into the case (X), along Z
SWITCH_SLOT = (4.4, 2.4)               # lever travel 2 mm + lever 1.5 mm + play
SWITCH_RAIL_T = 1.2                    # two rails either side of the body on the inner wall (a drop of glue holds it)

# ---- Base and screws ----
# The base is a tray that continues the cover's walls down. The first base, a flat plate inside the cover's rim, did
# not close: the wiring under the boards stood 3-5 mm in its way. The cover is the same for both.
BASE_T = 2.4           # the floor; the cover's bosses end this far above its rim (they were made for the plate)
BASE_DROP = 6.0        # the walls' height: the floor is this much lower than the plate was
BASE_CHAMFER = 1.0     # round the bottom
LIP_T = 1.2            # a lip inside the cover's rim keeps the two halves in line
LIP_CHAMFER = 0.5      # its lead-in
LIP_NOTCH = 1.5        # no lip behind the boards (their USB ends are 0.3 mm from the wall): this much past each side
POST_D = 9.8           # posts from the floor to the cover's bosses
POST_GAP = 0.15        # the lip and the posts stop this short of the bosses, so the rims meet first
SCREW_SEAT = 0.5       # the screws' heads sit this far below the rim, at the end of a bore from the bottom: M3x8 and
                       # M3x10 fit as they did with the plate
SCREW_BORE_D = 7.4     # the bore for the head and the hex key
# The base is held by 4 countersunk M3 screws from below (ISO 10642, M3x8 or M3x10) in brass heat-set inserts
# pressed into the cover's bosses: M3 x 5.7 with a 4.6 mm knurl, the common size (Ruthex, CNC Kitchen and the like).
# The bosses stand at the side walls, behind the cell's end blocks and at the back corners.
SCREWS: tuple[tuple[float, float], ...] = ((-35.5, -2.0), (35.5, -2.0), (-34.0, 21.0), (34.0, 21.0))
SCREW_HEAD_GAP = 0.2   # the countersink is the head's diameter plus this on each side
BOSS_D = 8.0           # 2 mm of plastic round the insert's hole
INSERT = (4.6, 5.7)    # the insert's knurl diameter and length
INSERT_HOLE_D = 4.0    # the hole the insert makers give for it
INSERT_DEPTH = 7.0     # the insert's length and room for the plastic it pushes ahead of it
INSERT_CHAMFER = 0.5   # lead-in at the hole's mouth; it also takes the plastic pushed back up
SCREW_CLEAR_D = 3.4    # beyond the insert, room for the end of a longer screw
SCREW_DEPTH = 11.0     # its full width from the boss's bottom (an M3x10 reaches 7.8, an M3x12 9.8)
CSINK_D = 6.6
FEET: tuple[tuple[float, float], ...] = ((-30.0, -20.5), (30.0, -20.5), (-31.0, 12.0), (31.0, 12.0))
FOOT_D = 8.6           # recesses for 8 mm self-adhesive rubber bumpers
FOOT_DEPTH = 0.8
