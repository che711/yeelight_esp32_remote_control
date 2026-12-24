"""Builds the enclosure as a B-rep model in SolidCraft (its command-line tool runs a script of commands) and exports
the parts for printing.

  python build_cad.py            the cover with the ribs from out/ribs.json (run topopt.py and ribs.py first)
  python build_cad.py --draft    the whole model without the ribs and without the pictures: a quick fit check
  python build_cad.py --no-ribs  only the cover without the ribs (for comparison: verify_fea.py)

Writes to out/:
  enclosure.sc       the SolidCraft design with its history (open it in SolidCraft)
  enclosure.step     cover, base and knob; assembly.step - with the modules' mock-ups
  cover.stl, base_v2.stl, knob.stl  laid on their print faces (the cover on its top, the knob on its bottom);
                     base.stl is the first base, a flat plate: this script no longer makes it
  enclosure.3mf      all three parts laid on their print faces
  cover_model.stl    the cover where the model has it (for verify_fea.py); cover_noribs.stl (--no-ribs) the same
                     without the ribs
  build.json         the replies of every command; *.png - pictures

The shape: the plan is a curvature-continuous superellipse (periodic fit spline) extruded up to the flat top, with a
45° chamfer round the top (the cover prints top down, so the edge must not overhang). The inside is the plan offset
by the wall, with a chamfer that keeps the skin WALL thick under the outer one.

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

    def poly(self, pts: list[tuple[float, float]]) -> None:
        self.c("sketch.line", points=[list(p) for p in pts] + [list(pts[0])])


def xy_plane(z: float) -> Json:
    return plane((0.0, 0.0, z), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))


def yz_plane(x: float) -> Json:
    """Sketch x along world Y, sketch y along world Z; the normal is +X."""
    return plane((x, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def xz_plane(y: float) -> Json:
    """Sketch x along world X, sketch y along world Z; the normal is -Y."""
    return plane((0.0, y, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))


# ---- Cover ----

def plan_prism(s: Script, inset: float, z0: float, body: str, height: float, **params: Any) -> None:
    n = s.sketch(xy_plane(z0), "Plan")
    s.c("sketch.spline.fit_point", points=[list(p) for p in S.plan_points(inset)], periodic=True)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(height), body_name=body, **params)


def load_ribs() -> list[Json]:
    path = OUT / "ribs.json"
    if not path.exists():
        sys.exit("out/ribs.json is missing: run topopt.py and ribs.py first, or build with --draft or --no-ribs")
    data: list[Json] = json.loads(path.read_text(encoding="utf-8"))
    return data


def cover(s: Script, ribs: list[Json] | None) -> None:
    top_in = S.inner_top_z()
    plan_prism(s, 0.0, 0.0, "Outer", P.TOP_Z)
    s.c("solid.chamfer", body="Outer", distance=mm(P.TOP_CHAMFER), edges=[[0.0, -P.PLAN_B, P.TOP_Z]])
    plan_prism(s, P.WALL, -1.0, "Inner", top_in + 1.0)
    s.c("solid.chamfer", body="Inner", distance=mm(S.inner_chamfer()), edges=[[0.0, -(P.PLAN_B - P.WALL), top_in]])

    # The ribs, the screw bosses and the pads over the cell are cut out of the inner body before the shell is made:
    # Outer - Inner then leaves them fused to the skin. Joining them to the finished shell instead would put their
    # tops on the skin's inner face (coincident surfaces), which SMLib's boolean cannot trace; this way every
    # intersection is a transversal one, and the solid is the same.
    frame = bosses(s)
    tools = frame[1:] + cell_pads(s)
    if ribs:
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
            tools.append(body)
    # one body of every boss, pad and rib (one_body: the pieces that share no face stay in it too); planar and
    # cylindrical booleans only, so cheap
    s.c("solid.combine", target=frame[0], tools=tools, operation="join", touching="one_body")
    s.c("solid.combine", target="Inner", tools=[frame[0]], operation="cut")
    s.c("solid.combine", target="Outer", tools=["Inner"], operation="cut")
    s.c("body.rename", body="Outer", name="Cover")
    # the heat-set inserts: a hole for a longer screw's end, then the insert's wider hole over it (cut from below the
    # bosses, so it does not start on a face) and a lead-in at its mouth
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

    # openings: the bushing, the screen, the USB sockets in the back wall, the switch
    s.c("solid.hole", position=[P.KNOB_X, P.KNOB_Y, P.TOP_Z], direction=[0.0, 0.0, -1.0],
        diameter=mm(P.BUSHING_HOLE_D), depth=mm(P.WALL + 1.0), targets=["Cover"])
    screen(s, "Cover")
    for c in S.usb_centres().values():
        n = s.sketch(xz_plane(S.wall_y(c[0], P.WALL / 2)), "Usb")
        s.rect(c[0], c[2], P.USB_CUT_W, P.USB_CUT_H, P.USB_CUT_H / 2 - 0.05)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(8), direction="symmetric", operation="cut", targets=["Cover"])
        # the recess for the plug's overmould: sketched 1 mm outside the wall, cut inwards (the plane's normal is -Y)
        rw, rh, rd = P.USB_RECESS
        n = s.sketch(xz_plane(S.wall_y(c[0]) + 1.0), "UsbRecess")
        s.rect(c[0], c[2], rw, rh, 2.0)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(1.0 + rd), operation="cut", targets=["Cover"])
    sx, sy, sz = S.switch_centre()
    n = s.sketch(yz_plane(S.wall_x(sy, P.WALL / 2)), "SwitchSlot")
    s.rect(sy, sz, P.SWITCH_SLOT[0], P.SWITCH_SLOT[1], 0.8)
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(6), direction="symmetric", operation="cut", targets=["Cover"])
    switch_rails(s)
    vents(s, "Cover")


def vents(s: Script, body: str) -> None:
    """The 45° slots of the cover's walls or of the base plate. A cut through a wall reaches 1.5 mm past its faces, so
    it leaves the ribs and the bosses inside alone."""
    width, step = P.VENT_SLOT
    planes = {"back": xz_plane(S.wall_y(0.0, P.WALL / 2)), "left": yz_plane(-S.wall_x(0.0, P.WALL / 2)),
              "right": yz_plane(S.wall_x(0.0, P.WALL / 2)),
              # sketch x along world Y, sketch y along world X
              "base": plane((0.0, 0.0, P.BASE_T / 2 - P.BASE_DROP), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0))}
    for name, wall, a0, z0, drop, run, count in P.VENT_GROUPS:
        if (wall == "base") != (body == "Base"):
            continue
        n = s.sketch(planes[wall], "VentSlots")
        for k in range(count):
            a = a0 + k * step
            s.c("sketch.slot.center_to_center", p0=[a, z0], p1=[a + run * drop, z0 - drop], width=mm(width))
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm((P.BASE_T if wall == "base" else P.WALL) + 3.0),
            direction="symmetric", operation="cut", targets=[body], name=f"Vent slots, {name}")


def switch_rails(s: Script) -> None:
    """Two rails on the inner wall either side of the switch's body. Their upper ends slope at 45° down from the
    wall, so they print without support with the cover upside down; a drop of hot glue holds the switch between."""
    sx, sy, sz = S.switch_centre()
    b = P.SWITCH_BODY
    t = P.SWITCH_RAIL_T
    depth = b[1] + 0.6           # from the wall's inner face to the body's back, and 0.6 into the wall
    x_in = sx - b[1]
    x_w = sx + 0.6
    z0, z1 = sz - b[2] / 2 - 1.0, sz + b[2] / 2 + 1.0
    for side in (-1.0, 1.0):
        y = sy + side * (b[0] / 2 + 0.2 + t / 2)
        n = s.sketch(xz_plane(y), "SwitchRail")
        s.poly([(x_w, z0), (x_in, z0), (x_in, z1 - depth), (x_w, z1)])
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(t), direction="symmetric", operation="join", targets=["Cover"])


def screen(s: Script, body: str) -> None:
    """The window through the top, the recess for the glass behind it and the 4 guide pins for the board."""
    f = S.screen_frame()
    fo = S.oled_frame()
    # the recess, started a little inside the cavity so the cut does not begin on the top's inner face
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
    # the pins stand on the recess's floor (the two by the glass's ribbon) or on the top's inner face (the two by the
    # header); with the cover printed top down they grow straight up
    n = s.sketch(plane(fo.at(0.0, 0.0, P.GLASS_POCKET_DEPTH), fo.u, fo.v), "Pins")
    for x, y in S.oled_holes():
        s.c("sketch.circle.center", center=[x, y], diameter=mm(P.PIN_D))
    s.done()
    s.c("solid.extrude", sketch=n, distance=mm(P.GLASS_POCKET_DEPTH + P.PIN_H), direction="negative",
        operation="join", targets=[body])
    s.c("solid.chamfer", body=body, distance=mm(P.PIN_TIP),
        edges=[list(fo.at(x, y + P.PIN_D / 2, -P.PIN_H)) for x, y in S.oled_holes()])


def bosses(s: Script) -> list[str]:
    """The screw bosses: columns from BASE_T up through the skin, each with a web to the nearest wall so no
    thin slit is left between them. Cut out of the inner body, so only the part inside the cavity stays."""
    names: list[str] = []
    # one body per boss: an extrude of disjoint profiles makes a body of each
    for i, (x, y) in enumerate(P.SCREWS):
        name = f"Boss{i}"
        n = s.sketch(xy_plane(P.BASE_T), "Boss")
        s.c("sketch.circle.center", center=[x, y], diameter=mm(P.BOSS_D))
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(P.TOP_Z), body_name=name, operation="new")
        n = s.sketch(xy_plane(P.BASE_T), "BossWeb")
        if abs(y) > abs(x) * P.PLAN_B / P.PLAN_A:
            s.rect(x, y + math.copysign(4.0, y), P.BOSS_D * 0.7, 8.0)
        else:
            s.rect(x + math.copysign(4.0, x), y, 8.0, P.BOSS_D * 0.7)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(P.TOP_Z), operation="join", targets=[name])
        names.append(name)
    return names


def cell_pads(s: Script) -> list[str]:
    """Two pads under the top that stop the cell CELL_PAD[2] above it, so it cannot lift out of its saddles."""
    lx, ly, gap = P.CELL_PAD
    z0 = S.cell_bottom() + P.CELL_D + gap
    names: list[str] = []
    # one extrude per pad: an extrude of disjoint profiles makes a body of each, under names of its own
    for i, x in enumerate((-P.SADDLE_X, P.SADDLE_X)):
        n = s.sketch(xy_plane(z0), "CellPad")
        s.rect(x, P.CELL_Y, lx, ly)
        s.done()
        name = f"CellPad{i}"
        s.c("solid.extrude", sketch=n, distance=mm(P.TOP_Z - z0), body_name=name, operation="new")
        names.append(name)
    return names


# ---- Base ----

def base(s: Script) -> None:
    """A tray that continues the cover's walls down: the floor, the walls, a lip inside the cover's rim and a post
    under each of the cover's bosses. Nothing stands on the floor: the modules are fixed in the cover."""
    base_shell(s)
    base_cavity(s)
    base_vents(s)
    base_screws(s)


