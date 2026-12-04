"""Plantilla geométrica de la suela: talla, lado y mapas del volumen.

La suela de partida es siempre la misma (``assets/sole_template_eu39_right.npz``: pie
derecho, talla EU 39, la suela inyectada de referencia). De ella se obtiene:

1. **Talla y lado.** Escalado según el sistema París (1 punto = 2/3 cm de horma): la longitud
   crece en proporción a la talla y la anchura según la gradación de anchura indicada
   (mm por talla, por defecto la gradación industrial habitual de ≈ 1,6 mm/talla en la bola).
   La altura (espesor de la suela) no cambia. El pie izquierdo es la imagen especular.
2. **Envolvente.** Vóxeles del sólido, con las marcas del molde de inyección (puntos de
   expulsión, surcos de marcado) rellenadas para dejar plana la cara de apoyo del pie.
3. **Distancias.** Distancia con signo a la envolvente (refinada con la distancia exacta a los
   triángulos cerca de la superficie, para que la superficie final sea lisa) y distancias a
   las tres caras de la suela: inferior (piso de tracción), superior (apoyo del pie y anillo
   de pegado) y lateral.

Marco de la plantilla: X lateral (+) / medial (−) en el pie derecho, Y del talón a los dedos,
Z hacia arriba. Unidades: mm.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from .mesh import Mesh

TEMPLATE_FILE = Path(__file__).resolve().parent.parent / "assets" / "sole_template_eu39_right.npz"
PARIS_POINT_MM = 20.0 / 3.0          # 1 talla EU = 2/3 cm de longitud de horma
TEMPLATE_SIZE_EU = 39.0


# ============================================================================ talla
def last_length_mm(size_eu: float) -> float:
    """Longitud de horma (mm) de una talla EU (sistema París)."""
    return float(size_eu) * PARIS_POINT_MM


def size_from_foot_length(foot_length_mm: float, allowance_mm: float = 15.0) -> float:
    """Talla EU recomendada para un pie: horma = pie + holgura (ISO 9407 / práctica habitual)."""
    return (float(foot_length_mm) + allowance_mm) / PARIS_POINT_MM


def load_template() -> Mesh:
    d = np.load(TEMPLATE_FILE)
    return Mesh(d["vertices"].astype(np.float64), d["faces"].astype(np.int64))


def footbed_width(m: Mesh) -> float:
    """Anchura máxima de la suela en la zona de la bola (55–80 % de la longitud)."""
    v = m.vertices
    y0, y1 = v[:, 1].min(), v[:, 1].max()
    s = (v[:, 1] - y0) / (y1 - y0)
    sel = (s > 0.55) & (s < 0.80)
    return float(np.ptp(v[sel, 0]))


def sized_template(size_eu: float, side: str, width_grade_mm: float = 1.6, extra_width_mm: float = 0.0) -> tuple[Mesh, dict]:
    """Plantilla escalada a la talla y reflejada para el pie izquierdo."""
    m = load_template()
    fL = float(size_eu) / TEMPLATE_SIZE_EU
    W0 = footbed_width(m)
    fW = (W0 + width_grade_mm * (float(size_eu) - TEMPLATE_SIZE_EU) + extra_width_mm) / W0
    v = m.vertices.copy()
    xc = 0.5 * (v[:, 0].min() + v[:, 0].max())
    v[:, 0] = xc + (v[:, 0] - xc) * fW
    v[:, 1] *= fL
    f = m.faces.copy()
    if side in ("izquierdo", "left"):
        v[:, 0] = -v[:, 0]
        f = f[:, ::-1].copy()
    out = Mesh(v, f)
    info = {"size_eu": float(size_eu), "side": side, "length_scale": fL, "width_scale": fW,
            "last_length_mm": last_length_mm(size_eu), "sole_length_mm": float(np.ptp(v[:, 1])),
            "sole_width_mm": float(np.ptp(v[:, 0])), "ball_width_mm": W0 * fW,
            "height_mm": float(np.ptp(v[:, 2]))}
    return out, info


# ============================================================================ vóxeles
def _tri_columns(T, pitch, origin, nx, ny):
    """Itera, por desplazamientos, los pares (triángulo, columna xy) que lo atraviesan."""
    x0, y0 = origin[0], origin[1]
    A, B, C = T[:, 0], T[:, 1], T[:, 2]
    mn = np.minimum(np.minimum(A, B), C)
    mx = np.maximum(np.maximum(A, B), C)
    i0 = np.ceil((mn[:, 0] - x0) / pitch).astype(int)
    i1 = np.floor((mx[:, 0] - x0) / pitch).astype(int)
    j0 = np.ceil((mn[:, 1] - y0) / pitch).astype(int)
    j1 = np.floor((mx[:, 1] - y0) / pitch).astype(int)
    keep = (i1 >= i0) & (j1 >= j0)
    A, B, C, i0, i1, j0, j1 = A[keep], B[keep], C[keep], i0[keep], i1[keep], j0[keep], j1[keep]
    den = (B[:, 1] - C[:, 1]) * (A[:, 0] - C[:, 0]) + (C[:, 0] - B[:, 0]) * (A[:, 1] - C[:, 1])
    ok = np.abs(den) > 1e-12
    if not len(i0):
        return
    for di in range(int((i1 - i0).max()) + 1):
        for dj in range(int((j1 - j0).max()) + 1):
            ii = i0 + di
            jj = j0 + dj
            m = ok & (ii <= i1) & (jj <= j1)
            if not m.any():
                continue
            px = x0 + ii[m] * pitch
            py = y0 + jj[m] * pitch
            a, b, c, d = A[m], B[m], C[m], den[m]
            l1 = ((b[:, 1] - c[:, 1]) * (px - c[:, 0]) + (c[:, 0] - b[:, 0]) * (py - c[:, 1])) / d
            l2 = ((c[:, 1] - a[:, 1]) * (px - c[:, 0]) + (a[:, 0] - c[:, 0]) * (py - c[:, 1])) / d
            l3 = 1 - l1 - l2
            inn = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
            z = l1 * a[:, 2] + l2 * b[:, 2] + l3 * c[:, 2]
            sel = inn & (ii[m] >= 0) & (ii[m] < nx) & (jj[m] >= 0) & (jj[m] < ny)
            yield ii[m][sel], jj[m][sel], z[sel]


def voxelize(T: np.ndarray, pitch: float, origin: np.ndarray, shape) -> tuple[np.ndarray, np.ndarray]:
    """Relleno por paridad a lo largo de Z y altura exacta de la cara superior de cada columna."""
    nx, ny, nz = shape
    z0 = origin[2]
    H = np.zeros((nx, ny, nz + 1), np.int8)
    top = np.full((nx, ny), -np.inf)
    for ii, jj, z in _tri_columns(T, pitch, origin, nx, ny):
        k = np.clip(np.ceil((z - z0) / pitch).astype(int), 0, nz)
        np.add.at(H, (ii, jj, k), 1)
        np.maximum.at(top, (ii, jj), z)
    inside = (np.cumsum(H, axis=2, dtype=np.int16)[:, :, :nz] % 2) == 1
    return inside, top


def _closest_on_tri(p, a, b, c):
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = p - b
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = p - c
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    res = np.empty_like(p)
    done = np.zeros(len(p), bool)

    def put(m, val):
        m = m & ~done
        res[m] = val[m] if np.ndim(val) == 2 else val
        done[m] = True
    put((d1 <= 0) & (d2 <= 0), a)
    put((d3 >= 0) & (d4 <= d3), b)
    v = d1 / np.where(d1 - d3 == 0, 1, d1 - d3)
    put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v[:, None] * ab)
    put((d6 >= 0) & (d5 <= d6), c)
    w = d2 / np.where(d2 - d6 == 0, 1, d2 - d6)
    put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w[:, None] * ac)
    q = (d4 - d3) + (d5 - d6)
    w2 = (d4 - d3) / np.where(q == 0, 1, q)
    put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w2[:, None] * (c - b))
    den = 1 / np.where(va + vb + vc == 0, 1, va + vb + vc)
    put(np.ones(len(p), bool), a + ab * (vb * den)[:, None] + ac * (vc * den)[:, None])
    return res


def refine_sdf(sd: np.ndarray, inside: np.ndarray, X, Y, Z, T: np.ndarray, band: float = 1.5, k: int = 8) -> None:
    """Sustituye, cerca de la superficie, la distancia de vóxel por la distancia exacta a los triángulos."""
    tree = cKDTree(T.mean(1))
    ii, jj, kk = np.nonzero(np.abs(sd) < band)
    for s in range(0, len(ii), 400000):
        a = slice(s, s + 400000)
        p = np.stack([X[ii[a]], Y[jj[a]], Z[kk[a]]], 1)
        _, nb = tree.query(p, k=k)
        best = np.full(len(p), np.inf)
        for q in range(k):
            tri = T[nb[:, q]]
            cp = _closest_on_tri(p, tri[:, 0], tri[:, 1], tri[:, 2])
            best = np.minimum(best, np.linalg.norm(p - cp, axis=1))
        sd[ii[a], jj[a], kk[a]] = np.where(inside[ii[a], jj[a], kk[a]], -best, best).astype(np.float32)


def _disk(r: int) -> np.ndarray:
    g = np.mgrid[-r:r + 1, -r:r + 1]
    return (g[0] ** 2 + g[1] ** 2) <= r * r


def _extrap(f: np.ndarray, mask: np.ndarray) -> np.ndarray:
    idx = ndimage.distance_transform_edt(~mask, return_distances=False, return_indices=True)
    return f[tuple(idx)]


@dataclass
class SoleVolume:
    """Envolvente de la suela sobre la rejilla y mapas derivados (todo en mm)."""

    P: float
    X: np.ndarray
    Y: np.ndarray
    Z: np.ndarray
    sd: np.ndarray              # (nx,ny,nz) distancia con signo a la envolvente (< 0 dentro)
    d_bot: np.ndarray           # distancia a la cara inferior (piso de tracción)
    d_top: np.ndarray           # distancia a la cara superior (apoyo del pie, anillo de pegado)
    d_side: np.ndarray          # distancia a la cara lateral
    rmax: np.ndarray            # radio inscrito máximo local (espesor de pared / 2)
    fp: np.ndarray              # (nx,ny) huella de la suela
    interior: np.ndarray        # (nx,ny) zona plana de apoyo del pie
    edge: np.ndarray            # (nx,ny) distancia al contorno de la suela en planta
    zfb: np.ndarray             # (nx,ny) superficie de apoyo del pie (marcas rellenas)
    zroof: np.ndarray           # (nx,ny) techo de las ranuras de tracción
    info: dict = field(default_factory=dict)

    @property
    def shape(self):
        return self.sd.shape


def build_volume(mesh: Mesh, P: float = 0.4, log=print) -> SoleVolume:
    t0 = time.time()
    T = mesh.triangles
    mn = np.floor(T.reshape(-1, 3).min(0)) - 3 + np.array([0.0371, 0.0583, 0.0213])
    mx = T.reshape(-1, 3).max(0) + 3
    shape = tuple(int(v) for v in np.ceil((mx - mn) / P))
    nx, ny, nz = shape
    V, ztop_ex = voxelize(T, P, mn, shape)
    X = mn[0] + np.arange(nx) * P
    Y = mn[1] + np.arange(ny) * P
    Z = mn[2] + np.arange(nz) * P
    fp = V.any(2)
    ztop = np.where(fp & np.isfinite(ztop_ex), ztop_ex, np.where(fp, Z[nz - 1 - np.argmax(V[:, :, ::-1], axis=2)], Z[0]))
    zbot = np.where(fp, Z[np.argmax(V, axis=2)], Z[0])
    log(f"  vóxeles {nx}×{ny}×{nz} ({nx * ny * nz / 1e6:.1f} M) en {time.time() - t0:.0f} s")

    # ---- cara de apoyo: marcas del molde rellenadas (cierre en escala de grises + ajuste robusto)
    ztop_e = _extrap(ztop, ndimage.binary_erosion(fp, iterations=2))
    ztc = ndimage.grey_closing(ztop_e, footprint=_disk(int(4.5 / P)))
    ztc = np.where(fp, np.maximum(ztop, ndimage.gaussian_filter(ztc, 0.6 / P)), ztop)
    gx, gy = np.gradient(ndimage.gaussian_filter(ztc, 0.5 / P), P)
    flat = (np.hypot(gx, gy) < 0.35) & fp
    lab, _ = ndimage.label(flat)
    c = lab[nx // 2, ny // 2]
    if c == 0:
        sizes = np.bincount(lab.ravel())
        sizes[0] = 0
        c = int(np.argmax(sizes))
    interior = ndimage.binary_closing(lab == c, structure=_disk(int(3.0 / P)))
    interior = ndimage.binary_fill_holes(interior)
    interior = ndimage.binary_erosion(interior, iterations=max(1, int(1.0 / P))) & fp
    ok = interior.copy()
    zs = ztop
    for _ in range(3):
        w = ndimage.gaussian_filter(ok.astype(float), 3.0 / P)
        zs = ndimage.gaussian_filter(np.where(ok, ztop, 0), 3.0 / P) / np.maximum(w, 1e-6)
        ok = interior & (np.abs(ztop - zs) < 0.12)
    edge_i = ndimage.distance_transform_edt(interior) * P
    feat = ndimage.binary_dilation(interior & ~ok & ((edge_i > 3.0) | (((zs - ztop) > 0.3) & (edge_i > 1.0))),
                                   structure=_disk(max(1, int(1.5 / P)))) & interior
    wf = np.clip(ndimage.gaussian_filter(feat.astype(float), 0.6 / P) * 1.6, 0, 1) * interior * np.clip((edge_i - 0.75) / 2.0, 0, 1)
    wf = np.where(wf < 0.02, 0, wf)
    zfill = ztop + wf * np.clip(zs - ztop, 0.0, 12.0)
    dist_out = ndimage.distance_transform_edt(~interior) * P
    band = fp & ~interior & (dist_out < 9.0)
    zcl = ndimage.gaussian_filter(ndimage.grey_closing(ztop_e, footprint=_disk(int(4.5 / P))), 0.5 / P)
    w2 = np.clip((9.0 - dist_out) / 2.5, 0, 1) * band
    zfill = np.where(band, ztop + w2 * np.clip(zcl - ztop, 0, 3.0), zfill)
    fill = (interior | band) & (zfill > ztop)
    cut = interior & (zfill < ztop)
    ZZ = Z[None, None, :]
    E = (V | ((ZZ > ztop[:, :, None]) & (ZZ <= zfill[:, :, None]) & fill[:, :, None])) & \
        ~((ZZ > zfill[:, :, None]) & cut[:, :, None])
    del V
    log(f"  marcas del molde rellenadas: {fill.sum() * P * P / 100:.1f} cm², hasta {float((zfill - ztop)[fp].max()):.2f} mm")

    # ---- distancia con signo (vóxel + exacta cerca de la superficie)
    sd = (ndimage.distance_transform_edt(~E).astype(np.float32) - ndimage.distance_transform_edt(E).astype(np.float32)) * P
    sd += np.where(E, 0.5 * P, -0.5 * P).astype(np.float32)
    refine_sdf(sd, E, X, Y, Z, T, band=max(1.5, 3 * P))
    # en la cara de apoyo rellenada: distancia analítica al plano local (sin escalones de vóxel)
    gzx, gzy = np.gradient(zfill, P)
    cosT = 1 / np.sqrt(1 + gzx ** 2 + gzy ** 2)
    fi, fj = np.nonzero((wf > 0) | (band & (w2 > 0)))
    for a in range(0, len(fi), 20000):
        i, j = fi[a:a + 20000], fj[a:a + 20000]
        col = sd[i, j, :]
        zc = zfill[i, j][:, None]
        zo = ztop[i, j][:, None]
        m = (Z[None, :] > np.minimum(zo, zc) - 2.5) & (Z[None, :] < np.maximum(zo, zc) + 3.0)
        sd[i, j, :] = np.where(m, ((Z[None, :] - zc) * cosT[i, j][:, None]).astype(np.float32), col)
    log(f"  distancia con signo lista ({time.time() - t0:.0f} s)")

    # ---- superficie de apoyo extendida y techo de las ranuras
    zfb = _extrap(np.where(interior, zfill, 0), interior)
    zfb = ndimage.gaussian_filter(zfb, 1.5 / P)
    zfb = ndimage.gaussian_filter(np.where(interior, zfill, zfb), 0.75 / P)
    core = ndimage.binary_erosion(fp, iterations=max(1, int(7 / P)))
    zroof = ndimage.grey_closing(_extrap(zbot, core if core.any() else fp), footprint=_disk(int(3.5 / P)))
    zroof = ndimage.gaussian_filter(zroof, 1.5 / P)

    # ---- clasificación del contorno: inferior / superior / lateral
    sg = ndimage.gaussian_filter(sd, 2.0)
    bnd = E & (sd > -max(0.3, 0.75 * P))
    bi, bj, bk = np.nonzero(bnd)

    def at(o):
        return sg[np.clip(bi + o[0], 0, nx - 1), np.clip(bj + o[1], 0, ny - 1), np.clip(bk + o[2], 0, nz - 1)]
    n = np.stack([at((1, 0, 0)) - at((-1, 0, 0)), at((0, 1, 0)) - at((0, -1, 0)), at((0, 0, 1)) - at((0, 0, -1))], 1)
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    del sg
    dist_i, (ii, jj) = ndimage.distance_transform_edt(~interior, return_indices=True)
    # borde exterior: columnas desde las que la cara superior baja monótonamente hasta el canto
    ztc_s = ndimage.gaussian_filter(zfill, 0.75 / P)
    ux = (ii - np.arange(nx)[:, None]).astype(float)
    uy = (jj - np.arange(ny)[None, :]).astype(float)
    un = np.hypot(ux, uy) + 1e-9
    I0, J0 = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    ni = np.clip(np.round(I0 - ux / un * 2).astype(int), 0, nx - 1)
    nj = np.clip(np.round(J0 - uy / un * 2).astype(int), 0, ny - 1)
    outer = (~fp | (fp & ~ndimage.binary_erosion(fp, iterations=1))) & (dist_i > 0)
    for _ in range(int(60 / P)):
        new = outer | (fp & (dist_i > 0) & outer[ni, nj] & (ztc_s >= ztc_s[ni, nj] - 0.05))
        if (new == outer).all():
            break
        outer = new
    inner_col = fp & ~outer
    zb = Z[bk]
    top = (((zb >= zfill[bi, bj] - 0.8) & inner_col[bi, bj]) | ((dist_i[bi, bj] == 0) & (n[:, 2] > 0))) & \
          (zb > zfb[bi, bj] - 2.0)
    bot = (n[:, 2] < -0.45) & (zb < zroof[bi, bj] + 5.0)
    side = ~top & ~bot

    def band_edt(sel):
        out = np.empty((nx, ny, nz), np.float32)
        M = np.ones((nx, ny, nz), bool)
        M[bi[sel], bj[sel], bk[sel]] = False
        step, ov = max(40, int(50 / P)), int(10 / P)
        for j0 in range(0, ny, step):
            a, b = max(0, j0 - ov), min(ny, j0 + step + ov)
            dd = ndimage.distance_transform_edt(M[:, a:b, :]) * P
            out[:, j0:min(ny, j0 + step), :] = dd[:, j0 - a:j0 - a + min(step, ny - j0), :]
        return out
    d_top, d_bot, d_side = band_edt(top), band_edt(bot), band_edt(side)
    rmax = ndimage.maximum_filter(np.maximum(-sd, 0).astype(np.float32), size=int(7 / P) | 1)
    edge = ndimage.distance_transform_edt(fp) * P
    info = {"voxel_mm": P, "grid": [nx, ny, nz], "volume_cm3": float(E.sum() * P ** 3 / 1000),
            "footbed_area_cm2": float(interior.sum() * P * P / 100), "seconds": round(time.time() - t0, 1)}
    log(f"  caras clasificadas y distancias listas ({time.time() - t0:.0f} s)")
    return SoleVolume(P, X, Y, Z, sd, d_bot, d_top, d_side, rmax, fp, interior, edge, zfb, zroof, info)
