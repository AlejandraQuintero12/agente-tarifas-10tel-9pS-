# -*- coding: utf-8 -*-
"""Motor determinista de analisis de Stats agregados MVTS (10TEL).
Reglas tomadas de la skill voip-stats-analysis: KPIs ponderados (nunca promedio de
promedios), dedup de filas paraguas, baseline con estacionalidad, Net Margin real."""
import os, re, datetime as dt
import pandas as pd, numpy as np
import warnings as _w; _w.filterwarnings('ignore')

ANIO_DEFECTO = 2026

# ------------------------------------------------------------------ utilidades
def _clean(c):
    """Limpia un nombre de columna: colapsa espacios y saltos de línea."""
    return re.sub(r"\s+", " ", str(c)).strip()

def _norm(s):
    """Normaliza texto para comparar nombres (mayúsculas, sin acentos, AT&T→ATT, alfanumérico)."""
    if s is None or (isinstance(s,float) and pd.isna(s)): return ""
    s = str(s).upper().replace("AT&T","ATT")
    s = "".join(ch for ch in __import__("unicodedata").normalize("NFKD",s) if not __import__("unicodedata").combining(ch))
    return re.sub(r"[^A-Z0-9]+"," ",s).strip()

def _num(x):
    """Convierte a float de forma segura; NaN si no es numérico o está vacío."""
    try:
        if x is None or (isinstance(x,str) and not x.strip()): return np.nan
        return float(x)
    except: return np.nan

def _fecha(v, anio=ANIO_DEFECTO):
    """Convierte una fecha del Stats (p. ej. 'Dec 06, 00:00') a Timestamp, asumiendo el año dado."""
    if isinstance(v,(dt.datetime,pd.Timestamp)): return pd.Timestamp(v).normalize()
    s=_clean(v)
    if not s: return pd.NaT
    s=s.split(",")[0].strip()  # "Dec 06, 00:00" -> "Dec 06"
    for f in ("%b %d","%B %d"):
        try: return pd.Timestamp(dt.datetime.strptime(f"{s} {anio}", f+" %Y"))
        except: pass
    try: return pd.to_datetime(v)
    except: return pd.NaT

# mapa: nombre estandar -> candidatos de columna (In block)
MAP_IN = {
    "atmpt":"In 1d Atmpt","conn":"In 1d Conn","acd":"In 1d ACD","asr":"In 1d ASR",
    "abr":"In 1d ABR","pdd":"In 1d PDD","mins":"In 1d Mins","price":"In 1d Price",
    "cost":"In 1d Cost","price_min":"In 1d Price/min","cost_min":"In 1d Cost/min",
    "profit":"In 1d Profit",
}

# ------------------------------------------------------------------ carga stats
def cargar_stats(path, anio=ANIO_DEFECTO):
    """Carga el Stats: normaliza cabeceras, detecta el periodo, parsea fechas y separa las filas
    paraguas (U - PAIS, =ALL=) de las de detalle. Devuelve (detalle, paraguas, meta).
    """
    df=pd.read_excel(path,dtype=object)
    df.columns=[_clean(c) for c in df.columns]
    # periodo
    m=re.search(r"\b(All|\d+(?:mo|d|h|m))\b", " ".join(df.columns))
    periodo=m.group(1) if m else "1d"
    c_fecha,c_dest,c_cli,c_ven=df.columns[0],df.columns[1],df.columns[2],df.columns[3]
    out=pd.DataFrame()
    out["fecha"]=df[c_fecha].map(lambda v:_fecha(v,anio))
    out["destino"]=df[c_dest].map(_clean)
    out["cliente"]=df[c_cli].map(_clean)
    out["vendor"]=df[c_ven].map(_clean)
    for k,col in MAP_IN.items():
        out[k]=df[col].map(_num) if col in df.columns else np.nan
    # dedup paraguas: filas "U - PAIS" o "=ALL=" se apartan
    es_paraguas=out["destino"].str.upper().str.startswith("U -") | (out["destino"].str.upper()=="=ALL=")
    paraguas=out[es_paraguas].copy()
    det=out[~es_paraguas].copy()
    meta={"periodo":periodo,"filas":len(out),"filas_detalle":len(det),"filas_paraguas":int(es_paraguas.sum()),
          "dias":sorted(det["fecha"].dropna().dt.date.astype(str).unique().tolist()),
          "clientes":sorted(det["cliente"].unique().tolist()),"vendors":sorted(det["vendor"].unique().tolist())}
    return det.reset_index(drop=True), paraguas.reset_index(drop=True), meta

