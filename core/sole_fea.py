"""Simulación FEA de la compresión de una suela bajo el pie (lattice frente a suela maciza).

Flujo
-----
1. **Modelo.** Se sube cualquier STL de suela (o se usa la suela generada en la sesión). Se detecta
   la **cara de apoyo**: entre las caras planas del casco convexo, la que tiene más superficie real
   de la malla pegada a ella (los tacos del piso de tracción). La suela se gira para dejar esa
   cara sobre el suelo (z = 0), con el eje largo en Y (talón → dedos, el extremo más ancho es el
   antepié). Así una suela con balancín (puntera levantada) apoya en el talón y en el antepié,
   como en el suelo real.
2. **Suela normal de referencia.** La suela inyectada de la herramienta, **maciza**, a la misma
   longitud que la suela subida y en su material (EVA inyectada, caucho/TPR o PU, por dureza Shore A).
3. **Pie y carga.** El pie de la sesión (limpieza + mapa de presión), el CSV de presiones o el pie
   genérico se coloca sobre la cara de apoyo de cada suela (mismo criterio que la suela paramétrica).
   El pie se modela como en la simulación bilateral: **tejido blando no lineal por regiones**
   (p = E0/β·(exp(β·δ/t) − 1)) entre el hueso, que baja como un sólido rígido, y la suela. La
   indentación de cada punto sobre el suelo rígido sale del propio mapa de presión; sobre la suela
   el hueso baja lo necesario para que la fuerza total sea la del caso de carga. Así el resultado
   da el **hundimiento** de la suela y también cómo **reparte la presión** sobre la planta.
4. **Casos de carga.**
   * Bipedestación estática: peso × reparto sobre este pie, con el mapa de presión.
   * Marcha, apoyo de talón: pico de fuerza vertical (≈ 1,2 × peso) con la carga en el retropié.
   * Marcha, despegue: el mismo pico con la carga en el antepié y los dedos.
5. **Dos niveles de detalle.**
   * *Rápida* (segundos): vóxeles de ~1,2 mm. Las capas macizas (piso, cubierta, paredes) entran
     con su fracción de volumen y el lattice como material equivalente con la ley de
     Gibson–Ashby calibrada por FEA de cada celda (``sole_lattice``).
   * *Detallada* (minutos): la geometría real de las barras, un hexaedro por vóxel de 0,4–0,6 mm.
     Parte de la solución rápida.
6. **Contacto con el suelo** con conjunto activo: solo apoyan los nodos que tocan el suelo, sin
   deslizar; los que se despegan se liberan y los que llegan al suelo se añaden.

Elasticidad lineal (pequeñas deformaciones): por encima de ~20–25 % de compresión el hundimiento
real es menor (el material y las celdas se rigidizan al cerrarse), así que ahí el resultado es una
cota superior; se avisa en el informe.
"""
from __future__ import annotations

import io
import time
from dataclasses import asdict, dataclass, field

import numpy as np
from scipy import ndimage
from scipy.spatial import ConvexHull

from . import sole_lattice as SL
from .mesh import Mesh
from .voxel_fea import VoxelFEA

REF_MATERIALS = {
    "eva": {"name": "EVA inyectada", "shore_a": 55.0, "nu": 0.30},
    "caucho": {"name": "Caucho / TPR", "shore_a": 65.0, "nu": 0.45},
    "pu": {"name": "Poliuretano (PU)", "shore_a": 60.0, "nu": 0.40},
}
CASES = {"bipedestacion": "Bipedestación estática", "talon": "Marcha · apoyo de talón",
         "despegue": "Marcha · despegue"}
CASE_EN = {"bipedestacion": "standing", "talon": "heel_strike", "despegue": "push_off"}
ZONES = {"talon": ("talon_medial", "talon_lateral"), "mediopie": ("mediopie",),
         "antepie": ("met1", "met23", "met45"), "dedos": ("hallux", "dedos")}
ZONE_NAMES = {"talon": "Talón", "mediopie": "Mediopié", "antepie": "Cabezas metatarsianas", "dedos": "Dedos"}
ZONE_EN = {"talon": "heel", "mediopie": "midfoot", "antepie": "forefoot", "dedos": "toes"}
SOLES = ("lattice", "normal")
NU_LATTICE = 0.1          # coeficiente de Poisson del lattice homogeneizado
SOLE_NAMES = {"lattice": "Suela lattice", "normal": "Suela normal (maciza)"}
G = 9.81


class FEAError(ValueError):
    pass


@dataclass
class FEAParams:
    mass_kg: float = 70.0
    share_pct: float = 50.0          # % del peso sobre este pie en bipedestación
    gait_bw: float = 1.2             # pico de fuerza vertical en la marcha (× peso)
    cases: str = "bipedestacion,talon,despegue"
    detail: str = "rapida"           # rapida | detallada
    detail_case: str = "bipedestacion"
    voxel_quick_mm: float = 1.2
    voxel_detail_mm: float = 0.5
    # suela lattice (material de impresión)
    shore_a: float = 65.0            # Resione F39: 60–75 A
    nu: float = 0.45
    cell: str = "auto"               # ley de Gibson–Ashby del lattice subido: auto | diamond | bccz | gyroid | bcc
    cell_xy_mm: float = 9.0
    cell_z_mm: float = 7.5
    # suela normal de referencia
    ref_material: str = "eva"
    ref_shore_a: float = 0.0         # 0 = la del material elegido
    ref_nu: float = 0.0
    # pie
    size_eu: float = 0.0             # 0 = según la longitud de la suela
    heel_gap_mm: float = 4.0
    tissue_scale: float = 1.0        # factor sobre la rigidez del tejido plantar
    # geometría
    flip: bool = False               # usar la cara opuesta como cara de apoyo
    max_iter: int = 12
    load_mode: str = "presion"       # presion (mapa impuesto) | tejido (pie con tejido blando: reparto)

    @classmethod
    def from_dict(cls, d: dict | None) -> "FEAParams":
        d = d or {}
        out = {}
        for k, v in d.items():
            if k in cls.__dataclass_fields__ and v is not None and v != "":
                t = type(getattr(cls, k))
                out[k] = (str(v).lower() in ("1", "true", "si", "sí", "on")) if t is bool else t(v)
        return cls(**out)

    @property
    def case_list(self) -> list[str]:
        c = [x.strip() for x in str(self.cases).split(",") if x.strip() in CASES]
        return c or ["bipedestacion"]

    def ref(self) -> dict:
        m = dict(REF_MATERIALS.get(self.ref_material, REF_MATERIALS["eva"]))
        if self.ref_shore_a > 0:
            m["shore_a"] = self.ref_shore_a
        if self.ref_nu > 0:
            m["nu"] = self.ref_nu
        m["E_MPa"] = SL.shore_a_to_modulus(m["shore_a"])
        return m


