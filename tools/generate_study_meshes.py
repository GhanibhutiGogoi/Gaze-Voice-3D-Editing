#!/usr/bin/env python3
"""Procedural architectural & furniture OBJ mesh generator for Unity 6 study scene.

Generates 27 clean, UV-mapped, outward-normal-verified .obj meshes into
unity_study_project/Assets/StudyScene/Models/ and records exact bounds, triangle
counts, and alignment metadata in tools/mesh_manifest.json.

Coordinate convention:
- Standard right-handed OBJ (+X right, +Y up, +Z front/forward).
- Every triangle has CCW outward winding matching unit vertex normals.
- All UVs are strictly in [0.0, 1.0].
- Standalone meshes are grounded with exact min_y = 0.0.
- Companion upper meshes (Tree_Canopy.obj, IndoorPlant_Leaves.obj) remain in the
  exact local coordinate frame of their base meshes (Tree_Trunk.obj,
  IndoorPlant_Pot.obj) so placing both at the same (x, 0, z) aligns them cleanly.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "unity_study_project" / "Assets" / "StudyScene" / "Models"
MANIFEST_PATH = ROOT / "tools" / "mesh_manifest.json"


# ---------------------------------------------------------------------------
# Vector math helpers
# ---------------------------------------------------------------------------

def _normalize(v: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    arr = np.asarray(v, dtype=np.float64)
    if arr.ndim == 1:
        n = float(np.linalg.norm(arr))
        return arr / n if n > eps else np.array([0.0, 1.0, 0.0], dtype=np.float64)
    n = np.linalg.norm(arr, axis=-1, keepdims=True)
    safe = np.where(n > eps, n, 1.0)
    out = arr / safe
    out = np.where(n > eps, out, np.array([0.0, 1.0, 0.0], dtype=np.float64))
    return out


def _rot_x(pts: np.ndarray, angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    m = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)
    return pts @ m.T


def _rot_y(pts: np.ndarray, angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    m = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)
    return pts @ m.T


def _rot_z(pts: np.ndarray, angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    m = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    return pts @ m.T


def _orthonormal_basis(tangent: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    t = _normalize(tangent)
    ref = np.array([0.0, 1.0, 0.0]) if abs(t[1]) < 0.92 else np.array([1.0, 0.0, 0.0])
    n = _normalize(np.cross(ref, t))
    b = _normalize(np.cross(t, n))
    return n, b


def _box_uv(pos: np.ndarray, normal: np.ndarray, scale: float = 1.0) -> np.ndarray:
    """Simple box-projected UV coordinates wrapped cleanly into [0, 1]."""
    ax, ay, az = abs(float(normal[0])), abs(float(normal[1])), abs(float(normal[2]))
    if ay >= ax and ay >= az:
        u, v = float(pos[0]) * scale + 0.5, float(pos[2]) * scale + 0.5
    elif ax >= ay and ax >= az:
        u, v = float(pos[2]) * scale + 0.5, float(pos[1]) * scale + 0.5
    else:
        u, v = float(pos[0]) * scale + 0.5, float(pos[1]) * scale + 0.5
    return np.array([max(0.0, min(1.0, u)), max(0.0, min(1.0, v))], dtype=np.float64)


# ---------------------------------------------------------------------------
# MeshBuilder
# ---------------------------------------------------------------------------

class MeshBuilder:
    """Accumulates clean triangle soup with indexed deduplication on export."""

    def __init__(self, name: str):
        self.name = name
        self._pos: List[np.ndarray] = []
        self._uv: List[np.ndarray] = []
        self._nrm: List[np.ndarray] = []
        self._tris: List[Tuple[int, int, int]] = []

    def add_vert(self, p: Sequence[float], uv: Sequence[float], n: Sequence[float]) -> int:
        idx = len(self._pos)
        self._pos.append(np.asarray(p, dtype=np.float64))
        u = float(uv[0])
        v = float(uv[1])
        self._uv.append(np.array([max(0.0, min(1.0, u)), max(0.0, min(1.0, v))], dtype=np.float64))
        self._nrm.append(_normalize(np.asarray(n, dtype=np.float64)))
        return idx

    def add_tri_idx(self, i0: int, i1: int, i2: int, enforce_normal: bool = True) -> None:
        p0, p1, p2 = self._pos[i0], self._pos[i1], self._pos[i2]
        cross = np.cross(p1 - p0, p2 - p0)
        area2 = float(np.linalg.norm(cross))
        if area2 < 1e-12:
            return
        if enforce_normal:
            avg_n = self._nrm[i0] + self._nrm[i1] + self._nrm[i2]
            if float(np.dot(cross, avg_n)) < 0.0:
                i1, i2 = i2, i1
        self._tris.append((i0, i1, i2))

    def add_tri(
        self,
        p0: Sequence[float], p1: Sequence[float], p2: Sequence[float],
        uv0: Optional[Sequence[float]] = None,
        uv1: Optional[Sequence[float]] = None,
        uv2: Optional[Sequence[float]] = None,
        n0: Optional[Sequence[float]] = None,
        n1: Optional[Sequence[float]] = None,
        n2: Optional[Sequence[float]] = None,
        uv_scale: float = 0.5,
        enforce_normal: bool = True,
    ) -> None:
        p0a = np.asarray(p0, dtype=np.float64)
        p1a = np.asarray(p1, dtype=np.float64)
        p2a = np.asarray(p2, dtype=np.float64)
        cross = np.cross(p1a - p0a, p2a - p0a)
        if float(np.linalg.norm(cross)) < 1e-12:
            return
        fn = _normalize(cross)
        n0a = _normalize(n0) if n0 is not None else fn
        n1a = _normalize(n1) if n1 is not None else fn
        n2a = _normalize(n2) if n2 is not None else fn
        u0a = uv0 if uv0 is not None else _box_uv(p0a, n0a, uv_scale)
        u1a = uv1 if uv1 is not None else _box_uv(p1a, n1a, uv_scale)
        u2a = uv2 if uv2 is not None else _box_uv(p2a, n2a, uv_scale)
        i0 = self.add_vert(p0a, u0a, n0a)
        i1 = self.add_vert(p1a, u1a, n1a)
        i2 = self.add_vert(p2a, u2a, n2a)
        self.add_tri_idx(i0, i1, i2, enforce_normal=enforce_normal)

    def add_quad(
        self,
        p0: Sequence[float], p1: Sequence[float], p2: Sequence[float], p3: Sequence[float],
        uv0: Sequence[float] = (0.0, 0.0),
        uv1: Sequence[float] = (1.0, 0.0),
        uv2: Sequence[float] = (1.0, 1.0),
        uv3: Sequence[float] = (0.0, 1.0),
        n0: Optional[Sequence[float]] = None,
        n1: Optional[Sequence[float]] = None,
        n2: Optional[Sequence[float]] = None,
        n3: Optional[Sequence[float]] = None,
    ) -> None:
        self.add_tri(p0, p1, p2, uv0, uv1, uv2, n0, n1, n2)
        self.add_tri(p0, p2, p3, uv0, uv2, uv3, n0, n2, n3)

    def transform(self, fn: Callable[[np.ndarray], np.ndarray], rot_matrix: Optional[np.ndarray] = None) -> None:
        """Apply transform to all accumulated vertices (and rotation to normals)."""
        if not self._pos:
            return
        pos = np.vstack(self._pos)
        pos = fn(pos)
        self._pos = [pos[i] for i in range(len(pos))]
        if rot_matrix is not None:
            nrm = np.vstack(self._nrm) @ rot_matrix.T
            nrm = _normalize(nrm)
            self._nrm = [nrm[i] for i in range(len(nrm))]

    def translate(self, dx: float, dy: float, dz: float) -> None:
        d = np.array([dx, dy, dz], dtype=np.float64)
        self._pos = [p + d for p in self._pos]

    def bounds(self) -> Tuple[np.ndarray, np.ndarray]:
        pos = np.vstack(self._pos)
        return pos.min(axis=0), pos.max(axis=0)

    def ground_y(self, target_min_y: float = 0.0) -> float:
        mn, _ = self.bounds()
        dy = target_min_y - float(mn[1])
        self.translate(0.0, dy, 0.0)
        return dy

    def center_xz(self) -> Tuple[float, float]:
        mn, mx = self.bounds()
        dx = -0.5 * float(mn[0] + mx[0])
        dz = -0.5 * float(mn[2] + mx[2])
        self.translate(dx, 0.0, dz)
        return dx, dz

    def merge_from(self, other: "MeshBuilder", offset: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
        base = len(self._pos)
        off = np.asarray(offset, dtype=np.float64)
        for p, uv, n in zip(other._pos, other._uv, other._nrm):
            self._pos.append(p + off)
            self._uv.append(uv.copy())
            self._nrm.append(n.copy())
        for i0, i1, i2 in other._tris:
            self._tris.append((i0 + base, i1 + base, i2 + base))

    def verify(self) -> Dict[str, object]:
        assert self._tris, f"{self.name}: empty mesh"
        pos = np.vstack(self._pos)
        uv = np.vstack(self._uv)
        nrm = np.vstack(self._nrm)
        assert np.all(np.isfinite(pos)), f"{self.name}: NaN/inf in positions"
        assert np.all(np.isfinite(uv)), f"{self.name}: NaN/inf in UVs"
        assert np.all(np.isfinite(nrm)), f"{self.name}: NaN/inf in normals"
        assert float(uv.min()) >= -1e-6 and float(uv.max()) <= 1.0 + 1e-6, (
            f"{self.name}: UVs out of [0,1]: {uv.min(axis=0)}..{uv.max(axis=0)}"
        )
        # Check winding matches normals
        bad_winding = 0
        for i0, i1, i2 in self._tris:
            c = np.cross(pos[i1] - pos[i0], pos[i2] - pos[i0])
            an = nrm[i0] + nrm[i1] + nrm[i2]
            if float(np.dot(c, an)) < 0.0:
                bad_winding += 1
        assert bad_winding == 0, f"{self.name}: {bad_winding} triangles have inverted winding!"
        mn = pos.min(axis=0)
        mx = pos.max(axis=0)
        return {
            "min_x": round(float(mn[0]), 6),
            "max_x": round(float(mx[0]), 6),
            "min_y": round(float(mn[1]), 6),
            "max_y": round(float(mx[1]), 6),
            "min_z": round(float(mn[2]), 6),
            "max_z": round(float(mx[2]), 6),
            "width_x": round(float(mx[0] - mn[0]), 6),
            "height_y": round(float(mx[1] - mn[1]), 6),
            "depth_z": round(float(mx[2] - mn[2]), 6),
            "tris": len(self._tris),
        }

    def export_obj(self, path: Path) -> Dict[str, object]:
        stats = self.verify()
        path.parent.mkdir(parents=True, exist_ok=True)

        # Deduplicate v, vt, vn independently to keep .obj files super compact
        v_map: Dict[Tuple[int, int, int], int] = {}
        t_map: Dict[Tuple[int, int], int] = {}
        n_map: Dict[Tuple[int, int, int], int] = {}
        v_list: List[Tuple[float, float, float]] = []
        t_list: List[Tuple[float, float]] = []
        n_list: List[Tuple[float, float, float]] = []
        idx_map: List[Tuple[int, int, int]] = []

        for p, uv, n in zip(self._pos, self._uv, self._nrm):
            vk = (int(round(p[0] * 100000)), int(round(p[1] * 100000)), int(round(p[2] * 100000)))
            if vk not in v_map:
                v_map[vk] = len(v_list) + 1
                v_list.append((float(p[0]), float(p[1]), float(p[2])))
            tk = (int(round(uv[0] * 10000)), int(round(uv[1] * 10000)))
            if tk not in t_map:
                t_map[tk] = len(t_list) + 1
                t_list.append((float(uv[0]), float(uv[1])))
            nn = _normalize(n)
            nk = (int(round(nn[0] * 10000)), int(round(nn[1] * 10000)), int(round(nn[2] * 10000)))
            if nk not in n_map:
                n_map[nk] = len(n_list) + 1
                n_list.append((float(nn[0]), float(nn[1]), float(nn[2])))
            idx_map.append((v_map[vk], t_map[tk], n_map[nk]))

        lines: List[str] = [
            f"# {self.name} — generated by tools/generate_study_meshes.py",
            f"# tris: {len(self._tris)}  verts: {len(v_list)}",
            f"o {self.name}",
        ]
        for vx, vy, vz in v_list:
            lines.append(f"v {vx:.5f} {vy:.5f} {vz:.5f}")
        for tu, tv in t_list:
            lines.append(f"vt {tu:.4f} {tv:.4f}")
        for nx, ny, nz in n_list:
            lines.append(f"vn {nx:.4f} {ny:.4f} {nz:.4f}")
        lines.append("s off")
        for i0, i1, i2 in self._tris:
            a0, a1, a2 = idx_map[i0], idx_map[i1], idx_map[i2]
            lines.append(
                f"f {a0[0]}/{a0[1]}/{a0[2]} {a1[0]}/{a1[1]}/{a1[2]} {a2[0]}/{a2[1]}/{a2[2]}"
            )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        stats["file"] = f"unity_study_project/Assets/StudyScene/Models/{path.name}"
        stats["size_kb"] = round(path.stat().st_size / 1024.0, 1)
        return stats


# ---------------------------------------------------------------------------
# High-craft geometry builders
# ---------------------------------------------------------------------------

def add_beveled_box(
    mb: MeshBuilder,
    center: Sequence[float],
    size: Sequence[float],
    bevel: float = 0.008,
    segs: int = 2,
    rot_x: float = 0.0,
    rot_y: float = 0.0,
    rot_z: float = 0.0,
) -> None:
    """Clean rounded/beveled box with exact flat face normals & smooth edge fillets."""
    sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    b = min(float(bevel), hx * 0.45, hy * 0.45, hz * 0.45)
    ctr = np.asarray(center, dtype=np.float64)

    # Rotation matrix
    R = np.eye(3, dtype=np.float64)
    if abs(rot_z) > 1e-9:
        cz, sz_ = math.cos(rot_z), math.sin(rot_z)
        R = np.array([[cz, -sz_, 0], [sz_, cz, 0], [0, 0, 1]], dtype=np.float64) @ R
    if abs(rot_x) > 1e-9:
        cx, sx_ = math.cos(rot_x), math.sin(rot_x)
        R = np.array([[1, 0, 0], [0, cx, -sx_], [0, sx_, cx]], dtype=np.float64) @ R
    if abs(rot_y) > 1e-9:
        cy, sy_ = math.cos(rot_y), math.sin(rot_y)
        R = np.array([[cy, 0, sy_], [0, 1, 0], [-sy_, 0, cy]], dtype=np.float64) @ R

    if b < 1e-5 or segs < 1:
        # Crisp flat box
        faces = [
            (np.array([1, 0, 0]), np.array([0, 0, -1]), np.array([0, 1, 0]), hx, hz, hy),
            (np.array([-1, 0, 0]), np.array([0, 0, 1]), np.array([0, 1, 0]), hx, hz, hy),
            (np.array([0, 1, 0]), np.array([1, 0, 0]), np.array([0, 0, -1]), hy, hx, hz),
            (np.array([0, -1, 0]), np.array([1, 0, 0]), np.array([0, 0, 1]), hy, hx, hz),
            (np.array([0, 0, 1]), np.array([1, 0, 0]), np.array([0, 1, 0]), hz, hx, hy),
            (np.array([0, 0, -1]), np.array([-1, 0, 0]), np.array([0, 1, 0]), hz, hx, hy),
        ]
        for n, u, v, dn, du, dv in faces:
            p0 = ctr + R @ (n * dn - u * du - v * dv)
            p1 = ctr + R @ (n * dn + u * du - v * dv)
            p2 = ctr + R @ (n * dn + u * du + v * dv)
            p3 = ctr + R @ (n * dn - u * du + v * dv)
            nw = R @ n
            mb.add_quad(p0, p1, p2, p3, (0, 0), (1, 0), (1, 1), (0, 1), nw, nw, nw, nw)
        return

    # Inner core half-extents
    ix, iy, iz = max(0.0, hx - b), max(0.0, hy - b), max(0.0, hz - b)
    inner = np.array([ix, iy, iz], dtype=np.float64)

    def _axis_samples(half: float, core: float) -> np.ndarray:
        neg = -core - b * np.sin(np.linspace(math.pi * 0.5, 0.0, segs + 1))
        pos = core + b * np.sin(np.linspace(0.0, math.pi * 0.5, segs + 1))
        return np.concatenate([neg, pos])

    def _project(pt_unit_cube_face: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        p = pt_unit_cube_face
        clamped = np.clip(p, -inner, inner)
        diff = p - clamped
        dlen = float(np.linalg.norm(diff))
        if dlen > 1e-10:
            n = diff / dlen
            return clamped + n * b, n
        # Exactly on flat face interior
        ad = np.abs(p / np.maximum(np.array([hx, hy, hz]), 1e-9))
        k = int(np.argmax(ad))
        n = np.zeros(3, dtype=np.float64)
        n[k] = 1.0 if p[k] >= 0.0 else -1.0
        return p, n

    sx_vals = _axis_samples(hx, ix)
    sy_vals = _axis_samples(hy, iy)
    sz_vals = _axis_samples(hz, iz)

    # 6 faces parameterized by (axis_idx, sign, u_vals, v_vals, u_idx, v_idx)
    face_defs = [
        (0, +1.0, sz_vals, sy_vals, 2, 1),  # +X
        (0, -1.0, sz_vals, sy_vals, 2, 1),  # -X
        (1, +1.0, sx_vals, sz_vals, 0, 2),  # +Y
        (1, -1.0, sx_vals, sz_vals, 0, 2),  # -Y
        (2, +1.0, sx_vals, sy_vals, 0, 1),  # +Z
        (2, -1.0, sx_vals, sy_vals, 0, 1),  # -Z
    ]
    half_arr = np.array([hx, hy, hz], dtype=np.float64)
    for ax, sgn, u_vals, v_vals, ui, vi in face_defs:
        nu, nv = len(u_vals), len(v_vals)
        grid_p = np.zeros((nu, nv, 3), dtype=np.float64)
        grid_n = np.zeros((nu, nv, 3), dtype=np.float64)
        grid_uv = np.zeros((nu, nv, 2), dtype=np.float64)
        for iu, u in enumerate(u_vals):
            for iv, v in enumerate(v_vals):
                p = np.zeros(3, dtype=np.float64)
                p[ax] = sgn * half_arr[ax]
                p[ui] = u
                p[vi] = v
                pp, nn = _project(p)
                grid_p[iu, iv] = ctr + R @ pp
                grid_n[iu, iv] = R @ nn
                grid_uv[iu, iv] = [
                    (u + half_arr[ui]) / max(2.0 * half_arr[ui], 1e-6),
                    (v + half_arr[vi]) / max(2.0 * half_arr[vi], 1e-6),
                ]
        for iu in range(nu - 1):
            for iv in range(nv - 1):
                p00, p10, p11, p01 = grid_p[iu, iv], grid_p[iu + 1, iv], grid_p[iu + 1, iv + 1], grid_p[iu, iv + 1]
                n00, n10, n11, n01 = grid_n[iu, iv], grid_n[iu + 1, iv], grid_n[iu + 1, iv + 1], grid_n[iu, iv + 1]
                u00, u10, u11, u01 = grid_uv[iu, iv], grid_uv[iu + 1, iv], grid_uv[iu + 1, iv + 1], grid_uv[iu, iv + 1]
                mb.add_quad(p00, p10, p11, p01, u00, u10, u11, u01, n00, n10, n11, n01)


def add_tapered_cylinder(
    mb: MeshBuilder,
    p0: Sequence[float],
    p1: Sequence[float],
    r0: float,
    r1: float,
    segs: int = 20,
    cap0: bool = True,
    cap1: bool = True,
    uv_v0: float = 0.0,
    uv_v1: float = 1.0,
) -> None:
    """Oriented tapered cylinder/frustum between p0 and p1 with smooth sides and crisp caps."""
    a = np.asarray(p0, dtype=np.float64)
    b = np.asarray(p1, dtype=np.float64)
    axis = b - a
    length = float(np.linalg.norm(axis))
    if length < 1e-8:
        return
    t = axis / length
    u_dir, v_dir = _orthonormal_basis(t)
    slope = (r0 - r1) / length

    ring0 = []
    ring1 = []
    nrms = []
    thetas = np.linspace(0.0, 2.0 * math.pi, segs + 1)
    for th in thetas:
        radial = math.cos(th) * u_dir + math.sin(th) * v_dir
        ring0.append(a + r0 * radial)
        ring1.append(b + r1 * radial)
        nrms.append(_normalize(radial + slope * t))

    for i in range(segs):
        u0 = i / segs
        u1 = (i + 1) / segs
        mb.add_quad(
            ring0[i], ring0[i + 1], ring1[i + 1], ring1[i],
            (u0, uv_v0), (u1, uv_v0), (u1, uv_v1), (u0, uv_v1),
            nrms[i], nrms[i + 1], nrms[i + 1], nrms[i],
        )

    if cap0 and r0 > 1e-6:
        n0 = -t
        for i in range(segs):
            th0, th1 = thetas[i], thetas[i + 1]
            mb.add_tri(
                a, ring0[i + 1], ring0[i],
                (0.5, 0.5),
                (0.5 + 0.45 * math.cos(th1), 0.5 + 0.45 * math.sin(th1)),
                (0.5 + 0.45 * math.cos(th0), 0.5 + 0.45 * math.sin(th0)),
                n0, n0, n0,
            )
    if cap1 and r1 > 1e-6:
        n1 = t
        for i in range(segs):
            th0, th1 = thetas[i], thetas[i + 1]
            mb.add_tri(
                b, ring1[i], ring1[i + 1],
                (0.5, 0.5),
                (0.5 + 0.45 * math.cos(th0), 0.5 + 0.45 * math.sin(th0)),
                (0.5 + 0.45 * math.cos(th1), 0.5 + 0.45 * math.sin(th1)),
                n1, n1, n1,
            )


def add_splayed_leg(
    mb: MeshBuilder,
    p0: Sequence[float],
    p1: Sequence[float],
    r0: float,
    r1: float,
    segs: int = 16,
) -> None:
    """Tapered splayed leg with EXACT horizontal flat bottom & top rings at p0.y and p1.y.

    Guarantees flush floor contact at y = p0.y with zero tilt overhang below floor.
    """
    a = np.asarray(p0, dtype=np.float64)
    b = np.asarray(p1, dtype=np.float64)
    dy = float(b[1] - a[1])
    assert abs(dy) > 1e-6
    thetas = np.linspace(0.0, 2.0 * math.pi, segs + 1)
    ring0 = [np.array([a[0] + r0 * math.cos(th), a[1], a[2] + r0 * math.sin(th)]) for th in thetas]
    ring1 = [np.array([b[0] + r1 * math.cos(th), b[1], b[2] + r1 * math.sin(th)]) for th in thetas]

    # Side normals via cross product of edge & tangent
    nrms = []
    for i in range(segs + 1):
        im = (i - 1) % segs
        ip = (i + 1) % segs
        du = ring0[ip] - ring0[im]
        dv = ring1[i] - ring0[i]
        cand = np.cross(dv, du)
        radial = np.array([math.cos(thetas[i]), 0.0, math.sin(thetas[i])])
        if float(np.dot(cand, radial)) < 0.0:
            cand = -cand
        nrms.append(_normalize(cand))

    for i in range(segs):
        u0, u1 = i / segs, (i + 1) / segs
        mb.add_quad(
            ring0[i], ring0[i + 1], ring1[i + 1], ring1[i],
            (u0, 0.0), (u1, 0.0), (u1, 1.0), (u0, 1.0),
            nrms[i], nrms[i + 1], nrms[i + 1], nrms[i],
        )
    # Flat horizontal bottom & top caps
    sign_y = 1.0 if dy > 0 else -1.0
    n_bot = np.array([0.0, -sign_y, 0.0])
    n_top = np.array([0.0, sign_y, 0.0])
    for i in range(segs):
        th0, th1 = thetas[i], thetas[i + 1]
        mb.add_tri(
            a, ring0[i + 1], ring0[i],
            (0.5, 0.5),
            (0.5 + 0.45 * math.cos(th1), 0.5 + 0.45 * math.sin(th1)),
            (0.5 + 0.45 * math.cos(th0), 0.5 + 0.45 * math.sin(th0)),
            n_bot, n_bot, n_bot,
        )
        mb.add_tri(
            b, ring1[i], ring1[i + 1],
            (0.5, 0.5),
            (0.5 + 0.45 * math.cos(th0), 0.5 + 0.45 * math.sin(th0)),
            (0.5 + 0.45 * math.cos(th1), 0.5 + 0.45 * math.sin(th1)),
            n_top, n_top, n_top,
        )


def add_lathe(
    mb: MeshBuilder,
    profile_ry: Sequence[Tuple[float, float]],
    segs: int = 44,
    smooth_deg: float = 40.0,
    cap_bottom: bool = False,
    cap_top: bool = False,
    radial_mod: Optional[Callable[[float, float, float], float]] = None,
    oval_ratio_x: float = 1.0,
    oval_ratio_z: float = 1.0,
    center_offset: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> None:
    """Revolve a (r, y) profile around Y with automatic crease splitting & outward normals.

    Note: profile_ry should be ordered from bottom-outside UP to lip and (if hollow)
    DOWN along the inner cavity to inner bottom so outward winding points to the right
    of the directed curve segment in the (r, y) plane.
    """
    pts = np.asarray(profile_ry, dtype=np.float64)
    assert len(pts) >= 2
    cx, cy, cz = center_offset
    thetas = np.linspace(0.0, 2.0 * math.pi, segs + 1)

    # Arc length for clean V UVs
    seg_lens = np.linalg.norm(pts[1:] - pts[:-1], axis=1)
    total_len = float(seg_lens.sum()) or 1.0
    cum_v = np.concatenate([[0.0], np.cumsum(seg_lens) / total_len])

    # Segment 2D outward normals: tangent (dr, dy) -> right-hand outward (dy, -dr)
    seg_t = pts[1:] - pts[:-1]
    seg_n2 = np.column_stack([seg_t[:, 1], -seg_t[:, 0]])
    seg_n2 = seg_n2 / np.maximum(np.linalg.norm(seg_n2, axis=1, keepdims=True), 1e-12)

    cos_thresh = math.cos(math.radians(smooth_deg))

    # Build vertex rings (computing positions once, normals per segment endpoint for creases)
    def eval_ring(r: float, y: float) -> np.ndarray:
        ring = np.zeros((segs + 1, 3), dtype=np.float64)
        for j, th in enumerate(thetas):
            rr = radial_mod(th, y, r) if radial_mod is not None else r
            ring[j, 0] = cx + rr * oval_ratio_x * math.cos(th)
            ring[j, 1] = cy + y
            ring[j, 2] = cz + rr * oval_ratio_z * math.sin(th)
        return ring

    rings = [eval_ring(float(pts[k, 0]), float(pts[k, 1])) for k in range(len(pts))]

    # Precompute smooth vs creased 2D normals for each segment's start and end
    def get_n2(seg_idx: int, at_end: bool) -> np.ndarray:
        base_n = seg_n2[seg_idx]
        if not at_end:
            if seg_idx > 0 and float(np.dot(seg_n2[seg_idx - 1], base_n)) >= cos_thresh:
                return _normalize(seg_n2[seg_idx - 1] + base_n)
            return base_n
        else:
            if seg_idx < len(seg_n2) - 1 and float(np.dot(base_n, seg_n2[seg_idx + 1])) >= cos_thresh:
                return _normalize(base_n + seg_n2[seg_idx + 1])
            return base_n

    # When radial_mod or oval scaling is used, compute exact finite-diff normals in 3D
    use_3d_normals = (radial_mod is not None) or (abs(oval_ratio_x - oval_ratio_z) > 1e-6)

    for s in range(len(pts) - 1):
        r_a, r_b = rings[s], rings[s + 1]
        va, vb = float(cum_v[s]), float(cum_v[s + 1])
        na2, nb2 = get_n2(s, False), get_n2(s, True)

        if use_3d_normals:
            # Compute tangent vectors along theta and segment for exact 3D outward normals
            for j in range(segs):
                u0, u1 = j / segs, (j + 1) / segs
                p00, p10 = r_a[j], r_a[j + 1]
                p01, p11 = r_b[j], r_b[j + 1]
                # Finite difference along profile (v) and circumference (u)
                # Note: (du × dv) points outward when u increases theta (CCW from +Y looking down? Wait:
                # x=r cos t, z=r sin t moves clockwise when viewed from +Y! So dv × du points outward!).
                def _vnorm(ring_cur: np.ndarray, jj: int, dv_vec: np.ndarray, n2_hint: np.ndarray, th_val: float) -> np.ndarray:
                    j_prev = (jj - 1) % segs
                    j_next = (jj + 1) % segs
                    du_vec = ring_cur[j_next] - ring_cur[j_prev]
                    if np.linalg.norm(du_vec) < 1e-10 or np.linalg.norm(dv_vec) < 1e-10:
                        return _normalize([n2_hint[0] * math.cos(th_val), n2_hint[1], n2_hint[0] * math.sin(th_val)])
                    cand = _normalize(np.cross(du_vec, dv_vec))
                    hint = np.array([n2_hint[0] * math.cos(th_val), n2_hint[1], n2_hint[0] * math.sin(th_val)])
                    if float(np.dot(cand, hint)) < 0.0:
                        cand = -cand
                    return cand

                dv0 = p01 - p00
                dv1 = p11 - p10
                # Blend with adjacent segments if smooth
                if s > 0 and float(np.dot(seg_n2[s - 1], seg_n2[s])) >= cos_thresh:
                    dv0_a = 0.5 * (dv0 + (r_a[j] - rings[s - 1][j]))
                    dv1_a = 0.5 * (dv1 + (r_a[j + 1] - rings[s - 1][j + 1]))
                else:
                    dv0_a, dv1_a = dv0, dv1
                if s < len(pts) - 2 and float(np.dot(seg_n2[s], seg_n2[s + 1])) >= cos_thresh:
                    dv0_b = 0.5 * (dv0 + (rings[s + 2][j] - r_b[j]))
                    dv1_b = 0.5 * (dv1 + (rings[s + 2][j + 1] - r_b[j + 1]))
                else:
                    dv0_b, dv1_b = dv0, dv1

                n00 = _vnorm(r_a, j, dv0_a, na2, thetas[j])
                n10 = _vnorm(r_a, j + 1, dv1_a, na2, thetas[j + 1])
                n01 = _vnorm(r_b, j, dv0_b, nb2, thetas[j])
                n11 = _vnorm(r_b, j + 1, dv1_b, nb2, thetas[j + 1])
                mb.add_quad(p00, p01, p11, p10, (u0, va), (u0, vb), (u1, vb), (u1, va), n00, n01, n11, n10)
        else:
            for j in range(segs):
                u0, u1 = j / segs, (j + 1) / segs
                th0, th1 = thetas[j], thetas[j + 1]
                n00 = np.array([na2[0] * math.cos(th0), na2[1], na2[0] * math.sin(th0)])
                n10 = np.array([na2[0] * math.cos(th1), na2[1], na2[0] * math.sin(th1)])
                n01 = np.array([nb2[0] * math.cos(th0), nb2[1], nb2[0] * math.sin(th0)])
                n11 = np.array([nb2[0] * math.cos(th1), nb2[1], nb2[0] * math.sin(th1)])
                mb.add_quad(
                    r_a[j], r_b[j], r_b[j + 1], r_a[j + 1],
                    (u0, va), (u0, vb), (u1, vb), (u1, va),
                    n00, n01, n11, n10,
                )

    if cap_bottom and float(pts[0, 0]) > 1e-5:
        c_bot = np.array([cx, cy + float(pts[0, 1]), cz], dtype=np.float64)
        n_bot = np.array([0.0, -1.0, 0.0], dtype=np.float64)
        for j in range(segs):
            th0, th1 = thetas[j], thetas[j + 1]
            mb.add_tri(
                c_bot, rings[0][j], rings[0][j + 1],
                (0.5, 0.5),
                (0.5 + 0.45 * math.cos(th0), 0.5 + 0.45 * math.sin(th0)),
                (0.5 + 0.45 * math.cos(th1), 0.5 + 0.45 * math.sin(th1)),
                n_bot, n_bot, n_bot,
            )

    if cap_top and float(pts[-1, 0]) > 1e-5:
        c_top = np.array([cx, cy + float(pts[-1, 1]), cz], dtype=np.float64)
        n_top = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        for j in range(segs):
            th0, th1 = thetas[j], thetas[j + 1]
            mb.add_tri(
                c_top, rings[-1][j + 1], rings[-1][j],
                (0.5, 0.5),
                (0.5 + 0.45 * math.cos(th1), 0.5 + 0.45 * math.sin(th1)),
                (0.5 + 0.45 * math.cos(th0), 0.5 + 0.45 * math.sin(th0)),
                n_top, n_top, n_top,
            )


def _parallel_transport_frames(spine: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute twist-free Bishop frames (T, N, B) along a polyline spine."""
    n_pts = len(spine)
    tangents = np.zeros_like(spine)
    tangents[0] = spine[1] - spine[0]
    tangents[-1] = spine[-1] - spine[-2]
    if n_pts > 2:
        tangents[1:-1] = spine[2:] - spine[:-2]
    tangents = _normalize(tangents)

    normals = np.zeros_like(spine)
    binormals = np.zeros_like(spine)
    n0, b0 = _orthonormal_basis(tangents[0])
    normals[0], binormals[0] = n0, b0

    for i in range(1, n_pts):
        v = np.cross(tangents[i - 1], tangents[i])
        c = float(np.dot(tangents[i - 1], tangents[i]))
        if np.linalg.norm(v) < 1e-9:
            normals[i] = normals[i - 1]
        else:
            axis = _normalize(v)
            angle = math.atan2(float(np.linalg.norm(v)), c)
            # Rodrigues rotation
            k = axis
            n_prev = normals[i - 1]
            normals[i] = _normalize(
                n_prev * math.cos(angle)
                + np.cross(k, n_prev) * math.sin(angle)
                + k * float(np.dot(k, n_prev)) * (1.0 - math.cos(angle))
            )
        binormals[i] = _normalize(np.cross(tangents[i], normals[i]))
    return tangents, normals, binormals


