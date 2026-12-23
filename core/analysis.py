"""Variables de biodiversidad a partir de los eventos validados.

Métodos estándar en estudios con cámaras trampa:
- Registros independientes (intervalo mínimo entre registros de la misma especie y cámara).
- Esfuerzo de muestreo (días-cámara) e Índice de Abundancia Relativa (IAR = registros/100 días-cámara).
- Ocupación ingenua (proporción de cámaras con la especie).
- Riqueza, Shannon (H'), Simpson (1-D), equitatividad de Pielou (J'), Chao1.
- Curva de acumulación de especies (por días de muestreo, con aleatorización).
- Patrones de actividad: densidad kernel circular (von Mises) según Ridout & Linkie (2009),
  como el paquete `overlap` de R, y coeficiente de solapamiento Δ (Dhat1 si n<50, Dhat4 si n≥50, como en Sabattini et al. 2026)
  con intervalo de confianza por bootstrap.
- Hora solar (amanecer/atardecer) y fase lunar de cada registro.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
from scipy.special import i0, i0e, iv
from scipy.optimize import brentq

from .species import NO_IDENTIFICADO, PERSONA, VACIO, VEHICULO

TWO_PI = 2 * np.pi
NOT_SPECIES = {VACIO, PERSONA, VEHICULO, NO_IDENTIFICADO}


# ------------------------------------------------------------ datos de base
def records(events: pd.DataFrame, use_predictions: bool = False, min_conf: float = 0.0) -> pd.DataFrame:
    """Tabla de registros por especie. Por defecto sólo eventos revisados por el experto."""
    e = events.copy()
    if use_predictions:
        e["sp"] = np.where(e["revisado"] == 1, e["especie"], e["pred_especie"])
        e = e[(e["revisado"] == 1) | (e["pred_conf"].fillna(0) >= min_conf)]
    else:
        e = e[e["revisado"] == 1]
        e["sp"] = e["especie"]
    e = e[e["sp"].notna() & ~e["sp"].isin(NOT_SPECIES)].copy()
    e["dt"] = pd.to_datetime(e["inicio"])
    e["n_individuos"] = e["n_individuos"].fillna(1).astype(int)
    return e.sort_values(["camera_id", "sp", "dt"])


def independent(rec: pd.DataFrame, minutes: float = 30) -> pd.DataFrame:
    """Filtra registros independientes: misma especie y cámara separados > `minutes`."""
    if rec.empty:
        return rec.assign(independiente=[])
    keep = []
    for _, g in rec.groupby(["camera_id", "sp"], sort=False):
        last = None
        for idx, t in zip(g.index, g["dt"]):
            if last is None or (t - last) > timedelta(minutes=minutes):
                keep.append(idx)
                last = t  # el intervalo se mide desde el último registro independiente
    return rec.loc[keep].sort_values("dt")


def effort(media: pd.DataFrame, cameras: pd.DataFrame) -> pd.DataFrame:
    """Días-cámara por cámara: usa fechas de instalación/retiro cargadas, o el
    primer y último archivo registrado si no se cargaron."""
    out = []
    mm = media.copy()
    mm["dt"] = pd.to_datetime(mm["fecha_hora"])
    for cid, g in mm.groupby("camera_id"):
        cam = cameras[cameras["id"] == cid]
        start = pd.to_datetime(cam["fecha_inicio"].iloc[0]) if len(cam) and cam["fecha_inicio"].iloc[0] else g["dt"].min()
        end = pd.to_datetime(cam["fecha_fin"].iloc[0]) if len(cam) and cam["fecha_fin"].iloc[0] else g["dt"].max()
        days = max((end - start).total_seconds() / 86400.0, 1.0)
        out.append({"camera_id": cid, "inicio": start, "fin": end, "dias_camara": round(days, 2)})
    return pd.DataFrame(out, columns=["camera_id", "inicio", "fin", "dias_camara"])


def effort_by_month(eff: pd.DataFrame) -> pd.DataFrame:
    """Reparte los días-cámara de cada cámara entre los meses que cubre."""
    rows = []
    for _, r in eff.iterrows():
        a, b = pd.Timestamp(r["inicio"]), pd.Timestamp(r["fin"])
        if b <= a:
            b = a + pd.Timedelta(days=1)
        m = a.to_period("M")
        while m.start_time <= b:
            lo, hi = max(a, m.start_time), min(b, m.end_time)
            d = (hi - lo).total_seconds() / 86400.0
            if d > 0:
                rows.append({"camera_id": r["camera_id"], "mes": str(m), "dias_camara": d})
            m += 1
    return pd.DataFrame(rows, columns=["camera_id", "mes", "dias_camara"])


def summary_table(ind: pd.DataFrame, eff: pd.DataFrame, names: dict) -> pd.DataFrame:
    total_days = eff["dias_camara"].sum() if len(eff) else np.nan
    n_cams = max(len(eff), 1)
    rows = []
    for sp, g in ind.groupby("sp"):
        rows.append({
            "Especie": sp,
            "Nombre común": names.get(sp, sp),
            "Registros independientes": len(g),
            "Individuos (suma)": int(g["n_individuos"].sum()),
            "IAR (reg/100 días-cámara)": round(100 * len(g) / total_days, 2) if total_days else np.nan,
            "Cámaras con registro": g["camera_id"].nunique(),
            "Ocupación ingenua": round(g["camera_id"].nunique() / n_cams, 2),
            "Temp. media (°C)": round(g["temp_c"].mean(), 1) if g["temp_c"].notna().any() else np.nan,
            "Presencia media en video (s)": round(g["presencia_s"].mean(), 1) if g["presencia_s"].notna().any() else np.nan,
        })
    t = pd.DataFrame(rows)
    return t.sort_values("Registros independientes", ascending=False).reset_index(drop=True) if len(t) else t


def diversity(counts: pd.Series) -> dict:
    n = counts[counts > 0].astype(float)
    N, S = n.sum(), len(n)
    if S == 0:
        return {"Riqueza (S)": 0}
    p = n / N
    H = float(-(p * np.log(p)).sum())
    f1, f2 = int((n == 1).sum()), int((n == 2).sum())
    chao1 = S + (f1 * (f1 - 1) / (2 * (f2 + 1)) if f2 == 0 else f1 ** 2 / (2 * f2))
    return {
        "Riqueza (S)": S,
        "Registros independientes (N)": int(N),
        "Shannon H'": round(H, 3),
        "Simpson (1-D)": round(float(1 - (p ** 2).sum()), 3),
        "Equitatividad de Pielou J'": round(H / np.log(S), 3) if S > 1 else np.nan,
        "Chao1 (riqueza estimada)": round(float(chao1), 1),
    }


def accumulation(ind: pd.DataFrame, n_perm: int = 100, seed: int = 1) -> pd.DataFrame:
    """Curva de acumulación de especies por día de muestreo (orden aleatorizado)."""
    if ind.empty:
        return pd.DataFrame(columns=["dias", "media", "li", "ls"])
    d = ind.assign(dia=ind["dt"].dt.date)
    days = sorted(d["dia"].unique())
    all_days = pd.date_range(min(days), max(days), freq="D").date
    sets = {dd: set(d.loc[d["dia"] == dd, "sp"]) for dd in all_days}
    rng = np.random.default_rng(seed)
    curves = np.zeros((n_perm, len(all_days)))
    for k in range(n_perm):
        seen: set = set()
        for i, dd in enumerate(rng.permutation(all_days)):
            seen |= sets.get(dd, set())
            curves[k, i] = len(seen)
    return pd.DataFrame({"dias": np.arange(1, len(all_days) + 1), "media": curves.mean(0),
                         "li": np.percentile(curves, 2.5, 0), "ls": np.percentile(curves, 97.5, 0)})


# ------------------------------------------------------------ actividad
def to_radians(dt: pd.Series) -> np.ndarray:
    h = dt.dt.hour + dt.dt.minute / 60 + dt.dt.second / 3600
    return (h.to_numpy() / 24.0) * TWO_PI


def _a1inv(r: float) -> float:
    if r < 0.53:
        return 2 * r + r ** 3 + 5 * r ** 5 / 6
    if r < 0.85:
        return -0.4 + 1.39 * r + 0.43 / (1 - r)
    return 1 / (r ** 3 - 4 * r ** 2 + 3 * r)


def vm_kappa(x: np.ndarray) -> float:
    """Estimación de máxima verosimilitud de la concentración de von Mises."""
    r = np.hypot(np.cos(x).mean(), np.sin(x).mean())
    r = min(r, 0.999)
    try:
        return brentq(lambda k: iv(1, k) / i0(k) - r, 1e-6, 500)
    except ValueError:
        return _a1inv(r)


def bandwidth(x: np.ndarray, kmax: float = 3) -> float:
    """Ancho de banda de Ridout & Linkie (2009), igual que overlap::getBandWidth."""
    k = vm_kappa(x)
    return float(((3 * len(x) * k ** 2 * iv(2, 2 * k)) / (4 * np.sqrt(np.pi) * i0(k) ** 2)) ** (2 / 5))


def kde(x: np.ndarray, grid: np.ndarray, adjust: float = 1.0) -> np.ndarray:
    """Densidad kernel circular (von Mises) evaluada en `grid` (radianes)."""
    bw = bandwidth(x) * adjust
    bw = min(bw, 300)  # evita desbordes numéricos con muestras muy concentradas
    d = np.exp(bw * (np.cos(grid[:, None] - x[None, :]) - 1)) / (TWO_PI * i0e(bw))
    return d.mean(1)


def overlap(x: np.ndarray, y: np.ndarray) -> tuple[float, str]:
    """Coeficiente de solapamiento Δ entre dos patrones de actividad."""
    n = min(len(x), len(y))
    if n < 50:
        grid = np.linspace(0, TWO_PI, 512, endpoint=False)
        f, g = kde(x, grid, 0.8), kde(y, grid, 0.8)
        return float(np.minimum(f, g).mean() * TWO_PI), "Dhat1"
    f_x, g_x = kde(x, x, 1.0), kde(y, x, 1.0)
    f_y, g_y = kde(x, y, 1.0), kde(y, y, 1.0)
    d4 = 0.5 * (np.minimum(1, g_x / f_x).mean() + np.minimum(1, f_y / g_y).mean())
    return float(d4), "Dhat4"


def overlap_ci(x, y, n_boot: int = 200, seed: int = 1) -> tuple[float, float, float, str]:
    est, kind = overlap(x, y)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        bx = rng.choice(x, len(x), replace=True)
        by = rng.choice(y, len(y), replace=True)
        try:
            boots.append(overlap(bx, by)[0])
        except Exception:
            continue
    # intervalo percentil del 95 %
    b = np.array(boots)
    lo, hi = np.percentile(b, [2.5, 97.5])
    return est, float(lo), float(hi), kind


def activity_category(hours: pd.Series, sunrise: pd.Series, sunset: pd.Series, twilight_h: float = 1.0) -> pd.Series:
    """Clasifica cada registro como diurno, nocturno o crepuscular (±1 h de amanecer/atardecer)."""
    out = []
    for h, sr, ss in zip(hours, sunrise, sunset):
        if np.isnan(sr) or np.isnan(ss):
            out.append("diurno" if 7 <= h < 19 else "nocturno")
        elif abs(h - sr) <= twilight_h or abs(h - ss) <= twilight_h:
            out.append("crepuscular")
        elif sr < h < ss:
            out.append("diurno")
        else:
            out.append("nocturno")
    return pd.Series(out, index=hours.index)


def sun_times(dates, lat: float | None, lon: float | None) -> tuple[list, list]:
    """Hora (decimal, hora local de Argentina UTC-3) de amanecer y atardecer."""
    if lat is None or lon is None or pd.isna(lat) or pd.isna(lon):
        return [np.nan] * len(dates), [np.nan] * len(dates)
    from astral import LocationInfo
    from astral.sun import sun

    loc = LocationInfo(latitude=float(lat), longitude=float(lon), timezone="America/Argentina/Buenos_Aires")
    sr, ss = [], []
    cache = {}
    for d in dates:
        if d not in cache:
            try:
                s = sun(loc.observer, date=d, tzinfo=loc.timezone)
                cache[d] = (s["sunrise"].hour + s["sunrise"].minute / 60, s["sunset"].hour + s["sunset"].minute / 60)
            except Exception:
                cache[d] = (np.nan, np.nan)
        sr.append(cache[d][0])
        ss.append(cache[d][1])
    return sr, ss


def moon_illumination(d: date) -> float:
    """Fracción iluminada de la luna (0 = luna nueva, 1 = llena)."""
    from astral import moon

    ph = moon.phase(d)  # 0..27.99
    return round(float((1 - np.cos(TWO_PI * ph / 29.53)) / 2), 2)


def moon_phase_name(d: date) -> str:
    from astral import moon

    ph = moon.phase(d)
    if ph < 3.7 or ph >= 25.8:
        return "Nueva"
    if ph < 11.1:
        return "Creciente"
    if ph < 18.4:
        return "Llena"
    return "Menguante"
