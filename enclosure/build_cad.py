"""Builds the enclosure as a B-rep model in SolidCraft (its command-line tool runs a script of commands) and exports
the parts for printing.

  python build_cad.py            the cover with the ribs from out/ribs.json (run topopt.py and ribs.py first)
  python build_cad.py --no-ribs  the cover without them (for comparison: verify_fea.py)

Writes to out/:
  enclosure.sc       the SolidCraft design with its history (open it in SolidCraft)
  enclosure.step     cover, base and knob; assembly.step - with the modules' mock-ups
  cover.stl, base.stl  in model coordinates: they already stand on their print faces (Z = 0)
  knob.stl           laid on its bottom; enclosure.3mf - all three parts laid on their print faces
  cover_noribs.stl   (--no-ribs) the cover without the ribs
  build.json         the replies of every command; *.png - pictures

Surface modelling: the plan is a curvature-continuous superellipse (periodic fit spline), the top is a loft through
five fit-spline sections (a G2 profile with a flat facet for the screen and a crown across), the solid is the plan
extruded up to that surface. The inner face is a second loft through the sections offset along their normals, so
the wall is WALL thick everywhere, the rolling-ball edge blends included (the inner one is TOP_FILLET - WALL).

SOLIDCRAFT_CLI may point to the tool; by default `solidcraft-cli` from PATH.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

import params as P
import shape as S

OUT = Path(__file__).resolve().parent / "out"
Json = dict[str, Any]
Pt3 = tuple[float, float, float]


def mm(v: float) -> str:
    return f"{v:.4f} mm"


def plane(o: Pt3, u: Pt3, v: Pt3) -> Json:
    return {"origin": list(o), "x_dir": list(u), "y_dir": list(v)}


class Script:
    """A list of SolidCraft commands."""

    def __init__(self) -> None:
        self.cmds: list[Json] = []
        self.sketches: list[str] = []
        self._n = 0

    def c(self, command: str, **params: Any) -> None:
        self.cmds.append({"command": command, "params": params})

    def name(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}{self._n}"

    def sketch(self, pl: Json | str, prefix: str = "Sk") -> str:
        n = self.name(prefix)
        self.c("sketch.create", plane=pl, name=n)
        self.sketches.append(n)
        return n

    def done(self) -> None:
        self.c("sketch.finish")

    def tidy(self) -> None:
        """Hide the sketches (the pictures and the saved design show only the bodies) and list the bodies left, so
        the report can flag a stray one."""
        self.c("browser.visibility", visible=False, items=self.sketches)
        self.c("inspect.measure", names_only=True)

    def rect(self, cx: float, cy: float, w: float, h: float, r: float = 0.0) -> None:
        p0, p1 = [cx - w / 2, cy - h / 2], [cx + w / 2, cy + h / 2]
        if r > 0:
            self.c("sketch.rectangle.rounded", p0=p0, p1=p1, radius=mm(r))
        else:
            self.c("sketch.rectangle.two_point", p0=p0, p1=p1)


def xy_plane(z: float) -> Json:
    return plane((0.0, 0.0, z), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))


def yz_plane(x: float) -> Json:
    """Sketch x along world Y, sketch y along world Z; the normal is +X."""
    return plane((x, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def inner_top_z(x: float, y: float) -> float:
    pts = np.array(S.profile_points(x, P.WALL))
    return float(np.interp(y, pts[:, 0], pts[:, 1]))


def pocket_edge_point() -> Pt3:
    """A point on the edge where the screen pocket's upper wall meets the top surface."""
    f = S.screen_frame()
    lo, hi = 0.0, 5.0
    for _ in range(60):
        c = (lo + hi) / 2
        p = f.at(0.0, P.POCKET_H / 2, c)
        if p[2] < float(S.top_z(p[0], p[1])):
            lo = c
        else:
            hi = c
    return f.at(0.0, P.POCKET_H / 2, (lo + hi) / 2)


# ---- Cover ----