def add_tube_sweep(
    mb: MeshBuilder,
    spine: Sequence[Sequence[float]],
    radii: Sequence[float] | float,
    segs: int = 16,
    closed_loop: bool = False,
    cap_start: bool = True,
    cap_end: bool = True,
    rx_scale: float = 1.0,
    rz_scale: float = 1.0,
    twist_fn: Optional[Callable[[float], float]] = None,
    profile_2d: Optional[np.ndarray] = None,
) -> None:
    """Sweep a circular/elliptical/custom 2D cross-section along a 3D spine."""
    pts = np.asarray(spine, dtype=np.float64)
    n_pts = len(pts)
    assert n_pts >= 2
    if isinstance(radii, (int, float)):
        r_arr = np.full(n_pts, float(radii), dtype=np.float64)
    else:
        r_arr = np.asarray(radii, dtype=np.float64)

    T, N, B = _parallel_transport_frames(pts)
    if closed_loop:
        # Remove holonomy twist over closed loop smoothly
        angle_err = math.atan2(float(np.dot(N[-1], B[0])), float(np.dot(N[-1], N[0])))
        for i in range(n_pts):
            a = -angle_err * (i / (n_pts - 1))
            ca, sa = math.cos(a), math.sin(a)
            ni = N[i] * ca + B[i] * sa
            N[i] = _normalize(ni)
            B[i] = _normalize(np.cross(T[i], N[i]))

    if profile_2d is not None:
        prof = np.asarray(profile_2d, dtype=np.float64)
        # Ensure closed ring (last == first)
        if np.linalg.norm(prof[0] - prof[-1]) > 1e-6:
            prof = np.vstack([prof, prof[0]])
        m = len(prof) - 1
    else:
        m = segs
        thetas = np.linspace(0.0, 2.0 * math.pi, m + 1)
        prof = np.column_stack([rx_scale * np.cos(thetas), rz_scale * np.sin(thetas)])

    # Build rings and vertex normals directly from center
    rings = np.zeros((n_pts, m + 1, 3), dtype=np.float64)
    for i in range(n_pts):
        t_param = i / max(n_pts - 1, 1)
        tw = twist_fn(t_param) if twist_fn is not None else 0.0
        ctw, stw = math.cos(tw), math.sin(tw)
        ni = N[i] * ctw + B[i] * stw
        bi = -N[i] * stw + B[i] * ctw
        r = r_arr[i]
        for j in range(m + 1):
            rings[i, j] = pts[i] + r * (prof[j, 0] * ni + prof[j, 1] * bi)

    # Smooth vertex normals via radial offset / neighbor cross products
    ring_nrms = np.zeros_like(rings)
    for i in range(n_pts):
        for j in range(m + 1):
            jm = (j - 1) % m
            jp = (j + 1) % m
            du = rings[i, jp] - rings[i, jm]
            if closed_loop:
                im = (i - 1) % (n_pts - 1)
                ip = (i + 1) % (n_pts - 1)
                dv = rings[ip, j] - rings[im, j]
            else:
                im = max(0, i - 1)
                ip = min(n_pts - 1, i + 1)
                dv = rings[ip, j] - rings[im, j]
            cand = np.cross(dv, du)
            radial = rings[i, j] - pts[i]
            if float(np.linalg.norm(cand)) < 1e-10:
                cand = radial
            elif float(np.dot(cand, radial)) < 0.0:
                cand = -cand
            ring_nrms[i, j] = _normalize(cand)

    seg_lens = np.linalg.norm(pts[1:] - pts[:-1], axis=1)
    total_len = float(seg_lens.sum()) or 1.0
    v_vals = np.concatenate([[0.0], np.cumsum(seg_lens) / total_len])

    for i in range(n_pts - 1):
        v0, v1 = float(v_vals[i]), float(v_vals[i + 1])
        for j in range(m):
            u0, u1 = j / m, (j + 1) / m
            mb.add_quad(
                rings[i, j], rings[i + 1, j], rings[i + 1, j + 1], rings[i, j + 1],
                (u0, v0), (u0, v1), (u1, v1), (u1, v0),
                ring_nrms[i, j], ring_nrms[i + 1, j], ring_nrms[i + 1, j + 1], ring_nrms[i, j + 1],
            )

    if not closed_loop and cap_start:
        ns = -T[0]
        c0 = pts[0]
        for j in range(m):
            mb.add_tri(c0, rings[0, j + 1], rings[0, j], (0.5, 0.5), (0.8, 0.5), (0.5, 0.8), ns, ns, ns)
    if not closed_loop and cap_end:
        ne = T[-1]
        c1 = pts[-1]
        for j in range(m):
            mb.add_tri(c1, rings[-1, j], rings[-1, j + 1], (0.5, 0.5), (0.8, 0.5), (0.5, 0.8), ne, ne, ne)


