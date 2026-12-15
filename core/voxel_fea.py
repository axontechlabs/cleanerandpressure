"""Elementos finitos sobre vóxeles para sólidos grandes (suela completa, también con lattice).

* Elementos hexaédricos de 8 nodos (los mismos que la calibración de ``sole_lattice``), uno por
  vóxel sólido, elasticidad lineal isótropa con un módulo por elemento.
* Matriz de rigidez **sin ensamblar** en la malla fina: la matriz elemental es la misma para todos
  los vóxeles (solo cambia el módulo), así que el producto K·u se hace elemento a elemento. Así
  caben suelas lattice de millones de grados de libertad en la memoria de un portátil.
* **Gradiente conjugado con precondicionador multimalla geométrico** (V-ciclo). Cada nivel grueso
  agrupa 2×2×2 elementos del anterior; su matriz es la proyección de Galerkin exacta
  (Pᵀ·K·P, con P la interpolación trilineal), calculada elemento a elemento, de modo que el nivel
  grueso «sabe» dónde hay barras y dónde hay hueco. El nivel más grueso se resuelve con LU.
  Es el método habitual en optimización topológica a gran escala (Amir, Aage y Lazarov, 2014).
* **Muelles nodales** (diagonal añadida): sirven para el contacto con el suelo (penalización) y
  para el tejido blando del pie (cimentación de Winkler). En los niveles gruesos se suman
  condensados (Pᵀ·s), que basta para el precondicionador.

Unidades: mm, N, MPa (N/mm²).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from scipy import ndimage
from scipy.linalg import LinAlgError, cho_factor, cho_solve, lu_factor, lu_solve

# orden de los nodos del hexaedro (igual que ``sole_lattice._hex8``)
OFF = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], np.int64)


def hex8_stiffness(nu: float) -> np.ndarray:
    """Matriz de rigidez (24×24) de un cubo de lado 1 con E = 1 (integración 2×2×2)."""
    from .sole_lattice import _hex8
    return _hex8(float(nu))


def _child_prolongators() -> np.ndarray:
    """P_s (8, 24, 24): de los 8 nodos de un elemento grueso a los del hijo s (s = ox + 2·oy + 4·oz)."""
    Ps = np.zeros((8, 24, 24))
    for s in range(8):
        o = np.array([s & 1, (s >> 1) & 1, (s >> 2) & 1])
        for b in range(8):
            xi = (o + OFF[b]) / 2.0
            for a in range(8):
                w = np.prod(np.where(OFF[a] == 1, xi, 1.0 - xi))
                for c in range(3):
                    Ps[s, 3 * b + c, 3 * a + c] = w
    return Ps


_PS = _child_prolongators()


@dataclass
class Level:
    shape: tuple                    # elementos (nx, ny, nz) de la rejilla de este nivel
    eijk: np.ndarray                # (Ne, 3) coordenadas de los elementos activos
    nijk: np.ndarray                # (Nn, 3) coordenadas de los nodos activos
    edof: np.ndarray                # (Ne, 24) grados de libertad de cada elemento
    KE: np.ndarray | None = None    # (24,24) matriz elemental común (solo el nivel fino)
    Ee: np.ndarray | None = None    # (Ne,) módulo de cada elemento (solo el nivel fino)
    KE2: np.ndarray | None = None   # segundo material (otro coeficiente de Poisson), opcional
    Ee2: np.ndarray | None = None
    Kel: np.ndarray | None = None   # (Ne,24,24) matrices elementales (niveles gruesos)
    base_diag: np.ndarray | None = None
    P: sp.csr_matrix | None = None  # interpolación de ESTE nivel al anterior (más fino): (Nn_fino, Nn)
    extra: np.ndarray | None = None  # muelles nodales (diagonal añadida)
    diag: np.ndarray | None = None
    info: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.KE is not None:
            self.KE32 = self.KE.astype(np.float32)
            self.Ee32 = self.Ee.astype(np.float32)
        if self.KE2 is not None:
            self.KE2_32 = self.KE2.astype(np.float32)
            self.Ee2_32 = self.Ee2.astype(np.float32)

    @property
    def ndof(self) -> int:
        return 3 * len(self.nijk)

    def matvec(self, u: np.ndarray) -> np.ndarray:
        if self.KE is not None:
            ue = u.astype(np.float32)[self.edof]
            fe = ue @ self.KE32
            fe *= self.Ee32[:, None]
            if self.KE2 is not None:
                fe += (ue @ self.KE2_32) * self.Ee2_32[:, None]
        else:
            ue = u[self.edof].astype(np.float32)
            fe = np.matmul(self.Kel, ue[:, :, None])[:, :, 0]
        y = np.bincount(self.edof.ravel(), weights=fe.ravel().astype(np.float64), minlength=self.ndof)
        if self.extra is not None:
            y += self.extra * u
        return y


def _node_ids(eijk: np.ndarray, shape) -> tuple[np.ndarray, np.ndarray]:
    nx, ny, nz = shape
    c = eijk[:, None, :] + OFF[None, :, :]
    lin = (c[..., 0] * (ny + 1) + c[..., 1]) * (nz + 1) + c[..., 2]
    uniq, inv = np.unique(lin.ravel(), return_inverse=True)
    inv = inv.reshape(-1, 8)
    nijk = np.stack([uniq // ((ny + 1) * (nz + 1)), (uniq // (nz + 1)) % (ny + 1), uniq % (nz + 1)], 1)
    edof = (3 * inv[:, :, None] + np.arange(3)).reshape(-1, 24)
    return nijk, edof.astype(np.int64 if 3 * len(uniq) > 2 ** 31 - 1 else np.int32)


def _diag_from_elements(lv: Level) -> np.ndarray:
    if lv.KE is not None:
        d = np.outer(lv.Ee, np.diag(lv.KE))
        if lv.KE2 is not None:
            d += np.outer(lv.Ee2, np.diag(lv.KE2))
    else:
        d = np.diagonal(lv.Kel, axis1=1, axis2=2).astype(np.float64)
    return np.bincount(lv.edof.ravel(), weights=d.ravel(), minlength=lv.ndof)


def _coarsen(fine: Level) -> Level:
    """Nivel grueso por agrupación 2×2×2 con la proyección de Galerkin exacta, elemento a elemento."""
    nx, ny, nz = fine.shape
    cshape = ((nx + 1) // 2, (ny + 1) // 2, (nz + 1) // 2)
    cijk_all = fine.eijk // 2
    s = (fine.eijk[:, 0] & 1) + 2 * (fine.eijk[:, 1] & 1) + 4 * (fine.eijk[:, 2] & 1)
    lin = (cijk_all[:, 0] * cshape[1] + cijk_all[:, 1]) * cshape[2] + cijk_all[:, 2]
    uniq, inv = np.unique(lin, return_inverse=True)
    ce = np.stack([uniq // (cshape[1] * cshape[2]), (uniq // cshape[2]) % cshape[1], uniq % cshape[2]], 1)
    child = np.full((len(uniq), 8), -1, np.int64)
    child[inv, s] = np.arange(len(fine.eijk))
    nijk, edof = _node_ids(ce, cshape)
    Kc = np.zeros((len(ce), 24, 24), np.float32)
    if fine.KE is not None:
        Q = np.einsum("sai,ab,sbj->sij", _PS, fine.KE, _PS)          # P_sᵀ·KE·P_s
        Ech = np.where(child >= 0, fine.Ee[np.maximum(child, 0)], 0.0)
        for a in range(0, len(ce), 200000):
            b = slice(a, a + 200000)
            Kc[b] = np.einsum("es,sij->eij", Ech[b], Q).astype(np.float32)
        if fine.KE2 is not None:
            Q2 = np.einsum("sai,ab,sbj->sij", _PS, fine.KE2, _PS)
            Ech2 = np.where(child >= 0, fine.Ee2[np.maximum(child, 0)], 0.0)
            for a in range(0, len(ce), 200000):
                b = slice(a, a + 200000)
                Kc[b] += np.einsum("es,sij->eij", Ech2[b], Q2).astype(np.float32)
    else:
        PsT = _PS.transpose(0, 2, 1).astype(np.float32)
        Ps = _PS.astype(np.float32)
        for si in range(8):
            have = np.flatnonzero(child[:, si] >= 0)
            if not len(have):
                continue
            Kch = fine.Kel[child[have, si]]
            Kc[have] += np.matmul(np.matmul(PsT[si], Kch), Ps[si])
    # interpolación nodo a nodo (trilineal) del nivel grueso al fino
    cn = nijk
    clin = (cn[:, 0] * (cshape[1] + 1) + cn[:, 1]) * (cshape[2] + 1) + cn[:, 2]
    order = np.argsort(clin)
    clin_s = clin[order]
    fn = fine.nijk
    rows, cols, vals = [], [], []
    for corner in range(8):
        pick = OFF[corner]
        par = np.where(pick == 1, (fn + 1) // 2, fn // 2)
        w = np.prod(np.where(fn % 2 == 1, 0.5, np.where(pick == 1, 0.0, 1.0)), axis=1)
        m = w > 0
        q = (par[m, 0] * (cshape[1] + 1) + par[m, 1]) * (cshape[2] + 1) + par[m, 2]
        pos = np.searchsorted(clin_s, q)
        pos = np.minimum(pos, len(clin_s) - 1)
        ok = clin_s[pos] == q
        if not ok.all():
            raise RuntimeError("multimalla: falta un nodo grueso (rejilla incoherente)")
        rows.append(np.flatnonzero(m))
        cols.append(order[pos])
        vals.append(w[m])
    P = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(len(fn), len(cn)))
    lv = Level(cshape, ce, nijk, edof, Kel=Kc, P=P)
    lv.base_diag = _diag_from_elements(lv)
    return lv


def _assemble(lv: Level) -> sp.csc_matrix:
    r = np.repeat(lv.edof, 24, axis=1).ravel()
    c = np.tile(lv.edof, (1, 24)).ravel()
    K = sp.coo_matrix((lv.Kel.reshape(len(lv.edof), -1).ravel().astype(np.float64), (r, c)),
                      shape=(lv.ndof, lv.ndof)).tocsc()
    return K


class VoxelFEA:
    """Problema elástico sobre los vóxeles activos de una rejilla (pitch ``h``, origen del nodo 0).

    ``E`` (MPa) es un campo por vóxel: 0 = hueco. Solo se conserva la mayor pieza conectada por
    caras (las uniones por arista o vértice no transmiten carga y crearían mecanismos)."""

    def __init__(self, E: np.ndarray, h: float, origin, nu: float = 0.45, coarse_dofs: int = 4000, smooth_degree: int = 3,
                 log=print, E2: np.ndarray | None = None, nu2: float = 0.1):
        """``E2`` (opcional): segundo material en los mismos vóxeles, con coeficiente de Poisson ``nu2``
        (p. ej. el lattice homogeneizado, que apenas se expande lateralmente)."""
        self.smooth_degree = int(smooth_degree)
        t0 = time.time()
        self.h = float(h)
        self.origin = np.asarray(origin, float)
        self.nu = float(nu)
        solid = (E > 0) if E2 is None else ((E > 0) | (E2 > 0))
        lab, n = ndimage.label(solid)
        if n == 0:
            raise ValueError("La pieza no tiene material.")
        sz = np.bincount(lab.ravel())
        sz[0] = 0
        keep = lab == int(np.argmax(sz))
        self.dropped_voxels = int(solid.sum() - keep.sum())
        del lab
        eijk = np.argwhere(keep).astype(np.int64)
        nijk, edof = _node_ids(eijk, E.shape)
        fine = Level(E.shape, eijk, nijk, edof, KE=hex8_stiffness(nu) * self.h, Ee=E[keep].astype(np.float64),
                     KE2=None if E2 is None else hex8_stiffness(nu2) * self.h,
                     Ee2=None if E2 is None else E2[keep].astype(np.float64))
        fine.base_diag = _diag_from_elements(fine)
        self.levels = [fine]
        while self.levels[-1].ndof > coarse_dofs and max(self.levels[-1].shape) > 2 and len(self.levels) < 10:
            self.levels.append(_coarsen(self.levels[-1]))
        self.coarse_K = _assemble(self.levels[-1]) if len(self.levels) > 1 else None
        if self.coarse_K is None:
            # problema pequeño: también se ensambla el nivel fino para la LU
            lv = fine
            r = np.repeat(lv.edof, 24, axis=1).ravel()
            c = np.tile(lv.edof, (1, 24)).ravel()
            vals = (np.repeat(lv.Ee, 576) * np.tile(lv.KE.ravel(), len(lv.Ee)))
            if lv.KE2 is not None:
                vals = vals + np.repeat(lv.Ee2, 576) * np.tile(lv.KE2.ravel(), len(lv.Ee2))
            self.coarse_K = sp.coo_matrix((vals, (r, c)), shape=(lv.ndof,) * 2).tocsc()
        self.set_springs(np.zeros(fine.ndof))
        self._estimate_omega()
        self.setup_seconds = time.time() - t0
        log(f"  FEA: {len(eijk):,} elementos, {fine.ndof:,} GDL, {len(self.levels)} niveles de malla "
            f"(el más grueso {self.levels[-1].ndof:,} GDL) · {self.setup_seconds:.1f} s")

    # ------------------------------------------------------------------ geometría
    @property
    def fine(self) -> Level:
        return self.levels[0]

    @property
    def node_xyz(self) -> np.ndarray:
        return self.origin + self.fine.nijk * self.h

    @property
    def n_elements(self) -> int:
        return len(self.fine.eijk)

    # ------------------------------------------------------------------ muelles y precondicionador
    def set_springs(self, s: np.ndarray) -> None:
        """Muelles nodales (N/mm) por grado de libertad: suelo y tejido blando."""
        s = np.asarray(s, float)
        self.fine.extra = s
        cur = s
        for i, lv in enumerate(self.levels):
            if i > 0:
                cur = (lv.P.T @ cur.reshape(-1, 3)).ravel()       # condensado: Pᵀ·s
                lv.extra = cur
            lv.diag = lv.base_diag + lv.extra
            lv.diag[lv.diag <= 0] = 1.0
        last = self.levels[-1]
        A = self.coarse_K + sp.diags(last.extra)
        A = A + sp.diags(np.where(last.base_diag + last.extra <= 0, 1.0, 0.0))
        self._coarse_A = A
        self._chol = None

    def _estimate_omega(self, iters: int = 12) -> None:
        """Amortiguamiento de Jacobi de cada nivel: ω = 4/(3·λmax(D⁻¹K)), λmax por el método de la potencia."""
        rng = np.random.default_rng(1)
        for lv in self.levels[:-1]:
            d = np.where(lv.base_diag > 0, lv.base_diag, 1.0)
            x = rng.random(lv.ndof) - 0.5
            lam = 1.0
            for _ in range(iters):
                y = lv.matvec(x) / d
                lam = float(np.linalg.norm(y) / max(np.linalg.norm(x), 1e-300))
                x = y / max(np.linalg.norm(y), 1e-300)
            lv.info["lambda_max"] = lam
            lv.info["omega"] = 4.0 / (3.0 * 1.1 * lam)

    def _factor(self) -> None:
        A = self._coarse_A.toarray()
        A += np.eye(len(A)) * 1e-10 * float(np.abs(np.diag(A)).max())
        try:
            self._chol = ("chol", cho_factor(A, lower=True, check_finite=False))
        except LinAlgError:
            self._chol = ("lu", lu_factor(A, check_finite=False))

    def _smooth(self, lv: Level, x: np.ndarray, b: np.ndarray, n: int) -> np.ndarray:
        """Suavizado polinómico de Chebyshev sobre D⁻¹K en [0,1·λ, 1,1·λ] (grado ``n``)."""
        lam = lv.info.get("lambda_max", 2.0)
        hi, lo = 1.1 * lam, 0.1 * lam
        theta, delta = 0.5 * (hi + lo), 0.5 * (hi - lo)
        sigma = theta / delta
        rho = 1.0 / sigma
        dinv = 1.0 / lv.diag
        r = dinv * (b - lv.matvec(x))
        d = r / theta
        for k in range(n):
            x = x + d
            if k == n - 1:
                break
            r = r - dinv * lv.matvec(d)
            rho_new = 1.0 / (2.0 * sigma - rho)
            d = rho_new * rho * d + (2.0 * rho_new / delta) * r
            rho = rho_new
        return x

    def _vcycle(self, li: int, b: np.ndarray) -> np.ndarray:
        if li == len(self.levels) - 1:
            if self._chol is None:
                self._factor()
            kind, fac = self._chol
            return cho_solve(fac, b, check_finite=False) if kind == "chol" else lu_solve(fac, b, check_finite=False)
        lv = self.levels[li]
        nxt = self.levels[li + 1]
        x = self._smooth(lv, np.zeros_like(b), b, self.smooth_degree)
        r = b - lv.matvec(x)
        rc = (nxt.P.T @ r.reshape(-1, 3)).ravel()
        xc = self._vcycle(li + 1, rc)
        x = x + (nxt.P @ xc.reshape(-1, 3)).ravel()
        return self._smooth(lv, x, b, self.smooth_degree)

    def solve(self, f: np.ndarray, x0: np.ndarray | None = None, rtol: float = 1e-6, maxiter: int = 400,
              log=None) -> tuple[np.ndarray, dict]:
        """K·u = f (con los muelles). PCG con V-ciclo multimalla."""
        t0 = time.time()
        A = self.fine.matvec
        x = np.zeros_like(f) if x0 is None else x0.copy()
        r = f - A(x)
        nb = float(np.linalg.norm(f)) or 1.0
        z = self._vcycle(0, r)
        p = z.copy()
        rz = float(r @ z)
        it = 0
        res = float(np.linalg.norm(r)) / nb
        while res > rtol and it < maxiter:
            Ap = A(p)
            alpha = rz / float(p @ Ap)
            x += alpha * p
            r -= alpha * Ap
            res = float(np.linalg.norm(r)) / nb
            it += 1
            if res <= rtol:
                break
            if log and it % 10 == 0:
                log(f"      it {it}: residuo {res:.2e} ({time.time() - t0:.0f} s)")
            z = self._vcycle(0, r)
            rz_new = float(r @ z)
            p = z + (rz_new / rz) * p
            rz = rz_new
        info = {"iterations": it, "rel_residual": res, "seconds": round(time.time() - t0, 2), "converged": res <= rtol}
        if log:
            log(f"    PCG multimalla: {it} iteraciones, residuo {res:.1e}, {info['seconds']} s")
        return x, info

    # ------------------------------------------------------------------ resultados
    def element_strain(self, u: np.ndarray) -> np.ndarray:
        """Deformación (6 componentes de Voigt) en el centro de cada elemento."""
        ue = u[self.fine.edof].reshape(-1, 8, 3)
        s = np.where(OFF == 1, 1.0, -1.0) * 0.25 / self.h        # dN/dx en el centro
        dN = np.stack([s[:, 0], s[:, 1], s[:, 2]], 1)              # (8,3)
        G = np.einsum("eai,aj->eij", ue, dN)                       # du_i/dx_j
        return np.stack([G[:, 0, 0], G[:, 1, 1], G[:, 2, 2], G[:, 0, 1] + G[:, 1, 0],
                         G[:, 1, 2] + G[:, 2, 1], G[:, 0, 2] + G[:, 2, 0]], 1)

    @staticmethod
    def equivalent_strain(eps: np.ndarray) -> np.ndarray:
        """Deformación equivalente de von Mises (adimensional)."""
        ex, ey, ez, gxy, gyz, gxz = eps.T
        return np.sqrt(2.0 / 9.0 * ((ex - ey) ** 2 + (ey - ez) ** 2 + (ez - ex) ** 2)
                       + 1.0 / 3.0 * (gxy ** 2 + gyz ** 2 + gxz ** 2))
