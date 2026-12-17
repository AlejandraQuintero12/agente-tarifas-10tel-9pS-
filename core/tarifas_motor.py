"""
core/tarifas_motor.py — Motor determinista de tarifas VoIP (MVTS).
Funciones importables que leen la base consolidada y devuelven texto listo
para que el agente lo presente. NINGUN calculo lo hace el modelo de IA.
"""
import os, re, unicodedata, csv
import pandas as pd
import pyarrow.dataset as ds, pyarrow.compute as pc

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "02_base_tarifas")
BASE = os.path.join(DATA_DIR, "base_consulta.parquet")
IDX  = os.path.join(DATA_DIR, "destinos_index.csv")
EXCL = os.path.join(DATA_DIR, "proveedores_excluidos.txt")
HIST = os.path.join(DATA_DIR, "historico_tarifas.csv")
RPLIST = os.path.join(DATA_DIR, "_analisis", "routing_plans.csv")

SYN = {"MOVIL":"MOBILE","MOVILES":"MOBILE","MOB":"MOBILE","CELLULAR":"MOBILE","CELL":"MOBILE","CEL":"MOBILE",
       "M":"MOBILE","RM":"MOBILE","FIJO":"FIXED","FIJA":"FIXED","FIX":"FIXED","PROPER":"FIXED"}
DEF = {"DEFAULT ROUTING PLAN","ROUTING TEST"}

