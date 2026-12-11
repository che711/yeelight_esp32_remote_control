"""Geometry shared by the CAD script and the topology optimisation: the plan curve, the top surface and where
every module sits. The CAD model is built from these functions, so both agree."""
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


# ---- Top surface ----

def _smoother_integral(t: FloatArray) -> FloatArray:
    """The integral of the quintic smootherstep 6t^5 - 15t^4 + 10t^3 from 0 to t."""
    return t ** 6 - 3.0 * t ** 5 + 2.5 * t ** 4


def _smoother(t: FloatArray) -> FloatArray:
    return t ** 3 * (t * (6.0 * t - 15.0) + 10.0)


def _profile_knots() -> tuple[float, float, float, float, float, float]:
    """Ends of the four pieces: deck | blend | facet | blend | top, and the heights at the facet's ends."""
    sd = math.tan(math.radians(P.DECK_ANGLE))
    sf = math.tan(math.radians(P.FACET_ANGLE))
    ya = P.FACET_Y[0] - P.BLEND_LOW
    za = P.DECK_Z + sd * (ya + P.PLAN_B)
    zb = za + sd * P.BLEND_LOW + (sf - sd) * P.BLEND_LOW * 0.5
    zc = zb + sf * (P.FACET_Y[1] - P.FACET_Y[0])
    return sd, sf, ya, za, zb, zc


def profile_z(y: FloatArray | float) -> FloatArray:
    """Height of the top along the middle (X = 0)."""
    ya_ = np.asarray(y, dtype=np.float64)
    sd, sf, ya, za, zb, zc = _profile_knots()
    yb, yc = P.FACET_Y
    yd = yc + P.BLEND_HIGH
    deck = P.DECK_Z + sd * (ya_ + P.PLAN_B)
    t1 = np.clip((ya_ - ya) / P.BLEND_LOW, 0.0, 1.0)
    low = za + sd * (ya_ - ya) + (sf - sd) * P.BLEND_LOW * _smoother_integral(t1)
    facet = zb + sf * (ya_ - yb)
    t2 = np.clip((ya_ - yc) / P.BLEND_HIGH, 0.0, 1.0)
    high = zc + sf * (ya_ - yc) - sf * P.BLEND_HIGH * _smoother_integral(t2)
    top = zc + sf * P.BLEND_HIGH * 0.5
    return np.where(ya_ <= ya, deck, np.where(ya_ <= yb, low, np.where(ya_ <= yc, facet,
                                                                         np.where(ya_ <= yd, high, top))))


def profile_slope(y: float) -> float:
    """dz/dy of the top along the middle."""
    sd = math.tan(math.radians(P.DECK_ANGLE))
    sf = math.tan(math.radians(P.FACET_ANGLE))
    yb, yc = P.FACET_Y
    ya, yd = yb - P.BLEND_LOW, yc + P.BLEND_HIGH
    if y <= ya:
        return sd
    if y <= yb:
        return sd + (sf - sd) * float(_smoother(np.array((y - ya) / P.BLEND_LOW)))
    if y <= yc:
        return sf
    if y <= yd:
        return sf * (1.0 - float(_smoother(np.array((y - yc) / P.BLEND_HIGH))))
    return 0.0


def crown_drop(x: FloatArray | float) -> FloatArray:
    """How much lower the top is at this X than in the middle."""
    return P.CROWN * (np.asarray(x, dtype=np.float64) / P.CROWN_X) ** 2


def top_z(x: FloatArray | float, y: FloatArray | float) -> FloatArray:
    """Height of the top surface (before the edge blend and the pockets)."""
    return profile_z(y) - crown_drop(x)


def profile_points(x: float = 0.0, offset: float = 0.0) -> list[tuple[float, float]]:
    """(Y, Z) points of the top's section at this X, for the CAD model's fit splines; with `offset`, the
    section of the surface that far below the top along its normal (the cover's inner face)."""
    y0 = -P.PLAN_B - P.PROFILE_OVERRUN
    n = int(round(2.0 * (P.PLAN_B + P.PROFILE_OVERRUN) / P.PROFILE_STEP))
    ys = np.linspace(y0, -y0, n + 1)
    zs = top_z(x, ys)
    if offset:
        eps = 0.01
        k = (top_z(x, ys + eps) - top_z(x, ys - eps)) / (2 * eps)
        ln = np.sqrt(1.0 + k ** 2)
        ys, zs = ys + offset * k / ln, zs - offset / ln
    return [(float(a), float(b)) for a, b in zip(ys, zs)]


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

    def grown(self, m: float, down_to: float | None = None) -> "OBox":
        """The box `m` larger on every side; with down_to (world boxes only) its bottom goes down to that Z."""
        h = (self.h[0] + m, self.h[1] + m, self.h[2] + m)
        if down_to is None:
            return OBox(self.name, self.f, h)
        top = self.f.o[2] + h[2]
        bottom = min(down_to, self.f.o[2] - h[2])
        o = (self.f.o[0], self.f.o[1], (top + bottom) / 2)
        return OBox(self.name, Frame(o, self.f.u, self.f.v, self.f.n), (h[0], h[1], (top - bottom) / 2))


