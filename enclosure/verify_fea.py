"""Checks the finished cover: a voxel finite-element model of the exported STL under the optimiser's load cases.

  python verify_fea.py out/cover.stl [out/cover_noribs.stl ...] [--h 0.8]

For each file: the mass in PLA and how far the loaded spots move (PLA, E = 3500 MPa). The cover without ribs
(build_cad.py --no-ribs) shows what the optimised ribs bring.
"""
from __future__ import annotations

import argparse
import math
import time
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
import scipy.sparse as sp
import trimesh

import params as P
import shape as S
from topopt import BEZEL, E_PLA, KNOB_ARM, KNOB_PRESS, KNOB_SIDE, NU, PALM_PRESS, SCREEN_PRESS, hex8_stiffness, \
    palm_area, rigid_modes, solve, spread

FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]
PLA_DENSITY = 1.24  # g/cm3


def voxelize(path: Path, h: float) -> tuple[BoolArray, FloatArray]:
    """Solid voxels of a closed mesh: vertical rays through every column, filled between entry and exit."""
    loaded = trimesh.load(str(path), force="mesh")  # pyright: ignore[reportUnknownMemberType]
    assert isinstance(loaded, trimesh.Trimesh)
    mesh: trimesh.Trimesh = loaded
    bounds: FloatArray = np.asarray(mesh.bounds, dtype=np.float64)
    lo: FloatArray = bounds[0] - h
    size = [float(v) for v in bounds[1] - bounds[0] + 2 * h]
    nx, ny, nz = (int(math.ceil(v / h)) for v in size)
    xs: FloatArray = lo[0] + h * (np.arange(nx) + 0.5) + 1.234e-4
    ys: FloatArray = lo[1] + h * (np.arange(ny) + 0.5) + 2.345e-4
    gx: FloatArray = np.repeat(xs, ny)
    gy: FloatArray = np.tile(ys, nx)
    origins = np.stack([gx, gy, np.full(nx * ny, lo[2] - 1.0)], axis=1)
    dirs = np.tile(np.array([0.0, 0.0, 1.0]), (len(origins), 1))
    locs, ray_idx, _ = mesh.ray.intersects_location(origins, dirs, multiple_hits=True)  # pyright: ignore
    locs = np.asarray(locs, dtype=np.float64)
    ray_idx = np.asarray(ray_idx, dtype=np.int64)  # pyright: ignore[reportUnknownArgumentType]
    zc = lo[2] + h * (np.arange(nz) + 0.5)
    vox = np.zeros((nx * ny, nz), dtype=np.bool_)
    order = np.lexsort((locs[:, 2], ray_idx))
    locs, ray_idx = locs[order], ray_idx[order]
    starts = np.searchsorted(ray_idx, np.arange(nx * ny))
    ends = np.searchsorted(ray_idx, np.arange(nx * ny), side="right")
    for r in range(nx * ny):
        z = locs[starts[r]:ends[r], 2]
        if len(z) < 2:
            continue
        z = np.unique(np.round(z, 6))
        for a, b in zip(z[0::2], z[1::2]):
            vox[r] |= (zc > a) & (zc < b)
    # the voxels in the same flat order as topopt's grid (x fastest)
    grid = vox.reshape(nx, ny, nz)
    return grid, lo