def _norm(s):
    """Normaliza texto para comparar: mayúsculas, sin acentos, AT&T→ATT, solo alfanumérico."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii","ignore").decode().upper()
    s = s.replace("AT&T","ATT"); s = re.sub(r"[^A-Z0-9]+"," ",s); return re.sub(r"\s+"," ",s).strip()
def _canon(s):
    """Forma canónica de un destino: normaliza, aplica sinónimos (MOBILE/FIXED) y ordena los
    tokens, para que el orden de las palabras no importe."""
    return " ".join(sorted(SYN.get(t,t) for t in _norm(s).split()))
def _idx():
    """Carga el diccionario de destinos {destino_id → destino_nombre} desde destinos_index.csv."""
    d={}
    with open(IDX,encoding="utf-8") as fh:
        for r in csv.DictReader(fh): d[r["destino_id"]]=r["destino_nombre"]
    return d
def _excl():
    """Lee proveedores_excluidos.txt y devuelve sus nombres normalizados (se omiten por defecto)."""
    p=[]
    if os.path.exists(EXCL):
        for ln in open(EXCL,encoding="utf-8"):
            ln=ln.strip()
            if ln and not ln.startswith("#"): p.append(_norm(ln))
    return p
def _resolver(texto, idx):
    """Resuelve un texto de destino a los destino_id de la base cuyos tokens contienen el destino pedido."""
    cid=_canon(texto)
    qt=set(cid.split())
    return [k for k in idx if qt and qt.issubset(set(k.split()))]
def _planes():
    """Lista de routing plans conocidos, desde _analisis/routing_plans.csv."""
    try: return [str(x) for x in pd.read_csv(RPLIST).iloc[:,0].tolist()]
    except Exception: return []
def _resolver_plan(texto):
    """Resuelve el nombre de un routing plan: coincidencia exacta o por contención."""
    tn=_norm(texto); ps=_planes()
    exact=[p for p in ps if _norm(p)==tn]
    return exact or [p for p in ps if tn and tn in _norm(p)]

def consultar_tarifas(destino=None, proveedor=None, max_tarifa=None, min_tarifa=None,
                      barato=False, mas_caro=False, incluir_eur=False, top=15, incluir_todos=False):
    """Consulta precios por destino y filtros (más barato, más caro, rango con max/min_tarifa,
    proveedor). Excluye EUR y proveedores excluidos salvo que se pida lo contrario.
    Devuelve una tabla de texto: destino, vendor, moneda, tarifa, USD, prefijos, routing.
    """
    idx=_idx(); dids=None
    if destino:
        dids=_resolver(destino, idx)
        if not dids: return f"No encontré ningún destino que coincida con '{destino}'."
    filt=pc.field("destino_id").isin(dids) if dids else None
    cols=["vendor","destino_nombre","destino_id","prefix","rate_vendor_num","moneda","rate_usd_num","routing_plan"]
    df=ds.dataset(BASE).to_table(columns=cols, filter=filt).to_pandas()
    if proveedor:
        vn=_norm(proveedor); df=df[df["vendor"].map(lambda v: vn in _norm(v))]
    if not incluir_todos:
        pats=_excl()
        if pats: df=df[~df["vendor"].map(lambda v: any(p in _norm(v) for p in pats))]
    df=df[df["rate_vendor_num"]>0]
    if not incluir_eur:
        df=df[(df["moneda"].str.upper()!="EUR") & (~df["vendor"].map(lambda v: "EUR" in _norm(v)))]
    if df.empty: return "Sin resultados para esa consulta."
    g=df.groupby(["destino_nombre","vendor","moneda"]).agg(
        tarifa=("rate_vendor_num","min"), tmax=("rate_vendor_num","max"),
        usd=("rate_usd_num","min"), prefijos=("prefix","nunique"),
        routing=("routing_plan",lambda s:", ".join(sorted(set(s))))).reset_index()
    g["tarifa_txt"]=g.apply(lambda r:f"{r.tarifa:.4f}" if r.tarifa==r.tmax else f"{r.tarifa:.4f}~{r.tmax:.4f}",axis=1)
    g["usd"]=g["usd"].round(4); g=g.sort_values("tarifa")
    if max_tarifa is not None: g=g[g["tarifa"]<=max_tarifa]
    if min_tarifa is not None: g=g[g["tarifa"]>=min_tarifa]
    if barato: g=g.head(1)
    elif mas_caro: g=g.sort_values("tarifa",ascending=False).head(1)
    else: g=g.head(top)
    if g.empty: return "Sin resultados con esos filtros."
    c=["destino_nombre","vendor","moneda","tarifa_txt","usd","prefijos","routing"]
    return g[c].to_string(index=False)

def verificar_routing(destino=None, proveedor=None, plan=None, solo_routing=False, solo_limite=False, top=25, incluir_todos=False):
    """Verifica el routing de un destino o routing plan: si tiene routing distinto de Default,
    si es por prioridad o por porcentaje, y el límite. Ordena primero los que sí tienen
    routing. Devuelve una tabla de texto.
    """
    idx=_idx(); dids=None
    if destino:
        dids=_resolver(destino, idx)
        if not dids: return f"No encontré destino para '{destino}'."
    conds=[]
    if dids: conds.append(pc.field("destino_id").isin(dids))
    if plan:
        planes=_resolver_plan(plan)
        if not planes: return f"No encontré un routing plan que coincida con '{plan}'."
        conds.append(pc.field("routing_plan").isin(planes))
    if solo_limite: conds.append(pc.field("lim_since")!="")
    if not conds: return "Dime un destino o un routing plan para revisar (o pide los que tienen límite)."
    filt=conds[0]
    for c in conds[1:]: filt=filt & c
    cols=["vendor","destino_nombre","prefix","routing_plan","priority","rp_name","rp_param","lim_since","lim_seg","period"]
    df=ds.dataset(BASE).to_table(columns=cols, filter=filt).to_pandas()
    if proveedor:
        vn=_norm(proveedor); df=df[df["vendor"].map(lambda v: vn in _norm(v))]
    if not incluir_todos:
        pats=_excl()
        if pats: df=df[~df["vendor"].map(lambda v: any(p in _norm(v) for p in pats))]
    if df.empty: return "Sin resultados."
    js=lambda s:", ".join(sorted(x for x in set(s) if str(x).strip()))
    g=df.groupby(["destino_nombre","vendor","routing_plan"]).agg(
        prioridad=("priority",js), rp_name=("rp_name",js), lim_since=("lim_since",js),
        lim_seg=("lim_seg",js), period=("period",js), prefijos=("prefix","nunique")).reset_index()
    g["tiene_routing"]=g["routing_plan"].map(lambda p:"no" if _norm(p) in DEF else "SI")
    g["routing_%"]=g["rp_name"].map(lambda x:"SI" if x else "")
    g["limite"]=g.apply(lambda r:(f"{r.lim_seg}s / {r.period}" if r.lim_since else ""),axis=1)
    g["_ord"]=(g["tiene_routing"]=="SI").astype(int)
    g=g.sort_values(["_ord","destino_nombre","vendor"],ascending=[False,True,True])
    if solo_routing: g=g[g["tiene_routing"]=="SI"]
    if g.empty: return "Sin resultados con esos filtros."
    c=["destino_nombre","vendor","routing_plan","tiene_routing","prioridad","routing_%","limite","prefijos"]
    return g[c].head(top).to_string(index=False)

def consultar_limites(destino=None, proveedor=None, top=30, incluir_todos=False):
    """Lista los límites de tráfico (segundos y minutos, periodo) de un destino. Omite los
    routing plans Default y Routing Test. Devuelve una tabla de texto.
    """
    idx=_idx(); dids=None
    if destino:
        dids=_resolver(destino, idx)
        if not dids: return f"No encontré destino para '{destino}'."
    conds=[pc.field("lim_since")!=""]
    if dids: conds.append(pc.field("destino_id").isin(dids))
    filt=conds[0]
    for c in conds[1:]: filt=filt & c
    cols=["vendor","destino_nombre","prefix","routing_plan","lim_seg","period"]
    df=ds.dataset(BASE).to_table(columns=cols, filter=filt).to_pandas()
    df=df[~df["routing_plan"].map(lambda p: _norm(p) in ("DEFAULT ROUTING PLAN","ROUTING TEST"))]
    if proveedor:
        vn=_norm(proveedor); df=df[df["vendor"].map(lambda v: vn in _norm(v))]
    if not incluir_todos:
        pats=_excl()
        if pats: df=df[~df["vendor"].map(lambda v: any(p in _norm(v) for p in pats))]
    if df.empty: return "No encontré destinos con límite configurado para esa consulta."
    df["seg"]=pd.to_numeric(df["lim_seg"], errors="coerce")
    df=df[df["seg"].notna() & (df["seg"]>0)]
    if df.empty: return "No hay un límite numérico configurado para esa consulta."
    PER={"day":"diario","month":"mensual","week":"semanal"}
    df["periodo"]=df["period"].map(lambda p: PER.get(str(p).strip().lower(), (p or "(sin periodo)")))
    js=lambda s: ", ".join(sorted(x for x in set(s) if str(x).strip()))
    g=df.groupby(["destino_nombre","vendor","routing_plan"]).agg(
        periodo=("periodo", js), seg=("seg","max"), prefijos=("prefix","nunique")).reset_index()
    g["limite_seg"]=g["seg"].map(lambda x: f"{int(x):,}")
    g["limite_min"]=g["seg"].map(lambda x: f"{x/60:,.0f}")
    cc=["destino_nombre","vendor","routing_plan","periodo","limite_seg","limite_min","prefijos"]
    return g.sort_values("seg", ascending=False)[cc].head(top).to_string(index=False)

def consultar_historico(destino=None, proveedor=None, tipo=None, dias=None,
                        resumen=False, mayor_variacion=False, top=20):
    """Consulta el histórico de cambios de tarifa con filtros por destino, proveedor, tipo y
    días. resumen=True agrega por proveedor; mayor_variacion=True ordena por variación.
    Devuelve una tabla de texto.
    """
    if not os.path.exists(HIST): return "Aún no hay histórico de cambios registrado."
    df=pd.read_csv(HIST,dtype=str,keep_default_na=False)
    for c in ("variacion","pct","rate_ant","rate_new"): df[c]=pd.to_numeric(df[c],errors="coerce")
    if dias:
        corte=pd.Timestamp.today().normalize()-pd.Timedelta(days=dias)
        df=df[pd.to_datetime(df["fecha_registro"],errors="coerce")>=corte]
    if proveedor:
        vn=_norm(proveedor); df=df[df["vendor"].map(lambda v: vn in _norm(v))]
    if destino:
        qt=set(_canon(destino).split()); df=df[df["destino"].map(lambda d: qt.issubset(set(_canon(d).split())))]
    if tipo: df=df[df["tipo"]==tipo.upper()]
    if df.empty: return "Sin cambios registrados para esa consulta."
    if resumen:
        g=df.groupby("vendor").agg(cambios=("tipo","size"),
            subidas=("tipo",lambda s:(s=="AUMENTO").sum()), bajas=("tipo",lambda s:(s=="BAJA").sum()),
            var_media_pct=("pct",lambda s:round(s.mean()*100,1)),
            mayor_subida_pct=("pct",lambda s:round(s.max()*100,1)),
            mayor_baja_pct=("pct",lambda s:round(s.min()*100,1))).reset_index()
        return g.sort_values("cambios",ascending=False).head(top).to_string(index=False)
    df=df.reindex(df["pct"].abs().sort_values(ascending=False).index) if mayor_variacion else df.sort_values("fecha_efectiva")
    out=df[["fecha_efectiva","vendor","destino","prefix","rate_ant","rate_new","pct","tipo"]].head(top).copy()
    out["pct"]=(out["pct"]*100).round(1)
    return out.to_string(index=False)


def datos_reporte():
    """Datos para el reporte ejecutivo: cambios de billing (mercado) y cambios en destinos con routing plan."""
    if not os.path.exists(HIST): return "No hay histórico de cambios aún."
    df=pd.read_csv(HIST,dtype=str,keep_default_na=False)
    partes=[]
    if "routing_plan" in df.columns:
        rp=df[~df["routing_plan"].map(lambda p: _norm(p) in ("DEFAULT ROUTING PLAN","ROUTING TEST",""))]
        if len(rp):
            g=rp.groupby("routing_plan").agg(cambios=("tipo","size"), proveedores=("vendor","nunique"),
                destinos=("destino","nunique")).reset_index().sort_values("cambios",ascending=False)
            partes.append("CAMBIOS EN DESTINOS CON ROUTING PLAN (no Default):\n"+g.head(15).to_string(index=False))
        else:
            partes.append("CAMBIOS EN DESTINOS CON ROUTING PLAN: ninguno en el periodo.")
    if "billing_ant" in df.columns and "billing_new" in df.columns:
        b=df[(df["billing_ant"].astype(str).str.strip()!="") & (df["billing_new"].astype(str).str.strip()!="") & (df["billing_ant"]!=df["billing_new"])]
        if len(b):
            g2=b.groupby(["billing_ant","billing_new"]).agg(cambios=("tipo","size"), proveedores=("vendor","nunique"),
                destinos=("destino","nunique")).reset_index().sort_values("proveedores",ascending=False)
            partes.append("CAMBIOS DE BILLING (movimientos de mercado):\n"+g2.head(15).to_string(index=False))
        else:
            partes.append("CAMBIOS DE BILLING: ninguno en el periodo.")
    else:
        partes.append("CAMBIOS DE BILLING: aún no se registran (se capturan al procesar nuevos PLs).")
    return "\n\n".join(partes)


def detectar_anomalias(destino=None, proveedor=None, ultimas=False, umbral_pct=50, top=20):
    """Detecta anomalías: cambios del histórico con |variación| ≥ umbral_pct y, si se da un
    destino, proveedores con precio muy por encima de la mediana del destino. El ámbito se
    elige con ultimas (última carga), proveedor o destino. Devuelve una tabla de texto.
    """
    partes=[]
    if os.path.exists(HIST):
        df=pd.read_csv(HIST,dtype=str,keep_default_na=False)
        df["pct"]=pd.to_numeric(df["pct"],errors="coerce")
        colf="fecha_registro" if "fecha_registro" in df.columns else "fecha_efectiva"
        etq=""
        if ultimas and len(df):
            fechas=pd.to_datetime(df[colf],errors="coerce")
            fmax=fechas.max()
            df=df[fechas==fmax]
            etq=f" (ultima carga: {fmax.date() if pd.notna(fmax) else '?'})"
        if proveedor:
            pt=set(_norm(proveedor).split()); df=df[df["vendor"].map(lambda v: pt and pt.issubset(set(_norm(v).split())))]
        if destino:
            qt=set(_canon(destino).split()); df=df[df["destino"].map(lambda d: qt and qt.issubset(set(_canon(d).split())))]
        anom=df[df["pct"].abs() >= (umbral_pct/100.0)]
        if len(anom):
            a=anom.reindex(anom["pct"].abs().sort_values(ascending=False).index).head(top)
            a=a[["fecha_efectiva","vendor","destino","rate_ant","rate_new","pct","tipo"]].copy()
            a["pct"]=(a["pct"]*100).round(1)
            partes.append(f"CAMBIOS ANOMALOS{etq} (variacion >= {umbral_pct}%):\n"+a.to_string(index=False))
        else:
            partes.append(f"CAMBIOS ANOMALOS{etq}: ninguno con variacion >= {umbral_pct}%.")
    # precios fuera de rango (outliers) — solo cuando hay destino
    if destino:
        idx=_idx(); dids=_resolver(destino, idx)
        if dids:
            d=ds.dataset(BASE).to_table(columns=["vendor","destino_nombre","rate_vendor_num","moneda"],
                filter=pc.field("destino_id").isin(dids)).to_pandas()
            d=d[(d["rate_vendor_num"]>0) & (d["moneda"].str.upper()!="EUR")]
            pats=_excl()
            if pats: d=d[~d["vendor"].map(lambda v: any(p in _norm(v) for p in pats))]
            g=d.groupby(["destino_nombre","vendor"])["rate_vendor_num"].min().reset_index()
            out=[]
            for dest,gg in g.groupby("destino_nombre"):
                if len(gg)<3: continue
                med=gg["rate_vendor_num"].median()
                if med<=0: continue
                for r in gg[gg["rate_vendor_num"]>med*2].itertuples(index=False):
                    out.append([dest, r.vendor, round(r.rate_vendor_num,4), round(med,4), round(r.rate_vendor_num/med,1)])
            if out:
                o=pd.DataFrame(out,columns=["destino","vendor","tarifa","mediana","veces"]).sort_values("veces",ascending=False).head(top)
                partes.append("PRECIOS FUERA DE RANGO (muy por encima de la mediana del destino):\n"+o.to_string(index=False))
            else:
                partes.append("PRECIOS FUERA DE RANGO: ninguno; los proveedores estan en rango normal.")
    return "\n\n".join(partes) if partes else "No se detectaron anomalias."


def rates_destino(destino):
    """Tarifas activas de un destino en la base: DataFrame[vendor, rate, moneda]. Para comparar rutas."""
    idx=_idx(); dids=_resolver(destino, idx)
    if not dids: return pd.DataFrame(columns=["vendor","rate","moneda"])
    d=ds.dataset(BASE).to_table(columns=["vendor","destino_nombre","rate_vendor_num","moneda"],
        filter=pc.field("destino_id").isin(dids)).to_pandas()
    d=d[d["rate_vendor_num"]>0]
    pats=_excl()
    if pats: d=d[~d["vendor"].map(lambda v: any(p in _norm(v) for p in pats))]
    g=d.groupby(["vendor","moneda"],as_index=False)["rate_vendor_num"].min().rename(columns={"rate_vendor_num":"rate"})
    return g[["vendor","rate","moneda"]]


def cambios_json(dias=30, limite=60):
    """Cambios recientes del histórico como lista de dicts, para el panel lateral del frontend."""
    if not os.path.exists(HIST): return []
    df=pd.read_csv(HIST,dtype=str,keep_default_na=False)
    df["pctnum"]=pd.to_numeric(df["pct"],errors="coerce")
    colf="fecha_registro" if "fecha_registro" in df.columns else "fecha_efectiva"
    if dias:
        corte=pd.Timestamp.today().normalize()-pd.Timedelta(days=int(dias))
        df=df[pd.to_datetime(df[colf],errors="coerce")>=corte]
    df["forden"]=pd.to_datetime(df[colf],errors="coerce")
    df["apnum"]=df["pctnum"].abs()
    df=df.sort_values(["forden","apnum"],ascending=[False,False],na_position="last")
    out=[]
    for r in df.head(int(limite)).itertuples(index=False):
        out.append({"fecha": getattr(r,"fecha_efectiva",""), "vendor": r.vendor, "destino": r.destino,
                    "rate_ant": r.rate_ant, "rate_new": r.rate_new,
                    "pct": (round(r.pctnum*100,1) if pd.notna(r.pctnum) else None), "tipo": r.tipo})
    return out


def tendencia_json(proveedor=None, destino=None, dias=400, limite=40):
    """Tendencia de precio de un proveedor a un destino, usando el DICCIONARIO de destinos.

    - Resuelve el destino contra el índice (igual que las consultas del agente).
    - Si hay cambios en el histórico: muestra la serie y el veredicto (subida/baja).
    - Si el destino EXISTE en el catálogo pero no tiene cambios: 'ESTABLE' (no 'no existe').
    - Si no se reconoce: 'SIN_COINCIDENCIA' + sugerencias reales del diccionario e histórico.
    """
    base = {"estado": "SIN_DATOS", "proveedor": proveedor, "destino": destino,
            "n": 0, "puntos": [], "cambios": [], "rate_ini": None, "rate_fin": None,
            "pct_total": None, "sugerencias": []}
    if not os.path.exists(HIST):
        return base
    df = pd.read_csv(HIST, dtype=str, keep_default_na=False)
    df["_vn"] = df["vendor"].map(_norm)
    df["_dc"] = df["destino"].map(_canon)

    if proveedor:
        vtoks = _norm(proveedor).split()
        df = df[df["_vn"].map(lambda v: all(t in v for t in vtoks))]
        if df.empty:
            base["estado"] = "SIN_COINCIDENCIA"
            base["mensaje"] = "No encontré ese proveedor en el histórico. Revisa el nombre."
            return base
    pool = df  # histórico ya filtrado por proveedor

    if destino:
        try:
            idx = _idx()
        except Exception:
            idx = {}
        dids = _resolver(destino, idx) if idx else []
        existe = bool(dids)
        dcanon = _canon(destino)
        dtoks = dcanon.split()
        exact = df[df["_dc"] == dcanon]
        dmatch = exact if not exact.empty else df[df["_dc"].map(lambda d: all(t in d.split() or t in d for t in dtoks))]
        if dmatch.empty:
            first = (dtoks or [""])[0]
            sug_h = pool[pool["_dc"].map(lambda d: first and first in d.split())]["destino"].unique().tolist()
            sug_c = [n for k, n in idx.items() if first and first in k.split()]
            sug = sorted(set(list(sug_h) + sug_c))[:14]
            base["sugerencias"] = sug
            if existe:
                base["estado"] = "ESTABLE"
                base["mensaje"] = "Ese destino existe en el catálogo pero no registra cambios de precio (precio estable)."
                if sug:
                    base["mensaje"] += " Si buscabas uno con cambios, elige:"
            else:
                base["estado"] = "SIN_COINCIDENCIA"
                base["mensaje"] = ("No encontré «%s». " % destino) + ("Prueba con uno de estos:" if sug else "Revisa el nombre del destino.")
            return base
        df = dmatch

    if df.empty:
        base["estado"] = "ESTABLE"
        base["mensaje"] = "Sin cambios registrados para ese proveedor y destino."
        return base

    colf = "fecha_registro" if "fecha_registro" in df.columns else "fecha_efectiva"
    df = df.copy()
    df["forden"] = pd.to_datetime(df[colf], errors="coerce")
    if dias:
        corte = pd.Timestamp.today().normalize() - pd.Timedelta(days=int(dias))
        df = df[df["forden"] >= corte]
    if df.empty:
        base["estado"] = "ESTABLE"
        base["mensaje"] = "Sin cambios en el periodo para ese proveedor y destino."
        return base
    df["pctnum"] = pd.to_numeric(df["pct"], errors="coerce")
    df["r_ant"] = pd.to_numeric(df["rate_ant"], errors="coerce")
    df["r_new"] = pd.to_numeric(df["rate_new"], errors="coerce")
    df = df.sort_values("forden", na_position="last").tail(int(limite))
    puntos, cambios = [], []
    first = df.iloc[0]
    if pd.notna(first["r_ant"]):
        puntos.append(round(float(first["r_ant"]), 6))
    for r in df.itertuples(index=False):
        if pd.notna(r.r_new):
            puntos.append(round(float(r.r_new), 6))
        cambios.append({"fecha": getattr(r, "fecha_efectiva", ""), "vendor": r.vendor,
                        "destino": r.destino, "rate_ant": r.rate_ant, "rate_new": r.rate_new,
                        "pct": (round(r.pctnum * 100, 1) if pd.notna(r.pctnum) else None),
                        "tipo": r.tipo})
    rate_ini = puntos[0] if puntos else None
    rate_fin = puntos[-1] if puntos else None
    estado, pct_total = "ESTABLE", None
    if rate_ini is not None and rate_fin is not None and rate_ini > 0:
        pct_total = round((rate_fin - rate_ini) / rate_ini * 100, 1)
        if rate_fin > rate_ini:
            estado = "SUBIDA"
        elif rate_fin < rate_ini:
            estado = "BAJA"
    return {"estado": estado, "proveedor": proveedor, "destino": destino, "n": len(cambios),
            "puntos": puntos, "cambios": list(reversed(cambios)), "sugerencias": [],
            "rate_ini": rate_ini, "rate_fin": rate_fin, "pct_total": pct_total}
