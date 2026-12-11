"""Topology optimisation of the cover's inner structure.

The cover's skin (WALL mm) is fixed; the optimiser decides where, inside the free space between the skin and the
modules, material makes the cover stiffest for a given amount of plastic. Method: SIMP (density method) on cube
voxels with 8-node hexahedra, a density filter and a Heaviside projection, an optimality-criteria update; the
equations are solved by a direct sparse solver (PARDISO through pypardiso).

Load cases (each counts in the objective, the sum of compliances):
  1. the knob pressed down (its push button)        KNOB_PRESS N on the well floor around the bushing
  2, 3. the knob pushed sideways along X and along Y   KNOB_SIDE N at the knob's middle, KNOB_ARM mm above the floor
  4. a finger on the screen                          SCREEN_PRESS N on the bezel round the window
  5. a palm on the back of the top                    PALM_PRESS N spread over the top behind the screen
The cover is held where the base plate holds it: at the bottoms of the four screw bosses (fixed) and, sideways,
along the rim (the plate's edge stands against the wall).

Run:  python topopt.py [--h 1.5] [--iters 72] [--volfrac 0.12] [--rmin 3.0]   (the defaults are the values used)
Writes out/topopt.npz (the densities on the grid, read by ribs.py) and prints the history.
"""
from __future__ import annotations

import argparse
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import numpy as np
from numpy.typing import NDArray
import scipy.sparse as sp

import params as P
import shape as S

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]
BoolArray = NDArray[np.bool_]

OUT = Path(__file__).resolve().parent / "out"

KNOB_PRESS = 25.0      # N
KNOB_SIDE = 10.0       # N
KNOB_ARM = 12.0        # mm
SCREEN_PRESS = 10.0    # N
PALM_PRESS = 40.0      # N
E_PLA = 3500.0         # MPa, for the deflections printed at the end
NU = 0.35


# ---- Geometry as a signed distance (negative inside the cover's outer body) ----

def _sd_plan(x: FloatArray, y: FloatArray) -> FloatArray:
    """Approximate signed distance to the plan's wall (a level set divided by its gradient)."""
    a, b, n = P.PLAN_A, P.PLAN_B, P.PLAN_N
    f = np.abs(x / a) ** n + np.abs(y / b) ** n
    gx = n * np.abs(x / a) ** (n - 1) / a
    gy = n * np.abs(y / b) ** (n - 1) / b
    g = np.hypot(gx, gy) + 1e-12
    # (f^(1/n) - 1) is a better-behaved level set; its gradient is f^(1/n-1)/n * grad f
    r = f ** (1.0 / n)
    gr = r / f.clip(1e-12) / n * g
    return (r - 1.0) / gr.clip(1e-9)


def _sd_top(x: FloatArray, y: FloatArray, z: FloatArray) -> FloatArray:
    """Approximate signed distance to the top surface (positive above it)."""
    eps = 0.05
    zt = S.top_z(x, y)
    dzdx = (S.top_z(x + eps, y) - S.top_z(x - eps, y)) / (2 * eps)
    dzdy = (S.top_z(x, y + eps) - S.top_z(x, y - eps)) / (2 * eps)
    return (z - zt) / np.sqrt(1.0 + dzdx ** 2 + dzdy ** 2)


def _round_intersection(d1: FloatArray, d2: FloatArray, r: float) -> FloatArray:
    """Intersection of two solids with a rolling-ball round of radius r along their crossing."""
    m = np.minimum(-r, np.maximum(d1, d2))
    return m + np.hypot(np.maximum(d1 + r, 0.0), np.maximum(d2 + r, 0.0))