def top_surface(s: Script, tag: str, offset: float) -> str:
    """A loft through five sections of the top (offset along the normal for the inner face)."""
    names: list[str] = []
    for x in (-P.CROWN_X, -P.CROWN_X / 2, 0.0, P.CROWN_X / 2, P.CROWN_X):
        n = s.sketch(yz_plane(x), tag)
        s.c("sketch.spline.fit_point", points=[list(p) for p in S.profile_points(x, offset)])
        s.done()
        names.append(n)
    body = tag + "Surf"
    s.c("surface.loft", sections=[{"sketch": n, "curves": ["s1"]} for n in names], body_name=body)
    return body


def plan_prism(s: Script, inset: float, z0: float, body: str, to: Pt3 | None = None, height: float = 0.0) -> None:
    n = s.sketch(xy_plane(z0), "Plan")
    s.c("sketch.spline.fit_point", points=[list(p) for p in S.plan_points(inset)], periodic=True)
    s.done()
    if to is not None:
        s.c("solid.extrude", sketch=n, to=list(to), body_name=body)
    else:
        s.c("solid.extrude", sketch=n, distance=mm(height), body_name=body)


def load_ribs() -> list[Json]:
    path = OUT / "ribs.json"
    if not path.exists():
        sys.exit("out/ribs.json is missing: run topopt.py and ribs.py first, or build with --no-ribs")
    data: list[Json] = json.loads(path.read_text(encoding="utf-8"))
    return data