# ------------------------------------------------------------------ KPIs ponderados
def kpis_par(det):
    """KPIs recalculados desde contadores por fecha x destino x cliente x vendor."""
    g=det.groupby(["fecha","destino","cliente","vendor"],as_index=False).agg(
        atmpt=("atmpt","sum"),conn=("conn","sum"),mins=("mins","sum"),
        price=("price","sum"),cost=("cost","sum"),
        pdd_num=("pdd",lambda s: (det.loc[s.index,"pdd"]*det.loc[s.index,"conn"]).sum()),
        conn_pdd=("pdd",lambda s: det.loc[s.index,"conn"][s.notna()].sum()),
        asr_num=("asr",lambda s: (det.loc[s.index,"asr"]*det.loc[s.index,"atmpt"]).sum()),
    )
    g["abr"]=np.where(g["atmpt"]>0, g["conn"]/g["atmpt"]*100, np.nan)
    g["acd"]=np.where(g["conn"]>0, g["mins"]/g["conn"], np.nan)
    g["pdd"]=np.where(g["conn_pdd"]>0, g["pdd_num"]/g["conn_pdd"], np.nan)
    g["asr_aprox"]=np.where(g["atmpt"]>0, g["asr_num"]/g["atmpt"], np.nan)
    g["gap_asr_abr"]=g["asr_aprox"]-g["abr"]
    g["price_min"]=np.where(g["mins"]>0, g["price"]/g["mins"], np.nan)
    g["cost_min"]=np.where(g["mins"]>0, g["cost"]/g["mins"], np.nan)
    g["profit"]=g["price"]-g["cost"]
    return g.drop(columns=["pdd_num","conn_pdd","asr_num"])

def verificar_identidades(det):
    """Comprueba las identidades del formato (ABR=Conn/Atmpt, ACD=Mins/Conn, Price/min=Price/Mins…)
    sobre filas con minutos significativos. Devuelve la fracción que cumple cada una.
    """
    d=det[det["mins"]>=1000].copy()
    res={}
    def ok(a,b): 
        m=(a.notna()&b.notna()&(b!=0)); 
        return round((abs(a[m]-b[m])<=0.01*abs(b[m])).mean(),3) if m.any() else None
    res["ABR=Conn/Atmpt*100"]=ok(d["abr"], d["conn"]/d["atmpt"]*100)
    res["ACD=Mins/Conn"]=ok(d["acd"], d["mins"]/d["conn"])
    res["ASR=Conn/Atmpt*100"]=ok(d["asr"], d["conn"]/d["atmpt"]*100)
    res["Price/min=Price/Mins"]=ok(d["price_min"], d["price"]/d["mins"])
    return res

# ------------------------------------------------------------------ baseline + hallazgos
def _mad(x):
    """Desviación absoluta mediana (MAD), robusta frente a valores atípicos."""
    x=pd.Series(x).dropna()
    if len(x)==0: return np.nan
    return float((x-x.median()).abs().median())

