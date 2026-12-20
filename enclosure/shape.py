"""Geometry shared by the CAD script and the topology optimisation: the plan curve, the top and where every module
sits. The CAD model is built from these functions, so both agree."""
from dataclasses import dataclass
import math

import numpy as np
from numpy.typing import NDArray

import params as P

Vec3 = tuple[float, float, float]
FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]


# ---- Plan ----

def plan_points(inset: float = 0.0, samples: int = P.PLAN_SAMPLES) -> list[tuple[float, float]]:
    """Points of the plan superellipse, moved `inset` mm inwards along the normal, counter-clockwise."""
    t = np.linspace(0.0, 2.0 * math.pi, samples, endpoint=False)
    c, s = np.cos(t), np.sin(t)
    e = 2.0 / P.PLAN_N
    x = P.PLAN_A * np.sign(c) * np.abs(c) ** e
    y = P.PLAN_B * np.sign(s) * np.abs(s) ** e
    if inset:
        # the gradient of |x/A|^N + |y/B|^N points outwards
        gx = np.sign(x) * np.abs(x / P.PLAN_A) ** (P.PLAN_N - 1) / P.PLAN_A
        gy = np.sign(y) * np.abs(y / P.PLAN_B) ** (P.PLAN_N - 1) / P.PLAN_B
        n = np.hypot(gx, gy)
        x = x - inset * gx / n
        y = y - inset * gy / n
    return [(float(a), float(b)) for a, b in zip(x, y)]


def wall_x(y: float, inset: float = 0.0) -> float:
    """X of the right wall at this Y (the outer face, or the curve `inset` mm inside it)."""
    pts: FloatArray = np.array(plan_points(inset, 4096), dtype=np.float64)
    right: FloatArray = pts[pts[:, 0] > 0]
    srt = right[np.argsort(right[:, 1])]
    return float(np.interp(np.array([y]), srt[:, 1], srt[:, 0])[0])


def wall_y(x: float, inset: float = 0.0) -> float:
    """Y of the back wall at this X."""
    pts: FloatArray = np.array(plan_points(inset, 4096), dtype=np.float64)
    back: FloatArray = pts[pts[:, 1] > 0]
    srt = back[np.argsort(back[:, 0])]
    return float(np.interp(np.array([x]), srt[:, 0], srt[:, 1])[0])


# ---- Top ----

def top_z(x: FloatArray | float, y: FloatArray | float) -> FloatArray:
    """Height of the top (it is flat; the chamfer round it is not counted)."""
    return np.full(np.broadcast(np.asarray(x), np.asarray(y)).shape, P.TOP_Z, dtype=np.float64)


def inner_top_z() -> float:
    """The top's inner face."""
    return P.TOP_Z - P.WALL


def inner_chamfer() -> float:
    """The inner chamfer that keeps the skin WALL thick under the outer 45° one."""
    return P.TOP_CHAMFER - P.WALL * math.tan(math.radians(22.5))


# ---- Frames and boxes ----

def _norm(v: Vec3) -> Vec3:
    ln = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / ln, v[1] / ln, v[2] / ln)


@dataclass(frozen=True)
class Frame:
    """A local frame: origin, u, v (in the plane), n (its normal)."""
    o: Vec3
    u: Vec3
    v: Vec3
    n: Vec3

    def at(self, a: float, b: float, c: float = 0.0) -> Vec3:
        """The world point a*u + b*v + c*n from the origin."""
        return (self.o[0] + a * self.u[0] + b * self.v[0] + c * self.n[0],
                self.o[1] + a * self.u[1] + b * self.v[1] + c * self.n[1],
                self.o[2] + a * self.u[2] + b * self.v[2] + c * self.n[2])