def cover(s: Script, ribs: list[Json] | None) -> None:
    top = top_surface(s, "Top", 0.0)
    top_in = top_surface(s, "TopIn", P.WALL)
    plan_prism(s, 0.0, 0.0, "Outer", to=(0.0, 0.0, float(S.top_z(0.0, 0.0))))
    plan_prism(s, P.WALL, -1.0, "Inner", to=(0.0, 0.0, inner_top_z(0.0, 0.0)))
    s.c("solid.remove", bodies=[top, top_in])
    # the rolling-ball blend between the walls and the top; the inner one is concentric
    s.c("solid.fillet", body="Outer", radius=mm(P.TOP_FILLET),
        edges=[[0.0, -P.PLAN_B, float(S.top_z(0.0, -P.PLAN_B))]])
    yi = -(P.PLAN_B - P.WALL)
    s.c("solid.fillet", body="Inner", radius=mm(P.TOP_FILLET - P.WALL), edges=[[0.0, yi, inner_top_z(0.0, yi)]])

    # knob well (the inner body loses the same well, WALL lower and WALL wider: the floor and the well's wall)
    n = s.sketch(xy_plane(P.SEAT_Z), "Well")
    s.c("sketch.circle.center", center=[P.KNOB_X, P.KNOB_Y], diameter=mm(P.WELL_D))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(30), operation="cut", targets=["Outer"])
    n = s.sketch(xy_plane(P.SEAT_Z - P.WALL), "WellIn")
    s.c("sketch.circle.center", center=[P.KNOB_X, P.KNOB_Y], diameter=mm(P.WELL_D + 2 * P.WALL))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(30), operation="cut", targets=["Inner"])

    # screen pocket: a flat bezel square to the surface's normal at the window's centre
    f = S.screen_frame()
    n = s.sketch(plane(f.o, f.u, f.v), "Pocket")
    s.rect(0.0, 0.0, P.POCKET_W, P.POCKET_H, P.POCKET_R)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(20), operation="cut", targets=["Outer"])
    n = s.sketch(plane(f.at(0, 0, -P.WALL), f.u, f.v), "PocketIn")
    s.rect(0.0, 0.0, P.POCKET_W + 2 * P.WALL, P.POCKET_H + 2 * P.WALL, P.POCKET_R + P.WALL)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(20), operation="cut", targets=["Inner"])

    # soften the rims of the well and the pocket
    wy = P.KNOB_Y + P.WELL_D / 2
    s.c("solid.fillet", body="Outer", radius=mm(1.0), edges=[[P.KNOB_X, wy, float(S.top_z(P.KNOB_X, wy))]])
    s.c("solid.fillet", body="Outer", radius=mm(0.8), edges=[list(pocket_edge_point())])
    s.c("solid.chamfer", body="Outer", distance=mm(P.RIM_CHAMFER), edges=[[0.0, -P.PLAN_B, 0.0]])

    # The ribs and the screw bosses are cut out of the inner body before the shell is made: Outer - Inner then
    # leaves them fused to the skin. Joining them to the finished shell instead would put their tops on the skin's
    # inner face (coincident surfaces), which SMLib's boolean cannot trace; this way every intersection is a
    # transversal one, and the solid is the same.
    frame = bosses(s)
    tools = frame[1:]
    if ribs:
        rib_bodies: list[str] = []
        for r in ribs:
            p0, p1 = r["p0"], r["p1"]
            ln = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            u = ((p1[0] - p0[0]) / ln, (p1[1] - p0[1]) / ln, 0.0)
            n = s.sketch(plane((p0[0], p0[1], 0.0), u, (0.0, 0.0, 1.0)), "Rib")
            lower = [list(p) for p in r["lower"]]
            upper = [list(p) for p in r["upper"]]
            s.c("sketch.spline.fit_point", points=lower)
            s.c("sketch.line", points=[lower[-1]] + upper[::-1] + [lower[0]])
            s.done()
            body = "Rib_" + r["name"]
            s.c("solid.extrude", sketch=n, distance=mm(r["thickness"]), direction="symmetric", body_name=body,
                operation="new")
            rib_bodies.append(body)
        tools += rib_bodies
    # one body of every boss and rib (one_body: the pieces that share no face stay in it too); planar and
    # cylindrical booleans only, so cheap
    s.c("solid.combine", target=frame[0], tools=tools, operation="join", touching="one_body")
    # SMLib's full check flags one trimming curve that the rib cut makes on the inner face with a warning
    # ("extremely small radius of curvature, often an almost kink point - sometimes what's desired"), and from then on
    # refuses every feature whose operand carries it. The body is closed and sound (inspect.measure in the build
    # reports it, verify_fea.py voxelises the STL), so the check is off for the rest of the cover.
    s.c("diagnostics.validation", mode="off")
    s.c("solid.combine", target="Inner", tools=[frame[0]], operation="cut")
    s.c("solid.combine", target="Outer", tools=["Inner"], operation="cut")
    s.c("body.rename", body="Outer", name="Cover")
    # the heat-set inserts: a hole for a longer screw's end, with a 90° cone at its end, so no support grows up into
    # it when the cover prints rim-down; then the insert's wider hole over it (cut from below the bosses, so it does
    # not start on a face) and a lead-in at its mouth
    for x, y in P.SCREWS:
        s.c("solid.hole", position=[x, y, P.BASE_T], direction=[0.0, 0.0, 1.0], diameter=mm(P.SCREW_CLEAR_D),
            depth=mm(P.SCREW_DEPTH), type="drilled", tip_angle="90 deg", targets=["Cover"])
    n = s.sketch(xy_plane(P.BASE_T - 0.5), "Insert")
    for x, y in P.SCREWS:
        s.c("sketch.circle.center", center=[x, y], diameter=mm(P.INSERT_HOLE_D))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.INSERT_DEPTH + 0.5), operation="cut", targets=["Cover"])
    s.c("solid.chamfer", body="Cover", distance=mm(P.INSERT_CHAMFER),
        edges=[[x + P.INSERT_HOLE_D / 2, y, P.BASE_T] for x, y in P.SCREWS])

    # openings: the bushing, the screen, the USB sockets, the switch
    s.c("solid.hole", position=[P.KNOB_X, P.KNOB_Y, P.SEAT_Z], direction=[0.0, 0.0, -1.0],
        diameter=mm(P.BUSHING_HOLE_D), targets=["Cover"])
    screen(s, "Cover")
    for name, c in S.usb_centres().items():
        sign = -1.0 if name == "esp" else 1.0
        x = sign * S.wall_x(c[1], P.WALL / 2)
        n = s.sketch(yz_plane(x), "Usb")
        s.rect(c[1], c[2], P.USB_CUT_W, P.USB_CUT_H, P.USB_CUT_H / 2 - 0.05)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(8), direction="symmetric", operation="cut", targets=["Cover"])
    sx, sy, sz = S.switch_centre()
    n = s.sketch(yz_plane(S.wall_x(sy, P.WALL / 2)), "SwitchSlot")
    s.rect(sy, sz, P.SWITCH_SLOT[0], P.SWITCH_SLOT[1], 0.8)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(6), direction="symmetric", operation="cut", targets=["Cover"])

    # the switch's frame on the inner wall
    b = P.SWITCH_BODY
    t = P.SWITCH_FRAME_T
    n = s.sketch(yz_plane(sx + 0.6), "SwitchFrame")
    s.rect(sy, sz, b[0] + 0.4 + 2 * t, b[2] + 0.4 + 2 * t)
    s.rect(sy, sz, b[0] + 0.4, b[2] + 0.4)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(0.6 + b[1]), direction="negative", operation="join",
        targets=["Cover"])

    s.c("diagnostics.validation", mode="each_feature")


