"""Marcos de coordenadas compartidos por los STL, el CSV y los PNG del modo bilateral.

Todo en milímetros. Hay tres marcos:

* ``scan``   – el del archivo STL original (orientación arbitraria del escáner), ya en mm.
* ``foot``   – marco de cada pie en bipedestación: origen en el centro del talón sobre el suelo,
               +Y del talón a los dedos, +Z hacia arriba (altura sobre el suelo) y +X hacia la
               derecha de la persona. Coincide con ``x_local_mm`` / ``y_local_mm`` del CSV.
* ``stance`` – suelo común de los dos pies: origen en el punto medio entre los centros de talón,
               mismos ejes. Coincide con ``x_mm`` / ``y_mm`` del CSV y con los PNG.

Las matrices son homogéneas 4×4 y transforman puntos columna: ``p_dest = M @ [x, y, z, 1]``.
"""
from __future__ import annotations

import numpy as np

from .mesh import Mesh

FRAMES = ("foot", "stance", "scan")


def apply(M: np.ndarray, mesh: Mesh) -> Mesh:
    """Aplica una transformación rígida 4×4 a una malla (las caras no cambian: sin reflexión)."""
    return Mesh(mesh.vertices @ M[:3, :3].T + M[:3, 3], mesh.faces.copy())


def scan_to_canonical(frame, unit_scale: float = 1.0) -> np.ndarray:
    """Archivo (en sus unidades × ``unit_scale`` = mm) → marco canónico del pipeline."""
    R = np.asarray(frame.rotation, float)
    o = np.asarray(frame.origin, float)
    M = np.eye(4)
    M[:3, :3] = R * float(unit_scale)
    M[:3, 3] = -R @ o
    return M


def foot_transforms(pipe, foot, placement) -> dict:
    """Matrices entre los marcos de un pie (scan en mm, archivo bruto, pie y postura)."""
    c2f = np.asarray(foot.canonical_to_local, float)
    scan_mm_to_foot = c2f @ scan_to_canonical(pipe.frame, 1.0)
    raw_to_foot = c2f @ scan_to_canonical(pipe.frame, pipe.unit_scale)
    out = {"scan_mm_to_foot": scan_mm_to_foot, "raw_file_to_foot": raw_to_foot}
    if placement is not None:
        f2s = placement.matrix()
        out.update({"foot_to_stance": f2s, "scan_mm_to_stance": f2s @ scan_mm_to_foot,
                    "raw_file_to_stance": f2s @ raw_to_foot})
    return out


def is_rigid(M: np.ndarray, tol: float = 1e-6) -> bool:
    R = M[:3, :3]
    return bool(np.allclose(R @ R.T, np.eye(3), atol=tol) and abs(np.linalg.det(R) - 1.0) < tol)


FRAMES_README = """# Coordinate frames (AxonTech bilateral export)

All geometry and pressure files in this package share the same units and axes, so they overlay
directly with no rescaling: **millimetres**, right-handed, **top view with toes pointing +Y**.

| Frame | Origin | Axes | Files that use it |
|---|---|---|---|
| foot (one per foot) | centre of the heel, on the ground | +X to the person's right, +Y heel to toes, +Z up (height above ground) | `foot_<side>_clean_foot_frame.stl`, CSV columns `x_local_mm`, `y_local_mm` (+ `unloaded_height_mm` as Z) |
| stance (both feet) | midpoint between the two heel centres, on the ground | same as foot frame | `feet_clean_stance_frame.stl`, `loaded_foot_*.stl`, CSV columns `x_mm`, `y_mm`, all PNG maps |
| scan | original scanner file | arbitrary (as captured) | `foot_<side>_clean_scan_frame.stl` (only for traceability) |

* The ground is the plane Z = 0. The plantar (skin) surface is the underside of each clean solid;
  its height above the ground at each CSV cell is `unloaded_height_mm`.
* A left and a right foot are never mirrored: each keeps its own anatomy.
* The pressure grid is 1 mm × 1 mm (`resolution_mm` in `coordinate_frames.json`).

## Matrices

`coordinate_frames.json` gives, per foot, 4×4 homogeneous rigid transforms (column vectors,
`p_dest = M · [x, y, z, 1]ᵀ`, rotation determinant +1, no scaling except where stated):

* `scan_mm_to_foot`, `scan_mm_to_stance`: from a clean STL in the scanner frame (mm).
* `raw_file_to_foot`, `raw_file_to_stance`: from the raw scan file in its own units; these include
  the unit scale (`unit_scale_to_mm`, e.g. 1000 when the raw file is in metres).
* `foot_to_stance`: places the foot on the common ground (heel separation and toe-out angle).

## PNG maps

Each PNG stores its pixel ↔ millimetre mapping in the text chunk `axontech:frame` (JSON):
`x_mm = x0_mm + px * mm_per_px`, `y_mm = y0_mm - py * mm_per_px` (pixel origin at the top-left).
The visible scale bar is 50 mm long.
"""