# ============================================================================ cara de apoyo
def _rot_to(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotación que lleva el vector unitario a sobre b."""
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(a @ b)
    if np.linalg.norm(v) < 1e-12:
        if c > 0:
            return np.eye(3)
        p = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        v = np.cross(a, p)
        v /= np.linalg.norm(v)
        return 2 * np.outer(v, v) - np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))


def align_sole(mesh: Mesh, flip: bool = False) -> tuple[Mesh, dict]:
    """Coloca la suela con la cara de apoyo en z = 0, el eje largo en Y (talón → dedos) y X = Y × Z.

    Devuelve la malla alineada y el informe (normal elegida, candidatas, unidades)."""
    V = mesh.vertices
    if len(V) < 4:
        raise FEAError("La malla está vacía.")
    notes = []
    L0 = float(np.ptp(V, axis=0).max())
    scale = 1.0
    if L0 < 0.6:
        scale = 1000.0
        notes.append("Las medidas parecían estar en metros: se han pasado a milímetros.")
    elif L0 < 60:
        scale = 10.0
        notes.append("Las medidas parecían estar en centímetros: se han pasado a milímetros.")
    V = V * scale
    U = np.unique(np.round(V, 3), axis=0)
    if len(U) > 400000:
        U = U[np.random.default_rng(0).choice(len(U), 400000, replace=False)]
    hull = ConvexHull(U)
    nrm = hull.equations[:, :3]
    tri = U[hull.simplices]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    # agrupar facetas casi coplanarias (≤ 3°)
    order = np.argsort(-area)
    used = np.zeros(len(area), bool)
    groups = []
    for i in order:
        if used[i]:
            continue
        m = (~used) & (nrm @ nrm[i] > np.cos(np.radians(3.0)))
        used |= m
        groups.append((float(area[m].sum()), nrm[m].T @ area[m] / max(area[m].sum(), 1e-12)))
        if len(groups) >= 8:
            break
    # puntuación: superficie de la malla pegada al plano y mirando hacia fuera
    T = mesh.triangles * scale
    cen = T.mean(1)
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    fa = 0.5 * np.linalg.norm(fn, axis=1)
    fn = fn / np.maximum(2 * fa, 1e-12)[:, None]
    cands = []
    for ga, n in groups:
        n = n / np.linalg.norm(n)
        h = cen @ n
        top = h.max()
        sc = float(fa[(h > top - 0.6) & (fn @ n > 0.7)].sum())
        cands.append({"normal": n, "hull_area": ga, "contact_area_mm2": sc})
    cands.sort(key=lambda c: -c["contact_area_mm2"])
    pick = cands[0]
    if flip:
        opp = [c for c in cands[1:] if float(c["normal"] @ pick["normal"]) < -0.5]
        pick = opp[0] if opp else {"normal": -pick["normal"], "hull_area": 0.0, "contact_area_mm2": 0.0}
    R = _rot_to(pick["normal"], np.array([0.0, 0.0, -1.0]))
    W = V @ R.T
    # eje largo en planta (componentes principales) -> Y
    xy = W[:, :2] - W[:, :2].mean(0)
    sub = xy[:: max(1, len(xy) // 200000)]
    ev, vec = np.linalg.eigh(np.cov(sub.T))
    ax = vec[:, np.argmax(ev)]
    ang = np.arctan2(ax[0], ax[1])            # gira para que ax quede sobre +Y
    c, s = np.cos(ang), np.sin(ang)
    Rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    W = W @ Rz.T
    # el extremo más ancho es el antepié: +Y
    y = W[:, 1]
    y0, y1 = y.min(), y.max()
    t = (y - y0) / max(y1 - y0, 1e-9)
    wb = np.ptp(W[(t > 0.05) & (t < 0.25), 0]) if ((t > 0.05) & (t < 0.25)).any() else 0
    wf = np.ptp(W[(t > 0.60) & (t < 0.80), 0]) if ((t > 0.60) & (t < 0.80)).any() else 0
    Rf = np.eye(3)
    if wb > wf:
        Rf = np.diag([-1.0, -1.0, 1.0])       # giro de 180° alrededor de Z
        W = W @ Rf.T
    Rt = Rf @ Rz @ R
    zmin = W[:, 2].min()
    tr = np.array([-0.5 * (W[:, 0].min() + W[:, 0].max()), -W[:, 1].min(), -zmin])
    W = W + tr
    out = Mesh(W, mesh.faces.copy())
    ext = np.ptp(W, axis=0)
    info = {"rotation": Rt.tolist(), "translation": tr.tolist(), "unit_scale": scale,
            "support_normal_original": pick["normal"].tolist(),
            "support_contact_area_cm2": pick["contact_area_mm2"] / 100.0,
            "candidates": [{"normal": c["normal"].round(3).tolist(), "contact_area_cm2": round(c["contact_area_mm2"] / 100, 1)}
                           for c in cands[:4]],
            "length_mm": float(ext[1]), "width_mm": float(ext[0]), "height_mm": float(ext[2]),
            "flipped": bool(flip), "notes": notes}
    if ext[1] < 150 or ext[1] > 380:
        notes.append(f"La suela mide {ext[1]:.0f} mm de largo: compruebe las unidades del STL.")
    return out, info


# ============================================================================ vóxeles
def occupancy(mesh: Mesh, h: float, pad: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Vóxeles dentro de la malla (centros en ``origin + (i+½)·h``). Devuelve (máscara, origen de nodos)."""
    from .sole_template import voxelize
    T = mesh.triangles
    lo = T.reshape(-1, 3).min(0) - pad
    hi = T.reshape(-1, 3).max(0) + pad
    lo[2] = min(lo[2], -0.5 * h)                       # el suelo (z = 0) queda en una cara de vóxel
    lo[2] = -h * np.ceil(-lo[2] / h)
    shape = tuple(int(v) for v in np.ceil((hi - lo) / h))
    jit = np.array([1.3e-3, 1.7e-3, 0.0])             # evita columnas que pasan justo por una arista
    inside, _ = voxelize(T, h, lo + 0.5 * h + jit, shape)
    return inside, lo


@dataclass
class SoleModel:
    key: str
    name: str
    mesh: Mesh                      # alineada
    align: dict
    E_MPa: float
    nu: float
    solid: bool                     # True: maciza (suela normal)
    cell_maps: dict | None = None   # mapas de celdas de la suela generada (si se conocen)
    layer: dict | None = None       # z inferior y superior de la capa lattice por columna


def _ga_law(prm: FEAParams, ga: dict) -> tuple[float, float]:
    if prm.cell in ga:
        return ga[prm.cell]
    # ley media de las cuatro celdas calibradas (ajuste log-log en ρ̄ 0,15–0,45)
    r = np.linspace(0.15, 0.45, 12)
    e = np.mean([np.log(ga[c][0] * r ** ga[c][1]) for c in SL.CELL_TYPES], axis=0)
    n, lnC = np.polyfit(np.log(r), e, 1)
    return float(np.exp(lnC)), float(n)


def quick_modulus(model: SoleModel, prm: FEAParams, log=print) -> tuple[np.ndarray, np.ndarray, float, dict]:
    """Módulo por vóxel de la malla rápida (material equivalente).

    Maciza: E·fracción de volumen. Lattice: las capas macizas de cada columna (la que empieza en
    la cara superior y la que empieza en la inferior, hasta 4 y 6 mm) y las columnas sin huecos
    entran con su fracción de volumen; el resto de la envolvente es lattice, con su densidad
    relativa medida en una ventana del tamaño de la celda y la ley de Gibson–Ashby."""
    hq = prm.voxel_quick_mm
    r = 3
    hf = hq / r
    S, lo = occupancy(model.mesh, hf)
    nx, ny, nz = (np.array(S.shape) + r - 1) // r
    S = np.pad(S, [(0, nx * r - S.shape[0]), (0, ny * r - S.shape[1]), (0, nz * r - S.shape[2])])

    def block(a):
        return a.reshape(nx, r, ny, r, nz, r).mean((1, 3, 5))
    info = {"fine_voxel_mm": hf}
    if model.solid:
        E = model.E_MPa * block(S.astype(np.float32))
        info["mode"] = "solid (volume fraction)"
        return E, None, lo, hq, info
    # envolvente por columnas y capas macizas de los extremos
    any_ = S.any(2)
    kb = np.argmax(S, 2)
    kt = S.shape[2] - 1 - np.argmax(S[:, :, ::-1], 2)
    K = np.arange(S.shape[2])[None, None, :]
    env = any_[:, :, None] & (K >= kb[:, :, None]) & (K <= kt[:, :, None])
    void = env & ~S
    # primera celda vacía desde arriba y desde abajo en cada columna
    has_void = void.any(2)
    first_void_top = np.where(has_void, S.shape[2] - 1 - np.argmax(void[:, :, ::-1], 2), -1)
    first_void_bot = np.where(has_void, np.argmax(void, 2), S.shape[2])
    cap_t, cap_b = int(round(4.0 / hf)), int(round(6.0 / hf))
    top_run = (K > first_void_top[:, :, None]) & (K >= kt[:, :, None] - cap_t)
    bot_run = (K < first_void_bot[:, :, None]) & (K <= kb[:, :, None] + cap_b)
    bulk = S & (top_run | bot_run | ~has_void[:, :, None])
    latz = env & ~bulk
    del top_run, bot_run, void
    # densidad relativa del lattice en ventanas del tamaño de la celda
    w = (max(1, int(round(prm.cell_xy_mm / hf))),) * 2 + (max(1, int(round(prm.cell_z_mm / hf))),)
    num = ndimage.uniform_filter((S & latz).astype(np.float32), w, mode="constant")
    den = ndimage.uniform_filter(latz.astype(np.float32), w, mode="constant")
    rho = np.where(latz, num / np.maximum(den, 1e-6), 0.0).astype(np.float32)
    del num, den
    ga = SL.load_calibration()
    Es = model.E_MPa
    if model.cell_maps is not None:
        # suela generada: celda de cada zona según el mapa de diseño (en el marco de la plantilla)
        cm = model.cell_maps
        Rt = np.array(model.align["rotation"])
        tr = np.array(model.align["translation"])
        ii, jj = np.meshgrid(np.arange(S.shape[0]), np.arange(S.shape[1]), indexing="ij")
        xa = lo[0] + (ii + 0.5) * hf
        ya = lo[1] + (jj + 0.5) * hf
        P0 = np.stack([xa - tr[0], ya - tr[1], np.full_like(xa, -tr[2] + 10.0)], -1) @ Rt   # vuelta al marco original
        gi = np.clip(np.round((P0[..., 0] - cm["X"][0]) / (cm["X"][1] - cm["X"][0])).astype(int), 0, len(cm["X"]) - 1)
        gj = np.clip(np.round((P0[..., 1] - cm["Y"][0]) / (cm["Y"][1] - cm["Y"][0])).astype(int), 0, len(cm["Y"]) - 1)
        Elat = np.zeros(S.shape, np.float32)
        for c in SL.CELL_TYPES:
            wc = cm["cells"][c][gi, gj].astype(np.float32)[:, :, None]
            Elat += wc * (ga[c][0] * np.power(np.maximum(rho, 1e-4), ga[c][1])).astype(np.float32)
        info["law"] = "zone cells from the generated sole's design map"
    else:
        C, n = _ga_law(prm, ga)
        Elat = (C * np.power(np.maximum(rho, 1e-4), n)).astype(np.float32)
        info["law"] = f"{prm.cell}: E*/Es = {C:.3f}·ρ̄^{n:.2f}"
    # El lattice homogeneizado apenas se expande lateralmente: coeficiente de Poisson NU_LATTICE, y módulo
    # tal que su módulo en compresión confinada sea el de la calibración (hecha con caras laterales de
    # simetría, es decir, confinada).
    nl = NU_LATTICE
    conf = (1 + nl) * (1 - 2 * nl) / (1 - nl)
    E = Es * block(bulk.astype(np.float32))
    E2 = Es * conf * block(np.where(latz, Elat, 0.0).astype(np.float32))
    del Elat
    envc = block(env.astype(np.float32)) > 0.5
    E2 = np.where(envc & (E + E2 < 1e-3 * Es), 1e-3 * Es, E2)
    # altura de la capa lattice en cada columna (para medir su deformación)
    hasl = latz.any(2)
    kl = np.argmax(latz, 2)
    kh = latz.shape[2] - 1 - np.argmax(latz[:, :, ::-1], 2)
    model.layer = {"X0": lo[0] + 0.5 * hf, "Y0": lo[1] + 0.5 * hf, "P": hf,
                   "lo": np.where(hasl, lo[2] + kl * hf, np.nan).astype(np.float32),
                   "hi": np.where(hasl, lo[2] + (kh + 1) * hf, np.nan).astype(np.float32)}
    lat_rho = rho[latz & S]
    info.update({"mode": "lattice homogenised (Gibson–Ashby)", "bulk_volume_cm3": float(bulk.sum() * hf ** 3 / 1000),
                 "lattice_volume_cm3": float((latz & S).sum() * hf ** 3 / 1000),
                 "lattice_envelope_cm3": float(latz.sum() * hf ** 3 / 1000),
                 "lattice_rho_mean": float(lat_rho.mean()) if lat_rho.size else 0.0})
    log(f"    {model.name}: macizo {info['bulk_volume_cm3']:.0f} cm³, lattice {info['lattice_volume_cm3']:.0f} cm³ "
        f"(ρ̄ media {info['lattice_rho_mean']:.2f})")
    return E, E2, lo, hq, info


def detail_modulus(model: SoleModel, h: float) -> tuple[np.ndarray, np.ndarray, float, dict]:
    S, lo = occupancy(model.mesh, h)
    return np.where(S, model.E_MPa, 0.0).astype(np.float32), None, lo, h, {"mode": "voxel geometry", "voxel_mm": h}


# ============================================================================ pie sobre la suela
@dataclass
class FootRaster:
    X: np.ndarray
    Y: np.ndarray
    p0: np.ndarray          # presión estática sobre suelo rígido (kPa), forma de la huella
    region: np.ndarray      # índice en REGION_KEYS (−1 fuera del pie)
    height: np.ndarray      # altura de la planta sin carga (mm)
    inside: np.ndarray      # dentro del contorno del pie
    s: np.ndarray           # posición antero-posterior (0 talón, 1 dedos)
    registration: dict


def foot_on_sole(model: SoleModel, foot, prm: FEAParams) -> FootRaster:
    """Coloca el pie sobre la cara de apoyo de la suela (``sole.register_foot``) y lo pasa a una
    rejilla de 1 mm en el marco de la suela."""
    from .sole import RIM_MM, REGION_KEYS, SoleParams, register_foot
    P = 1.0
    S, lo = occupancy(model.mesh, P)
    fp = S.any(2)
    X = lo[0] + (np.arange(fp.shape[0]) + 0.5) * P
    Y = lo[1] + (np.arange(fp.shape[1]) + 0.5) * P

    class _V:
        pass
    v = _V()
    v.P, v.X, v.Y, v.fp = P, X, Y, fp
    v.edge = ndimage.distance_transform_edt(fp) * P
    reg = register_foot(v, foot, SoleParams(heel_gap_mm=prm.heel_gap_mm))
    fx = foot.xy[:, 0] + reg["tx"]
    fy = foot.xy[:, 1] + reg["ty"]
    nx, ny = fp.shape
    gi = np.round((fx - X[0]) / P).astype(int)
    gj = np.round((fy - Y[0]) / P).astype(int)
    ok = (gi >= 0) & (gi < nx) & (gj >= 0) & (gj < ny)
    acc = np.zeros((nx, ny))
    hac = np.zeros((nx, ny))
    cnt = np.zeros((nx, ny))
    np.add.at(acc, (gi[ok], gj[ok]), foot.pressure[ok])
    np.add.at(hac, (gi[ok], gj[ok]), foot.height[ok])
    np.add.at(cnt, (gi[ok], gj[ok]), 1.0)
    rad = max(1, int(np.ceil(0.75 * foot.cell_mm / P)))
    inside = ndimage.binary_closing(ndimage.binary_dilation(cnt > 0, iterations=rad), iterations=2)
    sig = max(foot.cell_mm, 1.0) / P * 0.6
    den = ndimage.gaussian_filter(cnt, sig)
    p0 = np.where(inside, ndimage.gaussian_filter(acc, sig) / np.maximum(den, 1e-9), 0.0)
    hh = np.where(inside, ndimage.gaussian_filter(hac, sig) / np.maximum(den, 1e-9), 0.0)
    lab = np.full((nx, ny), -1)
    m = np.zeros((nx, ny), int) - 1
    m[gi[ok], gj[ok]] = foot.region[ok]
    known = m >= 0
    if known.any():
        _, (ki, kj) = ndimage.distance_transform_edt(~known, return_indices=True)
        lab = np.where(inside, m[ki, kj], -1)
    yy = np.broadcast_to(Y[None, :], (nx, ny))
    ys = yy[inside]
    s = np.clip((yy - ys.min()) / max(np.ptp(ys), 1.0), 0, 1) if inside.any() else np.zeros((nx, ny))
    reg = dict(reg)
    reg["rim_mm"] = RIM_MM
    reg["regions"] = list(REGION_KEYS)
    return FootRaster(X, Y, p0, lab, hh, inside, s, reg)


def case_pressure(fr: FootRaster, case: str) -> np.ndarray:
    """Forma de la presión sobre suelo rígido para cada caso (se escala luego a la fuerza del caso).

    Apoyo de talón: el mapa estático ponderado hacia el retropié; despegue: hacia el antepié y los
    dedos. Aproximan los dos picos de la fuerza vertical de la marcha."""
    p = fr.p0.copy()
    s = fr.s
    if case == "talon":
        g = np.interp(s, [0.0, 0.30, 0.55, 1.0], [1.0, 1.0, 0.12, 0.05])
    elif case == "despegue":
        g = np.interp(s, [0.0, 0.42, 0.62, 1.0], [0.03, 0.06, 1.0, 1.0])
    else:
        g = np.ones_like(s)
    return p * g


def tissue_maps(fr: FootRaster, scale: float = 1.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Espesor (mm), E0 (kPa) y β del tejido plantar en cada punto (valores de la simulación bilateral)."""
    from .bilateral import DEFAULT_TISSUE
    from .sole import REGION_KEYS
    t = np.full(fr.p0.shape, 12.0)
    e0 = np.full(fr.p0.shape, 32.0)
    be = np.full(fr.p0.shape, 6.0)
    for i, k in enumerate(REGION_KEYS):
        m = fr.region == i
        if k in DEFAULT_TISSUE:
            t[m] = DEFAULT_TISSUE[k]["thickness"]
            e0[m] = DEFAULT_TISSUE[k]["e0"] * scale
            be[m] = DEFAULT_TISSUE[k]["beta"]
    sm = lambda a: ndimage.gaussian_filter(a, 2.0)  # noqa: E731
    return sm(t), sm(e0), sm(be)


EPS_C = 0.7


def tissue_p(d, t, e0, b):
    """Presión (kPa) del tejido con indentación d (mm); lineal más allá de ε = 0,7."""
    e = np.maximum(d, 0.0) / t
    ec = np.minimum(e, EPS_C)
    p = e0 / b * np.expm1(b * ec)
    return p + e0 * np.exp(b * EPS_C) * np.maximum(e - EPS_C, 0.0)


def tissue_k(d, t, e0, b):
    """Rigidez tangente (kPa/mm)."""
    e = np.clip(np.maximum(d, 0.0) / t, 0.0, EPS_C)
    return e0 * np.exp(b * e) / t


def tissue_d(p, t, e0, b):
    """Indentación (mm) que da la presión p (inversa de ``tissue_p``)."""
    p = np.maximum(p, 0.0)
    pc = e0 / b * np.expm1(b * EPS_C)
    e = np.where(p <= pc, np.log1p(b * p / e0) / b, EPS_C + (p - pc) / (e0 * np.exp(b * EPS_C)))
    return e * t


# ============================================================================ superficies del modelo
def _columns(fea: VoxelFEA):
    """Nodo superior e inferior de cada columna (i, j) de la malla."""
    nijk = fea.fine.nijk
    key = nijk[:, 0] * (fea.fine.shape[1] + 2) + nijk[:, 1]
    o = np.lexsort((-nijk[:, 2], key))
    _, f = np.unique(key[o], return_index=True)
    top = o[f]
    o = np.lexsort((nijk[:, 2], key))
    _, f = np.unique(key[o], return_index=True)
    bot = o[f]
    return top, bot


def _sample2d(arr, X0, P, x, y, order=1, cval=0.0):
    return ndimage.map_coordinates(arr, [(x - X0[0]) / P, (y - X0[1]) / P], order=order, mode="constant", cval=cval)


@dataclass
class Setup:
    fea: VoxelFEA
    top: np.ndarray
    A: np.ndarray            # área de cada nodo superior (mm²)
    off: np.ndarray          # profundidad bajo la cara de apoyo (mm): ventanas de drenaje, huecos
    thick: np.ndarray        # espesor de la suela en la columna (mm)
    floor: np.ndarray        # candidatos a tocar el suelo (nodo inferior de cada columna)
    gap: np.ndarray          # altura sobre el suelo (mm)
    info: dict


def make_setup(E: np.ndarray, E2, lo: np.ndarray, h: float, nu: float, log=print) -> Setup:
    fea = VoxelFEA(E, h, lo, nu=nu, log=log, E2=E2, nu2=NU_LATTICE)
    xyz = fea.node_xyz
    top, bot = _columns(fea)
    nij = fea.fine.nijk
    nx, ny = fea.fine.shape[0] + 1, fea.fine.shape[1] + 1
    zt = np.full((nx, ny), np.nan)
    zt[nij[top, 0], nij[top, 1]] = xyz[top, 2]
    have = np.isfinite(zt)
    ztf = np.where(have, zt, np.nanmin(zt))
    r = max(1, int(round(5.0 / h)))
    g = np.mgrid[-r:r + 1, -r:r + 1]
    zref = ndimage.grey_closing(ztf, footprint=(g[0] ** 2 + g[1] ** 2) <= r * r)
    zref = np.maximum(ndimage.gaussian_filter(zref, 1.0 / h), ztf)
    off = (zref - ztf)[nij[top, 0], nij[top, 1]]
    edge = ndimage.binary_erosion(have, iterations=1)
    A = np.where(edge[nij[top, 0], nij[top, 1]], h * h, 0.5 * h * h)
    thick = xyz[top, 2] - xyz[bot, 2]
    zg = float(xyz[:, 2].min())
    gap = xyz[bot, 2] - zg
    return Setup(fea, top, A, off, thick, bot, gap, {"elements": fea.n_elements, "dofs": fea.fine.ndof,
                                                    "voxel_mm": h, "levels": len(fea.levels),
                                                    "dropped_voxels": fea.dropped_voxels, "ground_z": zg})


# ============================================================================ caso de carga
def solve_case(st: Setup, fr: FootRaster, case: str, force_N: float, prm: FEAParams, Es: float,
               init: dict | None = None, log=print, rtol: float = 1e-4) -> dict:
    """Pie (tejido no lineal + hueso rígido) sobre la suela, suela sobre el suelo (contacto unilateral)."""
    fea = st.fea
    xyz = fea.node_xyz
    xt, yt = xyz[st.top, 0], xyz[st.top, 1]
    t_m, e0_m, b_m = tissue_maps(fr, prm.tissue_scale)
    pshape = case_pressure(fr, case)
    X0 = (fr.X[0], fr.Y[0])
    tn = _sample2d(t_m, X0, 1.0, xt, yt, cval=12.0)
    en = _sample2d(e0_m, X0, 1.0, xt, yt, cval=32.0)
    bn = _sample2d(b_m, X0, 1.0, xt, yt, cval=6.0)
    pin = _sample2d(pshape, X0, 1.0, xt, yt)
    inside = _sample2d(fr.inside.astype(float), X0, 1.0, xt, yt, order=1) > 0.5
    hn = _sample2d(fr.height, X0, 1.0, xt, yt)
    spring = inside & (st.off < 3.0)
    # presión sobre suelo rígido escalada a la fuerza del caso (la huella sobre la rejilla del modelo)
    tot = float((pin * st.A)[spring].sum()) * 1e-3
    if tot <= 0:
        raise FEAError("El pie no queda sobre la suela: revise la orientación o la talla.")
    p_rigid = np.where(spring, pin * force_N / tot, 0.0)
    # indentación sobre suelo rígido: de la presión donde hay contacto; en el arco, la altura de la planta
    cont = p_rigid > 2.0
    d0 = np.zeros(len(st.top))
    d0[cont] = tissue_d(p_rigid[cont], tn[cont], en[cont], bn[cont])
    if cont.any():
        from scipy.spatial import cKDTree
        D = d0 + hn                                    # cuánto ha bajado el hueso en cada punto
        idx = cKDTree(np.c_[xt[cont], yt[cont]]).query(np.c_[xt[~cont], yt[~cont]])[1]
        d0[~cont] = np.minimum(D[cont][idx] - hn[~cont], -0.3)
    d0 = d0 - st.off                                   # huecos de la cara de apoyo: el tejido entra menos
    d0[~spring] = -1e3
    n = fea.fine.ndof
    k_floor = 100.0 * Es * fea.h
    if init is not None:
        c = float(init["c"])
        floor_on = init["floor_on"].copy()
        dstar = init["d_top"] if init.get("d_top") is not None else d0.copy()
        u = init.get("u")
    else:
        c = 0.0
        floor_on = st.gap < 1.5 + 0.5 * fea.h       # de partida, generoso: los que no apoyan se liberan
        dstar = d0.copy()
        u = None
    if prm.load_mode != "tejido":
        return _solve_pressure(st, p_rigid, spring, force_N, floor_on, u, k_floor, prm, rtol, log, t0=time.time())
    ua = ub = None
    hist = []
    t0 = time.time()
    # Iteración de punto fijo con la rigidez secante del tejido (estable con una ley que se rigidiza):
    # en cada paso, muelles k = p(δ*)/δ*; el descenso del hueso c sale del equilibrio de fuerzas.
    k0 = en / tn                                       # pendiente inicial (kPa/mm)
    for it in range(prm.max_iter):
        act = spring & (dstar > 0)
        ds = np.maximum(dstar, 1e-6)
        k = np.where(act, np.maximum(tissue_p(ds, tn, en, bn) / ds, k0), 0.0)
        s_top = k * st.A * 1e-3                       # N/mm
        sv = np.zeros(n)
        sv[3 * st.top + 2] += s_top
        fb = st.floor[floor_on]
        for comp in range(3):
            sv[3 * fb + comp] += k_floor
        fea.set_springs(sv)
        fa = np.zeros(n)
        fa[3 * fb + 2] = -k_floor * st.gap[floor_on]
        fa[3 * st.top + 2] -= s_top * np.where(act, d0, 0.0)
        fbv = np.zeros(n)
        fbv[3 * st.top + 2] = -s_top
        tol = rtol if it >= 2 else max(rtol, 1e-3)
        if ua is None and u is not None:
            ua = u
        ua, ia = fea.solve(fa, x0=ua, rtol=tol)
        ub, ib = fea.solve(fbv, x0=ub, rtol=tol)
        uza, uzb = ua[3 * st.top + 2], ub[3 * st.top + 2]
        denom = float((s_top * (1.0 + uzb)).sum())
        c = (force_N - float((s_top * (np.where(act, d0, 0.0) + uza)).sum())) / max(denom, 1e-12)
        u = ua + c * ub
        uz = u[3 * st.top + 2]
        d_new = np.where(spring, d0 + c + uz, -1e3)
        p_new = np.where(spring, tissue_p(d_new, tn, en, bn), 0.0)
        F_new = float((p_new * st.A).sum()) * 1e-3
        uzf = u[3 * st.floor + 2]
        pen = st.gap + uzf
        new_on = floor_on.copy()
        new_on[floor_on & (pen > 0.02 * fea.h)] = False   # se despega
        new_on[~floor_on & (pen < 0)] = True              # llega al suelo
        changed = int((new_on != floor_on).sum())
        dmax = float(np.abs(np.clip(d_new, -1, None) - np.clip(dstar, -1, None))[spring].max()) if spring.any() else 0.0
        hist.append({"iter": it + 1, "bone_descent_mm": c, "force_N": F_new, "floor_changes": changed,
                     "indentation_change_mm": dmax, "pcg_iterations": ia["iterations"] + ib["iterations"]})
        log(f"    iteración {it + 1}: hueso {c:.2f} mm, fuerza {F_new:.0f}/{force_N:.0f} N, contacto con el suelo "
            f"±{changed} nodos, Δindentación {dmax:.3f} mm ({ia['iterations'] + ib['iterations']} it. PCG)")
        floor_on = new_on
        dstar = np.where(spring, dstar + 0.5 * (d_new - dstar), d_new) if it > 0 else d_new   # relajación
        if changed == 0 and dmax < 0.1 and abs(F_new - force_N) < 0.02 * force_N and it >= 1:
            break
    p = np.where(spring, tissue_p(d0 + c + u[3 * st.top + 2], tn, en, bn), 0.0)
    return {"u": u, "c": c, "p": p, "d_top": d0 + c + u[3 * st.top + 2], "floor_on": floor_on,
            "p_rigid": p_rigid, "spring": spring, "history": hist, "seconds": round(time.time() - t0, 1),
            "force_N": force_N, "load_mode": "tissue"}


def _solve_pressure(st: Setup, p_app: np.ndarray, spring: np.ndarray, force_N: float, floor_on: np.ndarray,
                    u0, k_floor: float, prm: FEAParams, rtol: float, log, t0: float) -> dict:
    """Presión plantar impuesta (la del mapa, escalada a la fuerza del caso) y contacto con el suelo.

    Es la comprobación directa de la ley de diseño de la suela: con esta presión, ¿cuánto cede?"""
    fea = st.fea
    n = fea.fine.ndof
    f = np.zeros(n)
    f[3 * st.top + 2] = -p_app * st.A * 1e-3
    u = u0
    hist = []
    for it in range(prm.max_iter):
        fb = st.floor[floor_on]
        sv = np.zeros(n)
        for comp in range(3):
            sv[3 * fb + comp] += k_floor
        fea.set_springs(sv)
        ff = f.copy()
        ff[3 * fb + 2] -= k_floor * st.gap[floor_on]
        u, inf = fea.solve(ff, x0=u, rtol=rtol)
        pen = st.gap + u[3 * st.floor + 2]
        new_on = floor_on.copy()
        new_on[floor_on & (pen > 0.02 * fea.h)] = False
        new_on[~floor_on & (pen < 0)] = True
        changed = int((new_on != floor_on).sum())
        hist.append({"iter": it + 1, "force_N": force_N, "floor_changes": changed, "pcg_iterations": inf["iterations"]})
        log(f"    iteración {it + 1}: contacto con el suelo ±{changed} nodos ({inf['iterations']} it. PCG, {inf['seconds']} s)")
        floor_on = new_on
        if changed <= max(2, int(0.002 * len(st.floor))):
            break
    return {"u": u, "c": 0.0, "p": p_app, "d_top": None, "floor_on": floor_on, "p_rigid": p_app, "spring": spring,
            "history": hist, "seconds": round(time.time() - t0, 1), "force_N": force_N, "load_mode": "pressure"}


# ============================================================================ resultados
def _raster(st: Setup, vals: np.ndarray, fr: FootRaster) -> np.ndarray:
    """Valores de los nodos superiores -> rejilla de 1 mm del pie."""
    fea = st.fea
    nij = fea.fine.nijk[st.top]
    nx, ny = fea.fine.shape[0] + 1, fea.fine.shape[1] + 1
    g = np.full((nx, ny), np.nan)
    g[nij[:, 0], nij[:, 1]] = vals
    m = np.isfinite(g)
    _, (ii, jj) = ndimage.distance_transform_edt(~m, return_indices=True)
    gf = g[ii, jj]
    XX, YY = np.meshgrid(fr.X, fr.Y, indexing="ij")
    out = ndimage.map_coordinates(gf, [(XX - fea.origin[0]) / fea.h, (YY - fea.origin[1]) / fea.h], order=1, mode="nearest")
    mm = ndimage.map_coordinates(m.astype(float), [(XX - fea.origin[0]) / fea.h, (YY - fea.origin[1]) / fea.h], order=1, mode="constant")
    return np.where(mm > 0.5, out, np.nan)


def summarize(st: Setup, res: dict, fr: FootRaster, Es: float, model: SoleModel | None = None,
              standing_N: float = 0.0, design: dict | None = None) -> dict:
    fea = st.fea
    u = res["u"]
    sink = -u[3 * st.top + 2]
    comp = u[3 * st.floor + 2] - u[3 * st.top + 2]        # pérdida de espesor de la columna (mm)
    p = res["p"]
    sp_ = res["spring"]
    eps = fea.element_strain(u)
    eq = VoxelFEA.equivalent_strain(eps)
    ez = -eps[:, 2]
    # mapas de 1 mm
    sink_map = _raster(st, sink, fr)
    p_map = _raster(st, np.where(sp_, p, np.nan), fr)
    cmm_map = _raster(st, comp, fr)
    comp_map = _raster(st, 100.0 * comp / np.maximum(st.thick, 1.0), fr)
    pr_map = _raster(st, np.where(sp_, res["p_rigid"], np.nan), fr)
    lay_map = tgt_map = None
    if model is not None and model.layer is not None:
        lay_map = 100.0 * _raster(st, layer_strain(st, u, model), fr)
        tgt_map = 100.0 * design_targets(fr, np.nan_to_num(p_map), standing_N, design)
    zones = {}
    from .sole import REGION_KEYS
    for z, keys in ZONES.items():
        m = np.isin(fr.region, [REGION_KEYS.index(k) for k in keys]) & fr.inside
        if not m.any():
            continue
        pm = np.nan_to_num(p_map[m])
        sm = sink_map[m]
        F = float(pm.sum()) * 1e-3          # 1 mm² por celda
        mean_sink = float(np.nanmean(sm))
        cm = float(np.nanmean(cmm_map[m]))
        zones[z] = {"force_N": F, "compression_mean_mm": cm, "compression_max_mm": float(np.nanmax(cmm_map[m])),
                    "compression_mean_pct": float(np.nanmean(comp_map[m])),
                    "sink_mean_mm": mean_sink, "sink_max_mm": float(np.nanmax(sm)),
                    "pressure_mean_kPa": float(pm[pm > 2].mean()) if (pm > 2).any() else 0.0,
                    "pressure_peak_kPa": float(pm.max()),
                    "pressure_peak_rigid_kPa": float(np.nan_to_num(pr_map[m]).max()),
                    "stiffness_N_per_mm": F / cm if cm > 0.02 else None,
                    "contact_area_cm2": float((pm > 2).sum()) / 100.0}
        if lay_map is not None:
            mc = m & (np.nan_to_num(p_map) > 2) & np.isfinite(lay_map)
            if mc.sum() > 20:
                a_ = float(np.mean(lay_map[mc]))
                t_ = float(np.nanmean(tgt_map[mc]))
                ratio = a_ / t_ if (t_ > 1.0 and a_ > 0) else None
                zones[z].update({"lattice_strain_mean_pct": a_, "lattice_strain_p90_pct": float(np.percentile(lay_map[mc], 90)),
                                 "design_strain_pct": t_, "strain_ratio": ratio,
                                 "verdict": None if ratio is None else ("stiffer" if ratio < 0.75 else
                                                                        "softer" if ratio > 1.33 else "on_target")})
    ca = float((np.nan_to_num(p_map) > 2).sum()) / 100.0
    energy = 0.5 * float(u @ fea.fine.matvec(u) - u @ (fea.fine.extra * u))
    return {
        "force_N": res["force_N"], "bone_descent_mm": res["c"],
        "sink_max_mm": float(np.nanmax(sink_map[fr.inside])) if fr.inside.any() else float(sink.max()),
        "sink_mean_under_foot_mm": float(np.nanmean(sink_map[fr.inside & (np.nan_to_num(p_map) > 2)])) if ca > 0 else 0.0,
        "pressure_peak_kPa": float(np.nanmax(p_map)) if np.isfinite(p_map).any() else 0.0,
        "pressure_mean_kPa": float(res["force_N"] / max(ca, 1e-6) * 10.0) if ca > 0 else 0.0,
        "pressure_peak_rigid_kPa": float(np.nanmax(pr_map)) if np.isfinite(pr_map).any() else 0.0,
        "contact_area_cm2": ca,
        "contact_area_rigid_cm2": float((np.nan_to_num(pr_map) > 2).sum()) / 100.0,
        "strain_eq_p50_pct": float(100 * np.percentile(eq, 50)), "strain_eq_p95_pct": float(100 * np.percentile(eq, 95)),
        "strain_eq_p99_pct": float(100 * np.percentile(eq, 99)),
        "compression_max_mm": float(np.nanmax(cmm_map[fr.inside])) if fr.inside.any() else 0.0,
        "compression_max_pct": float(np.nanpercentile(comp_map[fr.inside & (np.nan_to_num(p_map) > 2)], 98)) if ca > 0 else 0.0,
        "compression_mean_under_foot_mm": float(np.nanmean(cmm_map[fr.inside & (np.nan_to_num(p_map) > 2)])) if ca > 0 else 0.0,
        "strain_energy_mJ": energy,
        "floor_contact_cm2": float(res["floor_on"].sum() * fea.h * fea.h / 100.0),
        "zones": zones, "iterations": res["history"], "seconds": res["seconds"],
        "_maps": {"sink": sink_map, "pressure": p_map, "pressure_rigid": pr_map, "compression": cmm_map,
                  "compression_pct": comp_map, "lattice_strain": lay_map, "design_strain": tgt_map},
        "_strain": eq, "_ez": ez,
    }


def layer_strain(st: Setup, u: np.ndarray, model: SoleModel, dense=None) -> np.ndarray:
    """Deformación vertical media de la capa lattice en cada columna (compresión positiva)."""
    if model.layer is None:
        return np.full(len(st.top), np.nan)
    L = model.layer
    xyz = st.fea.node_xyz[st.top]
    gi = np.round((xyz[:, 0] - L["X0"]) / L["P"]).astype(int)
    gj = np.round((xyz[:, 1] - L["Y0"]) / L["P"]).astype(int)
    ok = (gi >= 0) & (gi < L["lo"].shape[0]) & (gj >= 0) & (gj < L["lo"].shape[1])
    zl = np.full(len(gi), np.nan)
    zh = np.full(len(gi), np.nan)
    zl[ok] = L["lo"][gi[ok], gj[ok]]
    zh[ok] = L["hi"][gi[ok], gj[ok]]
    good = np.isfinite(zl) & (zh - zl > 2.0)
    out = np.full(len(gi), np.nan)
    if not good.any():
        return out
    D = _dense_field(st, u) if dense is None else dense
    a = sample_field(st, u, np.c_[xyz[good, :2], zh[good]], D)[:, 2]
    b = sample_field(st, u, np.c_[xyz[good, :2], zl[good]], D)[:, 2]
    out[good] = (b - a) / (zh[good] - zl[good])
    return out


def design_targets(fr: FootRaster, case_p: np.ndarray, standing_N: float, design: dict | None) -> np.ndarray:
    """Deformación que la ley de diseño de la suela paramétrica espera en el lattice con la presión del caso.

    Módulo objetivo E* = Pd/ε(Pd) con Pd = f_carga·P_estática (y los mínimos de soporte del arco y de
    toda la suela), ε = ε_ref·(Pd/P_ref)^β limitada; la deformación esperada es P_caso/E*."""
    from .sole import REGION_KEYS, SoleParams
    dp = SoleParams.from_dict(design or {})
    tot = float(fr.p0.sum()) * 1e-3
    pst = fr.p0 * (standing_N / tot) if tot > 0 else fr.p0
    cont = fr.inside & (pst > 5.0)
    p_mean = float(pst[cont].mean()) if cont.any() else 60.0
    mid = fr.region == REGION_KEYS.index("mediopie")
    P_sup = np.where(mid, 0.5 * dp.arch_support * p_mean, 0.0)
    Pd = dp.load_factor * np.maximum(pst, P_sup)
    Pd = np.maximum(Pd, 0.15 * dp.load_factor * p_mean)
    eps = np.clip(dp.strain_ref * (Pd / dp.p_ref_kpa) ** dp.beta, dp.strain_min, dp.strain_max)
    Et = Pd / eps
    return np.where(fr.inside, case_p / np.maximum(Et, 1e-6), np.nan)


@dataclass
class FEAResult:
    side: str
    params: dict
    report: dict
    models: dict = field(default_factory=dict)      # clave -> SoleModel
    setups: dict = field(default_factory=dict)      # (clave, nivel) -> Setup
    cases: dict = field(default_factory=dict)       # (clave, nivel, caso) -> dict con u y mapas
    foot: dict = field(default_factory=dict)        # clave -> FootRaster


def template_reference(length_mm: float, side: str, prm: FEAParams) -> tuple[Mesh, dict]:
    """Suela normal: la plantilla inyectada, maciza, escalada a la longitud de la suela simulada."""
    from .sole_template import TEMPLATE_SIZE_EU, load_template, sized_template
    L39 = float(np.ptp(load_template().vertices[:, 1]))
    size = prm.size_eu if prm.size_eu > 0 else TEMPLATE_SIZE_EU * length_mm / L39
    size = float(np.clip(size, 30, 50))
    m, info = sized_template(size, side)
    return m, info


def prepare_models(mesh: Mesh, side: str, prm: FEAParams, cell_maps: dict | None = None, name: str = "",
                   log=print) -> dict:
    lat, al = align_sole(mesh, prm.flip)
    log(f"  cara de apoyo detectada: {al['support_contact_area_cm2']:.0f} cm² pegados al suelo; suela "
        f"{al['length_mm']:.0f} × {al['width_mm']:.0f} × {al['height_mm']:.0f} mm")
    ref_mesh, ref_info = template_reference(al["length_mm"], side, prm)
    ref, al_r = align_sole(ref_mesh, False)
    mat = prm.ref()
    return {
        "lattice": SoleModel("lattice", name or "Suela lattice", lat, al, SL.shore_a_to_modulus(prm.shore_a), prm.nu,
                             False, cell_maps),
        "normal": SoleModel("normal", f"Suela normal ({mat['name']}, maciza)", ref, {**al_r, "template": ref_info},
                            mat["E_MPa"], min(mat["nu"], 0.45), True),
    }


def run(mesh: Mesh, side: str, foot, prm: FEAParams, cell_maps: dict | None = None, name: str = "",
        log=print, prepared: dict | None = None, design: dict | None = None) -> FEAResult:
    """Simula la suela subida y la suela normal con los mismos casos de carga y las compara."""
    t0 = time.time()
    if side not in ("derecho", "izquierdo"):
        raise FEAError("Lado desconocido: «derecho» o «izquierdo».")
    from .sole import generic_foot
    models = prepared or prepare_models(mesh, side, prm, cell_maps, name, log=log)
    if foot is None:
        L = models["lattice"].align["length_mm"]
        foot = generic_foot(side, prm.size_eu if prm.size_eu > 0 else float(np.clip(L / (20 / 3) - 1.0, 30, 50)))
    W = prm.mass_kg * G
    forces = {"bipedestacion": W * prm.share_pct / 100.0, "talon": W * prm.gait_bw, "despegue": W * prm.gait_bw}
    res = FEAResult(side, asdict(prm), {}, models=models)
    rep = {"design_law": design or "default SoleParams", "load_mode": prm.load_mode, "side": side, "foot_source": getattr(foot, "source", ""), "forces_N": {c: forces[c] for c in prm.case_list},
           "models": {}, "quick": {}, "detailed": {}, "warnings": []}
    for key in SOLES:
        mdl = models[key]
        fr = foot_on_sole(mdl, foot, prm)
        res.foot[key] = fr
        log(f"{mdl.name}: malla rápida ({prm.voxel_quick_mm} mm)")
        E, E2, lo, h, minfo = quick_modulus(mdl, prm, log=log)
        st = make_setup(E, E2, lo, h, mdl.nu, log=log)
        res.setups[(key, "quick")] = st
        rep["models"][key] = {"name": mdl.name, "E_MPa": mdl.E_MPa, "nu": mdl.nu, "align": mdl.align,
                              "quick_mesh": {**st.info, **minfo}, "registration": fr.registration}
        rep["quick"][key] = {}
        for case in prm.case_list:
            log(f"  {CASES[case]} ({forces[case]:.0f} N)")
            r = solve_case(st, fr, case, forces[case], prm, mdl.E_MPa, log=log)
            sm = summarize(st, r, fr, mdl.E_MPa, mdl, forces["bipedestacion"] if "bipedestacion" in forces else 0, design)
            res.cases[(key, "quick", case)] = {**r, **{k: sm[k] for k in ("_maps", "_strain", "_ez")}}
            rep["quick"][key][case] = {k: v for k, v in sm.items() if not k.startswith("_")}
    if prm.detail == "detallada":
        case = prm.detail_case if prm.detail_case in CASES else prm.case_list[0]
        for key in SOLES:
            mdl = models[key]
            h = prm.voxel_detail_mm if not mdl.solid else max(prm.voxel_detail_mm, 1.0)
            log(f"{mdl.name}: malla detallada ({h} mm), {CASES[case]}")
            E, E2, lo, h, minfo = detail_modulus(mdl, h)
            st = make_setup(E, E2, lo, h, mdl.nu, log=log)
            res.setups[(key, "detail")] = st
            qst = res.setups[(key, "quick")]
            q = res.cases.get((key, "quick", case))
            init = None
            if q is not None:
                init = _transfer(qst, q, st)
            r = solve_case(st, res.foot[key], case, forces[case], prm, mdl.E_MPa, init=init, log=log)
            sm = summarize(st, r, res.foot[key], mdl.E_MPa, mdl, forces["bipedestacion"], design)
            res.cases[(key, "detail", case)] = {**r, **{k: sm[k] for k in ("_maps", "_strain", "_ez")}}
            rep["detailed"][key] = {"case": case, "mesh": {**st.info, **minfo},
                                    case: {k: v for k, v in sm.items() if not k.startswith("_")}}
    rep["comparison"] = compare(rep, prm)
    rep["warnings"] += _warnings(rep, prm)
    rep["seconds"] = round(time.time() - t0, 1)
    res.report = rep
    log(f"Simulación FEA lista en {rep['seconds']} s")
    return res


def _dense_field(st: Setup, u: np.ndarray) -> np.ndarray:
    """Desplazamientos en la rejilla completa de nodos (los nodos sin material toman el más cercano)."""
    fea = st.fea
    nx, ny, nz = (np.array(fea.fine.shape) + 1)
    D = np.zeros((nx, ny, nz, 3), np.float32)
    m = np.zeros((nx, ny, nz), bool)
    ijk = fea.fine.nijk
    D[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = u.reshape(-1, 3)
    m[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True
    idx = ndimage.distance_transform_edt(~m, return_distances=False, return_indices=True)
    return D[tuple(idx)]


def sample_field(st: Setup, u: np.ndarray, pts: np.ndarray, dense: np.ndarray | None = None) -> np.ndarray:
    D = _dense_field(st, u) if dense is None else dense
    q = (pts - st.fea.origin) / st.fea.h
    return np.stack([ndimage.map_coordinates(D[..., c], q.T, order=1, mode="nearest") for c in range(3)], 1)


def _transfer(qst: Setup, q: dict, st: Setup) -> dict:
    """Solución rápida como punto de partida de la detallada."""
    xyz = st.fea.node_xyz
    u0 = sample_field(qst, q["u"], xyz).ravel()
    # contacto con el suelo y indentación del tejido por cercanía en planta
    from scipy.spatial import cKDTree
    qx = qst.fea.node_xyz
    tf = cKDTree(qx[qst.floor][:, :2])
    on = q["floor_on"][tf.query(xyz[st.floor][:, :2])[1]] & (st.gap < 1.0)
    d = None
    if q.get("d_top") is not None:
        tt = cKDTree(qx[qst.top][:, :2])
        d = q["d_top"][tt.query(xyz[st.top][:, :2])[1]]
    return {"u": u0, "c": q["c"], "floor_on": on, "d_top": d}


def compare(rep: dict, prm: FEAParams) -> dict:
    out = {}
    for case in prm.case_list:
        a = rep["quick"]["lattice"].get(case)
        b = rep["quick"]["normal"].get(case)
        if not a or not b:
            continue

        def rel(x, y):
            return 100.0 * (x - y) / y if y else None
        out[case] = {
            "compression_max_mm": [a["compression_max_mm"], b["compression_max_mm"]],
            "compression_mean_mm": [a["compression_mean_under_foot_mm"], b["compression_mean_under_foot_mm"]],
            "sink_max_mm": [a["sink_max_mm"], b["sink_max_mm"]],
            "pressure_peak_kPa": [a["pressure_peak_kPa"], b["pressure_peak_kPa"]],
            "pressure_peak_change_pct": rel(a["pressure_peak_kPa"], b["pressure_peak_kPa"]),
            "contact_area_cm2": [a["contact_area_cm2"], b["contact_area_cm2"]],
            "contact_area_change_pct": rel(a["contact_area_cm2"], b["contact_area_cm2"]),
            "zones": {z: {"compression_mean_mm": [a["zones"][z]["compression_mean_mm"], b["zones"][z]["compression_mean_mm"]],
                          "stiffness_N_per_mm": [a["zones"][z]["stiffness_N_per_mm"], b["zones"][z]["stiffness_N_per_mm"]],
                          "pressure_peak_kPa": [a["zones"][z]["pressure_peak_kPa"], b["zones"][z]["pressure_peak_kPa"]]}
                      for z in a["zones"] if z in b["zones"]},
        }
    return out


def _warnings(rep: dict, prm: FEAParams) -> list[str]:
    w = []
    for lvl in ("quick", "detailed"):
        for key, cases in rep.get(lvl, {}).items():
            for case, r in cases.items():
                if not isinstance(r, dict) or "compression_max_pct" not in r:
                    continue
                if r["compression_max_pct"] > 25:
                    w.append(f"{SOLE_NAMES[key]}, {CASES[case]}: bajo el pie el espesor se comprime hasta un "
                             f"{r['compression_max_pct']:.0f} %. Por encima de ~25 % el modelo lineal sobrestima el hundimiento (el material se "
                             "rigidiza al cerrarse las celdas).")
                it = r.get("iterations") or []
                if it and abs(it[-1]["force_N"] - r["force_N"]) > 0.03 * r["force_N"]:
                    w.append(f"{SOLE_NAMES[key]}, {CASES[case]}: el equilibrio de fuerzas no ha convergido del todo.")
    for key, m in rep["models"].items():
        for n in m["align"].get("notes", []):
            w.append(f"{SOLE_NAMES[key]}: {n}")
        if m["quick_mesh"].get("dropped_voxels", 0) > 0.02 * m["quick_mesh"]["elements"]:
            w.append(f"{SOLE_NAMES[key]}: hay piezas sueltas que no tocan la suela; no se han simulado.")
    return w


# ============================================================================ salidas
def comparison_png(res: FEAResult, case: str, level: str = "quick") -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = [k for k in SOLES if (k, level, case) in res.cases]
    if not rows:
        raise FEAError("No hay resultados para ese caso.")
    fig, ax = plt.subplots(len(rows), 3, figsize=(11, 6.8 * len(rows) / 1.6 + 0.6), squeeze=False)
    vmax_s = max(np.nanpercentile(res.cases[(k, level, case)]["_maps"]["compression"][res.foot[k].inside], 99.5) for k in rows)
    vmax_p = max(np.nanmax(res.cases[(k, level, case)]["_maps"]["pressure_rigid"]) for k in rows)
    vmax_e = max(np.nanpercentile(np.nan_to_num(res.cases[(k, level, case)]["_maps"].get("lattice_strain")
                                                if res.cases[(k, level, case)]["_maps"].get("lattice_strain") is not None
                                                else res.cases[(k, level, case)]["_maps"]["compression_pct"]), 99.5) for k in rows)
    for r_, k in enumerate(rows):
        fr = res.foot[k]
        mp = res.cases[(k, level, case)]["_maps"]
        ext = [fr.X[0], fr.X[-1], fr.Y[0], fr.Y[-1]]
        sm = res.report["quick" if level == "quick" else "detailed"][k]
        sm = sm[case] if case in sm else sm
        if res.report.get("load_mode") == "tissue":
            third = (mp["pressure_rigid"], f"On rigid floor (kPa) — peak {sm['pressure_peak_rigid_kPa']:.0f}", "jet", vmax_p)
        elif mp.get("lattice_strain") is not None:
            third = (mp["lattice_strain"], "Lattice layer strain (%)", "magma", vmax_e)
        else:
            third = (mp["compression_pct"], "Thickness compression (%)", "magma", vmax_e)
        for c_, (data, title, cmap, vm) in enumerate((
                (mp["compression"], f"Sole compression (mm) — max {sm['compression_max_mm']:.1f}", "viridis", vmax_s),
                (mp["pressure"], f"Plantar pressure (kPa) — peak {sm['pressure_peak_kPa']:.0f}", "jet", vmax_p),
                third)):
            a = ax[r_, c_]
            im = a.imshow(data.T, origin="lower", extent=ext, cmap=cmap, vmin=0, vmax=vm)
            a.contour(fr.X, fr.Y, fr.inside.T.astype(float), [0.5], colors="w", linewidths=0.6)
            a.set_title(title, fontsize=9)
            a.set_aspect("equal")
            a.set_xticks([])
            if c_ == 0:
                a.set_ylabel({"lattice": "Lattice sole", "normal": "Normal sole (solid)"}[k])
            fig.colorbar(im, ax=a, shrink=0.7)
    lv = "quick (homogenised)" if level == "quick" else "detailed (voxel geometry)"
    fig.suptitle(f"Sole FEA — {CASE_EN[case].replace('_', ' ')} — {res.report['forces_N'][case]:.0f} N — {lv}")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100)
    plt.close(fig)
    return buf.getvalue()


def display_mesh(res: FEAResult, key: str, level: str, case: str, scale: float = 1.0, field_name: str = "compression",
                 max_faces: int = 900000) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Superficie de la suela deformada (escala ``scale``) y un valor por cara.

    ``field_name``: «compression» (acercamiento al suelo respecto a la base de la columna, mm),
    «sink» (desplazamiento vertical, mm, positivo hacia abajo), «disp» (módulo del
    desplazamiento, mm) o «strain» (deformación equivalente del material, %; solo en la detallada
    es la de las barras)."""
    from skimage.measure import marching_cubes
    st = res.setups[(key, level)]
    r = res.cases[(key, level, case)]
    mdl = res.models[key]
    pitch = 0.6 if not mdl.solid else 1.0
    S, lo = occupancy(mdl.mesh, pitch)
    while True:
        F = ndimage.gaussian_filter(S.astype(np.float32), 0.6)
        v, f, _, _ = marching_cubes(np.pad(F, 1), 0.5, spacing=(pitch,) * 3, allow_degenerate=False)
        if len(f) <= max_faces or pitch >= 1.5:
            break
        pitch *= 1.25
        S, lo = occupancy(mdl.mesh, pitch)
    v = v + lo + 0.5 * pitch - pitch
    f = f[:, ::-1]
    D = _dense_field(st, r["u"])
    du = sample_field(st, r["u"], v, D)
    cen = v[f].mean(1)
    if field_name == "strain":
        fea = st.fea
        eq = r["_strain"]
        g = np.zeros(fea.fine.shape, np.float32)
        ijk = fea.fine.eijk
        g[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = eq
        m = np.zeros(fea.fine.shape, bool)
        m[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True
        idx = ndimage.distance_transform_edt(~m, return_distances=False, return_indices=True)
        g = g[tuple(idx)]
        q = (cen - fea.origin) / fea.h - 0.5
        val = 100.0 * ndimage.map_coordinates(g, q.T, order=1, mode="nearest")
    elif field_name == "compression":
        # cuánto se ha acercado cada punto al suelo respecto a la base de su columna (mm)
        fea = st.fea
        nij = fea.fine.nijk[st.floor]
        g = np.full((fea.fine.shape[0] + 1, fea.fine.shape[1] + 1), np.nan)
        g[nij[:, 0], nij[:, 1]] = r["u"][3 * st.floor + 2]
        m = np.isfinite(g)
        _, (ii, jj) = ndimage.distance_transform_edt(~m, return_indices=True)
        g = g[ii, jj]
        ub = ndimage.map_coordinates(g, [(cen[:, 0] - fea.origin[0]) / fea.h, (cen[:, 1] - fea.origin[1]) / fea.h],
                                     order=1, mode="nearest")
        val = ub - du[f].mean(1)[:, 2]
    else:
        dc = du[f].mean(1)
        val = -dc[:, 2] if field_name == "sink" else np.linalg.norm(dc, axis=1)
    return (v + scale * du).astype(np.float32), f.astype(np.uint32), val.astype(np.float32)


def light_surface(mesh: Mesh, pitch: float = 0.8, max_faces: int = 700000):
    """Superficie ligera para la vista (marching cubes de los vóxeles) y marca de las caras que tocan el suelo."""
    from skimage.measure import marching_cubes
    while True:
        S, lo = occupancy(mesh, pitch)
        F = ndimage.gaussian_filter(S.astype(np.float32), 0.6)
        v, f, _, _ = marching_cubes(np.pad(F, 1), 0.5, spacing=(pitch,) * 3, allow_degenerate=False)
        if len(f) <= max_faces or pitch >= 2.0:
            break
        pitch *= 1.25
    v = v + lo + 0.5 * pitch - pitch
    f = f[:, ::-1]                                    # normales hacia fuera
    t = v[f]
    cr = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    nz = cr[:, 2] / np.maximum(np.linalg.norm(cr, axis=1), 1e-12)
    floor = (t[:, :, 2].max(1) < 0.4 + pitch) & (np.abs(nz) > 0.6)
    return v.astype(np.float32), f.astype(np.uint32), floor.astype(np.float32)


def report_json(res: FEAResult) -> bytes:
    from .bilateral import result_json
    return result_json({"sole_fea": res.report, "parameters": res.params})


def zones_csv(res: FEAResult) -> bytes:
    lines = ["level,sole,case,zone,force_N,sink_mean_mm,sink_max_mm,compression_mean_pct,pressure_mean_kPa,"
             "pressure_peak_kPa,pressure_peak_rigid_kPa,stiffness_N_per_mm,contact_area_cm2"]
    for lvl, block in (("quick", res.report.get("quick", {})), ("detailed", res.report.get("detailed", {}))):
        for key, cases in block.items():
            for case, r in cases.items():
                if not isinstance(r, dict) or "zones" not in r:
                    continue
                for z, d in r["zones"].items():
                    vals = [d["force_N"], d["sink_mean_mm"], d["sink_max_mm"], d["compression_mean_pct"],
                            d["pressure_mean_kPa"], d["pressure_peak_kPa"], d["pressure_peak_rigid_kPa"],
                            d["stiffness_N_per_mm"] or 0.0, d["contact_area_cm2"]]
                    lines.append(",".join([lvl, key, CASE_EN[case], ZONE_EN[z]] + [f"{x:.3f}" for x in vals]))
    return ("\n".join(lines) + "\n").encode()