def screen(s: Script, body: str) -> None:
    """The window through the bezel, the recess for the glass behind it and the 4 guide pins for the board."""
    f = S.screen_frame()
    fo = S.oled_frame()
    # the recess, started a little inside the cavity so the cut does not begin on the bezel's face
    n = s.sketch(plane(fo.at(0.0, P.GLASS_POCKET_DY, -0.3), fo.u, fo.v), "GlassPocket")
    s.rect(0.0, 0.0, *P.GLASS_POCKET)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.GLASS_POCKET_DEPTH + 0.3), operation="cut", targets=[body])
    n = s.sketch(plane(f.at(0.0, 0.0, 0.5), f.u, f.v), "Window")
    s.rect(0.0, 0.0, P.WINDOW_W, P.WINDOW_H, P.WINDOW_R)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.WALL + 1.5), direction="negative", operation="cut",
        targets=[body])
    s.c("solid.chamfer", body=body, distance=mm(P.WINDOW_CHAMFER), edges=[list(f.at(0.0, P.WINDOW_H / 2, 0.0))])
    # the pins stand on the recess's floor (the two by the glass's ribbon) or inside the bezel (the two by the header)
    n = s.sketch(plane(fo.at(0.0, 0.0, P.GLASS_POCKET_DEPTH), fo.u, fo.v), "Pins")
    for x, y in S.oled_holes():
        s.c("sketch.circle.center", center=[x, y], diameter=mm(P.PIN_D))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.GLASS_POCKET_DEPTH + P.PIN_H), direction="negative",
        operation="join", targets=[body])
    s.c("solid.chamfer", body=body, distance=mm(P.PIN_TIP),
        edges=[list(fo.at(x, y + P.PIN_D / 2, -P.PIN_H)) for x, y in S.oled_holes()])

def bosses(s: Script) -> list[str]:
    """The screw bosses: columns from the base plate up through the skin, each with a web to the nearest wall so no
    thin slit is left between them. Cut out of the inner body, so only the part inside the cavity stays."""
    names: list[str] = []
    # one body per boss: an extrude of disjoint profiles makes a body of each
    for i, (x, y) in enumerate(P.SCREWS):
        name = f"Boss{i}"
        n = s.sketch(xy_plane(P.BASE_T), "Boss")
        s.c("sketch.circle.center", center=[x, y], diameter=mm(P.BOSS_D))
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(50), body_name=name, operation="new")
        n = s.sketch(xy_plane(P.BASE_T), "BossWeb")
        if abs(y) > abs(x) * P.PLAN_B / P.PLAN_A:
            s.rect(x, y + math.copysign(4.0, y), P.BOSS_D * 0.7, 8.0)
        else:
            s.rect(x + math.copysign(4.0, x), y, 8.0, P.BOSS_D * 0.7)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(50), operation="join", targets=[name])
        names.append(name)
    return names


# ---- Base plate ----