def baseline_deltas(kp):
    """Por par (cliente,vendor,destino): baseline = mediana de los 7 dias previos."""
    kp=kp.sort_values("fecha").copy()
    filas=[]
    for (cl,ve,de),g in kp.groupby(["cliente","vendor","destino"]):
        g=g.sort_values("fecha")
        for i,row in enumerate(g.itertuples(index=False)):
            prev=g.iloc[max(0,i-7):i]  # hasta 7 dias previos
            n=len(prev)
            bl_mins=prev["mins"].median() if n>=3 else np.nan
            bl_abr=prev["abr"].median() if n>=3 else np.nan
            bl_pdd=prev["pdd"].median() if n>=3 else np.nan
            bl_acd=prev["acd"].median() if n>=3 else np.nan
            filas.append(dict(fecha=row.fecha,cliente=cl,vendor=ve,destino=de,
                mins=row.mins,atmpt=row.atmpt,conn=row.conn,abr=row.abr,pdd=row.pdd,acd=row.acd,
                asr_aprox=row.asr_aprox,gap=row.gap_asr_abr,cost_min=row.cost_min,price_min=row.price_min,
                profit=row.profit,n_base=n,bl_mins=bl_mins,bl_abr=bl_abr,bl_pdd=bl_pdd,bl_acd=bl_acd,
                d_abr=(row.abr-bl_abr) if pd.notna(bl_abr) else np.nan,
                d_mins_pct=((row.mins-bl_mins)/bl_mins*100) if pd.notna(bl_mins) and bl_mins>0 else np.nan,
                d_pdd=(row.pdd-bl_pdd) if pd.notna(bl_pdd) else np.nan,
                d_acd_pct=((row.acd-bl_acd)/bl_acd*100) if pd.notna(bl_acd) and bl_acd>0 else np.nan))
    return pd.DataFrame(filas)

def hallazgos(bd, estrategicos=None):
    """Aplica umbrales §4.3 + catalogo §5. Devuelve alertas por par-dia con causa y dueno."""
    al=[]
    for r in bd.itertuples(index=False):
        if r.n_base<3: continue
        material = pd.notna(r.bl_mins) and r.bl_mins>=1000
        cal_ok = (r.mins>=200 and r.conn>=100)
        # ABR
        if cal_ok and pd.notna(r.d_abr) and (r.d_abr<=-10 or (r.bl_abr>0 and r.abr/r.bl_abr-1<=-0.30)):
            sev="CRITICO" if (r.d_abr<=-20 or (r.bl_abr>0 and r.abr/r.bl_abr-1<=-0.50)) else "ALERTA"
            causa="degradacion de ruta (PDD sube)" if (pd.notna(r.d_pdd) and r.d_pdd>2) else "bloqueo/filtrado en destino o config"
            al.append([sev,"ABR",r.fecha,r.cliente,r.vendor,r.destino,round(r.abr,1),round(r.bl_abr,1),
                       f"ABR {r.abr:.1f}% vs {r.bl_abr:.1f}% ({r.d_abr:+.1f}pp)",int(r.atmpt),int(r.conn),int(r.mins),causa,"Routing/NOC"])
        # PDD
        if cal_ok and pd.notna(r.d_pdd) and (r.d_pdd>=2 or (r.bl_pdd>0 and r.pdd/r.bl_pdd-1>=0.50)) and r.pdd>=2:
            sev="CRITICO" if (r.pdd>10 or (r.bl_pdd>0 and r.pdd/r.bl_pdd-1>=1.0)) else "ALERTA"
            al.append([sev,"PDD",r.fecha,r.cliente,r.vendor,r.destino,round(r.pdd,1),round(r.bl_pdd,1),
                       f"PDD {r.pdd:.1f}s vs {r.bl_pdd:.1f}s ({r.d_pdd:+.1f}s)",int(r.atmpt),int(r.conn),int(r.mins),"ruteo/senalizacion","Routing"])
        # ACD
        if cal_ok and pd.notna(r.d_acd_pct) and r.d_acd_pct<=-25 and r.bl_mins>=1000:
            sev="CRITICO" if r.d_acd_pct<=-40 else "ALERTA"
            al.append([sev,"ACD",r.fecha,r.cliente,r.vendor,r.destino,round(r.acd,3),round(r.bl_acd,3),
                       f"ACD {r.acd:.2f} vs {r.bl_acd:.2f} ({r.d_acd_pct:+.0f}%)",int(r.atmpt),int(r.conn),int(r.mins),"corte prematuro/audio/FAS (requiere CDR)","NOC"])
        # Volumen
        if material and pd.notna(r.d_mins_pct) and (abs(r.d_mins_pct)>=50):
            sev="CRITICO" if (r.mins==0 and r.bl_mins>=1000) or r.d_mins_pct>=200 else "ALERTA"
            tipo="caida" if r.d_mins_pct<0 else "alza"
            causa="cliente se llevo trafico o se perdio (urgente)" if r.d_mins_pct<=-50 else "cliente nuevo o desvio: verificar tarifa antes de celebrar"
            al.append([sev,"VOLUMEN",r.fecha,r.cliente,r.vendor,r.destino,int(r.mins),int(r.bl_mins) if pd.notna(r.bl_mins) else None,
                       f"Minutos {tipo} {r.d_mins_pct:+.0f}% ({int(r.mins)} vs {int(r.bl_mins)})",int(r.atmpt),int(r.conn),int(r.mins),causa,"Comercial"])
        # Brecha ASR-ABR (rechazo propio)
        if cal_ok and pd.notna(r.gap) and r.gap>10:
            sev="CRITICO" if r.gap>20 else "ALERTA"
            al.append([sev,"GAP_ASR_ABR",r.fecha,r.cliente,r.vendor,r.destino,round(r.gap,1),None,
                       f"Brecha ASR-ABR {r.gap:.1f}pp: rechazo propio previo al ruteo",int(r.atmpt),int(r.conn),int(r.mins),"config propia en el switch","Routing (no es el vendor)"])
        # Capacidad quemada
        if r.mins>=200 and r.conn>0 and r.atmpt/max(r.conn,1)>=20 and pd.notna(r.abr) and r.abr<=7:
            al.append(["ALERTA","CAPACIDAD",r.fecha,r.cliente,r.vendor,r.destino,round(r.abr,1),None,
                       f"{int(r.atmpt)} intentos para {int(r.mins)} min con ABR {r.abr:.1f}%: capacidad quemada",int(r.atmpt),int(r.conn),int(r.mins),"muchos intentos por minuto cursado","Comercial/Routing"])
    cols=["sev","kpi","fecha","cliente","vendor","destino","valor","baseline","detalle","atmpt","conn","mins","causa","dueno"]
    df=pd.DataFrame(al,columns=cols)
    # persistencia: par entra si tiene >=2 dias o aparece >=2 veces
    if len(df):
        df["par"]=df["cliente"]+" / "+df["vendor"]+" / "+df["destino"]+" / "+df["kpi"]
        pers=df.groupby("par")["fecha"].transform("nunique")
        df["persistencia"]=pers
    return df

