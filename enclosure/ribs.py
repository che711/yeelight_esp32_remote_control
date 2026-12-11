"""Turns the topology optimisation's result into ribs the CAD model can carry.

The optimiser (topopt.py) puts material under the top as deep plates: a frame round the encoder whose legs run to
the front screw bosses, and a frame round the screen whose legs run down to the back bosses. Each plate becomes a
flat rib in a vertical plane (RIB_LINES below, picked from the optimiser's picture). The rib's top runs along
the middle of the skin (so the rib meets only the skin's inner face and never shows outside); its lower edge
follows how deep the optimiser's material reaches along the rib, smoothed into a spline, and stops short of every
module's space. Where a rib reaches a wall it goes 0.8 mm into it.

Run after topopt.py:  python ribs.py   ->  out/ribs.json
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

import params as P
import shape as S
from topopt import outer_sd

FloatArray = NDArray[np.float64]
OUT = Path(__file__).resolve().parent / "out"

RIB_T = 2.0            # rib thickness: 5 lines of a 0.4 mm nozzle
RIB_STEP = 1.0         # samples along a rib
MIN_DEPTH = 2.5        # a rib shallower than this below the skin is left out there
KEEPOUT_GAP = 0.6      # gap between a rib and a module's space
LOWER_STAGGER = 0.6    # see extract()

# (name, start, end) in plan: the middle lines of the optimiser's plates. A rib's side must not graze the inner
# edge blend (TOP_FILLET - WALL wide along the walls): the CAD kernel refuses such near-tangent crossings, so the back
# rib stays in front of the blend and the back legs end where the bosses take over.
RIB_LINES: tuple[tuple[str, tuple[float, float], tuple[float, float]], ...] = (
    ("knob_left", (-12.6, -35.0), (-12.6, -6.0)),
    ("knob_right", (12.6, -35.0), (12.6, -6.0)),
    ("knob_front", (-16.0, -31.0), (16.0, -31.0)),
    ("knob_leg_left", (-12.6, -28.0), (-19.0, -34.2)),
    ("knob_leg_right", (12.6, -28.0), (19.0, -34.2)),
    ("screen_left", (-18.0, 2.0), (-18.0, 40.0)),
    ("screen_right", (18.0, 2.0), (18.0, 40.0)),
    ("back_left", (-32.0, 31.0), (-18.0, 31.0)),     # none between the screen's ribs: the OLED's header is there
    ("back_right", (18.0, 31.0), (32.0, 31.0)),
    ("back_leg_left", (-18.0, 31.0), (-44.0, 16.4)),
    ("back_leg_right", (18.0, 31.0), (44.0, 16.4)),
)


@dataclass
class Rib:
    name: str
    p0: tuple[float, float]          # where the kept part starts (plan)
    p1: tuple[float, float]
    thickness: float
    lower: list[tuple[float, float]]  # (s, z): the lower edge, s along the rib from p0
    upper: list[tuple[float, float]]  # (s, z): along the middle of the skin


def _load() -> tuple[FloatArray, FloatArray, float]:
    d = np.load(OUT / "topopt.npz")
    dens = np.asarray(d["dens"], dtype=np.float64)
    design = np.asarray(d["design"], dtype=np.bool_)
    material = np.where(design, dens, 0.0)
    return material, np.asarray(d["origin"], dtype=np.float64), float(d["h"])


def _smooth(z: FloatArray, n: int) -> FloatArray:
    if len(z) < n:
        return z
    k = np.ones(n) / n
    pad = np.concatenate([np.full(n // 2, z[0]), z, np.full(n - 1 - n // 2, z[-1])])
    return np.convolve(pad, k, mode="valid")


def skin_middle(x: float, y: float, frac: float) -> float:
    """The highest Z at (x, y) that lies `frac` of the way through the skin (from outside)."""
    zs = np.arange(float(S.top_z(0.0, P.PLAN_B)) + 2.0, 0.0, -0.05)
    pts = np.stack([np.full(len(zs), x), np.full(len(zs), y), zs], axis=1)
    d = outer_sd(pts)
    for thr in (-P.WALL * frac, -P.WALL / 4):
        k = np.flatnonzero(d <= thr)
        if len(k):
            return float(zs[k[0]])
    return float(S.top_z(x, y)) - P.WALL / 2


def inside_walls(x: float, y: float) -> bool:
    """The point lies inside the walls' inner face, or at most 0.8 mm into the wall."""
    pts = S.plan_points(P.WALL - 0.8, 720)
    arr = np.array(pts)
    ang = np.arctan2(arr[:, 1] / P.PLAN_B, arr[:, 0] / P.PLAN_A)
    a = math.atan2(y / P.PLAN_B, x / P.PLAN_A)
    k = int(np.argmin(np.abs(np.angle(np.exp(1j * (ang - a))))))
    return math.hypot(x / P.PLAN_A, y / P.PLAN_B) <= math.hypot(arr[k, 0] / P.PLAN_A, arr[k, 1] / P.PLAN_B)