def base(s: Script) -> None:
    inset = P.WALL + P.CLEAR
    plan_prism(s, inset, 0.0, "Base", height=P.BASE_T)
    s.c("solid.chamfer", body="Base", distance=mm(P.BASE_CHAMFER), edges=[[0.0, -(P.PLAN_B - inset), 0.0]])
    h = P.HOLDER
    fit = 0.2
    # battery: a shallow pocket and a cradle with notches for the wires at its ends
    n = s.sketch(xy_plane(P.BASE_T), "Cradle")
    s.rect(0.0, h.cy, h.sx + 2 * (fit + P.CRADLE_WALL), h.sy + 2 * (fit + P.CRADLE_WALL))
    s.rect(0.0, h.cy, h.sx + 2 * fit, h.sy + 2 * fit)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.CRADLE_H), operation="join", targets=["Base"])
    n = s.sketch(xy_plane(P.BASE_T), "Sink")
    s.rect(0.0, h.cy, h.sx + 2 * fit, h.sy + 2 * fit)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.HOLDER_SINK), direction="negative", operation="cut",
        targets=["Base"])
    n = s.sketch(xy_plane(P.BASE_T + 2.5), "Notch")
    for sign in (-1.0, 1.0):
        s.rect(sign * (h.sx / 2 + fit + P.CRADLE_WALL / 2), h.cy, P.CRADLE_WALL + 1.0, 8.0)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.CRADLE_H), operation="cut", targets=["Base"])
    # cable-tie slots either side of the cradle
    n = s.sketch(xy_plane(-1.0), "Tie")
    off = h.sy / 2 + fit + P.CRADLE_WALL + P.TIE_SLOT[1] / 2 + 0.4
    for x in (-20.0, 20.0):
        for y in (h.cy - off, h.cy + off):
            s.rect(x, y, P.TIE_SLOT[0], P.TIE_SLOT[1])
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.BASE_T + 2.0), operation="cut", targets=["Base"])
    # board seats: a ring under the board's edge and a lip round it; vents through the plate inside the ring
    for name, bd in S.board_boxes().items():
        outer_w = bd.sx + 2 * (P.BOARD_FIT + P.SEAT_RING_T)
        outer_h = bd.sy + 2 * (P.BOARD_FIT + P.SEAT_RING_T)
        n = s.sketch(xy_plane(P.BASE_T), "Seat")
        s.rect(bd.cx, bd.cy, outer_w, outer_h)
        s.rect(bd.cx, bd.cy, bd.sx - 2 * P.SEAT_LEDGE, bd.sy - 2 * P.SEAT_LEDGE)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(P.BOARD_LIFT), operation="join", targets=["Base"])
        n = s.sketch(xy_plane(P.BASE_T + P.BOARD_LIFT), "Lip")
        s.rect(bd.cx, bd.cy, outer_w, outer_h)
        s.rect(bd.cx, bd.cy, bd.sx + 2 * P.BOARD_FIT, bd.sy + 2 * P.BOARD_FIT)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(P.SEAT_LIP), operation="join", targets=["Base"])
        n = s.sketch(xy_plane(-1.0), "Vent")
        count = 4 if name == "tp" else 3
        for k in range(count):
            x = bd.cx + (k - (count - 1) / 2) * 4.5
            s.rect(x, bd.cy, P.VENT[0], P.VENT[1], P.VENT[0] / 2 - 0.05)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(P.BASE_T + 2.0), operation="cut", targets=["Base"])
    # nothing may stick out past the plate's outline (the seats reach the walls at the USB ends)
    plan_prism(s, inset, -1.0, "BaseClip", height=30.0)
    s.c("solid.combine", target="Base", tools=["BaseClip"], operation="intersect")
    # screws from below with countersunk heads, recesses for the rubber feet
    for x, y in P.SCREWS:
        s.c("solid.hole", position=[x, y, 0.0], direction=[0, 0, 1], clearance="M3", head="ISO 10642",
            head_gap=mm(P.SCREW_HEAD_GAP), targets=["Base"])
    n = s.sketch(xy_plane(0.0), "Feet")
    for x, y in P.FEET:
        s.c("sketch.circle.center", center=[x, y], diameter=mm(P.FOOT_D))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.FOOT_DEPTH), operation="cut", targets=["Base"])