# ------------------------------------------------------------------ cruce con netos
def cargar_netos(path):
    """Carga el export de netos: descarta la fila de pie, parsea fechas y columnas numéricas."""
    n=pd.read_excel(path,sheet_name=0,dtype=object)
    n.columns=[_clean(c) for c in n.columns]
    n=n[n["Date"].notna() & n["Customer"].notna()].copy()      # descarta pie
    n["fecha"]=pd.to_datetime(n["Date"],errors="coerce").dt.normalize()
    for c in ("Minutes","Net Margin","Margin","Net Price","Net Cost","Price/Min","Cost/Min","Customer Payables USD"):
        if c in n.columns: n[c]=n[c].map(_num)
    n=n[n["fecha"].notna()]
    return n

def cruce_netos(kp, netos):
    """Join dia x cliente x vendor x destino. Net Margin real + efecto neteo + cobertura."""
    k=kp.copy()
    for c in ("cliente","vendor","destino"): k["_"+c]=k[c].map(_norm)
    n=netos.copy()
    n["_cliente"]=n["Customer"].map(_norm); n["_vendor"]=n["Vendor"].map(_norm); n["_destino"]=n["Area"].map(_norm)
    na=n.groupby(["fecha","_cliente","_vendor","_destino"],as_index=False).agg(
        min_net=("Minutes","sum"),net_margin=("Net Margin","sum"),margin=("Margin","sum"),
        pay=("Customer Payables USD","sum"))
    m=k.merge(na,on=["fecha","_cliente","_vendor","_destino"],how="left",indicator=True)
    cov_stats=m.loc[m["_merge"]=="both","mins"].sum()/max(k["mins"].sum(),1)
    # cobertura inversa: minutos de netos que cruzan
    kkeys=set(map(tuple,k[["fecha","_cliente","_vendor","_destino"]].values.tolist()))
    na["_cross"]=na.apply(lambda r:(r["fecha"],r["_cliente"],r["_vendor"],r["_destino"]) in kkeys,axis=1)
    cov_netos=na.loc[na["_cross"],"min_net"].sum()/max(na["min_net"].sum(),1)
    # resumen por par (ventana completa)
    cros=m[m["_merge"]=="both"]
    por_par=cros.groupby(["cliente","vendor","destino"],as_index=False).agg(
        mins=("mins","sum"),net_margin=("net_margin","sum"),margin=("margin","sum"),
        abr=("abr","mean"),atmpt=("atmpt","sum"),conn=("conn","sum"))
    por_par["efecto_neteo"]=por_par["net_margin"]-por_par["margin"]
    por_par["net_min"]=np.where(por_par["mins"]>0,por_par["net_margin"]/por_par["mins"],np.nan)
    por_par["diag"]=np.where(por_par["net_margin"]<0,
        np.where(por_par["abr"]>=15,"problema de PRECIO (no cortar)","problema de RUTA (rerutear/cortar)"),"ok")
    fugas=por_par[por_par["net_margin"]<0].sort_values("net_margin")
    falsas=por_par[(por_par["margin"]<0)&(por_par["net_margin"]>=0)].sort_values("efecto_neteo",ascending=False)
    deterioro=por_par[(por_par["margin"]>0)&(por_par["net_margin"]<0)]
    meta=dict(cobertura_stats=round(float(cov_stats),3),cobertura_netos=round(float(cov_netos),3),
              pares_cruzados=len(por_par),descuadre=round(float(cros["net_margin"].sum()-cros["margin"].sum()),2))
    return dict(por_par=por_par,fugas=fugas,falsas=falsas,deterioro=deterioro,meta=meta,
                sin_cruce_netos=na[~na["_cross"]])