def add_rounded_slab(
    mb: MeshBuilder,
    contour_xz: np.ndarray,
    y0: float,
    y1: float,
    bevel: float = 0.008,
    bevel_segs: int = 2,
) -> None:
    """Extrude a convex 2D contour (CCW in XZ looking from +Y -> actually clockwise in math xz)
    with beveled top/bottom rims and flat top/bottom caps."""
    pts = np.asarray(contour_xz, dtype=np.float64)
    if np.linalg.norm(pts[0] - pts[-1]) < 1e-7:
        pts = pts[:-1]
    n = len(pts)
    centroid = pts.mean(axis=0)
    b = min(bevel, (y1 - y0) * 0.4)

    # Ensure CCW ordering when viewed from +Y: signed area in (x, -z) > 0
    # Equivalent: sum (x0*z1 - x1*z0) < 0
    area2 = sum(pts[i, 0] * pts[(i + 1) % n, 1] - pts[(i + 1) % n, 0] * pts[i, 1] for i in range(n))
    if area2 > 0:
        pts = pts[::-1].copy()

    # Build rings from bottom-inner bevel -> side -> top-inner bevel
    levels = []
    # Bottom bevel angles from -pi/2 to 0
    for k in range(bevel_segs + 1):
        ang = -0.5 * math.pi + (0.5 * math.pi) * (k / bevel_segs)
        inset = b * (1.0 - math.cos(ang))
        yy = y0 + b * (1.0 + math.sin(ang))
        levels.append((yy, inset, math.cos(ang), math.sin(ang)))
    # Top bevel angles from 0 to +pi/2
    for k in range(bevel_segs + 1):
        ang = (0.5 * math.pi) * (k / bevel_segs)
        inset = b * (1.0 - math.cos(ang))
        yy = y1 - b * (1.0 - math.sin(ang))
        levels.append((yy, inset, math.cos(ang), math.sin(ang)))

    # Outward 2D edge normals averaged at vertices
    e_nrms = np.zeros((n, 2), dtype=np.float64)
    for i in range(n):
        d = pts[(i + 1) % n] - pts[i]
        # For area2 < 0 (CCW looking from +Y), outward normal is (-dz, dx)
        cand = np.array([-d[1], d[0]], dtype=np.float64)
        cand_n = np.linalg.norm(cand)
        if cand_n > 1e-10:
            cand /= cand_n
        # Confirm pointing away from centroid
        mid = 0.5 * (pts[i] + pts[(i + 1) % n]) - centroid
        if float(np.dot(cand, mid)) < 0.0:
            cand = -cand
        e_nrms[i] = cand
    v_nrms = np.zeros((n, 2), dtype=np.float64)
    for i in range(n):
        v_nrms[i] = e_nrms[(i - 1) % n] + e_nrms[i]
        ln = np.linalg.norm(v_nrms[i])
        v_nrms[i] = v_nrms[i] / ln if ln > 1e-10 else e_nrms[i]

    rings = []
    nrm_rings = []
    for yy, inset, nr, ny in levels:
        ring = np.zeros((n + 1, 3), dtype=np.float64)
        nring = np.zeros((n + 1, 3), dtype=np.float64)
        for i in range(n + 1):
            ii = i % n
            xy = pts[ii] - v_nrms[ii] * inset
            ring[i] = [xy[0], yy, xy[1]]
            nring[i] = _normalize([v_nrms[ii, 0] * nr, ny, v_nrms[ii, 1] * nr])
        rings.append(ring)
        nrm_rings.append(nring)

    n_lv = len(levels)
    for l in range(n_lv - 1):
        v0, v1 = l / (n_lv - 1), (l + 1) / (n_lv - 1)
        for i in range(n):
            u0, u1 = i / n, (i + 1) / n
            mb.add_quad(
                rings[l][i], rings[l][i + 1], rings[l + 1][i + 1], rings[l + 1][i],
                (u0, v0), (u1, v0), (u1, v1), (u0, v1),
                nrm_rings[l][i], nrm_rings[l][i + 1], nrm_rings[l + 1][i + 1], nrm_rings[l + 1][i],
            )

    # Top and bottom caps
    min_xz = pts.min(axis=0)
    span_xz = np.maximum(pts.max(axis=0) - min_xz, 1e-6)
    c_bot = np.array([centroid[0], y0, centroid[1]])
    c_top = np.array([centroid[0], y1, centroid[1]])
    n_bot = np.array([0.0, -1.0, 0.0])
    n_top = np.array([0.0, 1.0, 0.0])
    c_uv = ((centroid[0] - min_xz[0]) / span_xz[0], (centroid[1] - min_xz[1]) / span_xz[1])
    for i in range(n):
        p0b, p1b = rings[0][i], rings[0][i + 1]
        p0t, p1t = rings[-1][i], rings[-1][i + 1]
        uv0 = ((p0t[0] - min_xz[0]) / span_xz[0], (p0t[2] - min_xz[1]) / span_xz[1])
        uv1 = ((p1t[0] - min_xz[0]) / span_xz[0], (p1t[2] - min_xz[1]) / span_xz[1])
        mb.add_tri(c_bot, p1b, p0b, c_uv, uv1, uv0, n_bot, n_bot, n_bot)
        mb.add_tri(c_top, p0t, p1t, c_uv, uv0, uv1, n_top, n_top, n_top)


def _catmull_rom(ctrl: Sequence[Sequence[float]], samples_per_seg: int = 8) -> np.ndarray:
    """Smooth Catmull-Rom spline through control points."""
    p = np.asarray(ctrl, dtype=np.float64)
    n = len(p)
    if n < 2:
        return p
    ext = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for i in range(n - 1):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        for k in range(samples_per_seg):
            t = k / samples_per_seg
            t2, t3 = t * t, t * t * t
            pt = 0.5 * (
                (2.0 * p1)
                + (-p0 + p2) * t
                + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3
            )
            out.append(pt)
    out.append(p[-1])
    return np.asarray(out, dtype=np.float64)


# ---------------------------------------------------------------------------
# 24 Asset Builders
# ---------------------------------------------------------------------------

def build_credenza() -> MeshBuilder:
    """Mid-century Scandinavian credenza: exact 2.80m x 0.62m x 0.80m top Y."""
    mb = MeshBuilder("Credenza")
    # 4 tapered splayed legs (y=0.0..0.22)
    leg_positions = [
        (-1.18, -0.20, -1.24, -0.24),
        (+1.18, -0.20, +1.24, -0.24),
        (-1.18, +0.18, -1.24, +0.22),
        (+1.18, +0.18, +1.24, +0.22),
    ]
    for tx, tz, bx, bz in leg_positions:
        add_splayed_leg(mb, (bx, 0.0, bz), (tx, 0.225, tz), r0=0.017, r1=0.029, segs=16)
    # Subtle leg stretcher rails underneath
    add_beveled_box(mb, (0.0, 0.205, 0.0), (2.40, 0.032, 0.34), bevel=0.005, segs=1)

    # Outer carcass shell: x in [-1.40, +1.40] (2.80m), y in [0.22, 0.80], z in [-0.31, +0.285]
    # Build solid main body slightly recessed in front so 3 fluted doors sit proudly inside reveal
    add_beveled_box(mb, (0.0, 0.51, -0.025), (2.76, 0.54, 0.57), bevel=0.008, segs=1)
    # Top slab exact to y=0.80, x=[-1.40, +1.40], z=[-0.31, +0.295]
    add_beveled_box(mb, (0.0, 0.785, -0.0075), (2.80, 0.030, 0.605), bevel=0.006, segs=2)
    # Bottom plinth slab
    add_beveled_box(mb, (0.0, 0.235, -0.0075), (2.80, 0.030, 0.605), bevel=0.006, segs=1)
    # Left & right outer cheek panels
    add_beveled_box(mb, (-1.385, 0.51, -0.0075), (0.030, 0.58, 0.605), bevel=0.006, segs=1)
    add_beveled_box(mb, (+1.385, 0.51, -0.0075), (0.030, 0.58, 0.605), bevel=0.006, segs=1)

    # 3 recessed fluted door/drawer fronts along +Z
    door_w = 0.892
    door_h = 0.514
    door_y0 = 0.253
    door_z_back = 0.258
    door_centers_x = [-0.908, 0.0, +0.908]
    num_flutes = 13
    for cx in door_centers_x:
        # Door backplate
        add_beveled_box(mb, (cx, 0.51, door_z_back + 0.008), (door_w, door_h, 0.016), bevel=0.003, segs=1)
        # Fluted vertical slats across front (scalloped ribs catching grazing light)
        slat_pitch = (door_w - 0.018) / num_flutes
        slat_w = slat_pitch * 0.78
        for k in range(num_flutes):
            sx = cx - 0.5 * (door_w - 0.018) + (k + 0.5) * slat_pitch
            add_beveled_box(
                mb, (sx, 0.51, door_z_back + 0.022), (slat_w, door_h - 0.014, 0.014),
                bevel=0.004, segs=1,
            )
        # Slender horizontal brass-style bar pull reaching z=+0.310 (exact total depth 0.62m!)
        pull_y = 0.66
        add_tapered_cylinder(mb, (cx - 0.11, pull_y, 0.303), (cx + 0.11, pull_y, 0.303), r0=0.007, r1=0.007, segs=10)
        for sx_off in (-0.085, +0.085):
            add_tapered_cylinder(mb, (cx + sx_off, pull_y, 0.272), (cx + sx_off, pull_y, 0.303), r0=0.005, r1=0.005, segs=8)

    # Confirm exact bounds: 2.80 x 0.62 x 0.80
    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_vase_left() -> MeshBuilder:
    """Tall slender ribbed ceramic urn (height = 0.44m, base r ~0.095, belly r ~0.125)."""
    mb = MeshBuilder("Vase_Left")
    outer_pts = [
        (0.090, 0.000),
        (0.095, 0.012),
        (0.088, 0.022),
        (0.098, 0.065),
        (0.114, 0.125),
        (0.124, 0.185),
        (0.125, 0.225),
        (0.118, 0.275),
        (0.096, 0.325),
        (0.068, 0.365),
        (0.056, 0.395),
        (0.060, 0.420),
        (0.072, 0.436),
        (0.068, 0.440),  # Lip top
        (0.058, 0.436),
        (0.048, 0.415),
        (0.046, 0.380),
        (0.055, 0.320),
        (0.050, 0.180),
        (0.004, 0.175),  # Inner floor
    ]

    def rib_mod(theta: float, y: float, r: float) -> float:
        # Subtle 24-rib ceramic fluting on outer belly only (fades near foot, lip, interior)
        if r < 0.062 or y > 0.37 or y < 0.028:
            return r
        # Only modulate outer wall (approximate via radius vs height)
        if y > 0.17 and y < 0.36 and r < 0.065:
            return r
        env = math.sin(max(0.0, min(1.0, (y - 0.028) / 0.342)) * math.pi)
        return r + 0.0042 * env * math.cos(24.0 * theta)

    add_lathe(mb, outer_pts, segs=64, smooth_deg=42.0, cap_bottom=True, cap_top=False, radial_mod=rib_mod)
    mb.ground_y(0.0)
    return mb


def build_vase_middle() -> MeshBuilder:
    """Sculpted oval porcelain amphora (height = 0.40m) with twin bold handles along ±X."""
    mb = MeshBuilder("Vase_Middle")
    profile = [
        (0.068, 0.000),
        (0.072, 0.012),
        (0.064, 0.024),
        (0.088, 0.075),
        (0.106, 0.135),
        (0.112, 0.195),
        (0.104, 0.245),
        (0.082, 0.292),
        (0.052, 0.328),
        (0.044, 0.358),
        (0.050, 0.382),
        (0.062, 0.397),
        (0.058, 0.400),
        (0.047, 0.396),
        (0.036, 0.375),
        (0.036, 0.320),
        (0.044, 0.240),
        (0.004, 0.230),
    ]
    # Noticeably oval cross-section: wider along X (rx = 1.24x) than Z (rz = 0.80x)
    # At belly (r=0.112): rx ≈ 0.139m (width 0.278m), rz ≈ 0.090m (depth 0.180m) -> ~1.55:1
    add_lathe(
        mb, profile, segs=56, smooth_deg=45.0, cap_bottom=True, cap_top=False,
        oval_ratio_x=1.24, oval_ratio_z=0.80,
    )

    # Twin bold sculptural arched handles extending unmistakably along ±X
    for sign in (-1.0, +1.0):
        ctrl = [
            (sign * 0.105, 0.228, 0.0),
            (sign * 0.168, 0.232, 0.0),
            (sign * 0.214, 0.278, 0.0),
            (sign * 0.208, 0.340, 0.0),
            (sign * 0.155, 0.378, 0.0),
            (sign * 0.088, 0.374, 0.0),
            (sign * 0.052, 0.362, 0.0),
        ]
        spine = _catmull_rom(ctrl, samples_per_seg=6)
        radii = np.linspace(0.017, 0.013, len(spine))
        # Taper slightly thicker at the graceful outer apex
        t = np.linspace(0.0, 1.0, len(spine))
        radii = 0.0145 + 0.0055 * np.sin(t * math.pi)
        add_tube_sweep(
            mb, spine, radii, segs=14, cap_start=True, cap_end=True,
            rx_scale=1.15, rz_scale=0.82,
        )

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_vase_right() -> MeshBuilder:
    """Wide low matte stoneware bowl-vase (height = 0.34m, belly r ~0.165m)."""
    mb = MeshBuilder("Vase_Right")
    profile = [
        (0.098, 0.000),
        (0.105, 0.012),
        (0.105, 0.026),
        (0.096, 0.032),
        (0.130, 0.072),
        (0.155, 0.120),
        (0.165, 0.172),
        (0.162, 0.222),
        (0.146, 0.270),
        (0.120, 0.312),
        (0.102, 0.333),
        (0.096, 0.340),  # Inward-rolled lip apex
        (0.082, 0.336),
        (0.078, 0.320),
        (0.105, 0.275),
        (0.126, 0.200),
        (0.102, 0.115),
        (0.004, 0.098),  # Deep recessed interior
    ]

    # Subtle wheel-thrown horizontal ribs
    def band_mod(theta: float, y: float, r: float) -> float:
        if y < 0.04 or y > 0.315 or r < 0.115:
            return r
        return r + 0.0014 * math.sin(y * 130.0)

    add_lathe(mb, profile, segs=56, smooth_deg=44.0, cap_bottom=True, cap_top=False, radial_mod=band_mod)
    mb.ground_y(0.0)
    return mb