# ---- Knob ----

def knob_bottom() -> float:
    return P.SEAT_Z + P.KNOB_GAP


def knob(s: Script) -> None:
    zb = knob_bottom()
    zt = zb + P.KNOB_H
    r = P.KNOB_D / 2
    rn = P.NUT_RECESS_D / 2
    hn = P.NUT_RECESS_H
    n = s.sketch(plane((P.KNOB_X, P.KNOB_Y, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), "Knob")
    s.c("sketch.line", points=[[0.0, zb + hn], [rn, zb + hn], [rn, zb], [r, zb], [r, zt], [0.0, zt],
                               [0.0, zb + hn]])
    s.done()
    s.c("solid.revolve", sketch=n, axis="y", body_name="Knob")
    s.c("solid.fillet", body="Knob", radius=mm(2.0), edges=[[P.KNOB_X + r, P.KNOB_Y, zt]])
    s.c("solid.chamfer", body="Knob", distance=mm(0.6), edges=[[P.KNOB_X + r, P.KNOB_Y, zb]])
    # finger dish: a shallow spherical cap
    rd = r - 3.0
    rs = (rd ** 2 + P.KNOB_DISH ** 2) / (2 * P.KNOB_DISH)
    s.c("solid.sphere", radius=mm(rs), center=[P.KNOB_X, P.KNOB_Y, zt + rs - P.KNOB_DISH], operation="cut",
        targets=["Knob"])
    # the edge is picked off the X axis: the seams of the revolved and the spherical faces lie on it
    c45 = rd / math.sqrt(2.0)
    s.c("solid.fillet", body="Knob", radius=mm(0.8), edges=[[P.KNOB_X + c45, P.KNOB_Y + c45, zt]])
    # grip grooves
    n = s.sketch(xy_plane(zb + 2.0), "Flutes")
    for k in range(P.KNOB_FLUTES):
        a = 2 * math.pi * k / P.KNOB_FLUTES
        s.c("sketch.circle.center", center=[P.KNOB_X + (r + 0.9) * math.cos(a), P.KNOB_Y + (r + 0.9) * math.sin(a)],
            diameter=mm(3.2))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.KNOB_H - 4.5), operation="cut", targets=["Knob"])
    # D bore for the shaft (the flat towards +X)
    rb = P.SHAFT_D / 2 + P.SHAFT_FIT
    s.c("solid.cylinder", radius=mm(rb), height=mm(P.SHAFT_LEN), base=[P.KNOB_X, P.KNOB_Y, zb + hn - 0.01],
        operation="cut", targets=["Knob"])
    flat = P.SHAFT_FLAT - P.SHAFT_D / 2 + P.SHAFT_FIT
    s.c("solid.box", length=mm(rb + 1.0 - flat), width=mm(2 * rb + 1.0), height=mm(P.SHAFT_LEN),
        corner=[P.KNOB_X + flat, P.KNOB_Y - rb - 0.5, zb + hn - 0.01], operation="join", targets=["Knob"])


# ---- Mock-ups of the modules (for the interference check and the pictures) ----