def extract(name: str, a: tuple[float, float], b: tuple[float, float],
            material: FloatArray, origin: FloatArray, h: float) -> Rib | None:
    nx, ny, nz = (int(v) for v in material.shape)
    centres_z: FloatArray = origin[2] + h * (np.arange(nz) + 0.5)
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    ss = np.arange(0.0, length + 1e-9, RIB_STEP)
    low = np.full(len(ss), np.nan)
    ceiling = np.zeros(len(ss))
    for n, s in enumerate(ss):
        x, y = ax + ux * s, ay + uy * s
        ceiling[n] = float(S.top_z(x, y)) - P.WALL
        if not inside_walls(x, y):
            continue
        # the optimiser's material within a plate's thickness of this point
        i = int((x - origin[0]) / h)
        j = int((y - origin[1]) / h)
        if not (1 <= i < nx - 1 and 1 <= j < ny - 1):
            continue
        col = material[i - 1:i + 2, j - 1:j + 2, :].max(axis=(0, 1))
        hit = np.flatnonzero(col > 0.5)
        if len(hit):
            low[n] = centres_z[hit.min()] - h / 2
    ok = ~np.isnan(low)
    if not ok.any():
        return None
    # the longest run of samples with material
    runs: list[tuple[int, int]] = []
    start = -1
    for n, v in enumerate(ok):
        if v and start < 0:
            start = n
        if (not v or n == len(ok) - 1) and start >= 0:
            runs.append((start, n if v else n - 1))
            start = -1
    r0, r1 = max(runs, key=lambda r: r[1] - r[0])
    ss, low, ceiling = ss[r0:r1 + 1], low[r0:r1 + 1], ceiling[r0:r1 + 1]
    low = _smooth(low, 7)
    # keep out of the modules: scan down from the skin and stop above the first module's space
    boxes = S.keepouts(1.0)
    for n, s in enumerate(ss):
        x, y = ax + ux * s, ay + uy * s
        zz = np.arange(ceiling[n], low[n] - 0.25, -0.25)
        nxp, nyp = -uy * RIB_T / 2, ux * RIB_T / 2
        pts = np.concatenate([np.stack([np.full(len(zz), x + sgn * nxp), np.full(len(zz), y + sgn * nyp), zz], 1)
                              for sgn in (-1.0, 0.0, 1.0)])
        inside = np.zeros(len(pts), dtype=np.bool_)
        for bx in boxes:
            inside |= bx.grown(KEEPOUT_GAP).contains(pts)
        blocked = inside.reshape(3, len(zz)).any(axis=0)
        if blocked.any():
            low[n] = max(low[n], float(zz[int(np.argmax(blocked))]) + 0.25)
        low[n] = max(low[n], P.BASE_T + 0.5)
    deep = ceiling - low >= MIN_DEPTH
    if deep.sum() < 4:
        return None
    k0, k1 = int(np.argmax(deep)), len(deep) - 1 - int(np.argmax(deep[::-1]))
    ss, low = ss[k0:k1 + 1], low[k0:k1 + 1]
    low = _smooth(_smooth(low, 9), 5)
    p0 = (ax + ux * ss[0], ay + uy * ss[0])
    p1 = (ax + ux * ss[-1], ay + uy * ss[-1])
    s0 = ss[0]
    # crossing ribs must not have their edges at the same height (their faces would nearly coincide where they
    # cross, which the CAD kernel's booleans refuse): ribs along Y go 0.35 of the skin in, the others 0.7, and
    # the others' lower edge is LOWER_STAGGER higher (both often stop at the same module's top)
    along_y = abs(uy) > abs(ux)
    frac = 0.35 if along_y else 0.7
    if not along_y:
        low = low + LOWER_STAGGER
    # a point every ~4 mm for a calm spline
    count = max(3, int(round((ss[-1] - s0) / 4.0)) + 1)
    pick = np.unique(np.round(np.linspace(0, len(ss) - 1, count)).astype(np.int64))
    lower = [(round(float(ss[k] - s0), 2), round(float(low[k]), 2)) for k in pick]
    upper: list[tuple[float, float]] = []
    for k in range(len(ss)):
        z = round(skin_middle(ax + ux * ss[k], ay + uy * ss[k], frac), 2)
        if len(upper) >= 2 and abs((upper[-1][1] - upper[-2][1]) - (z - upper[-1][1])) < 0.05 and k != len(ss) - 1:
            upper[-1] = (round(float(ss[k] - s0), 2), z)   # straight on: drop the middle point
        else:
            upper.append((round(float(ss[k] - s0), 2), z))
    # the rib's ends: from the lower edge up to the skin
    lower[0] = (0.0, min(lower[0][1], upper[0][1] - MIN_DEPTH))
    lower[-1] = (upper[-1][0], min(lower[-1][1], upper[-1][1] - MIN_DEPTH))
    return Rib(name, p0, p1, RIB_T, lower, upper)


def main() -> None:
    material, origin, h = _load()
    ribs: list[Rib] = []
    for name, a, b in RIB_LINES:
        r = extract(name, a, b, material, origin, h)
        if r is None:
            print(f"{name}: no material along it, left out")
            continue
        depth = [u for _, u in r.lower]
        print(f"{name}: {math.hypot(r.p1[0] - r.p0[0], r.p1[1] - r.p0[1]):5.1f} mm long, "
              f"lower edge at z {min(depth):.1f}..{max(depth):.1f}")
        ribs.append(r)
    OUT.mkdir(exist_ok=True)
    (OUT / "ribs.json").write_text(json.dumps([asdict(r) for r in ribs], indent=1), encoding="utf-8")
    print(f"{len(ribs)} ribs -> {OUT / 'ribs.json'}")


if __name__ == "__main__":
    main()