# ------------------------------------------------------------------ sustitucion LCR (cruce con base de tarifas)
def sustitucion_lcr(kp, base_motor=None, max_sugerencias=15):
    """Para cada destino con costo en el Stats, busca vendors mas baratos en base_consulta.
    base_motor = modulo tarifas_motor ya importado (con consultar_tarifas). Si None, no corre."""
    if base_motor is None: return pd.DataFrame()
    # costo actual por destino x vendor (promedio ponderado por min)
    g=kp.groupby(["destino","vendor"],as_index=False).agg(mins=("mins","sum"),cost=("cost","sum"),abr=("abr","mean"))
    g["cost_min"]=np.where(g["mins"]>0,g["cost"]/g["mins"],np.nan)
    g=g[(g["mins"]>=1000)&(g["cost_min"]>0)]
    filas=[]
    cache={}
    for de in g["destino"].unique():
        try:
            if de not in cache:
                cache[de]=base_motor.consultar_tarifas(destino=de, barato=True, top=3)
            txt=cache[de]
        except Exception:
            txt=""
        for r in g[g["destino"]==de].itertuples(index=False):
            filas.append([de,r.vendor,round(r.cost_min,5),round(r.abr,1),int(r.mins),txt[:300]])
    return pd.DataFrame(filas,columns=["destino","vendor_actual","cost_min_actual","abr","mins","alternativas_base"]).sort_values("mins",ascending=False).head(max_sugerencias)

# ------------------------------------------------------------------ entregable
def _hoja(wb,nombre,df,anchos=None,titulo=None):
    """Escribe un DataFrame como hoja de Excel con estilo (encabezado, filtro, panes). Helper."""
    from openpyxl.styles import Font,PatternFill,Alignment
    from openpyxl.utils import get_column_letter
    ws=wb.create_sheet(nombre[:31])
    H=PatternFill("solid",fgColor="1F3864");HF=Font(bold=True,color="FFFFFF")
    r0=1
    if titulo:
        ws.cell(1,1,titulo).font=Font(bold=True,size=13,color="1F3864");r0=3
    if df is None or len(df)==0:
        ws.cell(r0,1,"(sin filas)");return ws
    for j,c in enumerate(df.columns,1):
        cell=ws.cell(r0,j,str(c));cell.fill=H;cell.font=HF;cell.alignment=Alignment(wrap_text=True)
    for i,(_,row) in enumerate(df.iterrows(),r0+1):
        for j,v in enumerate(row.tolist(),1):
            if isinstance(v,float): v=round(v,5)
            ws.cell(i,j,v)
    ws.auto_filter.ref=f"A{r0}:{get_column_letter(len(df.columns))}{r0+len(df)}"
    ws.freeze_panes=ws.cell(r0+1,1)
    for j,w in enumerate(anchos or [],1): ws.column_dimensions[get_column_letter(j)].width=w
    return ws