def world_box(name: str, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> OBox:
    o = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
    return OBox(name, Frame(o, WORLD.u, WORLD.v, WORLD.n), ((x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2))


def screen_frame() -> Frame:
    """The plane of the screen pocket's floor (outer face), square to the top's normal at the window's centre;
    v points up the slope, n out of the case."""
    y = P.SCREEN_Y
    z = float(top_z(0.0, y))
    k = profile_slope(y)
    ln = math.hypot(1.0, k)
    v = (0.0, 1.0 / ln, k / ln)
    n = (0.0, -k / ln, 1.0 / ln)
    o = (0.0, y - P.POCKET_DEPTH * n[1], z - P.POCKET_DEPTH * n[2])
    return Frame(o, (1.0, 0.0, 0.0), v, n)


def screen_tilt_deg() -> float:
    return math.degrees(math.atan(profile_slope(P.SCREEN_Y)))


def oled_holes() -> list[tuple[float, float]]:
    """The OLED board's mounting holes in the board's frame (across, along)."""
    hx, hy = P.OLED_HOLES
    return [(sx * hx / 2, P.OLED_HOLES_DY + sy * hy / 2) for sy in (-1.0, 1.0) for sx in (-1.0, 1.0)]


def oled_frame() -> Frame:
    """The OLED board's centre on the inner face of the bezel (glass side), in the screen's plane."""
    f = screen_frame()
    return Frame(f.at(0.0, -P.OLED_AA_DY, -P.WALL), f.u, f.v, f.n)


def board_boxes() -> dict[str, P.Box]:
    """The ESP32 and the TP4056 boards, as close to the side walls as their corners let them: the wall curves in
    towards the board's ends, so the board's outer edge is 0.3 mm from the wall there (and the USB socket in the
    middle at least 0.3 mm from it)."""
    z0 = P.BASE_T + P.BOARD_LIFT
    out: dict[str, P.Box] = {}
    for name, b, sign in (("esp", P.ESP_PCB, -1.0), ("tp", P.TP_PCB, 1.0)):
        edge = min(wall_x(P.BOARD_Y - b.sy / 2, P.WALL), wall_x(P.BOARD_Y + b.sy / 2, P.WALL),
                   wall_x(P.BOARD_Y, P.WALL) - P.USB_OVERHANG) - 0.3
        out[name] = P.Box(b.sx, b.sy, b.sz, sign * (edge - b.sx / 2), P.BOARD_Y, z0)
    return out


def usb_centres() -> dict[str, Vec3]:
    """Centre of each USB-C socket's mouth."""
    out: dict[str, Vec3] = {}
    for name, b in board_boxes().items():
        sign = -1.0 if name == "esp" else 1.0
        out[name] = (b.cx + sign * (b.sx / 2 + P.USB_OVERHANG), b.cy, b.z0 + b.sz + P.USB_H / 2)
    return out


def encoder_top() -> Vec3:
    """Where the encoder's axis meets the inner face of the well floor (the top of the EC11 body)."""
    return (P.KNOB_X, P.KNOB_Y, P.SEAT_Z - P.WALL)


def switch_centre() -> Vec3:
    """The switch's slot centre on the inner face of the right wall."""
    return (wall_x(P.SWITCH_Y, P.WALL), P.SWITCH_Y, P.SWITCH_Z)


def parts() -> list[OBox]:
    """The modules as boxes, where they sit when the case is closed (the mock-ups of the CAD model)."""
    out: list[OBox] = []
    h = P.HOLDER
    hz = P.BASE_T - P.HOLDER_SINK
    out.append(world_box("battery", -h.sx / 2, h.cy - h.sy / 2, hz, h.sx / 2, h.cy + h.sy / 2, hz + h.sz))
    for name, b in board_boxes().items():
        out.append(world_box(name, b.cx - b.sx / 2, b.cy - b.sy / 2, b.z0, b.cx + b.sx / 2, b.cy + b.sy / 2, b.z0 + b.sz))
        sign = -1.0 if name == "esp" else 1.0
        x_end = b.cx + sign * (b.sx / 2 + P.USB_OVERHANG)
        x_in = x_end - sign * 7.4
        out.append(world_box(name + "_usb", min(x_end, x_in), b.cy - 4.47, b.z0 + b.sz,
                             max(x_end, x_in), b.cy + 4.47, b.z0 + b.sz + P.USB_H))
    ax, ay, az = encoder_top()
    out.append(world_box("encoder", ax - P.ENC_BODY.sx / 2, ay - P.ENC_BODY.sy / 2, az - P.ENC_BODY.sz,
                         ax + P.ENC_BODY.sx / 2, ay + P.ENC_BODY.sy / 2, az))
    pcb_cy = ay - P.ENC_AXIS_DY
    pz = az - P.ENC_BODY.sz
    out.append(world_box("encoder_pcb", ax - P.ENC_PCB.sx / 2, pcb_cy - P.ENC_PCB.sy / 2, pz - P.ENC_PCB.sz,
                         ax + P.ENC_PCB.sx / 2, pcb_cy + P.ENC_PCB.sy / 2, pz))
    f = oled_frame()
    g = P.OLED_GLASS
    front = P.GLASS_POCKET_DEPTH   # the glass lies in the bezel's recess
    out.append(OBox("oled_glass", Frame(f.at(0.0, P.OLED_GLASS_DY, front - g.sz / 2), f.u, f.v, f.n),
                    (g.sx / 2, g.sy / 2, g.sz / 2)))
    pb = P.OLED_PCB
    out.append(OBox("oled_pcb", Frame(f.at(0.0, 0.0, front - g.sz - pb.sz / 2), f.u, f.v, f.n),
                    (pb.sx / 2, pb.sy / 2, pb.sz / 2)))
    sx, sy, sz = switch_centre()
    sb = P.SWITCH_BODY
    out.append(world_box("switch", sx - sb[1], sy - sb[0] / 2, sz - sb[2] / 2, sx, sy + sb[0] / 2, sz + sb[2] / 2))
    return out


def keepouts(margin: float = 1.0) -> list[OBox]:
    """Where nothing of the cover may be: the modules with their wires and a margin, the base plate's cradle and
    platforms, and the way the base goes in (straight up) and the cover's modules go in (from below)."""
    m = margin
    out: list[OBox] = []
    h = P.HOLDER
    cw = P.CRADLE_WALL
    out.append(world_box("battery", -h.sx / 2 - cw, h.cy - h.sy / 2 - cw, -1.0,
                         h.sx / 2 + cw, h.cy + h.sy / 2 + cw, P.BASE_T - P.HOLDER_SINK + h.sz).grown(m))
    for name, b in board_boxes().items():
        out.append(world_box(name, b.cx - b.sx / 2 - P.USB_OVERHANG - 2.0, b.cy - b.sy / 2 - 2.0, -1.0,
                             b.cx + b.sx / 2 + P.USB_OVERHANG + 2.0, b.cy + b.sy / 2 + 2.0,
                             b.z0 + b.sz + P.BOARD_PARTS_H).grown(m))
    ax, ay, az = encoder_top()
    pcb_cy = ay - P.ENC_AXIS_DY
    pz = az - P.ENC_BODY.sz - P.ENC_PCB.sz
    out.append(world_box("encoder", ax - P.ENC_PCB.sx / 2, pcb_cy - P.ENC_PCB.sy / 2, -1.0,
                         ax + P.ENC_PCB.sx / 2, pcb_cy + P.ENC_PCB.sy / 2, az).grown(m))
    out.append(world_box("encoder_header", ax - P.ENC_PCB.sx / 2, pcb_cy + P.ENC_PCB.sy / 2 - 1.0, -1.0,
                         ax + P.ENC_PCB.sx / 2, pcb_cy + P.ENC_PCB.sy / 2 + P.ENC_HEADER_LEN, pz + 4.0).grown(m))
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
    return out


def inside_keepouts(pts: FloatArray, margin: float = 1.0) -> BoolArray:
    inside = np.zeros(len(pts), dtype=np.bool_)
    for b in keepouts(margin):
        inside |= b.contains(pts)
    return inside


def norm(v: Vec3) -> Vec3:
    return _norm(v)