def base_shell(s: Script) -> None:
    """The solid outside: the plan from the bottom up to the cover's rim, and the lip on it."""
    bottom = -P.BASE_DROP
    inset = P.WALL + P.CLEAR
    plan_prism(s, 0.0, bottom, "Base", P.BASE_DROP, operation="new", name="Base walls")
    s.c("solid.chamfer", body="Base", distance=mm(P.BASE_CHAMFER), edges=[[0.0, -P.PLAN_B, bottom]],
        name="Base bottom chamfer")
    # the lip starts inside the solid and stops POST_GAP short of the cover's bosses
    z0, z1 = bottom + 1.0, P.BASE_T - P.POST_GAP
    plan_prism(s, inset, z0, "BaseLip", z1 - z0, operation="new", name="Lip")
    s.c("solid.chamfer", body="BaseLip", distance=mm(P.LIP_CHAMFER), edges=[[0.0, -(P.PLAN_B - inset), z1]],
        name="Lip lead-in")
    for name, x0, x1 in lip_notches():
        s.c("solid.box", length=mm(x1 - x0), width=mm(12.0), height=mm(z1 - z0 + 2.0), corner=[x0, 20.0, z0 - 1.0],
            operation="cut", targets=["BaseLip"], name=f"Lip notch, {name}")
    s.c("solid.combine", target="Base", tools=["BaseLip"], operation="join", name="Join the lip")


