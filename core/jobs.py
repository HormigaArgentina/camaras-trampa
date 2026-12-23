"""Procesamiento en segundo plano: sigue corriendo en el servidor aunque se cierre el navegador."""
from __future__ import annotations

import threading
import time
import traceback

_state = {"running": False, "stop": False, "msg": "", "frac": 0.0, "log": [], "started": None, "current": ""}
_lock = threading.Lock()


def status() -> dict:
    with _lock:
        return {**_state, "log": list(_state["log"])}


def request_stop() -> None:
    with _lock:
        _state["stop"] = True


def start(jobs: list[tuple[str, str]]) -> bool:
    """jobs = [(ubicación, id_cámara)]. Devuelve False si ya hay un procesamiento corriendo."""
    with _lock:
        if _state["running"]:
            return False
        _state.update(running=True, stop=False, msg="Iniciando…", frac=0.0, log=[], started=time.time(), current="")

    def run():
        from .pipeline import process_folder

        try:
            for k, (loc, cid) in enumerate(jobs):
                if _state["stop"]:
                    break

                def prog(f, msg, k=k, cid=cid):
                    with _lock:
                        _state["frac"] = min(1.0, (k + f) / len(jobs))
                        _state["msg"] = msg
                        _state["current"] = cid

                r = process_folder(loc, cid, progress=prog, stop_flag=lambda: _state["stop"])
                with _lock:
                    _state["log"].append(f"✅ {cid}: {r['nuevos']} archivos nuevos ({r['ya_procesados']} ya estaban), "
                                         f"{r['eventos_nuevos']} eventos" + (f", ⚠️ {len(r['errores'])} con error" if r["errores"] else ""))
                    _state["log"] += [f"   ⚠️ {n} de esos archivos ya estaban cargados en la cámara {c} y quedaron ahí."
                                      for c, n in r["en_otra_camara"].items()]
                    _state["log"] += [f"   ⚠️ {e}" for e in r["errores"][:20]]
        except Exception as exc:
            with _lock:
                _state["log"].append(f"❌ Error: {exc}")
                _state["log"].append(traceback.format_exc()[-800:])
        finally:
            with _lock:
                _state["running"] = False
                _state["frac"] = 1.0
                _state["msg"] = "Detenido" if _state["stop"] else "Terminado"

    threading.Thread(target=run, daemon=True, name="procesamiento").start()
    return True