def outer_sd(pts: FloatArray) -> FloatArray:
    """Signed distance to the cover's outer surface with the knob well and the screen pocket cut in.
    The bottom is open: the rim's plane is not a face of the skin."""
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    d = _round_intersection(_sd_plan(x, y), _sd_top(x, y, z), P.TOP_FILLET)
    # knob well: a cylinder from SEAT_Z upwards
    rw = np.hypot(x - P.KNOB_X, y - P.KNOB_Y) - P.WELL_D / 2
    well = np.maximum(rw, P.SEAT_Z - z)
    d = np.maximum(d, -well)
    # screen pocket: a rounded rectangle in the screen's plane, everything outside its floor
    f = S.screen_frame()
    q = pts - np.array(f.o)
    u, v, n = q @ np.array(f.u), q @ np.array(f.v), q @ np.array(f.n)
    rr = P.POCKET_R
    qx = np.abs(u) - (P.POCKET_W / 2 - rr)
    qy = np.abs(v) - (P.POCKET_H / 2 - rr)
    rect = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - rr
    pocket = np.maximum(rect, -n)
    return np.maximum(d, -pocket)


def openings(pts: FloatArray) -> BoolArray:
    """Holes through the skin: the bushing, the window, the USB sockets, the switch."""
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    hole = (np.hypot(x - P.KNOB_X, y - P.KNOB_Y) < P.BUSHING_HOLE_D / 2) & (z > P.SEAT_Z - P.WALL - 1)
    f = S.screen_frame()
    q = pts - np.array(f.o)
    u, v, n = q @ np.array(f.u), q @ np.array(f.v), q @ np.array(f.n)
    hole |= (np.abs(u) < P.WINDOW_W / 2) & (np.abs(v) < P.WINDOW_H / 2) & (n > -P.WALL - 1) & (n < 1)
    for c in S.usb_centres().values():
        hole |= (np.abs(y - c[1]) < P.USB_CUT_W / 2) & (np.abs(z - c[2]) < P.USB_CUT_H / 2) & \
                (np.abs(x - c[0]) < P.WALL + 2)
    sc = S.switch_centre()
    hole |= (np.abs(y - sc[1]) < P.SWITCH_SLOT[0] / 2) & (np.abs(z - sc[2]) < P.SWITCH_SLOT[1] / 2) & \
            (np.abs(x - sc[0]) < P.WALL + 2)
    return hole


def bosses(pts: FloatArray) -> BoolArray:
    """The screw bosses: columns from the base plate up into the skin."""
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    inside = np.zeros(len(pts), dtype=np.bool_)
    for bx, by in P.SCREWS:
        inside |= (np.hypot(x - bx, y - by) < P.BOSS_D / 2) & (z > P.BASE_T)
    return inside


# ---- Finite elements ----

def hex8_stiffness(e: float, nu: float, h: float) -> FloatArray:
    """24 x 24 stiffness of a cube of side h (2x2x2 Gauss points). Node order: (0,0,0) (1,0,0) (1,1,0)
    (0,1,0) (0,0,1) (1,0,1) (1,1,1) (0,1,1); DOFs x, y, z per node."""
    lam = e * nu / ((1 + nu) * (1 - 2 * nu))
    mu = e / (2 * (1 + nu))
    c = np.zeros((6, 6))
    c[:3, :3] = lam
    c[np.arange(3), np.arange(3)] = lam + 2 * mu
    c[np.arange(3, 6), np.arange(3, 6)] = mu
    corners = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                        [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], dtype=np.float64)
    g = 1 / math.sqrt(3)
    ke = np.zeros((24, 24))
    for gx in (-g, g):
        for gy in (-g, g):
            for gz in (-g, g):
                dn = np.zeros((8, 3))
                for i, (a, b, cc) in enumerate(corners):
                    dn[i, 0] = a * (1 + b * gy) * (1 + cc * gz) / 8
                    dn[i, 1] = b * (1 + a * gx) * (1 + cc * gz) / 8
                    dn[i, 2] = cc * (1 + a * gx) * (1 + b * gy) / 8
                dn *= 2 / h
                bm = np.zeros((6, 24))
                for i in range(8):
                    bm[0, 3 * i] = dn[i, 0]
                    bm[1, 3 * i + 1] = dn[i, 1]
                    bm[2, 3 * i + 2] = dn[i, 2]
                    bm[3, 3 * i] = dn[i, 1]
                    bm[3, 3 * i + 1] = dn[i, 0]
                    bm[4, 3 * i + 1] = dn[i, 2]
                    bm[4, 3 * i + 2] = dn[i, 1]
                    bm[5, 3 * i] = dn[i, 2]
                    bm[5, 3 * i + 2] = dn[i, 0]
                ke += bm.T @ c @ bm * (h / 2) ** 3
    return ke