def lip_notches() -> list[tuple[str, float, float]]:
    """Where the lip is left out, along X: behind each board, between the back posts."""
    back = [x for x, y in P.SCREWS if y > 0]
    left, right = min(back) + P.POST_D / 2, max(back) - P.POST_D / 2
    return [(name, max(left, b.cx - b.sx / 2 - P.LIP_NOTCH), min(right, b.cx + b.sx / 2 + P.LIP_NOTCH))
            for name, b in S.board_boxes().items()]


def base_cavity(s: Script) -> None:
    """The inside, cut as one body. The posts are cut out of that body first, so they stay fused to the floor and
    the walls, as the cover's bosses do."""
    z0, z1 = P.BASE_T - P.BASE_DROP, P.BASE_T + 2.0
    plan_prism(s, P.WALL + P.CLEAR + P.LIP_T, z0, "BaseCavity", z1 - z0, operation="new", name="Cavity")
    # behind the boards only the wall itself stays, down to the floor
    for name, x0, x1 in lip_notches():
        y1 = min(S.wall_y(x0, P.WALL), S.wall_y(x1, P.WALL))
        s.c("solid.box", length=mm(x1 - x0), width=mm(y1 - 20.0), height=mm(1.0 - z0), corner=[x0, 20.0, z0],
            operation="join", targets=["BaseCavity"], name=f"Cavity behind the board, {name}")
    for i, (x, y) in enumerate(P.SCREWS):
        s.c("solid.cylinder", diameter=mm(P.POST_D), height=mm(z1 - z0 + 2.0), base=[x, y, z0 - 1.0],
            operation="cut", targets=["BaseCavity"], name=f"Screw post {i + 1}")
    s.c("solid.combine", target="Base", tools=["BaseCavity"], operation="cut", name="Hollow the base")