def analyse(path: Path, h: float) -> None:
    t0 = time.time()
    grid, lo = voxelize(path, h)
    nx, ny, _ = grid.shape
    solid = np.flatnonzero(grid.ravel(order="F"))
    vol = len(solid) * h ** 3
    print(f"{path.name}: {len(solid)} voxels of {h} mm, {vol / 1000:.1f} cm3, PLA {vol / 1000 * PLA_DENSITY:.0f} g")
    i = solid % nx
    j = (solid // nx) % ny
    k = solid // (nx * ny)
    off = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    enodes = np.stack([(i + a) + (nx + 1) * ((j + b) + (ny + 1) * (k + c)) for a, b, c in off], axis=1)
    used, inv = np.unique(enodes, return_inverse=True)
    en = inv.reshape(enodes.shape)
    ii = used % (nx + 1)
    jj = (used // (nx + 1)) % (ny + 1)
    kk = used // ((nx + 1) * (ny + 1))
    xyz = lo + h * np.stack([ii, jj, kk], axis=1).astype(np.float64)
    ndof = 3 * len(used)
    dof_of = -np.ones(int(used.max()) + 1, dtype=np.int64)
    dof_of[used] = np.arange(len(used))
    edofs = np.repeat(en * 3, 3, axis=1) + np.tile(np.arange(3), 8)
    ke = hex8_stiffness(1.0, NU, h)
    rows = np.repeat(edofs, 24, axis=1).ravel()
    cols = np.tile(edofs, (1, 24)).ravel()
    k_all = sp.csr_matrix((np.tile(ke.ravel(), len(solid)), (rows, cols)), shape=(ndof, ndof))
    x, y, z = xyz[:, 0], xyz[:, 1], xyz[:, 2]

    # supports: the bosses' bottoms, where the base plate presses on them, fixed; the rim held sideways by the base
    # plate. A boss's bottom is the downward faces (voxels with none under them) at the plate's top, so the rim's
    # wall beside a boss, which goes on down to Z = 0, is not taken for it.
    below = np.zeros_like(grid)
    below[:, :, 1:] = grid[:, :, :-1]
    bi, bj, bk = np.nonzero(grid & ~below)
    face_nodes = np.concatenate([(bi + a) + (nx + 1) * ((bj + b) + (ny + 1) * bk) for a in (0, 1) for b in (0, 1)])
    on_bottom = np.zeros(len(used), dtype=np.bool_)
    on_bottom[dof_of[face_nodes]] = True
    near_boss = np.zeros(len(used), dtype=np.bool_)
    for bx, by in P.SCREWS:
        near_boss |= np.hypot(x - bx, y - by) < P.BOSS_D / 2 + 0.5
    boss_bottom = near_boss & on_bottom & (np.abs(z - P.BASE_T) <= h / 2 + 1e-6)
    fixed = np.zeros(ndof, dtype=np.bool_)
    rim = z <= P.BASE_T + 1e-6
    for a in range(3):
        fixed[np.flatnonzero(boss_bottom) * 3 + a] = True
    for a in range(2):
        fixed[np.flatnonzero(rim) * 3 + a] = True
    free = np.flatnonzero(~fixed)

    def top_nodes(mask: BoolArray) -> NDArray[np.int64]:
        """Of the nodes in `mask`, the highest one in every column."""
        idx = np.flatnonzero(mask)
        col = ii[idx] + (nx + 1) * jj[idx]
        best: dict[int, int] = {}
        for n, c in zip(idx, col):
            if int(c) not in best or z[n] > z[best[int(c)]]:
                best[int(c)] = int(n)
        return np.array(sorted(best.values()), dtype=np.int64)

    r_knob = np.hypot(x - P.KNOB_X, y - P.KNOB_Y)
    ring = top_nodes((r_knob > P.BUSHING_HOLE_D / 2 + 0.3) & (r_knob < 8.0) & (np.abs(z - P.TOP_Z) < 1.5 * h))
    loads: list[FloatArray] = [spread(used[ring], (0, 0, -KNOB_PRESS), ndof, dof_of)]
    for axis in (0, 1):
        f = spread(used[ring], (KNOB_SIDE if axis == 0 else 0, KNOB_SIDE if axis == 1 else 0, 0), ndof, dof_of)
        lever = (x if axis == 0 else y)[ring] - (P.KNOB_X if axis == 0 else P.KNOB_Y)
        f[ring * 3 + 2] += KNOB_SIDE * KNOB_ARM * lever / float((lever ** 2).sum())
        loads.append(f)
    fr = S.screen_frame()
    q = xyz - np.array(fr.o)
    u, v, n = q @ np.array(fr.u), q @ np.array(fr.v), q @ np.array(fr.n)
    bezel_mask = (np.abs(n) < 1.5 * h) & (np.abs(u) < P.WINDOW_W / 2 + BEZEL) & (np.abs(v) < P.WINDOW_H / 2 + BEZEL) & \
        ~((np.abs(u) < P.WINDOW_W / 2 + P.WINDOW_CHAMFER) & (np.abs(v) < P.WINDOW_H / 2 + P.WINDOW_CHAMFER))
    bezel = top_nodes(bezel_mask)
    nn = np.array(fr.n)
    loads.append(spread(used[bezel], (float(-SCREEN_PRESS * nn[0]), float(-SCREEN_PRESS * nn[1]),
                                      float(-SCREEN_PRESS * nn[2])), ndof, dof_of))
    palm = top_nodes(palm_area(x, y) & (z > P.TOP_Z - 1.5 * h))
    loads.append(spread(used[palm], (0, 0, -PALM_PRESS), ndof, dof_of))
    names = ["knob pressed (25 N)", "knob pushed along X (10 N)", "knob pushed along Y (10 N)",
             "screen pressed (10 N)", "palm on the front (40 N)"]
    kff = sp.csr_matrix(k_all[free][:, free])
    us = solve(kff, [f[free] for f in loads], rigid_modes(xyz)[free], None)
    for name, uf, f in zip(names, us, loads):
        uu = np.zeros(ndof)
        uu[free] = uf
        nodes = np.flatnonzero(np.abs(f.reshape(-1, 3)).sum(axis=1))
        fdir = f.reshape(-1, 3)[nodes]
        fdir = fdir / np.linalg.norm(fdir, axis=1, keepdims=True)
        along = np.abs((uu.reshape(-1, 3)[nodes] * fdir).sum(axis=1)) / E_PLA
        print(f"  {name:28s} moves {along.mean() * 1000:6.1f} um on average, {along.max() * 1000:6.1f} um at most")
    per_boss = [int((boss_bottom & (np.hypot(x - bx, y - by) < P.BOSS_D / 2 + 0.5)).sum()) for bx, by in P.SCREWS]
    print(f"  ({len(free)} unknowns, the bosses' bottoms held at {per_boss} nodes, {time.time() - t0:.0f} s)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stl", nargs="+", type=Path)
    ap.add_argument("--h", type=float, default=0.8, help="voxel size, mm")
    a = ap.parse_args()
    for path in a.stl:
        analyse(path, a.h)


if __name__ == "__main__":
    main()