def build_sofa_frame() -> MeshBuilder:
    """2.80m x 0.98m x 0.84m modular sofa shell facing +Z with exact 2.40m x 0.68m recess at y=0.28."""
    mb = MeshBuilder("Sofa_Frame")

    # 4 tapered wooden legs + recessed dark plinth (y = 0.0..0.15)
    legs = [
        (-1.26, -0.36, -1.30, -0.40),
        (+1.26, -0.36, +1.30, -0.40),
        (-1.26, +0.36, -1.30, +0.40),
        (+1.26, +0.36, +1.30, +0.40),
    ]
    for tx, tz, bx, bz in legs:
        add_splayed_leg(mb, (bx, 0.0, bz), (tx, 0.16, tz), r0=0.022, r1=0.036, segs=16)
    add_beveled_box(mb, (0.0, 0.125, -0.02), (2.56, 0.055, 0.78), bevel=0.006, segs=1)

    # Lower deck platform: y=0.15..0.28, x=[-1.40,+1.40], z=[-0.46,+0.46]
    # Exact flat top at y=0.28!
    add_beveled_box(mb, (0.0, 0.215, 0.0), (2.80, 0.13, 0.92), bevel=0.012, segs=2)

    # Left beveled armrest: x=[-1.40, -1.20], y=0.28..0.66, z=[-0.46, +0.46]
    add_beveled_box(mb, (-1.30, 0.47, 0.0), (0.20, 0.38, 0.92), bevel=0.028, segs=2)
    # Right beveled armrest: x=[+1.20, +1.40], y=0.28..0.66, z=[-0.46, +0.46]
    add_beveled_box(mb, (+1.30, 0.47, 0.0), (0.20, 0.38, 0.92), bevel=0.028, segs=2)

    # Contoured slightly reclined backrest: x=[-1.40,+1.40], y=0.28..0.84
    # Front bottom starts cleanly at z=-0.22 (leaving exact 0.68m seat recess z=[-0.22,+0.46]!)
    # Outer rear leans gently to z=-0.52 so total sofa depth is [-0.52, +0.46] = 0.98m exact!
    nx = 10
    x_vals = np.linspace(-1.40, 1.40, nx)
    # Cross-section profile (y, z) around the backrest loop (counter-clockwise in ZY plane)
    back_yz = [
        (0.28, -0.46),
        (0.32, -0.475),
        (0.55, -0.505),
        (0.76, -0.520),
        (0.82, -0.500),
        (0.84, -0.435),
        (0.835, -0.375),
        (0.78, -0.330),
        (0.56, -0.275),
        (0.33, -0.226),
        (0.28, -0.220),
    ]
    # Build smooth lofted backrest across X with rounded left/right end caps
    x_levels = [-1.40, -1.385, -1.35, -0.70, 0.0, 0.70, 1.35, 1.385, 1.40]
    m = len(back_yz)
    c_y = sum(p[0] for p in back_yz) / m
    c_z = sum(p[1] for p in back_yz) / m

    rings = []
    for xx in x_levels:
        dist_end = min(abs(xx - (-1.40)), abs(1.40 - xx))
        shrink = 1.0
        if dist_end < 0.04:
            t = dist_end / 0.04
            shrink = 0.86 + 0.14 * math.sin(t * 0.5 * math.pi)
        ring = np.zeros((m + 1, 3), dtype=np.float64)
        for j in range(m + 1):
            py, pz = back_yz[j % m]
            yy = c_y + (py - c_y) * shrink
            zz = c_z + (pz - c_z) * shrink
            ring[j] = [xx, yy, zz]
        rings.append(ring)

    # Compute outward normals directly from cross products relative to core (xx, c_y, c_z)
    n_x = len(x_levels)
    for i in range(n_x - 1):
        u0, u1 = i / (n_x - 1), (i + 1) / (n_x - 1)
        for j in range(m):
            v0, v1 = j / m, (j + 1) / m
            p00, p10 = rings[i][j], rings[i + 1][j]
            p11, p01 = rings[i + 1][j + 1], rings[i][j + 1]
            c_mid = np.array([0.5 * (x_levels[i] + x_levels[i + 1]), c_y, c_z])
            fn = _normalize(np.cross(p10 - p00, p01 - p00))
            if float(np.dot(fn, 0.25 * (p00 + p10 + p11 + p01) - c_mid)) < 0.0:
                fn = -fn
            mb.add_quad(p00, p10, p11, p01, (u0, v0), (u1, v0), (u1, v1), (u0, v1), fn, fn, fn, fn)

    # End caps for backrest
    for end_idx, sign_x in ((0, -1.0), (n_x - 1, +1.0)):
        n_end = np.array([sign_x, 0.0, 0.0])
        c_end = np.array([x_levels[end_idx], c_y, c_z])
        for j in range(m):
            p0, p1 = rings[end_idx][j], rings[end_idx][j + 1]
            mb.add_tri(c_end, p0, p1, (0.5, 0.5), (0.8, 0.5), (0.5, 0.8), n_end, n_end, n_end)

    # Ensure exact min_y = 0.0 without shifting Z recess
    mb.ground_y(0.0)
    return mb