def mockups(s: Script) -> list[str]:
    names: list[str] = []
    for b in S.parts():
        body = "M_" + b.name
        o = b.f.at(0.0, 0.0, -b.h[2])
        n = s.sketch(plane(o, b.f.u, b.f.v), "Mock")
        s.rect(0.0, 0.0, 2 * b.h[0], 2 * b.h[1])
        if b.name == "oled_pcb":
            # the board's holes, so the guide pins do not count as overlaps
            for x, y in S.oled_holes():
                s.c("sketch.circle.center", center=[x, y], diameter=mm(P.PIN_D + 0.4))
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(2 * b.h[2]), body_name=body, operation="new")
        names.append(body)
    ax, ay, az = S.encoder_top()
    s.c("solid.cylinder", diameter=mm(7.0), height=mm(7.0), base=[ax, ay, az], body_name="M_bushing",
        operation="new")
    s.c("solid.cylinder", diameter=mm(P.SHAFT_D), height=mm(13.0), base=[ax, ay, az + 7.0], body_name="M_shaft",
        operation="new")
    s.c("solid.cylinder", diameter=mm(11.0), height=mm(2.0), base=[ax, ay, P.SEAT_Z], body_name="M_nut",
        operation="new")
    names += ["M_bushing", "M_shaft", "M_nut"]
    # the heat-set inserts, set 0.1 mm below the bosses' bottoms (their knurl is in the cover by design)
    for i, (x, y) in enumerate(P.SCREWS):
        s.c("solid.cylinder", diameter=mm(P.INSERT[0]), height=mm(P.INSERT[1]), base=[x, y, P.BASE_T + 0.1],
            body_name=f"M_insert{i}", operation="new")
    names += inserts()
    return names


def inserts() -> list[str]:
    return [f"M_insert{i}" for i in range(len(P.SCREWS))]


# ---- Running ----

def cli() -> str:
    return os.environ.get("SOLIDCRAFT_CLI", "solidcraft-cli")


def run(script: Path, extra: list[str], timeout: int = 3600) -> subprocess.CompletedProcess[str]:
    cmd = [cli(), "run", str(script), *extra]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    print(f"  {' '.join(cmd[1:3])}: {time.time() - t0:.0f} s, exit {r.returncode}")
    if r.returncode:
        print(r.stderr[-3000:])
    return r