WORLD = Frame((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass(frozen=True)
class OBox:
    """A box in a frame: the frame's origin is the box's centre, h - half sizes along u, v, n."""
    name: str
    f: Frame
    h: Vec3

    def corners(self) -> list[Vec3]:
        return [self.f.at(a * self.h[0], b * self.h[1], c * self.h[2])
                for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]

    def contains(self, pts: FloatArray) -> BoolArray:
        """Which of the points (N x 3) are inside."""
        d = pts - np.array(self.f.o)
        inside = np.ones(len(pts), dtype=np.bool_)
        for axis, half in zip((self.f.u, self.f.v, self.f.n), self.h):
            inside &= np.abs(d @ np.array(axis)) <= half
        return inside

    def grown(self, m: float) -> "OBox":
        """The box `m` larger on every side."""
        return OBox(self.name, self.f, (self.h[0] + m, self.h[1] + m, self.h[2] + m))


def world_box(name: str, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> OBox:
    o = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
    return OBox(name, Frame(o, WORLD.u, WORLD.v, WORLD.n), ((x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2))


# ---- Screen ----

def screen_frame() -> Frame:
    """The top's outer face at the window's centre; v points to the back (towards the pin header), n up."""
    return Frame((P.SCREEN_X, P.SCREEN_Y, P.TOP_Z), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def oled_holes() -> list[tuple[float, float]]:
    """The OLED board's mounting holes in the board's frame (across, along)."""
    hx, hy = P.OLED_HOLES
    return [(sx * hx / 2, P.OLED_HOLES_DY + sy * hy / 2) for sy in (-1.0, 1.0) for sx in (-1.0, 1.0)]


def oled_frame() -> Frame:
    """The OLED board's centre on the top's inner face (glass side), in the screen's plane."""
    f = screen_frame()
    return Frame(f.at(0.0, -P.OLED_AA_DY, -P.WALL), f.u, f.v, f.n)


# ---- Boards ----

def board_boxes() -> dict[str, P.Box]:
    """The ESP32 and the TP4056 boards as world boxes (sx across, sy along Y): each lies lengthwise along Y with its
    USB socket's mouth 0.3 mm from the back wall's inner face."""
    z0 = P.BASE_T + P.BOARD_LIFT
    out: dict[str, P.Box] = {}
    for name, b, x in (("esp", P.ESP_PCB, P.ESP_X), ("tp", P.TP_PCB, P.TP_X)):
        half = b.sy / 2
        back = min(wall_y(x - half, P.WALL), wall_y(x + half, P.WALL)) - 0.3 - P.USB_OVERHANG
        out[name] = P.Box(b.sy, b.sx, b.sz, x, back - b.sx / 2, z0)
    return out


def usb_centres() -> dict[str, Vec3]:
    """Centre of the mouth of each USB-C socket that has an opening in the wall (USB_OPEN)."""
    return {name: (b.cx, b.cy + b.sy / 2 + P.USB_OVERHANG, b.z0 + b.sz + P.USB_H / 2)
            for name, b in board_boxes().items() if name in P.USB_OPEN}


def dc_jack_inner_y() -> float:
    """Y of the back wall's inner face at the DC jack (the nut sits against it, the body goes on towards -Y)."""
    return wall_y(P.DC_X, P.WALL)


# ---- Battery ----

def cell_bottom() -> float:
    return P.BASE_T - P.CELL_SINK


def cell_axis_z() -> float:
    return cell_bottom() + P.CELL_D / 2


def contact_faces() -> tuple[float, float]:
    """X of the plates' inner faces: the - plate (with the spring) on the left, the + plate on the right."""
    span = P.CELL_LEN + P.GAP_POS + P.GAP_NEG
    return (-span / 2, span / 2)


def cell_x() -> tuple[float, float]:
    """X of the cell's ends: its - end on the spring, its + end GAP_POS from the right plate."""
    right = contact_faces()[1]
    return (right - P.GAP_POS - P.CELL_LEN, right - P.GAP_POS)


def end_block_t() -> float:
    """The end block from the plate's inner face outwards: the slot and the wall behind it."""
    return P.CONTACT_SLOT + P.END_WALL


def bay_half() -> float:
    """X of the end blocks' outer faces."""
    return contact_faces()[1] + end_block_t()


def end_block_top() -> float:
    """The end blocks' top: the plate stands on the base plate's top, its solder tab sticks out above them."""
    return P.BASE_T + P.CONTACT[1]


# ---- Encoder and switch ----

def encoder_top() -> Vec3:
    """Where the encoder's axis meets the top's inner face (the top of the EC11 body)."""
    return (P.KNOB_X, P.KNOB_Y, inner_top_z())


def encoder_pcb_rect() -> tuple[float, float, float, float]:
    """The KY-040 board in plan: x0, y0, x1, y1 (its length along ENC_HEADER_DIR)."""
    hx, hy = P.ENC_HEADER_DIR
    ax, ay, _ = encoder_top()
    cx, cy = ax - P.ENC_AXIS_DY * hx, ay - P.ENC_AXIS_DY * hy
    lx = P.ENC_PCB.sy if hx else P.ENC_PCB.sx
    ly = P.ENC_PCB.sy if hy else P.ENC_PCB.sx
    return (cx - lx / 2, cy - ly / 2, cx + lx / 2, cy + ly / 2)


def switch_centre() -> Vec3:
    """The switch's slot centre on the inner face of the right wall."""
    return (wall_x(P.SWITCH_Y, P.WALL), P.SWITCH_Y, P.SWITCH_Z)


# ---- The modules ----

def parts() -> list[OBox]:
    """The modules as boxes, where they sit when the case is closed (the mock-ups of the CAD model)."""
    out: list[OBox] = []
    x0, x1 = cell_x()
    r = P.CELL_D / 2
    out.append(world_box("battery", x0, P.CELL_Y - r, cell_bottom(), x1, P.CELL_Y + r, cell_bottom() + P.CELL_D))
    for name, b in board_boxes().items():
        out.append(world_box(name, b.cx - b.sx / 2, b.cy - b.sy / 2, b.z0, b.cx + b.sx / 2, b.cy + b.sy / 2, b.z0 + b.sz))
        y_end = b.cy + b.sy / 2 + P.USB_OVERHANG
        out.append(world_box(name + "_usb", b.cx - 4.47, y_end - 7.4, b.z0 + b.sz, b.cx + 4.47, y_end,
                             b.z0 + b.sz + P.USB_H))
    ax, ay, az = encoder_top()
    out.append(world_box("encoder", ax - P.ENC_BODY.sx / 2, ay - P.ENC_BODY.sy / 2, az - P.ENC_BODY.sz,
                         ax + P.ENC_BODY.sx / 2, ay + P.ENC_BODY.sy / 2, az))
    pz = az - P.ENC_BODY.sz
    ex0, ey0, ex1, ey1 = encoder_pcb_rect()
    out.append(world_box("encoder_pcb", ex0, ey0, pz - P.ENC_PCB.sz, ex1, ey1, pz))
    f = oled_frame()
    g = P.OLED_GLASS
    front = P.GLASS_POCKET_DEPTH   # the glass lies in the recess in the top's inner face
    out.append(OBox("oled_glass", Frame(f.at(0.0, P.OLED_GLASS_DY, front - g.sz / 2), f.u, f.v, f.n),
                    (g.sx / 2, g.sy / 2, g.sz / 2)))
    pb = P.OLED_PCB
    out.append(OBox("oled_pcb", Frame(f.at(0.0, 0.0, front - g.sz - pb.sz / 2), f.u, f.v, f.n),
                    (pb.sx / 2, pb.sy / 2, pb.sz / 2)))
    sx, sy, sz = switch_centre()
    sb = P.SWITCH_BODY
    # 0.15 mm off the wall: the inner face is a fit spline, the plan's offset only near it
    out.append(world_box("switch", sx - sb[1] - 0.15, sy - sb[0] / 2, sz - sb[2] / 2, sx - 0.15, sy + sb[0] / 2,
                         sz + sb[2] / 2))
    return out


def keepouts(margin: float = 1.0) -> list[OBox]:
    """Where nothing of the cover may be: the modules with their wires and a margin, the base plate's bay and
    platforms, and the way the base goes in (straight up) and the cover's modules go in (from below)."""
    m = margin
    out: list[OBox] = []
    r = P.CELL_D / 2
    half = bay_half()
    out.append(world_box("battery", -half, P.CELL_Y - r, -1.0, half, P.CELL_Y + r,
                         cell_bottom() + P.CELL_D).grown(m))
    # the end blocks with the contact plates' solder tabs and wires above them
    bw = P.END_BLOCK_W / 2
    inner = contact_faces()[1] - P.CONTACT_LIP
    for sign in (-1.0, 1.0):
        x0, x1 = sorted((sign * inner, sign * half))
        out.append(world_box("battery_end", x0, P.CELL_Y - bw, -1.0, x1, P.CELL_Y + bw,
                             end_block_top() + P.CONTACT_TAB).grown(m))
    for name, b in board_boxes().items():
        out.append(world_box(name, b.cx - b.sx / 2 - 2.0, b.cy - b.sy / 2 - 2.0, -1.0,
                             b.cx + b.sx / 2 + 2.0, b.cy + b.sy / 2 + P.USB_OVERHANG + 2.0,
                             b.z0 + b.sz + P.BOARD_PARTS_H).grown(m))
    ax, ay, az = encoder_top()
    ex0, ey0, ex1, ey1 = encoder_pcb_rect()
    pz = az - P.ENC_BODY.sz - P.ENC_PCB.sz
    out.append(world_box("encoder", ex0, ey0, pz - 2.0, ex1, ey1, az).grown(m))
    # the header and its wires beyond the board's end, as deep as the pins below the board
    hx, hy = P.ENC_HEADER_DIR
    if hx:
        xe = ex1 if hx > 0 else ex0
        hb = world_box("encoder_header", min(xe, xe + hx * P.ENC_HEADER_LEN), ey0, pz - 3.0,
                       max(xe, xe + hx * P.ENC_HEADER_LEN), ey1, pz + 4.0)
    else:
        ye = ey1 if hy > 0 else ey0
        hb = world_box("encoder_header", ex0, min(ye, ye + hy * P.ENC_HEADER_LEN), pz - 3.0,
                       ex1, max(ye, ye + hy * P.ENC_HEADER_LEN), pz + 4.0)
    out.append(hb.grown(m))
    f = oled_frame()
    pb = P.OLED_PCB
    depth = P.OLED_STACK + 2.0
    out.append(OBox("oled", Frame(f.at(0.0, 0.0, -depth / 2 + 0.5), f.u, f.v, f.n),
                    (pb.sx / 2 + 1.0 + m, pb.sy / 2 + 1.0 + m, depth / 2 + 0.5)))
    hs, hd = P.OLED_HEADER
    out.append(OBox("oled_header", Frame(f.at(0.0, pb.sy / 2 - hs / 2, -P.OLED_STACK - hd / 2), f.u, f.v, f.n),
                    (pb.sx / 2 + 1.0 + m, hs / 2 + 1.0 + m, hd / 2 + 0.5)))
    sx, sy, sz = switch_centre()
    sb = P.SWITCH_BODY
    out.append(world_box("switch", sx - sb[1] - 7.0, sy - sb[0] / 2 - 1.0, sz - sb[2] / 2 - 1.5,
                         sx + 1.0, sy + sb[0] / 2 + 1.0, sz + sb[2] / 2 + 1.5).grown(m))
    # the DC jack: its nut and body, the solder lugs and wires 4 mm beyond the body, and the way in from the wall
    yi = dc_jack_inner_y()
    rn = P.DC_NUT_D / 2
    out.append(world_box("dc_jack", P.DC_X - rn, yi - P.DC_BODY_LEN - 4.0, P.DC_Z - rn, P.DC_X + rn, yi + P.WALL,
                         P.DC_Z + rn).grown(m))
    return out


def inside_keepouts(pts: FloatArray, margin: float = 1.0) -> BoolArray:
    inside = np.zeros(len(pts), dtype=np.bool_)
    for b in keepouts(margin):
        inside |= b.contains(pts)
    return inside


def norm(v: Vec3) -> Vec3:
    return _norm(v)
