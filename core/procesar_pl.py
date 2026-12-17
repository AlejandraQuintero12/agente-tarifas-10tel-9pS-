"""core/procesar_pl.py — Procesa un PL de proveedor: extrae su dial peer de la
base, corre mvts_rate_changes y devuelve el resumen + los 3 archivos resultantes."""
import os, re, sys, glob, subprocess, unicodedata, datetime as dt
import pandas as pd
import pyarrow.dataset as ds

BASE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "02_base_tarifas")
KB      = os.path.join(BASE_DIR, "Base de conocimiento del sistema.xlsx")
ENTRADA = os.path.join(BASE_DIR, "01_entrada")
SALIDA  = os.path.join(BASE_DIR, "salida")
PARQUET = os.path.join(BASE_DIR, "base_consulta.parquet")
SCRIPT  = os.path.join(BASE_DIR, "mvts_rate_changes.py")

def _norm(s):
    """Normaliza un nombre de proveedor (mayúsculas, sin acentos, espacios colapsados) para comparar."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii","ignore").decode().upper()
    return re.sub(r"\s+"," ", s).strip()

def vendors_base():
    """Lista ordenada de proveedores (vendors) presentes en la base de consulta."""
    return sorted(set(ds.dataset(PARQUET).to_table(columns=["vendor"]).column("vendor").to_pylist()))

def resolver_proveedor(texto):
    """Resuelve el nombre escrito por el usuario a proveedores reales de la base: exacto, luego
    por subconjunto de palabras, luego por contención. Devuelve la lista de candidatos.
    """
    vn = _norm(texto); vs = vendors_base()
    ex = [v for v in vs if _norm(v) == vn]
    if ex: return ex
    qt = set(vn.split())
    sub = [v for v in vs if qt and qt.issubset(set(_norm(v).split()))]
    if sub: return sub
    return [v for v in vs if vn and (vn in _norm(v) or _norm(v) in vn)]

def extraer_dialpeer(vendor, out_csv):
    """Extrae las filas del vendor de los dial_peer_*.csv (por bloques, sin agotar memoria) y
    las escribe en out_csv. Devuelve True si encontró al menos una fila.
    """
    if os.path.exists(out_csv): os.remove(out_csv)
    first = True
    for f in sorted(glob.glob(os.path.join(BASE_DIR, "dial_peer_*.csv"))):
        for ch in pd.read_csv(f, dtype=str, chunksize=200000, na_filter=False):
            m = ch[ch["Vendor"] == vendor]
            if len(m):
                m.to_csv(out_csv, mode="a", index=False, header=first); first = False
    return not first

def vendors_en_dialpeer(dp_path):
    """Lista de vendors únicos de un dial peer SUBIDO (columna 'Vendor'), para resolver el
    proveedor contra el archivo cargado y no contra la base."""
    def _leer(cols):
        vs = set()
        for ch in pd.read_csv(dp_path, dtype=str, chunksize=200000, na_filter=False, usecols=cols):
            vs.update(x for x in ch[cols[0]].astype(str) if x.strip())
        return sorted(vs)
    try:
        return _leer(["Vendor"])
    except Exception:
        try:
            head = pd.read_csv(dp_path, dtype=str, nrows=0)
            col = [c for c in head.columns if _norm(c) == "VENDOR"]
            return _leer(col) if col else []
        except Exception:
            return []


def procesar(pl_path, proveedor, tag=None, dialpeer_path=None):
    """Procesa un PL de punta a punta: resuelve el proveedor, obtiene su dial peer, corre
    mvts_rate_changes y devuelve {ok, proveedor, resumen, archivos, tag}; o {ok: False,
    candidatos:[…]} si el nombre es ambiguo; o {ok: False, error:…} si falla.

    dialpeer_path: si se entrega (dial peer subido por el usuario), se usa DIRECTAMENTE y no se
    escanean los dial_peer_*.csv del servidor — así funciona en Railway sin los 3 GB locales.
    Si no se entrega, se extrae de los dial peer locales (modo local).
    """
    os.makedirs(ENTRADA, exist_ok=True); os.makedirs(SALIDA, exist_ok=True)
    subido = bool(dialpeer_path and os.path.exists(dialpeer_path))
    if subido:
        # Modo carga: el proveedor y la comparación salen del DIAL PEER SUBIDO, no de la base.
        vends = vendors_en_dialpeer(dialpeer_path)
        if not vends:
            return {"ok": False, "error": "El dial peer subido no tiene columna 'Vendor' o está vacío."}
        if len(vends) == 1:
            vendor = vends[0]          # dial peer de un solo proveedor: lo toma automático
        else:
            vn = _norm(proveedor); qt = set(vn.split())
            ex   = [v for v in vends if _norm(v) == vn]
            sub  = [v for v in vends if qt and qt.issubset(set(_norm(v).split()))]
            cont = [v for v in vends if vn and (vn in _norm(v) or _norm(v) in vn)]
            cand = ex or sub or cont
            if not cand:
                return {"ok": False, "candidatos": vends[:8]}
            if len(cand) > 1 and not ex:
                return {"ok": False, "candidatos": cand[:8]}
            vendor = (ex or cand)[0]
        dp = dialpeer_path
    else:
        cands = resolver_proveedor(proveedor)
        if not cands:
            return {"ok": False, "error": f"No encontré el proveedor '{proveedor}' en la base."}
        ex = [c for c in cands if _norm(c) == _norm(proveedor)]
        if len(cands) > 1 and not ex:
            return {"ok": False, "candidatos": cands[:8]}
        vendor = ex[0] if ex else cands[0]
        dp = os.path.join(ENTRADA, "_dialpeer_tmp.csv")
        if not extraer_dialpeer(vendor, dp):
            return {"ok": False, "error": f"El proveedor '{vendor}' no está en los dial peer locales. Sube el dial peer del proveedor junto con el PL."}
    tag = tag or re.sub(r"[^A-Za-z0-9]+", "_", vendor).strip("_").upper()
    cmd = [sys.executable, "-I", SCRIPT, "--pl", pl_path, "--dialpeer", dp,
           "--kb", KB, "--provider", vendor, "--tag", tag, "--outdir", SALIDA]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=BASE_DIR, timeout=600)
    if r.returncode != 0:
        return {"ok": False, "error": "Error procesando el PL: " + ((r.stderr or r.stdout)[-800:])}
    stamp = dt.date.today().strftime("%Y%m%d")
    archivos = [n for n in (f"{tag}_RESUMEN_CAMBIOS_{stamp}.xlsx",
                            f"{tag}_OPEN_{stamp}.csv", f"{tag}_CLOSE_{stamp}.csv")
                if os.path.exists(os.path.join(SALIDA, n))]
    return {"ok": True, "proveedor": vendor, "resumen": r.stdout.strip(), "archivos": archivos, "tag": tag}