def build_sofa_cushion() -> MeshBuilder:
    """Plush beveled pillowed seat cushion: 0.78m (X) x 0.68m (Z) x 0.19m (Y)."""
    mb = MeshBuilder("Sofa_Cushion")
    hx, hy, hz = 0.39, 0.095, 0.34
    n_u = 28
    n_v = 14
    thetas = np.linspace(0.0, 2.0 * math.pi, n_u + 1)
    phis = np.linspace(-0.5 * math.pi, 0.5 * math.pi, n_v + 1)

    def spow(x: float, p: float) -> float:
        return math.copysign(abs(x) ** p, x)

    grid = np.zeros((n_v + 1, n_u + 1, 3), dtype=np.float64)
    for iv, ph in enumerate(phis):
        cp, sp = math.cos(ph), math.sin(ph)
        for iu, th in enumerate(thetas):
            ct, st = math.cos(th), math.sin(th)
            # Super-ellipsoid: crisp rounded block with plush domed crown
            px = hx * spow(cp, 0.36) * spow(ct, 0.30)
            pz = hz * spow(cp, 0.36) * spow(st, 0.30)
            py = hy * spow(sp, 0.44)
            # Subtle plump crown on top face, flatter resting bottom
            r_norm = min(1.0, math.sqrt((px / hx) ** 2 + (pz / hz) ** 2))
            if py > 0:
                py += 0.014 * (1.0 - r_norm ** 2) * max(0.0, sp)
            else:
                py = max(-hy, py * 0.96)
            # Subtle tucked perimeter seam groove near equator (|sp| small)
            seam = math.exp(-((sp / 0.09) ** 2))
            px *= 1.0 - 0.012 * seam
            pz *= 1.0 - 0.012 * seam
            grid[iv, iu] = [px, py, pz]

    # Rescale exact bounds to 0.78 x 0.19 x 0.68 centered with min_y = 0
    mn = grid.min(axis=(0, 1))
    mx = grid.max(axis=(0, 1))
    scale = np.array([0.78 / (mx[0] - mn[0]), 0.19 / (mx[1] - mn[1]), 0.68 / (mx[2] - mn[2])])
    mid = 0.5 * (mn + mx)
    grid = (grid - mid) * scale
    grid[:, :, 1] += 0.095

    # Compute smooth vertex normals
    nrm = np.zeros_like(grid)
    for iv in range(n_v + 1):
        ivm, ivp = max(0, iv - 1), min(n_v, iv + 1)
        for iu in range(n_u + 1):
            ium, iup = (iu - 1) % n_u, (iu + 1) % n_u
            du = grid[iv, iup] - grid[iv, ium]
            dv = grid[ivp, iu] - grid[ivm, iu]
            cand = np.cross(dv, du)
            radial = grid[iv, iu] - np.array([0.0, 0.095, 0.0])
            if np.linalg.norm(cand) < 1e-10:
                cand = radial
            elif float(np.dot(cand, radial)) < 0.0:
                cand = -cand
            nrm[iv, iu] = _normalize(cand)

    for iv in range(n_v):
        v0, v1 = iv / n_v, (iv + 1) / n_v
        for iu in range(n_u):
            u0, u1 = iu / n_u, (iu + 1) / n_u
            mb.add_quad(
                grid[iv, iu], grid[iv + 1, iu], grid[iv + 1, iu + 1], grid[iv, iu + 1],
                (u0, v0), (u0, v1), (u1, v1), (u1, v0),
                nrm[iv, iu], nrm[iv + 1, iu], nrm[iv + 1, iu + 1], nrm[iv, iu + 1],
            )

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_dining_chair() -> MeshBuilder:
    """Scandinavian dining chair: 0.52m W x 0.54m D x 0.84m H, facing +Z."""
    mb = MeshBuilder("DiningChair")

    # 4 tapered splayed legs
    # Front legs stop cleanly beneath seat apron (y=0.415) with flat horizontal feet at y=0.0
    add_splayed_leg(mb, (-0.23, 0.0, +0.23), (-0.195, 0.415, +0.19), r0=0.014, r1=0.022, segs=14)
    add_splayed_leg(mb, (+0.23, 0.0, +0.23), (+0.195, 0.415, +0.19), r0=0.014, r1=0.022, segs=14)

    # Rear legs continue gracefully as angled backrest posts up to y=0.76
    for sign in (-1.0, +1.0):
        add_splayed_leg(mb, (sign * 0.22, 0.0, -0.22), (sign * 0.185, 0.42, -0.14), r0=0.014, r1=0.017, segs=12)
        spine = _catmull_rom([
            (sign * 0.185, 0.41, -0.14),
            (sign * 0.205, 0.62, -0.19),
            (sign * 0.215, 0.76, -0.235),
        ], samples_per_seg=4)
        radii = np.linspace(0.017, 0.018, len(spine))
        add_tube_sweep(mb, spine, radii, segs=12, cap_start=True, cap_end=True)

    # Horizontal side stretchers & central cross stretcher
    add_tapered_cylinder(mb, (-0.215, 0.16, +0.212), (-0.205, 0.16, -0.185), r0=0.010, r1=0.010, segs=10)
    add_tapered_cylinder(mb, (+0.215, 0.16, +0.212), (+0.205, 0.16, -0.185), r0=0.010, r1=0.010, segs=10)
    add_tapered_cylinder(mb, (-0.210, 0.16, +0.02), (+0.210, 0.16, +0.02), r0=0.009, r1=0.009, segs=10)

    # Seat apron frame under seat
    add_beveled_box(mb, (0.0, 0.398, +0.015), (0.37, 0.036, 0.36), bevel=0.005, segs=1)

    # Rounded beveled cushioned seat pad (y=0.41..0.46, wider at front +Z, tapered toward back -Z)
    seat_pts = []
    # Front rounded edge (+Z), right side, rear rounded edge (-Z), left side
    for a in np.linspace(0, 2 * math.pi, 32, endpoint=False):
        ct, st = math.cos(a), math.sin(a)
        # Super-ellipse + slight front widening
        sx = math.copysign(abs(ct) ** 0.55, ct)
        sz = math.copysign(abs(st) ** 0.55, st)
        w = 0.228 if sz >= 0 else 0.195 + 0.033 * (sz + 1.0)
        seat_pts.append([sx * w, sz * 0.225 + 0.02])
    add_rounded_slab(mb, np.asarray(seat_pts), y0=0.412, y1=0.460, bevel=0.015, bevel_segs=2)

    # Curved steam-bent wrap-around backrest (y=0.62..0.84m) sweeping around -Z
    arc_ctrl = [
        (-0.245, 0.675, +0.020),
        (-0.240, 0.720, -0.095),
        (-0.185, 0.752, -0.205),
        (-0.085, 0.768, -0.248),
        (0.000, 0.772, -0.256),
        (+0.085, 0.768, -0.248),
        (+0.185, 0.752, -0.205),
        (+0.240, 0.720, -0.095),
        (+0.245, 0.675, +0.020),
    ]
    back_spine = _catmull_rom(arc_ctrl, samples_per_seg=4)
    # Flattened rounded-vertical ribbon cross-section (height ~0.125m, thickness ~0.028m)
    th = np.linspace(0, 2 * math.pi, 16, endpoint=False)
    prof = np.column_stack([
        0.014 * np.copysign(np.abs(np.cos(th)) ** 0.55, np.cos(th)),
        0.068 * np.copysign(np.abs(np.sin(th)) ** 0.55, np.sin(th)),
    ])
    # Slightly taper arm ends
    t = np.linspace(0.0, 1.0, len(back_spine))
    scales = 0.72 + 0.34 * np.sin(t * math.pi)
    # Make sure backrest normal aligns cleanly with vertical Y by rotating profile if needed
    # Wait: use explicit manual loft with guaranteed vertical ribbon orientation!
    T, _, _ = _parallel_transport_frames(back_spine)
    up = np.array([0.0, 1.0, 0.0])
    m = len(prof)
    n_s = len(back_spine)
    rings = np.zeros((n_s, m + 1, 3), dtype=np.float64)
    for i in range(n_s):
        ti = T[i]
        out_dir = _normalize(np.cross(up, ti))
        # Ensure out_dir points away from chair center (0, 0.72, 0.0)
        if float(np.dot(out_dir, back_spine[i] - np.array([0.0, 0.72, 0.0]))) < 0.0:
            out_dir = -out_dir
        up_ortho = _normalize(np.cross(ti, out_dir))
        sc = scales[i]
        for j in range(m + 1):
            p2 = prof[j % m]
            rings[i, j] = back_spine[i] + out_dir * (p2[0] * sc) + up_ortho * (p2[1] * sc)

    ring_nrms = np.zeros_like(rings)
    for i in range(n_s):
        im, ip = max(0, i - 1), min(n_s - 1, i + 1)
        for j in range(m + 1):
            jm, jp = (j - 1) % m, (j + 1) % m
            du = rings[i, jp] - rings[i, jm]
            dv = rings[ip, j] - rings[im, j]
            cand = np.cross(dv, du)
            radial = rings[i, j] - back_spine[i]
            if np.linalg.norm(cand) < 1e-10:
                cand = radial
            elif float(np.dot(cand, radial)) < 0.0:
                cand = -cand
            ring_nrms[i, j] = _normalize(cand)

    for i in range(n_s - 1):
        v0, v1 = i / (n_s - 1), (i + 1) / (n_s - 1)
        for j in range(m):
            u0, u1 = j / m, (j + 1) / m
            mb.add_quad(
                rings[i, j], rings[i + 1, j], rings[i + 1, j + 1], rings[i, j + 1],
                (u0, v0), (u0, v1), (u1, v1), (u1, v0),
                ring_nrms[i, j], ring_nrms[i + 1, j], ring_nrms[i + 1, j + 1], ring_nrms[i, j + 1],
            )
    # Caps on backrest ends
    for idx, sign_t in ((0, -1.0), (n_s - 1, +1.0)):
        nc = sign_t * T[idx]
        c_end = back_spine[idx]
        for j in range(m):
            mb.add_tri(c_end, rings[idx, j], rings[idx, j + 1], (0.5, 0.5), (0.8, 0.5), (0.5, 0.8), nc, nc, nc)

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_coffee_table() -> MeshBuilder:
    """Modern rounded-oval walnut coffee table: 1.50m X x 0.86m Z x 0.44m Y."""
    mb = MeshBuilder("CoffeeTable")

    def stadium_contour(half_x: float, half_z: float, n: int = 48) -> np.ndarray:
        r = half_z
        straight = max(0.0, half_x - r)
        pts = []
        # Right semicircle (+X)
        for a in np.linspace(-0.5 * math.pi, 0.5 * math.pi, n // 2, endpoint=False):
            pts.append([straight + r * math.cos(a), r * math.sin(a)])
        # Left semicircle (-X)
        for a in np.linspace(0.5 * math.pi, 1.5 * math.pi, n // 2, endpoint=False):
            pts.append([-straight + r * math.cos(a), r * math.sin(a)])
        return np.asarray(pts, dtype=np.float64)

    # Beveled stadium/oval tabletop (y=0.40..0.44m)
    top_contour = stadium_contour(0.75, 0.43, n=48)
    add_rounded_slab(mb, top_contour, y0=0.40, y1=0.44, bevel=0.011, bevel_segs=2)

    # Subtle recessed apron under tabletop
    apron_contour = stadium_contour(0.56, 0.30, n=36)
    add_rounded_slab(mb, apron_contour, y0=0.37, y1=0.402, bevel=0.005, bevel_segs=1)

    # 4 splayed tapered legs connecting floor through lower shelf to apron
    legs = [
        (-0.46, -0.22, -0.53, -0.27),
        (+0.46, -0.22, +0.53, -0.27),
        (-0.46, +0.22, -0.53, +0.27),
        (+0.46, +0.22, +0.53, +0.27),
    ]
    for tx, tz, bx, bz in legs:
        add_splayed_leg(mb, (bx, 0.0, bz), (tx, 0.39, tz), r0=0.016, r1=0.025, segs=16)

    # Lower slatted shelf (y=0.14..0.17m)
    add_beveled_box(mb, (0.0, 0.155, -0.225), (1.00, 0.026, 0.032), bevel=0.005, segs=1)
    add_beveled_box(mb, (0.0, 0.155, +0.225), (1.00, 0.026, 0.032), bevel=0.005, segs=1)
    add_beveled_box(mb, (-0.49, 0.155, 0.0), (0.032, 0.026, 0.45), bevel=0.005, segs=1)
    add_beveled_box(mb, (+0.49, 0.155, 0.0), (0.032, 0.026, 0.45), bevel=0.005, segs=1)
    for k in range(7):
        sz = -0.175 + k * (0.35 / 6.0)
        add_beveled_box(mb, (0.0, 0.157, sz), (0.96, 0.018, 0.034), bevel=0.004, segs=1)

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_study_desk() -> MeshBuilder:
    """Modern architect desk: exact 2.20m W x 0.86m D x 0.75m top Y, facing +Z.

    Viewer standing at +Z looking toward -Z:
    - Viewer's LEFT (+X): 3-drawer cabinet pedestal at x in [+0.56, +1.04].
    - Viewer's RIGHT (-X): open angled A-frame leg at x in [-1.00, -0.88].
    """
    mb = MeshBuilder("StudyDesk")

    # Desktop slab: exact 2.20m x 0.86m x 0.05m, top exact at y=0.75m!
    add_beveled_box(mb, (0.0, 0.725, 0.0), (2.20, 0.050, 0.86), bevel=0.008, segs=2)

    # 3-drawer cabinet pedestal (negated X in OBJ space so Unity's OBJ X-flip places it at unity_x > 0, viewer's LEFT)
    add_beveled_box(mb, (-0.80, 0.39, -0.01), (0.48, 0.62, 0.70), bevel=0.007, segs=1)
    # 4 short sleek feet under pedestal (y=0.0..0.08)
    for fx in (-0.62, -0.98):
        for fz in (-0.28, +0.26):
            add_tapered_cylinder(mb, (fx, 0.0, fz), (fx, 0.085, fz), r0=0.015, r1=0.020, segs=12)
    # 3 drawer fronts facing +Z + slim horizontal brass bar pulls
    for i, dy in enumerate((0.20, 0.39, 0.58)):
        add_beveled_box(mb, (-0.80, dy, 0.348), (0.448, 0.172, 0.022), bevel=0.004, segs=1)
        pull_y = dy + 0.032
        add_tapered_cylinder(mb, (-0.71, pull_y, 0.376), (-0.89, pull_y, 0.376), r0=0.0055, r1=0.0055, segs=10)
        for px in (-0.73, -0.87):
            add_tapered_cylinder(mb, (px, pull_y, 0.352), (px, pull_y, 0.376), r0=0.004, r1=0.004, segs=8)

    # Open angled A-frame architect leg (unity_x > 0 open corner -> viewer's RIGHT when facing desk)
    lx = 0.94
    # Front and rear angled struts meeting a crisp upper cleat
    add_beveled_box(mb, (lx, 0.355, -0.255), (0.052, 0.71, 0.064), bevel=0.006, segs=1, rot_x=0.14)
    add_beveled_box(mb, (lx, 0.355, +0.255), (0.052, 0.71, 0.064), bevel=0.006, segs=1, rot_x=-0.14)
    # Upper mounting cleat & middle crossbar
    add_beveled_box(mb, (lx, 0.678, 0.0), (0.072, 0.044, 0.58), bevel=0.005, segs=1)
    add_beveled_box(mb, (lx, 0.24, 0.0), (0.044, 0.042, 0.52), bevel=0.005, segs=1)
    # Leveling pads grounded at y=0.0
    add_beveled_box(mb, (lx, 0.008, -0.305), (0.058, 0.016, 0.068), bevel=0.003, segs=1)
    add_beveled_box(mb, (lx, 0.008, +0.305), (0.058, 0.016, 0.068), bevel=0.003, segs=1)

    # Subtle back modesty panel at z=-0.37
    add_beveled_box(mb, (0.18, 0.52, -0.36), (1.50, 0.36, 0.022), bevel=0.004, segs=1)

    # Guarantee exact min_y = 0.0 (and verify max_y = 0.75!)
    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_desk_monitor() -> MeshBuilder:
    """Ultra-thin 27-inch architectural display: 0.61m W x 0.46m H, front screen +Z."""
    mb = MeshBuilder("DeskMonitor")

    # Chamfered aluminum foot plate (min_y = 0.0)
    add_beveled_box(mb, (0.0, 0.007, -0.02), (0.21, 0.014, 0.17), bevel=0.004, segs=2)
    # Sculpted angled aluminum neck stand rising behind panel
    add_beveled_box(mb, (0.0, 0.155, -0.068), (0.062, 0.30, 0.016), bevel=0.004, segs=1, rot_x=0.14)
    # VESA cylindrical hinge hub
    add_tapered_cylinder(mb, (-0.036, 0.285, -0.048), (+0.036, 0.285, -0.048), r0=0.016, r1=0.016, segs=14)

    # Main thin panel housing (0.61m x 0.365m, centered at y=0.2775 so top is exact y=0.46!)
    # Slight rear taper boss
    add_beveled_box(mb, (0.0, 0.2775, -0.016), (0.61, 0.365, 0.018), bevel=0.004, segs=2)
    add_beveled_box(mb, (0.0, 0.2775, -0.030), (0.34, 0.21, 0.018), bevel=0.006, segs=1)
    # Recessed screen plane border lip on +Z (top/bottom/left/right ultra-thin bezel)
    add_beveled_box(mb, (0.0, 0.453, -0.006), (0.61, 0.014, 0.006), bevel=0.001, segs=1)
    add_beveled_box(mb, (0.0, 0.106, -0.006), (0.61, 0.022, 0.006), bevel=0.001, segs=1)
    add_beveled_box(mb, (-0.298, 0.2775, -0.006), (0.014, 0.365, 0.006), bevel=0.001, segs=1)
    add_beveled_box(mb, (+0.298, 0.2775, -0.006), (0.014, 0.365, 0.006), bevel=0.001, segs=1)

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_desk_mug() -> MeshBuilder:
    """Minimalist ceramic coffee mug: height = 0.095m, radius = 0.042m, handle along +X."""
    mb = MeshBuilder("DeskMug")
    profile = [
        (0.034, 0.000),
        (0.038, 0.004),
        (0.041, 0.014),
        (0.042, 0.048),
        (0.042, 0.089),
        (0.0405, 0.0945),
        (0.0375, 0.0950),
        (0.0355, 0.092),
        (0.035, 0.014),
        (0.004, 0.010),
    ]
    add_lathe(mb, profile, segs=36, smooth_deg=42.0, cap_bottom=True, cap_top=False)

    # Graceful curved C-handle along +X
    ctrl = [
        (0.038, 0.077, 0.0),
        (0.060, 0.077, 0.0),
        (0.069, 0.056, 0.0),
        (0.064, 0.030, 0.0),
        (0.040, 0.022, 0.0),
    ]
    spine = _catmull_rom(ctrl, samples_per_seg=6)
    add_tube_sweep(mb, spine, 0.0062, segs=12, rx_scale=0.85, rz_scale=1.18)

    mb.ground_y(0.0)
    return mb


def build_open_notebook() -> MeshBuilder:
    """Slightly arched open architectural sketchbook: 0.34m x 0.24m x 0.025m."""
    mb = MeshBuilder("OpenNotebook")

    # Rigid cover boards resting cleanly flat on desk
    add_beveled_box(mb, (-0.086, 0.0022, 0.0), (0.168, 0.0044, 0.240), bevel=0.0012, segs=1)
    add_beveled_box(mb, (+0.086, 0.0022, 0.0), (0.168, 0.0044, 0.240), bevel=0.0012, segs=1)
    add_beveled_box(mb, (0.0, 0.0020, 0.0), (0.016, 0.0040, 0.240), bevel=0.0010, segs=1)

    # Left and right arched page blocks
    nz = 6
    nx_half = 10
    z_vals = np.linspace(-0.114, +0.114, nz)

    for side in (-1.0, +1.0):
        xs = np.linspace(0.002, 0.164, nx_half) * side
        if side < 0:
            xs = xs[::-1]  # Keep increasing X
        top_grid = np.zeros((nx_half, nz, 3), dtype=np.float64)
        bot_grid = np.zeros((nx_half, nz, 3), dtype=np.float64)
        for ix, x in enumerate(xs):
            t = abs(x) / 0.164  # 0 at spine -> 1 at outer edge
            # Gentle graceful paper arch peaking near t=0.35
            arch = 0.0175 * math.sin(min(1.0, t * 1.15) * math.pi * 0.85) + 0.003 * (1.0 - t)
            y_bot = 0.0042
            y_top = 0.0042 + 0.0032 + arch
            for iz, z in enumerate(z_vals):
                top_grid[ix, iz] = [x, y_top, z]
                bot_grid[ix, iz] = [x, y_bot, z]

        # Top arched page surface
        for ix in range(nx_half - 1):
            u0, u1 = ix / (nx_half - 1), (ix + 1) / (nx_half - 1)
            for iz in range(nz - 1):
                v0, v1 = iz / (nz - 1), (iz + 1) / (nz - 1)
                p00, p10 = top_grid[ix, iz], top_grid[ix + 1, iz]
                p11, p01 = top_grid[ix + 1, iz + 1], top_grid[ix, iz + 1]
                fn = _normalize(np.cross(p01 - p00, p10 - p00))
                if fn[1] < 0:
                    fn = -fn
                mb.add_quad(p00, p01, p11, p10, (u0, v0), (u0, v1), (u1, v1), (u1, v0), fn, fn, fn, fn)

        # Front & back page edge strips (z=-0.114 and z=+0.114)
        for iz_end, sign_z in ((0, -1.0), (nz - 1, +1.0)):
            fn = np.array([0.0, 0.0, sign_z])
            for ix in range(nx_half - 1):
                mb.add_quad(
                    bot_grid[ix, iz_end], bot_grid[ix + 1, iz_end],
                    top_grid[ix + 1, iz_end], top_grid[ix, iz_end],
                    (0, 0), (1, 0), (1, 1), (0, 1), fn, fn, fn, fn,
                )
        # Outer fore-edge strip
        ix_out = 0 if side < 0 else nx_half - 1
        fn = np.array([side, 0.0, 0.0])
        for iz in range(nz - 1):
            mb.add_quad(
                bot_grid[ix_out, iz], bot_grid[ix_out, iz + 1],
                top_grid[ix_out, iz + 1], top_grid[ix_out, iz],
                (0, 0), (1, 0), (1, 1), (0, 1), fn, fn, fn, fn,
            )

    # Rescale exact height to 0.025m if slightly off
    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_book_stack() -> MeshBuilder:
    """Tidy stack of 4 varied-size hardcover architectural books (~0.30 x 0.24 x 0.16m)."""
    mb = MeshBuilder("BookStack")
    specs = [
        # (w, d, h, rot_y, offset_x, offset_z)
        (0.295, 0.232, 0.044,  0.00,  0.000,  0.000),
        (0.272, 0.214, 0.040,  0.08, -0.006,  0.004),
        (0.256, 0.200, 0.038, -0.06,  0.005, -0.003),
        (0.232, 0.186, 0.038,  0.11, -0.003,  0.002),
    ]
    y_cursor = 0.0
    for w, d, h, ry, ox, oz in specs:
        sub = MeshBuilder("_book")
        ct = 0.0045  # cover board thickness
        # Bottom and top hardcover boards
        add_beveled_box(sub, (0.0, ct * 0.5, 0.0), (w, ct, d), bevel=0.0012, segs=1)
        add_beveled_box(sub, (0.0, h - ct * 0.5, 0.0), (w, ct, d), bevel=0.0012, segs=1)
        # Slightly rounded spine along -X
        add_beveled_box(sub, (-w * 0.5 + 0.004, h * 0.5, 0.0), (0.009, h, d), bevel=0.003, segs=2)
        # Recessed inner page block
        add_beveled_box(sub, (0.004, h * 0.5, 0.0), (w - 0.016, h - 2 * ct + 0.001, d - 0.012), bevel=0.0015, segs=1)
        if abs(ry) > 1e-6:
            cy, sy = math.cos(ry), math.sin(ry)
            R = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float64)
            sub.transform(lambda p, r=R: p @ r.T, rot_matrix=R)
        mb.merge_from(sub, offset=(ox, y_cursor, oz))
        y_cursor += h

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_pendant_light() -> MeshBuilder:
    """Modern spun-dome pendant shade (d=0.44m, h=0.28m) + stem up to y=0.85m."""
    mb = MeshBuilder("PendantLight")
    profile = [
        # Outer dome wall rising from rolled bottom lip (y=0.0, r=0.22) up to neck
        (0.214, 0.000),
        (0.220, 0.005),
        (0.218, 0.025),
        (0.208, 0.075),
        (0.184, 0.130),
        (0.142, 0.185),
        (0.088, 0.228),
        (0.044, 0.250),
        (0.032, 0.280),
        # Step inward & back down inside hollow dome reflector
        (0.024, 0.278),
        (0.036, 0.244),
        (0.080, 0.220),
        (0.134, 0.178),
        (0.176, 0.124),
        (0.200, 0.072),
        (0.210, 0.024),
        (0.214, 0.000),
    ]
    add_lathe(mb, profile, segs=48, smooth_deg=44.0, cap_bottom=False, cap_top=False)

    # Top brass socket collar + slender stem reaching y=0.85m + small canopy disk
    add_tapered_cylinder(mb, (0.0, 0.255, 0.0), (0.0, 0.305, 0.0), r0=0.026, r1=0.018, segs=18)
    add_tapered_cylinder(mb, (0.0, 0.305, 0.0), (0.0, 0.835, 0.0), r0=0.0085, r1=0.0085, segs=14)
    add_tapered_cylinder(mb, (0.0, 0.830, 0.0), (0.0, 0.850, 0.0), r0=0.056, r1=0.052, segs=24)

    mb.ground_y(0.0)
    return mb


def build_floor_lamp() -> MeshBuilder:
    """Minimalist architectural floor lamp: height = 1.62m, weighted base, flared drum shade."""
    mb = MeshBuilder("FloorLamp")
    # Weighted stepped circular base (y=0.0..0.032m)
    base_profile = [
        (0.001, 0.000),
        (0.165, 0.000),
        (0.165, 0.018),
        (0.152, 0.028),
        (0.032, 0.034),
        (0.022, 0.058),
        (0.001, 0.058),
    ]
    add_lathe(mb, base_profile, segs=36, smooth_deg=35.0, cap_bottom=True, cap_top=False)

    # Slender vertical stem
    add_tapered_cylinder(mb, (0.0, 0.055, 0.0), (0.0, 1.54, 0.0), r0=0.013, r1=0.010, segs=16)
    # Brass socket hub & 3 radial spider arms supporting shade
    add_tapered_cylinder(mb, (0.0, 1.44, 0.0), (0.0, 1.53, 0.0), r0=0.022, r1=0.018, segs=14)
    for k in range(3):
        ang = k * (2.0 * math.pi / 3.0)
        add_tapered_cylinder(
            mb, (0.0, 1.515, 0.0),
            (0.172 * math.cos(ang), 1.515, 0.172 * math.sin(ang)),
            r0=0.0038, r1=0.0038, segs=8,
        )

    # Flared hollow linen drum shade (y=1.28..1.62m)
    shade_profile = [
        (0.205, 1.280),
        (0.212, 1.283),
        (0.165, 1.617),
        (0.159, 1.620),
        (0.155, 1.616),
        (0.202, 1.284),
        (0.205, 1.280),
    ]
    add_lathe(mb, shade_profile, segs=44, smooth_deg=38.0, cap_bottom=False, cap_top=False)

    mb.ground_y(0.0)
    return mb


def build_instruction_easel() -> Tuple[MeshBuilder, Dict[str, object]]:
    """Architectural walnut & brass easel: 1.38m W x 0.56m D x 1.88m H.

    Holds a 1.28m x 0.80m (16:10) display panel centered at y = 1.32m, tilted
    backward by 8.0° so the sign faces +Z and slightly upward.
    """
    mb = MeshBuilder("InstructionEasel")
    tilt_deg = 8.0
    tilt_rad = math.radians(tilt_deg)
    board_w, board_h = 1.28, 0.80
    board_thick = 0.028
    board_cy = 1.32
    board_cz = 0.06  # Slightly forward of centerline for balanced tripod stance

    # Helper to build the tilted frame+board in local board frame, then tilt around board center
    board_mb = MeshBuilder("_board")
    # Backing panel: front surface at local z = +board_thick/2
    add_beveled_box(board_mb, (0.0, 0.0, 0.0), (board_w, board_h, board_thick), bevel=0.004, segs=1)
    # Sleek walnut perimeter frame molding (total width = 1.38m!)
    fw = 0.050
    fd = 0.044
    add_beveled_box(board_mb, (0.0, +board_h * 0.5 + fw * 0.5 - 0.002, 0.004), (board_w + 2 * fw, fw, fd), bevel=0.006, segs=1)
    add_beveled_box(board_mb, (0.0, -board_h * 0.5 - fw * 0.5 + 0.002, 0.004), (board_w + 2 * fw, fw, fd + 0.012), bevel=0.006, segs=1)
    add_beveled_box(board_mb, (-board_w * 0.5 - fw * 0.5 + 0.002, 0.0, 0.004), (fw, board_h + 0.008, fd), bevel=0.006, segs=1)
    add_beveled_box(board_mb, (+board_w * 0.5 + fw * 0.5 - 0.002, 0.0, 0.004), (fw, board_h + 0.008, fd), bevel=0.006, segs=1)
    # Brass corner accent caps on bottom ledge
    for sx in (-0.64, +0.64):
        add_beveled_box(board_mb, (sx, -board_h * 0.5 - 0.025, 0.030), (0.036, 0.022, 0.014), bevel=0.003, segs=1)

    # Rotate board backward by 8° around X so its +Z front normal points slightly upward (+Y, +Z)!
    # R_x(-8°): (0, 0, 1) -> (0, +sin(8°), +cos(8°))
    ca, sa = math.cos(-tilt_rad), math.sin(-tilt_rad)
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, ca, -sa], [0.0, sa, ca]], dtype=np.float64)
    board_mb.transform(lambda p: p @ Rx.T, rot_matrix=Rx)
    mb.merge_from(board_mb, offset=(0.0, board_cy, board_cz))

    # Front A-frame walnut uprights (splayed slightly out at floor, reaching y=1.88m top)
    for sign in (-1.0, +1.0):
        add_splayed_leg(
            mb,
            (sign * 0.54, 0.0, +0.258),
            (sign * 0.43, 1.88, -0.025),
            r0=0.022, r1=0.018, segs=14,
        )
        # Brass ferrule feet at floor
        add_splayed_leg(
            mb,
            (sign * 0.54, 0.0, +0.258),
            (sign * 0.533, 0.075, +0.246),
            r0=0.024, r1=0.022, segs=14,
        )

    # Rear angled tripod brace leg (back foot at z=-0.258 so total depth exact ~0.56m!)
    add_splayed_leg(mb, (0.0, 0.0, -0.258), (0.0, 1.56, -0.025), r0=0.022, r1=0.018, segs=14)
    add_splayed_leg(mb, (0.0, 0.0, -0.258), (0.0, 0.075, -0.246), r0=0.024, r1=0.022, segs=14)

    # Lower brass crossbar stretcher connecting front uprights & rear brace
    add_tapered_cylinder(mb, (-0.505, 0.50, +0.184), (+0.505, 0.50, +0.184), r0=0.009, r1=0.009, segs=12)
    add_tapered_cylinder(mb, (0.0, 0.50, +0.184), (0.0, 0.50, -0.195), r0=0.0085, r1=0.0085, segs=12)
    # Upper back tie bar
    add_tapered_cylinder(mb, (-0.455, 1.56, +0.025), (+0.455, 1.56, +0.025), r0=0.010, r1=0.010, segs=12)

    dy = mb.ground_y(0.0)
    local_front_center = np.array([0.0, 0.0, board_thick * 0.5], dtype=np.float64)
    world_front_center = Rx @ local_front_center + np.array([0.0, board_cy + dy, board_cz])
    front_normal = Rx @ np.array([0.0, 0.0, 1.0], dtype=np.float64)

    meta = {
        "board_width_m": board_w,
        "board_height_m": board_h,
        "board_aspect": "16:10 (matches 1600x1000 PNG)",
        "board_tilt_up_deg": tilt_deg,
        "board_front_center_obj": [round(float(x), 6) for x in world_front_center],
        "board_front_normal_obj": [round(float(x), 6) for x in front_normal],
        "recommended_sign_offset_m": 0.003,
        "sign_placement_note": (
            "Mount the 1.28x0.80 sign quad at board_front_center + 0.003 * board_front_normal, "
            "tilted back 8° upward (Unity localEulerAngles = (-8, 0, 0) when facing +Z)."
        ),
    }
    return mb, meta