def snapshot(design: Path, out: Path, args: list[str]) -> None:
    cmd = [cli(), "snapshot", "--in", str(design), "--out", str(out), "--width", "1400", "--height", "950",
           "--no-grid", "--no-axes", "--quality", "fine", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if r.returncode:
        print("snapshot failed:", r.stderr[-1500:])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-ribs", action="store_true", help="the cover without the optimised ribs")
    ap.add_argument("--no-pictures", action="store_true")
    ap.add_argument("--pictures-only", action="store_true", help="only render the pictures of out/enclosure.sc")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    if a.pictures_only:
        pictures(OUT / "enclosure.sc")
        return
    s = Script()
    if a.no_ribs:
        # only the cover, for verify_fea.py
        cover(s, None)
        s.tidy()
        s.c("inspect.measure", bodies=["Cover"])
        s.c("file.export_stl", path=str(OUT / "cover_noribs.stl"), bodies=["Cover"], quality="fine")
        script = OUT / "script_noribs.json"
        script.write_text(json.dumps({"commands": s.cmds}, indent=1), encoding="utf-8")
        res_path = OUT / "build_noribs.json"
        if run(script, ["--results", "--json-out", str(res_path), "--quiet"]).returncode:
            sys.exit(1)
        report(res_path)
        return
    cover(s, load_ribs())
    base(s)
    knob(s)
    mocks = mockups(s)
    parts = ["Cover", "Base", "Knob"]
    s.tidy()
    s.c("inspect.measure", bodies=parts)
    s.c("inspect.interference", bodies=parts + mocks,
        exclude_pairs=[["M_shaft", "Knob"], ["M_bushing", "M_nut"], ["M_bushing", "M_encoder"],
                       ["M_shaft", "M_bushing"], ["M_encoder", "M_encoder_pcb"], ["M_oled_glass", "M_oled_pcb"],
                       ["M_esp", "M_esp_usb"], ["M_tp", "M_tp_usb"]] + [[m, "Cover"] for m in inserts()])
    design = OUT / "enclosure.sc"
    s.c("file.export_step", path=str(OUT / "enclosure.step"), bodies=parts)
    s.c("file.export_step", path=str(OUT / "assembly.step"))
    # the cover and the base already stand on their print faces at Z = 0 (they stay where the model has them, so
    # verify_fea.py finds the loads); the knob is laid on its bottom
    for b in ("Cover", "Base"):
        s.c("file.export_stl", path=str(OUT / f"{b.lower()}.stl"), bodies=[b], quality="fine")
    s.c("body.print_face", body="Knob", point=[P.KNOB_X + (P.NUT_RECESS_D / 2 + P.KNOB_D / 2) / 2, P.KNOB_Y,
                                               knob_bottom()])
    s.c("body.print_face", body="Cover", point=[0.0, -(P.PLAN_B - P.WALL / 2), 0.0])
    s.c("body.print_face", body="Base", point=[0.0, 0.0, 0.0])
    s.c("file.export_stl", path=str(OUT / "knob.stl"), bodies=["Knob"], quality="fine", lay_on_print_faces=True)
    s.c("file.export_3mf", path=str(OUT / "enclosure.3mf"), bodies=parts, quality="fine", lay_on_print_faces=True)
    script = OUT / "script.json"
    script.write_text(json.dumps({"commands": s.cmds}, indent=1), encoding="utf-8")
    print(f"{len(s.cmds)} commands -> {script.name}")
    res_path = OUT / "build.json"
    r = run(script, ["--results", "--json-out", str(res_path), "--save", str(design), "--quiet"])
    if r.returncode:
        sys.exit(1)
    report(res_path)
    if not a.no_pictures:
        pictures(design)


def report(res_path: Path) -> None:
    res: list[Json] = json.loads(res_path.read_text(encoding="utf-8"))
    for item in res:
        if "interferences" in item:
            hits: list[Json] = item["interferences"]
            print(f"interference check: {len(hits)} overlaps, {len(item.get('unchecked', []))} pairs unchecked")
            for h in hits:
                print(f"  {h['a']} x {h['b']}: {h.get('volume_mm3', 0):.2f} mm3")
        bodies: list[Json] = item.get("bodies") or []
        if bodies and all("definition" in b for b in bodies):
            stray = [str(b["name"]) for b in bodies
                     if b["name"] not in ("Cover", "Base", "Knob") and not str(b["name"]).startswith("M_")]
            print(f"bodies: {len(bodies)}" + (f", STRAY: {stray}" if stray else ", no stray ones"))
        if bodies and isinstance(bodies[0], dict) and "volume_mm3" in bodies[0]:  # pyright: ignore[reportUnnecessaryIsInstance]
            for b in bodies:
                v: float = b.get("volume_mm3") or 0.0
                print(f"  {b['name']}: {'closed' if b.get('closed') else 'OPEN'}, {v / 1000:.1f} cm3, "
                      f"PLA {v / 1000 * 1.24:.0f} g, "
                      f"box {[round(x, 1) for x in b['bbox']['min']]} .. {[round(x, 1) for x in b['bbox']['max']]}")


def pictures(design: Path) -> None:
    def body(spec: str) -> list[str]:
        return ["--body", spec]

    hide_mocks = [a for b in [f"M_{p.name}" for p in S.parts()] + ["M_bushing", "M_shaft", "M_nut"] + inserts()
                  for a in body(f"{b}:opacity=0")]
    brass = [a for m in inserts() for a in body(f"{m}:color=#c9a227")]
    look = body("Cover:color=#e9e6df") + body("Base:color=#3b3f45") + body("Knob:color=#c8692c") + brass
    cam_front = '{"target":[0,0,18],"yaw":-2.25,"pitch":0.5,"distance":165}'
    cam_back = '{"target":[0,0,15],"yaw":0.85,"pitch":0.35,"distance":165}'
    snapshot(design, OUT / "view_front.png", ["--camera", cam_front, *look, *hide_mocks])
    snapshot(design, OUT / "view_back.png", ["--camera", cam_back, *look, *hide_mocks])
    inside = body("Cover:opacity=0.25,color=#e9e6df") + body("Base:color=#3b3f45") + body("Knob:opacity=0.3") + brass
    snapshot(design, OUT / "view_inside.png", ["--camera", cam_front, *inside])
    snapshot(design, OUT / "view_section.png", ["--camera", '{"target":[0,0,18],"yaw":-1.5708,"pitch":0.05,'
                                                '"distance":140}', "--section", "x=0", *look])


if __name__ == "__main__":
    main()