def analizar(stats_path, netos_path=None, base_motor=None, outdir=".", tag="STATS"):
    """Análisis completo del Stats: dedup de paraguas, KPIs ponderados, baseline, hallazgos de
    calidad, cruce con netos y comparación de rutas; escribe el Excel multi-hoja y devuelve
    un dict resumen.
    """
    det,par,meta=cargar_stats(stats_path)
    kp=kpis_par(det)
    ident=verificar_identidades(det)
    bd=baseline_deltas(kp)
    al=hallazgos(bd)
    cr=None
    if netos_path:
        try: cr=cruce_netos(kp,cargar_netos(netos_path))
        except Exception as e: cr={"meta":{"error":str(e)}}
    rutas=None
    if base_motor is not None and hasattr(base_motor,'rates_destino'):
        rutas=comparar_rutas(kp, base_motor.rates_destino)

    # hoja 00: hallazgos priorizados (persistencia>=2 o CRITICO), + fugas netas
    h00=[]
    if len(al):
        pri=al[(al["persistencia"]>=2)|(al["sev"]=="CRITICO")].copy()
        pri["_sv"]=(pri["sev"]=="CRITICO").astype(int)
        # un hallazgo por par x kpi: se toma el dia mas severo/reciente
        for (cl,ve,de,kpi),g in pri.groupby(["cliente","vendor","destino","kpi"]):
            g=g.sort_values(["_sv","fecha"],ascending=[False,False])
            w=g.iloc[0];ndias=g["fecha"].nunique()
            sev="CRITICO" if g["_sv"].max()==1 else "ALERTA"
            det=w["detalle"]+(f" | {ndias} dias afectados" if ndias>1 else "")
            h00.append([sev,kpi,f"{cl} -> {ve}",de,det,f"{ndias}d",w["causa"],w["dueno"],"Causa Probable"])
        orden={"CRITICO":0,"ALERTA":1}
        h00=sorted(h00,key=lambda x:(orden[x[0]],x[1]))
    if cr and "fugas" in cr and len(cr["fugas"]):
        for r in cr["fugas"].itertuples(index=False):
            h00.append(["CRITICO","MARGEN",f"{r.cliente} -> {r.vendor}",r.destino,
                        f"Net Margin {r.net_margin:.2f} USD ({r.mins:.0f} min)",f"{r.mins:.0f}min",r.diag,"Pricing/Routing","Confirmado (neteado)"])
    df00=pd.DataFrame(h00,columns=["Prioridad","Bloque","Cliente->Vendor","Destino","Que paso","Evidencia","Causa probable","Dueno","Confianza"])

    from openpyxl import Workbook
    wb=Workbook();wb.remove(wb.active)
    # LEEME
    leeme=pd.DataFrame({"Campo":["Periodo","Dias","Filas detalle","Filas paraguas apartadas","Clientes","Vendors",
        "Identidad ABR=Conn/Atmpt","Identidad Price/min","Nota ASR","Cobertura Stats->netos","Cobertura netos->Stats","Doctrina margen","Umbrales"],
        "Valor":[meta["periodo"],f"{meta['dias'][0]} a {meta['dias'][-1]} ({len(meta['dias'])})",meta["filas_detalle"],meta["filas_paraguas"],
        ", ".join(meta["clientes"]),", ".join(meta["vendors"]),
        f"{ident.get('ABR=Conn/Atmpt*100')}",f"{ident.get('Price/min=Price/Mins')}",
        "ASR no es Conn/Atmpt (se usa ABR; ASR ponderado = asr_aprox)",
        (cr["meta"].get("cobertura_stats") if cr else "sin netos"),(cr["meta"].get("cobertura_netos") if cr else "sin netos"),
        "Margen = Net Margin (export netos). Profit del switch es proxy.",
        "ABR -10pp/-30%; PDD +2s/+50%; ACD -25%; Volumen +-50%; gap ASR-ABR >10pp"]})
    _hoja(wb,"LEEME",leeme,[30,70],"Analisis de Stats - 10TEL")
    if rutas is not None and len(rutas["oportunidades"]):
        _hoja(wb,"00_Rutas_mas_baratas",rutas["oportunidades"],[24,24,14,12,24,12,10,10,18,30],
              f"Rutas mas baratas (margen extra proy. {rutas['dias_proy']}d: USD {rutas['total_extra']:.0f})")
    _hoja(wb,"01_Hallazgos_calidad",df00,[12,12,34,28,48,10,40,18,18],"Hallazgos de calidad/trafico")
    _hoja(wb,"02_KPIs_diarios",kp.sort_values(["fecha","mins"],ascending=[True,False]),[12,28,22,24,10,10,10,10,8,8,10,12,12,10,10,10],"KPIs ponderados por par-dia")
    _hoja(wb,"03_Alertas_detalle",al.drop(columns=["par"],errors="ignore") if len(al) else al,[10,10,12,22,24,24,10,10,48,10,10,10,36,18,10],"Alertas par-dia")
    if cr and "por_par" in cr:
        _hoja(wb,"04_Margen_neto_par",cr["por_par"].sort_values("net_margin"),[22,24,24,10,12,12,12,8,10,12,30],"Margen neto por par (netos)")
        _hoja(wb,"05_Falsas_fugas",cr["falsas"],[22,24,24,12,12,12],"Falsas fugas (no escalar)")
        _hoja(wb,"06_Deterioro_neteo",cr["deterioro"],[22,24,24,12,12,12],"Pares que empeoran al netear")
    if rutas is not None:
        _hoja(wb,"07_Rutas_todas",rutas["todas"],[24,24,14,12,24,12,10,10,16,34],"Trafico vs tarifas base (todas)")
    if len(par):
        _hoja(wb,"08_Paraguas_apartadas",par[["fecha","destino","cliente","vendor","mins","atmpt","conn"]],[12,22,22,24,10,10,10],"Filas paraguas (no sumadas)")
    os.makedirs(outdir,exist_ok=True)
    stamp=dt.date.today().strftime("%Y%m%d")
    path=os.path.join(outdir,f"{tag}_ANALISIS_STATS_{stamp}.xlsx")
    wb.save(path)
    resumen=dict(meta=meta,ident=ident,n_alertas=len(al),hallazgos=df00,cruce=(cr["meta"] if cr else None),archivo=path,
                 rutas=(rutas["oportunidades"] if rutas else None),
                 total_extra=(rutas["total_extra"] if rutas else None),dias_proy=(rutas["dias_proy"] if rutas else None),
                 n_fugas=(len(cr["fugas"]) if cr and "fugas" in cr else 0),
                 n_falsas=(len(cr["falsas"]) if cr and "falsas" in cr else 0))
    return resumen