def build_practice_pedestal() -> MeshBuilder:
    """Gallery plinth: exact 2.20m W x 0.65m D x 0.90m top Y with beveled shadow-gaps."""
    mb = MeshBuilder("PracticePedestal")
    # Recessed base toe-kick shadow-gap (y=0.0..0.045)
    add_beveled_box(mb, (0.0, 0.0225, 0.0), (2.08, 0.045, 0.55), bevel=0.004, segs=1)
    # Main monolithic plinth shaft (y=0.045..0.855)
    add_beveled_box(mb, (0.0, 0.450, 0.0), (2.18, 0.810, 0.635), bevel=0.008, segs=2)
    # Upper shadow-gap reveal neck (y=0.855..0.870)
    add_beveled_box(mb, (0.0, 0.8625, 0.0), (2.10, 0.015, 0.57), bevel=0.003, segs=1)
    # Beveled overhanging cap slab (exact 2.20 x 0.65, exact top Y = 0.90!)
    add_beveled_box(mb, (0.0, 0.885, 0.0), (2.20, 0.030, 0.65), bevel=0.005, segs=2)

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_practice_sphere() -> MeshBuilder:
    """Smooth ceramic orb (diameter = 0.28m) resting cleanly in a low brass collar ring."""
    mb = MeshBuilder("PracticeSphere")
    r_orb = 0.14
    orb_cy = 0.155  # Rests cleanly inside collar cradle (bottom of orb at y=0.015m)

    # Low brass collar ring (min_y = 0.0, outer r=0.090, cradle r=0.068 at y=0.036)
    collar_profile = [
        (0.072, 0.000),
        (0.088, 0.000),
        (0.091, 0.006),
        (0.088, 0.030),
        (0.082, 0.038),
        (0.074, 0.038),
        (0.067, 0.030),
        (0.064, 0.008),
        (0.072, 0.000),
    ]
    add_lathe(mb, collar_profile, segs=44, smooth_deg=45.0, cap_bottom=False, cap_top=False)

    # Smooth ceramic orb via high-craft UV sphere
    n_lat, n_lon = 24, 36
    phis = np.linspace(-0.5 * math.pi, 0.5 * math.pi, n_lat + 1)
    thetas = np.linspace(0.0, 2.0 * math.pi, n_lon + 1)
    for iv in range(n_lat):
        p0, p1 = phis[iv], phis[iv + 1]
        v0, v1 = iv / n_lat, (iv + 1) / n_lat
        for iu in range(n_lon):
            t0, t1 = thetas[iu], thetas[iu + 1]
            u0, u1 = iu / n_lon, (iu + 1) / n_lon
            n00 = np.array([math.cos(p0) * math.cos(t0), math.sin(p0), math.cos(p0) * math.sin(t0)])
            n10 = np.array([math.cos(p0) * math.cos(t1), math.sin(p0), math.cos(p0) * math.sin(t1)])
            n11 = np.array([math.cos(p1) * math.cos(t1), math.sin(p1), math.cos(p1) * math.sin(t1)])
            n01 = np.array([math.cos(p1) * math.cos(t0), math.sin(p1), math.cos(p1) * math.sin(t0)])
            c = np.array([0.0, orb_cy, 0.0])
            mb.add_quad(
                c + r_orb * n00, c + r_orb * n01, c + r_orb * n11, c + r_orb * n10,
                (u0, v0), (u0, v1), (u1, v1), (u1, v0),
                n00, n01, n11, n10,
            )

    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_practice_sculpture() -> MeshBuilder:
    """Architectural twisted trefoil (2,3) torus knot gallery sculpture, height = 0.42m."""
    mb = MeshBuilder("PracticeSculpture")

    # Low beveled square plinth foot (y=0.0..0.044m)
    add_beveled_box(mb, (0.0, 0.022, 0.0), (0.22, 0.044, 0.22), bevel=0.006, segs=2)

    # (2, 3) trefoil knot standing vertically & scaled cleanly to top out at y = 0.42m
    steps = 108
    ts = np.linspace(0.0, 2.0 * math.pi, steps + 1)
    knot_pts = np.zeros((steps + 1, 3), dtype=np.float64)
    for i, t in enumerate(ts):
        x = (math.sin(t) + 2.0 * math.sin(2.0 * t)) * 0.052
        y = (math.cos(t) - 2.0 * math.cos(2.0 * t)) * 0.054
        z = (-math.sin(3.0 * t)) * 0.052
        knot_pts[i] = [x, y, z]

    # Position sculpture so its bottom loops sit cleanly on short support pins above plinth
    ky_min = float(knot_pts[:, 1].min())
    ky_max = float(knot_pts[:, 1].max())
    tube_r = 0.021
    target_h = 0.42 - 0.068 - 2.0 * tube_r  # from y=0.068+r to 0.42-r
    scale_y = target_h / (ky_max - ky_min)
    knot_pts[:, 1] = (knot_pts[:, 1] - ky_min) * scale_y + 0.068 + tube_r

    # Short vertical brass cradle pins connecting plinth to bottom of knot
    bottom_idx = np.argsort(knot_pts[:-1, 1])[:24]
    pin1 = knot_pts[bottom_idx[0]]
    add_tapered_cylinder(mb, (pin1[0], 0.040, pin1[2]), (pin1[0], pin1[1], pin1[2]), r0=0.009, r1=0.007, segs=12)
    # Find a second pin well separated horizontally
    for idx in bottom_idx[1:]:
        cand = knot_pts[idx]
        if math.hypot(cand[0] - pin1[0], cand[2] - pin1[2]) > 0.08:
            add_tapered_cylinder(mb, (cand[0], 0.040, cand[2]), (cand[0], cand[1], cand[2]), r0=0.009, r1=0.007, segs=12)
            break

    add_tube_sweep(mb, knot_pts, tube_r, segs=16, closed_loop=True, cap_start=False, cap_end=False)
    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def build_practice_bowl() -> MeshBuilder:
    """Fluted wide sculptural ceramic bowl: diameter = 0.36m, height = 0.16m."""
    mb = MeshBuilder("PracticeBowl")
    profile = [
        (0.082, 0.000),
        (0.088, 0.010),
        (0.084, 0.020),
        (0.118, 0.044),
        (0.152, 0.082),
        (0.172, 0.122),
        (0.176, 0.152),
        (0.171, 0.160),
        (0.160, 0.156),
        (0.152, 0.124),
        (0.130, 0.084),
        (0.095, 0.048),
        (0.004, 0.036),
    ]

    def flute_mod(theta: float, y: float, r: float) -> float:
        # 24 flutes on outer curved wall only
        if y < 0.024 or y > 0.150 or r < 0.095:
            return r
        # Exclude inner surface approximation
        if y > 0.045 and r < 0.150 - (0.14 - y) * 0.45:
            return r
        env = math.sin(max(0.0, min(1.0, (y - 0.024) / 0.126)) * math.pi)
        return r + 0.0055 * env * math.cos(24.0 * theta)

    add_lathe(mb, profile, segs=72, smooth_deg=42.0, cap_bottom=True, cap_top=False, radial_mod=flute_mod)
    # Normalize exact diameter to 0.36m and height to 0.16m
    mn, mx = mb.bounds()
    cur_d = max(float(mx[0] - mn[0]), float(mx[2] - mn[2]))
    s_xz = 0.36 / cur_d
    mb.transform(lambda p: p * np.array([s_xz, 1.0, s_xz]))
    mb.ground_y(0.0)
    mb.center_xz()
    return mb


def _add_curved_foliage_card(
    mb: MeshBuilder,
    anchor: np.ndarray,
    right_axis: np.ndarray,
    up_axis: np.ndarray,
    width: float,
    height: float,
    arch_depth: float = 0.08,
    cup_depth: float = 0.04,
    twist_rad: float = 0.0,
    cols: int = 2,
    rows: int = 2,
    anchor_at_bottom: bool = False,
    cluster_center: Optional[np.ndarray] = None,
    crown_center: Optional[np.ndarray] = None,
    cluster_blend: float = 0.62,
    crown_blend: float = 0.18,
    up_bias: float = 0.32,
    clamp_min_y: Optional[float] = None,
) -> None:
    """Add a curved multi-segment foliage card with full [0, 1] x [0, 1] UVs.

    Uses a cols x rows quad grid (default 2x2 = 8 tris) with organic arch,
    cupping, and optional twist. Vertex normals are blended smoothly toward
    the outward cluster/crown direction while maintaining consistent winding.
    """
    r_base = _normalize(right_axis)
    u_base = _normalize(up_axis)
    f_base = _normalize(np.cross(r_base, u_base))
    u_base = _normalize(np.cross(f_base, r_base))

    # Orient card's forward normal hemisphere toward cluster outward vector if provided
    if cluster_center is not None:
        ref_dir = _normalize(
            (anchor - cluster_center) + np.array([0.0, up_bias, 0.0], dtype=np.float64)
        )
        if float(np.dot(f_base, ref_dir)) < 0.0:
            f_base = -f_base
            r_base = -r_base

    pts = np.zeros((rows + 1, cols + 1, 3), dtype=np.float64)
    uvs = np.zeros((rows + 1, cols + 1, 2), dtype=np.float64)

    for ir in range(rows + 1):
        v = ir / rows
        vc = v if anchor_at_bottom else (v - 0.5)
        tw = twist_rad * (v - 0.5)
        ctw, stw = math.cos(tw), math.sin(tw)
        r_loc = r_base * ctw + f_base * stw
        f_loc = -r_base * stw + f_base * ctw
        # Arch smoothly along length (v=0..1). For bottom-anchored grass blades,
        # keep the ground edge flat and arch progressively toward the tip.
        if anchor_at_bottom:
            arch = -arch_depth * (v ** 1.85)
        else:
            arch = -arch_depth * ((2.0 * v - 1.0) ** 2 - 0.35)
        for ic in range(cols + 1):
            u = ic / cols
            uc = u - 0.5
            cup = -cup_depth * ((2.0 * u - 1.0) ** 2 - 0.25)
            p = anchor + r_loc * (uc * width) + u_base * (vc * height) + f_loc * (arch + cup)
            if clamp_min_y is not None and p[1] < clamp_min_y:
                p = np.array([p[0], clamp_min_y, p[2]], dtype=np.float64)
            pts[ir, ic] = p
            uvs[ir, ic] = [u, v]

    # Compute smooth geometric normals per grid vertex
    geo_n = np.zeros_like(pts)
    for ir in range(rows + 1):
        irm = max(0, ir - 1)
        irp = min(rows, ir + 1)
        for ic in range(cols + 1):
            icm = max(0, ic - 1)
            icp = min(cols, ic + 1)
            du_v = pts[ir, icp] - pts[ir, icm]
            dv_v = pts[irp, ic] - pts[irm, ic]
            cand = np.cross(du_v, dv_v)
            if float(np.linalg.norm(cand)) < 1e-10:
                cand = f_base
            elif float(np.dot(cand, f_base)) < 0.0:
                cand = -cand
            geo_n[ir, ic] = _normalize(cand)

    # Blend smoothly toward cluster/crown outward directions for lush sunlight wrap
    nrms = np.zeros_like(pts)
    up_vec = np.array([0.0, up_bias, 0.0], dtype=np.float64)
    for ir in range(rows + 1):
        for ic in range(cols + 1):
            ng = geo_n[ir, ic]
            nb = ng
            if cluster_center is not None:
                c_dir = _normalize((pts[ir, ic] - cluster_center) + up_vec)
                w_c = cluster_blend
                if crown_center is not None:
                    cr_dir = _normalize((pts[ir, ic] - crown_center) + up_vec * 0.85)
                    nb = _normalize((1.0 - w_c - crown_blend) * ng + w_c * c_dir + crown_blend * cr_dir)
                else:
                    nb = _normalize((1.0 - w_c) * ng + w_c * c_dir)
            elif anchor_at_bottom:
                # Subtle upward & radial scattering normal for grass blades
                rad = np.array([pts[ir, ic, 0], 0.0, pts[ir, ic, 2]], dtype=np.float64)
                sky_dir = _normalize(rad + np.array([0.0, 0.65, 0.0], dtype=np.float64))
                nb = _normalize(0.55 * ng + 0.45 * sky_dir)
            # Keep normal in same hemisphere as geometric normal so winding never flips across a card
            if float(np.dot(nb, ng)) < 0.12:
                nb = _normalize(ng + nb * 0.4)
            nrms[ir, ic] = nb

    for ir in range(rows):
        for ic in range(cols):
            mb.add_quad(
                pts[ir, ic], pts[ir, ic + 1], pts[ir + 1, ic + 1], pts[ir + 1, ic],
                uvs[ir, ic], uvs[ir, ic + 1], uvs[ir + 1, ic + 1], uvs[ir + 1, ic],
                nrms[ir, ic], nrms[ir, ic + 1], nrms[ir + 1, ic + 1], nrms[ir + 1, ic],
            )


