"""Estimación de densidad sin reconocimiento individual: modelo REST
(Random Encounter and Staying Time; Nakashima, Fukasawa & Samejima 2018, J. Appl. Ecol. 55: 735-744).

    D = Y · E[T] / (s · H)

  Y    = número de pasos de animales (individuos) por el área focal de las cámaras
  E[T] = tiempo medio de permanencia en el área focal (s), estimado ajustando una
         distribución con censura a la derecha (videos que terminan con el animal en cuadro)
  s    = superficie del área focal de cada cámara (m²)
  H    = esfuerzo de muestreo (s de cámara activa)

Con varias cámaras de área focal distinta:  D = (ΣY_i) · E[T] / Σ(s_i · H_i)
Intervalo de confianza: bootstrap no paramétrico (remuestreo de cámaras y de tiempos).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import optimize, special, stats

DISTS = {
    "exponencial": (stats.expon, 1),
    "Weibull": (stats.weibull_min, 2),
    "gamma": (stats.gamma, 2),
    "lognormal": (stats.lognorm, 2),
}


def _make(name: str, theta: np.ndarray):
    dist, k = DISTS[name]
    t = np.exp(theta)
    if name == "exponencial":
        return dist(scale=t[0])
    if name == "Weibull":
        return dist(t[0], scale=t[1])
    if name == "gamma":
        return dist(t[0], scale=t[1])
    return dist(t[0], scale=t[1])  # lognormal: sigma, exp(mu)


def _loglik(name: str, theta: np.ndarray, t: np.ndarray, tc: np.ndarray) -> float:
    """Log-verosimilitud: densidad de los tiempos completos `t` + supervivencia de los censurados `tc`.
    Mismas fórmulas que scipy.stats, escritas directamente: el bootstrap la evalúa cientos de miles de veces."""
    p = np.exp(theta)
    if name == "exponencial":
        return -len(t) * np.log(p[0]) - (t.sum() + tc.sum()) / p[0]
    a, z, zc = p[0], t / p[1], tc / p[1]
    if name == "Weibull":
        return (np.log(a / p[1]) + (a - 1) * np.log(z) - z ** a).sum() - (zc ** a).sum()
    if name == "gamma":
        return (((a - 1) * np.log(z) - z - special.gammaln(a) - np.log(p[1])).sum()
                + np.log(special.gammaincc(a, zc)).sum())
    y, yc = np.log(z) / a, np.log(zc) / a  # lognormal
    return (-y ** 2 / 2 - np.log(a * t) - np.log(2 * np.pi) / 2).sum() + special.log_ndtr(-yc).sum()


def fit_staying_time(t: np.ndarray, censored: np.ndarray) -> dict:
    """Ajusta las distribuciones por máxima verosimilitud con censura a la derecha y
    elige la de menor AIC. Devuelve el tiempo medio E[T] y la tabla de ajustes."""
    t = np.asarray(t, float)
    c = np.asarray(censored, bool)
    ok = np.isfinite(t) & (t > 0)
    t, c = t[ok], c[ok]
    if len(t) < 2 or (~c).sum() < 1:
        return {"media": float(np.mean(t)) if len(t) else np.nan, "dist": "media simple", "tabla": pd.DataFrame(), "n": len(t)}
    rows = []
    for name, (_, k) in DISTS.items():
        def nll(theta, name=name):
            with np.errstate(all="ignore"):  # los valores extremos que prueba el optimizador se descartan abajo
                ll = _loglik(name, theta, t[~c], t[c])
            return -ll if np.isfinite(ll) else 1e12
        x0 = np.log([t.mean()]) if k == 1 else np.log([1.0, t.mean()])
        if name == "lognormal":
            x0 = np.array([np.log(max(np.std(np.log(t)), 0.1)), np.log(np.exp(np.mean(np.log(t))))])
        res = optimize.minimize(nll, x0, method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-6, "fatol": 1e-8})
        d = _make(name, res.x)
        mean = float(d.mean())
        rows.append({"distribución": name, "AIC": 2 * res.fun + 2 * k, "E[T] (s)": mean, "ok": bool(res.success and np.isfinite(mean))})
    tab = pd.DataFrame(rows).sort_values("AIC")
    best = tab[tab["ok"]].iloc[0] if tab["ok"].any() else tab.iloc[0]
    return {"media": float(best["E[T] (s)"]), "dist": best["distribución"], "tabla": tab.drop(columns="ok"), "n": int(len(t)),
            "censurados": int(c.sum())}


def density(passes: pd.DataFrame, times: pd.DataFrame, cams: pd.DataFrame, n_boot: int = 500, seed: int = 1,
            progress=None) -> dict:
    """passes: columnas camera_id, n (individuos que pasaron por el área focal en cada evento)
    times:  columnas t (s), censurado (0/1)
    cams:   columnas camera_id, s_m2 (área focal), H_s (esfuerzo en segundos)
    progress: función que recibe el avance del cálculo, de 0 a 1"""
    cams = cams.dropna(subset=["s_m2", "H_s"])
    cams = cams[(cams["s_m2"] > 0) & (cams["H_s"] > 0)]
    if cams.empty:
        raise ValueError("Falta cargar el área focal (m²) de las cámaras en Configuración.")
    y_cam = passes.groupby("camera_id")["n"].sum().reindex(cams["camera_id"]).fillna(0).to_numpy()
    sH = (cams["s_m2"] * cams["H_s"]).to_numpy()
    fit = fit_staying_time(times["t"].to_numpy(), times["censurado"].to_numpy())
    D_m2 = y_cam.sum() * fit["media"] / sH.sum()

    rng = np.random.default_rng(seed)
    boots = []
    tt, cc = times["t"].to_numpy(), times["censurado"].to_numpy()
    for k in range(n_boot):
        if progress and k % 10 == 0:
            progress(k / n_boot)
        i = rng.integers(0, len(cams), len(cams))
        j = rng.integers(0, len(tt), len(tt)) if len(tt) else []
        if len(tt) == 0:
            break
        f = fit_staying_time(tt[j], cc[j])
        if np.isfinite(f["media"]) and sH[i].sum() > 0:
            boots.append(y_cam[i].sum() * f["media"] / sH[i].sum())
    lo, hi = (np.percentile(boots, [2.5, 97.5]) if len(boots) > 20 else (np.nan, np.nan))
    km2 = 1e6
    return {
        "Y": int(y_cam.sum()), "E[T]": fit["media"], "dist": fit["dist"], "n_tiempos": fit["n"],
        "censurados": fit.get("censurados", 0), "ajustes": fit["tabla"],
        "D_km2": D_m2 * km2, "IC_inf": lo * km2, "IC_sup": hi * km2,
        "CV": float(np.std(boots) / np.mean(boots)) if len(boots) > 20 and np.mean(boots) > 0 else np.nan,
        "camaras": len(cams), "sH_m2s": float(sH.sum()),
    }