def resumen_texto(res):
    """Arma el resumen en texto para el chat, liderando con las oportunidades de rutas más baratas."""
    m=res["meta"];l=[]
    l.append(f"STATS {m['dias'][0]} a {m['dias'][-1]} ({len(m['dias'])} dias) | {m['filas_detalle']} filas, {m['filas_paraguas']} paraguas apartadas")
    l.append(f"Clientes: {', '.join(m['clientes'])} | Vendors: {', '.join(m['vendors'])}")
    r=res.get("rutas")
    if r is not None and len(r):
        l.append(f"RUTAS MAS BARATAS: {len(r)} oportunidades | margen extra proyectado {res['dias_proy']}d: USD {res['total_extra']:.0f}")
        for x in r.head(6).itertuples(index=False):
            l.append(f"  {x.destino}: {x.vendor_actual} {x.cost_min_actual} -> {x.vendor_alt} {x.tarifa_alt} (ahorro {x.ahorro_pct}%, +{x.margen_extra_proy_usd} USD/{res['dias_proy']}d)")
    elif res.get("rutas") is None:
        l.append("RUTAS: base de tarifas no disponible en esta corrida")
    if res.get("cruce"): l.append(f"Cruce netos: cobertura {res['cruce'].get('cobertura_stats')} (Stats) / {res['cruce'].get('cobertura_netos')} (netos); {res['n_fugas']} fugas reales, {res['n_falsas']} falsas fugas")
    d=res["hallazgos"]
    l.append(f"Hallazgos accionables: {len(d)}")
    for r in d.head(10).itertuples(index=False):
        l.append(f"  [{r.Prioridad}/{r.Bloque}] {r._2} | {r.Destino}: {r._4} -> {r._6} ({r.Dueno})")
    return "\n".join(l)