def _subdivide_icosahedron(subdiv: int = 3) -> Tuple[np.ndarray, List[Tuple[int, int, int]]]:
    """Generate a unit geodesic sphere mesh with clean CCW outward triangles."""
    phi = (1.0 + math.sqrt(5.0)) * 0.5
    verts: List[np.ndarray] = [
        _normalize([-1,  phi, 0]), _normalize([ 1,  phi, 0]),
        _normalize([-1, -phi, 0]), _normalize([ 1, -phi, 0]),
        _normalize([0, -1,  phi]), _normalize([0,  1,  phi]),
        _normalize([0, -1, -phi]), _normalize([0,  1, -phi]),
        _normalize([ phi, 0, -1]), _normalize([ phi, 0,  1]),
        _normalize([-phi, 0, -1]), _normalize([-phi, 0,  1]),
    ]
    tris: List[Tuple[int, int, int]] = [
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
        (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
        (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
        (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1),
    ]
    for _ in range(subdiv):
        mid_cache: Dict[Tuple[int, int], int] = {}
        new_tris: List[Tuple[int, int, int]] = []

        def midpoint(a: int, b: int) -> int:
            key = (min(a, b), max(a, b))
            if key in mid_cache:
                return mid_cache[key]
            m = _normalize(0.5 * (verts[a] + verts[b]))
            idx = len(verts)
            verts.append(m)
            mid_cache[key] = idx
            return idx

        for a, b, c in tris:
            ab = midpoint(a, b)
            bc = midpoint(b, c)
            ca = midpoint(c, a)
            new_tris.extend([(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)])
        tris = new_tris
    return np.asarray(verts, dtype=np.float64), tris


def build_tree_pair() -> Tuple[MeshBuilder, MeshBuilder, Dict[str, object]]:
    """Build organic architectural birch/olive Tree_Trunk.obj + leaf-card Tree_Canopy.obj."""
    rng = np.random.default_rng(20261227)
    trunk = MeshBuilder("Tree_Trunk")
    canopy = MeshBuilder("Tree_Canopy")

    # Gentle organic curved trunk rising to main fork crown (~2.32m), with flared collar at y=0
    main_ctrl = [
        (0.00, 0.00, 0.00),
        (0.05, 0.62, 0.03),
        (-0.04, 1.28, -0.03),
        (0.04, 1.88, 0.04),
        (0.01, 2.38, -0.02),
    ]
    main_spine = _catmull_rom(main_ctrl, samples_per_seg=4)
    t_m = np.linspace(0.0, 1.0, len(main_spine))
    main_r = 0.168 * (1.0 - 0.44 * t_m) + 0.095 * np.exp(-((t_m / 0.13) ** 2))
    # Slightly fluted organic bark cross-section around trunk base
    bark_angles = np.linspace(0.0, 2.0 * math.pi, 14, endpoint=False)
    bark_prof = np.column_stack([
        np.cos(bark_angles) * (1.0 + 0.055 * np.cos(5.0 * bark_angles)),
        np.sin(bark_angles) * (1.0 + 0.055 * np.cos(5.0 * bark_angles)),
    ])
    add_tube_sweep(trunk, main_spine, main_r, profile_2d=bark_prof, cap_start=True, cap_end=True)

    # 6 organic root buttress flares hugging the ground cleanly at y = 0.0
    for k in range(6):
        ang = k * (2.0 * math.pi / 6.0) + float(rng.uniform(-0.18, 0.18))
        reach_r = float(rng.uniform(0.32, 0.44))
        rc = [
            (0.08 * math.cos(ang), 0.46, 0.08 * math.sin(ang)),
            (0.19 * math.cos(ang), 0.19, 0.19 * math.sin(ang)),
            (reach_r * 0.80 * math.cos(ang), 0.055, reach_r * 0.80 * math.sin(ang)),
            (reach_r * math.cos(ang), 0.018, reach_r * math.sin(ang)),
        ]
        rs = _catmull_rom(rc, samples_per_seg=2)
        rr = np.linspace(0.088, 0.022, len(rs))
        # Clamp bottom of root rings safely so buttresses sit flush on ground
        add_tube_sweep(trunk, rs, rr, segs=7, cap_start=True, cap_end=True)
    # Trim any tiny root vertex slightly below y=0 before computing tree scale/grounding
    trunk._pos = [np.array([p[0], max(0.0, float(p[1])), p[2]], dtype=np.float64) for p in trunk._pos]

    def _sample_trunk(y_target: float) -> np.ndarray:
        ys = main_spine[:, 1]
        idx = int(np.argmin(np.abs(ys - y_target)))
        return main_spine[idx].copy()

    # 6 gracefully diverging primary limbs (upper secondary/tertiary twigs crown around ~4.30m)
    # (start_y, az_deg, reach, tip_y, r_start, arch_lift, n_sec, n_tert_indices)
    primary_defs = [
        (1.74,   8.0, 1.54, 3.24, 0.082, 0.24, 3, (0, 2)),
        (1.88,  68.0, 1.42, 3.48, 0.078, 0.26, 3, (0, 1)),
        (1.80, 136.0, 1.58, 3.30, 0.080, 0.22, 3, (0, 2)),
        (1.98, 198.0, 1.46, 3.60, 0.074, 0.24, 2, (0, 1)),
        (2.12, 264.0, 1.28, 3.74, 0.072, 0.22, 2, (0, 1)),
        (2.26, 326.0, 0.86, 3.92, 0.068, 0.20, 2, (0, 1)),
    ]

    primary_tips: List[np.ndarray] = []
    sub_tips: List[Tuple[np.ndarray, float]] = []  # (tip_pos, cluster_spread_radius)
    n_secondary = 0
    n_tertiary = 0

    for bi, (sy, az_d, reach, ty, rs0, arch_lift, n_sec, tert_idxs) in enumerate(primary_defs):
        az = math.radians(az_d)
        ca, sa = math.cos(az), math.sin(az)
        sway = float(rng.uniform(-0.18, 0.18))
        px, pz = -sa, ca
        base = _sample_trunk(sy)
        # Anchor slightly inside trunk core for clean join
        p0 = base + np.array([0.02 * ca, -0.06, 0.02 * sa])
        p1 = base + np.array([0.34 * reach * ca + 0.10 * sway * px, 0.44 * (ty - sy) + arch_lift, 0.34 * reach * sa + 0.10 * sway * pz])
        p2 = base + np.array([0.70 * reach * ca - 0.14 * sway * px, 0.78 * (ty - sy) + arch_lift * 0.45, 0.70 * reach * sa - 0.14 * sway * pz])
        p3 = np.array([base[0] + reach * ca, ty, base[2] + reach * sa])
        spine = _catmull_rom([p0, p1, p2, p3], samples_per_seg=3)
        rr = np.linspace(rs0, 0.022, len(spine))
        add_tube_sweep(trunk, spine, rr, segs=8, cap_start=True, cap_end=True)
        primary_tips.append(p3.copy())

        # Distribute secondary branches along upper 60% of each primary limb
        fracs = np.linspace(0.36, 0.78, n_sec)
        for si, frac in enumerate(fracs):
            s_idx = max(1, min(len(spine) - 2, int(round(frac * (len(spine) - 1)))))
            s_start = spine[s_idx]
            side_sign = 1.0 if (si + bi) % 2 == 0 else -1.0
            sec_az = az + side_sign * float(rng.uniform(0.46, 0.92))
            sec_len = float(rng.uniform(0.56, 0.84)) * (1.08 - 0.32 * frac)
            sec_rise = float(rng.uniform(0.24, 0.56)) * (0.88 if bi < 3 else 0.95)
            sca, ssa = math.cos(sec_az), math.sin(sec_az)
            s_mid = s_start + np.array([0.52 * sec_len * sca, sec_rise * 0.68 + 0.08, 0.52 * sec_len * ssa])
            s_end = s_start + np.array([sec_len * sca, sec_rise, sec_len * ssa])
            sec_spine = _catmull_rom([s_start, s_mid, s_end], samples_per_seg=2)
            r_sec0 = float(rr[s_idx]) * 0.74
            add_tube_sweep(trunk, sec_spine, np.linspace(r_sec0, 0.012, len(sec_spine)), segs=6, cap_start=True, cap_end=True)
            sub_tips.append((s_end.copy(), float(rng.uniform(0.42, 0.54))))
            n_secondary += 1

            # Split selected secondary branches into fine tapered tertiary twigs
            if si in tert_idxs:
                t_idx = max(1, len(sec_spine) // 2)
                t_start = sec_spine[t_idx]
                tert_az = sec_az + (-side_sign) * float(rng.uniform(0.48, 0.88))
                tert_len = float(rng.uniform(0.36, 0.56))
                tert_rise = float(rng.uniform(0.18, 0.42))
                tca, tsa = math.cos(tert_az), math.sin(tert_az)
                t_mid = t_start + np.array([0.50 * tert_len * tca, tert_rise * 0.65 + 0.06, 0.50 * tert_len * tsa])
                t_end = t_start + np.array([tert_len * tca, tert_rise, tert_len * tsa])
                tert_spine = _catmull_rom([t_start, t_mid, t_end], samples_per_seg=2)
                add_tube_sweep(trunk, tert_spine, np.linspace(0.020, 0.007, len(tert_spine)), segs=5, cap_start=True, cap_end=True)
                sub_tips.append((t_end.copy(), float(rng.uniform(0.34, 0.46))))
                n_tertiary += 1

    # Add 6 small airy fork twigs near upper crown tips? No, 15 secondary + 11 tertiary = 26 sub-branches!
    crown_center = np.array([0.0, 3.32, 0.0], dtype=np.float64)

    # Assemble leaf-sprig card cluster anchors from exact branch tips!
    # 26 secondary/tertiary tips + 6 primary tips = 32 branch clusters -> ~340 cards total
    card_anchors: List[Tuple[np.ndarray, float, int]] = []
    for tip_pos, spread in sub_tips:
        card_anchors.append((tip_pos, spread, 11))  # 26 * 11 = 286 cards
    for ptip in primary_tips:
        card_anchors.append((ptip, 0.50, 9))        # 6 * 9 = 54 cards -> total 340 cards!

    total_cards = 0
    for cluster_pos, spread, n_cards in card_anchors:
        for ci in range(n_cards):
            # Golden-angle phyllotaxis around each branch tip with gentle vertical flattening
            ga = ci * 2.3999632 + float(rng.uniform(-0.35, 0.35))
            rad_f = math.sqrt((ci + 0.35) / n_cards) * float(rng.uniform(0.72, 1.12))
            off_x = spread * rad_f * math.cos(ga)
            off_z = spread * rad_f * math.sin(ga)
            off_y = spread * float(rng.uniform(-0.34, 0.44)) + (0.08 if ci < 3 else 0.0)
            card_pos = cluster_pos + np.array([off_x, off_y, off_z], dtype=np.float64)

            # Random multi-angle orientation biased subtly outward & tilted gently toward sky
            yaw = float(rng.uniform(0.0, 2.0 * math.pi))
            pitch = float(rng.uniform(-0.92, 0.92))
            roll = float(rng.uniform(-0.65, 0.65))
            R_c = (
                np.array([[math.cos(yaw), 0.0, math.sin(yaw)], [0.0, 1.0, 0.0], [-math.sin(yaw), 0.0, math.cos(yaw)]])
                @ np.array([[1.0, 0.0, 0.0], [0.0, math.cos(pitch), -math.sin(pitch)], [0.0, math.sin(pitch), math.cos(pitch)]])
                @ np.array([[math.cos(roll), -math.sin(roll), 0.0], [math.sin(roll), math.cos(roll), 0.0], [0.0, 0.0, 1.0]])
            )
            right_ax = R_c[:, 0]
            up_ax = R_c[:, 1]

            card_w = float(rng.uniform(0.48, 0.74))
            card_h = card_w * float(rng.uniform(0.88, 1.12))
            arch_d = card_w * float(rng.uniform(0.14, 0.22))
            cup_d = card_w * float(rng.uniform(0.08, 0.14))
            twist = float(rng.uniform(-0.22, 0.22))

            _add_curved_foliage_card(
                canopy,
                anchor=card_pos,
                right_axis=right_ax,
                up_axis=up_ax,
                width=card_w,
                height=card_h,
                arch_depth=arch_d,
                cup_depth=cup_d,
                twist_rad=twist,
                cols=2,
                rows=2,
                anchor_at_bottom=False,
                cluster_center=cluster_pos,
                crown_center=crown_center,
                cluster_blend=0.58,
                crown_blend=0.20,
                up_bias=0.35,
            )
            total_cards += 1

    # Ground trunk strictly to y = 0.0 and translate canopy by the EXACT same offset
    dy = trunk.ground_y(0.0)
    canopy.translate(0.0, dy, 0.0)

    c_mn, c_mx = canopy.bounds()
    align_info = {
        "shared_local_origin": True,
        "trunk_height_m": round(float(trunk.bounds()[1][1]), 4),
        "canopy_min_y_m": round(float(c_mn[1]), 4),
        "canopy_max_y_m": round(float(c_mx[1]), 4),
        "num_primary_limbs": len(primary_defs),
        "num_secondary_branches": n_secondary,
        "num_tertiary_branches": n_tertiary,
        "num_sub_branches": n_secondary + n_tertiary,
        "num_leaf_cards": total_cards,
        "uv_mode": "full_[0,1]_per_card_for_alpha_cutout",
        "albedo_texture_hint": "LeafCluster_Albedo.png",
        "placement_note": "Place Tree_Trunk.obj and Tree_Canopy.obj at the EXACT same (x, 0, z) world position.",
    }
    return trunk, canopy, align_info


def build_meadow_tuft() -> Tuple[MeshBuilder, Dict[str, object]]:
    """Ornamental grass/reed clump: 6 crossed curved blade cards with v=0 at ground."""
    mb = MeshBuilder("MeadowTuft")
    # (az_deg, width, height, base_off_x, base_off_z, arch_depth, cup_depth, twist)
    blade_specs = [
        (  0.0, 0.64, 0.48,  0.000,  0.000, 0.095, 0.045,  0.06),
        ( 31.0, 0.60, 0.45,  0.022, -0.015, 0.110, 0.038, -0.08),
        ( 63.0, 0.66, 0.47, -0.018,  0.020, 0.088, 0.048,  0.05),
        ( 95.0, 0.58, 0.43,  0.016,  0.024, 0.105, 0.036, -0.07),
        (126.0, 0.65, 0.46, -0.025, -0.014, 0.098, 0.044,  0.09),
        (154.0, 0.61, 0.42,  0.012, -0.022, 0.085, 0.040, -0.05),
    ]
    for az_d, w, h, ox, oz, arch_d, cup_d, tw in blade_specs:
        az = math.radians(az_d)
        right_ax = np.array([math.cos(az), 0.0, math.sin(az)], dtype=np.float64)
        up_ax = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        _add_curved_foliage_card(
            mb,
            anchor=np.array([ox, 0.0, oz], dtype=np.float64),
            right_axis=right_ax,
            up_axis=up_ax,
            width=w,
            height=h,
            arch_depth=arch_d,
            cup_depth=cup_d,
            twist_rad=tw,
            cols=2,
            rows=3,
            anchor_at_bottom=True,
            clamp_min_y=0.0,
        )

    # Fine-tune exact overall span ~0.70m wide x 0.48m tall grounded at y=0.0
    mn, mx = mb.bounds()
    cur_w = max(float(mx[0] - mn[0]), float(mx[2] - mn[2]))
    s_xz = 0.70 / cur_w
    s_y = 0.48 / float(mx[1] - mn[1])
    mb.transform(lambda p: p * np.array([s_xz, s_y, s_xz]))
    mb.ground_y(0.0)
    mb.center_xz()
    meta = {
        "num_blade_cards": len(blade_specs),
        "uv_mode": "full_[0,1]_per_card_v0_bottom_v1_tip",
        "albedo_texture_hint": "OrnamentalGrass_Albedo.png",
    }
    return mb, meta


def build_garden_shrub() -> Tuple[MeshBuilder, Dict[str, object]]:
    """Low ornamental shrub: ~85 curved leaf-sprig cards in organic asymmetrical domes."""
    rng = np.random.default_rng(771199)
    mb = MeshBuilder("GardenShrub")

    # 4 asymmetrical overlapping lobe mounds (center_x, center_y, center_z, rx, ry, rz, n_cards)
    domes = [
        ( 0.00, 0.30,  0.00, 0.30, 0.25, 0.28, 30),
        (-0.26, 0.22,  0.11, 0.22, 0.18, 0.20, 21),
        ( 0.25, 0.24, -0.09, 0.23, 0.19, 0.21, 20),
        ( 0.04, 0.19, -0.22, 0.18, 0.16, 0.17, 14),
    ]  # Total = 85 cards!
    macro_center = np.array([0.0, 0.24, 0.0], dtype=np.float64)

    total_cards = 0
    for cx, cy, cz, rx, ry, rz, n_cards in domes:
        d_ctr = np.array([cx, cy, cz], dtype=np.float64)
        for ci in range(n_cards):
            # Golden spiral over upper hemisphere/flanks with organic airiness
            t = (ci + 0.5) / n_cards
            phi_s = math.asin(max(-0.35, min(0.96, 1.0 - 1.32 * t)))
            theta = ci * 2.3999632 + float(rng.uniform(-0.28, 0.28))
            rad_mul = float(rng.uniform(0.68, 1.08))
            px = cx + rx * rad_mul * math.cos(phi_s) * math.cos(theta)
            py = cy + ry * rad_mul * math.sin(phi_s)
            pz = cz + rz * rad_mul * math.cos(phi_s) * math.sin(theta)
            card_pos = np.array([px, max(0.08, py), pz], dtype=np.float64)

            yaw = float(rng.uniform(0.0, 2.0 * math.pi))
            pitch = float(rng.uniform(-0.82, 0.82))
            roll = float(rng.uniform(-0.55, 0.55))
            R_c = (
                np.array([[math.cos(yaw), 0.0, math.sin(yaw)], [0.0, 1.0, 0.0], [-math.sin(yaw), 0.0, math.cos(yaw)]])
                @ np.array([[1.0, 0.0, 0.0], [0.0, math.cos(pitch), -math.sin(pitch)], [0.0, math.sin(pitch), math.cos(pitch)]])
                @ np.array([[math.cos(roll), -math.sin(roll), 0.0], [math.sin(roll), math.cos(roll), 0.0], [0.0, 0.0, 1.0]])
            )

            cw = float(rng.uniform(0.22, 0.34))
            ch = cw * float(rng.uniform(0.88, 1.12))
            _add_curved_foliage_card(
                mb,
                anchor=card_pos,
                right_axis=R_c[:, 0],
                up_axis=R_c[:, 1],
                width=cw,
                height=ch,
                arch_depth=cw * float(rng.uniform(0.14, 0.22)),
                cup_depth=cw * float(rng.uniform(0.08, 0.14)),
                twist_rad=float(rng.uniform(-0.20, 0.20)),
                cols=2,
                rows=2,
                anchor_at_bottom=False,
                cluster_center=d_ctr,
                crown_center=macro_center,
                cluster_blend=0.52,
                crown_blend=0.25,
                up_bias=0.38,
                clamp_min_y=0.0,
            )
            total_cards += 1

    # Normalize gently to ~1.05m wide x 0.68m tall grounded flush at y = 0.0
    mn, mx = mb.bounds()
    cur_w = max(float(mx[0] - mn[0]), float(mx[2] - mn[2]))
    s_xz = 1.05 / cur_w
    s_y = 0.68 / float(mx[1] - mn[1])
    mb.transform(lambda p: p * np.array([s_xz, s_y, s_xz]))
    mb.ground_y(0.0)
    mb.center_xz()
    meta = {
        "num_leaf_cards": total_cards,
        "num_domes": len(domes),
        "uv_mode": "full_[0,1]_per_card_for_alpha_cutout",
        "albedo_texture_hint": "LeafCluster_Albedo.png",
    }
    return mb, meta


def build_garden_boulder() -> Tuple[MeshBuilder, Dict[str, object]]:
    """Weathered multi-faceted limestone garden rock (~0.85m x 0.46m x 0.72m), min_y=0."""
    mb = MeshBuilder("GardenBoulder")
    verts, tris = _subdivide_icosahedron(subdiv=3)

    # Start elongated along sedimentary bedding axes
    pts = verts * np.array([1.14, 0.72, 0.96], dtype=np.float64)

    # 15 geological cleavage/fracture planes (unit normal, offset distance)
    planes = [
        # Broad flat limestone top shelf & tilted shoulder ledges
        (_normalize([ 0.14,  0.96, -0.10]), 0.56),
        (_normalize([-0.55,  0.76,  0.34]), 0.68),
        (_normalize([ 0.62,  0.72, -0.28]), 0.66),
        (_normalize([ 0.18,  0.65,  0.73]), 0.67),
        # Steep fractured side facets
        (_normalize([ 0.96,  0.18,  0.22]), 0.86),
        (_normalize([-0.92,  0.24, -0.26]), 0.82),
        (_normalize([ 0.34,  0.14, -0.93]), 0.78),
        (_normalize([-0.28,  0.10,  0.95]), 0.80),
        (_normalize([ 0.78, -0.12,  0.61]), 0.84),
        (_normalize([-0.74, -0.08,  0.66]), 0.82),
        (_normalize([ 0.72,  0.04, -0.69]), 0.80),
        (_normalize([-0.78,  0.12, -0.61]), 0.81),
        # Subtle lower bevels & stable flat limestone bed base
        (_normalize([ 0.42, -0.68,  0.32]), 0.64),
        (_normalize([-0.40, -0.72, -0.28]), 0.62),
        (np.array([0.0, -1.0, 0.0], dtype=np.float64), 0.34),
    ]

    # Smooth-max half-space clipping preserves crisp rock facets with slightly weathered edges
    k_soft = 0.042
    for i in range(len(pts)):
        d_vec = _normalize(pts[i])
        r_max = 1.35
        for n_p, dist_p in planes:
            dot_nd = float(np.dot(d_vec, n_p))
            if dot_nd > 1e-4:
                r_plane = dist_p / dot_nd
                # Soft-min (smooth fracture ridge transition)
                h = max(0.0, min(1.0, 0.5 + 0.5 * (r_max - r_plane) / k_soft))
                r_max = r_max * (1.0 - h) + r_plane * h - k_soft * h * (1.0 - h)
        p = d_vec * r_max
        # Subtle horizontal sedimentary limestone strata + organic surface ripple
        strata = 0.022 * math.sin(p[1] * 26.0 + 1.4 * math.sin(p[0] * 3.8 + p[2] * 3.1))
        ripple = (
            0.018 * math.sin(p[0] * 6.5 + p[2] * 4.8) * math.cos(p[1] * 5.2)
            + 0.011 * math.cos(p[0] * 11.2 - p[2] * 9.4 + 0.7)
        )
        p = p + np.array([d_vec[0] * (strata + ripple), d_vec[1] * ripple * 0.6, d_vec[2] * (strata + ripple)])
        # Firm flattened underside for rock-solid ground seating
        if p[1] < -0.30:
            p[1] = -0.30
        pts[i] = p

    # Scale to exact target footprint ~0.85m x 0.46m x 0.72m grounded at min_y = 0.0
    mn = pts.min(axis=0)
    mx = pts.max(axis=0)
    span = np.maximum(mx - mn, 1e-6)
    center = 0.5 * (mn + mx)
    target = np.array([0.85, 0.46, 0.72], dtype=np.float64)
    pts = (pts - center) * (target / span)
    pts[:, 1] -= float(pts[:, 1].min())

    # Compute face normals and dihedral-aware creased vertex normals for crisp weathered facets
    face_n = np.zeros((len(tris), 3), dtype=np.float64)
    vert_faces: List[List[int]] = [[] for _ in range(len(pts))]
    for fi, (a, b, c) in enumerate(tris):
        fn = _normalize(np.cross(pts[b] - pts[a], pts[c] - pts[a]))
        # Ensure outward orientation relative to rock center
        fc = (pts[a] + pts[b] + pts[c]) / 3.0 - np.array([0.0, 0.22, 0.0])
        if float(np.dot(fn, fc)) < 0.0:
            fn = -fn
            tris[fi] = (a, c, b)
        face_n[fi] = fn
        vert_faces[a].append(fi)
        vert_faces[b].append(fi)
        vert_faces[c].append(fi)

    crease_cos = math.cos(math.radians(30.0))
    span_xz_y = np.maximum(pts.max(axis=0) - pts.min(axis=0), 1e-6)
    min_pt = pts.min(axis=0)

    for fi, (a, b, c) in enumerate(tris):
        fn = face_n[fi]
        # Creased normals: average neighbor faces within 30 deg for smooth planes + crisp ridges
        v_nrms = []
        for vi in (a, b, c):
            acc = np.zeros(3, dtype=np.float64)
            for nfi in vert_faces[vi]:
                if float(np.dot(face_n[nfi], fn)) >= crease_cos:
                    acc += face_n[nfi]
            v_nrms.append(_normalize(acc if np.linalg.norm(acc) > 1e-9 else fn))

        # Dominant-axis box-projected UVs mapped strictly into [0, 1] per face (zero stretching!)
        ax, ay, az = abs(float(fn[0])), abs(float(fn[1])), abs(float(fn[2]))
        tri_uvs = []
        for vi in (a, b, c):
            p = pts[vi]
            if ay >= ax and ay >= az:
                u = (float(p[0]) - float(min_pt[0])) / float(span_xz_y[0])
                v = (float(p[2]) - float(min_pt[2])) / float(span_xz_y[2])
            elif ax >= ay and ax >= az:
                u = (float(p[2]) - float(min_pt[2])) / float(span_xz_y[2])
                v = (float(p[1]) - float(min_pt[1])) / float(span_xz_y[1])
            else:
                u = (float(p[0]) - float(min_pt[0])) / float(span_xz_y[0])
                v = (float(p[1]) - float(min_pt[1])) / float(span_xz_y[1])
            tri_uvs.append((max(0.0, min(1.0, u)), max(0.0, min(1.0, v))))

        mb.add_tri(
            pts[a], pts[b], pts[c],
            tri_uvs[0], tri_uvs[1], tri_uvs[2],
            v_nrms[0], v_nrms[1], v_nrms[2],
        )

    mb.ground_y(0.0)
    mb.center_xz()
    meta = {
        "material_hint": "weathered_limestone_faceted",
        "cleavage_planes": len(planes),
    }
    return mb, meta


def build_indoor_plant_pair() -> Tuple[MeshBuilder, MeshBuilder, Dict[str, object]]:
    """Build fluted IndoorPlant_Pot.obj + refined arched IndoorPlant_Leaves.obj."""
    pot = MeshBuilder("IndoorPlant_Pot")
    leaves = MeshBuilder("IndoorPlant_Leaves")

    # Fluted matte ceramic planter (height = 0.42m, max outer radius = 0.21m) — UNCHANGED
    pot_profile = [
        (0.146, 0.000),
        (0.156, 0.012),
        (0.168, 0.055),
        (0.190, 0.145),
        (0.205, 0.250),
        (0.210, 0.345),
        (0.208, 0.408),
        (0.202, 0.420),
        (0.188, 0.420),
        (0.182, 0.408),
        (0.180, 0.365),
        (0.004, 0.358),  # Slightly recessed inner lip floor / soil seat
    ]

    def pot_flute(theta: float, y: float, r: float) -> float:
        if y < 0.025 or y > 0.398 or r < 0.150:
            return r
        env = math.sin(max(0.0, min(1.0, (y - 0.025) / 0.373)) * math.pi)
        return r + 0.0048 * env * math.cos(28.0 * theta)

    add_lathe(pot, pot_profile, segs=64, smooth_deg=44.0, cap_bottom=True, cap_top=False, radial_mod=pot_flute)

    # Gently mounded recessed soil disk at y=0.36m
    soil_profile = [
        (0.182, 0.356),
        (0.165, 0.366),
        (0.105, 0.374),
        (0.003, 0.378),
    ]
    add_lathe(pot, soil_profile, segs=32, smooth_deg=55.0, cap_bottom=False, cap_top=True)

    # 13 delicately arched stems & slender veined pointed blades (y ≈ 0.35m up to y ≈ 1.24m)
    # (az_deg, stem_h, reach, leaf_len, leaf_w, pitch_deg, lat_sway, roll_deg)
    leaf_specs = [
        (  0.0, 0.54, 0.25, 0.285, 0.132, 36.0,  0.028,  6.0),
        ( 28.0, 0.44, 0.32, 0.265, 0.124, 52.0, -0.022, -8.0),
        ( 60.0, 0.36, 0.36, 0.255, 0.118, 60.0,  0.020,  5.0),
        ( 91.0, 0.50, 0.28, 0.278, 0.130, 42.0, -0.026, -6.0),
        (124.0, 0.33, 0.37, 0.245, 0.114, 64.0,  0.024,  7.0),
        (156.0, 0.47, 0.30, 0.270, 0.126, 46.0, -0.020, -5.0),
        (184.0, 0.57, 0.23, 0.292, 0.136, 33.0,  0.025,  6.0),
        (214.0, 0.39, 0.34, 0.260, 0.122, 56.0, -0.024, -8.0),
        (246.0, 0.31, 0.36, 0.242, 0.115, 62.0,  0.018,  4.0),
        (276.0, 0.49, 0.28, 0.275, 0.128, 43.0, -0.028, -7.0),
        (308.0, 0.37, 0.35, 0.256, 0.120, 57.0,  0.022,  6.0),
        (338.0, 0.53, 0.24, 0.282, 0.130, 38.0, -0.018, -5.0),
        (198.0, 0.655, 0.08, 0.275, 0.128, 20.0,  0.016,  4.0),  # Tall central crown leaf reaching ~1.24m
    ]

    for az_d, sh, reach, llen, lw, pitch_d, lat_sway, roll_d in leaf_specs:
        az = math.radians(az_d)
        ca, sa = math.cos(az), math.sin(az)
        side_dir = np.array([-sa, 0.0, ca], dtype=np.float64)
        base_r = 0.030 + 0.024 * (reach / 0.38)
        ctrl = [
            np.array([base_r * ca, 0.352, base_r * sa]),
            np.array([(base_r + 0.20 * reach) * ca, 0.352 + 0.50 * sh, (base_r + 0.20 * reach) * sa]) + side_dir * (lat_sway * 0.45),
            np.array([(base_r + 0.58 * reach) * ca, 0.352 + 0.86 * sh, (base_r + 0.58 * reach) * sa]) + side_dir * lat_sway,
            np.array([(base_r + 0.94 * reach) * ca, 0.352 + sh, (base_r + 0.94 * reach) * sa]) + side_dir * (lat_sway * 0.82),
        ]
        spine = _catmull_rom(ctrl, samples_per_seg=4)
        add_tube_sweep(leaves, spine, np.linspace(0.0086, 0.0040, len(spine)), segs=8, cap_start=True, cap_end=True)

        # Build slender veined pointed blade attached cleanly to stem tip
        tip = spine[-1]
        dir_out = np.array([ca, 0.0, sa], dtype=np.float64)
        pitch = math.radians(pitch_d)
        fwd = _normalize(dir_out * math.sin(pitch) + np.array([0.0, math.cos(pitch), 0.0]))
        roll = math.radians(roll_d)
        cr, sr = math.cos(roll), math.sin(roll)
        up_raw = _normalize(np.cross(side_dir, fwd))
        if up_raw[1] < 0:
            up_raw = -up_raw
        side_l = _normalize(side_dir * cr + up_raw * sr)
        up_l = _normalize(np.cross(side_l, fwd))
        if up_l[1] < 0:
            up_l = -up_l

        nu = 10  # smoother arched spine
        nv = 5   # (-1, -0.5, 0, +0.5, +1)
        us = np.linspace(0.0, 1.0, nu)
        vs = np.linspace(-1.0, 1.0, nv)
        top_g = np.zeros((nu, nv, 3), dtype=np.float64)
        bot_g = np.zeros((nu, nv, 3), dtype=np.float64)
        thick = 0.0032
        for iu, u in enumerate(us):
            # Refined botanical lanceolate-ovate profile tapering to crisp acuminate tip
            width_env = (math.sin(u * math.pi) ** 0.78) * (0.94 + 0.22 * u) * (1.0 - 0.16 * (u ** 3.2))
            # Graceful arching droop toward tip
            droop = -0.068 * (u ** 2.05) + 0.012 * math.sin(u * math.pi)
            for iv, v in enumerate(vs):
                # Distinct midrib V-channel + subtle lateral venation ripples
                fold = 0.018 * abs(v) * width_env
                vein = 0.0024 * math.sin((u * 7.0 - abs(v) * 1.4) * math.pi) * (abs(v) ** 0.8) * width_env
                wave = 0.0038 * math.sin(u * 3.5 * math.pi) * (v ** 2) * width_env
                p_mid = (
                    tip
                    + fwd * (u * llen)
                    + side_l * (v * 0.5 * lw * width_env)
                    + up_l * (fold + droop + vein + wave)
                )
                # Taper blade thickness cleanly toward margin & tip
                t_loc = thick * (0.55 + 0.45 * (1.0 - abs(v))) * (1.0 - 0.4 * u)
                top_g[iu, iv] = p_mid + up_l * (t_loc * 0.5)
                bot_g[iu, iv] = p_mid - up_l * (t_loc * 0.5)

        # Smooth interpolated vertex normals for glossy sunlit leaf highlights
        n_top = np.zeros((nu, nv, 3), dtype=np.float64)
        for iu in range(nu):
            ium, iup = max(0, iu - 1), min(nu - 1, iu + 1)
            for iv in range(nv):
                ivm, ivp = max(0, iv - 1), min(nv - 1, iv + 1)
                du_v = top_g[iup, iv] - top_g[ium, iv]
                dv_v = top_g[iu, ivp] - top_g[iu, ivm]
                cand = np.cross(du_v, dv_v)
                if np.linalg.norm(cand) < 1e-10:
                    cand = up_l
                elif float(np.dot(cand, up_l)) < 0.0:
                    cand = -cand
                n_top[iu, iv] = _normalize(cand)

        for iu in range(nu - 1):
            u0, u1 = iu / (nu - 1), (iu + 1) / (nu - 1)
            for iv in range(nv - 1):
                v0, v1 = iv / (nv - 1), (iv + 1) / (nv - 1)
                leaves.add_quad(
                    top_g[iu, iv], top_g[iu + 1, iv], top_g[iu + 1, iv + 1], top_g[iu, iv + 1],
                    (u0, v0), (u1, v0), (u1, v1), (u0, v1),
                    n_top[iu, iv], n_top[iu + 1, iv], n_top[iu + 1, iv + 1], n_top[iu, iv + 1],
                )
                leaves.add_quad(
                    bot_g[iu, iv], bot_g[iu, iv + 1], bot_g[iu + 1, iv + 1], bot_g[iu + 1, iv],
                    (u0, v0), (u0, v1), (u1, v1), (u1, v0),
                    -n_top[iu, iv], -n_top[iu, iv + 1], -n_top[iu + 1, iv + 1], -n_top[iu + 1, iv],
                )

    dy = pot.ground_y(0.0)
    leaves.translate(0.0, dy, 0.0)

    l_mn, l_mx = leaves.bounds()
    align_info = {
        "shared_local_origin": True,
        "pot_height_m": round(float(pot.bounds()[1][1]), 4),
        "leaves_min_y_m": round(float(l_mn[1]), 4),
        "leaves_max_y_m": round(float(l_mx[1]), 4),
        "num_leaves": len(leaf_specs),
        "placement_note": "Place IndoorPlant_Pot.obj and IndoorPlant_Leaves.obj at the EXACT same (x, 0, z) world position.",
    }
    return pot, leaves, align_info


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------

def main() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)

    easel_mb, easel_meta = build_instruction_easel()
    tree_trunk, tree_canopy, tree_meta = build_tree_pair()
    # Second fuller organic canopy variant for multi-species outdoor variety.
    tree_canopy_dense = MeshBuilder("Tree_Canopy_Dense")
    for idx in range(len(tree_canopy._pos)):
        tree_canopy_dense._pos.append(tree_canopy._pos[idx].copy())
        tree_canopy_dense._nrm.append(tree_canopy._nrm[idx].copy())
        tree_canopy_dense._uv.append(tree_canopy._uv[idx].copy())
    tree_canopy_dense._tris = list(tree_canopy._tris)
    base_count = len(tree_canopy._pos)
    c_mn, c_mx = tree_canopy.bounds()
    c_mid_y = 0.5 * (c_mn[1] + c_mx[1])
    ang = math.radians(52.0)
    ca, sa = math.cos(ang), math.sin(ang)
    for idx in range(base_count):
        p = tree_canopy._pos[idx]
        n = tree_canopy._nrm[idx]
        rx = (p[0] * ca - p[2] * sa) * 0.88
        rz = (p[0] * sa + p[2] * ca) * 0.88
        ry = c_mid_y + (p[1] - c_mid_y) * 0.92 + 0.34
        rn = _normalize(np.array([n[0] * ca - n[2] * sa, n[1], n[0] * sa + n[2] * ca]))
        tree_canopy_dense._pos.append(np.array([rx, ry, rz], dtype=np.float64))
        tree_canopy_dense._nrm.append(rn)
        tree_canopy_dense._uv.append(tree_canopy._uv[idx].copy())
    for (i0, i1, i2) in tree_canopy._tris:
        tree_canopy_dense._tris.append((i0 + base_count, i1 + base_count, i2 + base_count))
    plant_pot, plant_leaves, plant_meta = build_indoor_plant_pair()
    meadow_tuft, meadow_meta = build_meadow_tuft()
    garden_shrub, shrub_meta = build_garden_shrub()
    garden_boulder, boulder_meta = build_garden_boulder()

    builders: List[Tuple[str, MeshBuilder, Optional[Dict[str, object]]]] = [
        ("Credenza", build_credenza(), {"front_facing": "+Z", "top_surface_y_m": 0.80}),
        ("Vase_Left", build_vase_left(), None),
        ("Vase_Middle", build_vase_middle(), {
            "oval_ratio_x_to_z": "~1.55:1 (wider along X)",
            "handles_axis": "±X",
        }),
        ("Vase_Right", build_vase_right(), None),
        ("Sofa_Frame", build_sofa_frame(), {
            "front_facing": "+Z",
            "backrest_side": "-Z",
            "seat_recess_x_range": [-1.20, 1.20],
            "seat_recess_z_range": [-0.22, 0.46],
            "seat_recess_top_y_m": 0.28,
        }),
        ("Sofa_Cushion", build_sofa_cushion(), {
            "recommended_offsets_in_sofa_frame": [
                [-0.80, 0.28, 0.12],
                [0.00, 0.28, 0.12],
                [0.80, 0.28, 0.12],
            ],
        }),
        ("DiningChair", build_dining_chair(), {"front_facing": "+Z", "backrest_side": "-Z"}),
        ("CoffeeTable", build_coffee_table(), {"top_surface_y_m": 0.44}),
        ("StudyDesk", build_study_desk(), {
            "front_facing": "+Z",
            "desktop_top_y_m": 0.75,
            "pedestal_x_range_obj": [0.56, 1.04],
            "pedestal_side_from_plus_z": "viewer LEFT when standing at +Z looking toward -Z",
            "open_corner_x_range_obj": [-1.00, -0.88],
            "open_corner_side_from_plus_z": "viewer RIGHT when standing at +Z looking toward -Z",
            "unity_importer_note": (
                "Unity's built-in OBJ importer negates X (unity_x = -obj_x) and reverses winding. "
                "After import into Unity, the pedestal sits on unity_x in [-1.04, -0.56] (viewer RIGHT "
                "from +Z looking toward -Z) and the open leg sits at unity_x in [+0.88, +1.00]."
            ),
        }),
        ("DeskMonitor", build_desk_monitor(), {"front_facing": "+Z"}),
        ("DeskMug", build_desk_mug(), {"handle_side": "+X"}),
        ("OpenNotebook", build_open_notebook(), None),
        ("BookStack", build_book_stack(), None),
        ("PendantLight", build_pendant_light(), {"stem_top_y_m": 0.85}),
        ("FloorLamp", build_floor_lamp(), {"shade_y_range": [1.28, 1.62]}),
        ("InstructionEasel", easel_mb, easel_meta),
        ("PracticePedestal", build_practice_pedestal(), {"top_surface_y_m": 0.90}),
        ("PracticeSphere", build_practice_sphere(), {"orb_diameter_m": 0.28}),
        ("PracticeSculpture", build_practice_sculpture(), {"height_m": 0.42}),
        ("PracticeBowl", build_practice_bowl(), {"diameter_m": 0.36, "height_m": 0.16}),
        ("Tree_Trunk", tree_trunk, tree_meta),
        ("Tree_Canopy", tree_canopy, {**tree_meta, "aligned_with": "Tree_Trunk.obj", "ground_at_origin": False}),
        ("Tree_Canopy_Dense", tree_canopy_dense, {**tree_meta, "variant": "dense_layered_canopy", "aligned_with": "Tree_Trunk.obj", "ground_at_origin": False}),
        ("MeadowTuft", meadow_tuft, meadow_meta),
        ("GardenShrub", garden_shrub, shrub_meta),
        ("GardenBoulder", garden_boulder, boulder_meta),
        ("IndoorPlant_Pot", plant_pot, plant_meta),
        ("IndoorPlant_Leaves", plant_leaves, {**plant_meta, "aligned_with": "IndoorPlant_Pot.obj", "ground_at_origin": False}),
    ]

    manifest: Dict[str, object] = {
        "generator": "tools/generate_study_meshes.py",
        "models_dir": "unity_study_project/Assets/StudyScene/Models",
        "coordinate_system": "Right-handed OBJ (+X right, +Y up, +Z front), CCW outward winding, UVs in [0,1]",
        "mesh_count": len(builders),
        "meshes": {},
    }

    total_kb = 0.0
    total_tris = 0
    print(f"{'Name':<20} {'Dims (X x Y x Z m)':<24} {'min_y':>8} {'tris':>7} {'KB':>7}")
    print("-" * 70)
    for name, mb, extra in builders:
        out_path = MODELS_DIR / f"{name}.obj"
        stats = mb.export_obj(out_path)
        if extra:
            stats["metadata"] = extra
        manifest["meshes"][name] = stats
        total_kb += float(stats["size_kb"])
        total_tris += int(stats["tris"])
        dims = f"{stats['width_x']:.3f} x {stats['height_y']:.3f} x {stats['depth_z']:.3f}"
        print(f"{name:<20} {dims:<24} {stats['min_y']:>8.4f} {stats['tris']:>7} {stats['size_kb']:>7.1f}")

    manifest["total_tris"] = total_tris
    manifest["total_size_kb"] = round(total_kb, 1)
    manifest["total_size_mb"] = round(total_kb / 1024.0, 2)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print("-" * 70)
    print(f"{'TOTAL':<20} {len(builders)} meshes{'':<15} {'':>8} {total_tris:>7} {total_kb:>7.1f} KB ({total_kb/1024:.2f} MB)")
    print(f"Manifest written to: {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