def base_vents(s: Script) -> None:
    """Slots through the floor under the boards, and the slanted ones between them."""
    for name, bd in S.board_boxes().items():
        n = s.sketch(xy_plane(-P.BASE_DROP - 1.0), "Vent")
        count = 4 if name == "tp" else 3
        for k in range(count):
            y = bd.cy + (k - (count - 1) / 2) * 4.5
            s.rect(bd.cx, y, P.VENT[0], P.VENT[1], P.VENT[1] / 2 - 0.05)
        s.done()
        s.c("solid.extrude", sketch=n, distance=mm(P.BASE_T + 2.0), operation="cut", targets=["Base"],
            name=f"Vents under the board, {name}")
    vents(s, "Base")


def base_screws(s: Script) -> None:
    """Bores from below for the screws' heads, countersunk holes at their ends, recesses for the rubber feet."""
    bottom = -P.BASE_DROP
    for i, (x, y) in enumerate(P.SCREWS):
        s.c("solid.cylinder", diameter=mm(P.SCREW_BORE_D), height=mm(1.0 - P.SCREW_SEAT - bottom),
            base=[x, y, bottom - 1.0], operation="cut", targets=["Base"], name=f"Screw head bore {i + 1}")
        s.c("solid.hole", position=[x, y, -P.SCREW_SEAT], direction=[0, 0, 1], clearance="M3", head="ISO 10642",
            head_gap=mm(P.SCREW_HEAD_GAP), targets=["Base"], name=f"Screw hole {i + 1}")
    # cylinders started just below the bottom: an extrude from a sketch on the bottom face's own plane makes SMLib's
    # boolean fail
    for i, (x, y) in enumerate(P.FEET):
        s.c("solid.cylinder", diameter=mm(P.FOOT_D), height=mm(P.FOOT_DEPTH + 0.01), base=[x, y, bottom - 0.01],
            operation="cut", targets=["Base"], name=f"Foot recess {i + 1}")


# ---- Knob ----

def knob_bottom() -> float:
    return P.TOP_Z + P.KNOB_GAP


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
    # round bore for the shaft (the encoder's shaft has no D flat; a D bore did not fit it)
    rb = P.SHAFT_D / 2 + P.SHAFT_FIT
    s.c("solid.cylinder", radius=mm(rb), height=mm(P.SHAFT_LEN), base=[P.KNOB_X, P.KNOB_Y, zb + hn - 0.01],
        operation="cut", targets=["Knob"])


# ---- Mock-ups of the modules (for the interference check and the pictures) ----

