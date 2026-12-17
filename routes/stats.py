"""routes/stats.py - Analiza Stats (+ netos opcional) y compara rutas contra la base."""
import os, shutil
import pandas as pd
from fastapi import APIRouter, UploadFile, File
from core.procesar_pl import ENTRADA, SALIDA
import core.tarifas_motor as T
from core import stats_motor as S

router = APIRouter()

def _clasifica(path):
    """Clasifica un archivo por sus cabeceras: 'stats' (OBJECT 1/2/3), 'netos' (Net Margin) o '?'."""
    try:
        cols = [str(c) for c in pd.read_excel(path, nrows=0).columns]
    except Exception:
        try: cols = [str(c) for c in pd.read_excel(path, header=None, nrows=1).iloc[0]]
        except Exception: cols = []
    u = " ".join(cols).upper()
    if "OBJECT 1" in u or "OBJECT1" in u: return "stats"
    if "NET MARGIN" in u: return "netos"
    return "?"

@router.post("/stats", tags=["Trafico"], summary="Analizar Stats y comparar rutas")
async def analizar_stats(archivos: list[UploadFile] = File(...)):
    """POST /stats: recibe 1-2 archivos (Stats y, opcional, netos), autodetecta cuál es cuál,
    corre el análisis de tráfico y la comparación de rutas, y devuelve el resumen + el Excel.
    """
    os.makedirs(ENTRADA, exist_ok=True); os.makedirs(SALIDA, exist_ok=True)
    stats_p = netos_p = None
    for uf in archivos:
        dest = os.path.join(ENTRADA, os.path.basename(uf.filename))
        with open(dest, "wb") as f: shutil.copyfileobj(uf.file, f)
        k = _clasifica(dest)
        if k == "stats": stats_p = dest
        elif k == "netos": netos_p = dest
    if not stats_p:
        return {"ok": False, "error": "No reconoci el archivo de Stats (debe tener columnas OBJECT 1/2/3)."}
    try:
        res = S.analizar(stats_p, netos_p, base_motor=T, outdir=SALIDA, tag="STATS")
    except Exception as e:
        return {"ok": False, "error": f"Error en el analisis: {e}"}
    nombre = os.path.basename(res["archivo"])
    return {"ok": True, "resumen": S.resumen_texto(res), "netos": bool(netos_p),
            "archivos": [{"nombre": nombre, "url": f"/descargar/{nombre}"}]}