# ------------------------------------------------------------------ comparacion de rutas (nucleo)
def comparar_rutas(kp, rates_fn, piso_ratio=0.3, piso_abs=0.0005, min_ahorro_pct=3,
                   dias_proyeccion=30, excluidos=None):
    """Trafico en vivo (Stats) vs tarifas cargadas (base). Para cada destino con trafico busca
    vendors no-EUR mas baratos que el costo actual, descartando tarifas irreales (desactualizadas).
    rates_fn(destino) -> DataFrame[vendor, rate, moneda]  (tarifas activas de la base).
    Devuelve oportunidades de ruteo rankeadas por margen extra proyectado."""
    excluidos=set(_norm(x) for x in (excluidos or []))
    # costo actual por destino x vendor (ponderado por minutos del Stats), sobre la ventana
    g=kp.groupby(["destino","vendor"],as_index=False).agg(mins=("mins","sum"),cost=("cost","sum"))
    g["cost_min"]=np.where(g["mins"]>0,g["cost"]/g["mins"],np.nan)
    g=g[(g["mins"]>=1)&(g["cost_min"]>0)]
    dias_obs=max(kp["fecha"].nunique(),1)
    filas=[]; cache={}
    for de in g["destino"].unique():
        if de not in cache:
            try: cache[de]=rates_fn(de)
            except Exception: cache[de]=None
        rb=cache[de]
        if rb is None or len(rb)==0:
            mediana=np.nan; cands=pd.DataFrame(columns=["vendor","rate"])
        else:
            rb=rb.copy()
            rb["_v"]=rb["vendor"].map(_norm)
            rb=rb[(rb["moneda"].astype(str).str.upper()!="EUR") & (rb["rate"]>0)]
            rb=rb[~rb["_v"].isin(excluidos)]
            rb=rb.groupby(["vendor","_v"],as_index=False)["rate"].min()
            mediana=rb["rate"].median() if len(rb) else np.nan
            piso=max(piso_abs, piso_ratio*mediana) if pd.notna(mediana) else piso_abs
            rb["valida"]=rb["rate"]>=piso          # descarta tarifas irreales (desactualizadas)
            cands=rb
        for r in g[g["destino"]==de].itertuples(index=False):
            cact=r.cost_min
            desc=0; mejor=None
            if len(cands):
                val=cands[cands["valida"] & (cands["rate"]<cact*(1-min_ahorro_pct/100.0)) & (cands["_v"]!=_norm(r.vendor))]
                desc=int((~cands["valida"]).sum())
                if len(val):
                    mejor=val.sort_values("rate").iloc[0]
            min_dia=r.mins/dias_obs
            if mejor is not None:
                ahorro=cact-mejor["rate"]
                extra=ahorro*min_dia*dias_proyeccion
                filas.append([de,r.vendor,round(cact,5),int(r.mins),mejor["vendor"],round(float(mejor["rate"]),5),
                              round(ahorro,5),round(ahorro/cact*100,1),round(extra,2),
                              (f"{desc} tarifas descartadas por irreales" if desc else "")])
            else:
                filas.append([de,r.vendor,round(cact,5),int(r.mins),"—",None,None,None,None,
                              ("sin alternativa valida" if len(cands) else "destino no esta en la base")+ (f"; {desc} descartadas" if desc else "")])
    cols=["destino","vendor_actual","cost_min_actual","mins_ventana","vendor_alt","tarifa_alt",
          "ahorro_min","ahorro_pct","margen_extra_proy_usd","nota"]
    df=pd.DataFrame(filas,columns=cols)
    opor=df[df["vendor_alt"]!="—"].sort_values("margen_extra_proy_usd",ascending=False)
    return dict(todas=df.sort_values("mins_ventana",ascending=False), oportunidades=opor,
                total_extra=round(float(opor["margen_extra_proy_usd"].sum()),2) if len(opor) else 0.0,
                dias_obs=dias_obs,dias_proy=dias_proyeccion)