@dataclass
class Grid:
    h: float
    origin: FloatArray              # the corner of element (0, 0, 0)
    shape: tuple[int, int, int]     # elements along x, y, z
    centres: FloatArray             # (nel, 3) of every grid element
    solid: BoolArray                # skin and bosses: always material
    design: BoolArray               # the optimiser decides
    active: BoolArray               # solid | design

    def node_index(self, i: IntArray, j: IntArray, k: IntArray) -> IntArray:
        nx, ny, _ = self.shape
        return i + (nx + 1) * (j + (ny + 1) * k)

    def node_xyz(self, nodes: IntArray) -> FloatArray:
        nx, ny, _ = self.shape
        i = nodes % (nx + 1)
        j = (nodes // (nx + 1)) % (ny + 1)
        k = nodes // ((nx + 1) * (ny + 1))
        return self.origin + self.h * np.stack([i, j, k], axis=1).astype(np.float64)


def make_grid(h: float) -> Grid:
    top = float(S.top_z(0.0, P.PLAN_B)) + 1.0
    lo = np.array([-P.PLAN_A - 1.0, -P.PLAN_B - 1.0, 0.0])
    size = (2 * P.PLAN_A + 2.0, 2 * P.PLAN_B + 2.0, top)
    nx, ny, nz = (int(math.ceil(v / h)) for v in size)
    ii, jj, kk = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
    idx = np.stack([ii.ravel(order="F"), jj.ravel(order="F"), kk.ravel(order="F")], axis=1)
    centres = lo + h * (idx.astype(np.float64) + 0.5)
    d = outer_sd(centres)
    holes = openings(centres)
    skin = (d <= 0) & (d > -P.WALL) & ~holes
    boss = bosses(centres) & (d <= 0) & ~holes
    interior = (d <= -P.WALL) & (centres[:, 2] > P.BASE_T)
    free = interior & ~S.inside_keepouts(centres, 1.0) & ~boss & ~holes
    solid = skin | boss
    return Grid(h, lo, (nx, ny, nz), centres, solid, free & ~solid, solid | (free & ~solid))


# ---- Loads and supports ----

def element_nodes(g: Grid, elems: IntArray) -> IntArray:
    """(n, 8) node numbers of grid elements (flat Fortran-order indices)."""
    nx, ny, _ = g.shape
    i = elems % nx
    j = (elems // nx) % ny
    k = elems // (nx * ny)
    off = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    return np.stack([g.node_index(i + a, j + b, k + c) for a, b, c in off], axis=1)


def spread(nodes: IntArray, force: tuple[float, float, float], ndof: int, dof_of: IntArray) -> FloatArray:
    """A total force spread evenly over these nodes."""
    f = np.zeros(ndof)
    nodes = np.unique(nodes)
    for a in range(3):
        if force[a]:
            np.add.at(f, dof_of[nodes] * 3 + a, force[a] / len(nodes))
    return f


# ---- Solver ----

def rigid_modes(xyz: FloatArray) -> FloatArray:
    n = len(xyz)
    b = np.zeros((3 * n, 6))
    b[0::3, 0] = 1
    b[1::3, 1] = 1
    b[2::3, 2] = 1
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    b[0::3, 3], b[1::3, 3] = -y, x
    b[1::3, 4], b[2::3, 4] = -z, y
    b[0::3, 5], b[2::3, 5] = z, -x
    return b


def solve(k: sp.csr_matrix, rhs: list[FloatArray], b: FloatArray, x0: list[FloatArray] | None) -> list[FloatArray]:
    """Solve K u = f for several right-hand sides: a direct sparse solver (PARDISO) when pypardiso is installed,
    otherwise conjugate gradients with an algebraic multigrid preconditioner (pyamg; slower on voids)."""
    try:
        import pypardiso  # pyright: ignore[reportMissingTypeStubs]
    except ImportError:
        import pyamg  # pyright: ignore[reportMissingTypeStubs]
        ml = pyamg.smoothed_aggregation_solver(k, B=b, max_coarse=2000)  # pyright: ignore
        out: list[FloatArray] = []
        for n, f in enumerate(rhs):
            guess = x0[n] if x0 is not None else None
            u = ml.solve(f, x0=guess, tol=1e-8, accel="cg", maxiter=1000)  # pyright: ignore
            out.append(np.asarray(u, dtype=np.float64))  # pyright: ignore[reportUnknownArgumentType]
        return out
    solver = pypardiso.PyPardisoSolver(mtype=2)  # pyright: ignore  # real symmetric positive definite
    upper = sp.triu(k, format="csr")
    u_all = solver.solve(upper, np.stack(rhs, axis=1))  # pyright: ignore
    solver.free_memory(everything=True)  # pyright: ignore
    arr = cast(FloatArray, np.asarray(u_all, dtype=np.float64))  # pyright: ignore[reportUnknownArgumentType]
    return [arr[:, n].copy() for n in range(len(rhs))]


# ---- The optimisation ----

def heaviside(x: FloatArray, beta: float, eta: float = 0.5) -> tuple[FloatArray, FloatArray]:
    """Projected densities and their derivative."""
    den = math.tanh(beta * eta) + math.tanh(beta * (1 - eta))
    t = np.tanh(beta * (x - eta))
    return (math.tanh(beta * eta) + t) / den, beta * (1 - t ** 2) / den


def build_filter(g: Grid, design_idx: IntArray, rmin: float) -> sp.csr_matrix:
    """Cone-weighted density filter over the design elements (rmin in mm)."""
    nx, ny, nz = g.shape
    pos = -np.ones(nx * ny * nz, dtype=np.int64)
    pos[design_idx] = np.arange(len(design_idx))
    i = design_idx % nx
    j = (design_idx // nx) % ny
    k = design_idx // (nx * ny)
    r = int(math.ceil(rmin / g.h))
    rows: list[IntArray] = []
    cols: list[IntArray] = []
    vals: list[FloatArray] = []
    for a in range(-r, r + 1):
        for b in range(-r, r + 1):
            for c in range(-r, r + 1):
                w = rmin - g.h * math.sqrt(a * a + b * b + c * c)
                if w <= 0:
                    continue
                ii, jj, kk = i + a, j + b, k + c
                ok = (ii >= 0) & (ii < nx) & (jj >= 0) & (jj < ny) & (kk >= 0) & (kk < nz)
                nb = np.where(ok, ii + nx * (jj + ny * kk), 0)
                p = np.where(ok, pos[nb], -1)
                sel = p >= 0
                rows.append(np.arange(len(design_idx))[sel])
                cols.append(p[sel])
                vals.append(np.full(int(sel.sum()), w))
    hm = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                       shape=(len(design_idx), len(design_idx)))
    hs = np.asarray(hm.sum(axis=1)).ravel()
    return sp.csr_matrix(sp.diags(1.0 / hs) @ hm)


def optimise(h: float, iters: int, volfrac: float, rmin_mm: float) -> None:
    t0 = time.time()
    g = make_grid(h)
    act = np.flatnonzero(g.active)
    is_design = g.design[act]
    nel = len(act)
    print(f"grid {g.shape}, h={h} mm: {nel} elements ({int(g.solid.sum())} skin/bosses, "
          f"{int(is_design.sum())} free)")
    enodes = element_nodes(g, act)
    used, inv = np.unique(enodes, return_inverse=True)
    enodes_c = inv.reshape(enodes.shape)
    xyz = g.node_xyz(used)
    ndof = 3 * len(used)
    dof_of = -np.ones(int(used.max()) + 1, dtype=np.int64)
    dof_of[used] = np.arange(len(used))
    edofs = np.repeat(enodes_c * 3, 3, axis=1) + np.tile(np.arange(3), 8)
    ke = hex8_stiffness(1.0, NU, h)
    rows = np.repeat(edofs, 24, axis=1).ravel()
    cols = np.tile(edofs, (1, 24)).ravel()

    # supports: bottoms of the bosses fixed; along the rim (z <= base plate) fixed sideways
    fixed = np.zeros(ndof, dtype=np.bool_)
    boss_el = bosses(g.centres[act])
    boss_nodes = np.unique(enodes_c[boss_el])
    zb = float(xyz[boss_nodes, 2].min())
    boss_bottom = np.zeros(len(used), dtype=np.bool_)
    boss_bottom[boss_nodes[np.abs(xyz[boss_nodes, 2] - zb) < 1e-6]] = True
    rim = xyz[:, 2] <= P.BASE_T + 1e-6
    for a in range(3):
        fixed[np.flatnonzero(boss_bottom) * 3 + a] = True
    for a in range(2):
        fixed[np.flatnonzero(rim) * 3 + a] = True
    free = np.flatnonzero(~fixed)

    # loads
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    r_knob = np.hypot(x - P.KNOB_X, y - P.KNOB_Y)
    floor_top = np.abs(z - P.SEAT_Z) < h * 0.75
    ring = floor_top & (r_knob > P.BUSHING_HOLE_D / 2) & (r_knob < 8.0)
    ring_nodes = np.flatnonzero(ring)
    loads: list[FloatArray] = [spread(used[ring_nodes], (0, 0, -KNOB_PRESS), ndof, dof_of)]
    for axis in (0, 1):
        f = spread(used[ring_nodes], (KNOB_SIDE if axis == 0 else 0, KNOB_SIDE if axis == 1 else 0, 0),
                   ndof, dof_of)
        # the moment of the side force about the floor: a vertical couple on the ring's two halves
        lever = (x if axis == 0 else y)[ring_nodes] - (P.KNOB_X if axis == 0 else P.KNOB_Y)
        f[ring_nodes * 3 + 2] += KNOB_SIDE * KNOB_ARM * lever / float((lever ** 2).sum())
        loads.append(f)
    fr = S.screen_frame()
    q = xyz - np.array(fr.o)
    u, v, n = q @ np.array(fr.u), q @ np.array(fr.v), q @ np.array(fr.n)
    bezel = (np.abs(n) < h * 0.75) & (np.abs(u) < P.POCKET_W / 2 - 2) & (np.abs(v) < P.POCKET_H / 2 - 2) & \
            ~((np.abs(u) < P.WINDOW_W / 2) & (np.abs(v) < P.WINDOW_H / 2))
    nn = np.array(fr.n)
    loads.append(spread(used[np.flatnonzero(bezel)], tuple(-SCREEN_PRESS * nn), ndof, dof_of))  # type: ignore[arg-type]
    d_out = outer_sd(xyz)
    palm = (np.abs(d_out) < h * 0.75) & (y > 26) & (y < P.PLAN_B - 6) & (np.abs(x) < 35)
    loads.append(spread(used[np.flatnonzero(palm)], (0, 0, -PALM_PRESS), ndof, dof_of))
    names = ["knob press", "knob side X", "knob side Y", "screen press", "palm"]
    print("load nodes: ring %d, bezel %d, palm %d; supports: boss %d, rim %d" %
          (len(ring_nodes), int(bezel.sum()), int(palm.sum()), int(boss_bottom.sum()), int(rim.sum())))

    design_idx = act[is_design]
    hf = build_filter(g, design_idx, rmin_mm)
    n_des = len(design_idx)
    xdes = np.full(n_des, volfrac)
    bmodes = rigid_modes(xyz)[free]
    emin, p = 1e-6, 3.0
    beta = 1.0
    prev: list[FloatArray] | None = None
    hist: list[str] = []
    xphys_all = np.ones(nel)
    for it in range(1, iters + 1):
        if it > 1 and (it - 1) % 12 == 0 and beta < 16:
            beta *= 2
        xt = hf @ xdes
        xp, dxp = heaviside(xt, beta)
        xphys_all[is_design] = xp
        stiff = emin + xphys_all ** p * (1 - emin)
        vals = (ke.ravel()[None, :] * stiff[:, None]).ravel()
        k = sp.csr_matrix((vals, (rows, cols)), shape=(ndof, ndof))
        kff = sp.csr_matrix(k[free][:, free])
        us = solve(kff, [f[free] for f in loads], bmodes, prev)
        prev = us
        comp = 0.0
        dc = np.zeros(nel)
        parts: list[float] = []
        for uf, f in zip(us, loads):
            uu = np.zeros(ndof)
            uu[free] = uf
            ue = uu[edofs]
            ce = np.einsum("ij,jk,ik->i", ue, ke, ue)
            c_l = float((stiff * ce).sum())
            parts.append(c_l)
            comp += c_l
            dc -= p * xphys_all ** (p - 1) * (1 - emin) * ce
        dcd = hf.T @ (dc[is_design] * dxp)
        dvd = hf.T @ dxp
        # optimality criteria with a bisection on the volume's multiplier
        lo_, hi_ = 1e-12, 1e12
        move = 0.15
        xnew = xdes
        while hi_ / lo_ > 1 + 1e-4:
            lm = math.sqrt(lo_ * hi_)
            be = np.sqrt(np.maximum(-dcd, 1e-30) / (lm * dvd))
            xnew = np.clip(xdes * be, np.maximum(0.0, xdes - move), np.minimum(1.0, xdes + move))
            xp_new, _ = heaviside(hf @ xnew, beta)
            if xp_new.mean() > volfrac:
                lo_ = lm
            else:
                hi_ = lm
        change = float(np.abs(xnew - xdes).max())
        xdes = xnew
        line = (f"it {it:3d} beta {beta:4.0f} C {comp:10.2f} [" + " ".join(f"{c:8.2f}" for c in parts) +
                f"] vol {xp.mean():.3f} change {change:.3f} {time.time() - t0:6.0f}s")
        hist.append(line)
        print(line, flush=True)

    # final state: projected densities on the whole grid
    xt = hf @ xdes
    xp, _ = heaviside(xt, beta)
    dens = np.zeros(g.centres.shape[0])
    dens[g.solid] = 1.0
    dens[design_idx] = xp
    OUT.mkdir(exist_ok=True)
    np.savez_compressed(OUT / "topopt.npz", dens=dens.reshape(g.shape, order="F"), solid=g.solid.reshape(g.shape, order="F"),
                        design=g.design.reshape(g.shape, order="F"), origin=g.origin, h=g.h)
    # deflections at the end (E of PLA): u = (1/E) * u(E=1)
    for name, uf, f in zip(names, prev or [], loads):
        load_dofs = np.flatnonzero(f[free])
        mean_u = float(np.abs(uf[load_dofs]).mean()) / E_PLA
        print(f"{name}: mean displacement at the load {mean_u * 1000:.1f} um")
    print("done in %.0f s" % (time.time() - t0))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--h", type=float, default=1.5, help="voxel size, mm")
    ap.add_argument("--iters", type=int, default=72)
    ap.add_argument("--volfrac", type=float, default=0.12, help="share of the free space that may be material")
    ap.add_argument("--rmin", type=float, default=3.0, help="filter radius, mm (the thinnest member is about this)")
    a = ap.parse_args()
    optimise(a.h, a.iters, a.volfrac, a.rmin)


if __name__ == "__main__":
    main()