def mockups(s: Script) -> list[str]:
    names: list[str] = []
    for b in S.parts():
        body = "M_" + b.name
        if b.name == "battery":
            x0, x1 = S.cell_x()
            s.c("solid.cylinder", diameter=mm(P.CELL_D - 0.2), height=mm(x1 - x0),
                base=[x0, P.CELL_Y, S.cell_axis_z()], axis="X", body_name=body, operation="new")
            names.append(body)
            continue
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
    s.c("solid.cylinder", diameter=mm(11.0), height=mm(2.0), base=[ax, ay, P.TOP_Z], body_name="M_nut",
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


def mock_names() -> list[str]:
    return [f"M_{p.name}" for p in S.parts()] + ["M_bushing", "M_shaft", "M_nut"] + inserts()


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
    ap.add_argument("--no-ribs", action="store_true", help="only the cover, without the optimised ribs")
    ap.add_argument("--draft", action="store_true", help="the whole model without the ribs and the pictures")
    ap.add_argument("--no-pictures", action="store_true")
    ap.add_argument("--pictures-only", action="store_true", help="only render the pictures of out/enclosure.sc")
    ap.add_argument("--script-only", action="store_true",
                    help="only write out/script.json (to run it in the SolidCraft app, e.g. through its MCP batch)")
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
    cover(s, None if a.draft else load_ribs())
    base(s)
    knob(s)
    mocks = mockups(s)
    parts = ["Cover", "Base", "Knob"]
    s.tidy()
    s.c("inspect.measure", bodies=parts)
    s.c("inspect.interference", bodies=parts + mocks,
        exclude_pairs=[["M_shaft", "Knob"], ["M_bushing", "M_nut"], ["M_bushing", "M_encoder"],
                       ["M_shaft", "M_bushing"], ["M_encoder", "M_encoder_pcb"], ["M_oled_glass", "M_oled_pcb"],
                       ["M_esp", "M_esp_usb"], ["M_tp", "M_tp_usb"], ["M_bushing", "Cover"]]
        + [[m, "Cover"] for m in inserts()])
    design = OUT / "enclosure.sc"
    s.c("file.export_step", path=str(OUT / "enclosure.step"), bodies=parts)
    s.c("file.export_step", path=str(OUT / "assembly.step"))
    # the cover where the model has it, for verify_fea.py (it finds the loads by the model's coordinates)
    s.c("file.export_stl", path=str(OUT / "cover_model.stl"), bodies=["Cover"], quality="fine")
    s.c("body.print_face", body="Knob", point=[P.KNOB_X + (P.NUT_RECESS_D / 2 + P.KNOB_D / 2) / 2, P.KNOB_Y,
                                               knob_bottom()])
    s.c("body.print_face", body="Cover", point=[0.0, 0.0, P.TOP_Z])
    s.c("body.print_face", body="Base", point=[0.0, -10.0, -P.BASE_DROP])
    for b in parts:
        stl = "base_v2" if b == "Base" else b.lower()
        s.c("file.export_stl", path=str(OUT / f"{stl}.stl"), bodies=[b], quality="fine",
            lay_on_print_faces=True)
    s.c("file.export_3mf", path=str(OUT / "enclosure.3mf"), bodies=parts, quality="fine", lay_on_print_faces=True)
    script = OUT / "script.json"
    script.write_text(json.dumps({"commands": s.cmds}, indent=1), encoding="utf-8")
    print(f"{len(s.cmds)} commands -> {script.name}")
    if a.script_only:
        return
    res_path = OUT / "build.json"
    r = run(script, ["--results", "--json-out", str(res_path), "--save", str(design), "--quiet"])
    if r.returncode:
        sys.exit(1)
    report(res_path)
    if not (a.no_pictures or a.draft):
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

    hide_mocks = [a for b in mock_names() for a in body(f"{b}:opacity=0")]
    brass = [a for m in inserts() for a in body(f"{m}:color=#c9a227")]
    look = body("Cover:color=#e9e6df") + body("Base:color=#3b3f45") + body("Knob:color=#c8692c") + brass
    cam_front = '{"target":[0,0,14],"yaw":0.85,"pitch":0.55,"distance":150}'
    cam_back = '{"target":[0,0,12],"yaw":-2.25,"pitch":0.45,"distance":150}'
    snapshot(design, OUT / "view_front.png", ["--camera", cam_front, *look, *hide_mocks])
    snapshot(design, OUT / "view_back.png", ["--camera", cam_back, *look, *hide_mocks])
    inside = body("Cover:opacity=0.25,color=#e9e6df") + body("Base:color=#3b3f45") + body("Knob:opacity=0.3") + brass
    snapshot(design, OUT / "view_inside.png", ["--camera", cam_front, *inside])
    snapshot(design, OUT / "view_section.png", ["--camera", '{"target":[0,0,16],"yaw":-1.5708,"pitch":0.05,'
                                                '"distance":120}', "--section", f"x={P.KNOB_X}", *look])


if __name__ == "__main__":
    main()
